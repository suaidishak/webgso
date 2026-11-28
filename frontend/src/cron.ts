/** Plain-English reading of a 5-field cron (minute hour day month weekday), Malaysia time.
 *  Covers the shapes used for retrieval schedules; returns null for anything it can't read, so the
 *  caller shows the raw cron alone. */
const DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const MONTHS = ["", "January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

const pad = (n: number) => String(n).padStart(2, "0");
const hm = (h: number, m: number) => `${pad(h)}:${pad(m)}`;
const ordinal = (n: number) => {
  const t = n % 100;
  return n + (t >= 11 && t <= 13 ? "th" : ["th", "st", "nd", "rd"][n % 10] || "th");
};
const joinAnd = (xs: string[]) => xs.length <= 1 ? xs.join("") : `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}`;

/** "1,3-5" -> [{a:1,b:1},{a:3,b:5}]; null if not plain numbers. */
function parts(f: string, lo: number, hi: number): { a: number; b: number }[] | null {
  const out: { a: number; b: number }[] = [];
  for (const p of f.split(",")) {
    const m = /^(\d+)(?:-(\d+))?$/.exec(p);
    if (!m) return null;
    const a = Number(m[1]), b = m[2] !== undefined ? Number(m[2]) : a;
    if (a < lo || b > hi || b < a) return null;
    out.push({ a, b });
  }
  return out;
}
const step = (f: string) => { const m = /^\*\/(\d+)$/.exec(f); return m ? Number(m[1]) : null; };

function listLabel(ps: { a: number; b: number }[], name: (n: number) => string, rangeWord = "to") {
  return joinAnd(ps.map(p => p.a === p.b ? name(p.a) : `${name(p.a)} ${rangeWord} ${name(p.b)}`));
}

export function describeCron(expr: string | null | undefined): string | null {
  const f = (expr || "").trim().split(/\s+/);
  if (f.length !== 5) return null;
  const [mi, hr, dom, mon, dow] = f;

  // Time of day
  let time: string | null = null;
  const mStep = step(mi), hStep = step(hr);
  const hours = hr === "*" ? null : parts(hr, 0, 23);
  if (mi === "*" || mStep) {
    const every = mi === "*" ? "Every minute" : mStep === 1 ? "Every minute" : `Every ${mStep} minutes`;
    if (hr === "*") time = every;
    else if (hours && hours.length === 1) {
      const { a, b } = hours[0];
      time = `${every} from ${hm(a, 0)} to ${hm(b, 59)}`;
    } else return null;
  } else {
    const mins = parts(mi, 0, 59);
    if (!mins || mins.some(p => p.a !== p.b)) return null;
    const ms = mins.map(p => p.a);
    if (hr === "*") time = ms.length === 1 ? (ms[0] === 0 ? "Every hour, on the hour" : `Every hour at ${pad(ms[0])} past`)
      : `Every hour at ${joinAnd(ms.map(m => pad(m)))} past`;
    else if (hStep) time = `Every ${hStep} hours at ${joinAnd(ms.map(m => `${pad(m)} past`))}, from 00:${pad(ms[0])}`;
    else if (hours) {
      if (ms.length === 1 && hours.length === 1 && hours[0].a !== hours[0].b)
        time = `At ${hm(hours[0].a, ms[0])}, then hourly until ${hm(hours[0].b, ms[0])}`;
      else if (hours.every(p => p.a === p.b)) {
        const ts: string[] = [];
        for (const h of hours) for (const m of ms) ts.push(hm(h.a, m));
        time = `At ${joinAnd(ts)}`;
      } else return null;
    } else return null;
  }

  // Which days
  let days: string;
  const doms = dom === "*" ? null : parts(dom, 1, 31);
  const dows = dow === "*" ? null : parts(dow, 0, 7);
  if ((dom !== "*" && !doms) || (dow !== "*" && !dows)) return null;
  if (!doms && !dows) days = "every day";
  else if (dows && !doms) days = `every ${listLabel(dows, d => DAYS[d])}`;
  else if (doms && !dows) days = doms.length === 1 && doms[0].a === doms[0].b
    ? `on the ${ordinal(doms[0].a)} of the month`
    : `on the ${listLabel(doms, ordinal)} of the month`;
  else days = `on the ${listLabel(doms!, ordinal)} of the month or every ${listLabel(dows!, d => DAYS[d])}`;

  // Which months
  if (mon !== "*") {
    const ms = parts(mon, 1, 12);
    if (!ms) return null;
    const ml = listLabel(ms, m => MONTHS[m]);
    days = days === "every day" ? `every day in ${ml}` : `${days.replace(/ of the month$/, "")} in ${ml}`.replace(/^every /, "every ");
  } else if (doms) days = days.replace(/ of the month( or|$)/, " of every month$1");

  return `${time}, ${days}`;
}
