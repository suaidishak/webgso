"""Latest Bidor measurements from explicitly subscribed MQTT topics."""
import json
import math
from datetime import datetime, timezone
from threading import Lock

import paho.mqtt.client as mqtt

from .config import Settings

WEATHER_FEEDS = ("LSS_BIDOR_30MW-NEDA", "LSS_BIDOR_DIS")
STATIONS = tuple("Weather_Station_SAE" + (f"_{number}" if number else "") for number in range(4))
BDNS_METRICS = ("total_yield", "CO2_reduction", "tree", "coal", "total_income")
MAX_TOPICS = 600
STALE_AFTER_SECONDS = 900


def topic_parts(topic: str, bdns_root: str) -> tuple[str, str, str]:
    source, separator, metric = topic.rpartition("/")
    if separator and source == bdns_root and metric in BDNS_METRICS:
        return bdns_root, "", metric
    feed, separator, station = source.partition("/")
    if separator and feed in WEATHER_FEEDS and station in STATIONS and 1 <= len(metric) <= 150:
        return feed, station, metric
    raise ValueError("Topic is outside the configured Bidor measurements")


def parse_reading(topic: str, raw: bytes, retained: bool, bdns_root: str) -> dict:
    source, station, parameter = topic_parts(topic, bdns_root)
    if len(raw) > 16384:
        raise ValueError("MQTT message too large")
    payload = json.loads(raw)
    if not isinstance(payload, dict) or payload.get("type") != "MeasureValue":
        raise ValueError("Expected a MeasureValue object")
    value, timestamp, unit = payload.get("value"), payload.get("timestamp"), payload.get("unit")
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError("Expected a finite numeric value")
    if not isinstance(timestamp, str) or not 1 <= len(timestamp) <= 200:
        raise ValueError("Expected source timestamp")
    if not isinstance(unit, str) or len(unit) > 100:
        raise ValueError("Expected measurement unit")
    return {
        "topic": topic, "source": source, "station": station, "parameter": parameter,
        "value": value, "unit": unit, "measured_at": timestamp, "retained": retained,
        "received_at": datetime.now(timezone.utc),
    }


class BidorSubscriber:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.lock = Lock()
        self.readings: dict[str, dict] = {}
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
        topics = [(f"{feed}/{station}/+", 0) for feed in WEATHER_FEEDS for station in STATIONS]
        topics.extend((f"{self.settings.bidor_bdns_topic_root}/{metric}", 0) for metric in BDNS_METRICS)
        self._status("subscribing")
        result, _ = client.subscribe(topics)
        if result != mqtt.MQTT_ERR_SUCCESS:
            self._status("subscription_rejected")

    def _subscribed(self, _client, _userdata, _mid, reasons, _properties) -> None:
        failed = sum(reason.is_failure for reason in reasons)
        self._status("subscription_rejected" if failed == len(reasons) else
                     "partial_subscription" if failed else "connected")

    def _received(self, _client, _userdata, message) -> None:
        try:
            row = parse_reading(message.topic, message.payload, message.retain, self.settings.bidor_bdns_topic_root)
        except (ValueError, OverflowError, RecursionError):
            return
        with self.lock:
            prior = self.readings.get(message.topic)
            # A broker's retained snapshot must not overwrite a live reading received earlier in this process.
            if prior is not None and not prior["retained"] and row["retained"]:
                return
            if prior is None and len(self.readings) >= MAX_TOPICS:
                return
            self.readings[message.topic] = row
            if not row["retained"]:
                self.last_live_received_at = row["received_at"]

    def snapshot(self) -> dict:
        with self.lock:
            rows = list(self.readings.values())
            status = self.status
            last_live = self.last_live_received_at
        if status == "connected":
            if last_live is not None:
                age = (datetime.now(timezone.utc) - last_live).total_seconds()
                status = "receiving" if age <= STALE_AFTER_SECONDS else "stale"
            elif rows:
                status = "retained_only"
        return {
            "status": status,
            "last_live_received_at": last_live,
            "rows": sorted(rows, key=lambda row: (row["source"], row["station"], row["parameter"])),
        }
