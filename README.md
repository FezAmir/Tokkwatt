# TokWatt workspace

This workspace holds the TokWatt inference-energy database, the analysis
notebook, and a standalone Panel dashboard.

| Folder | Contents |
|---|---|
| `tokwatt/` | TokWatt data release (CSV tables) and documentation |
| `notebooks/` | Jupyter notebook analysing the database and its measurement boundaries |
| `panel_dashboard/` | Standalone interactive **Panel** page for the same data |

## Run the dashboard

The quickest way is to open
`notebooks/tokwatt_inference_energy_dashboard.ipynb`, run the cells, and use the
final **Full interactive dashboard (Panel)** section. It starts the page in the
background and embeds it inline.

To run the page as a standalone app:

```powershell
python -m pip install -r panel_dashboard/requirements.txt
python panel_dashboard/serve_dashboard.py
```

The dashboard opens at <http://127.0.0.1:5006/>. See
[`panel_dashboard/README.md`](panel_dashboard/README.md) for controls, data
discovery, downloads and the audit notes.

## Check the data

```powershell
python panel_dashboard/smoke_test.py
```

The database contains **134 estimates from 22 sources** and 220 grid-carbon
records. The dashboard smoke test renders every task selector, all 220 grid
records and an extreme population scenario without exceptions.
