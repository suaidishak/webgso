"""Creates tables and seeds defaults on first start (idempotent)."""
from datetime import time

from sqlalchemy import select, text

from .auth import SUPER_ADMIN, hash_password
from .config import get_settings, now_local
from .db import Base, SessionLocal, engine
from .models import (
    AppUser, ComplianceDeadline, Organisation, Plant, PlantEndpoint, PollSchedule,
)

SAE_ORG = "SAE Malaysia"  # owns the app; its super admins manage users
PILOT_PLANTS = ["kmls", "mals", "kals", "lmms", "bdws", "sids", "skns", "bkhs"]
# Offline demo at fleet scale (SEED_MOCK_FLEET=120): simulated plants spread over these regions.
MOCK_REGIONS = [("nrt", "Northern"), ("cen", "Central"), ("sth", "Southern"), ("ecs", "East Coast")]
# 27 Nov 2026: GSO first asked to skip MALS and LMMS MMF (known issues), then asked to poll them
# so the alerts and the raw-response inspector show what is wrong with their JSON.
OLD_MMF_SKIP_NOTE = "Known MMF issues; ignored for now (GSO, 27 Nov 2026)"
FORECAST_PATHS = {
    "rolling": "forecast/rolling", "dayahead": "forecast/dayahead", "weekahead": "forecast/weekahead",
    "fourmonthsahead": "forecast/fourmonthsahead",
}
CAT_NAMES = {"rolling": "Rolling", "dayahead": "Day-ahead", "weekahead": "Week-ahead",
             "fourmonthsahead": "4-months", "mmf": "MMF"}
MMF_PATH = "mmf/live"  # as served by the pilot host; rev5 says live/mmf

# GSO's retrieval requirement (28 Nov 2026), Malaysia time. Admins edit these in the dashboard; they
# are only seeded once. Retries catch a plant that publishes a little late.
DEFAULT_SCHEDULES = [
    # 1 Dec 2026: Rolling once a day at 08:00; its report also covers 00:00 to 08:00 from earlier data.
    dict(category="rolling", kind="cron", cron="0 8 * * *", timeout_s=60, retries=2, retry_backoff_s=20, jitter_s=30,
         report_from_midnight=True),
    dict(category="dayahead", kind="cron", cron="0 10 * * *", timeout_s=60, retries=2, retry_backoff_s=60, jitter_s=60),
    dict(category="weekahead", kind="cron", cron="30 12 * * 3", timeout_s=90, retries=2, retry_backoff_s=60, jitter_s=60),
    dict(category="fourmonthsahead", kind="cron", cron="0 0 25 * *", timeout_s=180, retries=3, retry_backoff_s=120, jitter_s=120),
    dict(category="mmf", kind="cron", cron="*/15 * * * *", timeout_s=30, retries=1, retry_backoff_s=10, jitter_s=20),
]
DEFAULT_SUFFIX = "(GSO requirement)"
# The earlier rev5 defaults. A seeded default still on exactly these times is moved to the requirement;
# one an admin has changed (other times, plants or APIs) is left alone. Retry settings are never touched.
OLD_DEFAULT_SUFFIX = "(rev5 default)"
OLD_DEFAULT_TIMES = {
    "mmf": ("interval", 5, None), "rolling": ("interval", 15, None), "dayahead": ("cron", None, "5 10-23 * * *"),
    "weekahead": ("cron", None, "35 12-23 * * 3"), "fourmonthsahead": ("cron", None, "5 0 25-31,1 * *"),
}
# The GSO requirement's first Rolling time. A seeded Rolling schedule still on it that no admin has saved
# moves to daily 08:00 with the report from 00:00 (1 Dec 2026).
OLD_ROLLING_CRON = "*/15 * * * *"
DEFAULT_DEADLINES = [
    dict(category="dayahead", period="daily", due_time=time(10, 0)),
    dict(category="weekahead", period="weekly", weekday=2, due_time=time(12, 30)),
    dict(category="fourmonthsahead", period="monthly", day_of_month=25, due_time=time(23, 59)),
]


# Beta-only schema upgrades for databases created before a column existed (Alembic later).
UPGRADES = [
    "ALTER TABLE app_user ADD COLUMN IF NOT EXISTS password_is_temporary BOOLEAN NOT NULL DEFAULT false",
    "ALTER TABLE app_user ADD COLUMN IF NOT EXISTS password_version INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE app_user ADD COLUMN IF NOT EXISTS phone VARCHAR(32)",
    "ALTER TABLE app_user ADD COLUMN IF NOT EXISTS company_address VARCHAR(500)",
    "ALTER TABLE plant ADD COLUMN IF NOT EXISTS auth_method VARCHAR(10) NOT NULL DEFAULT 'none'",
    "ALTER TABLE plant ADD COLUMN IF NOT EXISTS auth_param_name VARCHAR(100)",
    "ALTER TABLE plant ADD COLUMN IF NOT EXISTS api_key_enc TEXT",
    "ALTER TABLE plant ADD COLUMN IF NOT EXISTS api_key_hint VARCHAR(8)",
    "ALTER TABLE plant ADD COLUMN IF NOT EXISTS created_at TIMESTAMP",
    "ALTER TABLE plant ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP",
    "ALTER TABLE plant ADD COLUMN IF NOT EXISTS polling_enabled BOOLEAN NOT NULL DEFAULT true",
    "ALTER TABLE plant ADD COLUMN IF NOT EXISTS region VARCHAR(60)",
    "CREATE INDEX IF NOT EXISTS ix_plant_region ON plant (region)",
    "ALTER TABLE app_user ADD COLUMN IF NOT EXISTS show_tour BOOLEAN NOT NULL DEFAULT true",
    "ALTER TABLE poll_run ADD COLUMN IF NOT EXISTS status VARCHAR(10) NOT NULL DEFAULT 'done'",
    "ALTER TABLE poll_run ADD COLUMN IF NOT EXISTS total INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE poll_run ADD COLUMN IF NOT EXISTS done INTEGER NOT NULL DEFAULT 0",
    # Busy lists at 100+ plants: open alerts, deadline checks and flags by time.
    "CREATE INDEX IF NOT EXISTS ix_alert_cleared_raised ON alert_log (cleared_at, raised_at DESC)",
    "CREATE INDEX IF NOT EXISTS ix_deadline_due ON deadline_check (due_at DESC)",
    "CREATE INDEX IF NOT EXISTS ix_flag_ts ON compliance_flag (ts)",
    # The fleet board's "last valid poll" per endpoint, without scanning a long-broken endpoint's history.
    "CREATE INDEX IF NOT EXISTS ix_attempt_valid ON poll_attempt (plant_id, category, started_at) WHERE is_valid",
    # Reports join each poll to its points and readings.
    "CREATE INDEX IF NOT EXISTS ix_snap_raw ON forecast_snapshot (raw_response_id)",
    "CREATE INDEX IF NOT EXISTS ix_mmf_attempt ON mmf_reading (poll_attempt_id)",
    # 28 Nov 2026: a schedule targets all/one/many plants and all/one/many APIs instead of one plant
    # (or all) and one API. Old rows are carried over as one-plant / one-API targets.
    "ALTER TABLE poll_schedule ADD COLUMN IF NOT EXISTS name VARCHAR(120)",
    "ALTER TABLE poll_schedule ADD COLUMN IF NOT EXISTS plant_ids INTEGER[]",
    "ALTER TABLE poll_schedule ADD COLUMN IF NOT EXISTS categories VARCHAR(30)[]",
    """DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM information_schema.columns
                 WHERE table_name = 'poll_schedule' AND column_name = 'category') THEN
        UPDATE poll_schedule SET categories = ARRAY[category]::VARCHAR(30)[] WHERE categories IS NULL;
        UPDATE poll_schedule SET plant_ids = ARRAY[plant_id] WHERE plant_id IS NOT NULL AND plant_ids IS NULL;
        ALTER TABLE poll_schedule DROP CONSTRAINT IF EXISTS uq_schedule_scope;
        ALTER TABLE poll_schedule DROP COLUMN plant_id;
        ALTER TABLE poll_schedule DROP COLUMN category;
      END IF;
    END $$""",
    # One schedule can now cover several APIs, so a run is unique per API too.
    """DO $$ BEGIN
      IF NOT EXISTS (SELECT 1 FROM pg_constraint c JOIN pg_attribute a ON a.attrelid = c.conrelid
                     AND a.attnum = ANY (c.conkey) WHERE c.conname = 'uq_run' AND a.attname = 'category') THEN
        ALTER TABLE schedule_run DROP CONSTRAINT IF EXISTS uq_run;
        ALTER TABLE schedule_run ADD CONSTRAINT uq_run UNIQUE (schedule_id, plant_id, category, due_at);
      END IF;
    END $$""",
    # 28 Nov 2026: report emails after scheduled retrievals.
    "ALTER TABLE poll_schedule ADD COLUMN IF NOT EXISTS recipient_list_ids INTEGER[]",
    "ALTER TABLE poll_schedule ADD COLUMN IF NOT EXISTS email_since TIMESTAMP",
    # A scheduled report goes once per schedule, list and submission (resends and tests are extra rows).
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_report_email_scheduled ON report_email (schedule_id, recipient_list_id, due_at) "
    "WHERE kind = 'scheduled'",
    # Finding finished scheduled retrievals to email.
    "CREATE INDEX IF NOT EXISTS ix_run_sched_due ON schedule_run (schedule_id, due_at)",
    # 28 Nov 2026: SOAP plant APIs and simulated (fictitious) plants.
    "ALTER TABLE plant_endpoint ADD COLUMN IF NOT EXISTS protocol VARCHAR(4) NOT NULL DEFAULT 'rest'",
    "ALTER TABLE plant_endpoint ADD COLUMN IF NOT EXISTS soap_operation VARCHAR(120)",
    "ALTER TABLE plant_endpoint ADD COLUMN IF NOT EXISTS soap_action VARCHAR(300)",
    "ALTER TABLE plant_endpoint ADD COLUMN IF NOT EXISTS soap_version VARCHAR(3)",
    "ALTER TABLE plant_endpoint ADD COLUMN IF NOT EXISTS soap_namespace VARCHAR(300)",
    "ALTER TABLE raw_response ADD COLUMN IF NOT EXISTS body_format VARCHAR(4) NOT NULL DEFAULT 'json'",
    "ALTER TABLE plant ADD COLUMN IF NOT EXISTS is_simulated BOOLEAN NOT NULL DEFAULT false",
    "ALTER TABLE recipient_list ADD COLUMN IF NOT EXISTS include_simulated BOOLEAN NOT NULL DEFAULT false",
    # The SEED_MOCK_FLEET demo plants (nrt001, cen002 ..) are simulated too.
    "UPDATE plant SET is_simulated = true WHERE NOT is_simulated AND mnemonic ~ '^(nrt|cen|sth|ecs)[0-9]{3}$'",
    # 28 Nov 2026 multi-tenant roles: SAE Malaysia (super admin) owns the app, GSO sees everything,
    # plant users see only their plants. Old role names carry over: the admin becomes super admin.
    "UPDATE app_user SET role = 'super_admin' WHERE role = 'gso_admin'",
    "UPDATE app_user SET role = 'gso' WHERE role = 'gso_user'",
    "UPDATE app_user SET role = 'plant_user' WHERE role = 'lss_user'",
    # 1 Dec 2026: the Rolling report can cover 00:00 up to the retrieval from earlier stored data.
    "ALTER TABLE poll_schedule ADD COLUMN IF NOT EXISTS report_from_midnight BOOLEAN NOT NULL DEFAULT false",
]


async def init_db():
    # Serialize schema upgrades and seeding if multiple API processes start together.
    async with engine.connect() as lock:
        await lock.execute(text("SELECT pg_advisory_lock(4242)"))
        try:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
                for stmt in UPGRADES:
                    await conn.execute(text(stmt))
            await seed()
        finally:
            await lock.execute(text("SELECT pg_advisory_unlock(4242)"))


async def seed():
    cfg = get_settings()
    async with SessionLocal() as s:
        gso = (await s.execute(select(Organisation).where(Organisation.name == "GSO"))).scalar_one_or_none()
        if gso is None:
            gso = Organisation(name="GSO", type="GSO")
            s.add(gso)
            await s.flush()

        sae = (await s.execute(select(Organisation).where(Organisation.name == SAE_ORG))).scalar_one_or_none()
        if sae is None:
            sae = Organisation(name=SAE_ORG, type="SAE")
            s.add(sae)
            await s.flush()

        admin = (await s.execute(select(AppUser).where(AppUser.email == cfg.admin_email.lower()))).scalar_one_or_none()
        if not (await s.execute(select(AppUser).where(AppUser.role == SUPER_ADMIN))).first():
            if admin is None:
                s.add(AppUser(email=cfg.admin_email.lower(), name="SAE Admin", organisation_id=sae.id,
                              password_hash=hash_password(cfg.admin_password), status="active", role=SUPER_ADMIN,
                              created_at=now_local(), approved_at=now_local()))
            else:  # never lock everyone out of user management
                admin.role, admin.status = SUPER_ADMIN, "active"
        # The bootstrap admin was created under GSO before SAE Malaysia owned the app.
        if admin is not None and admin.role == SUPER_ADMIN and admin.organisation_id == gso.id:
            admin.organisation_id = sae.id
            if admin.name == "GSO Admin":
                admin.name = "SAE Admin"

        if not (await s.execute(select(Plant))).first():
            base = cfg.seed_base_url.rstrip("/")
            plants = [(m, m.upper(), None, None) for m in PILOT_PLANTS]
            for i in range(max(0, cfg.seed_mock_fleet - len(PILOT_PLANTS))):
                code, region = MOCK_REGIONS[i % len(MOCK_REGIONS)]
                n = i // len(MOCK_REGIONS) + 1
                plants.append((f"{code}{n:03d}", f"{region} Solar {n}", region, float(40 + (i * 7) % 60)))
            for m, name, region, cap in plants:
                p = Plant(mnemonic=m, name=name, region=region, capacity_mw=cap, status="live", auth_method="none",
                          polling_enabled=True, created_at=now_local(), is_simulated=region is not None)
                for cat, path in FORECAST_PATHS.items():
                    p.endpoints.append(PlantEndpoint(category=cat, url=f"{base}/{m}/{path}"))
                p.endpoints.append(PlantEndpoint(category="mmf", url=f"{base}/{m}/{MMF_PATH}", enabled=True))
                s.add(p)

        # Databases seeded before that change: turn on the two skipped MMF endpoints, unless an admin
        # has since edited them (their note would differ).
        await s.execute(text("UPDATE plant_endpoint SET enabled = true, note = NULL WHERE note = :n"),
                        {"n": OLD_MMF_SKIP_NOTE})

        if not (await s.execute(select(PollSchedule))).first():
            s.add_all(PollSchedule(name=f"{CAT_NAMES[d['category']]} {DEFAULT_SUFFIX}", plant_ids=None,
                                   categories=[d["category"]], enabled=True, updated_at=now_local(),
                                   **{k: v for k, v in d.items() if k != "category"}) for d in DEFAULT_SCHEDULES)
        # Schedules carried over from before names existed.
        for sc in (await s.execute(select(PollSchedule).where(PollSchedule.name.is_(None)))).scalars().all():
            cats = ", ".join(CAT_NAMES.get(c, c) for c in (sc.categories or [])) or "All APIs"
            if sc.plant_ids:
                mn = (await s.execute(select(Plant.mnemonic).where(Plant.id.in_(sc.plant_ids)))).scalars().all()
                sc.name = f"{cats} for {', '.join(m.upper() for m in mn)}"[:120]
            else:
                sc.name = f"{cats} (default)"
        await upgrade_default_schedules(s)
        if not (await s.execute(select(ComplianceDeadline))).first():
            s.add_all(ComplianceDeadline(plant_id=None, **d) for d in DEFAULT_DEADLINES)
        await s.commit()


async def upgrade_default_schedules(s) -> int:
    """Move seeded rev5-default schedules that nobody has changed to GSO's requirement. Returns how many."""
    new = {d["category"]: d for d in DEFAULT_SCHEDULES}
    rows = (await s.execute(select(PollSchedule).where(PollSchedule.name.like(f"% {OLD_DEFAULT_SUFFIX}")))).scalars().all()
    moved = 0
    for sc in rows:
        cat = (sc.categories or [None])[0]
        if sc.plant_ids is not None or len(sc.categories or []) != 1 or cat not in OLD_DEFAULT_TIMES:
            continue
        kind, minutes, cron = OLD_DEFAULT_TIMES[cat]
        untouched = (sc.kind == kind and (sc.interval_minutes if kind == "interval" else None) == minutes
                     and (sc.cron if kind == "cron" else None) == cron
                     and sc.window_start is None and sc.window_end is None)
        if not untouched:
            continue
        sc.kind, sc.cron, sc.interval_minutes = new[cat]["kind"], new[cat]["cron"], None
        sc.report_from_midnight = new[cat].get("report_from_midnight", False)
        sc.name = f"{CAT_NAMES[cat]} {DEFAULT_SUFFIX}"
        sc.updated_at = now_local()
        moved += 1
    # Rolling every 15 minutes -> daily 08:00 with the report from 00:00, unless an admin has saved it.
    rolling = new["rolling"]
    for sc in (await s.execute(select(PollSchedule).where(PollSchedule.name == f"{CAT_NAMES['rolling']} {DEFAULT_SUFFIX}"))).scalars().all():
        if (sc.name == f"{CAT_NAMES['rolling']} {DEFAULT_SUFFIX}" and sc.updated_by is None and sc.plant_ids is None and sc.categories == ["rolling"] and sc.kind == "cron"
                and sc.cron == OLD_ROLLING_CRON and sc.window_start is None and sc.window_end is None):
            sc.cron, sc.report_from_midnight, sc.updated_at = rolling["cron"], True, now_local()
            moved += 1
    return moved
