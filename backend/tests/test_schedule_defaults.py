"""Seeded rev5-default schedules move to GSO's retrieval requirement; anything an admin changed stays."""
import asyncio
from datetime import datetime, time

from croniter import croniter

from app.models import PollSchedule
from app.scheduler import last_due
from app.seed import DEFAULT_SCHEDULES, upgrade_default_schedules


class _Rows:
    def __init__(self, rows): self.rows = rows
    def scalars(self): return self
    def all(self): return self.rows


class _Session:
    def __init__(self, rows): self.rows = rows
    async def execute(self, _stmt): return _Rows(self.rows)


def _old(cat, kind, minutes=None, cron=None, **kw):
    names = {"mmf": "MMF", "rolling": "Rolling", "dayahead": "Day-ahead", "weekahead": "Week-ahead", "fourmonthsahead": "4-months"}
    return PollSchedule(name=f"{names[cat]} (rev5 default)", plant_ids=None, categories=[cat], kind=kind,
                        interval_minutes=minutes, cron=cron, window_start=None, window_end=None,
                        retries=3, timeout_s=180, **kw)


def test_requirement_times():
    by = {d["category"]: d["cron"] for d in DEFAULT_SCHEDULES}
    assert by == {"rolling": "0 8 * * *", "dayahead": "0 10 * * *", "weekahead": "30 12 * * 3",
                  "fourmonthsahead": "0 0 25 * *", "mmf": "*/15 * * * *"}
    for c in by.values():
        assert croniter.is_valid(c)
    now = datetime(2026, 11, 28, 13, 7)  # Saturday
    assert last_due(PollSchedule(kind="cron", cron=by["dayahead"]), now) == datetime(2026, 11, 28, 10, 0)
    assert last_due(PollSchedule(kind="cron", cron=by["weekahead"]), now) == datetime(2026, 11, 25, 12, 30)
    assert last_due(PollSchedule(kind="cron", cron=by["fourmonthsahead"]), now) == datetime(2026, 11, 25, 0, 0)
    assert last_due(PollSchedule(kind="cron", cron=by["rolling"]), now) == datetime(2026, 11, 28, 8, 0)


def test_untouched_defaults_move_and_keep_retries():
    rows = [_old("mmf", "interval", 5), _old("rolling", "interval", 15), _old("dayahead", "cron", cron="5 10-23 * * *"),
            _old("weekahead", "cron", cron="35 12-23 * * 3"), _old("fourmonthsahead", "cron", cron="5 0 25-31,1 * *")]
    assert asyncio.run(upgrade_default_schedules(_Session(rows))) == 5
    got = {r.categories[0]: (r.kind, r.cron, r.interval_minutes, r.name, r.retries, r.timeout_s) for r in rows}
    assert got["dayahead"] == ("cron", "0 10 * * *", None, "Day-ahead (GSO requirement)", 3, 180)
    assert got["mmf"][:3] == ("cron", "*/15 * * * *", None)
    assert got["fourmonthsahead"][1] == "0 0 25 * *"


def test_changed_defaults_are_left_alone():
    edited_time = _old("dayahead", "cron", cron="0 11 * * *")
    windowed = _old("mmf", "interval", 5)
    windowed.window_start = time(6, 0)
    some_plants = _old("rolling", "interval", 15)
    some_plants.plant_ids = [1, 2]
    rows = [edited_time, windowed, some_plants]
    assert asyncio.run(upgrade_default_schedules(_Session(rows))) == 0
    assert edited_time.cron == "0 11 * * *" and edited_time.name == "Day-ahead (rev5 default)"
    assert windowed.kind == "interval" and some_plants.interval_minutes == 15


def _gso(cat, cron, **kw):
    names = {"rolling": "Rolling", "mmf": "MMF"}
    return PollSchedule(name=f"{names[cat]} (GSO requirement)", plant_ids=None, categories=[cat], kind="cron", cron=cron,
                        window_start=None, window_end=None, updated_by=None, report_from_midnight=False, **kw)


def test_rolling_every_15_min_moves_to_daily_0800_with_report_from_midnight():
    rolling, mmf = _gso("rolling", "*/15 * * * *"), _gso("mmf", "*/15 * * * *")
    assert asyncio.run(upgrade_default_schedules(_Session([rolling, mmf]))) == 1
    assert (rolling.cron, rolling.report_from_midnight) == ("0 8 * * *", True)
    assert (mmf.cron, mmf.report_from_midnight) == ("*/15 * * * *", False)
    old = _old("rolling", "interval", 15)  # the older rev5 default goes straight to the new time
    asyncio.run(upgrade_default_schedules(_Session([old])))
    assert (old.cron, old.report_from_midnight) == ("0 8 * * *", True)


def test_rolling_saved_by_an_admin_stays():
    saved = _gso("rolling", "*/15 * * * *")
    saved.updated_by = 1
    assert asyncio.run(upgrade_default_schedules(_Session([saved]))) == 0
    assert (saved.cron, saved.report_from_midnight) == ("*/15 * * * *", False)
