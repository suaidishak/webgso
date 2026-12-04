import { useEffect, useState } from "react";
import { api } from "../api";
import { Skeleton } from "../Icon";

type Reading = {
  topic: string; station: string; parameter: string;
  value: number | string | null; received_at: string; retained: boolean;
  unit?: string | null; quality?: Quality; reason?: string;
};
type Snapshot = { topic: string; status: string; last_live_received_at: string | null; rows: Reading[] };

const STATES: Record<string, { label: string; tone?: string }> = {
  not_configured: { label: "Broker not configured" },
  configuration_error: { label: "Broker configuration incomplete", tone: "red" },
  connecting: { label: "Connecting", tone: "amber" },
  subscribing: { label: "Subscribing", tone: "amber" },
  unreachable: { label: "Broker unreachable", tone: "red" },
  disconnected: { label: "Disconnected", tone: "amber" },
  connection_rejected: { label: "Broker rejected connection", tone: "red" },
  subscription_rejected: { label: "Broker rejected subscriptions", tone: "red" },
  connected: { label: "Connected · waiting for readings", tone: "amber" },
  retained_only: { label: "Connected · retained readings", tone: "amber" },
  receiving: { label: "Receiving live data", tone: "green" },
  stale: { label: "No recent live readings", tone: "amber" },
};

const malaysiaTime = new Intl.DateTimeFormat("en-MY", {
  timeZone: "Asia/Kuala_Lumpur", dateStyle: "short", timeStyle: "medium", hourCycle: "h23",
});


const STATIONS = ["MMF1", "MMF2", "MMF3", "MMF4"];
const PARAMETER_LABELS: Record<string, string> = {
  amb_temp: "Ambient temperature", barom: "Barometric pressure", ghi: "Global horizontal irradiance",
  humid: "Humidity", poa: "Plane-of-array irradiance", precip: "Precipitation",
  pvtemp: "PV module temperature", wd: "Wind direction", ws: "Wind speed",
};
const stationLabel = (station: string) => station.replace(/^MMF(\d)$/, "MMF $1");


const numbers = new Intl.NumberFormat("en-MY", { maximumFractionDigits: 4 });
const smallNumbers = new Intl.NumberFormat("en-MY", { notation: "scientific", maximumFractionDigits: 3 });
const formatValue = (value: number) => (value !== 0 && Math.abs(value) < 0.0001 ? smallNumbers : numbers).format(value);

const parameterLabel = (parameter: string) => PARAMETER_LABELS[parameter] ?? parameter;




type Quality = "invalid" | "range_issue" | "near_limit" | "within_range" | "unchecked";

const QUALITY_LABELS: Record<Quality, string> = {
  invalid: "Invalid reading",
  range_issue: "Out of range",
  near_limit: "Near limit",
  within_range: "Within range",
  unchecked: "No range rule",
};

function ReadingCell({ reading }: { reading?: Reading }) {
  if (!reading) return <td className="mqtt-missing"><span aria-label="No reading">—</span></td>;

  const quality = reading.quality ?? "unchecked";
  const value = typeof reading.value === "number" ? formatValue(reading.value) : reading.value ?? "—";
  const detail = [
    reading.value ?? "No value",
    reading.reason ?? QUALITY_LABELS[quality],
    `Received ${malaysiaTime.format(new Date(reading.received_at))} MYT`,
    reading.retained ? "Retained message" : "Stream message",
  ].join(" · ");

  return (
    <td className={`mqtt-reading mqtt-${quality}`} title={detail}>
      <span className="mqtt-value">{value}</span>
      {quality !== "within_range" && <span className="mqtt-cell-note">{QUALITY_LABELS[quality]}</span>}
    </td>
  );
}

export default function MqttReadings() {
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [error, setError] = useState("");
  const [station, setStation] = useState("");
  const [search, setSearch] = useState("");

  useEffect(() => {
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    const refresh = async () => {
      try {
        const result = await api<Snapshot>("/mqtt/readings", { cache: "no-store" });
        if (active) {
          setSnapshot(result);
          setError("");
        }
      } catch (err) {
        if (active) setError(err instanceof Error ? err.message : "Could not load MQTT readings.");
      } finally {
        if (active) timer = setTimeout(refresh, 10_000);
      }
    };
    refresh();
    return () => { active = false; clearTimeout(timer); };
  }, []);

  const rows = snapshot?.rows ?? [];
  const term = search.trim().toLowerCase();
  const stations = station ? [station] : STATIONS;
  const visible = rows.filter(row => stations.includes(row.station)
    && (!term || [row.topic, row.station, stationLabel(row.station), row.parameter, parameterLabel(row.parameter)]
      .some(text => text.toLowerCase().includes(term))));
  const parameters = [...new Map(visible.map(row => [row.parameter, row.unit]))]
    .sort(([left], [right]) => parameterLabel(left).localeCompare(parameterLabel(right)));
  const readings = new Map(visible.map(row => [JSON.stringify([row.station, row.parameter]), row]));
  const status = error ? { label: "Unable to refresh", tone: "amber" }
    : snapshot ? STATES[snapshot.status] : undefined;
  const lastLive = snapshot?.last_live_received_at;

  return (
    <section className="mqtt-page" aria-labelledby="mqtt-title">
      <div className="mqtt-header">
        <div>
          <h2 id="mqtt-title">MQTT</h2>
          <p className="muted small"><code>{snapshot?.topic ?? "BDNS/MMF"}</code> · Refreshes every 10 seconds</p>
        </div>
        {status && <span role="status" className={`badge mqtt-status ${status.tone ?? ""}`}>{status.label}</span>}
      </div>
      {error && <p className="error" role="alert">{error}</p>}

      <section className="mqtt-panel mqtt-report" aria-labelledby="mqtt-readings">
        <div className="mqtt-panel-top">
          <div>
            <h3 id="mqtt-readings">Latest MMF readings</h3>
            {snapshot && <p className="muted small">{visible.length} of {rows.length} readings</p>}
          </div>
          {lastLive && <div className="mqtt-live-time">
            <span className="muted small">Last live message</span>
            <time dateTime={lastLive}>{malaysiaTime.format(new Date(lastLive))} MYT</time>
          </div>}
        </div>
        <div className="mqtt-filters">
          <label className="field mqtt-search">
            <span>Search</span>
            <input type="search" aria-label="Search MQTT topics" placeholder="Parameter, station or topic"
              value={search} onChange={event => setSearch(event.target.value)} />
          </label>
          <label className="field">
            <span>MMF station</span>
            <select aria-label="MMF station" value={station} onChange={event => setStation(event.target.value)}>
              <option value="">All stations</option>
              {STATIONS.map(id => <option key={id} value={id}>{stationLabel(id)}</option>)}
            </select>
          </label>
        </div>
        <div className="mqtt-quality-legend" aria-label="Reading quality">
          <span className="mqtt-range_issue">Out of range / invalid</span>
          <span className="mqtt-near_limit">Near limit</span>
          <span className="mqtt-within_range">Within range</span>
        </div>
        {!snapshot && !error ? <div className="mqtt-loading"><Skeleton rows={5} /></div> : (
          parameters.length ? (
            <div className="table-wrap mqtt-readings" tabIndex={0} role="region" aria-labelledby="mqtt-readings">
              <table aria-labelledby="mqtt-readings">
                <thead><tr>
                  <th scope="col">MMF station</th>
                  {parameters.map(([parameter, unit]) => (
                    <th scope="col" key={parameter} title={parameter}>
                      {parameterLabel(parameter)}
                      {unit && <span className="mqtt-detail">{unit}</span>}
                    </th>
                  ))}
                </tr></thead>
                <tbody>
                  {stations.map(id => (
                    <tr key={id}>
                      <th scope="row">{stationLabel(id)}</th>
                      {parameters.map(([parameter]) => (
                        <ReadingCell key={parameter} reading={readings.get(JSON.stringify([id, parameter]))} />
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : <p className="muted mqtt-report-empty">
            {term ? "No readings match your search." : "No readings received yet."}
          </p>
        )}
      </section>
    </section>
  );
}
