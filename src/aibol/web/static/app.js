// Cruise schedule page: one schedule.json, two views chosen by the URL hash.
//   #display        large print, next N events (N from schedule.json display_count)
//   #display?n=5    same, with N set for this screen
//   #schedule       full table of every event
//   #edit           edit the upcoming events list (edit.js)
//   #about          what the page is and how to read it (static text)
"use strict";

const DATA_URL = "schedule.json";
let data = null;
let editing = null; // from api/editing: who is editing now (null on a read-only server)
let lastFetchError = null;
let currentView = null;

// ---------- helpers ----------

function parseHash() {
  const raw = location.hash.replace(/^#/, "");
  const [view, query] = raw.split("?");
  const params = new URLSearchParams(query || "");
  return { view: ["schedule", "edit", "about"].includes(view) ? view : "display", params };
}

function displayCount() {
  const n = parseInt(parseHash().params.get("n"), 10);
  if (Number.isFinite(n) && n >= 1 && n <= 20) return n;
  return (data && data.display_count) || 3;
}

function tz() {
  return (data && data.timezone) || undefined;
}

function d(s) {
  return s ? new Date(s) : null;
}

function sameDay(a, b) {
  const f = new Intl.DateTimeFormat("en-CA", { timeZone: tz(), year: "numeric", month: "2-digit", day: "2-digit" });
  return f.format(a) === f.format(b);
}

function hm(t, zone) {
  return new Intl.DateTimeFormat("en-GB", { timeZone: zone, hour: "2-digit", minute: "2-digit", hour12: false }).format(t);
}

// Displayed event times are rounded to `round_min` minutes (from aibol.toml via schedule.json);
// the clock and data timestamps (`exact`) are not. schedule.json itself is exact.
function roundMin() {
  return (data && data.round_min) || 5;
}

function roundT(t) {
  if (!t) return t;
  const step = roundMin() * 60000;
  return new Date(Math.round(t.getTime() / step) * step);
}

function local(t, withDay = true, exact = false) {
  if (!t) return "";
  if (!exact) t = roundT(t);
  const time = hm(t, tz());
  if (!withDay || sameDay(t, new Date())) return time;
  const day = new Intl.DateTimeFormat("en-US", { timeZone: tz(), weekday: "short" }).format(t);
  return `${day} ${time}`;
}

function utc(t, exact = false) {
  if (!t) return "";
  if (!exact) t = roundT(t);
  const day = new Intl.DateTimeFormat("en-GB", { timeZone: "UTC", day: "2-digit", month: "short" }).format(t);
  return `${day} ${hm(t, "UTC")}Z`;
}

function until(t, now = new Date()) {
  const step = roundMin();
  const exact = Math.round((t - now) / 60000);
  if (exact <= 0) return "now";
  const min = Math.round(exact / step) * step;
  if (min <= 0) return `in < ${step} min`;
  if (min < 60) return `in ${min} min`;
  const h = Math.floor(min / 60), m = min % 60;
  if (h >= 24) return `in ${Math.floor(h / 24)} d ${h % 24} h`;
  return m ? `in ${h} h ${m} min` : `in ${h} h`;
}

// "14:20 by Ann" / "14:20 (by hand)": when the published events list last changed.
function lastEdit() {
  const p = (data && data.plan) || {};
  if (!p.edited_at) return "";
  return `${local(d(p.edited_at), true, true)} ${p.edited_by ? `by ${p.edited_by}` : "(by hand)"}`;
}

function ago(seconds) {
  if (seconds == null) return "never";
  const m = Math.round(seconds / 60);
  if (m < 1) return "just now";
  if (m < 60) return `${m} min ago`;
  const h = Math.floor(m / 60);
  return h < 24 ? `${h} h ${m % 60} min ago` : `${Math.floor(h / 24)} d ago`;
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
}

function eventName(e, short = false) {
  if (e.kind === "arrive") return "Arrive";
  if (e.kind === "depart") return "Depart";
  if (e.kind === "cruise-start") return "Depart (cruise start)";
  if (e.kind === "cruise-end") return "Arrive (cruise end)";
  const name = (short && SHORT_NAMES[e.activity]) || e.activity || "";
  return e.tow ? `${name} ${towLine(e.tow)}` : name;
}

// A tow's line: "L11 → L6", "L8 toward L1" when predicted to stop on time before
// reaching its end station, or "at L8" for a tow that ends where it started.
function towLine(t) {
  if (!t.end_station) return `at ${t.start_station}`;
  const short = t.ended_by && !t.reaches_end_station;
  return `${t.start_station} ${short ? "toward" : "→"} ${t.end_station}`;
}

// A tow's handling and time in the water, for the notes column.
function towTimes(e) {
  const t = e.tow;
  if (!t || !t.in_water) return "";
  const why = { time: "stops at its end time", length: "stops after its planned length" }[t.ended_by];
  return `in the water ${local(d(t.in_water))}–${local(d(t.out_of_water))}` +
    ` (deploy ${t.deploy_min} min, recover ${t.recover_min} min)` + (why ? `; ${why}` : "");
}

// Cruise start and end (Depart and Arrive rows in the events list); days apart, so dated.
function dated(t) {
  if (!t) return "";
  t = roundT(t);
  const day = new Intl.DateTimeFormat("en-GB", { timeZone: tz(), weekday: "short", day: "numeric", month: "short" }).format(t);
  return `${day} ${hm(t, tz())}`;
}

function cruiseStartText(s) {
  const planned = s.planned ? `planned ${dated(d(s.planned))}` : "no planned time";
  const left = s.actual ? ` · left ${dated(d(s.actual))}` : s.departed ? " · departed" : "";
  return `${s.station}, ${planned}${left}`;
}

function lateText(e) {
  if (e.late_min == null) return "";
  const h = Math.abs(e.late_min) / 60;
  const amount = h >= 1 ? `${h.toFixed(1)} h` : `${Math.round(Math.abs(e.late_min))} min`;
  return e.late ? `${amount} late` : e.late_min < 0 ? `${amount} early` : "on time";
}

// {text, late} for the cruise end: "~Sun 10 Jan 14:30 · planned 12:00 · 2.5 h late".
function cruiseEndText(e, withRange = true) {
  if (e.state === "done" || e.state === "skip") return { text: `${e.station}, arrived`, late: false };
  const parts = [];
  if (e.start) {
    let pred = `~${dated(d(e.start))}`;
    if (withRange && e.start_p10) pred += ` (${dated(d(e.start_p10))} – ${dated(d(e.start_p90))})`;
    else if (e.label) pred += ` (${e.label})`;
    parts.push(pred);
  }
  if (e.planned) parts.push(`planned ${dated(d(e.planned))}`);
  const late = e.start && e.planned ? lateText(e) : "";
  if (late) parts.push(late);
  return { text: parts.join(" · ") || "no prediction", late: !!e.late };
}

// Share of deadline runs that do an event: "30%".
function pct(share) {
  return `${Math.round(share * 100)}%`;
}

// An event is likely dropped when fewer than half of the deadline runs do it.
function dropped(e) {
  return e.fits_share != null && e.fits_share < 0.5 && (e.state === "pending" || e.state === "in_progress");
}

// {text, late} for the deadline summary, or null without a planned arrival.
function deadlineText(dl) {
  if (!dl) return null;
  if (!dl.can_meet) return { text: "cannot be met even going straight to port", late: true };
  const n = dl.n_dropped;
  const parts = [`leave for port by ${dated(d(dl.leave_for_port))}`, `${n} event${n === 1 ? "" : "s"} likely dropped`];
  parts.push(`${pct(dl.on_time_share)} of runs on time`);
  return { text: parts.join(" · "), late: false };
}

// Shorter names for the large-print view, where space is tight.
const SHORT_NAMES = { "Isaacs-Kidd Midwater Trawl": "IKMT" };

// Upcoming events grouped into station visits: {station, arrive, activities, depart}.
// A visit without an arrive event is the one the ship is on now.
function upcomingVisits() {
  if (!data) return [];
  const visits = [];
  let cur = null;
  for (const e of data.events) {
    if (e.state !== "pending" && e.state !== "in_progress") continue;
    if (e.kind === "cruise-start" || e.kind === "cruise-end") continue;
    if (!cur || e.kind === "arrive" || e.station !== cur.station || cur.depart) {
      cur = { station: e.station, arrive: null, activities: [], depart: null };
      visits.push(cur);
    }
    if (e.kind === "arrive") cur.arrive = e;
    else if (e.kind === "depart") cur.depart = e;
    else cur.activities.push(e);
  }
  return visits;
}

// Warnings that apply to both views. Each is [text, severity].
function warnings() {
  const out = [];
  if (lastFetchError) out.push(`Cannot load the schedule: ${lastFetchError}`);
  if (!data) return out;
  const age = (Date.now() - d(data.generated_at)) / 60000;
  const limit = (data.page && data.page.schedule_stale_min) || 15;
  if (age > limit) out.push(`Predictions are not being updated: last schedule ${Math.round(age)} min ago`);
  const names = { ship: "Ship position", elog: "Event log" };
  for (const k of data.stale_sources || []) {
    const s = data.sources[k];
    out.push(`${names[k] || k} ${s.status === "stale" ? "is stale" : "unavailable"}: last update ${ago(s.age_s)}`);
  }
  if (data.plan && data.plan.errors && data.plan.errors.length) {
    out.push(`Events list has ${data.plan.errors.length} error(s); using the last valid version`);
  }
  return out;
}

// ---------- display view ----------

function renderDisplay() {
  const now = new Date();
  document.getElementById("d-clock").textContent = `${local(now, false, true)} local · ${hm(now, "UTC")}Z`;
  const status = document.getElementById("d-status");
  const warnBox = document.getElementById("d-warn");
  const list = document.getElementById("d-list");
  const foot = document.getElementById("d-foot");
  const w = warnings();
  warnBox.hidden = w.length === 0;
  warnBox.textContent = w.join(" · ");
  if (!data) return;

  const cur = data.current || {};
  const ship = data.ship || {};
  const ct = data.cruise_times || {};
  if (ct.start && !ct.start.departed && ct.start.planned) status.textContent = `Departs ${ct.start.station} ${dated(d(ct.start.planned))}`;
  else if (cur.station && cur.activity) status.textContent = `At ${cur.station} · ${cur.activity} since ${local(d(cur.activity_since))}`;
  else if (cur.activity) status.textContent = `${cur.activity} under way since ${local(d(cur.activity_since))}`;
  else if (cur.station) status.textContent = `On station ${cur.station}`;
  else if (ship.sog_smoothed_kn != null) status.textContent = `In transit · ${ship.sog_smoothed_kn.toFixed(1)} kn`;
  else status.textContent = data.cruise ? `Cruise ${data.cruise.toUpperCase()}` : "Cruise schedule";

  const n = displayCount();
  const visits = upcomingVisits().slice(0, n);
  list.innerHTML = "";
  if (!visits.length) {
    list.innerHTML = `<li><span class="d-empty">No upcoming events in the events list.</span></li>`;
  }
  for (const v of visits) {
    const li = document.createElement("li");
    let time, sub, label;
    if (v.arrive) {
      const t = d(v.arrive.start);
      time = local(t);
      sub = `arrive ${until(t, now)}`;
      if (v.arrive.start_p10) sub += ` · ${range(v.arrive.start_p10, v.arrive.start_p90)}`;
      label = v.arrive.label;
    } else {
      li.className = "now";
      time = "Now";
      const towing = v.activities.find((a) => a.tow && a.state === "in_progress");
      if (towing) sub = `under way · recovered ~${local(d(towing.end))}`;
      else sub = v.depart ? `on station · leaves ~${local(d(v.depart.start))}` : "on station";
      label = v.depart ? v.depart.label : null;
    }
    const events = [v.arrive, ...v.activities, v.depart].filter(Boolean);
    if (v.arrive && events.length && events.every(dropped)) {
      li.className = "dropped";
      sub += ` · won't fit · ${pct(Math.max(...events.map((e) => e.fits_share)))}`;
    }
    const ref = v.arrive ? d(v.arrive.start) : now;
    const acts = v.activities
      .map((a) => {
        const t = d(a.start);
        // Day prefix only when the event falls on a different day than the arrival.
        const when = a.state === "in_progress" ? "now" : sameDay(t, ref) ? hm(roundT(t), tz()) : local(t);
        // A tow shows when it is back on deck; for one under way that is on the right already.
        const end = a.tow && a.state !== "in_progress" ? ` – ${sameDay(d(a.end), ref) ? hm(roundT(d(a.end)), tz()) : local(d(a.end))}` : "";
        return `<span class="d-act${a.state === "in_progress" ? " now" : ""}">${esc(eventName(a, true))} <span class="d-act-time">${esc(when + end)}</span></span>`;
      })
      .join(`<span class="d-sep"> · </span>`);
    li.innerHTML = `
      <div class="d-what">
        <div class="d-station">${esc(v.station)}</div>
        <div class="d-activity">${acts}</div>
      </div>
      <div class="d-when">
        <div class="d-time">${esc(time)}</div>
        <div class="d-sub">${esc(sub)}</div>
        ${label && label !== "started" ? `<div class="d-label">${esc(label)}</div>` : ""}
      </div>`;
    list.appendChild(li);
  }
  const edited = lastEdit();
  foot.innerHTML = "";
  if (ct.end) {
    const end = cruiseEndText(ct.end, false);
    const span = document.createElement("span");
    span.className = end.late ? "d-cruise late" : "d-cruise";
    span.textContent = `Cruise ends ${end.text}`;
    foot.append(span, " · ");
    const dl = deadlineText(ct.end.deadline);
    if (dl) {
      const on = document.createElement("span");
      on.className = dl.late ? "d-cruise late" : "d-cruise";
      on.textContent = `On time: ${dl.text}`;
      foot.append(on, " · ");
    }
  }
  foot.append(`Updated ${local(d(data.generated_at), true, true)}${edited ? ` · list edited ${edited}` : ""} · times ${tz() || "local"}, ranges are P10–P90 · showing next ${n} station${n === 1 ? "" : "s"}`);
  sizeDisplay(n); // after the footer, whose height can change with its text
}

// Font sizes follow the row height so N rows always fit the screen.
function sizeDisplay(n) {
  const list = document.getElementById("d-list");
  const avail = list.getBoundingClientRect().height || window.innerHeight * 0.75;
  const row = Math.min(avail / n, window.innerHeight * 0.25);
  list.style.gridTemplateRows = `repeat(${n}, ${row}px)`;
  const narrow = window.matchMedia("(max-width: 700px)").matches;
  // Stacked rows on narrow screens hold two lines of time text, and width limits size.
  const big = narrow ? Math.min(row * 0.24, window.innerWidth * 0.1) : row * 0.42;
  const root = document.documentElement.style;
  root.setProperty("--d-big", `${Math.round(big)}px`);
  root.setProperty("--d-mid", `${Math.round(big * 0.52)}px`);
  root.setProperty("--d-small", `${Math.round(big * 0.36)}px`);
}

// ---------- schedule view ----------

function range(a, b) {
  return a && b ? `${local(d(a))}–${local(d(b))}` : "";
}

function renderSchedule() {
  const w = warnings();
  const warnBox = document.getElementById("s-warn");
  warnBox.hidden = w.length === 0;
  warnBox.textContent = w.join(" · ");
  if (!data) return;
  document.getElementById("s-title").textContent = `Cruise schedule${data.cruise ? " · " + data.cruise.toUpperCase() : ""}`;

  const ship = data.ship || {}, cur = data.current || {};
  const pos = ship.lat != null ? `${ship.lat.toFixed(4)}, ${ship.lon.toFixed(4)}` : "unknown";
  const fields = [
    ["Station", cur.station || (cur.activity ? "towing" : cur.last_station ? `in transit (last ${cur.last_station})` : "unknown")],
    ["Activity", cur.activity ? `${cur.activity} since ${local(d(cur.activity_since))}` : "none"],
    ["Position", pos],
    ["Speed", ship.sog_smoothed_kn != null ? `${ship.sog_smoothed_kn.toFixed(1)} kn (30 min mean)` : "unknown"],
    ...(data.cruise_times && data.cruise_times.start ? [["Cruise start", cruiseStartText(data.cruise_times.start)]] : []),
    ...(data.cruise_times && data.cruise_times.end ? [["Cruise end", cruiseEndText(data.cruise_times.end)]] : []),
    ...(data.cruise_times && data.cruise_times.end && data.cruise_times.end.deadline
      ? [["On time", deadlineText(data.cruise_times.end.deadline)]]
      : []),
    ["Schedule made", `${local(d(data.generated_at), true, true)} (${utc(d(data.generated_at), true)})`],
    ["Events list edited", lastEdit() || "unknown"],
  ];
  if (editing && (editing.lock || editing.draft)) {
    const who = editing.lock ? editing.lock.name || editing.lock.addr : editing.draft.by || "someone";
    const since = editing.draft ? `, unpublished changes since ${local(d(editing.draft.since), true, true)}` : "";
    fields.push(["Being edited", `${editing.lock ? `${who} now` : `by ${who}, not open`}${since}`]);
  }
  document.getElementById("s-ship").innerHTML = fields
    .map(([k, v]) => {
      const late = typeof v === "object" && v.late;
      const text = typeof v === "object" ? v.text : v;
      return `<dt>${esc(k)}</dt><dd${late ? ' class="late"' : ""}>${esc(text)}</dd>`;
    })
    .join("");

  const names = { ship: "Ship position", elog: "Event log", plan: "Events list", history: "Past cruises" };
  document.getElementById("s-sources").innerHTML = Object.entries(data.sources)
    .map(([k, s]) => {
      const age = s.age_s != null ? ago(s.age_s) : s.last ? local(d(s.last), true, true) : "";
      return `<tr><td>${esc(names[k] || k)}</td><td><span class="pill st-${esc(s.status)}">${esc(s.status)}</span></td><td>${esc(age)}</td><td>${esc(s.detail || "")}</td></tr>`;
    })
    .join("");

  let prevStation = null;
  document.getElementById("s-rows").innerHTML = data.events
    .map((e) => {
      const cls = [e.state === "in_progress" ? "now" : e.state];
      // The station is named once, on the first row of each visit (usually the arrival).
      const newVisit = e.kind === "arrive" || e.kind.startsWith("cruise") || e.station !== prevStation;
      const ce = e.kind === "cruise-end" && data.cruise_times && data.cruise_times.end;
      if (ce && ce.late) cls.push("late");
      if (dropped(e)) cls.push("dropped");
      if (newVisit) cls.push("visit-start");
      prevStation = e.station;
      const manual = e.label === "manual" && e.manual_weight > 0 ? `manual ${Math.round(e.manual_weight * 100)}%` : null;
      let est = e.state === "done" ? "done" : e.state === "skip" ? "skipped" : e.state === "in_progress" ? "in progress" : manual || e.label || "history";
      if (dropped(e)) est = `likely dropped · ${est}`;
      const fits = e.fits_share != null && e.state !== "done" && e.state !== "skip" ? pct(e.fits_share) : "";
      return `<tr class="${cls.join(" ")}">
        <td class="s-station">${newVisit ? esc(e.station) : ""}</td>
        <td>${esc(eventName(e))}</td>
        <td>${esc(local(d(e.start)))}</td>
        <td>${esc(range(e.start_p10, e.start_p90))}</td>
        <td>${e.kind === "activity" ? esc(local(d(e.end))) : ""}</td>
        <td>${esc(utc(d(e.start)))}</td>
        <td>${e.kind === "activity" ? esc(utc(d(e.end))) : ""}</td>
        <td>${esc(est)}</td>
        <td class="s-fits">${esc(fits)}</td>
        <td>${esc([towTimes(e), ce && ce.planned ? `planned ${dated(d(ce.planned))}, ${lateText(ce)}` : "", e.notes].filter(Boolean).join("; "))}</td>
      </tr>`;
    })
    .join("");

  const msgs = [];
  const plan = data.plan || {};
  if (plan.errors && plan.errors.length) msgs.push(["Events list errors (last valid version in use)", plan.errors]);
  if (plan.warnings && plan.warnings.length) msgs.push(["Events list warnings", plan.warnings]);
  if (data.notes && data.notes.length) msgs.push(["Data notes", data.notes]);
  document.getElementById("s-messages").innerHTML = msgs
    .map(([h, items]) => `<h2>${esc(h)}</h2><ul>${items.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>`)
    .join("");
}

// ---------- routing and refresh ----------

function render() {
  const { view } = parseHash();
  document.getElementById("display").hidden = view !== "display";
  document.getElementById("schedule").hidden = view !== "schedule";
  document.getElementById("edit").hidden = view !== "edit";
  document.getElementById("about").hidden = view !== "about";
  if (view === "display") renderDisplay();
  else if (view === "schedule") renderSchedule();
  else if (view === "edit") renderEdit(false);
}

// Switching views. Leaving the edit view with unpublished changes asks first (edit.js).
function route() {
  const view = parseHash().view;
  if (currentView === "edit" && view !== "edit" && !edCanLeave(location.hash || "#")) {
    history.replaceState(null, "", "#edit"); // stay until the dialog is answered
    return;
  }
  const entering = view === "edit" && currentView !== "edit";
  currentView = view;
  if (entering) {
    edLoadError = null;
    edEnter();
  }
  render();
}

async function load() {
  try {
    const r = await fetch(DATA_URL, { cache: "no-store" });
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    data = await r.json();
    lastFetchError = null;
  } catch (err) {
    lastFetchError = err.message || String(err);
  }
  try {
    const r = await fetch("api/editing", { cache: "no-store" });
    editing = r.ok ? await r.json() : null;
  } catch {
    editing = null;
  }
  render();
}

window.addEventListener("hashchange", route);
window.addEventListener("pageshow", (ev) => {
  // Back from the browser's page cache: the lock was given up when the page was hidden.
  if (ev.persisted && currentView === "edit") edEnter();
});
// The first route waits for every script: opening #edit directly needs edit.js loaded.
document.addEventListener("DOMContentLoaded", route);
window.addEventListener("resize", () => parseHash().view === "display" && renderDisplay());
load();
setInterval(load, 60000); // new data
setInterval(render, 30000); // time-until-start and clock between data refreshes
