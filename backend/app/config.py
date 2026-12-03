from functools import lru_cache
from typing import Literal
from zoneinfo import ZoneInfo
from datetime import datetime, time

from pydantic import Field, SecretStr

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+asyncpg://gso:gso@localhost:5432/gso"
    jwt_secret: str = "change-me-in-production"
    jwt_ttl_minutes: int = 12 * 60
    # Encrypts plant API keys at rest. Set it once and keep it: changing it makes stored keys unreadable.
    # If empty, a key is derived from JWT_SECRET (fine for local use, not for production).
    plant_key_secret: str = ""
    # Bootstrap admin, created on first start if no super admin exists (SAE Malaysia).
    admin_email: str = "admin@gso.local"
    admin_password: str = "admin12345"
    # Base URL used when seeding the first 8 plants. Point it at the mock server for offline demos.
    seed_base_url: str = "https://ws3.gedine.work"
    timezone: str = "Asia/Kuala_Lumpur"
    # Site-wide MMF irradiance check, in local time. The window can cross midnight.
    mmf_night_start: time = time(20)
    mmf_night_end: time = time(5)
    mmf_night_irradiance_max: float = Field(10.0, ge=0, allow_inf_nan=False)
    scheduler_tick_seconds: int = 30
    # A due run older than this is skipped instead of executed late (e.g. after downtime).
    scheduler_catchup_minutes: int = 10
    verify_tls: bool = True
    # Polling at fleet scale (100+ plants). At most this many plant calls run at once across the
    # whole process, and at most poll_per_host at once against any one host (several plants can
    # share one host, as the 8 pilots do).
    poll_concurrency: int = 32
    poll_per_host: int = 4
    db_pool_size: int = 20
    db_max_overflow: int = 20
    # Poll now: how long the request waits for a run before handing back a run id to follow.
    poll_now_wait_s: int = 20
    poll_now_max_endpoints: int = 2500
    # Offline demo: when > 0 and the database has no plants, seed this many simulated plants
    # (spread over regions) instead of the 8 pilots. Use with SEED_BASE_URL pointing at mockplants.
    seed_mock_fleet: int = 0
    # The plant simulator (mockplants). When set, its fictitious SOAP and REST plants are added on start
    # (see simulated.py). docker compose sets it to http://mockplants:9000; it only answers with --profile mock.
    sim_base_url: str = ""
    # Report emails after scheduled retrievals. Empty SMTP_HOST = email off (emails are logged as failed).
    # Local docker compose points this at Mailpit (http://localhost:8025), which catches every email.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_security: str = "starttls"  # starttls | ssl | none
    smtp_timeout_s: int = 30
    mail_from: str = "GSO Solar Data Platform <noreply@gso.local>"
    mail_reply_to: str = ""
    # Address of the web app, for the links in emails.
    public_base_url: str = "http://localhost:8080"
    # A failed email is tried again after these minutes, then marked failed.
    email_retry_minutes: str = "1,5,15,60"
    # Wait at most this long for a scheduled retrieval's slow plants before emailing what arrived.
    email_wait_minutes: int = 45
    cors_origins: str = "http://localhost:5173,http://localhost:8080"
    bidor_mqtt_host: str = ""
    bidor_mqtt_port: int = Field(1883, ge=1, le=65535)
    bidor_mqtt_username: str = ""
    bidor_mqtt_password: SecretStr = SecretStr("")
    bidor_mqtt_tls: bool = False
    bidor_bdns_topic_root: Literal["BDNS", "LSS_BIDOR_DIS/BDNS"] = "BDNS"


@lru_cache
def get_settings() -> Settings:
    return Settings()


def tz() -> ZoneInfo:
    return ZoneInfo(get_settings().timezone)


def now_local(*, precise: bool = False) -> datetime:
    """Current Malaysia time as a naive datetime (rev5 timestamps carry no offset)."""
    local_time = datetime.now(tz()).replace(tzinfo=None)
    return local_time if precise else local_time.replace(microsecond=0)
