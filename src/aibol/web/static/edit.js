// Edit view (#edit): change the upcoming events list and save it to the server.
// Uses helpers and the schedule data (`data`) from app.js.
"use strict";

const EVENTS_URL = "api/events";
let ed = null; // {version, modified, editable, timezone, path, rows, stations, events}
let edDirty = false;
let edBusy = false;
let edMessage = null; // [text, kind]
let edErrors = []; // validation errors from the last save
let edLoadError = null;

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

async function loadEvents() {
  try {
    const r = await fetch(EVENTS_URL, { cache: "no-store" });
    if (!r.ok) throw new Error(r.status === 404 ? "this server has no edit support" : `HTTP ${r.status}`);
    ed = await r.json();
    edDirty = false;
    edErrors = [];
    edLoadError = null;
  } catch (err) {
    edLoadError = err.message || String(err);
  }
  renderEdit(true);
}

// The schedule's prediction for a file row, if the schedule was made from this version of the file.
function edPrediction(row) {
  if (!data || !row.row) return null;
  const made = d(data.plan && data.plan.modified);
  if (ed.modified && (!made || made < d(ed.modified) - 1000)) return { pending: true };
  return data.events.find((e) => e.kind === "activity" && e.row === row.row) || null;
}

function edPredictionText(row) {
  const p = edPrediction(row);
  if (!p) return row.row ? "" : "new row";
  if (p.pending) return "updating…";
  if (p.state === "done") return `done ${local(d(p.start))}`;
  if (p.state === "skip") return "skipped";
  if (p.state === "in_progress") return `started ${local(d(p.start))}`;
  let s = local(d(p.start));
  if (p.label === "manual" && p.manual_weight > 0) s += ` · manual ${Math.round(p.manual_weight * 100)}%`;
  else if (p.label) s += ` · ${p.label}`;
  else if (p.start_p10) s += ` (${range(p.start_p10, p.start_p90)})`;
  return s;
}

function edRowState(row) {
  const p = edPrediction(row);
  return p && !p.pending ? p.state : "pending";
}

function edErrorRows() {
  const rows = new Set();
  for (const e of edErrors) {
    const m = /^row (\d+)/.exec(e);
    if (m) rows.add(Number(m[1]));
  }
  return rows;
}

function edInput(key, attrs, value, disabled) {
  if (key === "status") {
    const opts = [["", "planned"], ["done", "done"], ["skip", "skip"]]
      .map(([v, t]) => `<option value="${v}"${v === value ? " selected" : ""}>${t}</option>`)
      .join("");
    return `<select data-k="status"${disabled}>${opts}</select>`;
  }
  return `<input data-k="${key}" ${attrs} value="${esc(value)}"${disabled}>`;
}

// Full redraw of the table only on load and on structural changes; typing must not lose focus.
function renderEdit(full = false) {
  const msg = document.getElementById("e-msg");
  const errBox = document.getElementById("e-errors");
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
  errBox.innerHTML = edErrors.length
    ? `<h2>Not saved: fix these and save again</h2><ul>${edErrors.map((e) => `<li>${esc(e)}</li>`).join("")}</ul>`
    : "";
  document.getElementById("e-save").disabled = !ed || !ed.editable || !edDirty || edBusy;
  document.getElementById("e-discard").disabled = !ed || !edDirty || edBusy;
  document.getElementById("e-add").disabled = !ed || !ed.editable;
  if (!ed) return;

  document.getElementById("e-full").textContent = ed.manual_full_h;
  document.getElementById("e-zero").textContent = ed.manual_zero_h;
  document.getElementById("e-info").textContent =
    `${ed.path} · times in ${ed.timezone}` + (ed.editable ? "" : " · editing is turned off on this server (read-only)");
  if (!full) {
    document.querySelectorAll("#e-rows tr").forEach((tr, i) => {
      const cell = tr.querySelector(".ed-pred");
      if (cell && ed.rows[i]) cell.textContent = edPredictionText(ed.rows[i]);
    });
    return;
  }
  document.getElementById("ed-stations").innerHTML = ed.stations.map((s) => `<option value="${esc(s)}">`).join("");
  document.getElementById("ed-events").innerHTML = ed.events.map((s) => `<option value="${esc(s)}">`).join("");
  document.getElementById("e-head").innerHTML =
    `<th>#</th>` + ED_FIELDS.slice(0, 5).map(([, h]) => `<th>${h}</th>`).join("") +
    `<th>Predicted start</th>` + ED_FIELDS.slice(5).map(([, h]) => `<th>${h}</th>`).join("") + `<th></th>`;
  const bad = edErrorRows();
  const dis = ed.editable ? "" : " disabled";
  let prev = null;
  document.getElementById("e-rows").innerHTML = ed.rows
    .map((row, i) => {
      const cls = [edRowState(row)];
      if (row.station !== prev) cls.push("visit-start");
      prev = row.station;
      if (bad.has(i + 1)) cls.push("ed-bad");
      const cells = ED_FIELDS.map(([k, , a]) => `<td>${edInput(k, a, row[k] ?? "", dis)}</td>`);
      cells.splice(5, 0, `<td class="ed-pred">${esc(edPredictionText(row))}</td>`);
      const tools = ed.editable
        ? `<td class="ed-tools">
            <button type="button" data-a="up" title="Move up" aria-label="Move up"${i === 0 ? " disabled" : ""}>↑</button>
            <button type="button" data-a="down" title="Move down" aria-label="Move down"${i === ed.rows.length - 1 ? " disabled" : ""}>↓</button>
            <button type="button" data-a="insert" title="Insert a row below" aria-label="Insert a row below">+</button>
            <button type="button" data-a="delete" title="Delete row" aria-label="Delete row">✕</button>
          </td>`
        : "<td></td>";
      return `<tr class="${cls.join(" ")}" data-i="${i}"><td class="ed-n">${i + 1}</td>${cells.join("")}${tools}</tr>`;
    })
    .join("");
}

function edChanged(note = null) {
  edDirty = true;
  edMessage = note;
  renderEdit(false);
}

function edRowAction(action, i) {
  const rows = ed.rows;
  const blank = () => ({ station: rows[i] ? rows[i].station : "", event: "", status: "", duration_min: "", expected_start: "", notes: "", latitude: "", longitude: "" });
  if (action === "up" && i > 0) [rows[i - 1], rows[i]] = [rows[i], rows[i - 1]];
  else if (action === "down" && i < rows.length - 1) [rows[i + 1], rows[i]] = [rows[i], rows[i + 1]];
  else if (action === "insert") rows.splice(i + 1, 0, blank());
  else if (action === "delete") rows.splice(i, 1);
  else if (action === "add") rows.push(blank());
  edErrors = [];
  edChanged();
  renderEdit(true);
}

async function edSave() {
  if (!ed || edBusy) return;
  // Rows with nothing in them are dropped, so error row numbers match the table.
  ed.rows = ed.rows.filter((r) => ED_FIELDS.some(([k]) => String(r[k] ?? "").trim() !== ""));
  edBusy = true;
  edMessage = ["Saving…", ""];
  renderEdit(true);
  try {
    const r = await fetch(EVENTS_URL, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ version: ed.version, rows: ed.rows }),
    });
    const body = await r.json().catch(() => ({}));
    if (r.ok) {
      edBusy = false;
      await loadEvents();
      edMessage = [`Saved ${body.rows} rows. The schedule updates within about a minute.`, "ok"];
    } else {
      edErrors = body.errors || [];
      edMessage = [body.error || `Save failed: HTTP ${r.status}`, "bad"];
    }
  } catch (err) {
    edMessage = [`Save failed: ${err.message || err}`, "bad"];
  }
  edBusy = false;
  renderEdit(true);
}

function setupEdit() {
  const rowsEl = document.getElementById("e-rows");
  rowsEl.addEventListener("input", (ev) => {
    const k = ev.target.dataset.k;
    const tr = ev.target.closest("tr");
    if (!k || !tr) return;
    ed.rows[Number(tr.dataset.i)][k] = ev.target.value;
    edChanged();
  });
  rowsEl.addEventListener("click", (ev) => {
    const b = ev.target.closest("button[data-a]");
    if (b) edRowAction(b.dataset.a, Number(b.closest("tr").dataset.i));
  });
  document.getElementById("e-add").addEventListener("click", () => edRowAction("add", ed.rows.length - 1));
  document.getElementById("e-save").addEventListener("click", edSave);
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
