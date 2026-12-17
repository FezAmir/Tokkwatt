# IMPORTANT — How to run and submit this project

This folder is the complete TokWatt submission: the analysis notebook, the
TokWatt data release, and the interactive Panel dashboard.

## 1. Install (once)

Use Python 3.10 or newer (tested on Python 3.14). From this folder:

```powershell
python -m pip install -r panel_dashboard/requirements.txt
```

This installs Panel, Plotly, pandas, NumPy, matplotlib and qrcode.

## 2. Run it

### Option A — Notebook (recommended)

1. Open `notebooks/tokwatt_inference_energy_dashboard.ipynb`.
2. Select the project Python kernel and run all cells top to bottom.
3. The final cell starts the Panel dashboard on a free local port and embeds
   it inline in the notebook.

Run the notebook locally — remote notebook hosts (e.g. Kaggle) cannot serve
the embedded localhost panel.

### Option B — Standalone dashboard

From this folder:

```powershell
python panel_dashboard/serve_dashboard.py
```

The browser opens at <http://127.0.0.1:5006/>.
Use `--port 5010 --no-show` to pick another port or skip opening the browser.

Alternative with Panel's own server:

```powershell
python -m panel serve panel_dashboard/tokwatt_panel_dashboard.py --show
```

Open the exact printed URL (normally
`http://localhost:5006/tokwatt_panel_dashboard`).

### Quick checks inside the dashboard

- Sidebar: pick a **Region**, type in **Find a grid** (e.g. `germ`), choose an
  **Electricity grid**, move the sliders, then click **Reset scenario**.
- **Grid carbon context** card: the bars sit above a “Where does your grid
  rank?” strip; select France or Nigeria to see its bin and rank update.
- Header **Dark mode** button: switches theme; reload keeps the theme.
- **Download PDF report** (sidebar or report card): one click downloads one
  4-page PDF for the current filters, with QR code and share link.
  Opening several tabs is safe: each tab is its own session, so one click only
  downloads in the tab you clicked.

### Verify installation

```powershell
python panel_dashboard/smoke_test.py
```

Expected line:

`OK: 240 dashboard views, 33 evidence rows, 4309 CSV bytes, ... PDF bytes (4 pages), 6 grid groups`

## 3. Before zipping — checklist

1. **Close the notebook** in VS Code / Jupyter first. If it stays open, it can
   overwrite the file or recreate `.ipynb_checkpoints/`.
2. From this folder, remove temporary folders:

   ```powershell
   Remove-Item -Recurse -Force notebooks\.ipynb_checkpoints, panel_dashboard\__pycache__ -ErrorAction SilentlyContinue
   ```

3. Confirm no `__pycache__` or `.ipynb_checkpoints` remain:

   ```powershell
   Get-ChildItem -Recurse -Directory -Force | Where-Object { $_.Name -in '__pycache__','.ipynb_checkpoints' }
   ```

   (No output = clean.)

4. Optional: re-run the smoke test above to confirm everything still passes.

## 4. Zip it

Run this from **outside** the project folder (here from `C:\Users\Espace Multimedia`)
so the zip does not include itself. Do not place the zip inside `tpdvfinal`.

```powershell
Compress-Archive -Path "C:\Users\Espace Multimedia\tpdvfinal" -DestinationPath "C:\Users\Espace Multimedia\TokWatt_submission.zip" -Force
```

The zip should contain `tpdvfinal/` with only these files:

```
tpdvfinal/
├── IMPORTANT.md                ← this guide
├── README.md
├── TokWatt_lab_project_4th_year.pdf
├── notebooks/
│   └── tokwatt_inference_energy_dashboard.ipynb
├── panel_dashboard/
│   ├── README.md
│   ├── requirements.txt
│   ├── serve_dashboard.py
│   ├── smoke_test.py
│   └── tokwatt_panel_dashboard.py
└── tokwatt/
    ├── CHANGELOG.md
    ├── CITATION.cff
    ├── DATA_DICTIONARY.md
    ├── DATASHEET.md
    ├── LICENSE
    ├── LICENSE-CODE
    ├── README.md
    └── data/  (10 CSV files)
```

Do **not** include: `.ipynb_checkpoints/`, `__pycache__/`, QA scripts,
backup zips, or local scratch files.

## Notes

- Keep the folder layout unchanged: the dashboard and notebook find the ten
  CSV tables in `tokwatt/data/`, and the notebook's final cell expects
  `panel_dashboard/tokwatt_panel_dashboard.py`.
- Data: TokWatt v0.1.0, CC BY 4.0 (data) / MIT (code). See `tokwatt/README.md`.
- If port 5006 is already in use, pass another port:
  `python panel_dashboard/serve_dashboard.py --port 5010`.
