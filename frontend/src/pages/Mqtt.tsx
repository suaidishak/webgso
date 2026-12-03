import { useEffect, useState } from "react";
import { api } from "../api";
import { Skeleton } from "../Icon";

type Reading = {
  topic: string; source: string; station: string; parameter: string;
  value: number; unit: string; measured_at: string; received_at: string; retained: boolean;
};
type Snapshot = { status: string; last_live_received_at: string | null; rows: Reading[] };

const STATES: Record<string, { label: string; tone?: string }> = {
  not_configured: { label: "Broker not configured" },
  configuration_error: { label: "Broker configuration incomplete", tone: "red" },
  connecting: { label: "Connecting", tone: "amber" },
  subscribing: { label: "Subscribing", tone: "amber" },
  unreachable: { label: "Broker unreachable", tone: "red" },
  disconnected: { label: "Disconnected", tone: "amber" },
  connection_rejected: { label: "Broker rejected connection", tone: "red" },
  subscription_rejected: { label: "Broker rejected subscriptions", tone: "red" },
  partial_subscription: { label: "Some topics unavailable", tone: "amber" },
  connected: { label: "Connected · waiting for readings", tone: "amber" },
  retained_only: { label: "Connected · retained readings", tone: "amber" },
  receiving: { label: "Receiving live data", tone: "green" },
  stale: { label: "No recent live readings", tone: "amber" },
};

const malaysiaTime = new Intl.DateTimeFormat("en-MY", {
  timeZone: "Asia/Kuala_Lumpur", dateStyle: "short", timeStyle: "medium", hourCycle: "h23",
});


const PARAMETER_LABELS: Record<string, string> = {
  total_yield: "Total yield",
  CO2_reduction: "CO₂ reduction",
  tree: "Trees",
  coal: "Coal",
  total_income: "Total income",
};

const SOURCE_LABELS: Record<string, string> = {
  "LSS_BIDOR_30MW-NEDA": "Bidor NEDA",
  LSS_BIDOR_DIS: "Bidor DIS",
  "LSS_BIDOR_DIS/BDNS": "BDNS",
  BDNS: "BDNS",
};

const numbers = new Intl.NumberFormat("en-MY", { maximumFractionDigits: 4 });
const smallNumbers = new Intl.NumberFormat("en-MY", { notation: "scientific", maximumFractionDigits: 3 });
const formatValue = (value: number) => (value !== 0 && Math.abs(value) < 0.0001 ? smallNumbers : numbers).format(value);

function measuredTime(raw: string) {
  if (!/(?:GMT|UTC)|Z$|[+-]\d{2}:?\d{2}$/i.test(raw)) return raw;
  const date = new Date(raw);
  return Number.isNaN(date.getTime()) ? raw : `${malaysiaTime.format(date)} MYT`;
}
const parameterLabel = (parameter: string) => PARAMETER_LABELS[parameter] ?? parameter;
const sourceLabel = (source: string) => SOURCE_LABELS[source] ?? source;

export default function MqttReadings() {
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [error, setError] = useState("");
  const [source, setSource] = useState("");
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
  const feeds = [...new Set(rows.map(row => row.source))];
  const term = search.trim().toLowerCase();
  const visible = rows.filter(row => (!source || row.source === source)
    && (!term || [row.topic, parameterLabel(row.parameter), sourceLabel(row.source)]
      .some(text => text.toLowerCase().includes(term))));
  const status = error ? { label: "Unable to refresh", tone: "amber" }
    : snapshot ? STATES[snapshot.status] : undefined;
  const lastLive = snapshot?.last_live_received_at;

  return (
    <section className="mqtt-page" aria-labelledby="mqtt-title">
      <div className="mqtt-header">
        <div>
          <h2 id="mqtt-title">MQTT</h2>
          <p className="muted small">LSS Bidor · Refreshes every 10 seconds</p>
        </div>
        {status && <span role="status" className={`badge mqtt-status ${status.tone ?? ""}`}>{status.label}</span>}
      </div>
      {error && <p className="error" role="alert">{error}</p>}

      <section className="mqtt-panel" aria-labelledby="mqtt-readings">
        <div className="mqtt-panel-top">
          <div>
            <h3 id="mqtt-readings">Latest readings</h3>
            {snapshot && <p className="muted small">{visible.length} of {rows.length} topics</p>}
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
            <span>Source</span>
            <select aria-label="MQTT source" value={source} onChange={event => setSource(event.target.value)}>
              <option value="">All sources</option>
              {feeds.map(feed => <option key={feed} value={feed}>{sourceLabel(feed)}</option>)}
            </select>
          </label>
        </div>
        {!snapshot && !error ? <div className="mqtt-loading"><Skeleton rows={5} /></div> : (
          <div className="table-wrap mqtt-readings">
            <table aria-labelledby="mqtt-readings">
              <thead><tr><th scope="col">Parameter</th><th scope="col" className="mqtt-number">Value</th>
                <th scope="col">Source / station</th><th scope="col">Measured at</th>
                <th scope="col">Received (MYT)</th><th scope="col">Message</th></tr></thead>
              <tbody>
                {visible.map(row => (
                  <tr key={row.topic}>
                    <td title={row.topic}><strong>{parameterLabel(row.parameter)}</strong>
                      {parameterLabel(row.parameter) !== row.parameter && <code className="mqtt-detail">{row.parameter}</code>}</td>
                    <td className="mqtt-number"><strong className="mqtt-value" title={String(row.value)}>{formatValue(row.value)}</strong>
                      {row.unit && <span className="mqtt-detail">{row.unit}</span>}</td>
                    <td><strong title={row.source}>{sourceLabel(row.source)}</strong>
                      {row.station && <span className="mqtt-detail">{row.station}</span>}</td>
                    <td className="mqtt-time" title={row.measured_at}>{measuredTime(row.measured_at)}</td>
                    <td className="mqtt-time"><time dateTime={row.received_at}>{malaysiaTime.format(new Date(row.received_at))}</time></td>
                    <td><span className={`badge ${row.retained ? "amber" : ""}`}>{row.retained ? "Retained" : "Stream"}</span></td>
                  </tr>
                ))}
                {!visible.length && <tr><td className="mqtt-empty muted" colSpan={6}>
                  {rows.length ? "No readings match the selected source or search." : "No MQTT readings received yet."}
                </td></tr>}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </section>
  );
}
