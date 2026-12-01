from datetime import datetime, timedelta

import pytest

from app import validation as v
from app.client_templates import MMF_INTERVALS, mmf_slots
from app.config import Settings


STAMP = datetime(2026, 11, 30, 16, 0)


def row(parameter, value, stamp=STAMP, unit=None):
    return {"Parameter": parameter, "Time": stamp.isoformat(), "Unit": unit or v.MMF_UNITS[parameter], "MMF1": value}


def mmf(rows, now=STAMP):
    return v.validate_mmf({"MMFResponse": {"PlantName": "bdws", "MMFData": rows}}, "bdws", now)


@pytest.mark.parametrize("parameter,low,high", [
    ("AirPressure", 912, 1115), ("AmbientTemp", 15, 55), ("AtmPressure", 0.9, 1.1),
    ("IncIrradiance", 0, 1200), ("HorIrradiance", 0, 1200), ("TotRadiation", 0, 12000),
    ("PVTemperature", 10, 90), ("Precipitation", 0, 200), ("Humidity", 30, 100),
    ("WindDir", 0, 360), ("WindDirSD", 0, 360), ("WindSpeed", 0, 15),
    ("MWPerArea", 0, None),
])
def test_mmf_range_is_inclusive_and_amber(parameter, low, high):
    for value in (low, high if high is not None else 100000):
        result = mmf([row(parameter, value)])
        assert all(flag.rule != "OUT_OF_RANGE" for flag in result.flags)
        assert v.mmf_range_issue(parameter, value, v.MMF_UNITS[parameter]) is None
    outside = [low - 0.01] + ([high + 0.01] if high is not None else [])
    for value in outside:
        result = mmf([row(parameter, value)])
        assert result.is_valid
        flag = next(f for f in result.flags if f.rule == "OUT_OF_RANGE")
        assert flag.severity == v.MINOR
        assert flag.paths == ["/MMFResponse/MMFData/0/MMF1"]
        assert v.mmf_range_issue(parameter, value, v.MMF_UNITS[parameter]) == flag.detail["limits"][parameter]


@pytest.mark.parametrize("value,expected", [
    (14.99, "range_issue"), (15, "near_limit"), (17, "near_limit"),
    (17.01, "within_range"), (30, "within_range"), (52.99, "within_range"),
    (53, "near_limit"), (55, "near_limit"), (55.01, "range_issue"), (None, None),
])
def test_mmf_range_display_bands(value, expected):
    fields = v.mmf_range_fields("AmbientTemp", value, "°C")
    assert [key for key, label in fields.items() if label] == ([expected] if expected else [])
    if expected:
        assert fields[expected] == "15–55 °C"
    if expected in ("near_limit", "within_range"):
        assert all(flag.rule != "OUT_OF_RANGE" for flag in mmf([row("AmbientTemp", value)]).flags)


def test_mmf_near_limit_needs_a_bounded_range_and_matching_unit():
    assert v.mmf_range_fields("MWPerArea", 0, "MW")["within_range"] == "≥ 0 MW"
    assert not any(v.mmf_range_fields("MWPerArea", 1, "MW/m2").values())
    assert not any(v.mmf_range_fields("AmbientTemp", 15, "°F").values())


def test_descriptive_names_and_missing_values():
    result = mmf([
        row("AirPressure", 900) | {"Parameter": "Barometric Pressure"},
        row("AmbientTemp", None),
        row("Humidity", "unable to read"),
        row("WindSpeed", -9999),
        row("PVTemperature", "65535"),
    ])
    assert result.is_valid
    flags = {f.rule: f for f in result.flags}
    assert len(flags["VALUE_MISSING"].paths) == 4
    assert flags["VALUE_MISSING"].severity == v.MINOR
    assert flags["OUT_OF_RANGE"].paths == ["/MMFResponse/MMFData/0/MMF1"]
    assert result.values[0].parameter == "AirPressure"
    assert all(x.value is None for x in result.values[1:])


def test_time_warnings_only_compare_the_same_parameter_and_station():
    points = [row("WindSpeed", 2, STAMP + timedelta(minutes=offset)) for offset in (-15, -5, -10, -5, 0, 1)]
    result = mmf(points + [row("Humidity", 80, STAMP)])
    flags = {f.rule: f for f in result.flags}
    assert result.is_valid
    assert flags["FUTURE_TIME"].paths == ["/MMFResponse/MMFData/5/Time"]
    assert flags["DUPLICATE_TIME"].paths == ["/MMFResponse/MMFData/3/Time"]
    assert flags["OUT_OF_ORDER_TIME"].paths == ["/MMFResponse/MMFData/2/Time"]
    assert flags["IRREGULAR_INTERVAL"].paths == ["/MMFResponse/MMFData/5/Time"]
    assert all(f.severity == v.MINOR for f in flags.values())
    assert not any(f.rule == "DUPLICATE_TIME" for f in mmf([
        row("WindSpeed", 2),
        {"Parameter": "WindSpeed", "Time": STAMP.isoformat(), "Unit": "m/s", "MMF2": 3},
        row("Humidity", 80),
    ]).flags)


def test_night_irradiance_uses_configured_threshold(monkeypatch):
    cfg = Settings(mmf_night_start="20:00", mmf_night_end="05:00", mmf_night_irradiance_max=12)
    monkeypatch.setattr(v, "get_settings", lambda: cfg)
    for hour in (21, 2):
        timestamp = STAMP.replace(hour=hour)
        readings = [row("HorIrradiance", 12, timestamp), row("IncIrradiance", 12.1, timestamp),
                    row("TotRadiation", 600, timestamp)]
        result = mmf(readings, timestamp)
        flag = next(f for f in result.flags if f.rule == "NIGHT_IRRADIANCE")
        assert result.is_valid and flag.severity == v.MINOR
        assert flag.paths == ["/MMFResponse/MMFData/1/MMF1"]
    assert not any(f.rule == "NIGHT_IRRADIANCE" for f in mmf([row("HorIrradiance", 300)]).flags)


@pytest.mark.parametrize("interval,periods", zip(MMF_INTERVALS, (288, 144, 48, 24), strict=True))
def test_mmf_output_periods_per_day(interval, periods):
    start = STAMP.replace(hour=0)
    slots = mmf_slots(start, start + timedelta(days=1), [], interval)
    assert len(slots) == periods
    assert slots[0] == start
    assert slots[-1] == start + timedelta(days=1, minutes=-interval)
