# ELOG test pages

Saved 2026-12-22 from the AR105-03 science event log, a PSI elogd 3.1.4
(`Server: ELOG HTTP 3.1.4-98d4bc9`) readable by guests. The logbook holds 20
entries, 2026-11-28 to 2026-12-09. Author names are replaced by
`observer1`/`observer2`; nothing else is changed.

| File | URL (base `http://elog.whoi.edu:8026/ar105-03-SE/`) | Content-Type |
| --- | --- | --- |
| `ar105-03-SE.csv1.csv` | `?mode=CSV1&last=30&npp=1000` | `text/plain` |
| `ar105-03-SE.csv3.csv` | `?mode=CSV3&last=30&npp=1000` | `text/plain` |
| `ar105-03-SE.xml` | `?mode=XML&last=30&npp=1000` | `text/plain` |
| `ar105-03-SE.list.html` | `?last=30&npp=1000` | `text/html;charset=ISO-8859-1` |
| `ar105-03-SE.rss.xml` | `elog.rdf` | `text/xml;charset=ISO-8859-1` |
| `login.html` | none: written by hand after elogd's login form (`uname`, `upwd`, `redir`) | |

What these show:

- Exports ignore `npp` and are never paged. An empty window gives a CSV header
  with no rows, not an HTML page.
- `dateTime8601` carries an offset (`+00:00`). `Date` is RFC 2822 with a
  double space (`Sat  28 Nov 2026 14:53:38 +0000`).
- Missing values are the string `NaN`.
- The HTML list shows only the logbook's list columns: no `Date` or
  `dateTime8601`, only `GPS_Time` (`2026/11/28 14:53:32`) and `dateTimeUTC`.
  Its rows have no closing `</tr>`.
- The RSS item titles are attribute values joined by commas, without names,
  and empty attributes are left out. That is why the source does not use RSS.
