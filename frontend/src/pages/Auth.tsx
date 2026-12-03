import { useState } from "react";
import { api, ApiError, setToken } from "../api";
import { emailFormat, useFieldFeedback } from "../fieldFeedback";
import Icon, { Spinner } from "../Icon";

/** Frame shared by sign-in and registration. */
function AuthShell({ children }: { children: React.ReactNode }) {
  return (
    <div className="auth">
      <div className="auth-frame">
        <aside className="auth-brand">
          <div className="auth-plate"><img className="auth-logo" src="/brand/sae-logo.png" alt="SAE Malaysia" width={461} height={219} /></div>
          <div className="auth-pitch">
            <h2>Solar Data Platform</h2>
            <p>Forecast and MMF data from every Large Scale Solar plant, collected, checked against the web service spec and kept in one place.</p>
            <ul>
              <li>Rolling, day-ahead, week-ahead and four-month forecasts</li>
              <li>Live MMF with compliance checks and alerts</li>
              <li>Reports and CSV export for each plant</li>
            </ul>
          </div>
          <p className="auth-foot">SAE Malaysia</p>
        </aside>
        <div className="auth-main">
          <div className="auth-plate auth-plate-sm"><img className="auth-logo" src="/brand/sae-logo.png" alt="SAE Malaysia" width={461} height={219} /></div>
          {children}
        </div>
      </div>
    </div>
  );
}

export function Login({ onLogin, notice = "" }: { onLogin: (showTourOnLogin: boolean) => void; notice?: string }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async (e: React.FormEvent) => {
    e.preventDefault(); setErr(""); setBusy(true);
    try {
      const r = await api<{ token: string; show_tour_on_login: boolean }>("/auth/login", { method: "POST", body: { email, password } });
      setToken(r.token);
      // Back to the page the user was on when the session ended (not the login or register page).
      if (/^#\/(login|register)?$/.test(location.hash) || !location.hash) location.hash = "#/";
      onLogin(r.show_tour_on_login === true);
    } catch (x: any) { setErr(x.message); }
    setBusy(false);
  };
  return (
    <AuthShell>
      <form className="auth-form" onSubmit={submit}>
        <div><h1>Sign in</h1><p className="muted">Use your work account for the GSO Solar Data Platform.</p></div>
        {notice && !err && <div className="notice-box" role="status">{notice}</div>}
        <div className="login-fields">
          <label className="login-field login-field-email">
            <span className="sr-only">Email</span>
            <Icon name="mail" />
            <input type="email" name="email" placeholder="Email" autoComplete="username"
              value={email} onChange={e => setEmail(e.target.value)} required autoFocus />
          </label>
          <label className="login-field login-field-password">
            <span className="sr-only">Password</span>
            <Icon name="lock" />
            <input type="password" name="password" placeholder="Password" autoComplete="current-password"
              value={password} onChange={e => setPassword(e.target.value)} required />
          </label>
        </div>
        {err && <div className="error" role="alert">{err}</div>}
        <div className="auth-recovery"><a href="#/forgot-password">Set or reset password</a></div>
        <button disabled={busy}>{busy ? <><Spinner />Signing in…</> : "Sign in"}</button>
        <p className="muted small">No account? <a href="#/register">Register</a>. SAE Malaysia approves new accounts.</p>
        <p className="muted small">Version 1.1 · 28 Nov 2026</p>
      </form>
    </AuthShell>
  );
}

export function ResetPassword({ onReset }: { onReset: () => void }) {
  const [email, setEmail] = useState("");
  const [temporaryPassword, setTemporaryPassword] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (password !== confirm) {
      setError("The passwords do not match.");
      return;
    }
    setError("");
    setBusy(true);
    try {
      await api("/auth/reset-password", {
        method: "POST", body: { email, temporary_password: temporaryPassword, password },
      });
      onReset();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not reset your password.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthShell>
      <form className="auth-form" onSubmit={submit}>
        <div><h1>Reset your password</h1>
          <p className="muted">Enter the temporary password from your Super Admin and choose a new password before signing in.</p>
        </div>
        <label>Email<input type="email" autoComplete="username" value={email} maxLength={320}
          onChange={e => setEmail(e.target.value)} required autoFocus /></label>
        <label>Temporary password<input type="password" autoComplete="current-password" value={temporaryPassword}
          onChange={e => setTemporaryPassword(e.target.value)} required /></label>
        <label>New password<input type="password" autoComplete="new-password" value={password}
          minLength={10} maxLength={200} onChange={e => setPassword(e.target.value)} required /></label>
        <label>Confirm new password<input type="password" autoComplete="new-password" value={confirm}
          minLength={10} maxLength={200} onChange={e => setConfirm(e.target.value)} required /></label>
        {error && <div className="error" role="alert">{error}</div>}
        <button disabled={busy}>{busy ? <><Spinner />Saving…</> : "Reset password"}</button>
        <p className="muted small"><a href="#/login">Back to sign in</a></p>
      </form>
    </AuthShell>
  );
}


export function Register() {
  const [f, setF] = useState({ name: "", email: "", company: "", company_type: "LSS" });
  const [err, setErr] = useState("");
  const [done, setDone] = useState("");
  const [busy, setBusy] = useState(false);
  const feedback = useFieldFeedback();
  const set = (name: keyof typeof f) => (event: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => {
    setF(current => ({ ...current, [name]: event.target.value }));
    feedback.clear(name);
  };

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (busy) return;
    setErr("");
    const name = f.name.trim(), email = f.email.trim(), company = f.company.trim();
    const errors: Record<string, string> = {};
    if (name.length < 2) errors.name = name ? "Use at least two characters." : "Enter your full name.";
    if (!emailFormat.test(email)) errors.email = email ? "Enter a valid work email address." : "Enter your work email.";
    if (company.length < 2) errors.company = company ? "Use at least two characters." : "Enter your company name.";
    if (feedback.show(errors)) return;

    setBusy(true);
    try {
      const result = await api<{ message: string }>("/auth/register", { method: "POST", body: { ...f, name, email, company } });
      setDone(result.message);
    } catch (error) {
      if (error instanceof ApiError && error.status === 409) feedback.show({ email: error.message });
      else if (!feedback.fromServer(error, Object.keys(f)))
        setErr(error instanceof Error ? error.message : "Could not submit registration.");
    } finally {
      setBusy(false);
    }
  }

  if (done) return (
    <AuthShell><div className="auth-form"><h1>Registration received</h1><p>{done}</p><a href="#/login">Back to sign in</a></div></AuthShell>
  );
  return (
    <AuthShell>
      <form className="auth-form" noValidate onSubmit={submit}>
        <div><h1>Create an account</h1><p className="muted">For GSO staff and LSS plant operators. A Super Admin will issue a temporary password after approving your request.</p></div>
        <label>Full name<input {...feedback.field("name")} autoComplete="name" maxLength={200} value={f.name} onChange={set("name")} required />
          {feedback.message("name")}</label>
        <label>Work email<input {...feedback.field("email")} type="email" autoComplete="email" maxLength={320} value={f.email} onChange={set("email")} required />
          {feedback.message("email")}</label>
        <label>Company<input {...feedback.field("company")} autoComplete="organization" maxLength={200} value={f.company} onChange={set("company")} required />
          {feedback.message("company")}</label>
        <label>Organisation type
          <select {...feedback.field("company_type")} value={f.company_type} onChange={set("company_type")}>
            <option value="LSS">LSS plant operator</option>
            <option value="GSO">GSO</option>
          </select>
          {feedback.message("company_type")}
        </label>
        {err && <div className="error" role="alert">{err}</div>}
        <button type="submit" disabled={busy}>{busy ? <><Spinner />Registering…</> : "Register"}</button>
        <p className="muted small"><a href="#/login">Back to sign in</a></p>
      </form>
    </AuthShell>
  );
}
