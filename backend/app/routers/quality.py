"""Manage report checks using the same operator permissions as Audit."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import require_admin
from ..db import get_session
from ..models import AppUser, DataQualityRule, FixedQualityRuleDetails
from ..quality_rules import FixedRuleFields, RuleFields, configured_rule, fixed_rules
from .admin import audit

router = APIRouter(prefix="/admin/data-quality", tags=["data quality"])


@router.get("")
async def list_rules(admin: AppUser = Depends(require_admin), s: AsyncSession = Depends(get_session)):
    rules = await s.scalars(select(DataQualityRule).order_by(DataQualityRule.id))
    details = {row.code: {"name": row.name, "description": row.description}
               for row in await s.scalars(select(FixedQualityRuleDetails))}
    return {"fixed": [{**rule, **details.get(rule["code"], {})} for rule in fixed_rules()],
            "configured": [configured_rule(rule) for rule in rules]}


@router.put("/fixed/{code}")
async def update_fixed_rule(code: str, body: FixedRuleFields, admin: AppUser = Depends(require_admin),
                            s: AsyncSession = Depends(get_session)):
    rule = next((rule for rule in fixed_rules() if rule["code"] == code), None)
    if rule is None:
        raise HTTPException(404, "Fixed data quality rule not found")

    # Serialize first-time edits and later updates so Audit can record the previous values.
    await s.execute(insert(FixedQualityRuleDetails).values(code=code, name=rule["name"], description="")
                    .on_conflict_do_nothing(index_elements=[FixedQualityRuleDetails.code]))
    details = await s.get(FixedQualityRuleDetails, code, with_for_update=True)
    before = {**rule, "name": details.name, "description": details.description}
    details.name, details.description = body.name, body.description
    after = {**rule, **body.model_dump()}
    if before != after:
        await audit(s, admin, "quality_rule.update_fixed", "fixed_quality_rule", code, before, after)
    await s.commit()
    return after


@router.post("", status_code=201)
async def create_rule(body: RuleFields, admin: AppUser = Depends(require_admin), s: AsyncSession = Depends(get_session)):
    rule = DataQualityRule(**body.model_dump())
    s.add(rule)
    await s.flush()
    result = configured_rule(rule)
    await audit(s, admin, "quality_rule.create", "data_quality_rule", rule.id, after=result)
    await s.commit()
    return result


@router.put("/{rule_id}")
async def update_rule(rule_id: int, body: RuleFields, admin: AppUser = Depends(require_admin),
                      s: AsyncSession = Depends(get_session)):
    rule = await s.get(DataQualityRule, rule_id, with_for_update=True)
    if rule is None:
        raise HTTPException(404, "Data quality rule not found")
    before = configured_rule(rule)
    for key, value in body.model_dump().items():
        setattr(rule, key, value)
    after = configured_rule(rule)
    await audit(s, admin, "quality_rule.update", "data_quality_rule", rule.id, before, after)
    await s.commit()
    return after
