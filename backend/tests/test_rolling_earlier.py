"""Rolling report from 00:00: the 08:00 retrieval's own slots plus 00:00-08:00 from stored earlier data."""
import asyncio
import io
from datetime import datetime, timedelta

from openpyxl import load_workbook

from app import client_templates as ct
from app.client_templates import earlier_slots, pick_earlier

D = datetime(2026, 12, 1)
SUB = D.replace(hour=8)
Q = timedelta(minutes=15)


def slots(a: datetime, n: int) -> list[datetime]:
    return [a + i * Q for i in range(n)]


def test_earlier_slots_run_from_midnight_to_the_first_own_slot():
    got = earlier_slots(SUB, SUB + Q)
    assert len(got) == 33 and got[0] == D and got[-1] == SUB  # 00:00 .. 08:00, so no gap before 08:15
    assert earlier_slots(D, D + Q) == [D]
    assert earlier_slots(D.replace(hour=0, minute=0), D) == []


def test_pick_prefers_same_time_yesterday_then_newest():
    wanted = slots(D, 33)
    yesterday = {"id": 1, "sub": SUB - timedelta(days=1), "started_at": SUB - timedelta(days=1),
                 "points": {t: 1.0 for t in wanted[4:]}}  # lacks 00:00-00:45
    night = {"id": 2, "sub": D.replace(hour=3), "started_at": D.replace(hour=3),
             "points": {t: 2.0 for t in wanted[13:]}}
    older = {"id": 3, "sub": D - timedelta(hours=2), "started_at": D - timedelta(hours=2),
             "points": {t: 3.0 for t in wanted[:2]}}
    got = pick_earlier(SUB, wanted, [night, older, yesterday])
    assert got[wanted[10]] == (1.0, yesterday["sub"])  # yesterday's 08:00 wins over the newer 03:00 one
    assert got[wanted[0]] == (3.0, older["sub"])  # only the older retrieval has 00:00
    assert wanted[2] not in got and wanted[3] not in got  # nobody covers 00:30 and 00:45


# ---- forecast_template against a stand-in database
class _R:
    def __init__(self, rows): self.rows = rows
    def mappings(self): return self
    def all(self): return self.rows


class _S:
    """Answers forecast_template's queries in order: plants, polls, points, earlier candidates."""
    def __init__(self, plants, polls, points, earlier):
        self.plants, self.polls, self.points, self.earlier = plants, polls, points, earlier
        self.earlier_asked = False

    async def execute(self, stmt, params=None):
        sql = str(stmt)
        if "mmf_station_count" in sql:
            return _R(self.plants)
        if "a.category = 'rolling'" in sql:
            self.earlier_asked = True
            return _R([r for r in self.earlier if params["slo"] <= r[4] < params["shi"]
                       and params["lo"] <= r[2] < params["hi"]])
        if "FROM sel" in sql:
            return _R(self.polls)
        return _R(self.points)

    async def scalars(self, _q): return []


def _session():
    plants = [{"id": 1, "mnemonic": "kmls", "mmf_station_count": 1}, {"id": 2, "mnemonic": "sids", "mmf_station_count": 1}]
    started = SUB + timedelta(seconds=20)
    polls = [{"id": 10, "plant_id": 1, "started_at": started, "sub": SUB},
             {"id": 11, "plant_id": 2, "started_at": started, "sub": SUB}]
    own = slots(SUB + Q, 96)  # 08:15 today .. 08:00 tomorrow
    points = [(pid, t, 5.0) for pid in (10, 11) for t in own]
    prev = SUB - timedelta(days=1)
    # Yesterday's 08:00 retrieval: KMLS has all of it; SIDS's failed, so SIDS has nothing earlier.
    earlier = [(1, 1, prev + timedelta(seconds=15), prev, t, 4.0) for t in slots(prev + Q, 96)]
    return _S(plants, polls, points, earlier)


def _run(s, **kw):
    return asyncio.run(ct.forecast_template(s, "WITH sel AS (SELECT 1)", {"ids": [1, 2]}, "rolling", False,
                                            submission_at=SUB, only_selected=False, **kw))


def test_rolling_report_from_midnight():
    s = _session()
    sheet, anomalies = _run(s, earlier=True)
    assert s.earlier_asked and sheet.records == 33 + 96
    first, at_0800, at_0815 = sheet.rows[0], sheet.rows[32], sheet.rows[33]
    assert first[:5] == ["30/11/2026 08:00:00", 2026, 12, 1, 1]  # earlier rows show where they came from
    assert first[5:] == [4.0, None] and at_0800[5:] == [4.0, None] and at_0800[4] == 33
    assert at_0815[0] == "01/12/2026 08:00:00" and at_0815[5:] == [5.0, 5.0]
    assert sheet.info_values[1] == "01/12/2026 08:00:00"  # the submission itself
    assert sheet.info_values[3] == "01/12/2026 00:00:00 - 02/12/2026 08:00:00"
    # SIDS's 33 earlier cells are blank, highlighted and listed in the Anomaly Report.
    assert sheet.replaced == {(r, 6) for r in range(33)}
    assert anomalies.name == "Anomaly Report" and len(anomalies.rows) == 33
    assert anomalies.rows[0][2:] == ["SIDS", ct.FORECAST_FIELD, None, "EARLIER", ct.EARLIER_NAME, ct.EARLIER_DETAIL]
    ws = load_workbook(io.BytesIO(ct.to_xlsx([sheet, anomalies])))["Rolling"]
    assert ws["G7"].value is None and ws["G7"].fill.fgColor.rgb == "FFFFE08A"
    assert ws["A5"].value == ct.EARLIER_NOTE


def test_rolling_report_hourly_from_midnight():
    sheet, _ = _run(_session(), earlier=True, interval=60)
    assert [r[4] for r in sheet.rows[:9]] == list(range(1, 10))  # 00:00 .. 08:00 hours, then the rest
    assert sheet.rows[0][0] == "30/11/2026 08:00:00" and sheet.rows[8][0] == "01/12/2026 08:00:00"
    assert sheet.rows[8][5] == round((4.0 + 3 * 5.0) / 4, 6)  # 08:00 from yesterday, 08:15-08:45 from today
    assert {c for _, c in sheet.replaced} == {6} and len(sheet.replaced) == 8  # SIDS 00:00-07:00 blank


def test_without_the_switch_the_report_is_unchanged():
    s = _session()
    sheets = _run(s)
    assert not s.earlier_asked and len(sheets) == 1 and sheets[0].records == 96 and not sheets[0].replaced
