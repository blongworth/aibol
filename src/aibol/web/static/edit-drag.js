// Edit view: dragging stations and events (pointer events: mouse, touch and pen alike).
// Uses the edit view's state and helpers from edit.js (edRows, edVisits, edMove, ...).
"use strict";

let drag = null;

function edDropTarget(x, y) {
  const table = document.getElementById("e-table");
  const visits = edVisits(edRows);
  const free = edFirstFree();
  const el = document.elementFromPoint(x, y);
  const tb = el && el.closest("#e-table tbody.ed-visit");
  let t = null;
  if (!tb) {
    const bodies = table.querySelectorAll("tbody.ed-visit");
    const last = bodies[bodies.length - 1];
    if (last && y > last.getBoundingClientRect().bottom) t = { gap: edRows.length, y: last.getBoundingClientRect().bottom, into: null };
  } else {
    const v = visits[Number(tb.dataset.v)];
    const tr = el.closest("tr");
    if (drag.kind === "visit") {
      const r = tb.getBoundingClientRect();
      t = y < r.top + r.height / 2 ? { gap: v.start, y: r.top } : { gap: v.end, y: r.bottom };
    } else if (tr && tr.classList.contains("ed-vhead")) {
      t = { gap: v.start, y: tr.getBoundingClientRect().bottom, into: edRows[v.start] };
    } else if (tr) {
      const i = Number(tr.dataset.i);
      const r = tr.getBoundingClientRect();
      t = y < r.top + r.height / 2 ? { gap: i, y: r.top, into: edRows[i] } : { gap: i + 1, y: r.bottom, into: edRows[i] };
    }
  }
  if (!t) return null;
  t.ok = t.gap >= free;
  t.noop = t.gap >= drag.start && t.gap <= drag.end && !(t.into && edStationOf(t.into).station.trim().toLowerCase() !== edRows[drag.start].station.trim().toLowerCase());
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
    edStationOf(t.into).station.trim().toLowerCase() !== edRows[drag.start].station.trim().toLowerCase();
  line.innerHTML = joins ? `<span>moves to ${esc(t.into.station)}</span>` : "";
}

// The ghost: a card under the pointer naming what is being moved. It appears once the pointer
// has moved a few pixels (so a click on a handle does not flash it), and sits above a finger.
function edGhostHTML() {
  const rows = edRows.slice(drag.start, drag.end);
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
    edStationOf(t.into).station.trim().toLowerCase() !== edRows[drag.start].station.trim().toLowerCase();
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
    if (!h || ev.button > 0 || drag || !edMine) return;
    ev.preventDefault();
    const kind = h.dataset.drag;
    let start, end;
    if (kind === "visit") {
      const v = edVisits(edRows)[Number(h.closest("tbody").dataset.v)];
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

setupDrag(document.getElementById("e-table"));
