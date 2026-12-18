// Edit view (#edit): change the upcoming events list as a draft, see its predictions, publish it.
// Uses helpers and the published schedule (`data`) from app.js; dragging is in edit-drag.js.
//
// - Every change goes to a draft on the server, which returns predictions for it. The large-print
//   display and the full schedule keep showing the published list until the draft is published.
// - Marking an event done (or not done) is published at once; skipping one is a draft change.
// - One editor at a time: the page holds a lock while open and renews it; others see the list
//   read-only, with who is editing, and may take over.
// - Rows are grouped into station visits. Drag a station's ⠿ to move it with its events, or an
//   event's ⠿ to move it within or between stations (Alt+↑/↓ from the keyboard).
"use strict";

const API = "api";
const NAME_KEY = "aibol-editor-name";
const TOKEN_KEY = "aibol-edit-token";
const RENEW_MS = 20000;

let ed = null; // server state: {editable, timezone, stations, events, published, draft, lock}
let edRows = []; // the rows shown: the draft's, or the published list's when there is no draft
let edHasDraft = false;
let edDraftEvents = null; // predictions for the draft (null: none, or the draft is invalid)
let edErrors = []; // validation errors for the draft, by row
let edMine = false; // this page holds the edit lock
let edHolder = null; // who holds it, when someone else does
let edToken = sessionStorage.getItem(TOKEN_KEY);
let edMessage = null; // [text, kind]
let edConflict = null; // changes to the published list since the draft started (publish refused)
let edLoadError = null;
let edBusy = false; // a draft save is in flight
let edSaveAgain = false;
let edSaveTimer = null;
let edRenewTimer = null;
let edNewN = 0;

const ED_FIELDS = [
  // [key, header, input attributes]
  ["station", "Station", 'list="ed-stations" class="ed-station" required'],
  ["event", "Event", 'list="ed-events" class="ed-event" required'],
  ["status", "Status", null],
  ["duration_min", "Planned min", 'type="number" min="1" step="1" class="ed-num"'],
  ["expected_start", "Expected start", 'type="datetime-local" class="ed-time"'],
  ["notes", "Notes", 'class="ed-notes"'],
  ["latitude", "Lat", 'type="number" step="any" class="ed-num"'],
  ["longitude", "Lon", 'type="number" step="any" class="ed-num"'],
];
// Tow rows only: where and when the tow ends. Shown together in one "Tow end" cell.
const ED_TOW_FIELDS = [
  ["end_station", "End station", 'list="ed-stations" class="ed-station" placeholder="end station"'],
  ["end_time", "Until", 'type="datetime-local" class="ed-time" title="Planned end time"'],
  ["end_latitude", "End lat", 'type="number" step="any" class="ed-num" placeholder="end lat" title="Only for an end point not in the station list"'],
  ["end_longitude", "End lon", 'type="number" step="any" class="ed-num" placeholder="end lon" title="Only for an end point not in the station list"'],
];
const ED_NCOLS = ED_FIELDS.length + 4; // handle and number, predicted start, tow end, tools

// A tow (Sting Ray): blocks the ship and ends at a station, a time or after its planned length.
function edIsTow(row) {
  const name = String(row.event || "").trim().replace(/\s+/g, " ").toLowerCase();
  return Boolean(ed && ed.tow_events && ed.tow_events.includes(name));
}

// A Depart or Arrive row: "start" or "end" (its expected_start is the planned time), else null.
function edCruise(row) {
  const name = String(row.event || "").trim().replace(/\s+/g, " ").toLowerCase();
  return (ed && ed.cruise_events && ed.cruise_events[name]) || null;
}

// A row's cell for one field; Depart/Arrive rows have no planned length, and their time is planned.
function edCell(row, k, a, dis) {
  const cruise = edCruise(row);
  if (cruise && k === "duration_min") return `<td></td>`;
  if (cruise && k === "expected_start") {
    const what = cruise === "start" ? "Planned departure" : "Planned arrival";
    const input = edInput(k, `${a} title="${what}" aria-label="${what}"`, row[k] ?? "", dis);
    return `<td>${input}<div class="ed-planned">${what.toLowerCase()}</div></td>`;
  }
  return `<td>${edInput(k, a, row[k] ?? "", dis)}</td>`;
}

function edTowCell(row, dis) {
  if (!edIsTow(row)) return `<td class="ed-tow"></td>`;
  const [st, until, lat, lon] = ED_TOW_FIELDS.map(([k, , a]) => edInput(k, a, row[k] ?? "", dis));
  return `<td class="ed-tow"><div>${st} ${until}</div><div class="ed-tow-pos">${lat} ${lon}</div></td>`;
}

// Rows carry client-side keys: `_k` names a row in local moves (its id, `r<row>` for a file
// without ids, or `new<n>`), and `_n` names its table row for keeping focus across redraws.
function edKey(row) {
  return row.id || (row.row ? `r${row.row}` : null);
}

function edTag(row) {
  row._k = row._k || edKey(row) || `new${edNewN + 1}`;
  row._n = ++edNewN;
  return row;
}

async function edFetch(path, method = "GET", body = null) {
  const opts = { method, cache: "no-store" };
  if (body) {
    opts.headers = { "Content-Type": "application/json" };
    opts.body = JSON.stringify(body);
  }
  const r = await fetch(`${API}/${path}`, opts);
  const json = await r.json().catch(() => ({}));
  return { ok: r.ok, status: r.status, body: json };
}

// ---------- loading, lock ----------

function edUse(state) {
  ed = state;
  edHasDraft = !!ed.draft;
  edRows = (ed.draft ? ed.draft.rows : ed.published.rows).map(edTag);
  if (!edHasDraft) {
    edDraftEvents = null;
    edErrors = [];
  }
}

async function loadEvents() {
  try {
    const r = await edFetch("events");
    if (!r.ok) throw new Error(r.status === 404 ? "this server has no edit support (run `aibol run`)" : `HTTP ${r.status}`);
    edUse(r.body);
    edLoadError = null;
    if (edHasDraft) await edRefreshDraft();
  } catch (err) {
    edLoadError = err.message || String(err);
  }
  renderEdit(true);
}

// Called by app.js when the edit view opens.
async function edEnter() {
  await loadEvents();
  if (ed && ed.editable) await edTakeLock(false);
}

function edSetToken(token) {
  edToken = token;
  if (token) sessionStorage.setItem(TOKEN_KEY, token);
  else sessionStorage.removeItem(TOKEN_KEY);
}

async function edTakeLock(force) {
  const name = document.getElementById("e-name").value.trim();
  const r = await edFetch("lock", "POST", { name, token: edToken, force });
  if (r.ok) {
    const before = r.body.took_over_from;
    const had = edMine;
    edSetToken(r.body.token);
    edMine = true;
    edHolder = null;
    if (before) edMessage = [`You took over editing from ${before.name || before.addr}`, ""];
    if (!had) await loadEvents(); // the latest draft, whoever made it
  } else if (r.status === 423) {
    edMine = false;
    edHolder = r.body.holder;
  } else {
    edMine = false;
    edMessage = [r.body.error || `Cannot start editing: HTTP ${r.status}`, "bad"];
  }
  edStartRenew();
  renderEdit(true);
}

function edStartRenew() {
  clearInterval(edRenewTimer);
  edRenewTimer = setInterval(edRenew, RENEW_MS);
}

async function edRenew() {
  if (parseHash().view !== "edit" || !ed) return;
  if (!edMine) {
    // Read-only: follow the other editor's draft, and take the lock once it is free.
    const r = await edFetch("events");
    if (!r.ok) return;
    if (!r.body.lock && ed.editable) return edTakeLock(false);
    edHolder = r.body.lock;
    edUse(r.body);
    if (edHasDraft) await edRefreshDraft();
    renderEdit(true);
    return;
  }
  const r = await edFetch("lock/renew", "POST", { token: edToken });
  if (r.ok && !r.body.ok) edLostLock(r.body.lock);
  else if (edHasDraft && !edBusy && !edSaveTimer) {
    await edRefreshDraft(); // new event log entries or ship position since the last change
    renderEdit(false);
  }
}

function edLostLock(holder) {
  edMine = false;
  edHolder = holder;
  edSetToken(null);
  clearTimeout(edSaveTimer);
  edSaveTimer = null;
  const who = holder && (holder.name || holder.addr) ? holder.name || holder.addr : "Someone else";
  edMessage = [`${who} took over editing. Your changes up to their takeover are in the draft.`, "bad"];
  renderEdit(true);
}

function edRelease() {
  clearInterval(edRenewTimer);
  if (edMine && edToken) edFetch("lock/release", "POST", { token: edToken });
  edMine = false;
  edSetToken(null);
}

// ---------- predictions ----------

function edPublished(key) {
  return (data && key && data.events.find((e) => e.id === key)) || null;
}

function edDraftPred(key) {
  return (edDraftEvents && key && edDraftEvents.find((e) => e.id === key)) || null;
}

// The prediction shown for a row: the draft's when there is a draft, else the published one.
function edPrediction(row) {
  const key = edKey(row);
  const p = edHasDraft ? edDraftPred(key) : edPublished(key);
  const known = p || edPublished(key);
  if (known) row._state = known.state; // remembered for locking
  return p;
}

function edRowState(row) {
  edPrediction(row);
  if (row.status === "done") return "done";
  return row._state || "pending";
}

function edLocked(row) {
  const s = edRowState(row);
  return s === "done" || s === "in_progress";
}

// "+45 min" / "−10 min": how much the draft moved a time, rounded like the times shown.
function edDelta(draftT, pubT) {
  if (!draftT || !pubT) return "";
  const step = roundMin();
  const min = Math.round((d(draftT) - d(pubT)) / 60000 / step) * step;
  if (!min) return "";
  const a = Math.abs(min);
  const s = a >= 60 ? `${Math.floor(a / 60)} h${a % 60 ? ` ${a % 60} min` : ""}` : `${a} min`;
  return `${min > 0 ? "+" : "−"}${s}`;
}

// [text, delta, title] for a row's predicted start.
function edPredictionCell(row) {
  const p = edPrediction(row);
  const pub = edPublished(edKey(row));
  if (p && p.state === "done") return [`done ${local(d(p.start))}`, "", ""];
  if (p && p.state === "in_progress") return [`started ${local(d(p.start))}`, "", ""];
  if (row.status === "skip") return ["skipped", "", ""];
  if (edHasDraft && !edDraftEvents) return ["—", "", "fix the errors above to see predictions"];
  if (!p) return ["", "", ""];
  let s = local(d(p.start));
  if (dropped(p)) s += ` · likely dropped (${pct(p.fits_share)})`;
  if (p.label === "manual" && p.manual_weight > 0) s += ` · manual ${Math.round(p.manual_weight * 100)}%`;
  else if (p.label) s += ` · ${p.label}`;
  else if (p.start_p10) s += ` (${range(p.start_p10, p.start_p90)})`;
  if (!edHasDraft) return [s, "", ""];
  if (!pub || pub.state === "skip") return [s, "new", "not in the published schedule"];
  return [s, edDelta(p.start, pub.start), `published: ${local(d(pub.start))}`];
}

function edVisitText(v) {
  const rows = edRows.slice(v.start, v.end);
  if (rows.some((r) => edRowState(r) === "in_progress")) return "on station now";
  if (rows.every((r) => ["done", "skip"].includes(edRowState(r)) || r.status === "skip")) return "";
  const find = (events, key) => (events && key && events.find((e) => e.id === `arrive-${key}`)) || null;
  for (const r of rows) {
    const key = edKey(r);
    const a = find(edHasDraft ? edDraftEvents : data && data.events, key);
    if (!a) continue;
    const pub = find(data && data.events, key);
    const delta = edHasDraft ? (pub ? edDelta(a.start, pub.start) : "new") : "";
    return `arrive ${local(d(a.start))}` + (a.start_p10 ? ` (${range(a.start_p10, a.start_p90)})` : "") + (delta ? ` · ${delta}` : "");
  }
  return "";
}

// Index of the first row that may move; nothing may be placed before it.
function edFirstFree() {
  let n = 0;
  edRows.forEach((r, i) => {
    if (edLocked(r)) n = i + 1;
  });
  return n;
}

// Consecutive rows at the same station: [{key, station, start, end}] (end exclusive).
// A tow ends its visit, as on the server: the next row starts a new one.
function edVisits(rows) {
  const out = [];
  rows.forEach((r, i) => {
    const key = String(r.station || "").trim().toLowerCase();
    const last = out[out.length - 1];
    const prev = last && rows[last.end - 1];
    if (last && last.key === key && !edIsTow(prev) && !edCruise(prev) && !edCruise(r)) last.end = i + 1;
    else out.push({ key, station: String(r.station || "").trim(), start: i, end: i + 1 });
  });
  return out;
}

function edErrorRows() {
  const rows = new Set();
  for (const e of edErrors) {
    const m = /^row (\d+)/.exec(e);
    if (m) rows.add(Number(m[1]));
  }
  return rows;
}

// ---------- rendering ----------

function edInput(key, attrs, value, disabled) {
  if (key === "status") {
    const opts = [["", "planned"], ["done", "done"], ["skip", "skip"]]
      .map(([v, t]) => `<option value="${v}"${v === value ? " selected" : ""}>${t}</option>`)
      .join("");
    return `<select data-k="status"${disabled}>${opts}</select>`;
  }
  return `<input data-k="${key}" ${attrs} value="${esc(value)}"${disabled}>`;
}

function edButton(action, label, title, disabled = false) {
  return `<button type="button" data-a="${action}" title="${title}" aria-label="${title}"${disabled ? " disabled" : ""}>${label}</button>`;
}

function edWho(h) {
  return h ? esc(h.name || h.addr) + (h.name ? ` (${esc(h.addr)})` : "") : "someone";
}

function renderEditStatus() {
  const msg = document.getElementById("e-msg");
  if (edLoadError) {
    msg.className = "e-msg bad";
    msg.textContent = `Cannot load the events list: ${edLoadError}`;
  } else if (edMessage) {
    msg.className = `e-msg ${edMessage[1]}`;
    msg.textContent = edMessage[0];
  } else {
    msg.className = "e-msg";
    msg.textContent = edBusy || edSaveTimer ? "Saving draft…" : edHasDraft ? "Draft saved · not published" : "";
  }
  const lockBox = document.getElementById("e-lock");
  if (ed && ed.editable && !edMine && edHolder) {
    const idle = edHolder.idle_s >= 60 ? `, last active ${Math.round(edHolder.idle_s / 60)} min ago` : "";
    lockBox.innerHTML = `<b>${edWho(edHolder)}</b> is editing the list (since ${esc(local(d(edHolder.since), true, true))}${idle}).
      You can follow their changes here. <button type="button" id="e-takeover">Take over editing</button>`;
    lockBox.hidden = false;
  } else lockBox.hidden = true;

  const draftBox = document.getElementById("e-draft");
  if (ed && edHasDraft) {
    const dr = ed.draft || {};
    const who = dr.by ? ` by ${esc(dr.by)}` : "";
    const when = dr.updated ? `, last change ${esc(local(d(dr.updated), true, true))}` : "";
    draftBox.innerHTML = `<b>Unpublished changes</b>${who}${when}. The large-print display and the full schedule show the published list until you publish. Predicted starts below are for the draft, with how far each moved.`;
    draftBox.hidden = false;
  } else draftBox.hidden = true;

  let errs = "";
  if (edConflict) {
    errs += `<h2>Not published: the published list was changed by hand since this draft started</h2>
      <ul>${edConflict.map((e) => `<li>${esc(e)}</li>`).join("")}</ul>
      <p>Publishing anyway replaces those changes with the draft.
      <button type="button" id="e-force">Publish anyway</button></p>`;
  }
  if (edErrors.length) {
    errs += `<h2>Fix these before publishing</h2><ul>${edErrors.map((e) => `<li>${esc(e)}</li>`).join("")}</ul>`;
  }
  document.getElementById("e-errors").innerHTML = errs;
  const pub = ed && ed.published;
  const edited = pub && pub.edited_at
    ? ` · published list last edited ${local(d(pub.edited_at), true, true)} ${pub.edited_by ? `by ${pub.edited_by}` : "(by hand)"}`
    : "";
  document.getElementById("e-info").textContent = ed
    ? `${pub.path} · times in ${ed.timezone}${edited}` + (ed.editable ? "" : " · editing is turned off on this server (read-only)")
    : "";
  const can = !!ed && ed.editable && edMine;
  document.getElementById("e-publish").disabled = !can || !edHasDraft || edBusy || edErrors.length > 0;
  document.getElementById("e-discard").disabled = !can || !edHasDraft || edBusy;
  document.getElementById("e-add").disabled = !can;
}

function edFillPrediction(cell, [text, delta, title]) {
  cell.innerHTML = esc(text) + (delta ? ` <span class="ed-delta">${esc(delta)}</span>` : "");
  cell.title = title;
  cell.classList.toggle("dropped", text.includes("likely dropped"));
}

// Full redraw of the table only on load and on structural changes; typing must not lose focus.
function renderEdit(full = false) {
  renderEditStatus();
  if (!ed) return;
  document.getElementById("e-full").textContent = ed.manual_full_h;
  document.getElementById("e-zero").textContent = ed.manual_zero_h;
  const table = document.getElementById("e-table");
  if (!full) {
    table.querySelectorAll("tr.ed-row").forEach((tr) => {
      const row = edRows[Number(tr.dataset.i)];
      if (row) edFillPrediction(tr.querySelector(".ed-pred"), edPredictionCell(row));
    });
    table.querySelectorAll("tbody.ed-visit").forEach((tb) => {
      const v = edVisits(edRows)[Number(tb.dataset.v)];
      const cell = tb.querySelector(".ed-varrive");
      if (v && cell) cell.textContent = edVisitText(v);
    });
    return;
  }
  document.getElementById("ed-stations").innerHTML = ed.stations.map((s) => `<option value="${esc(s)}">`).join("");
  document.getElementById("ed-events").innerHTML = ed.events.map((s) => `<option value="${esc(s)}">`).join("");
  document.getElementById("e-head").innerHTML =
    `<th>#</th>` + ED_FIELDS.slice(0, 5).map(([, h]) => `<th>${h}</th>`).join("") +
    `<th>Predicted start${edHasDraft ? " (draft)" : ""}</th>` + ED_FIELDS.slice(5).map(([, h]) => `<th>${h}</th>`).join("") +
    `<th title="Tows only: end station (or end lat/lon), and planned end time. The tow ends at whichever comes first, or after its planned minutes.">Tow end</th><th></th>`;
  const bad = edErrorRows();
  const editable = ed.editable && edMine;
  const dis = editable ? "" : " disabled";
  const free = edFirstFree();
  const visits = edVisits(edRows);
  const html = visits.map((v, vi) => {
    const rows = edRows.slice(v.start, v.end);
    const canMove = editable && v.start >= free;
    const n = rows.length;
    const head = `<tr class="ed-vhead" data-n="v${edRows[v.start]._n}">
        <td class="ed-grip-cell">${canMove ? `<span class="ed-grip" data-drag="visit" tabindex="0" role="button" title="Drag to move this station and its events (Alt+↑/↓)" aria-label="Move station ${esc(v.station)}">⠿</span>` : ""}</td>
        <td colspan="${ED_NCOLS - 2}"><span class="ed-vname">${esc(v.station) || "(no station)"}</span>
          <span class="ed-vcount">${n} event${n === 1 ? "" : "s"}</span>
          <span class="ed-varrive">${esc(edVisitText(v))}</span></td>
        <td class="ed-tools">${editable ? [
          edButton("vup", "↑", "Move station up", !canMove || vi === 0 || visits[vi - 1].start < free),
          edButton("vdown", "↓", "Move station down", !canMove || vi === visits.length - 1),
          edButton("vadd", "+ event", "Add an event at this station"),
        ].join("") : ""}</td></tr>`;
    const body = rows.map((row, j) => {
      const i = v.start + j;
      const locked = edLocked(row);
      const cls = ["ed-row", edRowState(row)];
      if (locked) cls.push("ed-locked");
      if (bad.has(i + 1)) cls.push("ed-bad");
      if (!row.id && !row.row) cls.push("ed-new");
      const cells = ED_FIELDS.map(([k, , a]) => edCell(row, k, a, dis));
      cells.splice(5, 0, `<td class="ed-pred"></td>`);
      cells.push(edTowCell(row, dis));
      const grip = editable && !locked
        ? `<span class="ed-grip" data-drag="row" tabindex="0" role="button" title="Drag to move this event (Alt+↑/↓)" aria-label="Move ${esc(row.event || "event")}">⠿</span>`
        : `<span class="ed-grip-off" title="${locked ? "Done or in progress: cannot move" : ""}"></span>`;
      const tools = editable
        ? `<td class="ed-tools">${[
            edButton("up", "↑", "Move up within this station", locked || j === 0 || i - 1 < free),
            edButton("down", "↓", "Move down within this station", locked || j === n - 1),
            edButton("insert", "+", "Insert an event below", i + 1 < free),
            edButton("delete", "✕", "Delete event"),
          ].join("")}</td>`
        : "<td></td>";
      return `<tr class="${cls.join(" ")}" data-i="${i}" data-n="${row._n}"><td class="ed-n">${grip}${i + 1}</td>${cells.join("")}${tools}</tr>`;
    }).join("");
    return `<tbody class="ed-visit" data-v="${vi}">${head}${body}</tbody>`;
  }).join("");
  const a = document.activeElement;
  const at = a && table.contains(a) && a.closest("tr");
  const focus = at && [at.dataset.n, a.dataset.k, a.classList.contains("ed-grip")];
  table.querySelectorAll("tbody").forEach((tb) => tb.remove());
  table.insertAdjacentHTML("beforeend", html);
  table.querySelectorAll("tr.ed-row").forEach((tr) => {
    edFillPrediction(tr.querySelector(".ed-pred"), edPredictionCell(edRows[Number(tr.dataset.i)]));
  });
  if (focus) {
    const [n, k, grip] = focus;
    const el = n ? table.querySelector(`tr[data-n="${n}"] ${k ? `[data-k="${k}"]` : grip ? ".ed-grip" : "button"}`) : null;
    if (el) el.focus();
  }
}

// ---------- changes (all go to the draft) ----------

// {kind: "place", items: [{key} | {row}], before: key|null, station: {station, latitude, longitude}|null}
// {kind: "remove", keys: [...]}
function edApply(rows, op) {
  if (op.kind === "remove") return rows.filter((r) => !op.keys.includes(r._k));
  const moving = op.items.map((it) => it.row || rows.find((r) => r._k === it.key));
  if (moving.some((m) => !m)) return null;
  const rest = rows.filter((r) => !moving.includes(r));
  const at = op.before === null ? rest.length : rest.findIndex((r) => r._k === op.before);
  if (at < 0) return null;
  if (op.station) {
    for (const m of moving) {
      if (m.station.trim().toLowerCase() === op.station.station.toLowerCase()) continue;
      Object.assign(m, op.station); // a new station: its position comes with it
    }
  }
  rest.splice(at, 0, ...moving);
  return rest;
}

// Notes for visits merged or split by a change, e.g. "L2: visits merged (2 → 1)".
function edVisitNotes(before, after) {
  const count = (rows) => {
    const c = new Map();
    for (const v of edVisits(rows)) c.set(v.key, (c.get(v.key) || 0) + 1);
    return c;
  };
  const a = count(before);
  const b = count(after);
  const notes = [];
  for (const [k, n] of b) {
    const name = after.find((r) => r.station.trim().toLowerCase() === k)?.station.trim() || "(no station)";
    const m = a.get(k) || 0;
    if (m > n && n >= 1) notes.push(`${name}: visits merged (${m} → ${n})`);
    if (n > m && m >= 1) notes.push(`${name}: now visited ${n} times`);
  }
  return notes;
}

function edChange(op, note) {
  if (!edMine) return;
  const before = edRows.slice();
  const after = edApply(edRows, op);
  if (!after) return;
  edRows = after;
  const notes = [note, ...edVisitNotes(before, after)].filter(Boolean);
  edMessage = notes.length ? [notes.join(" · "), ""] : null;
  renderEdit(true);
  edQueueSave(0);
}

function edStationOf(row) {
  return { station: row.station, latitude: row.latitude ?? "", longitude: row.longitude ?? "" };
}

// Move rows [start, end) to before row `gap` (an index into the current rows).
// `into`: a row of the visit an event joins, or null to keep its station.
function edMove(start, end, gap, into = null) {
  const rows = edRows;
  const moving = rows.slice(start, end);
  let station = into ? edStationOf(into) : null;
  if (station && moving.every((m) => m.station.trim().toLowerCase() === station.station.trim().toLowerCase())) station = null;
  if (gap >= start && gap <= end) {
    if (!station) return; // nowhere to go
    gap = end; // stays in place, joins the next or previous visit
  }
  const before = gap < rows.length ? rows[gap]._k : null;
  const label = end - start > 1 || !moving[0].event
    ? `Moved ${moving[0].station}`
    : `Moved ${moving[0].event} (${moving[0].station})`;
  const note = station ? `${label} to ${station.station}` : label;
  edChange({ kind: "place", items: moving.map((r) => ({ key: r._k })), before, station }, note);
}

function edBlank(station) {
  return edTag({
    id: "", station: station ? station.station : "", event: "", status: "",
    duration_min: "", expected_start: "", notes: "",
    end_station: "", end_time: "", end_latitude: "", end_longitude: "",
    latitude: station ? station.latitude : "", longitude: station ? station.longitude : "",
  });
}

function edInsert(gap, near) {
  const row = edBlank(near ? edStationOf(near) : null);
  const before = gap < edRows.length ? edRows[gap]._k : null;
  edChange({ kind: "place", items: [{ row }], before, station: null }, null);
  const input = document.querySelector(`#e-table tr[data-n="${row._n}"] [data-k="${row.station ? "event" : "station"}"]`);
  if (input) input.focus();
}

function edDelete(i) {
  const row = edRows[i];
  if ((row.id || row.row) && (row.notes || row.expected_start) &&
      !confirm(`Delete ${row.event || "this event"} at ${row.station}? It has notes or an expected start.`)) return;
  edChange({ kind: "remove", keys: [row._k] }, `Deleted ${row.event || "row"}${row.station ? ` (${row.station})` : ""}`);
}

function edRowAction(action, i) {
  const visits = edVisits(edRows);
  const vi = visits.findIndex((v) => i >= v.start && i < v.end);
  const v = visits[vi];
  if (action === "up") edMove(i, i + 1, i - 1);
  else if (action === "down") edMove(i, i + 1, i + 2);
  else if (action === "insert") edInsert(i + 1, edRows[i]);
  else if (action === "delete") edDelete(i);
  else if (action === "vup" && vi > 0) edMove(v.start, v.end, visits[vi - 1].start);
  else if (action === "vdown" && vi < visits.length - 1) edMove(v.start, v.end, visits[vi + 1].end);
  else if (action === "vadd") edInsert(v.end, edRows[v.end - 1]);
}

// Marking an event done, or no longer done, is published at once.
async function edSetDone(row, done) {
  await edFlush();
  const r = await edFetch("status", "POST", { token: edToken, id: edKey(row), done });
  if (r.status === 423) return edLostLock(r.body.holder);
  if (!r.ok) {
    edMessage = [r.body.error || `Not changed: HTTP ${r.status}`, "bad"];
    return renderEdit(true);
  }
  const what = `${row.event} at ${row.station} marked ${done ? "done" : "not done"}`;
  edMessage = [r.body.published ? `${what} and published` : `${what} in the draft (it is not published yet)`, "ok"];
  await load(); // app.js: the published schedule, now with this change
  await loadEvents();
}

// ---------- saving the draft ----------

const edFilled = (r) => ED_FIELDS.some(([k]) => String(r[k] ?? "").trim() !== "");

function edQueueSave(delay = 400) {
  clearTimeout(edSaveTimer);
  edSaveTimer = setTimeout(edSaveDraft, delay);
  renderEditStatus();
}

// Save any pending change now, and wait for saves in flight.
async function edFlush() {
  if (edSaveTimer) {
    clearTimeout(edSaveTimer);
    edSaveTimer = null;
    await edSaveDraft();
  }
  while (edBusy) await new Promise((res) => setTimeout(res, 50));
}

async function edSaveDraft() {
  edSaveTimer = null;
  if (!edMine) return;
  if (edBusy) {
    edSaveAgain = true;
    return;
  }
  const sent = edRows.filter(edFilled);
  edBusy = true;
  renderEditStatus();
  try {
    const r = await edFetch("draft", "PUT", { token: edToken, rows: sent });
    if (r.status === 423) {
      edBusy = false;
      return edLostLock(r.body.holder);
    }
    if (r.ok) {
      sent.forEach((row, i) => (row.id = r.body.ids[i]));
      edHasDraft = true;
      edDraftEvents = r.body.events;
      edErrors = r.body.errors;
      edConflict = null;
      const name = document.getElementById("e-name").value.trim();
      ed.draft = Object.assign(ed.draft || { since: new Date().toISOString() }, { by: name || null, updated: new Date().toISOString() });
    } else {
      edMessage = [r.body.error || `Draft not saved: HTTP ${r.status}`, "bad"];
    }
  } catch (err) {
    edMessage = [`Draft not saved: ${err.message || err}`, "bad"];
  }
  edBusy = false;
  if (edSaveAgain) {
    edSaveAgain = false;
    return edSaveDraft();
  }
  renderEdit(true);
}

async function edRefreshDraft() {
  const r = await edFetch("draft");
  if (!r.ok) return;
  edDraftEvents = r.body.events;
  edErrors = r.body.errors || [];
}

async function edPublish(force = false) {
  await edFlush();
  if (!edMine || !edHasDraft || edErrors.length) return false;
  const r = await edFetch("publish", "POST", { token: edToken, force });
  if (r.status === 423) {
    edLostLock(r.body.holder);
    return false;
  }
  if (r.status === 409) {
    edConflict = r.body.changes || [];
    edMessage = ["Not published", "bad"];
    renderEdit(true);
    return false;
  }
  if (!r.ok) {
    edErrors = r.body.errors || [];
    edMessage = [r.body.error || `Not published: HTTP ${r.status}`, "bad"];
    renderEdit(true);
    return false;
  }
  edConflict = null;
  edMessage = [`Published ${r.body.rows} rows: the display and full schedule now show them`, "ok"];
  await load(); // app.js: the new published schedule
  await loadEvents();
  return true;
}

async function edDiscard(ask = true) {
  if (ask && !confirm("Discard all unpublished changes?")) return false;
  clearTimeout(edSaveTimer);
  edSaveTimer = null;
  while (edBusy) await new Promise((res) => setTimeout(res, 50));
  const r = await edFetch("draft/discard", "POST", { token: edToken });
  if (r.status === 423) {
    edLostLock(r.body.holder);
    return false;
  }
  edConflict = null;
  edMessage = ["Changes discarded", ""];
  await loadEvents();
  return true;
}

// ---------- leaving the edit view ----------

function edUnpublished() {
  return edMine && (edHasDraft || !!edSaveTimer || edBusy);
}

// Called by app.js before switching away from #edit. True: go ahead now.
function edCanLeave(target) {
  if (!edUnpublished()) {
    edRelease();
    ed = null; // reload, and take the lock again, when coming back
    return true;
  }
  const dlg = document.getElementById("e-leave");
  dlg.dataset.target = target;
  dlg.showModal();
  return false;
}

async function edLeaveChoice(choice) {
  const dlg = document.getElementById("e-leave");
  const target = dlg.dataset.target;
  if (dlg.open) dlg.close();
  if (choice === "stay") return;
  const done = choice === "publish" ? await edPublish() : await edDiscard(false);
  if (!done) return; // stays on the edit view, showing why
  edRelease();
  ed = null;
  location.hash = target;
}

// ---------- setup ----------

function setupEdit() {
  const nameInput = document.getElementById("e-name");
  nameInput.value = localStorage.getItem(NAME_KEY) || "";
  nameInput.addEventListener("change", () => {
    localStorage.setItem(NAME_KEY, nameInput.value.trim());
    if (edMine) edTakeLock(false); // same token: updates the name others see
  });
  const table = document.getElementById("e-table");
  table.addEventListener("input", (ev) => {
    const k = ev.target.dataset.k;
    const tr = ev.target.closest("tr.ed-row");
    if (!k || k === "status" || !tr || !edMine) return;
    edRows[Number(tr.dataset.i)][k] = ev.target.value;
    edMessage = null;
    edQueueSave();
  });
  table.addEventListener("change", (ev) => {
    const k = ev.target.dataset.k;
    const tr = ev.target.closest("tr.ed-row");
    if (!tr || !edMine) return;
    const row = edRows[Number(tr.dataset.i)];
    if (k === "status") {
      const was = row.status;
      row.status = ev.target.value;
      // Done (or undone) is published at once for rows that exist; skip is a draft change.
      if ((row.status === "done" || was === "done") && edKey(row)) edSetDone(row, row.status === "done");
      else edQueueSave(0);
      return;
    }
    if (k === "event" && !edIsTow(row) && ED_TOW_FIELDS.some(([f]) => row[f])) {
      for (const [f] of ED_TOW_FIELDS) row[f] = ""; // end fields apply only to tows
      edQueueSave(0);
    }
    if (k === "event" && edCruise(row) && row.duration_min) {
      row.duration_min = ""; // Depart/Arrive take no planned length
      edQueueSave(0);
    }
    if (k === "station" || k === "event") renderEdit(true); // regroup; tow fields come and go
  });
  table.addEventListener("click", (ev) => {
    const b = ev.target.closest("button[data-a]");
    if (!b || !edMine) return;
    const tr = b.closest("tr.ed-row");
    const i = tr ? Number(tr.dataset.i) : edVisits(edRows)[Number(b.closest("tbody").dataset.v)].start;
    edRowAction(b.dataset.a, i);
  });
  // Keyboard moves: Alt+↑/↓ on an event's field or handle, or on a station's handle.
  table.addEventListener("keydown", (ev) => {
    if (!ev.altKey || !["ArrowUp", "ArrowDown"].includes(ev.key) || !edMine) return;
    const up = ev.key === "ArrowUp";
    const grip = ev.target.closest(".ed-grip[data-drag='visit']");
    const tr = ev.target.closest("tr.ed-row");
    if (!grip && !tr) return;
    ev.preventDefault();
    if (grip) {
      const vi = Number(grip.closest("tbody").dataset.v);
      const visits = edVisits(edRows);
      if (up ? vi === 0 || visits[vi - 1].start < edFirstFree() : vi === visits.length - 1) return;
      const first = edRows[visits[vi].start];
      edRowAction(up ? "vup" : "vdown", visits[vi].start);
      document.querySelector(`#e-table tr[data-n="${first._n}"]`)?.closest("tbody").querySelector(".ed-grip")?.focus();
    } else {
      const i = Number(tr.dataset.i);
      const row = edRows[i];
      if (edLocked(row) || (up && i - 1 < edFirstFree())) return;
      const v = edVisits(edRows).find((x) => i >= x.start && i < x.end);
      if (up && i === v.start) edMove(i, i + 1, i, edRows[i - 1]); // into the station above
      else if (!up && i === v.end - 1) edMove(i, i + 1, i + 1, edRows[i + 1]); // into the one below
      else edMove(i, i + 1, up ? i - 1 : i + 2);
    }
  });
  document.getElementById("e-add").addEventListener("click", () => edInsert(edRows.length, null));
  document.getElementById("e-publish").addEventListener("click", () => edPublish(false));
  document.getElementById("e-discard").addEventListener("click", () => edDiscard(true));
  document.getElementById("e-errors").addEventListener("click", (ev) => {
    if (ev.target.id === "e-force" && confirm("Replace the hand edits to the published list with this draft?")) edPublish(true);
  });
  document.getElementById("e-lock").addEventListener("click", (ev) => {
    if (ev.target.id !== "e-takeover") return;
    const who = edHolder ? edHolder.name || edHolder.addr : "the other editor";
    if (confirm(`Take over editing from ${who}? Their unpublished changes stay in the draft, and they can no longer change it.`)) edTakeLock(true);
  });
  const dlg = document.getElementById("e-leave");
  dlg.addEventListener("click", (ev) => {
    const choice = ev.target.dataset && ev.target.dataset.choice;
    if (choice) edLeaveChoice(choice);
  });
  dlg.addEventListener("cancel", (ev) => {
    ev.preventDefault();
    edLeaveChoice("stay"); // Esc
  });
  // Closing the tab or leaving the site: browsers allow only their own question, without custom
  // buttons. The draft stays on the server either way, and the lock is given up so others need
  // not wait for it to expire.
  window.addEventListener("beforeunload", (ev) => {
    if (edUnpublished()) ev.preventDefault();
  });
  window.addEventListener("pagehide", () => {
    if (edMine && edToken) {
      navigator.sendBeacon(`${API}/lock/release`, new Blob([JSON.stringify({ token: edToken })], { type: "text/plain" }));
      edMine = false;
      edSetToken(null);
    }
  });
}

setupEdit();
