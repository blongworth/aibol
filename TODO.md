# To do

- **Type checking with ty.** `ty check` reports 277 diagnostics (98 in `src`, 179 in
  `tests`), almost all values that may be `None` used after checks ty cannot follow
  (`Station | None` from `StationTable.lookup`, `PlanRow | None`, `float | None`).
  Add ty as a dev dependency, fix `src`, then add `ty check` to CI.
- **Browser checks** left in `add-cruise-schedule-predictor`: drag and drop with
  mouse and touch (11.5), and two-browser editing: lock, takeover, leave dialog,
  publish, discard (12.7).
- **Archive finished OpenSpec changes**, starting with `add-cruise-schedule-predictor`
  (it defines the capabilities the others modify) once its browser checks pass.
- **ELOG at sea:** run `aibol elog-probe` on the next cruise's logbook, and confirm the
  login form fields (`uname`, `upwd`) on an ELOG that needs a login.
- **`weight-recent-history` branch** (unmerged, 2026-12-19): replaces vessel weighting
  with recency weighting. Decide whether to keep it, now that
  `weight-same-vessel-history` is merged.
