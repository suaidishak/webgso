"""Configurable checks run against values in generated DDQ and MMF templates."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import DataQualityRule
from .validation import MMF_PARAMETER_NAMES, MMF_RANGES, MMF_UNITS

FORECAST_FIELD = "ForecastValue"


def canonical_field(api_type: str, field: str) -> str:
    key = field.casefold()
    if api_type == "mmf":
        return MMF_PARAMETER_NAMES.get(key, key)
    return FORECAST_FIELD if key in ("forecastvalue", "value_mw") else key


Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
FieldName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class FixedRuleFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Name
    description: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] = ""


class RuleFields(BaseModel):
    name: Name
    api_type: Literal["ddq", "mmf"]
    parameter: FieldName
    description: str = Field(default="", max_length=1000)
    minimum: float | None = Field(default=None, allow_inf_nan=False)
    maximum: float | None = Field(default=None, allow_inf_nan=False)
    check_missing: bool = False
    enabled: bool = True

    @model_validator(mode="after")
    def check(self):
        self.parameter = canonical_field(self.api_type, self.parameter)
        if self.api_type == "ddq" and self.parameter not in ("*", FORECAST_FIELD):
            raise ValueError("DDQ supports ForecastValue or *.")
        if self.minimum is None and self.maximum is None and not self.check_missing:
            raise ValueError("Select at least one check.")
        if self.minimum is not None and self.maximum is not None and self.minimum > self.maximum:
            raise ValueError("Minimum must be less than or equal to maximum.")
        return self


def configured_rule(rule: DataQualityRule) -> dict:
    fields = RuleFields.model_validate(rule, from_attributes=True).model_dump()
    return {"id": rule.id, "code": f"CFG-{rule.id:03}", **fields}


def fixed_rules() -> list[dict]:
    def fixed(api_type, code, name, parameter, condition, action, category):
        return dict(api_type=api_type, code=code, name=name, parameter=parameter, condition=condition,
                    action=action, category=category, enabled=True, description="")

    rules = [
        fixed("ddq", "DDQ-001", "Missing forecast values or periods", FORECAST_FIELD,
              "Missing or invalid value, missing period, or unexpected point count.",
              "Flag the submission during retrieval.", "Missing Value"),
        fixed("ddq", "DDQ-002", "Duplicate forecast period", FORECAST_FIELD,
              "Multiple points share the same start time in a submission.",
              "Flag the submission during retrieval.", "Duplicate Data"),
        fixed("ddq", "DDQ-003", "Invalid forecast interval", "StartTime, EndTime",
              "Start time must align to a 15-minute boundary and each slot must be 15 minutes long.",
              "Flag the submission during retrieval.", "Invalid Interval"),
        fixed("ddq", "DDQ-004", "Negative forecast value", FORECAST_FIELD, "Forecast value below 0 MW.",
              "Flag the submission during retrieval.", "Out of Range"),
        fixed("ddq", "DDQ-005", "Above plant capacity", FORECAST_FIELD,
              "Forecast value exceeds the configured plant capacity check.",
              "Flag the submission during retrieval.", "Out of Range"),
        fixed("mmf", "MMF-001", "Missing or invalid readings", "*",
              "Required parameter missing, or reading is null, non-numeric, or a known placeholder.",
              "Flag at retrieval. In the MMF template, use 0 for missing intervals and list them in Anomaly Report.",
              "Missing Value"),
        fixed("mmf", "MMF-002", "Invalid reading timestamps", "Time",
              "Unreadable, future, duplicate, out-of-order, or irregular timestamps.",
              "Flag the readings during retrieval.", "Invalid Interval"),
        fixed("mmf", "MMF-003", "Night-time irradiance", "HorIrradiance, IncIrradiance",
              "Reading exceeds the configured night-time threshold.",
              "Flag the readings during retrieval.", "Unexpected Value"),
    ]
    for parameter, (minimum, maximum) in MMF_RANGES.items():
        limits = f"{minimum:g} to {maximum:g}" if maximum is not None else f"{minimum:g} or higher"
        rules.append(fixed("mmf", f"MMF-{parameter}", "Default range", parameter,
                           f"Inclusive range {limits} {MMF_UNITS[parameter]}.",
                           "Flag outside the range. Apply the range colours in MMF readings.", "Out of Range"))
    return rules


async def active_rules(s: AsyncSession, api_type: str) -> list[DataQualityRule]:
    query = select(DataQualityRule).where(DataQualityRule.api_type == api_type, DataQualityRule.enabled)
    return list(await s.scalars(query.order_by(DataQualityRule.id)))


def matching_rules(rules: list[DataQualityRule], api_type: str, parameter: str) -> list[DataQualityRule]:
    return [rule for rule in rules if rule.parameter in ("*", canonical_field(api_type, parameter))]


def rule_violation(rule: DataQualityRule, value: float | None) -> str | None:
    if value is None:
        return "Missing value for this interval" if rule.check_missing else None
    if rule.minimum is not None and value < rule.minimum:
        return f"Below minimum ({rule.minimum:g})"
    if rule.maximum is not None and value > rule.maximum:
        return f"Above maximum ({rule.maximum:g})"
    return None
