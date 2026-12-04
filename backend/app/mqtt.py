"""Latest measurements from the Bidor BDNS/MMF topic."""
import json
import math
from datetime import datetime, timezone
from threading import Lock

import paho.mqtt.client as mqtt

from .config import Settings
from .validation import MMF_PARAMETER_NAMES, MMF_SENTINELS, MMF_UNITS, mmf_range_marker

STATIONS = ("MMF1", "MMF2", "MMF3", "MMF4")
STALE_AFTER_SECONDS = 900

# The BDNS/MMF payload sends scalars in the units for these named fields.
BDNS_PARAMETERS = {
    "amb_temp": "AmbientTemp",
    "barom": "AirPressure",
    "ghi": "HorIrradiance",
    "humid": "Humidity",
    "poa": "IncIrradiance",
    "precip": "Precipitation",
    "pvtemp": "PVTemperature",
    "wd": "WindDir",
    "ws": "WindSpeed",
}


def reading_quality(parameter: str, value: object) -> dict:
    name = parameter.strip().casefold()
    code = BDNS_PARAMETERS.get(name, MMF_PARAMETER_NAMES.get(name))
    unit = MMF_UNITS.get(code) if code else None

    if value is None:
        return {"value": None, "unit": unit, "quality": "invalid", "reason": "Null reading"}
    if type(value) not in (int, float):
        return {"value": str(value)[:150], "unit": unit, "quality": "invalid", "reason": "Expected a numeric reading"}
    try:
        finite = math.isfinite(value)
    except OverflowError:
        finite = False
    if not finite:
        return {"value": str(value)[:150], "unit": unit, "quality": "invalid", "reason": "Non-finite reading"}
    if value in MMF_SENTINELS:
        return {"value": value, "unit": unit, "quality": "invalid", "reason": "Sensor placeholder value"}

    marker = mmf_range_marker(code, value, unit) if code else None
    if marker is None:
        return {"value": value, "unit": unit, "quality": "unchecked", "reason": "No MMF range configured"}
    quality, limits = marker
    return {"value": value, "unit": unit, "quality": quality, "reason": f"Allowed range {limits}"}


def parse_readings(topic: str, raw: bytes, retained: bool) -> list[dict]:
    if len(raw) > 16384:
        raise ValueError("MQTT message too large")
    payload = json.loads(raw)
    if not isinstance(payload, dict):
        raise ValueError("Expected a BDNS/MMF object")

    received_at = datetime.now(timezone.utc)
    readings = []
    for station in STATIONS:
        measurements = payload.get(station)
        if not isinstance(measurements, dict):
            continue
        for parameter, value in measurements.items():
            if 1 <= len(parameter) <= 150:
                readings.append({
                    "topic": topic, "station": station, "parameter": parameter,
                    "retained": retained, "received_at": received_at,
                    **reading_quality(parameter, value),
                })
    return readings

class BidorSubscriber:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.lock = Lock()
        self.topic = f"{settings.bidor_bdns_topic_root}/MMF"
        self.readings: list[dict] = []
        self.status = "not_configured"
        self.last_live_received_at: datetime | None = None
        self.client: mqtt.Client | None = None

    def _status(self, status: str) -> None:
        with self.lock:
            self.status = status

    def start(self) -> None:
        cfg = self.settings
        if not cfg.bidor_mqtt_host:
            return
        password = cfg.bidor_mqtt_password.get_secret_value()
        if bool(cfg.bidor_mqtt_username) != bool(password):
            self._status("configuration_error")
            return
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        if cfg.bidor_mqtt_username:
            client.username_pw_set(cfg.bidor_mqtt_username, password)
        if cfg.bidor_mqtt_tls:
            client.tls_set()
        client.on_connect = self._connected
        client.on_connect_fail = lambda _client, _userdata: self._status("unreachable")
        client.on_disconnect = lambda *_: self._status("disconnected")
        client.on_subscribe = self._subscribed
        client.on_message = self._received
        client.reconnect_delay_set(min_delay=2, max_delay=60)
        self._status("connecting")
        client.connect_async(cfg.bidor_mqtt_host, cfg.bidor_mqtt_port, keepalive=60)
        client.loop_start()
        self.client = client

    def stop(self) -> None:
        if self.client is not None:
            self.client.disconnect()
            self.client.loop_stop()
            self.client = None

    def _connected(self, client, _userdata, _flags, reason, _properties) -> None:
        if reason.is_failure:
            self._status("connection_rejected")
            return
        self._status("subscribing")
        result, _ = client.subscribe(self.topic)
        if result != mqtt.MQTT_ERR_SUCCESS:
            self._status("subscription_rejected")

    def _subscribed(self, _client, _userdata, _mid, reasons, _properties) -> None:
        self._status("connected" if reasons and not reasons[0].is_failure else "subscription_rejected")

    def _received(self, _client, _userdata, message) -> None:
        if message.topic != self.topic:
            return
        try:
            rows = parse_readings(self.topic, message.payload, message.retain)
        except (ValueError, OverflowError, RecursionError):
            return
        if not rows:
            return
        with self.lock:
            if message.retain and self.last_live_received_at is not None:
                return
            self.readings = rows
            if not message.retain:
                self.last_live_received_at = rows[0]["received_at"]

    def snapshot(self) -> dict:
        with self.lock:
            rows = self.readings
            status = self.status
            last_live = self.last_live_received_at
        if status == "connected":
            if last_live is not None:
                age = (datetime.now(timezone.utc) - last_live).total_seconds()
                status = "receiving" if age <= STALE_AFTER_SECONDS else "stale"
            elif rows:
                status = "retained_only"
        return {
            "topic": self.topic,
            "status": status,
            "last_live_received_at": last_live,
            "rows": sorted(rows, key=lambda row: (row["station"], row["parameter"])),
        }
