import { FormEvent, useEffect, useRef, useState } from "react";
import { api } from "../api";
import Icon, { Skeleton } from "../Icon";
import { useFieldFeedback } from "../fieldFeedback";
import "./data-quality.css";

type ApiType = "ddq" | "mmf";
type Rule = {
  id: number; code: string; name: string; api_type: ApiType; parameter: string; description: string;
  minimum: number | null; maximum: number | null; check_missing: boolean; enabled: boolean;
};
type FixedRule = Pick<Rule, "code" | "name" | "api_type" | "parameter" | "enabled" | "description"> & {
  condition: string; action: string; category: string;
};
type Rules = { fixed: FixedRule[]; configured: Rule[] };

const path = "/admin/data-quality";
const emptyRule = (api_type: ApiType): Rule => ({
  id: 0, code: "", name: "", api_type, parameter: "*", description: "",
  minimum: null, maximum: null, check_missing: true, enabled: true,
});

function RuleDialog({ rule, close, saved }: { rule: Rule; close: () => void; saved: (rule: Rule) => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  const [form, setForm] = useState(rule);
  const [minimum, setMinimum] = useState(rule.minimum?.toString() ?? "");
  const [maximum, setMaximum] = useState(rule.maximum?.toString() ?? "");
  const [useMin, setUseMin] = useState(rule.minimum !== null);
  const [useMax, setUseMax] = useState(rule.maximum !== null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const feedback = useFieldFeedback();
  const patch = (fields: Partial<Rule>) => setForm(current => ({ ...current, ...fields }));

  useEffect(() => {
    const dialog = ref.current;
    dialog?.showModal();
    return () => dialog?.close();
  }, []);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setError("");
    const errors: Record<string, string> = {};
    if (!form.name.trim()) errors.name = "Enter the rule name.";
    if (!form.parameter.trim()) errors.parameter = "Enter a field name or * for all fields.";
    if (useMin && !minimum.trim()) errors.minimum = "Enter a minimum value.";
    if (useMax && !maximum.trim()) errors.maximum = "Enter a maximum value.";
    if (feedback.show(errors)) return;
    setBusy(true);
    const body = { ...form, minimum: useMin ? Number(minimum) : null, maximum: useMax ? Number(maximum) : null };
    try {
      const result = await api<Rule>(rule.id ? path + "/" + rule.id : path, { method: rule.id ? "PUT" : "POST", body });
      saved(result);
    } catch (err) {
      if (!feedback.fromServer(err, ["name", "parameter", "minimum", "maximum"]))
        setError(err instanceof Error ? err.message : "The rule could not be saved.");
      setBusy(false);
    }
  }

  return (
    <dialog className="dq-dialog" ref={ref} aria-labelledby="dq-dialog-title" onCancel={event => {
      event.preventDefault();
      if (!busy) close();
    }}>
      <form onSubmit={submit} noValidate>
        <div className="dq-dialog-head">
          <div className="dq-dialog-title">
            <span className="dq-emblem"><Icon name={rule.id ? "shield" : "plus"} /></span>
            <div><h2 id="dq-dialog-title">{rule.id ? "Edit rule" : "Create rule"}</h2>
              <p className="muted">{rule.id ? rule.code : "Choose the data and checks for this rule."}</p>
            </div>
          </div>
          <button type="button" className="ghost dq-close" aria-label="Close" onClick={close} disabled={busy}><Icon name="x" /></button>
        </div>
        <div className="dq-fields">
          <label className="field"><span>Rule name</span>
            <input {...feedback.field("name")} required maxLength={120} placeholder="e.g. Ambient temperature limits" autoFocus value={form.name} onChange={e => { patch({ name: e.target.value }); feedback.clear("name"); }} />
            {feedback.message("name")}
          </label>
          <label className="field"><span>API type</span>
            <select value={form.api_type} onChange={e => { patch({ api_type: e.target.value as ApiType, parameter: "*" }); feedback.clear("parameter"); }}>
              <option value="ddq">DDQ</option><option value="mmf">MMF</option>
            </select>
          </label>
          <label className="field dq-full"><span>Field / parameter</span>
            <input {...feedback.field("parameter")} required maxLength={100} value={form.parameter} onChange={e => { patch({ parameter: e.target.value }); feedback.clear("parameter"); }} />
            {feedback.message("parameter")}
            <small className="muted">{form.api_type === "ddq" ? "Use ForecastValue or *." : "Use an MMF API name, such as AmbientTemp, or * for all parameters."}</small>
          </label>
          <label className="field dq-full"><span>Description (optional)</span>
            <textarea rows={2} maxLength={1000} value={form.description} onChange={e => patch({ description: e.target.value })} />
          </label>
          <fieldset className="dq-checks dq-full">
            <legend>Checks to apply</legend>
            <div className="dq-check">
              <label><input type="checkbox" checked={useMin} onChange={e => { setUseMin(e.target.checked); feedback.clear("minimum"); }} /> Minimum threshold</label>
              <div className="dq-threshold-field"><input {...feedback.field("minimum")} type="number" step="any" aria-label="Minimum value" disabled={!useMin} required={useMin} value={minimum} onChange={e => { setMinimum(e.target.value); feedback.clear("minimum"); }} />{feedback.message("minimum")}</div>
            </div>
            <div className="dq-check">
              <label><input type="checkbox" checked={useMax} onChange={e => { setUseMax(e.target.checked); feedback.clear("maximum"); }} /> Maximum threshold</label>
              <div className="dq-threshold-field"><input {...feedback.field("maximum")} type="number" step="any" aria-label="Maximum value" disabled={!useMax} required={useMax} value={maximum} onChange={e => { setMaximum(e.target.value); feedback.clear("maximum"); }} />{feedback.message("maximum")}</div>
            </div>
            <div className="dq-check"><label><input type="checkbox" checked={form.check_missing} onChange={e => patch({ check_missing: e.target.checked })} /> Missing / null data</label></div>
          </fieldset>
          <label className="dq-check dq-enable dq-full"><input type="checkbox" checked={form.enabled} onChange={e => patch({ enabled: e.target.checked })} />
            <span>Activate this rule <small className="muted">Apply it when the next matching template report is generated.</small></span>
          </label>
          {error && <div className="error dq-full" role="alert">{error}</div>}
        </div>
        <div className="dq-dialog-actions">
          <button type="button" className="ghost" onClick={close} disabled={busy}>Cancel</button>
          <button type="submit" className="dq-primary" disabled={busy}>{busy ? "Saving…" : "Save rule"}</button>
        </div>
      </form>
    </dialog>
  );
}

function FixedRuleDialog({ rule, close, saved }: { rule: FixedRule; close: () => void; saved: (rule: FixedRule) => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  const [name, setName] = useState(rule.name);
  const [description, setDescription] = useState(rule.description);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const feedback = useFieldFeedback();

  useEffect(() => {
    const dialog = ref.current;
    dialog?.showModal();
    return () => dialog?.close();
  }, []);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setError("");
    if (feedback.show(name.trim() ? {} : { name: "Enter the display name." })) return;
    setBusy(true);
    try {
      const updated = await api<FixedRule>(path + "/fixed/" + encodeURIComponent(rule.code), {
        method: "PUT", body: { name, description },
      });
      saved(updated);
    } catch (err) {
      if (!feedback.fromServer(err, ["name", "parameter", "minimum", "maximum"]))
        setError(err instanceof Error ? err.message : "The rule could not be saved.");
      setBusy(false);
    }
  }

  return (
    <dialog className="dq-dialog" ref={ref} aria-labelledby="dq-fixed-title" onCancel={event => {
      event.preventDefault();
      if (!busy) close();
    }}>
      <form onSubmit={submit} noValidate>
        <div className="dq-dialog-head">
          <div className="dq-dialog-title">
            <span className="dq-emblem"><Icon name="shield" /></span>
            <div><h2 id="dq-fixed-title">Edit fixed rule</h2><p className="muted">{rule.code}</p></div>
          </div>
          <button type="button" className="ghost dq-close" aria-label="Close" onClick={close} disabled={busy}><Icon name="x" /></button>
        </div>
        <div className="dq-fields">
          <label className="field dq-full"><span>Display name</span>
            <input {...feedback.field("name")} required maxLength={120} autoFocus value={name} onChange={e => { setName(e.target.value); feedback.clear("name"); }} />
            {feedback.message("name")}
          </label>
          <label className="field dq-full"><span>Operator note (optional)</span>
            <textarea rows={2} maxLength={1000} value={description} onChange={e => setDescription(e.target.value)} />
          </label>
          <div className="dq-full dq-fixed-detail">
            <p><b>System validation condition</b></p>
            <p className="muted">{rule.condition}</p>
          </div>
          {error && <div className="error dq-full" role="alert">{error}</div>}
        </div>
        <div className="dq-dialog-actions">
          <button type="button" className="ghost" onClick={close} disabled={busy}>Cancel</button>
          <button type="submit" className="dq-primary" disabled={busy}>{busy ? "Saving…" : "Save rule"}</button>
        </div>
      </form>
    </dialog>
  );
}

function checks(rule: Rule) {
  return [
    rule.minimum === null ? null : "Below " + rule.minimum,
    rule.maximum === null ? null : "Above " + rule.maximum,
    rule.check_missing ? "Missing or null" : null,
  ].filter(Boolean).join(" · ");
}

const issueTones: Record<string, string> = {
  "Missing Value": "missing", "Duplicate Data": "duplicate", "Invalid Interval": "interval",
  "Out of Range": "range", "Unexpected Value": "unexpected", "Range / Missing": "range",
};

export default function DataQuality() {
  const [data, setData] = useState<Rules>();
  const [error, setError] = useState("");
  const [tab, setTab] = useState<ApiType>("ddq");
  const [search, setSearch] = useState("");
  const [editing, setEditing] = useState<Rule | FixedRule>();
  const [notice, setNotice] = useState("");
  useEffect(() => {
    let live = true;
    api<Rules>(path).then(result => { if (live) setData(result); })
      .catch(err => { if (live) setError(err.message); });
    return () => { live = false; };
  }, []);

  function saved(rule: Rule | FixedRule) {
    setData(current => {
      if (!current) return current;
      if (!("id" in rule)) {
        return { ...current, fixed: current.fixed.map(item => item.code === rule.code ? rule : item) };
      }
      const found = current.configured.some(item => item.id === rule.id);
      const configured = found ? current.configured.map(item => item.id === rule.id ? rule : item) : [...current.configured, rule];
      return { ...current, configured };
    });
    setTab(rule.api_type);
    setSearch("");
    setNotice(rule.name + " saved.");
    setEditing(undefined);
  }

  const rules = [
    ...(data?.configured ?? []).map(rule => ({
      ...rule, editable: rule, condition: checks(rule), action: "List in Anomaly Report",
      category: !rule.check_missing ? "Out of Range" : rule.minimum === null && rule.maximum === null ? "Missing Value" : "Range / Missing",
    })),
    ...(data?.fixed ?? []).map(rule => ({ ...rule, editable: rule })),
  ];
  const current = rules.filter(rule => rule.api_type === tab);
  const query = search.trim().toLowerCase();
  const displayed = current.filter(rule => [rule.code, rule.name, rule.parameter, rule.category]
    .some(value => value.toLowerCase().includes(query)));
  const summary = [
    { label: "Total rules", icon: "list", count: rules.length, tone: "total" },
    { label: "Fixed rules", icon: "lock", count: data?.fixed.length, tone: "fixed" },
    { label: "Configured rules", icon: "table", count: data?.configured.length, tone: "custom" },
    { label: "Active rules", icon: "check", count: rules.filter(rule => rule.enabled).length, tone: "active" },
  ];

  function openRule(rule: Rule | FixedRule) {
    setNotice("");
    setEditing(rule);
  }

  return (
    <section className="dq-page">
      <div className="dq-heading">
        <span className="dq-emblem"><Icon name="shield" /></span>
        <div>
          <h1>Data Quality Rules</h1>
          <p className="muted">Review and manage validation checks for DDQ and MMF reports.</p>
        </div>
        {data && <button className="dq-primary" onClick={() => openRule(emptyRule(tab))}>
          <Icon name="plus" /> Create configured rule
        </button>}
      </div>
      {error && <div className="error" role="alert">{error}</div>}
      {!data && !error && <Skeleton rows={5} />}
      {data && <>
        <dl className="dq-summary" aria-label="Rule summary">
          {summary.map(item => <div className={"dq-stat dq-stat-" + item.tone} key={item.label}>
            <dt>{item.label}</dt><dd>{item.count}</dd>
            <span className="dq-stat-icon" aria-hidden="true"><Icon name={item.icon} /></span>
          </div>)}
        </dl>
        <div className="dq-panel">
          <div className="dq-toolbar">
            <div>
              <h2>Validation rules</h2>
              <p className="muted">Configured checks flag values in the report’s Anomaly Report sheet.</p>
            </div>
            {notice && <p className="dq-notice" role="status"><Icon name="check" /> {notice}</p>}
          </div>
          <div className="dq-controls">
            <div className="dq-tabs" aria-label="API type" role="group">
              {(["ddq", "mmf"] as const).map(type => <button key={type} aria-pressed={tab === type}
                onClick={() => setTab(type)}>{type.toUpperCase()} <b>{rules.filter(rule => rule.api_type === type).length}</b>
              </button>)}
            </div>
            <label className="dq-search">
              <span className="sr-only">Search rules</span>
              <input className="search" type="search" value={search} onChange={e => setSearch(e.target.value)}
                placeholder="Search by rule or parameter" />
            </label>
          </div>
          <div className="dq-table-wrap">
            <table className="dq-table" aria-label={tab.toUpperCase() + " validation rules"}>
              <thead><tr><th scope="col">Rule</th><th scope="col">Validation condition</th><th scope="col">Action</th><th scope="col">Issue category</th><th scope="col">Status / Actions</th></tr></thead>
              <tbody>
                {displayed.map(rule => <tr key={rule.code}>
                  <th scope="row">
                    <div className="dq-rule-meta"><code>{rule.code}</code><span>{"id" in rule.editable ? "Configured" : "Fixed"}</span></div>
                    <strong>{rule.name}</strong><small>{rule.parameter === "*" ? "All parameters" : rule.parameter}</small>
                  </th>
                  <td>{rule.condition}{rule.description && <small>{rule.description}</small>}</td>
                  <td>{rule.action}</td>
                  <td><span className={"dq-pill dq-issue-" + issueTones[rule.category]}>{rule.category}</span></td>
                  <td><div className="dq-row-actions">
                    <span className={"dq-pill dq-status " + (rule.enabled ? "dq-active" : "")}>{rule.enabled ? "Active" : "Inactive"}</span>
                    <button className="ghost dq-edit" aria-label={"Edit " + rule.name + " (" + rule.code + ")"}
                      onClick={() => openRule(rule.editable)}>Edit</button>
                  </div></td>
                </tr>)}
              </tbody>
            </table>
          </div>
          {displayed.length === 0 && <p className="dq-empty muted">No matching rules.</p>}
          <div className="dq-results muted" aria-live="polite">{displayed.length} of {current.length} {tab.toUpperCase()} rules</div>
        </div>
      </>}
      {editing && ("id" in editing
        ? <RuleDialog rule={editing} close={() => setEditing(undefined)} saved={saved} />
        : <FixedRuleDialog rule={editing} close={() => setEditing(undefined)} saved={saved} />)}
    </section>
  );
}
