import { useCallback, useEffect, useRef, useState } from "react";
import { api, canOperate, setToken, getToken, ROLE_LABEL, SESSION_ENDED, User } from "./api";
import { Login, Register, ResetPassword } from "./pages/Auth";
import MqttReadings from "./pages/Mqtt";
import Fleet from "./pages/Fleet";
import PlantPage from "./pages/Plant";
import Alerts from "./pages/Alerts";
import Compliance from "./pages/Compliance";
import { AdminUsers, AdminSchedules, AdminAudit } from "./pages/Admin";
import { PlantsList, PlantForm } from "./pages/PlantsAdmin";
import Inspect from "./pages/Inspect";
import Account from "./pages/Account";
import PollNow from "./pages/PollNow";
import Reports from "./pages/Reports";
import DataQuality from "./pages/DataQuality";
import { EmailLog, RecipientLists } from "./pages/Recipients";
import Icon from "./Icon";
import { GsoMark, PlantMark, plantBrandName } from "./PlantBrand";
import { invalidatePlantIndex } from "./components";
import Tour, { HelpMenu } from "./Tour";

const THEME_KEY = "gso_theme";
function useTheme() {
  const [theme, setTheme] = useState<string>(() => document.documentElement.dataset.theme || "dark");
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try { localStorage.setItem(THEME_KEY, theme); } catch { /* ignore */ }
  }, [theme]);
  return [theme, () => setTheme(t => (t === "dark" ? "light" : "dark"))] as const;
}

function useHash() {
  const [hash, setHash] = useState(location.hash || "#/");
  useEffect(() => {
    const on = () => setHash(location.hash || "#/");
    addEventListener("hashchange", on);
    return () => removeEventListener("hashchange", on);
  }, []);
  return hash.slice(1);
}

export default function App() {
  const route = useHash();
  const [theme, toggleTheme] = useTheme();
  const mainRef = useRef<HTMLElement>(null);
  const firstRoute = useRef(true);
  // Move focus to the page content on navigation, so keyboard and screen reader users land on the new page.
  useEffect(() => {
    if (firstRoute.current) { firstRoute.current = false; return; }
    mainRef.current?.focus({ preventScroll: true });
    window.scrollTo(0, 0);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [route.split("?")[0].split("/").slice(0, 3).join("/")]);
  const [user, setUser] = useState<User | null>(null);
  const [loaded, setLoaded] = useState(false);

  const [tourUserId, setTourUserId] = useState<number | null>(null);
  const closeTour = useCallback(() => setTourUserId(null), []);

  const loadMe = useCallback(async (showTourOnLogin = false) => {
    const token = getToken();
    if (!token) { setUser(null); setLoaded(true); return; }
    try {
      const account = await api<User>("/auth/me", { cache: "no-store" });
      if (getToken() !== token) return;
      invalidatePlantIndex();
      setUser(account);
      if (showTourOnLogin) setTourUserId(account.id);
    } catch {
      if (getToken() === token) setUser(null);
    } finally {
      setLoaded(true);
    }
  }, []);
  useEffect(() => { loadMe(); }, [loadMe]);

  // Session ended (401) or the sign-in changed in another tab (log out, or log in as someone else):
  // follow it here too, instead of leaving a page that fails with "Not logged in".
  const [notice, setNotice] = useState("");
  useEffect(() => {
    const ended = () => { closeTour(); setUser(null); setNotice("Your session ended. Sign in again to carry on."); };
    const onStorage = (e: StorageEvent) => {
      if (e.key !== "gso_token" && e.key !== null) return;
      if (getToken()) loadMe();
      else { closeTour(); setUser(null); setNotice("You were signed out in another tab. Sign in again to carry on."); }
    };
    addEventListener(SESSION_ENDED, ended);
    addEventListener("storage", onStorage);
    return () => { removeEventListener(SESSION_ENDED, ended); removeEventListener("storage", onStorage); };
  }, [closeTour, loadMe]);

  if (!loaded) return null;
  const [path, query = ""] = route.split("?");
  if (path === "/forgot-password" || path === "/reset-password") {
    return <ResetPassword key={path} onReset={() => {
      closeTour();
      setToken(null);
      setUser(null);
      setNotice("Password reset. Sign in with your new password.");
      location.replace("#/login");
    }} />;
  }
  if (!user) {
    return route.startsWith("/register") ? <Register />
      : <Login notice={notice} onLogin={showTourOnLogin => { setNotice(""); loadMe(showTourOnLogin); }} />;
  }
  // isAdmin: runs the platform (super admin and GSO). Only the super admin manages users.
  const isAdmin = canOperate(user);
  const isSuper = user.role === "super_admin";
  const isGso = isAdmin;
  const organisation = user.organisation?.trim();
  const accountCompany = !organisation || organisation.toLowerCase() === "sae" ? "SAE Malaysia" : organisation;
  const [, page, arg, sub, sub2, sub3] = path.split("/");

  const assignedPlants = user.plants?.map(plant => plant.toLowerCase()) ?? [];
  const requestedPlant = page === "plant" ? arg?.toLowerCase() : undefined;
  const brandPlant = assignedPlants.length === 1 ? assignedPlants[0]
    : requestedPlant && assignedPlants.includes(requestedPlant) ? requestedPlant : undefined;
  const logoPlant = user.role === "plant_user" ? brandPlant : undefined;
  const companyName = plantBrandName(logoPlant) ?? accountCompany;

  let body;
  if (page === "plant" && arg) body = <PlantPage mnem={arg} user={user} />;
  else if (page === "attempt" && arg) body = <Inspect key={arg} id={arg} canPoll={isAdmin} />;
  else if (page === "alerts") body = <Alerts key={query} canAck={isGso} query={query} />;
  else if (page === "compliance") body = <Compliance key={query} query={query} />;
  else if (page === "account") body = <Account user={user} />;
  else if (page === "mqtt" && isAdmin) body = <MqttReadings />;
  else if (page === "reports") body = <Reports key={route} query={query} />;
  else if (page === "admin" && isAdmin && arg === "plants" && sub === "new") body = <PlantForm key="new" />;
  else if (page === "admin" && isAdmin && arg === "plants" && sub) body = <PlantForm key={sub} mnem={sub} />;
  else if (page === "admin" && isAdmin && arg === "plants") body = <PlantsList query={query} />;
  else if (page === "admin" && isAdmin && arg === "poll")
    body = sub === "runs"
      ? <PollNow key={route} runId={sub2} />
      : <PollNow key={route} plant={sub || "all"} category={sub2 || "all"} autorun={sub3 === "run"} />;
  else if (page === "admin" && isSuper && arg === "users") body = <AdminUsers me={user.id} />;
  else if (page === "admin" && isAdmin && arg === "schedules") body = <AdminSchedules />;
  else if (page === "admin" && isAdmin && arg === "audit") body = <AdminAudit />;
  else if (page === "admin" && isAdmin && arg === "data-quality") body = <DataQuality />;
  else if (page === "admin" && isAdmin && arg === "recipients")
    body = sub === "log" ? <EmailLog key={route} query={query} /> : <RecipientLists />;
  else body = <Fleet key={query} isAdmin={isAdmin} query={query} />;

  const link = (href: string, label: string, icon: string) => {
    const on = ("#" + route).startsWith(href) && (href !== "#/" || route === "/" || route.startsWith("/plant/") || route.startsWith("/attempt/"));
    return <a href={href} className={on ? "active" : ""} aria-current={on ? "page" : undefined}><Icon name={icon} />{label}</a>;
  };
  return (
    <div className="shell">
      <a className="skip" href="#main" onClick={e => { e.preventDefault(); mainRef.current?.focus(); }}>Skip to content</a>
      <header>
        <a className="brand" href="#/" aria-label={`${companyName} Solar Data Platform, home`}>
          {logoPlant ? <PlantMark key={`${user.id}:${logoPlant}`} mnemonic={logoPlant} /> : <GsoMark />}
          <span className="brand-text"><span className="brand-org" title={companyName}>{companyName}</span><span className="brand-app">Solar Data Platform</span></span>
          <span className="beta">beta</span>
        </a>
        <nav aria-label="Main">
          {link("#/", "Fleet", "grid")}
          {link("#/alerts", "Alerts", "bell")}
          {link("#/compliance", "Compliance", "shield")}
          {link("#/reports", "Reports", "table")}
          {isAdmin && link("#/mqtt", "MQTT", "table")}
          {isAdmin && <span className="nav-sep" aria-hidden="true" />}
          {isAdmin && link("#/admin/poll", "Retrieve now", "zap")}
          {isAdmin && link("#/admin/plants", "Plants", "sun")}
          {isSuper && link("#/admin/users", "Users", "users")}
          {isAdmin && link("#/admin/schedules", "Schedules", "clock")}
          {isAdmin && link("#/admin/recipients", "Email reports", "mail")}
          {isAdmin && link("#/admin/audit", "Audit", "list")}
          {isAdmin && link("#/admin/data-quality", "Data Quality", "shield")}
        </nav>
        <div className="who">
          <a className="name" href="#/account" title="Your account and password">{user.name}</a>
          {user.role && <span className="role" title={user.role === "plant_user" ? `Plants: ${(user.plants || []).map(p => p.toUpperCase()).join(", ") || "none assigned"}` : undefined}>
            {ROLE_LABEL[user.role] || user.role}{user.role === "plant_user" && user.plants?.length ? ` · ${user.plants.length <= 3 ? user.plants.map(p => p.toUpperCase()).join(", ") : `${user.plants.length} plants`}` : ""}</span>}
          <button className="ghost theme-btn" onClick={toggleTheme} aria-label={theme === "dark" ? "Switch to light theme" : "Switch to dark theme"}
            title={theme === "dark" ? "Light theme" : "Dark theme"}><Icon name={theme === "dark" ? "sun" : "moon"} /></button>
          <HelpMenu onTour={() => setTourUserId(user.id)} />
          <button className="ghost" onClick={() => { closeTour(); setToken(null); setUser(null); setNotice(""); location.hash = "#/login"; }}><Icon name="logout" />Log out</button>
        </div>
      </header>
      <main id="main" ref={mainRef} tabIndex={-1} key={`${user.id}:${user.role}:${user.plants?.join(",")}`}>{body}</main>
      {tourUserId === user.id && <Tour key={user.id} user={user} isAdmin={isAdmin} isSuper={isSuper} isGso={isGso} onClose={closeTour} />}
    </div>
  );
}
