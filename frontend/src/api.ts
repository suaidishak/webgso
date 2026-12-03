export type User = {
  id: number; email: string; name: string; role: string | null; status: string;
  organisation: string | null; organisation_type: string | null; plants: string[] | null;
  phone?: string | null; company_address?: string | null;
  created_at?: string; approved_at?: string | null; last_login_at?: string | null; show_tour?: boolean;
};

/** super_admin: SAE Malaysia, owns the app and manages users. gso: sees every plant and runs the platform.
    plant_user: sees only their assigned plants, read-only. */
export const ROLE_LABEL: Record<string, string> = { super_admin: "Super admin", gso: "GSO", plant_user: "Plant user" };
export const canOperate = (u: User | null) => u?.role === "super_admin" || u?.role === "gso";

const KEY = "gso_token";
export const SESSION_ENDED = "gso:session-ended";
export const getToken = () => { try { return localStorage.getItem(KEY); } catch { return null; } };
export const setToken = (t: string | null) => {
  try { t ? localStorage.setItem(KEY, t) : localStorage.removeItem(KEY); } catch { /* ignore */ }
};

export class ApiError extends Error {
  constructor(public status: number, msg: string, public fields: Record<string, string> = {}) { super(msg); }
}

export async function api<T = any>(path: string, opts: { method?: string; body?: unknown; cache?: RequestCache; file?: File } = {}): Promise<T> {
  const headers: Record<string, string> = { "content-type": opts.file ? "application/octet-stream" : "application/json" };
  const t = getToken();
  if (t) headers.authorization = `Bearer ${t}`;
  const res = await fetch(`/api/v1${path}`, {
    method: opts.method || "GET", headers, cache: opts.cache, body: opts.file ?? (opts.body === undefined ? undefined : JSON.stringify(opts.body)),
  });
  // The session is gone (expired, disabled, or logged out in another tab): drop it and let the app show
  // the sign-in screen, which returns to this page afterwards. Wrong-password logins are not affected.
  if (res.status === 401 && getToken() === t && !path.startsWith("/auth/login")) {
    setToken(null);
    window.dispatchEvent(new Event(SESSION_ENDED));
  }
  const data = res.headers.get("content-type")?.includes("json") ? await res.json() : null;
  if (!res.ok) {
    const d = data?.detail;
    const fields: Record<string, string> = {};
    const issues = Array.isArray(d) ? d.map((issue: { loc?: (string | number)[]; msg?: string; type?: string }) => {
      const path = issue.loc?.[0] === "body" ? issue.loc.slice(1) : [];
      const field = path.join(".");
      const message = issue.type === "missing" || issue.type === "string_too_short" && typeof issue.msg === "string"
        && issue.msg.includes("at least 1 character") ? "This field is required."
        : issue.msg?.replace(/^Value error, /, "") ?? "Invalid value.";
      if (field) fields[field] ??= message;
      return field ? field.replace(/_/g, " ") + " · " + message : message;
    }) : null;
    throw new ApiError(res.status, typeof d === "string" ? d : issues?.join(", ") || res.statusText, fields);
  }
  return data as T;
}

export const fmt = (s?: string | null) => (s ? s.replace("T", " ").slice(0, 16) : "—");
export const MMF_REPORT_INTERVALS = [5, 10, 30, 60];
export const mmfIntervalLabel = (n: number) => `${n === 60 ? "1 hour" : `${n} minutes`} · ${1440 / n} periods/day`;

export const CATS = ["rolling", "dayahead", "weekahead", "fourmonthsahead", "mmf"] as const;
export const CAT_LABEL: Record<string, string> = {
  rolling: "Rolling", dayahead: "Day-ahead", weekahead: "Week-ahead", fourmonthsahead: "4-months", mmf: "MMF",
};

/** Download a file from the API with the user's token (a plain link can't send the Authorization header). */
export async function download(path: string, fallbackName = "export.csv") {
  const headers: Record<string, string> = {};
  const t = getToken();
  if (t) headers.authorization = `Bearer ${t}`;
  const res = await fetch(`/api/v1${path}`, { headers });
  if (!res.ok) {
    let msg = res.statusText;
    try { const d = await res.json(); if (typeof d?.detail === "string") msg = d.detail; } catch { /* not JSON */ }
    throw new ApiError(res.status, msg);
  }
  const name = /filename="([^"]+)"/.exec(res.headers.get("content-disposition") || "")?.[1] || fallbackName;
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url; a.download = name;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}
