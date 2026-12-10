// Edit view (#edit): change the upcoming events list and save it to the server.
// Uses helpers and the schedule data (`data`) from app.js.
//
// Rows are shown grouped into station visits (consecutive rows at the same station).
// Drag a station by its ⠿ handle to move the whole visit, or an event by its handle to move
// it within or between visits (moving it into another visit changes its station).
// Moves, added and deleted rows save at once when every row is complete; typed changes wait
// for Save. Rows that are done or in progress are locked: they cannot move, and nothing can
// be placed before them.
"use strict";

const EVENTS_URL = "api/events";
let ed = null; // {version, modified, editable, timezone, path, rows, stations, events}
let edDirty = false;
let edTyped = false; // typed (not structural) changes since the last save
let edBusy = false;
let edSaveAgain = false; // another save was asked for while one was in flight
let edSeq = 0; // bumped on every change; tells whether a save covered everything
let edOps = []; // structural changes since the last save, replayed after a conflict
let edAutoPending = false; // a structural change waits for an incomplete row
let edMessage = null; // [text, kind]
let edErrors = []; // validation errors from the last save
let edLoadError = null;
let edNewN = 0;
let edWatchTimer = null;
let drag = null;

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
const ED_NCOLS = ED_FIELDS.length + 3; // handle and number, predicted start, tools

// Rows carry client-side keys: `_k` names the row in changes replayed after a conflict (its
// id, `r<row>` for a file without ids, or `new<n>` until a new row is saved), and `_n` names
// its table row for keeping focus across redraws.
function edKey(row) {
  return row.id || (row.row ? `r${row.row}` : null);
}

function edTag(row) {
  row._k = row._k || edKey(row) || `new${edNewN + 1}`;
  row._n = ++edNewN;
  return row;
}

async function loadEvents() {
  try {
    const r = await fetch(EVENTS_URL, { cache: "no-store" });
    if (!r.ok) throw new Error(r.status === 404 ? "this server has no edit support" : `HTTP ${r.status}`);
    const got = await r.json();
    got.rows.forEach(edTag);
    ed = got;
    edDirty = edTyped = edAutoPending = false;
    edOps = [];
    edErrors = [];
    edLoadError = null;
  } catch (err) {
    edLoadError = err.message || String(err);
  }
  renderEdit(true);
}

// ---------- predictions for rows ----------

// True when the schedule was made from the saved version of the list.
function edScheduleCurrent() {
  if (!data || !ed) return false;
  const made = d(data.plan && data.plan.modified);
  return !ed.modified || (made && made >= d(ed.modified) - 1000);
}

// The schedule's prediction for a row, matched by id, so it survives reordering.
function edPrediction(row) {
  const key = edKey(row);
  if (!data || !key) return null;
  const p = data.events.find((e) => e.kind === "activity" && e.id === key) || null;
  if (p) row._state = p.state; // remembered for locking while the schedule catches up
  return p;
}

function edPredictionText(row) {
  const p = edPrediction(row);
  if (!row.id && !row.row) return "new row";
  if (p && p.state === "done") return `done ${local(d(p.start))}`;
  if (p && p.state === "in_progress") return `started ${local(d(p.start))}`;
  if (row.status === "skip") return "skipped";
  if (!data) return "";
  if (!edScheduleCurrent()) return edDirty ? "" : "updating…";
  if (!p) return "";
  if (p.state === "skip") return "skipped";
  let s = local(d(p.start));
  if (p.label === "manual" && p.manual_weight > 0) s += ` · manual ${Math.round(p.manual_weight * 100)}%`;
  else if (p.label) s += ` · ${p.label}`;
  else if (p.start_p10) s += ` (${range(p.start_p10, p.start_p90)})`;
  return s;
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

// Index of the first row that may move; nothing may be placed before it.
function edFirstFree() {
  let n = 0;
  ed.rows.forEach((r, i) => {
    if (edLocked(r)) n = i + 1;
  });
  return n;
}

// Consecutive rows at the same station: [{key, station, start, end}] (end exclusive).
function edVisits(rows) {
  const out = [];
  rows.forEach((r, i) => {
    const key = String(r.station || "").trim().toLowerCase();
    const last = out[out.length - 1];
    if (last && last.key === key) last.end = i + 1;
    else out.push({ key, station: String(r.station || "").trim(), start: i, end: i + 1 });
  });
  return out;
}

function edVisitText(v) {
  const rows = ed.rows.slice(v.start, v.end);
  if (rows.some((r) => edRowState(r) === "in_progress")) return "on station now";
  if (rows.every((r) => ["done", "skip"].includes(edRowState(r)) || r.status === "skip")) return "";
  if (!data || !edScheduleCurrent()) return edDirty ? "" : "arrival updating…";
  for (const r of rows) {
    const key = edKey(r);
    const a = key && data.events.find((e) => e.id === `arrive-${key}`);
    if (a) return `arrive ${local(d(a.start))}` + (a.start_p10 ? ` (${range(a.start_p10, a.start_p90)})` : "");
  }
  return "";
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
    msg.textContent = edDirty ? "Unsaved changes" : "";
  }
  document.getElementById("e-errors").innerHTML = edErrors.length
    ? `<h2>Not saved: fix these and save again</h2><ul>${edErrors.map((e) => `<li>${esc(e)}</li>`).join("")}</ul>`
    : "";
  document.getElementById("e-save").disabled = !ed || !ed.editable || !edDirty || edBusy;
  document.getElementById("e-discard").disabled = !ed || !edDirty || edBusy;
  document.getElementById("e-add").disabled = !ed || !ed.editable;
}

// Full redraw of the table only on load and on structural changes; typing must not lose focus.
function renderEdit(full = false) {
  renderEditStatus();
  if (!ed) return;
  document.getElementById("e-full").textContent = ed.manual_full_h;
  document.getElementById("e-zero").textContent = ed.manual_zero_h;
  document.getElementById("e-info").textContent =
    `${ed.path} · times in ${ed.timezone}` + (ed.editable ? "" : " · editing is turned off on this server (read-only)");
  const table = document.getElementById("e-table");
  if (!full) {
    table.querySelectorAll("tr.ed-row").forEach((tr) => {
      const row = ed.rows[Number(tr.dataset.i)];
      if (!row) return;
      tr.querySelector(".ed-pred").textContent = edPredictionText(row);
    });
    table.querySelectorAll("tbody.ed-visit").forEach((tb) => {
      const v = edVisits(ed.rows)[Number(tb.dataset.v)];
      const cell = tb.querySelector(".ed-varrive");
      if (v && cell) cell.textContent = edVisitText(v);
    });
    return;
  }
  document.getElementById("ed-stations").innerHTML = ed.stations.map((s) => `<option value="${esc(s)}">`).join("");
  document.getElementById("ed-events").innerHTML = ed.events.map((s) => `<option value="${esc(s)}">`).join("");
  document.getElementById("e-head").innerHTML =
    `<th>#</th>` + ED_FIELDS.slice(0, 5).map(([, h]) => `<th>${h}</th>`).join("") +
    `<th>Predicted start</th>` + ED_FIELDS.slice(5).map(([, h]) => `<th>${h}</th>`).join("") + `<th></th>`;
  const bad = edErrorRows();
  const editable = ed.editable;
  const dis = editable ? "" : " disabled";
  const free = edFirstFree();
  const visits = edVisits(ed.rows);
  const html = visits.map((v, vi) => {
    const rows = ed.rows.slice(v.start, v.end);
    const canMove = editable && v.start >= free;
    const n = rows.length;
    const head = `<tr class="ed-vhead" data-n="v${ed.rows[v.start]._n}">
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
      const cells = ED_FIELDS.map(([k, , a]) => `<td>${edInput(k, a, row[k] ?? "", dis)}</td>`);
      cells.splice(5, 0, `<td class="ed-pred">${esc(edPredictionText(row))}</td>`);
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
  const focus = at && [at.dataset.n, a.dataset.k, a.closest("tbody").dataset.v, a.classList.contains("ed-grip")];
  table.querySelectorAll("tbody").forEach((tb) => tb.remove());
  table.insertAdjacentHTML("beforeend", html);
  if (focus) {
    const [n, k, , grip] = focus;
    const el = n
      ? table.querySelector(`tr[data-n="${n}"] ${k ? `[data-k="${k}"]` : grip ? ".ed-grip" : "button"}`)
      : null;
    if (el) el.focus();
  }
}

// ---------- structural changes ----------

// A change is an op that can be replayed on a fresh copy of the list after a save conflict:
//   {kind: "place", items: [{key} | {row}], before: key|null, station: {station, latitude, longitude}|null}
//   {kind: "remove", keys: [...]}
function edApply(rows, op) {
  if (op.kind === "remove") {
    if (!op.keys.every((k) => rows.some((r) => r._k === k))) return null;
    return rows.filter((r) => !op.keys.includes(r._k));
  }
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

// Notes for visits merged or split by a change, e.g. "L2: two visits merged into one".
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
  const before = ed.rows.slice();
  const after = edApply(ed.rows, op);
  if (!after) return;
  ed.rows = after;
  edOps.push(op);
  edSeq++;
  edDirty = true;
  edErrors = [];
  const notes = [note, ...edVisitNotes(before, after)].filter(Boolean);
  edMessage = notes.length ? [notes.join(" · "), ""] : null;
  renderEdit(true);
  edAutoSave();
}

function edStationOf(row) {
  return { station: row.station, latitude: row.latitude ?? "", longitude: row.longitude ?? "" };
}

// Move rows [start, end) to before row `gap` (an index into the current rows).
// `into`: a row of the visit an event joins, or null to keep its station.
function edMove(start, end, gap, into = null) {
  const rows = ed.rows;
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
    latitude: station ? station.latitude : "", longitude: station ? station.longitude : "",
  });
}

function edInsert(gap, near) {
  const row = edBlank(near ? edStationOf(near) : null);
  const before = gap < ed.rows.length ? ed.rows[gap]._k : null;
  edChange({ kind: "place", items: [{ row }], before, station: null }, null);
  const input = document.querySelector(`#e-table tr[data-i="${ed.rows.indexOf(row)}"] [data-k="${row.station ? "event" : "station"}"]`);
  if (input) input.focus();
}

function edDelete(i) {
  const row = ed.rows[i];
  if ((row.id || row.row) && (row.notes || row.expected_start) &&
      !confirm(`Delete ${row.event || "this event"} at ${row.station}? It has notes or an expected start.`)) return;
  edChange({ kind: "remove", keys: [row._k] }, `Deleted ${row.event || "row"}${row.station ? ` (${row.station})` : ""}`);
}

function edRowAction(action, i) {
  const rows = ed.rows;
  const visits = edVisits(rows);
  const vi = visits.findIndex((v) => i >= v.start && i < v.end);
  const v = visits[vi];
  if (action === "up") edMove(i, i + 1, i - 1);
  else if (action === "down") edMove(i, i + 1, i + 2);
  else if (action === "insert") edInsert(i + 1, rows[i]);
  else if (action === "delete") edDelete(i);
  else if (action === "vup" && vi > 0) edMove(v.start, v.end, visits[vi - 1].start);
  else if (action === "vdown" && vi < visits.length - 1) edMove(v.start, v.end, visits[vi + 1].end);
  else if (action === "vadd") edInsert(v.end, rows[v.end - 1]);
}

// ---------- saving ----------

const edFilled = (r) => ED_FIELDS.some(([k]) => String(r[k] ?? "").trim() !== "");
const edComplete = () => ed.rows.every((r) => String(r.station).trim() && String(r.event).trim());

function edAutoSave() {
  if (!ed.editable) return;
  if (!edComplete()) {
    edAutoPending = true;
    const note = edMessage ? `${edMessage[0]} · ` : "";
    edMessage = [`${note}not saved yet: fill in the station and event of new rows`, ""];
    renderEditStatus();
    return;
  }
  edAutoPending = false;
  edPut(true);
}

async function edPut(auto) {
  if (!ed || !ed.editable) return;
  if (edBusy) {
    edSaveAgain = true;
    return;
  }
  if (!auto) ed.rows = ed.rows.filter(edFilled); // so error row numbers match the table
  const sent = ed.rows.slice();
  const seq = edSeq;
  const prefix = auto && edMessage && edMessage[0] !== "Saving…" ? `${edMessage[0]} · ` : "";
  edBusy = true;
  edMessage = [`${prefix}saving…`, ""];
  renderEditStatus();
  let retry = false;
  try {
    const r = await fetch(EVENTS_URL, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ version: ed.version, rows: sent }),
    });
    const body = await r.json().catch(() => ({}));
    if (r.ok) {
      sent.forEach((row, i) => {
        row.id = body.ids[i];
        row._k = row.id;
      });
      ed.version = body.version;
      ed.modified = body.modified;
      edOps = [];
      edErrors = [];
      edTyped = edTyped && edSeq !== seq;
      edDirty = edSeq !== seq;
      edMessage = [`${prefix}saved · updating ETAs…`, "ok"];
      edWatchSchedule(prefix);
    } else if (r.status === 409) {
      retry = await edRebase();
    } else {
      edErrors = body.errors || [];
      edMessage = [body.error || `Save failed: HTTP ${r.status}`, "bad"];
    }
  } catch (err) {
    edMessage = [`Save failed: ${err.message || err}`, "bad"];
  }
  edBusy = false;
  renderEdit(true);
  if (retry || (edSaveAgain && edDirty && edComplete())) {
    edSaveAgain = false;
    edPut(true);
  }
}

// Someone else saved first: replay our moves, adds and deletes on their version.
async function edRebase() {
  const conflict = [
    "The events list was changed by someone else since you loaded it. Reload (Discard changes) to see it, then make your edit again.",
    "bad",
  ];
  if (edTyped || !edOps.length) {
    edMessage = conflict;
    return false;
  }
  try {
    const r = await fetch(EVENTS_URL, { cache: "no-store" });
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    const fresh = await r.json();
    fresh.rows.forEach(edTag);
    let rows = fresh.rows;
    for (const op of edOps) {
      rows = edApply(rows, op);
      if (!rows) {
        edMessage = conflict;
        return false;
      }
    }
    Object.assign(ed, fresh, { rows });
    edMessage = ["Someone else changed the list; your changes were applied to their version", ""];
    return true;
  } catch (err) {
    edMessage = conflict;
    return false;
  }
}

// After a save, refresh the schedule every 2 s until the predictor has used the new list.
function edWatchSchedule(prefix) {
  clearTimeout(edWatchTimer);
  const giveUp = Date.now() + 30000;
  const tick = async () => {
    await load(); // app.js: fetches schedule.json and redraws
    if (edBusy) return;
    if (edScheduleCurrent()) {
      if (!edDirty) edMessage = [`${prefix}saved · ETAs updated`, "ok"];
    } else if (Date.now() < giveUp) {
      edWatchTimer = setTimeout(tick, 2000);
      return;
    } else if (!edDirty) {
      edMessage = ["Saved, but the schedule has not been updated yet: is `aibol run` running?", "bad"];
    }
    renderEdit(true);
  };
  edWatchTimer = setTimeout(tick, 1500);
}

// ---------- dragging (pointer events: mouse, touch and pen alike) ----------

function edDropTarget(x, y) {
  const table = document.getElementById("e-table");
  const visits = edVisits(ed.rows);
  const free = edFirstFree();
  const el = document.elementFromPoint(x, y);
  const tb = el && el.closest("#e-table tbody.ed-visit");
  let t = null;
  if (!tb) {
    const bodies = table.querySelectorAll("tbody.ed-visit");
    const last = bodies[bodies.length - 1];
    if (last && y > last.getBoundingClientRect().bottom) t = { gap: ed.rows.length, y: last.getBoundingClientRect().bottom, into: null };
  } else {
    const v = visits[Number(tb.dataset.v)];
    const tr = el.closest("tr");
    if (drag.kind === "visit") {
      const r = tb.getBoundingClientRect();
      t = y < r.top + r.height / 2 ? { gap: v.start, y: r.top } : { gap: v.end, y: r.bottom };
    } else if (tr && tr.classList.contains("ed-vhead")) {
      t = { gap: v.start, y: tr.getBoundingClientRect().bottom, into: ed.rows[v.start] };
    } else if (tr) {
      const i = Number(tr.dataset.i);
      const r = tr.getBoundingClientRect();
      t = y < r.top + r.height / 2 ? { gap: i, y: r.top, into: ed.rows[i] } : { gap: i + 1, y: r.bottom, into: ed.rows[i] };
    }
  }
  if (!t) return null;
  t.ok = t.gap >= free;
  t.noop = t.gap >= drag.start && t.gap <= drag.end && !(t.into && edStationOf(t.into).station.trim().toLowerCase() !== ed.rows[drag.start].station.trim().toLowerCase());
  return t;
}

function edShowTarget() {
  const line = document.getElementById("ed-drop");
  const t = drag.target;
  document.body.classList.toggle("ed-nodrop", !!t && !t.ok);
  if (!t || !t.ok || t.noop) {
    line.hidden = true;
    return;
  }
  const r = document.getElementById("e-table").getBoundingClientRect();
  line.hidden = false;
  line.style.top = `${t.y - 2}px`;
  line.style.left = `${Math.max(r.left, 0)}px`;
  line.style.width = `${Math.min(r.right, window.innerWidth) - Math.max(r.left, 0)}px`;
  const joins = t.into && drag.kind === "row" &&
    edStationOf(t.into).station.trim().toLowerCase() !== ed.rows[drag.start].station.trim().toLowerCase();
  line.innerHTML = joins ? `<span>moves to ${esc(t.into.station)}</span>` : "";
}

// The ghost: a card under the pointer naming what is being moved. It appears once the pointer
// has moved a few pixels (so a click on a handle does not flash it), and sits above a finger.
function edGhostHTML() {
  const rows = ed.rows.slice(drag.start, drag.end);
  if (drag.kind === "visit") {
    const names = rows.map((r) => r.event || "(new)");
    const list = names.length > 4 ? `${names.slice(0, 4).join(", ")}, …` : names.join(", ");
    return `<b>${esc(rows[0].station) || "(no station)"}</b> <span>${rows.length} event${rows.length === 1 ? "" : "s"}: ${esc(list)}</span>`;
  }
  return `<b>${esc(rows[0].event || "(new event)")}</b> <span>${esc(rows[0].station)}</span>`;
}

function edShowGhost() {
  const g = document.getElementById("ed-ghost");
  if (!drag.moved) {
    if (Math.hypot(drag.x - drag.x0, drag.y - drag.y0) < 5) return;
    drag.moved = true;
    g.innerHTML = `${edGhostHTML()}<i></i>`;
    g.hidden = false;
  }
  const t = drag.target;
  const joins = t && t.ok && !t.noop && t.into && drag.kind === "row" &&
    edStationOf(t.into).station.trim().toLowerCase() !== ed.rows[drag.start].station.trim().toLowerCase();
  g.classList.toggle("bad", !!t && !t.ok);
  g.querySelector("i").textContent = t && !t.ok ? "can't go before done events" : joins ? `→ ${t.into.station}` : "";
  const touch = drag.pointerType === "touch";
  const w = g.offsetWidth;
  const h = g.offsetHeight;
  const x = Math.min(drag.x + (touch ? -w / 2 : 14), window.innerWidth - w - 4);
  const y = touch ? drag.y - h - 28 : drag.y + 14;
  g.style.transform = `translate(${Math.max(4, x)}px, ${Math.max(4, Math.min(y, window.innerHeight - h - 4))}px)`;
}

function edAutoScroll() {
  if (!drag) return;
  const edge = 60;
  const y = drag.y;
  const speed = y < edge ? -(edge - y) / 3 : y > window.innerHeight - edge ? (y - (window.innerHeight - edge)) / 3 : 0;
  if (speed) {
    window.scrollBy(0, speed);
    drag.target = edDropTarget(drag.x, drag.y);
    edShowTarget();
    edShowGhost();
  }
  drag.raf = requestAnimationFrame(edAutoScroll);
}

function edEndDrag(apply) {
  if (!drag) return;
  const { start, end, target } = drag;
  cancelAnimationFrame(drag.raf);
  document.querySelectorAll("#e-table .ed-dragging").forEach((el) => el.classList.remove("ed-dragging"));
  document.body.classList.remove("ed-isdragging", "ed-nodrop");
  document.getElementById("ed-drop").hidden = true;
  document.getElementById("ed-ghost").hidden = true;
  const kind = drag.kind;
  drag = null;
  if (apply && target && target.ok && !target.noop) edMove(start, end, target.gap, kind === "row" ? target.into : null);
}

function setupDrag(table) {
  table.addEventListener("pointerdown", (ev) => {
    const h = ev.target.closest(".ed-grip[data-drag]");
    if (!h || ev.button > 0 || drag || edBusy) return;
    ev.preventDefault();
    const kind = h.dataset.drag;
    let start, end;
    if (kind === "visit") {
      const v = edVisits(ed.rows)[Number(h.closest("tbody").dataset.v)];
      [start, end] = [v.start, v.end];
      h.closest("tbody").classList.add("ed-dragging");
    } else {
      start = Number(h.closest("tr").dataset.i);
      end = start + 1;
      h.closest("tr").classList.add("ed-dragging");
    }
    h.setPointerCapture(ev.pointerId);
    drag = {
      kind, start, end, target: null, moved: false, pointerType: ev.pointerType,
      x: ev.clientX, y: ev.clientY, x0: ev.clientX, y0: ev.clientY,
    };
    document.body.classList.add("ed-isdragging");
    drag.raf = requestAnimationFrame(edAutoScroll);
  });
  table.addEventListener("pointermove", (ev) => {
    if (!drag) return;
    drag.x = ev.clientX;
    drag.y = ev.clientY;
    drag.target = edDropTarget(ev.clientX, ev.clientY);
    edShowTarget();
    edShowGhost();
  });
  table.addEventListener("pointerup", () => edEndDrag(true));
  table.addEventListener("pointercancel", () => edEndDrag(false));
  document.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape" && drag) edEndDrag(false);
  });
}

// ---------- setup ----------

function setupEdit() {
  const table = document.getElementById("e-table");
  table.addEventListener("input", (ev) => {
    const k = ev.target.dataset.k;
    const tr = ev.target.closest("tr.ed-row");
    if (!k || !tr) return;
    ed.rows[Number(tr.dataset.i)][k] = ev.target.value;
    edSeq++;
    edDirty = edTyped = true;
    edMessage = edAutoPending ? edMessage : null;
    renderEdit(false);
  });
  // `change` fires when a field is left or Enter is pressed: regroup on a new station, and
  // finish an automatic save that waited for this row.
  table.addEventListener("change", (ev) => {
    const k = ev.target.dataset.k;
    if (!ev.target.closest("tr.ed-row")) return;
    if (k === "station") renderEdit(true);
    if (edAutoPending && edComplete()) edAutoSave();
  });
  table.addEventListener("click", (ev) => {
    const b = ev.target.closest("button[data-a]");
    if (!b) return;
    const tr = b.closest("tr.ed-row");
    const i = tr ? Number(tr.dataset.i) : edVisits(ed.rows)[Number(b.closest("tbody").dataset.v)].start;
    edRowAction(b.dataset.a, i);
  });
  // Keyboard moves: Alt+↑/↓ on an event's field or handle, or on a station's handle.
  table.addEventListener("keydown", (ev) => {
    if (!ev.altKey || !["ArrowUp", "ArrowDown"].includes(ev.key) || !ed.editable || edBusy) return;
    const up = ev.key === "ArrowUp";
    const grip = ev.target.closest(".ed-grip[data-drag='visit']");
    const tr = ev.target.closest("tr.ed-row");
    if (!grip && !tr) return;
    ev.preventDefault();
    let focusKey;
    if (grip) {
      const vi = Number(grip.closest("tbody").dataset.v);
      const visits = edVisits(ed.rows);
      if (up ? vi === 0 || visits[vi - 1].start < edFirstFree() : vi === visits.length - 1) return;
      focusKey = ed.rows[visits[vi].start]._k;
      edRowAction(up ? "vup" : "vdown", visits[vi].start);
      const at = ed.rows.findIndex((r) => r._k === focusKey);
      document.querySelector(`#e-table tr[data-i="${at}"]`)?.closest("tbody").querySelector(".ed-grip")?.focus();
    } else {
      const i = Number(tr.dataset.i);
      const row = ed.rows[i];
      if (edLocked(row) || (up && i - 1 < edFirstFree())) return;
      const k = ev.target.dataset.k;
      const v = edVisits(ed.rows).find((x) => i >= x.start && i < x.end);
      if (up && i === v.start) edMove(i, i + 1, i, ed.rows[i - 1]); // into the station above
      else if (!up && i === v.end - 1) edMove(i, i + 1, i + 1, ed.rows[i + 1]); // into the one below
      else edMove(i, i + 1, up ? i - 1 : i + 2);
      const at = ed.rows.indexOf(row);
      const sel = k ? `[data-k="${k}"]` : ".ed-grip";
      document.querySelector(`#e-table tr[data-i="${at}"] ${sel}`)?.focus();
    }
  });
  setupDrag(table);
  document.getElementById("e-add").addEventListener("click", () => edInsert(ed.rows.length, null));
  document.getElementById("e-save").addEventListener("click", () => edPut(false));
  document.getElementById("e-discard").addEventListener("click", () => {
    if (confirm("Discard your unsaved changes?")) {
      edMessage = null;
      loadEvents();
    }
  });
  window.addEventListener("beforeunload", (ev) => {
    if (edDirty) ev.preventDefault();
  });
}

setupEdit();
