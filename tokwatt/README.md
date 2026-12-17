# TokWatt — an open, boundary-annotated database of AI inference energy

**Version 0.1.0 (2026-10-25) · Data: CC BY 4.0 · Code: MIT**

Published estimates of "how much energy one AI prompt uses" differ by one to three orders of magnitude. Most of that spread does not come from physics. It comes from **what is counted** (GPU only, the whole server, idle capacity, data-centre overhead, hardware manufacturing) and **what is being done** (a short answer, a reasoning chain, an agent that makes dozens of model calls, an image, a video).

TokWatt collects first-hand estimates from company disclosures, measurement studies and models, records each one with its **measurement boundary** and **functional unit**, and derives harmonized per-task reference values with explicit, reproducible rules.

## What is inside

| File | Rows | Content |
|---|---|---|
| `data/estimates.csv` | 134 | One row per published estimate: task, model, hardware, tokens, energy (Wh) with interval, boundary components, method, CO₂e and water where reported, locator in the source, verification status |
| `data/sources.csv` | 22 | Bibliographic record for every source (DOI or URL, date, type, peer review) |
| `data/task_defaults.csv` | 19 | Derived central / low / high Wh per task |
| `data/tasks.csv` | 20 | Task taxonomy and the reference-set rule used for each task |
| `data/token_factors.csv` | 6 | Energy per million tokens (input, output, cache read) from published estimates |
| `data/macro.csv` | 31 | Data-centre electricity and power-demand figures and projections (IEA, Gartner, LBNL) |
| `data/grid_carbon.csv` | 220 | Life-cycle carbon intensity of electricity by country (Our World in Data / Ember) |
| `data/equivalents.csv` | 10 | Everyday reference energies with their basis |
| `data/boundary_components.csv`, `data/parameters.csv` | — | Boundary vocabulary and harmonization parameters |

## Reference values (v0.1.0)

Harmonized to "server + facility overhead". Central = median of the task's reference set; range = widest reported interval.

| Task | Central (Wh) | Range (Wh) | Estimates | Sources |
|---|---:|---:|---:|---:|
| Short chat answer | 0.34 | 0.16 – 0.99 | 7 | 5 |
| Chat over a long document (~10k tokens in) | 2.9 | 2.5 – 6.0 | 3 | 2 |
| Reasoning answer | 4.7 | 1.1 – 34 | 10 | 2 |
| Generate one image | 1.2 | 0.63 – 13 | 3 | 2 |
| Generate one short video (~5 s) | 124 | 4.3 – 944 | 3 | 2 |
| One task delegated to an AI agent | 150 | 60 – 290 | 1 | 1 |
| One coding-agent session | 321 | 41 – 1,200 | 2 | 2 |

Single-source tasks are flagged in `task_defaults.csv` (`n_sources = 1`) and should be read as indicative.

## Boundary harmonization

Each estimate records five boundary components (`incl_accelerator`, `incl_host`, `incl_idle`, `incl_overhead_pue`, `incl_embodied`). Values are scaled to a common "server + facility overhead" boundary:

- accelerator-only values × **1.72** (Google's measured production ratio from accelerator energy to its comprehensive boundary; sensitivity value 2.0)
- server-level values without data-centre overhead × **PUE 1.13** (median of hyperscaler values used in the literature)
- values that already include overhead, that use a GPU-doubling heuristic, or whose boundary is undisclosed are left unchanged (and flagged)

Both parameters live in `data/parameters.csv`.

A built-in sanity check: Google's accelerator-only value (0.10 Wh) × 1.72 gives 0.17 Wh against its measured comprehensive 0.24 Wh, because the narrow figure was also sampled from the most efficient data centres. Harmonization reduces boundary differences; it does not remove utilization differences.

## The "1 billion people" rule

If one billion people each used *E* watt-hours of AI per day, the average power draw would be *E* / 24 gigawatts. Every 24 Wh per person per day is roughly one large nuclear reactor running continuously. The TokWatt app uses this rule.

## Interactive dashboard

The workspace includes a live Panel dashboard in `../panel_dashboard/` and an analysis notebook in `../notebooks/`. The dashboard reads these tables directly: pick an inference task and country grid to get watt-hours with a plausible range, cost, CO₂e and scenario scale-ups, plus the energy ladder chart, evidence explorer and CSV downloads. See `../panel_dashboard/README.md` for controls, data discovery and downloads.

## Repository layout

```
data/        the tables (CSV, UTF-8)
```

The release also includes `README.md`, `DATASHEET.md`, `DATA_DICTIONARY.md`, `CHANGELOG.md`, `CITATION.cff` and the licence files.

## Quick start

```python
import pandas as pd
est = pd.read_csv("data/estimates.csv")
src = pd.read_csv("data/sources.csv")
df = est.merge(src[["source_id", "short_name", "url"]], on="source_id")
df[df.task == "chat_reasoning"].sort_values("energy_wh_harmonized")[["model", "host", "energy_wh_harmonized", "short_name"]]
```

## Known limitations

- No first-hand per-query figures exist for most closed models; many rows are models of production systems, not measurements of them.
- Agentic estimates rest on token logs and per-token factors, with the cache-read energy ratio as the largest unknown.
- Video estimates come from open models at modest resolutions; frontier closed video systems are not covered.

## How to cite

Cite the version you used:

> Bahi, A. (2026). *TokWatt: an open, boundary-annotated database of AI inference energy* (v0.1.0) [Data set]. https://github.com/USERNAME/tokwatt

`CITATION.cff` lets GitHub generate the citation automatically ("Cite this repository").

## Contributing

A new row needs: a first-hand source with a stable URL or DOI, the functional unit, the reported value and unit exactly as published, the five boundary flags, and a locator (table, figure or section). New rows should follow the column definitions in `DATA_DICTIONARY.md`.

## Licence

Data (`data/`) © the TokWatt authors, released under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Grid-carbon values are from Our World in Data / Ember (CC BY 4.0). Code in this workspace (the analysis notebook and Panel dashboard) under the MIT licence (`LICENSE-CODE`).
