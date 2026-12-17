# TokWatt Panel dashboard

A standalone, interactive **Panel** page for exploring the TokWatt AI
inference-energy database. It reads the CSV tables directly and runs as its own
web page; the analysis notebook can also embed the same page inline.

![status](https://img.shields.io/badge/data-TokWatt%20v0.1.0-0B7285)
![Panel](https://img.shields.io/badge/built%20with-Panel-0B7285)

## What the page shows

| Section | What it answers |
|---|---|
| Live headline | One-sentence message title for the current scenario (carbon per request, plus how the grid and task compare) — answers the 5-second test |
| Five scenario cards | Reference energy, reported range, grid footprint, personal daily use, population scale — baseline cards stay neutral and only **Grid footprint** carries the accent |
| Three-beat story | Auto-written **context → conflict → resolution** narrative focused on meaning, not repeating the card numbers |
| Country report card | Live filter chips for the current task, grid, requests and population, a QR code preview with its share URL, and a **Download PDF report** button |
| Task scale | Every published estimate and every task reference on one logarithmic ladder, with Wh on the bottom axis and mgCO₂e on the selected grid on the top axis; the selected task is highlighted |
| Grid context | The selected task on the lowest- and highest-carbon grids, plus the chosen country's grid (whiskers show reported ranges), with a compact **Where does your grid rank?** histogram strip of all 220 grid records underneath; the selected grid's bin and exact position are marked in the accent colour and its rank is written out |
| Evidence explorer | Every harmonized estimate behind the selected task (Wh bottom axis, selected-grid mgCO₂e top axis), split into reference-set and outside-reference-set rows |
| Measurement boundary | Dataset-wide share of published estimates that count accelerators, host hardware, idle capacity, facility overhead, embodied hardware |
| Evidence concentration | Dataset-wide row counts by source and method; the leading source and method are highlighted in one accent and annotated, with a reminder that rows are not independent replication |
| Evidence table | Selected-task rows with reported Wh, harmonization factor, harmonized Wh, selected-grid CO₂e and source |
| Downloads | Per-country PDF report (in the report card and the sidebar), filtered evidence CSV (including the selected-grid carbon column) and the full task-defaults CSV |
| About the data (footer) | Dataset counters (134 estimates, 22 sources, 19 task references, 220 grid records), licences, citation and source links |

Controls: inference task, grid region filter, grid search, electricity grid,
requests per person per day, and population scale. The sidebar holds only these
controls, the country-report export button and a collapsible **How to read
this** guide; the sidebar toggle closes it completely and the main column
expands to full width. Task and grid choices update the live headline, all five
cards, the three-beat story, the report chips, QR link and download filename, the
chart carbon axes and hovers, the grid-rank strip, and the evidence table/CSV.
The boundary and concentration charts describe the whole database and are
explicitly labelled *dataset-wide* (they do not depend on the scenario).

### Searchable grid picker and grid rank strip

- **Grouped, searchable grid picker:** the **Electricity grid** list is grouped
  by continent with `<optgroup>` headers — Africa (56 grids), Americas (49), Asia
  (51), Europe (41), Oceania (15) and a separate **Regional aggregates** group
  for the eight OWID records (Africa, Asia, Europe, European Union (27), North
  America, Oceania, South America, World). The **Region** dropdown narrows the
  groups to one continent or aggregate group. The **Find a grid** search box
  filters live on every keystroke: prefix matches are ranked first, so `ger`
  selects Germany, and if the current selection falls out of the filtered list
  the first match is selected automatically. A small line under the picker shows
  how many grids match; when nothing matches, the picker is disabled, the hint
  says *No grids match — try another name or region*, and the rest of the page
  keeps the last valid selection until the search is cleared. **Reset scenario**,
  share-link restore and opening a fresh session all clear the region/search
  filters and restore the full grouped list.
- **Where does your grid rank?** The *Grid carbon context* card keeps its
  cleanest-and-dirtiest bars on top and adds a compact strip below: a histogram
  of all 220 grid records ordered from cleanest to dirtiest on the same
  mgCO₂e-per-request axis, with the selected grid's bin highlighted in the
  accent colour, a dotted accent line and dot at its exact intensity, and a
  caption such as *Nigeria is the 106th cleanest of 220 grid records*. The strip
  updates with both the task (axis scaling) and the grid, and it is included on
  page 2 of the PDF report.

### Dark mode, motion and shareable reports

- **Dark / light mode:** the pill button in the header switches the whole page
  between the light canvas and a dark navy palette (**Dark mode** / **Light
  mode**). CSS variables flip instantly on the client, the choice is stored in a
  `tokwatt-theme` cookie and `localStorage` (so reloads and reopened tabs keep
  it), and the Plotly charts re-render server-side with dark-aware text, grid,
  reference and accent colours. The PDF report always uses the light print
  palette.
- **Animations:** cards rise and fade in with staggered KPI delays, headlines
  and report panels animate into view, buttons and cards lift on hover, the QR
  preview gently floats, and the main column has a slim custom scrollbar.
  `prefers-reduced-motion` turns the motion off.
- **PDF report:** **Download PDF report** builds a four-page A4 report locally
  with matplotlib — page 1 has the scenario chips, live headline, five KPIs,
  the three-beat story, the reading guide and a QR code; page 2 the task energy
  ladder and grid carbon context including the grid-rank strip; page 3 the task
  evidence chart and the measurement-boundary chart; page 4 the evidence
  concentration charts, the selected-task evidence table and the data citation.
  Reports are cached per scenario, so repeat clicks are instant. The filename
  tracks the filters, e.g. `tokwatt_france_video_generation_report.pdf`.
- **QR code and share links:** the QR code (and the URL printed beneath it)
  encodes `/?task=<task_id>&country=<grid>&requests=<n>&population=<n>` using
  the live host/port of the running page. Scanning it or opening the link
  restores the task, grid and both sliders on load (unknown values fall back to
  the defaults and out-of-range numbers are clamped). The same filters feed the
  PDF, so the printed report and the live page always agree.
- **One tab, one session:** the page is built by a per-session factory,
  `create_app()`. Panel calls it once for every browser session, so widgets,
  filters, dark/light state, share-link restore and file-download transfers are
  never shared between tabs. Clicking either **Download PDF report** button once
  downloads exactly one file in that tab and never triggers a download in another
  open tab. The PDF callbacks close over the values the visible card was rendered
  with, so a click cannot pick up stale filters from another session. This works
  for `pn.serve(create_app)` (launcher and notebook) and for
  `python -m panel serve panel_dashboard/tokwatt_panel_dashboard.py`.

The layout applies the chapter's visualization principles:

- **One purpose, KPIs first:** one question per page, a live message headline, then
  the five KPI cards before the supporting charts and rows.
- **Storytelling:** the narrative follows context → conflict → resolution and ends
  with a concrete reading action (use the ladder, grid chart and reported range).
- **Focus and annotation:** one accent colour marks the takeaway — the selected
  task/grid and leading source/method bars. Baseline cards, other marks
  and the hero stay neutral slate/ink; key values are annotated directly (e.g. the
  top source share on the concentration chart).
- **Less is more:** each top layer does one job — the headline carries only the
  message (no stat badges), KPI cards hold the exact numbers with no micro-badge
  chips, and the story interprets them. Dataset metadata moved from the hero to
  the **About the data** footer; the reading guide collapsed into a `? How to read
  this` disclosure; duplicate section counters were removed; the carbon top axes
  keep one consistent violet encoding.

## Run it

### From the notebook

Open `notebooks/tokwatt_inference_energy_dashboard.ipynb`, run the cells, and use
the **Full interactive dashboard (Panel)** section at the end. That cell starts
the page in the background against a free local port and embeds the live page in
an iframe, so no terminal or second browser tab is needed. Re-running the cell
stops the previous local server first. The dashboard imports `panel`, `plotly`,
`matplotlib` (PDF report) and `qrcode` (QR preview), so install the dashboard
requirements in the notebook kernel:

```powershell
python -m pip install -r panel_dashboard/requirements.txt
```

The embedded view is live while the kernel runs; a static HTML export will not
start the server. The report QR code uses the iframe's `127.0.0.1:<port>` origin,
so a phone scanning it can only open the page while both devices can reach that
address (use a shared/LAN address or a public deployment for phone sharing).

### As a standalone page

From the repository root (`tpdvfinal`):

```powershell
python -m pip install -r panel_dashboard/requirements.txt
python panel_dashboard/serve_dashboard.py
```

The browser opens at `http://127.0.0.1:5006/` when using the launcher.
Use `--port 5010 --no-show` to change the port or suppress the browser.

Alternatively, use Panel's own server:

```powershell
python -m panel serve panel_dashboard/tokwatt_panel_dashboard.py --show
```

Panel opens the page at the printed URL, normally
`http://localhost:5006/tokwatt_panel_dashboard`. Keep that exact host and avoid
adding a trailing slash after the app name: Panel's named route serves the
static assets relatively and only accepts the `localhost` websocket origin
unless you pass `--allow-websocket-origin`. Share and QR links generated in this
mode keep the `/tokwatt_panel_dashboard` path. Or, from inside
`panel_dashboard/`:

```powershell
python -m panel serve tokwatt_panel_dashboard.py --show
```

## Data discovery

The page looks for `estimates.csv` in these places, in order:

1. `$TOKWATT_DATA_DIR`, if set;
2. `../tokwatt/data` relative to this folder (the normal repository layout);
3. `tokwatt/data` under the current working directory;
4. `data` under the current working directory;
5. a recursive search for `estimates.csv` in those candidate folders;
6. `/kaggle/input`, for Kaggle notebooks.

If the ten tables live elsewhere, set the folder explicitly:

```powershell
$env:TOKWATT_DATA_DIR = "C:\path\to\tokwatt\data"
python panel_dashboard/serve_dashboard.py
```

## Audit status

- The bundled dataset contains **134 estimates from 22 sources**; the page loads all ten CSV tables from `tokwatt/data/`.
- The included smoke test renders every task selector, every grid record and an
  extreme one-billion-person scenario (240 views) without exceptions, and checks
  that switching grid changes the evidence table's carbon column and the live
  headline, that the story contains its three beats, that the focus and
  annotation marks are present, that light and dark chart palettes differ, and
  that the share URL, QR image, 4-page PDF report and session state restore work.
  It also checks the six grid groups cover all 220 records, region/search
  filtering and no-match handling, the rank-strip traces, marker position, rank
  annotation and ordinal wording, and that `create_app()` returns a fresh
  template for each session.
- Live browser checks confirmed the grouped picker: typing `germ` selected
  Germany with a `1 of 220 grid shown` hint, the Region filter narrowed the
  picker to Asia (51 grids), `zzz` disabled the picker with the no-match hint
  and recovered when cleared, **Reset scenario** restored the full list and
  Nigeria, and opening a share link in a dark-cookie session restored task,
  grid, both sliders and dark mode. The rank strip rendered correctly in light
  and dark palettes for both Nigeria and France, with no console errors.
- Two headless Chrome sessions connected to the same server confirmed the
  download fix: one real click on the sidebar PDF button in session A produced
  exactly one `FileDownload` transfer and one downloaded file in A, zero in B;
  each report-card click and sidebar click produced exactly one transfer in the
  clicking session only, and switching the grid in A left B unchanged. The same
  isolation and the named-route QR link were confirmed under
  `python -m panel serve panel_dashboard/tokwatt_panel_dashboard.py`.
- Headless Chrome confirmed live websocket updates: switching the electricity
  grid changes the live headline, all five KPI cards, the three-beat story, the
  evidence table carbon column and the top carbon axis ticks of the ladder and
  evidence charts; a zero-carbon grid shows a clear note instead of a broken log
  axis.
- Live browser checks covered the new controls: the header button toggles light
  and dark mode (CSS variables, Plotly palette and button label flip, the cookie
  persists across reloads, and toggling back restores the light palette); opening
  a share link in a fresh session restores task, grid and both sliders and
  produces the matching report URL, chips and QR preview; both **Download PDF
  report** buttons and the two CSV exports download valid files whose names and
  contents track the active filters; no console errors were logged.
- The PDF layout was inspected by rendering every page of default, video/France,
  zero-carbon and 20-row scenarios and checking text spans for overlaps or
  out-of-page text (clean after fixes).
- The full notebook was executed headlessly with `jupyter nbconvert`: all cells
  complete, and the final cell starts the dashboard and emits the iframe.
- A headless Chrome screenshot of the live page at 1440 px confirmed the five KPI
  cards sit in one row and the charts populate over the websocket. The launcher
  and notebook allow the exact `127.0.0.1` and `localhost` origins they serve.
- The page's own template render (`server_doc`) was exercised headlessly to catch
  server-only widget issues; the task selector now uses a label→id mapping
  because Panel 1.11 does not normalize list-of-tuples options at render time.
- The derived task-default values are read from `task_defaults.csv`; the page
  does not recompute or alter them.
- Known limitation: whiskers are the reported low–high intervals (IQR, range or
  mean ± SD), not confidence intervals. Carbon figures are operational
  scenarios, not claims about where a provider served a request.

## Files

| File | Purpose |
|---|---|
| `tokwatt_panel_dashboard.py` | The Panel page: data loading, figures, cards, table, layout and the per-session `DashboardSession` / `create_app()` factory |
| `serve_dashboard.py` | Small launcher that serves `create_app` with `pn.serve` |
| `smoke_test.py` | Headless check that renders every task and grid and validates the grouped picker, rank strip, CSV, PDF, QR, theme, share-link and per-session logic |
| `requirements.txt` | Panel, Plotly, pandas, NumPy, matplotlib and qrcode |
| `README.md` | This file |

## Data and licence

TokWatt v0.1.0: Bahi, A. (2026). *TokWatt: an open, boundary-annotated database
of AI inference energy* (v0.1.0). Data CC BY 4.0; code MIT.

- Repository: <https://github.com/AraoufBh/tokwatt>
- Kaggle: <https://www.kaggle.com/datasets/abderaoufbahi/tokwatt-ai-inference-energy-database>
- Paper: <https://arxiv.org/abs/2610.39846>

The harmonization convention is **server + facility overhead**: active
accelerators, host hardware and facility overhead are included; idle capacity
and embodied hardware are excluded. Accelerator-only values are scaled by 1.72
and server-level values without PUE by 1.13 where the boundary fields permit
it; already-comprehensive, heuristic or undisclosed boundaries are left
unchanged and flagged.
