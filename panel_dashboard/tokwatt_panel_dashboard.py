"""TokWatt AI inference-energy dashboard — a standalone Panel page.

The page is deliberately separate from the analysis notebook: it reads the
TokWatt CSV tables directly and renders an interactive scenario dashboard.

Run it with Panel::

    python -m panel serve tokwatt_panel_dashboard.py --show

or from the repository root::

    python -m panel serve panel_dashboard/tokwatt_panel_dashboard.py --show

Data is looked up relative to this file (``../tokwatt/data``), so the page also
works when launched from another working directory. Set ``TOKWATT_DATA_DIR`` to
override the location.
"""

from __future__ import annotations

import base64
import io
import json
import os
import re
import textwrap
from datetime import date
from functools import lru_cache
from html import escape, unescape
from pathlib import Path
from urllib.parse import parse_qsl, quote, urlencode, urlsplit

import matplotlib as mpl
import matplotlib.ticker as mticker
import numpy as np
import pandas as pd
import panel as pn
import plotly.graph_objects as go
import qrcode
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from matplotlib.patches import FancyBboxPatch, Rectangle
from plotly.subplots import make_subplots

pn.extension("plotly", "tabulator", sizing_mode="stretch_width")

ACCENT = "#0EA5A4"
ACCENT_DARK = "#0B1324"
NEUTRAL = "#64748B"
ORANGE = "#F59E0B"
GREEN = "#10B981"
PURPLE = "#8B5CF6"
RED = "#F43F5E"
BLUE = "#3B82F6"
CANVAS = "#F3F6FB"
INK = "#0B1324"
TEXT = "#0F172A"
LINE = "#E2E8F0"

PLOTLY_CONFIG = {"displayModeBar": False, "responsive": True}
PLOTLY_TEMPLATE = "plotly_white"
PLOTLY_FONT = 'Segoe UI, Roboto, Helvetica, Arial, sans-serif'
METHOD_LABELS = {
    "measured": "Measured",
    "modeled": "Modeled",
    "disclosed": "Disclosed",
    "lca": "Life-cycle assessment",
    "estimated_from_tokens": "Estimated from tokens",
    "measured_gpu_x2_heuristic": "Measured GPU ×2 heuristic",
    "secondary_report": "Secondary report",
}


def pretty_method(value: str) -> str:
    return METHOD_LABELS.get(value, str(value).replace("_", " ").title())


# ---------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------
def find_data_dir() -> Path:
    """Locate the TokWatt ``data`` directory from common launch locations."""
    env = os.environ.get("TOKWATT_DATA_DIR")
    app_root = Path(__file__).resolve().parents[1]
    candidates = [
        Path(env).expanduser() if env else None,
        app_root / "tokwatt" / "data",
        Path.cwd() / "tokwatt" / "data",
        Path.cwd() / "data",
        app_root / "data",
        Path("/kaggle/input"),
    ]
    for candidate in candidates:
        if candidate is None:
            continue
        if candidate.is_dir() and (candidate / "estimates.csv").exists():
            return candidate
        if candidate.is_dir():
            matches = list(candidate.rglob("estimates.csv"))
            if matches:
                return matches[0].parent
    raise FileNotFoundError(
        "TokWatt data was not found. Keep this app inside the project folder, "
        "or set TOKWATT_DATA_DIR to the folder holding the ten CSV files."
    )


def load_table(name: str, required: tuple[str, ...]) -> pd.DataFrame:
    path = DATA_DIR / name
    if not path.exists():
        raise FileNotFoundError(f"Missing TokWatt table: {path}")
    frame = pd.read_csv(path)
    missing = sorted(set(required) - set(frame.columns))
    if missing:
        raise ValueError(f"{name} is missing required columns: {', '.join(missing)}")
    return frame


DATA_DIR = find_data_dir()
ESTIMATES = load_table(
    "estimates.csv",
    (
        "estimate_id",
        "source_id",
        "task",
        "model",
        "method",
        "functional_unit",
        "energy_wh",
        "energy_wh_low",
        "energy_wh_high",
        "incl_accelerator",
        "incl_host",
        "incl_idle",
        "incl_overhead_pue",
        "incl_embodied",
        "harmonization_factor",
        "energy_wh_harmonized",
        "in_reference_set",
    ),
)
SOURCES = load_table("sources.csv", ("source_id", "short_name"))
TASKS = load_table("tasks.csv", ("task_id", "label", "family"))
DEFAULTS = load_table(
    "task_defaults.csv",
    (
        "task_id",
        "label",
        "family",
        "central_wh",
        "low_wh",
        "high_wh",
        "n_estimates",
        "n_sources",
    ),
)
GRID = load_table(
    "grid_carbon.csv",
    ("region", "year", "carbon_intensity_gco2e_per_kwh"),
)
EQUIVALENTS = load_table(
    "equivalents.csv",
    ("eq_id", "label", "energy_wh", "per"),
)

TASK_OPTIONS = {
    row.label: row.task_id
    for row in DEFAULTS.sort_values("central_wh").itertuples()
}
TASK_LABELS = DEFAULTS.set_index("task_id")["label"].to_dict()
COUNTRIES = sorted(GRID["region"].dropna().unique().tolist())
DEFAULT_COUNTRY = "Nigeria" if "Nigeria" in COUNTRIES else COUNTRIES[0]

# Continent grouping for the searchable grid picker. The 212 country grids are
# mapped from their ISO 3166 regional codes; the eight OWID aggregate records
# (Africa, Asia, Europe, European Union (27), North America, Oceania, South
# America, World) get their own "Regional aggregates" group.
GRID_CONTINENT = {
    "Afghanistan": "Asia",
    "Albania": "Europe",
    "Algeria": "Africa",
    "American Samoa": "Oceania",
    "Angola": "Africa",
    "Antigua and Barbuda": "Americas",
    "Argentina": "Americas",
    "Armenia": "Asia",
    "Aruba": "Americas",
    "Australia": "Oceania",
    "Austria": "Europe",
    "Azerbaijan": "Asia",
    "Bahamas": "Americas",
    "Bahrain": "Asia",
    "Bangladesh": "Asia",
    "Barbados": "Americas",
    "Belarus": "Europe",
    "Belgium": "Europe",
    "Belize": "Americas",
    "Benin": "Africa",
    "Bermuda": "Americas",
    "Bhutan": "Asia",
    "Bolivia": "Americas",
    "Bosnia and Herzegovina": "Europe",
    "Botswana": "Africa",
    "Brazil": "Americas",
    "British Virgin Islands": "Americas",
    "Brunei": "Asia",
    "Bulgaria": "Europe",
    "Burkina Faso": "Africa",
    "Burundi": "Africa",
    "Cambodia": "Asia",
    "Cameroon": "Africa",
    "Canada": "Americas",
    "Cape Verde": "Africa",
    "Cayman Islands": "Americas",
    "Central African Republic": "Africa",
    "Chad": "Africa",
    "Chile": "Americas",
    "China": "Asia",
    "Colombia": "Americas",
    "Comoros": "Africa",
    "Congo": "Africa",
    "Cook Islands": "Oceania",
    "Costa Rica": "Americas",
    "Cote d'Ivoire": "Africa",
    "Croatia": "Europe",
    "Cuba": "Americas",
    "Cyprus": "Asia",
    "Czechia": "Europe",
    "Democratic Republic of Congo": "Africa",
    "Denmark": "Europe",
    "Djibouti": "Africa",
    "Dominica": "Americas",
    "Dominican Republic": "Americas",
    "East Timor": "Asia",
    "Ecuador": "Americas",
    "Egypt": "Africa",
    "El Salvador": "Americas",
    "Equatorial Guinea": "Africa",
    "Eritrea": "Africa",
    "Estonia": "Europe",
    "Eswatini": "Africa",
    "Ethiopia": "Africa",
    "Falkland Islands": "Americas",
    "Faroe Islands": "Europe",
    "Fiji": "Oceania",
    "Finland": "Europe",
    "France": "Europe",
    "French Guiana": "Americas",
    "French Polynesia": "Oceania",
    "Gabon": "Africa",
    "Gambia": "Africa",
    "Georgia": "Asia",
    "Germany": "Europe",
    "Ghana": "Africa",
    "Gibraltar": "Europe",
    "Greece": "Europe",
    "Greenland": "Americas",
    "Grenada": "Americas",
    "Guadeloupe": "Americas",
    "Guam": "Oceania",
    "Guatemala": "Americas",
    "Guinea": "Africa",
    "Guinea-Bissau": "Africa",
    "Guyana": "Americas",
    "Haiti": "Americas",
    "Honduras": "Americas",
    "Hong Kong": "Asia",
    "Hungary": "Europe",
    "Iceland": "Europe",
    "India": "Asia",
    "Indonesia": "Asia",
    "Iran": "Asia",
    "Iraq": "Asia",
    "Ireland": "Europe",
    "Israel": "Asia",
    "Italy": "Europe",
    "Jamaica": "Americas",
    "Japan": "Asia",
    "Jordan": "Asia",
    "Kazakhstan": "Asia",
    "Kenya": "Africa",
    "Kiribati": "Oceania",
    "Kuwait": "Asia",
    "Kyrgyzstan": "Asia",
    "Laos": "Asia",
    "Latvia": "Europe",
    "Lebanon": "Asia",
    "Lesotho": "Africa",
    "Liberia": "Africa",
    "Libya": "Africa",
    "Lithuania": "Europe",
    "Luxembourg": "Europe",
    "Macao": "Asia",
    "Madagascar": "Africa",
    "Malawi": "Africa",
    "Malaysia": "Asia",
    "Maldives": "Asia",
    "Mali": "Africa",
    "Malta": "Europe",
    "Martinique": "Americas",
    "Mauritania": "Africa",
    "Mauritius": "Africa",
    "Mexico": "Americas",
    "Moldova": "Europe",
    "Mongolia": "Asia",
    "Montenegro": "Europe",
    "Montserrat": "Americas",
    "Morocco": "Africa",
    "Mozambique": "Africa",
    "Myanmar": "Asia",
    "Namibia": "Africa",
    "Nauru": "Oceania",
    "Nepal": "Asia",
    "Netherlands": "Europe",
    "New Caledonia": "Oceania",
    "New Zealand": "Oceania",
    "Nicaragua": "Americas",
    "Niger": "Africa",
    "Nigeria": "Africa",
    "North Korea": "Asia",
    "North Macedonia": "Europe",
    "Norway": "Europe",
    "Oman": "Asia",
    "Pakistan": "Asia",
    "Palestine": "Asia",
    "Panama": "Americas",
    "Papua New Guinea": "Oceania",
    "Paraguay": "Americas",
    "Peru": "Americas",
    "Philippines": "Asia",
    "Poland": "Europe",
    "Portugal": "Europe",
    "Puerto Rico": "Americas",
    "Qatar": "Asia",
    "Reunion": "Africa",
    "Romania": "Europe",
    "Russia": "Europe",
    "Rwanda": "Africa",
    "Saint Helena": "Africa",
    "Saint Kitts and Nevis": "Americas",
    "Saint Lucia": "Americas",
    "Saint Pierre and Miquelon": "Americas",
    "Saint Vincent and the Grenadines": "Americas",
    "Samoa": "Oceania",
    "Sao Tome and Principe": "Africa",
    "Saudi Arabia": "Asia",
    "Senegal": "Africa",
    "Serbia": "Europe",
    "Seychelles": "Africa",
    "Sierra Leone": "Africa",
    "Singapore": "Asia",
    "Slovakia": "Europe",
    "Slovenia": "Europe",
    "Solomon Islands": "Oceania",
    "Somalia": "Africa",
    "South Africa": "Africa",
    "South Korea": "Asia",
    "South Sudan": "Africa",
    "Spain": "Europe",
    "Sri Lanka": "Asia",
    "Sudan": "Africa",
    "Suriname": "Americas",
    "Sweden": "Europe",
    "Switzerland": "Europe",
    "Syria": "Asia",
    "Taiwan": "Asia",
    "Tajikistan": "Asia",
    "Tanzania": "Africa",
    "Thailand": "Asia",
    "Togo": "Africa",
    "Tonga": "Oceania",
    "Trinidad and Tobago": "Americas",
    "Tunisia": "Africa",
    "Turkey": "Asia",
    "Turkmenistan": "Asia",
    "Turks and Caicos Islands": "Americas",
    "Uganda": "Africa",
    "Ukraine": "Europe",
    "United Arab Emirates": "Asia",
    "United Kingdom": "Europe",
    "United States": "Americas",
    "United States Virgin Islands": "Americas",
    "Uruguay": "Americas",
    "Uzbekistan": "Asia",
    "Vanuatu": "Oceania",
    "Venezuela": "Americas",
    "Vietnam": "Asia",
    "Yemen": "Asia",
    "Zambia": "Africa",
    "Zimbabwe": "Africa",
}
GRID_AGGREGATES = sorted(
    GRID.loc[GRID["iso_code"].isna(), "region"].dropna().tolist()
    if "iso_code" in GRID.columns
    else []
)
ALL_REGIONS_LABEL = "All regions"
GRID_GROUP_ORDER = (
    "Africa",
    "Americas",
    "Asia",
    "Europe",
    "Oceania",
    "Regional aggregates",
)
GRID_REGION_GROUPS: dict[str, list[str]] = {group: [] for group in GRID_GROUP_ORDER}
for _grid_name in COUNTRIES:
    if _grid_name in GRID_AGGREGATES:
        _grid_group = "Regional aggregates"
    else:
        _grid_group = GRID_CONTINENT.get(_grid_name, "Other")
    GRID_REGION_GROUPS.setdefault(_grid_group, []).append(_grid_name)
GRID_REGION_GROUPS = {group: names for group, names in GRID_REGION_GROUPS.items() if names}
REGION_FILTER_OPTIONS = [ALL_REGIONS_LABEL, *GRID_REGION_GROUPS.keys()]

_LED_ROWS = EQUIVALENTS.loc[EQUIVALENTS["eq_id"].eq("TWQ04"), "energy_wh"]
LED_WH_PER_HOUR = float(_LED_ROWS.iloc[0]) if not _LED_ROWS.empty else 10.0

EVIDENCE = (
    ESTIMATES.dropna(subset=["energy_wh_harmonized"])
    .merge(
        TASKS[["task_id", "label", "family"]],
        left_on="task",
        right_on="task_id",
        how="left",
    )
    .merge(SOURCES[["source_id", "short_name"]], on="source_id", how="left")
)

COMPONENT_LABELS = {
    "incl_accelerator": "Accelerator",
    "incl_host": "Host",
    "incl_idle": "Idle capacity",
    "incl_overhead_pue": "Facility overhead",
    "incl_embodied": "Embodied hardware",
}
BOUNDARY = ESTIMATES.dropna(subset=["energy_wh"]).melt(
    value_vars=list(COMPONENT_LABELS),
    var_name="component",
    value_name="status",
)
BOUNDARY["component"] = BOUNDARY["component"].map(COMPONENT_LABELS)
BOUNDARY["coverage"] = np.where(
    BOUNDARY["status"].isin(["yes", "approx", "partial"]),
    "Covered or approximated",
    "Not counted or unknown",
)
BOUNDARY_SUMMARY = (
    BOUNDARY.groupby(["component", "coverage"], as_index=False)
    .size()
    .rename(columns={"size": "count"})
)
BOUNDARY_SUMMARY["share"] = BOUNDARY_SUMMARY.groupby("component")[
    "count"
].transform(lambda values: values / values.sum() * 100)

SOURCE_COUNTS = (
    EVIDENCE.dropna(subset=["short_name"])
    .groupby("short_name", as_index=False)
    .size()
    .rename(columns={"size": "n"})
    .sort_values("n")
)
METHOD_COUNTS = (
    EVIDENCE.dropna(subset=["method"])
    .groupby("method", as_index=False)
    .size()
    .rename(columns={"size": "n"})
    .sort_values("n")
)
TOP_SOURCE_NAME = str(SOURCE_COUNTS.iloc[-1]["short_name"])
TOP_SOURCE_SHARE = float(
    SOURCE_COUNTS.iloc[-1]["n"] / SOURCE_COUNTS["n"].sum() * 100
)


# ---------------------------------------------------------------------------
# Formatting
# ---------------------------------------------------------------------------
def fmt_num(value: float) -> str:
    """Compact, readable number formatting without scientific notation."""
    if value is None or not np.isfinite(value):
        return "—"
    value = float(value)
    if value == 0:
        return "0"
    magnitude = abs(value)
    if magnitude >= 1_000_000:
        return f"{value / 1_000_000:,.2f}M"
    if magnitude >= 1_000:
        return f"{value:,.0f}"
    if magnitude >= 100:
        return f"{value:,.0f}"
    if magnitude >= 10:
        return f"{value:,.1f}"
    if magnitude >= 1:
        return f"{value:,.2f}"
    if magnitude >= 0.01:
        return f"{value:,.3f}"
    return f"{value:.3g}"


def fmt_energy(wh: float) -> str:
    if abs(wh) >= 1_000_000:
        return f"{fmt_num(wh / 1_000_000)} MWh"
    if abs(wh) >= 1_000:
        return f"{fmt_num(wh / 1_000)} kWh"
    return f"{fmt_num(wh)} Wh"


def fmt_power(mw: float) -> str:
    if abs(mw) >= 1_000:
        return f"{fmt_num(mw / 1_000)} GW"
    return f"{fmt_num(mw)} MW"


def fmt_carbon(mg: float) -> str:
    if abs(mg) >= 1_000:
        return f"{fmt_num(mg / 1_000)} gCO₂e"
    return f"{fmt_num(mg)} mgCO₂e"


def fmt_carbon_range(low_mg: float, high_mg: float) -> str:
    """Carbon range with the unit stated once when both ends share it."""
    low, high = fmt_carbon(low_mg), fmt_carbon(high_mg)
    low_num, low_unit = low.rsplit(" ", 1)
    high_num, high_unit = high.rsplit(" ", 1)
    if low_unit == high_unit:
        return f"{low_num}–{high_num} {low_unit}"
    return f"{low}–{high}"


def led_equivalent(wh: float) -> str:
    hours = wh / LED_WH_PER_HOUR
    if hours >= 1:
        return f"≈ {fmt_num(hours)} h of a 10 W LED"
    minutes = hours * 60
    if minutes >= 1:
        return f"≈ {fmt_num(minutes)} min of a 10 W LED"
    return f"≈ {fmt_num(hours * 3600)} s of a 10 W LED"


def fmt_carbon_tick(mg: float) -> str:
    """Readable axis label for a carbon value expressed in mgCO2e."""
    if mg >= 1e9:
        value, unit = mg / 1e9, "t"
    elif mg >= 1e6:
        value, unit = mg / 1e6, "kg"
    elif mg >= 1e3:
        value, unit = mg / 1e3, "g"
    else:
        value, unit = mg, "mg"
    if value >= 1:
        return f"{value:,.0f} {unit}"
    return f"{value:.3g} {unit}"


def fmt_carbon_mass(tonnes: float) -> str:
    """Format a mass of CO2e given in tonnes."""
    if tonnes is None or not np.isfinite(tonnes):
        return "—"
    if abs(tonnes) >= 1e9:
        return f"{fmt_num(tonnes / 1e9)} Gt"
    if abs(tonnes) >= 1e6:
        return f"{fmt_num(tonnes / 1e6)} Mt"
    if abs(tonnes) >= 1e3:
        return f"{fmt_num(tonnes / 1e3)} kt"
    if abs(tonnes) >= 1:
        return f"{fmt_num(tonnes)} t"
    if abs(tonnes) >= 1e-3:
        return f"{fmt_num(tonnes * 1e3)} kg"
    return f"{fmt_num(tonnes * 1e6)} g"


def grid_intensity(country: str) -> float:
    """Carbon intensity (gCO2e/kWh) for a grid record."""
    row = GRID.loc[GRID["region"].eq(country)]
    if row.empty:
        return float("nan")
    return float(row.iloc[0]["carbon_intensity_gco2e_per_kwh"])


def grid_rank(country: str) -> int:
    """1-based rank of the grid from cleanest (lowest intensity) to dirtiest."""
    intensity = grid_intensity(country)
    return int((GRID["carbon_intensity_gco2e_per_kwh"] < intensity).sum() + 1)


def ordinal(number: int) -> str:
    """English ordinal label for a positive integer (1st, 2nd, 11th, ...)."""
    number = int(number)
    if 10 <= number % 100 <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(number % 10, "th")
    return f"{number}{suffix}"


def grid_rank_phrase(country: str) -> str:
    """Readable rank wording shared by the rank strip and its hover text."""
    rank = grid_rank(country)
    total = len(GRID)
    if rank == 1:
        return f"the cleanest of {total} grid records"
    return f"the {ordinal(rank)} cleanest of {total} grid records"


def filtered_grid_groups(
    region: str = ALL_REGIONS_LABEL, query: str = ""
) -> dict[str, list[str]]:
    """Country groups narrowed by the sidebar region filter and search text."""
    term = (query or "").strip().lower()
    selected_group = region if region in GRID_REGION_GROUPS else None
    groups: dict[str, list[str]] = {}
    for group, members in GRID_REGION_GROUPS.items():
        if selected_group is not None and group != selected_group:
            continue
        if term:
            hits = [name for name in members if term in name.lower()]
            hits.sort(key=lambda name: (not name.lower().startswith(term), name.lower()))
        else:
            hits = list(members)
        if hits:
            groups[group] = hits
    return groups


def ordered_grid_matches(groups: dict[str, list[str]], query: str = "") -> list[str]:
    """Flat list of matching grids, prefix matches first while searching."""
    flat = [name for members in groups.values() for name in members]
    term = (query or "").strip().lower()
    if term:
        flat.sort(key=lambda name: (not name.lower().startswith(term), name.lower()))
    return flat


# ---------------------------------------------------------------------------
# Visual system
# ---------------------------------------------------------------------------
ICON_PATHS = {
    "bolt": '<path d="M13 2 3 14h7l-1 8 10-12h-7l1-8Z"/>',
    "range": '<path d="M4 20V10"/><path d="M10 20V4"/><path d="M16 20v-7"/><path d="M2 20h20"/>',
    "leaf": (
        '<path d="M11 20A7 7 0 0 1 9.8 6.1C15.5 5 17 4.5 19 2c1 2 2 4.2 2 8 '
        '0 5.5-4.8 10-10 10Z"/><path d="M2 21c0-3 1.9-5.4 5.1-6C9.5 14.5 12 13 13 12"/>'
    ),
    "user": '<path d="M20 21a8 8 0 0 0-16 0"/><circle cx="12" cy="7" r="4"/>',
    "globe": (
        '<circle cx="12" cy="12" r="9"/><path d="M3 12h18"/>'
        '<path d="M12 3a15 15 0 0 1 0 18a15 15 0 0 1 0-18Z"/>'
    ),
    "chart": '<path d="M3 3v18h18"/><path d="m7 15 4-4 3 3 5-6"/>',
    "scale": '<path d="M3 12h4l2-7 4 14 2-7h6"/>',
    "layers": (
        '<path d="m12 2 9 5-9 5-9-5 9-5Z"/><path d="m3 12 9 5 9-5"/>'
        '<path d="m3 17 9 5 9-5"/>'
    ),
    "grid": (
        '<rect x="3" y="3" width="7" height="7" rx="1.5"/>'
        '<rect x="14" y="3" width="7" height="7" rx="1.5"/>'
        '<rect x="3" y="14" width="7" height="7" rx="1.5"/>'
        '<rect x="14" y="14" width="7" height="7" rx="1.5"/>'
    ),
    "table": (
        '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 10h18"/>'
        '<path d="M9 4v16"/>'
    ),
    "download": '<path d="M12 3v12"/><path d="m7 10 5 5 5-5"/><path d="M5 21h14"/>',
    "spark": (
        '<path d="m12 3 1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9L12 3Z"/>'
    ),
    "shield": (
        '<path d="M12 3 5 6v6c0 4.5 3 7.5 7 9 4-1.5 7-4.5 7-9V6l-7-3Z"/>'
        '<path d="m9 12 2 2 4-4"/>'
    ),
    "database": (
        '<ellipse cx="12" cy="5" rx="8" ry="3"/>'
        '<path d="M4 5v14c0 1.7 3.6 3 8 3s8-1.3 8-3V5"/>'
        '<path d="M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/>'
    ),
    "filter": '<path d="M3 5h18l-7 8v6l-4-2v-4L3 5Z"/>',
}


def icon_svg(name: str, size: int = 18) -> str:
    body = ICON_PATHS.get(name, ICON_PATHS["spark"])
    return (
        f'<svg viewBox="0 0 24 24" width="{size}" height="{size}" fill="none" '
        'stroke="currentColor" stroke-width="1.8" stroke-linecap="round" '
        f'stroke-linejoin="round" aria-hidden="true">{body}</svg>'
    )


_LOGO_SVG = (
    "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'>"
    "<defs><linearGradient id='g' x1='0' y1='0' x2='1' y2='1'>"
    "<stop stop-color='#22D3EE'/><stop offset='1' stop-color='#0EA5A4'/>"
    "</linearGradient></defs>"
    "<rect width='64' height='64' rx='16' fill='url(#g)'/>"
    "<path d='M35 8 18 36h11l-2 20 19-30H34l1-18Z' fill='#06202B'/>"
    "</svg>"
)
LOGO = "data:image/svg+xml;charset=utf-8," + quote(_LOGO_SVG)

APP_CSS = """
:root {
  --tok-ink: #0B1324;
  --tok-ink-soft: #111E35;
  --tok-canvas: #F3F6FB;
  --tok-card: #FFFFFF;
  --tok-line: #E2E8F0;
  --tok-text: #0F172A;
  --tok-muted: #64748B;
  --tok-faint: #94A3B8;
  --tok-teal: #0EA5A4;
  --tok-amber: #F59E0B;
  --tok-blue: #3B82F6;
  --tok-violet: #8B5CF6;
  --tok-rose: #F43F5E;
  --tok-green: #10B981;
  --tok-shadow: 0 1px 2px rgba(15, 23, 42, .05), 0 14px 34px -22px rgba(15, 23, 42, .30);
  --tok-shadow-hover: 0 2px 4px rgba(15, 23, 42, .05), 0 24px 46px -24px rgba(15, 23, 42, .36);
  --tok-font: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
  --tok-body-text: #475569;
  --tok-strong-line: #CBD5E1;
  --tok-card-grad: linear-gradient(180deg, #FFFFFF 0%, #FBFDFF 100%);
  --tok-highlight-bg: linear-gradient(180deg, #FFFFFF 0%, #F0FDFA 100%);
  --tok-headline-bg: linear-gradient(135deg, #FFFFFF 0%, #F0FDFA 100%);
  --tok-headline-border: #99F6E4;
  --tok-accent-ink: #0F766E;
  --tok-accent-tint: rgba(14, 165, 164, .11);
  --tok-accent-soft: #F0FDFA;
  --tok-accent-border: #99F6E4;
  --tok-chip-bg: #F8FAFC;
  --tok-icon-bg: #F1F5F9;
  --tok-table-head-bg: #F8FAFC;
  --tok-table-row-bg: #FFFFFF;
  --tok-table-row-alt: #FBFDFF;
  --tok-table-hover: #F0FDFA;
  --tok-table-border: #F1F5F9;
  --tok-table-text: #334155;
  --tok-included-bg: #ECFDF5;
  --tok-included-border: #A7F3D0;
  --tok-included-text: #065F46;
  --tok-excluded-bg: #FFF7ED;
  --tok-excluded-border: #FED7AA;
  --tok-excluded-text: #92400E;
  --tok-glow-1: #E4F8F8;
  --tok-glow-2: #E8EEFB;
}
html[data-theme="dark"] {
  --tok-ink: #F1F5F9;
  --tok-ink-soft: #E2E8F0;
  --tok-canvas: #070D19;
  --tok-card: #0F1A2E;
  --tok-line: #1E293B;
  --tok-text: #E2E8F0;
  --tok-muted: #94A3B8;
  --tok-faint: #64748B;
  --tok-teal: #2DD4BF;
  --tok-amber: #FBBF24;
  --tok-blue: #60A5FA;
  --tok-violet: #A78BFA;
  --tok-rose: #FB7185;
  --tok-green: #34D399;
  --tok-shadow: 0 1px 2px rgba(0, 0, 0, .45), 0 18px 40px -24px rgba(0, 0, 0, .8);
  --tok-shadow-hover: 0 2px 4px rgba(0, 0, 0, .5), 0 26px 50px -24px rgba(0, 0, 0, .9);
  --tok-body-text: #CBD5E1;
  --tok-strong-line: #334155;
  --tok-card-grad: linear-gradient(180deg, #111D33 0%, #0D1729 100%);
  --tok-highlight-bg: linear-gradient(180deg, #102532 0%, #0C1F2B 100%);
  --tok-headline-bg: linear-gradient(135deg, #101C31 0%, #0C2327 100%);
  --tok-headline-border: #1E4D4A;
  --tok-accent-ink: #5EEAD4;
  --tok-accent-tint: rgba(45, 212, 191, .16);
  --tok-accent-soft: #0D2428;
  --tok-accent-border: #1E4D4A;
  --tok-chip-bg: #16233A;
  --tok-icon-bg: #1A2942;
  --tok-table-head-bg: #111D33;
  --tok-table-row-bg: #0F1A2E;
  --tok-table-row-alt: #0D1729;
  --tok-table-hover: #132A32;
  --tok-table-border: #1B2940;
  --tok-table-text: #CBD5E1;
  --tok-included-bg: rgba(16, 185, 129, .12);
  --tok-included-border: rgba(52, 211, 153, .35);
  --tok-included-text: #6EE7B7;
  --tok-excluded-bg: rgba(245, 158, 11, .12);
  --tok-excluded-border: rgba(251, 191, 36, .35);
  --tok-excluded-text: #FCD34D;
  --tok-glow-1: rgba(20, 184, 166, .10);
  --tok-glow-2: rgba(59, 130, 246, .10);
}

html, body { background: var(--tok-canvas) !important; }
html[data-theme="dark"] #content { background: var(--tok-canvas) !important; }
body {
  font-family: var(--tok-font);
  color: var(--tok-text);
  -webkit-font-smoothing: antialiased;
  text-rendering: optimizeLegibility;
  transition: background-color .25s ease, color .25s ease;
}
h1, h2, h3, h4, h5, h6 { font-family: var(--tok-font); }

#main {
  padding: 22px 26px 34px !important;
  color: var(--tok-text);
  background:
    radial-gradient(900px 300px at 92% -10%, var(--tok-glow-1) 0%, transparent 58%),
    radial-gradient(700px 260px at 0% 105%, var(--tok-glow-2) 0%, transparent 62%),
    var(--tok-canvas);
  scroll-behavior: smooth;
  transition: background-color .25s ease, color .25s ease;
  scrollbar-width: thin;
  scrollbar-color: var(--tok-strong-line) transparent;
}
#main::-webkit-scrollbar { width: 10px; height: 10px; }
#main::-webkit-scrollbar-track { background: transparent; }
#main::-webkit-scrollbar-thumb {
  background: var(--tok-strong-line);
  border-radius: 999px;
  border: 2px solid transparent;
  background-clip: padding-box;
}
#main::-webkit-scrollbar-thumb:hover {
  background: var(--tok-muted);
  border: 2px solid transparent;
  background-clip: padding-box;
}
#main .card-margin { margin: 0 !important; }
#main .pn-wrapper { height: auto !important; }
.main-margin { height: auto !important; margin: 0 auto !important; }

#sidebar {
  background: linear-gradient(180deg, #0A1223 0%, #0D1729 58%, #08101E 100%) !important;
  border-right: 1px solid rgba(255, 255, 255, .07) !important;
  padding: 22px 16px 26px !important;
  box-sizing: border-box !important;
}
/* Close the sidebar completely: Panel's `.hidden` keeps padding otherwise. */
#sidebar.hidden {
  width: 0 !important;
  min-width: 0 !important;
  max-width: 0 !important;
  flex: 0 0 0 !important;
  padding: 0 !important;
  margin: 0 !important;
  border: 0 !important;
  overflow: hidden !important;
  visibility: hidden !important;
  box-shadow: none !important;
}
#sidebar::-webkit-scrollbar { width: 7px; }
#sidebar::-webkit-scrollbar-thumb { background: rgba(255, 255, 255, .16); border-radius: 999px; }
#sidebar::-webkit-scrollbar-track { background: transparent; }

#header-design-provider {
  background: linear-gradient(90deg, #09101F 0%, #0D1A30 58%, #0A1528 100%) !important;
  color: #FFFFFF !important;
  --neutral-foreground-rest: #FFFFFF;
}
#header {
  height: 60px !important;
  padding: 0 22px !important;
  position: relative;
}
#header::after {
  content: "";
  position: absolute;
  left: 0; right: 0; bottom: 0;
  height: 2px;
  background: linear-gradient(90deg, #14B8A6, #3B82F6 42%, rgba(59, 130, 246, 0) 88%);
  opacity: .9;
}
#header .app-header { gap: 3px; }
#header .title {
  font-family: var(--tok-font) !important;
  font-size: 15px !important;
  font-weight: 500 !important;
  letter-spacing: -.01em !important;
  color: #D7E2F0 !important;
}
#header .title:first-of-type {
  font-size: 18px !important;
  font-weight: 800 !important;
  letter-spacing: -.035em !important;
  color: #FFFFFF !important;
}
img.app-logo { height: 30px; border-radius: 9px; box-shadow: 0 0 0 1px rgba(255, 255, 255, .12); }
#header-items { padding-left: 16px; }
.header-status {
  margin-left: auto;
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 6px 11px;
  border-radius: 999px;
  background: rgba(255, 255, 255, .06);
  border: 1px solid rgba(255, 255, 255, .12);
  color: #CBD5E1;
  font: 600 10.5px var(--tok-font);
  letter-spacing: .04em;
  white-space: nowrap;
}
.header-status b { color: #FFFFFF; font-weight: 750; }
.header-dot {
  width: 7px; height: 7px; border-radius: 50%;
  background: #34D399;
  box-shadow: 0 0 0 4px rgba(52, 211, 153, .15);
}

/* ---------- shell ---------- */
.tok-main { max-width: 100%; }
.tok-dashboard { gap: 18px; }
.tok-side { gap: 16px; }
.side-controls { gap: 13px; }
.grid-filter-hint {
  margin: 0;
  padding: 0 2px;
  font-size: 10.5px;
  line-height: 1.35;
  color: var(--tok-faint);
}
.grid-filter-hint.grid-filter-empty { color: #FCA5A5; }

/* ---------- hero ---------- */
.hero {
  position: relative;
  overflow: hidden;
  border-radius: 22px;
  padding: 24px 30px 20px;
  color: #FFFFFF;
  background:
    radial-gradient(900px 360px at 88% -25%, rgba(34, 211, 238, .24), transparent 62%),
    radial-gradient(700px 320px at 0% 120%, rgba(59, 130, 246, .20), transparent 65%),
    linear-gradient(118deg, #081120 0%, #0E1C33 58%, #0A162B 100%);
  border: 1px solid rgba(255, 255, 255, .08);
  box-shadow: 0 30px 70px -46px rgba(2, 6, 23, .92);
}
.hero::after {
  content: "";
  position: absolute;
  inset: 0;
  background-image:
    linear-gradient(rgba(255, 255, 255, .035) 1px, transparent 1px),
    linear-gradient(90deg, rgba(255, 255, 255, .035) 1px, transparent 1px);
  background-size: 44px 44px;
  mask-image: linear-gradient(180deg, rgba(0, 0, 0, .75), transparent 78%);
  pointer-events: none;
}
.hero > * { position: relative; z-index: 1; }
.hero-eyebrow {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 10px;
  font-weight: 750;
  letter-spacing: .16em;
  text-transform: uppercase;
  color: #7DD3FC;
}
.hero-eyebrow .dot {
  width: 7px; height: 7px; border-radius: 50%;
  background: #2DD4BF;
  box-shadow: 0 0 0 4px rgba(45, 212, 191, .14);
}
.hero h1 {
  font-size: clamp(26px, 2.3vw, 38px);
  line-height: 1.07;
  letter-spacing: -.035em;
  font-weight: 760;
  margin: 10px 0 8px;
  max-width: 820px;
  color: #F8FAFC;
}
.hero .lede {
  color: #B9C6DA;
  font-size: 13px;
  line-height: 1.6;
  max-width: 720px;
  margin: 0;
}
.hero-nav {
  display: flex;
  flex-wrap: wrap;
  gap: 3px;
  margin-top: 14px;
  padding-top: 11px;
  border-top: 1px solid rgba(255, 255, 255, .08);
}
.hero-nav a {
  color: #A9B8CE;
  text-decoration: none;
  font-size: 10.5px;
  font-weight: 600;
  padding: 6px 10px;
  border-radius: 999px;
  transition: background .18s ease, color .18s ease;
}
.hero-nav a:hover { color: #FFFFFF; background: rgba(255, 255, 255, .08); }
.hero-nav a.nav-cta {
  color: #99F6E4;
  background: rgba(45, 212, 191, .13);
  box-shadow: inset 0 0 0 1px rgba(45, 212, 191, .26);
}
.hero-nav a.nav-cta:hover { color: #FFFFFF; background: rgba(45, 212, 191, .26); }

/* ---------- live headline (title as message) ---------- */
.headline-banner {
  padding: 15px 20px 16px;
  background: var(--tok-headline-bg);
  border: 1px solid var(--tok-headline-border);
  border-left: 4px solid var(--tok-teal);
  border-radius: 14px;
  box-shadow: var(--tok-shadow);
  transition: background .25s ease, border-color .25s ease;
}
.headline-eyebrow {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  font-size: 9px;
  font-weight: 800;
  letter-spacing: .14em;
  text-transform: uppercase;
  color: var(--tok-accent-ink);
}
.headline-eyebrow .dot {
  width: 6px; height: 6px; border-radius: 50%;
  background: var(--tok-teal);
  box-shadow: 0 0 0 4px rgba(14, 165, 164, .14);
}
.headline-banner h2 {
  font-size: clamp(18px, 1.45vw, 23px);
  line-height: 1.28;
  letter-spacing: -.024em;
  font-weight: 760;
  color: var(--tok-ink);
  margin: 6px 0 0;
}
.headline-unit { white-space: nowrap; }
.headline-value {
  color: var(--tok-accent-ink);
  background: var(--tok-accent-tint);
  border-radius: 6px;
  padding: 0 5px;
  white-space: nowrap;
}
.headline-tail {
  margin: 6px 0 0;
  color: var(--tok-muted);
  font-size: 11.5px;
  font-weight: 500;
  line-height: 1.5;
}
.headline-tail b { color: var(--tok-text); font-weight: 650; }

/* ---------- section headers ---------- */
.section-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 20px;
  padding: 8px 2px 0;
  scroll-margin-top: 20px;
}
.section-eyebrow {
  font-size: 9px;
  letter-spacing: .15em;
  font-weight: 800;
  color: var(--tok-teal);
  text-transform: uppercase;
}
.section-head h2 {
  font-size: 20px;
  letter-spacing: -.025em;
  margin: 4px 0 3px;
  color: var(--tok-ink);
  font-weight: 750;
}
.section-head p { font-size: 11.5px; color: var(--tok-muted); margin: 0; line-height: 1.5; }
.section-meta {
  font-size: 9.5px;
  font-weight: 700;
  letter-spacing: .05em;
  text-transform: uppercase;
  color: var(--tok-muted);
  background: var(--tok-card);
  border: 1px solid var(--tok-line);
  border-radius: 999px;
  padding: 5px 10px;
  white-space: nowrap;
}

/* ---------- KPI cards ---------- */
.kpi-grid {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 13px;
}
.kpi-card {
  position: relative;
  overflow: hidden;
  background: var(--tok-card-grad);
  border: 1px solid var(--tok-line);
  border-radius: 14px;
  padding: 15px 15px 13px;
  box-shadow: var(--tok-shadow);
  transition: transform .2s ease, box-shadow .2s ease, border-color .2s ease, background .25s ease;
}
.kpi-card::before {
  content: "";
  position: absolute;
  left: 0; top: 0; bottom: 0;
  width: 3px;
  background: var(--tok-strong-line);
}
.kpi-card.kpi-highlight {
  background: var(--tok-highlight-bg);
  border-color: var(--tok-accent-border);
  box-shadow: 0 1px 2px rgba(15, 23, 42, .05), 0 16px 34px -24px rgba(14, 165, 164, .45);
}
.kpi-card.kpi-highlight::before { width: 4px; background: var(--tok-teal); }
.kpi-card.kpi-highlight .kpi-label { color: var(--tok-accent-ink); }
.kpi-card.kpi-highlight .kpi-value { color: var(--tok-accent-ink); }
.kpi-card:hover {
  transform: translateY(-2px);
  box-shadow: var(--tok-shadow-hover);
  border-color: var(--tok-strong-line);
}
.kpi-top { display: flex; align-items: center; gap: 9px; }
.kpi-icon {
  width: 32px; height: 32px;
  border-radius: 9px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: 0 0 auto;
  background: var(--tok-icon-bg);
  color: var(--tok-muted);
}
.kpi-card.kpi-highlight .kpi-icon {
  background: var(--tok-accent-tint);
  color: var(--tok-accent-ink);
}
.kpi-label {
  font-size: 9px;
  letter-spacing: .1em;
  text-transform: uppercase;
  color: var(--tok-muted);
  font-weight: 750;
  line-height: 1.25;
}
.kpi-value {
  font-size: clamp(20px, 1.5vw, 29px);
  font-weight: 780;
  letter-spacing: -.032em;
  color: var(--tok-ink);
  line-height: 1.12;
  margin-top: 11px;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.kpi-unit {
  font-size: .47em;
  font-weight: 650;
  color: var(--tok-muted);
  letter-spacing: 0;
  margin-left: 4px;
}
.kpi-detail {
  font-size: 10.5px;
  color: var(--tok-muted);
  margin-top: 7px;
  line-height: 1.45;
  min-height: 44px;
}

/* ---------- cards and charts ---------- */
.tok-card {
  background: var(--tok-card);
  border: 1px solid var(--tok-line);
  border-radius: 16px;
  box-shadow: var(--tok-shadow);
  padding: 18px;
  transition: box-shadow .2s ease, border-color .2s ease, background-color .25s ease;
}
.tok-card:hover { border-color: var(--tok-strong-line); box-shadow: var(--tok-shadow-hover); }
.tok-chart-card { padding: 15px 15px 7px; height: 100%; }
.chart-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  min-height: 54px;
  padding-bottom: 5px;
}
.chart-title-wrap { display: flex; align-items: flex-start; gap: 11px; min-width: 0; }
.chart-icon {
  width: 34px; height: 34px;
  border-radius: 10px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: 0 0 auto;
}
.chart-head h3 {
  font-size: 14px;
  font-weight: 750;
  letter-spacing: -.015em;
  margin: 0;
  color: var(--tok-ink);
  line-height: 1.25;
}
.chart-head p {
  font-size: 10.5px;
  color: var(--tok-muted);
  margin: 2px 0 0;
  line-height: 1.42;
}
.chart-chip {
  font-size: 9px;
  font-weight: 750;
  letter-spacing: .06em;
  text-transform: uppercase;
  color: var(--tok-muted);
  background: var(--tok-chip-bg);
  border: 1px solid var(--tok-line);
  border-radius: 999px;
  padding: 4px 8px;
  white-space: nowrap;
}
.anchor { display: block; position: relative; top: -18px; visibility: hidden; }
.tok-grid {
  display: grid !important;
  grid-template-columns: repeat(2, minmax(0, 1fr)) !important;
  gap: 16px !important;
}

/* ---------- story card: context -> conflict -> resolution ---------- */
.tok-story { padding: 18px 20px; }
.tok-story .chart-head { min-height: 48px; }
.story-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
  margin-top: 4px;
}
.story-beat {
  padding: 13px 14px 14px;
  border: 1px solid var(--tok-line);
  border-radius: 12px;
  background: var(--tok-card);
  transition: background .25s ease, border-color .25s ease;
}
.story-beat:nth-child(3) { background: var(--tok-accent-soft); border-color: var(--tok-accent-border); }
.story-kicker {
  display: block;
  font-size: 9px;
  font-weight: 800;
  letter-spacing: .12em;
  text-transform: uppercase;
  color: var(--tok-accent-ink);
  margin-bottom: 5px;
}
.story-beat h4 {
  margin: 0 0 5px;
  font-size: 12.5px;
  font-weight: 750;
  color: var(--tok-ink);
  letter-spacing: -.01em;
}
.story-beat p {
  margin: 0;
  font-size: 11.5px;
  line-height: 1.6;
  color: var(--tok-body-text);
}
.story-beat b { color: var(--tok-ink); font-weight: 700; }
.story-beat em { font-style: normal; font-weight: 650; color: var(--tok-accent-ink); }

/* ---------- boundary card ---------- */
.tok-boundary { padding: 18px 20px; }
.boundary-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 13px;
  margin-top: 10px;
}
.boundary-col { padding: 12px; border-radius: 11px; }
.boundary-col.included { background: var(--tok-included-bg); border: 1px solid var(--tok-included-border); }
.boundary-col.excluded { background: var(--tok-excluded-bg); border: 1px solid var(--tok-excluded-border); }
.boundary-label {
  font-size: 9px;
  font-weight: 800;
  letter-spacing: .12em;
  text-transform: uppercase;
}
.included .boundary-label { color: var(--tok-included-text); }
.excluded .boundary-label { color: var(--tok-excluded-text); }
.boundary-chips { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
.boundary-chips span {
  font-size: 10px;
  font-weight: 600;
  padding: 4px 8px;
  border-radius: 999px;
  background: var(--tok-card);
}
.included .boundary-chips span { color: var(--tok-included-text); border: 1px solid var(--tok-included-border); }
.excluded .boundary-chips span { color: var(--tok-excluded-text); border: 1px solid var(--tok-excluded-border); }
.boundary-note {
  font-size: 11px;
  color: var(--tok-muted);
  line-height: 1.65;
  margin: 13px 0 0;
}
.boundary-note b { color: var(--tok-text); }

/* ---------- table ---------- */
.tok-table-card { padding: 18px 18px 14px; }
.tok-toolbar { gap: 8px; flex-wrap: wrap; align-items: center; }
.table-note {
  font-size: 9px;
  letter-spacing: .12em;
  text-transform: uppercase;
  font-weight: 750;
  color: var(--tok-faint);
}
.tabulator {
  background: transparent;
  border: none;
  font-family: var(--tok-font);
  font-size: 11.5px;
}
.tabulator .tabulator-header {
  background: var(--tok-table-head-bg) !important;
  border-top: 1px solid var(--tok-line) !important;
  border-bottom: 1px solid var(--tok-line) !important;
  color: var(--tok-table-text) !important;
  font-size: 11px !important;
  font-weight: 700 !important;
  margin-bottom: 0 !important;
  padding-left: 0 !important;
}
.tabulator .tabulator-header .tabulator-col {
  background: transparent !important;
  border-right: none !important;
  color: var(--tok-table-text) !important;
}
.tabulator .tabulator-header .tabulator-col:first-child { padding-left: 0 !important; }
.tabulator .tabulator-header .tabulator-col .tabulator-col-content .tabulator-col-sorter .tabulator-arrow {
  border-bottom-color: #94A3B8 !important;
}
.tabulator .tabulator-header .tabulator-col[aria-sort="ascending"] .tabulator-arrow {
  border-bottom-color: var(--tok-teal) !important;
}
.tabulator .tabulator-header .tabulator-col[aria-sort="descending"] .tabulator-arrow {
  border-top-color: var(--tok-teal) !important;
}
.tabulator-row { background: var(--tok-table-row-bg) !important; border-bottom: 1px solid var(--tok-table-border); }
.tabulator-row:nth-child(even) { background: var(--tok-table-row-alt) !important; }
.tabulator-row:hover { background: var(--tok-table-hover) !important; }
.tabulator-row .tabulator-cell { background: transparent !important; }
.tabulator-row .tabulator-cell:first-child { border-left: none !important; padding-left: 10px !important; }
.tabulator-cell { border-right: none; padding: 7px 8px; color: var(--tok-table-text); }
.tabulator .tabulator-footer {
  background: transparent !important;
  border-top: 1px solid var(--tok-line) !important;
  color: var(--tok-muted) !important;
  font-weight: 500 !important;
}
.tabulator .tabulator-footer .tabulator-paginator { color: var(--tok-muted) !important; font-weight: 500 !important; }
.tabulator .tabulator-footer .tabulator-page-counter { color: var(--tok-muted) !important; font-weight: 500 !important; }
.tabulator .tabulator-footer .tabulator-page {
  background: var(--tok-card) !important;
  border: 1px solid var(--tok-line) !important;
  border-radius: 6px !important;
  color: var(--tok-body-text) !important;
  font-size: 10.5px !important;
  font-weight: 600 !important;
  padding: 3px 8px !important;
  margin: 0 2px !important;
}
.tabulator .tabulator-footer .tabulator-page.active {
  background: var(--tok-accent-ink) !important;
  border-color: var(--tok-accent-ink) !important;
  color: #FFFFFF !important;
}
.tabulator .tabulator-footer .tabulator-page:not(:disabled):hover {
  background: var(--tok-accent-soft) !important;
  border-color: var(--tok-teal) !important;
  color: var(--tok-accent-ink) !important;
}
.tabulator .tabulator-tableholder { scrollbar-width: thin; scrollbar-color: var(--tok-strong-line) var(--tok-line); background: transparent !important; }
.tabulator .tabulator-table { background: transparent !important; }
.tabulator .tabulator-row .tabulator-cell { color: var(--tok-table-text) !important; }
.tabulator .tabulator-row.tabulator-selected { background: var(--tok-table-hover) !important; }

/* ---------- sidebar ---------- */
.side-head { padding: 2px 4px 0; }
.side-eyebrow {
  font-size: 8.5px;
  letter-spacing: .16em;
  font-weight: 800;
  text-transform: uppercase;
  color: #5EEAD4;
}
.side-head h2 {
  color: #FFFFFF;
  font-size: 18px;
  letter-spacing: -.025em;
  margin: 5px 0 5px;
  font-weight: 750;
}
.side-head p {
  color: #93A4BC;
  font-size: 11px;
  line-height: 1.55;
  margin: 0;
}
.side-help {
  margin-top: 6px;
  padding-top: 10px;
  border-top: 1px solid rgba(255, 255, 255, .08);
}
.side-help summary {
  display: flex;
  align-items: center;
  gap: 8px;
  cursor: pointer;
  list-style: none;
  color: #B8C7DB;
  font-size: 10.5px;
  font-weight: 650;
  padding: 5px 2px;
  user-select: none;
}
.side-help summary::-webkit-details-marker { display: none; }
.side-help summary::before {
  content: "?";
  width: 20px; height: 20px;
  border-radius: 7px;
  background: rgba(255, 255, 255, .06);
  border: 1px solid rgba(255, 255, 255, .12);
  color: #5EEAD4;
  font-size: 10px;
  font-weight: 800;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: 0 0 auto;
}
.side-help summary::after {
  content: "+";
  margin-left: auto;
  color: #7D8FA8;
  font-size: 13px;
  line-height: 1;
}
.side-help[open] summary::after { content: "−"; }
.side-help summary:hover { color: #FFFFFF; }
.side-help-body { padding: 2px 0 0; }
.guide-item {
  display: flex;
  gap: 10px;
  padding: 8px 0;
  border-bottom: 1px dashed rgba(255, 255, 255, .07);
}
.guide-item:last-child { border-bottom: none; }
.guide-num {
  width: 22px; height: 22px;
  border-radius: 7px;
  background: rgba(20, 184, 166, .14);
  color: #5EEAD4;
  font-size: 9.5px;
  font-weight: 800;
  display: flex;
  align-items: center;
  justify-content: center;
  flex: 0 0 auto;
}
.guide-item strong {
  display: block;
  color: #E2E8F0;
  font-size: 11px;
  font-weight: 650;
  margin-bottom: 2px;
}
.guide-item p { color: #8FA1B9; font-size: 10px; line-height: 1.45; margin: 0; }

/* sidebar widgets (these classes live inside each widget's shadow root) */
.bk-input-group > label {
  color: #C9D6E8 !important;
  font-family: var(--tok-font) !important;
  font-size: 9px !important;
  text-transform: uppercase;
  letter-spacing: .1em;
  font-weight: 700 !important;
  margin-bottom: 4px !important;
}
select.bk-input,
.bk-input {
  background: #111E35 !important;
  color: #F8FAFC !important;
  border: 1px solid rgba(255, 255, 255, .12) !important;
  border-radius: 9px !important;
  min-height: 36px !important;
  font-family: var(--tok-font) !important;
  font-size: 11.5px !important;
  box-shadow: none !important;
}
select.bk-input:focus,
.bk-input:focus {
  border-color: rgba(45, 212, 191, .7) !important;
  box-shadow: 0 0 0 3px rgba(20, 184, 166, .14) !important;
}
.bk-btn {
  background: #FFFFFF !important;
  color: #0F172A !important;
  border: 1px solid #CBD5E1 !important;
  border-radius: 9px !important;
  font-family: var(--tok-font) !important;
  font-size: 10.5px !important;
  font-weight: 650 !important;
  letter-spacing: .01em;
  padding: 7px 11px !important;
  box-shadow: none !important;
  transition: background .16s ease, border-color .16s ease, color .16s ease;
}
.bk-btn:hover {
  background: #F0FDFA !important;
  border-color: #5EEAD4 !important;
  color: #0F766E !important;
}
.bk-slider-title,
.bk-slider-value,
.bk-slider-label {
  color: #C9D6E8 !important;
  font-family: var(--tok-font) !important;
  font-size: 11px !important;
}
.bk-slider-value { color: #5EEAD4 !important; font-weight: 700 !important; }
.noUi-target {
  background: #334155 !important;
  border: none !important;
  box-shadow: none !important;
  height: 4px !important;
}
.noUi-connect { background: linear-gradient(90deg, #14B8A6, #22D3EE) !important; }
.noUi-handle {
  width: 15px !important;
  height: 15px !important;
  border-radius: 50% !important;
  background: #FFFFFF !important;
  border: 3px solid #14B8A6 !important;
  box-shadow: 0 2px 8px rgba(0, 0, 0, .35) !important;
  top: -6px !important;
  right: -7px !important;
}
.noUi-handle::before,
.noUi-handle::after { display: none !important; }


/* ---------- footer / About the data ---------- */
.app-footer {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: end;
  gap: 14px 28px;
  padding: 20px 4px 0;
  border-top: 1px solid var(--tok-line);
  margin-top: 6px;
}
.footer-title {
  font-size: 9px;
  font-weight: 800;
  letter-spacing: .13em;
  text-transform: uppercase;
  color: var(--tok-accent-ink);
  margin-bottom: 6px;
}
.app-footer p { font-size: 10.5px; color: var(--tok-muted); margin: 0 0 4px; line-height: 1.6; }
.app-footer p:last-child { margin-bottom: 0; }
.app-footer strong { color: var(--tok-text); }
.footer-links { display: flex; gap: 14px; flex-wrap: wrap; justify-content: flex-end; }
.footer-links a {
  font-size: 10.5px;
  color: var(--tok-accent-ink);
  text-decoration: none;
  font-weight: 650;
  white-space: nowrap;
}
.footer-links a:hover { text-decoration: underline; }

/* ---------- responsive ---------- */
@media (max-width: 1280px) {
  .kpi-grid { grid-template-columns: repeat(3, minmax(0, 1fr)); }
}
@media (max-width: 1050px) {
  .tok-grid { grid-template-columns: 1fr !important; }
  .story-grid { grid-template-columns: 1fr; }
}
@media (max-width: 860px) {
  #main { padding: 16px 14px 26px !important; }
  .hero { padding: 22px 20px 18px; border-radius: 18px; }
  .kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .boundary-grid { grid-template-columns: 1fr; }
  .app-footer { grid-template-columns: 1fr; }
  .footer-links { justify-content: flex-start; }
}
@media (max-width: 600px) {
  .kpi-grid { grid-template-columns: 1fr; }
}

/* ---------- sidebar export block ---------- */
.side-export-wrap {
  gap: 9px;
  padding: 12px 12px 13px;
  border-radius: 13px;
  background: linear-gradient(155deg, rgba(20, 184, 166, .16) 0%, rgba(59, 130, 246, .10) 100%);
  border: 1px solid rgba(45, 212, 191, .28);
}
.side-export-title {
  display: flex;
  align-items: center;
  gap: 7px;
  color: #F8FAFC;
  font-size: 11.5px;
  font-weight: 750;
  letter-spacing: -.01em;
  margin-bottom: 4px;
}
.side-export-title .dot {
  width: 6px; height: 6px; border-radius: 50%;
  background: #2DD4BF;
  box-shadow: 0 0 0 3px rgba(45, 212, 191, .16);
}
.side-export-copy {
  margin: 5px 0 0;
  color: #C7D2E3;
  font-size: 10.5px;
  line-height: 1.5;
}

/* ---------- country report card ---------- */
.tok-report { padding: 18px 20px 17px; }
.report-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 20px;
  align-items: center;
}
.report-eyebrow {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  font-size: 9px;
  font-weight: 800;
  letter-spacing: .14em;
  text-transform: uppercase;
  color: var(--tok-accent-ink);
}
.report-eyebrow .dot {
  width: 6px; height: 6px; border-radius: 50%;
  background: var(--tok-teal);
  box-shadow: 0 0 0 4px rgba(14, 165, 164, .14);
}
.report-copy h3 {
  margin: 6px 0 4px;
  font-size: 18px;
  line-height: 1.2;
  letter-spacing: -.024em;
  font-weight: 760;
  color: var(--tok-ink);
}
.report-copy p {
  margin: 0;
  font-size: 11.5px;
  line-height: 1.6;
  color: var(--tok-body-text);
  max-width: 620px;
}
.report-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 12px;
}
.report-chips span {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 10px;
  font-weight: 600;
  color: var(--tok-body-text);
  background: var(--tok-chip-bg);
  border: 1px solid var(--tok-line);
  border-radius: 999px;
  padding: 5px 10px;
  transition: background-color .25s ease, border-color .25s ease, color .25s ease;
}
.report-chips b { color: var(--tok-ink); font-weight: 750; }
.report-qr {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 5px;
  padding: 10px 11px 9px;
  background: #FFFFFF;
  border: 1px solid #E2E8F0;
  border-radius: 14px;
  box-shadow: 0 12px 30px -20px rgba(15, 23, 42, .45);
}
.report-qr img {
  display: block;
  width: 118px;
  height: 118px;
  image-rendering: pixelated;
  animation: tok-fade .35s ease both;
  transition: transform .2s ease;
}
.report-qr:hover img { transform: scale(1.035); }
.report-qr-cap {
  font-size: 8px;
  font-weight: 800;
  letter-spacing: .1em;
  text-transform: uppercase;
  color: #0F766E;
}
.report-qr-url {
  max-width: 150px;
  font-size: 7.5px;
  line-height: 1.35;
  color: #64748B;
  text-align: center;
  word-break: break-all;
}
.report-actions {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  margin-top: 14px;
}
.report-hint { font-size: 10px; color: var(--tok-muted); line-height: 1.5; }
.report-hint b { color: var(--tok-text); font-weight: 650; }

/* ---------- motion ---------- */
@keyframes tok-rise {
  from { opacity: 0; transform: translateY(7px); }
  to { opacity: 1; transform: translateY(0); }
}
@keyframes tok-fade {
  from { opacity: 0; }
  to { opacity: 1; }
}
@keyframes tok-pop {
  0% { transform: scale(.965); opacity: .55; }
  100% { transform: scale(1); opacity: 1; }
}
@keyframes tok-pulse {
  0%, 100% { box-shadow: 0 0 0 3px rgba(45, 212, 191, .16); }
  50% { box-shadow: 0 0 0 6px rgba(45, 212, 191, .05); }
}
.hero h1, .hero .lede, .hero-nav { animation: tok-rise .46s cubic-bezier(.22, .8, .36, 1) both; }
.hero .lede { animation-delay: .06s; }
.hero-nav { animation-delay: .12s; }
.headline-banner { animation: tok-rise .3s cubic-bezier(.22, .8, .36, 1) both; }
.headline-banner .headline-value {
  display: inline-block;
  animation: tok-pop .34s cubic-bezier(.22, .8, .36, 1) both;
}
.headline-eyebrow .dot { animation: tok-pulse 2.8s ease-in-out infinite; }
.kpi-card { animation: tok-rise .32s cubic-bezier(.22, .8, .36, 1) both; }
.kpi-grid .kpi-card:nth-child(1) { animation-delay: .02s; }
.kpi-grid .kpi-card:nth-child(2) { animation-delay: .06s; }
.kpi-grid .kpi-card:nth-child(3) { animation-delay: .10s; }
.kpi-grid .kpi-card:nth-child(4) { animation-delay: .14s; }
.kpi-grid .kpi-card:nth-child(5) { animation-delay: .18s; }
.tok-card { animation: tok-rise .34s cubic-bezier(.22, .8, .36, 1) both; }
.tok-story { animation-delay: .04s; }
.chart-icon { transition: transform .2s ease, background-color .25s ease, color .25s ease; }
.tok-card:hover .chart-icon { transform: translateY(-1px) scale(1.045); }
.hero-nav a, .footer-links a { transition: background .18s ease, color .18s ease, opacity .18s ease; }
.hero-nav a:active { transform: translateY(1px); }

@media (max-width: 760px) {
  .report-grid { grid-template-columns: 1fr; }
  .report-qr { justify-self: start; }
}
@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after {
    animation-duration: .001ms !important;
    animation-iteration-count: 1 !important;
    transition-duration: .001ms !important;
    scroll-behavior: auto !important;
  }
}
"""

RESET_BUTTON_CSS = """
.bk-btn.bk-btn-default {
  background: rgba(255, 255, 255, .06) !important;
  color: #E2E8F0 !important;
  border: 1px solid rgba(255, 255, 255, .14) !important;
  border-radius: 9px !important;
  font-family: var(--tok-font) !important;
  font-size: 11px !important;
  font-weight: 650 !important;
  width: 100%;
  box-shadow: none !important;
}
.bk-btn.bk-btn-default:hover {
  background: rgba(20, 184, 166, .16) !important;
  border-color: rgba(45, 212, 191, .5) !important;
  color: #FFFFFF !important;
}
"""

EXPORT_BUTTON_CSS = """
:host {
  margin: 0 !important;
  display: inline-flex !important;
  flex: 0 0 auto !important;
  width: auto !important;
}
.bk-input-group { margin: 0 !important; width: auto !important; }
.bk-input-group > label { display: none !important; }
.bk-btn.bk-btn-default {
  background: #FFFFFF !important;
  color: #0F766E !important;
  border: 1px solid #CBD5E1 !important;
  border-radius: 8px !important;
  font-family: var(--tok-font) !important;
  font-size: 10.5px !important;
  font-weight: 650 !important;
  padding: 7px 12px !important;
  min-height: 34px !important;
  box-shadow: 0 1px 2px rgba(15, 23, 42, .04) !important;
  transition: background .16s ease, border-color .16s ease;
}
.bk-btn.bk-btn-default:hover {
  background: #F0FDFA !important;
  border-color: #5EEAD4 !important;
}
.bk-btn.bk-btn-default > a {
  color: #0F766E !important;
  font-family: var(--tok-font) !important;
  font-size: 10.5px !important;
  font-weight: 650 !important;
}
.bk-btn.bk-btn-default > a::before {
  content: "\\2193";
  margin-right: 5px;
  color: #14B8A6;
  font-size: 12px;
}
"""

THEME_BUTTON_CSS = """
:host {
  margin: 0 0 0 8px !important;
  padding: 0 !important;
  display: inline-flex !important;
  width: auto !important;
  flex: 0 0 auto !important;
}
.bk-input-group { margin: 0 !important; width: auto !important; }
.bk-btn.bk-btn-default {
  display: inline-flex !important;
  align-items: center !important;
  justify-content: center !important;
  height: 32px !important;
  padding: 0 13px !important;
  border-radius: 999px !important;
  background: rgba(255, 255, 255, .08) !important;
  border: 1px solid rgba(255, 255, 255, .16) !important;
  color: #E2E8F0 !important;
  font-family: var(--tok-font) !important;
  font-size: 11px !important;
  font-weight: 650 !important;
  letter-spacing: .01em !important;
  white-space: nowrap !important;
  box-shadow: none !important;
  transition: background .18s ease, border-color .18s ease, color .18s ease, transform .18s ease !important;
}
.bk-btn.bk-btn-default:hover {
  background: rgba(45, 212, 191, .18) !important;
  border-color: rgba(45, 212, 191, .55) !important;
  color: #FFFFFF !important;
  transform: translateY(-1px);
}
.bk-btn.bk-btn-default:active { transform: translateY(0) scale(.97); }
"""

REPORT_BUTTON_CSS = """
:host {
  display: inline-flex !important;
  margin: 0 !important;
  padding: 0 !important;
  width: auto !important;
  flex: 0 0 auto !important;
}
.bk-input-group { margin: 0 !important; width: auto !important; }
.bk-btn.bk-btn-default {
  display: inline-flex !important;
  align-items: center !important;
  justify-content: center !important;
  min-height: 38px !important;
  padding: 0 !important;
  border-radius: 10px !important;
  background: linear-gradient(95deg, #0D9488 0%, #0EA5A4 55%, #0891B2 100%) !important;
  border: 1px solid rgba(255, 255, 255, .14) !important;
  box-shadow: 0 12px 26px -14px rgba(13, 148, 136, .85) !important;
  transition: transform .16s ease, box-shadow .16s ease, filter .16s ease !important;
}
.bk-btn.bk-btn-default:hover {
  background: linear-gradient(95deg, #0F9F92 0%, #14B8A6 55%, #0EA5E9 100%) !important;
  border-color: rgba(255, 255, 255, .22) !important;
  transform: translateY(-1px);
  box-shadow: 0 16px 30px -14px rgba(13, 148, 136, .95) !important;
}
.bk-btn.bk-btn-default:active { transform: translateY(0) scale(.985); }
.bk-btn.bk-btn-default > a {
  display: inline-flex !important;
  align-items: center !important;
  gap: 6px !important;
  height: auto !important;
  padding: 9px 17px !important;
  color: #FFFFFF !important;
  font-family: var(--tok-font) !important;
  font-size: 11.5px !important;
  font-weight: 700 !important;
  letter-spacing: .01em !important;
  text-decoration: none !important;
  background: transparent !important;
}
.bk-btn.bk-btn-default > a::before {
  content: "\\2193";
  font-size: 13px;
  line-height: 1;
  color: #CCFBF1;
}
"""

SIDEBAR_REPORT_BUTTON_CSS = REPORT_BUTTON_CSS + """
:host { display: flex !important; width: 100% !important; }
.bk-input-group { width: 100% !important; }
.bk-btn.bk-btn-default { width: 100% !important; min-height: 36px !important; }
.bk-btn.bk-btn-default > a { width: 100% !important; justify-content: center !important; padding: 8px 12px !important; font-size: 11px !important; }
"""

# Panel 1.11 renders every component inside its own shadow root. Global
# stylesheets (``template.config.raw_css``) only reach the template shell, so
# the dashboard's component markup would otherwise render with browser
# defaults. This tiny bootstrap copies the stylesheet into every shadow root
# (including roots created later) using a shared constructable stylesheet.
# Colour variables are defined on :root and inherited through the shadow
# boundary, so the same sheet also drives the dark/light theme toggle.
_SHADOW_CSS = APP_CSS
SHADOW_CSS_BOOTSTRAP = f"""
<script>
(function () {{
  // ---- light / dark theme (shared by dashboard CSS, Plotly re-render and PDFs) ----
  // The cookie is the single source of truth read by both the browser and the
  // Panel server, so charts and page colours stay in sync across reloads.
  const THEME_COOKIE = "tokwatt-theme";
  function readTheme() {{
    try {{
      const match = document.cookie.match(/(?:^|; )tokwatt-theme=(dark|light)/);
      if (match) return match[1];
    }} catch (err) {{}}
    try {{
      const stored = window.localStorage.getItem(THEME_COOKIE);
      if (stored === "dark" || stored === "light") return stored;
    }} catch (err) {{}}
    return "light";
  }}
  function applyTheme(theme) {{
    document.documentElement.setAttribute("data-theme", theme);
    document.documentElement.style.colorScheme = theme;
  }}
  function setTheme(theme) {{
    window.__tokwattTheme = theme;
    applyTheme(theme);
    try {{
      document.cookie = THEME_COOKIE + "=" + theme + "; path=/; max-age=31536000; SameSite=Lax";
    }} catch (err) {{}}
    try {{
      window.localStorage.setItem(THEME_COOKIE, theme);
    }} catch (err) {{}}
  }}
  window.__tokwattTheme = readTheme();
  applyTheme(window.__tokwattTheme);
  window.tokwattSetTheme = setTheme;
  window.tokwattToggleTheme = function () {{
    setTheme(window.__tokwattTheme === "dark" ? "light" : "dark");
  }};
  try {{
    if (!/(?:^|; )tokwatt-theme=/.test(document.cookie)) {{
      setTheme(window.__tokwattTheme);
    }}
  }} catch (err) {{}}

  if (window.__tokwattShadowCss) return;
  window.__tokwattShadowCss = true;
  const CSS = {json.dumps(_SHADOW_CSS)};
  let sheet = null;
  try {{
    sheet = new CSSStyleSheet();
    sheet.replaceSync(CSS);
  }} catch (err) {{
    sheet = null;
  }}
  const applied = new WeakSet();
  function apply(root) {{
    if (!root || applied.has(root)) return;
    applied.add(root);
    if (sheet) {{
      try {{
        root.adoptedStyleSheets = [...root.adoptedStyleSheets, sheet];
        return;
      }} catch (err) {{}}
    }}
    const style = document.createElement("style");
    style.setAttribute("data-tokwatt", "shadow");
    style.textContent = CSS;
    root.appendChild(style);
  }}
  function walk(node) {{
    if (!node || node.nodeType !== 1) return;
    if (node.shadowRoot) {{
      apply(node.shadowRoot);
      for (const child of node.shadowRoot.children) walk(child);
    }}
    for (const child of node.children) walk(child);
  }}
  const attach = Element.prototype.attachShadow;
  if (attach) {{
    Element.prototype.attachShadow = function (init) {{
      const root = attach.call(this, init);
      apply(root);
      return root;
    }};
  }}
  walk(document.documentElement);
  let pending = false;
  const rescan = () => {{
    if (pending) return;
    pending = true;
    requestAnimationFrame(() => {{
      pending = false;
      walk(document.documentElement);
    }});
  }};
  new MutationObserver(rescan).observe(document.documentElement, {{
    childList: true,
    subtree: true,
  }});
}})();
</script>
"""


def shadow_css_bootstrap() -> pn.pane.HTML:
    """Inject ``APP_CSS`` into Panel's per-component shadow roots."""
    return pn.pane.HTML(
        SHADOW_CSS_BOOTSTRAP,
        height=0,
        margin=0,
        sizing_mode="stretch_width",
        styles={"display": "none"},
    )


def chart_colors(dark: bool = False) -> dict[str, str]:
    """Plotting palette shared by the light and dark dashboard modes."""
    if dark:
        return {
            "ink": "#CBD5E1",
            "muted": "#94A3B8",
            "grid": "#1E293B",
            "tick": "#334155",
            "axis_title": "#94A3B8",
            "ref": "#64748B",
            "ref_error": "#475569",
            "marker_line": "#0F1A2E",
            "bar_muted": "#334155",
            "text": "#E2E8F0",
            "accent": "#2DD4BF",
            "accent_ink": "#5EEAD4",
            "violet": "#A78BFA",
            "amber": "#FBBF24",
            "green": "#34D399",
            "carbon": "#A78BFA",
            "carbon_tick": "#4C1D95",
            "zero": "#64748B",
            "estimates": "rgba(148, 163, 184, 0.32)",
            "hover_bg": "#1E293B",
            "hover_fg": "#F8FAFC",
        }
    return {
        "ink": "#475569",
        "muted": "#64748B",
        "grid": "#EEF2F7",
        "tick": "#E2E8F0",
        "axis_title": "#64748B",
        "ref": "#94A3B8",
        "ref_error": "#CBD5E1",
        "marker_line": "#FFFFFF",
        "bar_muted": "#CBD5E1",
        "text": "#334155",
        "accent": ACCENT,
        "accent_ink": "#0F766E",
        "violet": PURPLE,
        "amber": ORANGE,
        "green": GREEN,
        "carbon": "#7C3AED",
        "carbon_tick": "#DDD6FE",
        "zero": "#94A3B8",
        "estimates": "rgba(148, 163, 184, 0.42)",
        "hover_bg": INK,
        "hover_fg": "#F8FAFC",
    }


def polish_figure(
    fig: go.Figure,
    height: int = 430,
    margin: dict | None = None,
    legend: bool = True,
    dark: bool = False,
) -> go.Figure:
    """Apply the shared Plotly styling (light card or dark card)."""
    colors = chart_colors(dark)
    fig.update_layout(
        template=PLOTLY_TEMPLATE,
        height=height,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family=PLOTLY_FONT, size=11.5, color=colors["ink"]),
        title_text=None,
        margin=margin or dict(l=8, r=18, t=14, b=66),
        hovermode="closest",
        hoverlabel=dict(
            bgcolor=colors["hover_bg"],
            bordercolor=colors["hover_bg"],
            font=dict(family=PLOTLY_FONT, size=12, color=colors["hover_fg"]),
        ),
    )
    if legend:
        fig.update_layout(
            legend=dict(
                orientation="h",
                yanchor="top",
                y=-0.18,
                x=0,
                bgcolor="rgba(0,0,0,0)",
                font=dict(size=9.5, color=colors["muted"]),
                itemsizing="constant",
            )
        )
    else:
        fig.update_layout(showlegend=False)
    fig.update_xaxes(
        showgrid=True,
        gridcolor=colors["grid"],
        gridwidth=1,
        zeroline=False,
        showline=False,
        ticks="outside",
        ticklen=4,
        tickcolor=colors["tick"],
        title_font=dict(size=10.5, color=colors["axis_title"]),
        tickfont=dict(size=10, color=colors["muted"]),
        automargin=True,
    )
    fig.update_yaxes(
        showgrid=False,
        zeroline=False,
        showline=False,
        ticks="",
        title_font=dict(size=10.5, color=colors["axis_title"]),
        tickfont=dict(size=10, color=colors["muted"]),
        automargin=True,
    )
    return fig


def add_carbon_axis(
    fig: go.Figure,
    country: str,
    x_low: float,
    x_high: float,
    dark: bool = False,
) -> go.Figure:
    """Add a top x-axis that converts Wh (bottom, log scale) to mgCO2e on the selected grid.

    Carbon (mgCO2e) = energy (Wh) * intensity (gCO2e/kWh), so the top axis is
    the same logarithmic scale shifted by log10(intensity). The overlay axis is
    linear with the same range as the log10 of the bottom axis so tick positions
    line up exactly.
    """
    colors = chart_colors(dark)
    intensity = grid_intensity(country)
    if not np.isfinite(intensity) or intensity <= 0:
        fig.add_annotation(
            text=f"{country} reports 0 gCO₂e/kWh — carbon values are zero on this grid",
            x=0.5,
            y=1.12,
            xref="paper",
            yref="paper",
            showarrow=False,
            font=dict(size=10, color=colors["zero"]),
        )
        return fig

    x_low = max(float(x_low), 1e-12)
    x_high = max(float(x_high), x_low * 10)
    pad = 0.18
    e_lo = float(np.log10(x_low) - pad)
    e_hi = float(np.log10(x_high) + pad)
    c_lo = e_lo + float(np.log10(intensity))
    c_hi = e_hi + float(np.log10(intensity))

    k_start = int(np.ceil(c_lo))
    k_end = int(np.floor(c_hi))
    carbon_ticks = [10.0**k for k in range(k_start, k_end + 1)]
    tick_positions = [float(np.log10(v) - np.log10(intensity)) for v in carbon_ticks]
    tick_labels = [fmt_carbon_tick(v) for v in carbon_ticks]

    fig.update_layout(
        xaxis=dict(range=[e_lo, e_hi]),
        xaxis2=dict(
            title=dict(
                text=f"mgCO₂e per request on {country}'s grid",
                font=dict(size=10.5, color=colors["carbon"]),
                standoff=8,
            ),
            overlaying="x",
            side="top",
            type="linear",
            range=[e_lo, e_hi],
            tickmode="array",
            tickvals=tick_positions,
            ticktext=tick_labels,
            tickfont=dict(size=10, color=colors["carbon"]),
            showgrid=False,
            zeroline=False,
            showline=False,
            ticks="outside",
            ticklen=4,
            tickcolor=colors["carbon_tick"],
            automargin=True,
        ),
    )
    # Plotly.js drops an overlaying axis that no trace references, so keep an
    # invisible, empty trace anchored to x2; it adds no visible marks or legend.
    fig.add_trace(
        go.Scatter(
            x=[],
            y=[],
            xaxis="x2",
            yaxis="y",
            mode="markers",
            marker=dict(opacity=0, size=0),
            showlegend=False,
            hoverinfo="skip",
            name="carbon-top-axis",
        )
    )
    return fig


# ---------------------------------------------------------------------------
# Figures
# ---------------------------------------------------------------------------
def energy_ladder_figure(
    task_id: str, country: str = DEFAULT_COUNTRY, dark: bool = False
) -> go.Figure:
    colors = chart_colors(dark)
    ladder = DEFAULTS.sort_values("central_wh").copy()
    ladder["low_error"] = ladder["central_wh"] - ladder["low_wh"]
    ladder["high_error"] = ladder["high_wh"] - ladder["central_wh"]
    evidence = EVIDENCE.loc[EVIDENCE["task_id"].isin(ladder["task_id"])].copy()
    selected = ladder.loc[ladder["task_id"].eq(task_id)].iloc[0]
    intensity = grid_intensity(country)
    evidence_carbon = evidence["energy_wh_harmonized"] * intensity
    ladder_carbon = ladder["central_wh"] * intensity
    selected_carbon = selected["central_wh"] * intensity

    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=evidence["energy_wh_harmonized"],
            y=evidence["label"],
            mode="markers",
            name="Published estimates",
            marker=dict(color=colors["estimates"], size=6),
            customdata=np.column_stack(
                [
                    evidence["estimate_id"],
                    evidence["short_name"].fillna("Unknown source"),
                    evidence["model"].fillna("Not reported"),
                    evidence["method"].map(pretty_method),
                    evidence["functional_unit"].fillna("Not reported"),
                    evidence_carbon,
                ]
            ),
            hovertemplate=(
                "<b>%{y}</b><br>%{x:.4g} Wh (harmonized)"
                f"<br>On {country}'s grid: %{{customdata[5]:.4g}} mgCO₂e"
                "<br>ID: %{customdata[0]}"
                "<br>Source: %{customdata[1]}"
                "<br>Model: %{customdata[2]}"
                "<br>Method: %{customdata[3]}"
                "<br>Unit: %{customdata[4]}<extra></extra>"
            ),
        )
    )
    # Keep every non-selected reference muted so the chosen task is the single
    # focus of the chart (highlight one series, grey out the rest).
    fig.add_trace(
        go.Scatter(
            x=ladder["central_wh"],
            y=ladder["label"],
            mode="markers",
            name="Task reference",
            marker=dict(
                size=10,
                color=colors["ref"],
                opacity=0.9,
                line=dict(width=1, color=colors["marker_line"]),
            ),
            error_x=dict(
                type="data",
                symmetric=False,
                array=ladder["high_error"],
                arrayminus=ladder["low_error"],
                thickness=1,
                width=0,
                color=colors["ref_error"],
            ),
            customdata=np.column_stack(
                [
                    ladder["low_wh"],
                    ladder["high_wh"],
                    ladder["n_estimates"],
                    ladder["n_sources"],
                    ladder_carbon,
                ]
            ),
            hovertemplate=(
                "<b>%{y}</b><br>Reference: %{x:.4g} Wh"
                "<br>Range: %{customdata[0]:.4g}–%{customdata[1]:.4g} Wh"
                f"<br>On {country}'s grid: %{{customdata[4]:.4g}} mgCO₂e"
                "<br>Reference estimates: %{customdata[2]}"
                "<br>Sources: %{customdata[3]}<extra></extra>"
            ),
        )
    )
    fig.add_trace(
        go.Scatter(
            x=[selected["central_wh"]],
            y=[selected["label"]],
            mode="markers",
            name="Selected task",
            marker=dict(
                color=colors["accent"],
                size=18,
                symbol="diamond",
                line=dict(width=2, color=colors["marker_line"]),
            ),
            error_x=dict(
                type="data",
                symmetric=False,
                array=[selected["high_wh"] - selected["central_wh"]],
                arrayminus=[selected["central_wh"] - selected["low_wh"]],
                thickness=2,
                width=0,
                color=colors["accent"],
            ),
            customdata=[
                [
                    selected["low_wh"],
                    selected["high_wh"],
                    selected["n_estimates"],
                    selected["n_sources"],
                    selected_carbon,
                ]
            ],
            hovertemplate=(
                "<b>Selected: %{y}</b><br>Central: %{x:.4g} Wh"
                "<br>Range: %{customdata[0]:.4g}–%{customdata[1]:.4g} Wh"
                f"<br>On {country}'s grid: %{{customdata[4]:.4g}} mgCO₂e"
                "<br>Reference estimates: %{customdata[2]}"
                "<br>Sources: %{customdata[3]}<extra></extra>"
            ),
        )
    )
    fig.update_layout(
        template=PLOTLY_TEMPLATE,
        height=465,
        margin=dict(l=10, r=20, t=62, b=58),
        legend=dict(orientation="h", y=-0.18, x=0),
    )
    fig.update_xaxes(title="Wh per functional unit", type="log")
    fig.update_yaxes(
        title="",
        categoryorder="array",
        categoryarray=ladder["label"].tolist(),
    )
    polish_figure(
        fig,
        height=485,
        margin=dict(l=8, r=18, t=62, b=86),
        dark=dark,
    )
    fig.update_layout(
        legend=dict(
            orientation="h",
            yanchor="top",
            y=-0.23,
            x=0,
            bgcolor="rgba(0,0,0,0)",
            font=dict(size=9.5, color=colors["muted"]),
            itemsizing="constant",
        )
    )
    x_low = float(min(evidence["energy_wh_harmonized"].min(), ladder["low_wh"].min()))
    x_high = float(max(evidence["energy_wh_harmonized"].max(), ladder["high_wh"].max()))
    add_carbon_axis(fig, country, x_low, x_high, dark=dark)
    return fig


def carbon_context_figure(
    task_id: str, country: str, dark: bool = False
) -> go.Figure:
    """Grid carbon context bars plus a compact where-does-your-grid-rank strip."""
    colors = chart_colors(dark)
    selected = DEFAULTS.loc[DEFAULTS["task_id"].eq(task_id)].iloc[0]
    selected_grid = GRID.loc[GRID["region"].eq(country)].iloc[0]
    intensity = float(selected_grid["carbon_intensity_gco2e_per_kwh"])
    central_wh = float(selected["central_wh"])
    carbon = GRID[["region", "year", "carbon_intensity_gco2e_per_kwh"]].copy()
    carbon["mgco2e_central"] = (
        selected["central_wh"] * carbon["carbon_intensity_gco2e_per_kwh"]
    )
    carbon["mgco2e_low"] = (
        selected["low_wh"] * carbon["carbon_intensity_gco2e_per_kwh"]
    )
    carbon["mgco2e_high"] = (
        selected["high_wh"] * carbon["carbon_intensity_gco2e_per_kwh"]
    )
    focus = pd.concat(
        [
            carbon.nsmallest(6, "mgco2e_central"),
            carbon.nlargest(6, "mgco2e_central"),
            carbon.loc[carbon["region"].eq(country)],
        ]
    ).drop_duplicates("region").sort_values("mgco2e_central")
    central = focus["mgco2e_central"]
    x_max = max(float(carbon["mgco2e_high"].max()) * 1.06, 1.0)
    selected_mg = intensity * central_wh
    rank_phrase = grid_rank_phrase(country)

    intensities = carbon["carbon_intensity_gco2e_per_kwh"].to_numpy(dtype=float)
    edges = np.linspace(
        float(intensities.min()),
        max(float(intensities.max()), 1.0),
        41,
    )
    counts, edges = np.histogram(intensities, bins=edges)
    centers = (edges[:-1] + edges[1:]) / 2.0
    widths = np.diff(edges)
    selected_bin = int(
        np.clip(np.searchsorted(edges, intensity, side="right") - 1, 0, len(counts) - 1)
    )
    peak = max(int(counts.max()), 1)
    strip_top = float(counts[selected_bin]) + max(peak * 0.07, 0.35)

    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        row_heights=[0.72, 0.28],
        vertical_spacing=0.115,
    )
    fig.add_trace(
        go.Bar(
            x=central,
            y=focus["region"],
            orientation="h",
            name="Cleanest and dirtiest grids",
            marker_color=np.where(
                focus["region"].eq(country), colors["accent"], colors["bar_muted"]
            ),
            error_x=dict(
                type="data",
                symmetric=False,
                array=focus["mgco2e_high"] - central,
                arrayminus=central - focus["mgco2e_low"],
                thickness=1,
                width=0,
                color=colors["ref"],
            ),
            customdata=np.column_stack(
                [
                    focus["carbon_intensity_gco2e_per_kwh"],
                    focus["year"],
                    focus["mgco2e_low"],
                    focus["mgco2e_high"],
                ]
            ),
            hovertemplate=(
                "<b>%{y}</b><br>%{x:.4g} mgCO₂e per request"
                "<br>Range: %{customdata[2]:.4g}–%{customdata[3]:.4g} mgCO₂e"
                "<br>Grid intensity: %{customdata[0]:.4g} gCO₂e/kWh"
                "<br>Grid year: %{customdata[1]}<extra></extra>"
            ),
        ),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Bar(
            x=centers * central_wh,
            y=counts,
            width=widths * central_wh * 0.84,
            name="All grid records",
            marker_color=[
                colors["accent"] if index == selected_bin else colors["bar_muted"]
                for index in range(len(counts))
            ],
            marker_line_width=0,
            customdata=np.column_stack([edges[:-1], edges[1:], counts]),
            hovertemplate=(
                "<b>%{customdata[2]:.0f} grid records</b>"
                "<br>%{customdata[0]:.4g}–%{customdata[1]:.4g} gCO₂e/kWh"
                "<extra></extra>"
            ),
        ),
        row=2,
        col=1,
    )
    fig.add_trace(
        go.Scatter(
            x=[selected_mg],
            y=[strip_top],
            mode="markers",
            name="Selected grid",
            marker=dict(
                color=colors["accent"],
                size=9,
                line=dict(width=1.5, color=colors["marker_line"]),
            ),
            cliponaxis=False,
            customdata=[[intensity, grid_rank(country)]],
            hovertemplate=(
                f"<b>{escape(country)}</b><br>%{{customdata[0]:.4g}} gCO₂e/kWh"
                "<br>%{customdata[1]} of "
                f"{len(GRID)} from cleanest<extra></extra>"
            ),
        ),
        row=2,
        col=1,
    )
    if np.isfinite(selected_mg) and selected_mg >= 0:
        fig.add_vline(
            x=selected_mg,
            line_width=1.1,
            line_dash="dot",
            line_color=colors["accent"],
            row=2,
            col=1,
        )
    fig.update_layout(
        template=PLOTLY_TEMPLATE,
        height=430,
        margin=dict(l=10, r=20, t=10, b=46),
        showlegend=False,
        bargap=0.34,
    )
    fig.update_xaxes(title="mgCO₂e per request")
    fig.update_yaxes(title="")
    polish_figure(
        fig,
        height=430,
        margin=dict(l=8, r=18, t=10, b=46),
        legend=False,
        dark=dark,
    )
    fig.update_xaxes(showticklabels=False, title_text="", row=1, col=1)
    fig.update_xaxes(
        title_text="mgCO₂e per request",
        showgrid=False,
        range=[0, x_max],
        row=2,
        col=1,
    )
    fig.update_yaxes(
        showticklabels=False,
        showgrid=False,
        title_text="",
        range=[0, peak * 1.36],
        row=2,
        col=1,
    )
    strip_domain_top = float(fig.layout.yaxis2.domain[1])
    fig.add_annotation(
        text=(
            "<b>Where does your grid rank?</b><br>"
            f"{escape(country)} is {rank_phrase}"
        ),
        x=0,
        y=strip_domain_top + 0.012,
        xref="paper",
        yref="paper",
        xanchor="left",
        yanchor="bottom",
        showarrow=False,
        align="left",
        font=dict(family=PLOTLY_FONT, size=10.5, color=colors["text"]),
    )
    return fig


def evidence_figure(
    task_id: str, country: str = DEFAULT_COUNTRY, dark: bool = False
) -> go.Figure:
    colors = chart_colors(dark)
    evidence = EVIDENCE.loc[EVIDENCE["task"].eq(task_id)].sort_values(
        "energy_wh_harmonized"
    )
    intensity = grid_intensity(country)
    fig = go.Figure()
    groups = [
        (
            "Outside reference set",
            evidence["in_reference_set"].eq(False),
            colors["violet"],
            "circle",
            8,
        ),
        (
            "Reference set",
            evidence["in_reference_set"].eq(True),
            colors["amber"],
            "diamond",
            13,
        ),
    ]
    for label, mask, color, symbol, size in groups:
        subset = evidence.loc[mask]
        if subset.empty:
            continue
        fig.add_trace(
            go.Scatter(
                x=subset["energy_wh_harmonized"],
                y=subset["model"].fillna("Model not reported"),
                mode="markers",
                name=label,
                marker=dict(
                    color=color,
                    size=size,
                    symbol=symbol,
                    opacity=0.9,
                    line=dict(width=1, color=colors["marker_line"]),
                ),
                customdata=np.column_stack(
                    [
                        subset["estimate_id"],
                        subset["short_name"].fillna("Unknown source"),
                        subset["method"].map(pretty_method),
                        subset["functional_unit"].fillna("Not reported"),
                        subset["harmonization_factor"],
                        subset["energy_wh_harmonized"] * intensity,
                    ]
                ),
                hovertemplate=(
                    "<b>%{y}</b><br>%{x:.4g} Wh (harmonized)"
                    f"<br>On {country}'s grid: %{{customdata[5]:.4g}} mgCO₂e"
                    "<br>ID: %{customdata[0]}"
                    "<br>Source: %{customdata[1]}"
                    "<br>Method: %{customdata[2]}"
                    "<br>Unit: %{customdata[3]}"
                    "<br>Harmonization factor: %{customdata[4]:.3g}<extra></extra>"
                ),
            )
        )
    fig.update_layout(
        template=PLOTLY_TEMPLATE,
        height=465,
        margin=dict(l=10, r=20, t=62, b=58),
        legend=dict(orientation="h", y=-0.18, x=0),
    )
    fig.update_xaxes(title="Wh per functional unit", type="log")
    fig.update_yaxes(title="")
    polish_figure(
        fig,
        height=485,
        margin=dict(l=8, r=18, t=62, b=70),
        dark=dark,
    )
    if not evidence.empty:
        x_low = float(evidence["energy_wh_harmonized"].min())
        x_high = float(evidence["energy_wh_harmonized"].max())
        add_carbon_axis(fig, country, x_low, x_high, dark=dark)
    return fig


def boundary_figure(dark: bool = False) -> go.Figure:
    colors = chart_colors(dark)
    components = [
        "Accelerator",
        "Host",
        "Facility overhead",
        "Idle capacity",
        "Embodied hardware",
    ]
    fig = go.Figure()
    for coverage, color in [
        ("Covered or approximated", colors["green"]),
        ("Not counted or unknown", colors["amber"]),
    ]:
        subset = (
            BOUNDARY_SUMMARY.loc[BOUNDARY_SUMMARY["coverage"].eq(coverage)]
            .set_index("component")
            .reindex(components)
            .reset_index()
            .dropna(subset=["share"])
        )
        fig.add_trace(
            go.Bar(
                y=subset["component"],
                x=subset["share"],
                orientation="h",
                name=coverage,
                marker_color=color,
                customdata=subset["count"],
                hovertemplate=(
                    "%{y}<br>%{x:.1f}% of estimates"
                    "<br>%{customdata} rows<extra></extra>"
                ),
            )
        )
    fig.update_layout(barmode="stack", bargap=0.36)
    fig.update_xaxes(title="Share of estimates (%)", range=[0, 100])
    fig.update_yaxes(
        title="",
        categoryorder="array",
        categoryarray=components[::-1],
    )
    polish_figure(
        fig,
        height=430,
        margin=dict(l=8, r=18, t=14, b=64),
        dark=dark,
    )
    return fig


def coverage_figure(dark: bool = False) -> go.Figure:
    colors = chart_colors(dark)
    fig = make_subplots(
        rows=1,
        cols=2,
        subplot_titles=("Estimates by source", "Estimates by method"),
        horizontal_spacing=0.22,
    )
    source_peak = SOURCE_COUNTS["n"].max()
    method_labels = METHOD_COUNTS["method"].map(pretty_method)
    method_peak = METHOD_COUNTS["n"].max()
    fig.add_trace(
        go.Bar(
            x=SOURCE_COUNTS["n"],
            y=SOURCE_COUNTS["short_name"],
            orientation="h",
            marker_color=[
                colors["accent"] if value == source_peak else colors["bar_muted"]
                for value in SOURCE_COUNTS["n"]
            ],
            hovertemplate="%{y}: %{x} estimates<extra></extra>",
        ),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Bar(
            x=METHOD_COUNTS["n"],
            y=method_labels,
            orientation="h",
            marker_color=[
                colors["accent"] if value == method_peak else colors["bar_muted"]
                for value in METHOD_COUNTS["n"]
            ],
            hovertemplate="%{y}: %{x} estimates<extra></extra>",
        ),
        row=1,
        col=2,
    )
    top_source = SOURCE_COUNTS.iloc[-1]
    top_method = METHOD_COUNTS.iloc[-1]
    fig.update_xaxes(
        title_text="Number of harmonized estimates",
        range=[0, source_peak * 1.32],
        row=1,
        col=1,
    )
    fig.update_xaxes(
        title_text="Number of harmonized estimates",
        range=[0, method_peak * 1.38],
        row=1,
        col=2,
    )
    fig.update_layout(
        template=PLOTLY_TEMPLATE,
        height=410,
        margin=dict(l=10, r=20, t=58, b=40),
        showlegend=False,
        bargap=0.36,
    )
    polish_figure(
        fig,
        height=420,
        margin=dict(l=8, r=18, t=30, b=44),
        legend=False,
        dark=dark,
    )
    fig.update_annotations(
        font=dict(family=PLOTLY_FONT, size=11.5, color=colors["text"])
    )
    # Annotate the key point directly on the chart (one accent, no legend).
    fig.add_annotation(
        x=top_source["n"],
        y=top_source["short_name"],
        text=f"{TOP_SOURCE_SHARE:.0f}% of rows",
        xref="x",
        yref="y",
        xanchor="left",
        xshift=6,
        showarrow=False,
        font=dict(family=PLOTLY_FONT, size=10.5, color=colors["accent_ink"]),
    )
    fig.add_annotation(
        x=top_method["n"],
        y=str(pretty_method(top_method["method"])),
        text=f"{top_method['n'] / METHOD_COUNTS['n'].sum() * 100:.0f}% of rows",
        xref="x2",
        yref="y2",
        xanchor="left",
        xshift=6,
        showarrow=False,
        font=dict(family=PLOTLY_FONT, size=10.5, color=colors["accent_ink"]),
    )
    return fig


# ---------------------------------------------------------------------------
# Tables and downloads
# ---------------------------------------------------------------------------
def evidence_table(task_id: str, country: str = DEFAULT_COUNTRY) -> pd.DataFrame:
    frame = EVIDENCE.loc[EVIDENCE["task"].eq(task_id)].copy()
    frame["method"] = frame["method"].map(pretty_method)
    frame["in_reference_set"] = np.where(frame["in_reference_set"], "Yes", "No")
    intensity = grid_intensity(country)
    frame["carbon_mg"] = (frame["energy_wh_harmonized"] * intensity).round(4)
    columns = [
        "estimate_id",
        "short_name",
        "model",
        "method",
        "energy_wh",
        "harmonization_factor",
        "energy_wh_harmonized",
        "carbon_mg",
        "in_reference_set",
        "functional_unit",
    ]
    display_columns = {
        "estimate_id": "ID",
        "short_name": "Source",
        "model": "Model or system",
        "method": "Method",
        "energy_wh": "Reported Wh",
        "harmonization_factor": "Factor",
        "energy_wh_harmonized": "Harmonized Wh",
        "carbon_mg": f"CO₂e mg ({country})",
        "in_reference_set": "Reference set",
        "functional_unit": "Functional unit",
    }
    return (
        frame[columns]
        .rename(columns=display_columns)
        .sort_values("Harmonized Wh")
    )


def evidence_csv(task_id: str, country: str = DEFAULT_COUNTRY) -> bytes:
    return evidence_table(task_id, country).to_csv(index=False).encode("utf-8-sig")


def task_comparison_sentence(task_id: str, energy_wh: float) -> str:
    """Plain-language comparison of the selected task with a short chat answer."""
    if task_id == "chat_short":
        return "the baseline every other task is compared with"
    short_chat = float(
        DEFAULTS.loc[DEFAULTS["task_id"].eq("chat_short"), "central_wh"].iloc[0]
    )
    ratio = energy_wh / short_chat
    if ratio >= 1:
        return f"{fmt_num(ratio)}× the energy of a short chat answer"
    return f"about 1/{fmt_num(1 / ratio)} the energy of a short chat answer"


# ---------------------------------------------------------------------------
# Scenario values, share links and query-string state
# ---------------------------------------------------------------------------
def scenario_metrics(
    task_id: str,
    country: str,
    requests_per_day: int,
    population_millions: int,
) -> dict:
    """Single source of truth for every number shown on the page and in the PDF."""
    selected = DEFAULTS.loc[DEFAULTS["task_id"].eq(task_id)].iloc[0]
    selected_grid = GRID.loc[GRID["region"].eq(country)].iloc[0]
    intensity = float(selected_grid["carbon_intensity_gco2e_per_kwh"])
    energy_wh = float(selected["central_wh"])
    request_mg = energy_wh * intensity
    personal_wh = energy_wh * requests_per_day
    personal_g = personal_wh / 1000 * intensity
    population_mw = personal_wh * population_millions / 24
    annual_twh = personal_wh * population_millions * 0.000365
    return {
        "selected": selected,
        "selected_grid": selected_grid,
        "intensity": intensity,
        "year": int(selected_grid["year"]),
        "rank": grid_rank(country),
        "energy_wh": energy_wh,
        "request_mg": request_mg,
        "personal_wh": personal_wh,
        "personal_g": personal_g,
        "population_mw": population_mw,
        "annual_twh": annual_twh,
    }


def _origin_from_request(request) -> str:
    """Base URL (protocol + host + app path) of a Bokeh/Panel request, if present."""
    if request is None:
        return ""
    base = ""
    try:
        headers = request.headers or {}
        host = headers.get("Host") or headers.get("host")
        if host:
            proto = (
                headers.get("X-Forwarded-Proto")
                or headers.get("x-forwarded-proto")
                or getattr(request, "protocol", "")
                or "http"
            )
            proto = str(proto).rstrip(":").strip() or "http"
            base = f"{proto}://{host}".rstrip("/")
    except Exception:
        base = ""
    if not base:
        try:
            proto = str(getattr(request, "protocol", "") or "http").rstrip(":") or "http"
            host = getattr(request, "host", "") or ""
            if host:
                base = f"{proto}://{host}".rstrip("/")
        except Exception:
            base = ""
    if not base:
        return ""
    # Keep the app path so the link also works when Panel serves the page
    # under a named route (``panel serve ...`` -> /tokwatt_panel_dashboard).
    try:
        uri = str(getattr(request, "uri", "") or "")
        path = urlsplit(uri).path.strip("/")
    except Exception:
        path = ""
    return f"{base}/{path}" if path else base


def _request_origin() -> str:
    """Best-effort origin of the running dashboard, used for QR links."""
    try:
        context = pn.state.curdoc.session_context if pn.state.curdoc else None
        if context is not None:
            origin = _origin_from_request(context.request)
            if origin:
                return origin
    except Exception:
        pass
    try:
        headers = pn.state.headers or {}
        host = headers.get("Host") or headers.get("host")
        if host:
            proto = (
                headers.get("X-Forwarded-Proto")
                or headers.get("x-forwarded-proto")
                or "http"
            )
            return f"{str(proto).rstrip(':')}://{host}".rstrip("/")
    except Exception:
        pass
    try:
        loc = pn.state.location
        if loc is not None and getattr(loc, "hostname", ""):
            proto = getattr(loc, "protocol", "http:") or "http:"
            port = getattr(loc, "port", "") or ""
            host = loc.hostname
            if port and port not in ("80", "443"):
                host = f"{host}:{port}"
            path = str(getattr(loc, "pathname", "") or "").strip("/")
            suffix = f"/{path}" if path else ""
            return f"{proto}//{host}{suffix}".rstrip("/")
    except Exception:
        pass
    return "http://localhost:5006"


def scenario_share_url(
    task_id: str,
    country: str,
    requests_per_day: int,
    population_millions: int,
    origin: str | None = None,
) -> str:
    """Shareable dashboard URL that restores the selected filters via query params."""
    base = (origin or _request_origin()).rstrip("/")
    query = urlencode(
        {
            "task": str(task_id),
            "country": str(country),
            "requests": int(requests_per_day),
            "population": int(population_millions),
        }
    )
    # Root deployments need the "/" (Panel's launcher serves the template at
    # "/"); named Panel routes (panel serve -> /tokwatt_panel_dashboard) must
    # not get a trailing slash, or their relative static assets resolve wrongly.
    sep = "" if urlsplit(base).path.strip("/") else "/"
    return f"{base}{sep}?{query}"


def report_filename(task_id: str, country: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", country.lower()).strip("_") or "grid"
    return f"tokwatt_{slug}_{task_id}_report.pdf"


def _initial_int(params: dict[str, str], key: str, default: int, low: int, high: int) -> int:
    try:
        return max(low, min(high, int(round(float(params.get(key, default))))))
    except (TypeError, ValueError):
        return default


# Theme toggle script: flips the CSS variables on the client immediately while
# the server-side Toggle drives the Plotly palette re-render. Defined once at
# module level and attached to every session's header button.
_THEME_TOGGLE_JS = """
(function () {
  const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
  if (window.tokwattSetTheme) { window.tokwattSetTheme(next); return; }
  document.documentElement.setAttribute("data-theme", next);
  document.documentElement.style.colorScheme = next;
  try {
    document.cookie = "tokwatt-theme=" + next + "; path=/; max-age=31536000; SameSite=Lax";
  } catch (err) {}
})();
"""


# ---------------------------------------------------------------------------
# Layout helpers
# ---------------------------------------------------------------------------
def _split_value(value: str) -> tuple[str, str]:
    """Split a formatted value into the number and its trailing unit."""
    if " " in value:
        main, unit = value.rsplit(" ", 1)
        return main, unit
    return value, ""


def kpi_card_html(
    label: str,
    value: str,
    detail: str,
    icon_name: str,
    highlight: bool = False,
) -> str:
    """One KPI card. Baseline cards stay neutral; the takeaway card uses the accent."""
    main, unit = _split_value(value)
    unit_html = (
        f'<span class="kpi-unit">{escape(unit)}</span>' if unit else ""
    )
    cls = "kpi-card kpi-highlight" if highlight else "kpi-card"
    return f"""
    <article class="{cls}">
      <div class="kpi-top">
        <span class="kpi-icon">{icon_svg(icon_name, 17)}</span>
        <span class="kpi-label">{escape(label)}</span>
      </div>
      <div class="kpi-value">{escape(main)}{unit_html}</div>
      <div class="kpi-detail">{escape(detail)}</div>
    </article>
    """


def kpi_items(
    task_id: str,
    country: str,
    requests_per_day: int,
    population_millions: int,
    energy_wh: float,
    request_mg: float,
    personal_wh: float,
    personal_g: float,
    population_mw: float,
    annual_twh: float,
    selected: pd.Series,
    selected_grid: pd.Series,
) -> list[tuple[str, str, str, str, bool]]:
    """The five KPI cards as (label, value, detail, icon, highlight) tuples.

    Shared by the live dashboard and the PDF report so both always agree.
    """
    intensity = selected_grid["carbon_intensity_gco2e_per_kwh"]
    year = int(selected_grid["year"])
    low_mg = selected["low_wh"] * intensity
    high_mg = selected["high_wh"] * intensity
    annual_tonnes = annual_twh * intensity * 1000
    n_sources = int(selected["n_sources"])
    source_word = "source" if n_sources == 1 else "sources"
    return [
        (
            "Reference energy",
            fmt_energy(energy_wh),
            f"{TASK_LABELS[task_id]} · {led_equivalent(energy_wh)}",
            "bolt",
            False,
        ),
        (
            "Reported range",
            f"{fmt_num(selected['low_wh'])}–{fmt_num(selected['high_wh'])} Wh",
            f"{n_sources} {source_word} · on {country}: {fmt_carbon_range(low_mg, high_mg)}",
            "range",
            False,
        ),
        (
            "Grid footprint",
            fmt_carbon(request_mg),
            f"{country} · {fmt_num(intensity)} gCO₂e/kWh · grid year {year}",
            "leaf",
            True,
        ),
        (
            "Personal daily use",
            f"{fmt_energy(personal_wh)}/day",
            f"{requests_per_day:,} requests/person/day · {fmt_carbon(personal_g)}/day",
            "user",
            False,
        ),
        (
            "Population scale",
            fmt_power(population_mw),
            f"{population_millions:,}M people · {fmt_num(annual_twh)} TWh/year · {fmt_carbon_mass(annual_tonnes)} CO₂e/year",
            "globe",
            False,
        ),
    ]


def kpi_strip(
    task_id: str,
    country: str,
    requests_per_day: int,
    population_millions: int,
    energy_wh: float,
    request_mg: float,
    personal_wh: float,
    personal_g: float,
    population_mw: float,
    annual_twh: float,
    selected: pd.Series,
    selected_grid: pd.Series,
) -> pn.pane.HTML:
    cards = "".join(
        kpi_card_html(label, value, detail, icon_name, highlight)
        for label, value, detail, icon_name, highlight in kpi_items(
            task_id,
            country,
            requests_per_day,
            population_millions,
            energy_wh,
            request_mg,
            personal_wh,
            personal_g,
            population_mw,
            annual_twh,
            selected,
            selected_grid,
        )
    )
    return pn.pane.HTML(
        f'<div class="kpi-grid">{cards}</div>',
        sizing_mode="stretch_width",
    )


def section_head(
    eyebrow: str,
    title: str,
    subtitle: str,
    anchor: str,
    meta: str = "",
) -> pn.pane.HTML:
    meta_html = (
        f'<span class="section-meta">{escape(meta)}</span>' if meta else ""
    )
    return pn.pane.HTML(
        f"""
        <div class="section-head" id="{anchor}">
          <div>
            <div class="section-eyebrow">{escape(eyebrow)}</div>
            <h2>{escape(title)}</h2>
            <p>{escape(subtitle)}</p>
          </div>
          {meta_html}
        </div>
        """,
        sizing_mode="stretch_width",
    )


def chart_card(
    figure: go.Figure,
    title: str,
    subtitle: str,
    icon_name: str,
    accent: str,
    chip: str = "",
    anchor: str = "",
) -> pn.Column:
    chip_html = (
        f'<span class="chart-chip">{escape(chip)}</span>' if chip else ""
    )
    anchor_html = f'<span class="anchor" id="{anchor}"></span>' if anchor else ""
    header = f"""
    <div class="chart-head">
      <div class="chart-title-wrap">
        <span class="chart-icon" style="background:{accent}14;color:{accent}">
          {icon_svg(icon_name, 17)}
        </span>
        <div>
          <h3>{escape(title)}</h3>
          <p>{escape(subtitle)}</p>
        </div>
      </div>
      {chip_html}
    </div>
    {anchor_html}
    """
    return pn.Column(
        pn.pane.HTML(header, sizing_mode="stretch_width"),
        pn.pane.Plotly(
            figure, config=PLOTLY_CONFIG, sizing_mode="stretch_width"
        ),
        css_classes=["tok-card", "tok-chart-card"],
        sizing_mode="stretch_width",
    )


def story_beats(task_id: str, country: str) -> list[tuple[str, str, str]]:
    """Three-beat narrative (HTML markup) reused by the page and the PDF report."""
    rank = grid_rank(country)
    single_source = int(DEFAULTS["n_sources"].eq(1).sum())
    n_sources = int(DEFAULTS.loc[DEFAULTS["task_id"].eq(task_id), "n_sources"].iloc[0])
    source_word = "source" if n_sources == 1 else "sources"

    context = (
        f"This scenario measures <em>{escape(TASK_LABELS[task_id])}</em> on "
        f"<b>{escape(country)}</b>&rsquo;s grid. The task fixes how much electricity one "
        "request needs; the grid fixes how much CO₂e each kilowatt-hour carries. "
        f"{escape(country)} ranks <b>{rank} of {len(GRID)}</b> from cleanest, so the same "
        "task can be cleaner or dirtier depending only on where it runs."
    )
    conflict = (
        f"The evidence behind this task comes from {n_sources} {source_word}, and across "
        f"the database <b>{single_source} of {len(DEFAULTS)}</b> task references rest on a "
        f"single source while <b>{escape(TOP_SOURCE_NAME)}</b> supplies "
        f"<b>{TOP_SOURCE_SHARE:.0f}%</b> of usable estimates. Task references also span six "
        "orders of magnitude, from a few milliwatt-hours to hundreds of watt-hours — row "
        "counts are not independent replication."
    )
    resolution = (
        "Treat the headline as a bounded estimate, not a precise measurement. Use the task "
        "ladder to compare task sizes, the grid chart to see how location shifts the carbon, "
        "and quote the reported range and source count with any number you reuse."
    )
    return [
        ("01 · Context", "What we are measuring", context),
        ("02 · Conflict", "Why one number is not enough", conflict),
        ("03 · Resolution", "What the scenario means", resolution),
    ]


def story_card(task_id: str, country: str) -> pn.pane.HTML:
    """Three-beat narrative (context, conflict, resolution) for the scenario."""
    beats_html = "".join(
        f"""
            <article class="story-beat">
              <span class="story-kicker">{escape(kicker)}</span>
              <h4>{escape(heading)}</h4>
              <p>{body}</p>
            </article>
        """
        for kicker, heading, body in story_beats(task_id, country)
    )
    return pn.pane.HTML(
        f"""
        <div class="tok-card tok-story">
          <div class="chart-head">
            <div class="chart-title-wrap">
              <span class="chart-icon" style="background:{ACCENT}14;color:{ACCENT}">
                {icon_svg("spark", 17)}
              </span>
              <div>
                <h3>What the evidence says</h3>
                <p>The live scenario in three beats: context, conflict, resolution</p>
              </div>
            </div>
            <span class="chart-chip">auto narrative</span>
          </div>
          <div class="story-grid">{beats_html}</div>
        </div>
        """,
        sizing_mode="stretch_width",
    )


def boundary_card() -> pn.pane.HTML:
    return pn.pane.HTML(
        f"""
        <div class="tok-card tok-boundary">
          <div class="chart-head">
            <div class="chart-title-wrap">
              <span class="chart-icon" style="background:{GREEN}14;color:{GREEN}">
                {icon_svg("shield", 17)}
              </span>
              <div>
                <h3>Interpretation guardrails</h3>
                <p>What the harmonized numbers include — and what they leave out</p>
              </div>
            </div>
            <span class="chart-chip">boundary guide</span>
          </div>
          <div class="boundary-grid">
            <div class="boundary-col included">
              <span class="boundary-label">Included</span>
              <div class="boundary-chips">
                <span>Active accelerator</span>
                <span>Host hardware</span>
                <span>Facility overhead</span>
              </div>
            </div>
            <div class="boundary-col excluded">
              <span class="boundary-label">Excluded</span>
              <div class="boundary-chips">
                <span>Idle capacity</span>
                <span>Embodied hardware</span>
              </div>
            </div>
          </div>
          <p class="boundary-note">
            TokWatt harmonizes to a <b>server + facility overhead</b> boundary.
            Carbon figures are illustrative operational-electricity scenarios;
            they do not identify where a named provider served a request, and
            they are not a full life-cycle footprint.
          </p>
        </div>
        """,
        sizing_mode="stretch_width",
    )


def evidence_card(frame: pd.DataFrame, task_id: str, country: str) -> pn.Column:
    table = pn.widgets.Tabulator(
        frame,
        pagination="local",
        page_size=7,
        disabled=True,
        show_index=False,
        sizing_mode="stretch_width",
        height=330,
        layout="fit_data_stretch",
        theme="modern",
        row_height=32,
        text_align={
            "Reported Wh": "right",
            "Factor": "right",
            "Harmonized Wh": "right",
            f"CO₂e mg ({country})": "right",
        },
        css_classes=["tok-table"],
    )
    downloads = pn.Row(
        pn.Spacer(sizing_mode="stretch_width"),
        pn.widgets.FileDownload(
            callback=lambda: io.BytesIO(evidence_csv(task_id, country)),
            filename="tokwatt_evidence.csv",
            label="Evidence CSV",
            auto=True,
            width=142,
            stylesheets=[EXPORT_BUTTON_CSS],
        ),
        pn.widgets.FileDownload(
            file=io.BytesIO(DEFAULTS.to_csv(index=False).encode("utf-8-sig")),
            filename="tokwatt_task_defaults.csv",
            label="Task defaults CSV",
            auto=True,
            width=158,
            stylesheets=[EXPORT_BUTTON_CSS],
        ),
        sizing_mode="stretch_width",
        css_classes=["tok-toolbar"],
    )
    row_count = len(frame)
    row_chip = f"{row_count} row" + ("" if row_count == 1 else "s")
    header = f"""
    <div class="chart-head">
      <div class="chart-title-wrap">
        <span class="chart-icon" style="background:{BLUE}14;color:{BLUE}">
          {icon_svg("table", 17)}
        </span>
        <div>
          <h3>Selected-task evidence</h3>
          <p>Harmonized rows behind the current task · source, method, factor and {escape(country)} grid carbon</p>
        </div>
      </div>
      <span class="chart-chip">{row_chip}</span>
    </div>
    """
    return pn.Column(
        pn.pane.HTML(header, sizing_mode="stretch_width"),
        downloads,
        table,
        css_classes=["tok-card", "tok-table-card"],
        sizing_mode="stretch_width",
    )


def headline_copy(
    task_id: str,
    country: str,
    energy_wh: float,
    request_mg: float,
) -> tuple[str, str]:
    """Plain-text headline (message + tail), shared by the page and the PDF report."""
    intensity = grid_intensity(country)
    median_intensity = float(GRID["carbon_intensity_gco2e_per_kwh"].median())
    if not np.isfinite(intensity) or intensity <= 0:
        grid_sentence = f"{country}’s grid is zero-carbon"
    else:
        delta = (intensity - median_intensity) / median_intensity * 100
        if abs(delta) < 1:
            grid_sentence = "the grid is in line with the global median"
        elif delta > 0:
            grid_sentence = f"the grid is {fmt_num(abs(delta))}% above the global median"
        else:
            grid_sentence = f"the grid is {fmt_num(abs(delta))}% below the global median"
    task_sentence = task_comparison_sentence(task_id, energy_wh)
    main = (
        f"{TASK_LABELS[task_id]} on {country}’s grid: "
        f"{fmt_carbon(request_mg)} per request"
    )
    return main, f"{grid_sentence}; {task_sentence}."


def headline_banner(
    task_id: str,
    country: str,
    energy_wh: float,
    request_mg: float,
) -> pn.pane.HTML:
    """Live one-sentence message title for the current scenario."""
    main, tail = headline_copy(task_id, country, energy_wh, request_mg)
    prefix = f"{TASK_LABELS[task_id]} on {country}’s grid: "
    return pn.pane.HTML(
        f"""
        <section class="headline-banner" aria-live="polite">
          <span class="headline-eyebrow"><span class="dot"></span>Live headline</span>
          <h2>{escape(prefix)}<span class="headline-value">{escape(fmt_carbon(request_mg))}</span> <span class="headline-unit">per request</span></h2>
          <p class="headline-tail">{escape(tail)}</p>
        </section>
        """,
        sizing_mode="stretch_width",
    )


# ---------------------------------------------------------------------------
# QR codes and the country PDF report
# ---------------------------------------------------------------------------
PDF_W, PDF_H = 8.27, 11.69
PDF_FONT = "DejaVu Sans"
PDF_INK = "#0B1324"
PDF_TEXT = "#0F172A"
PDF_BODY = "#475569"
PDF_MUTED = "#64748B"
PDF_FAINT = "#94A3B8"
PDF_LINE = "#E2E8F0"
PDF_SOFT = "#F8FAFC"
PDF_TEAL = "#0EA5A4"
PDF_TEAL_DARK = "#0F766E"
PDF_TEAL_SOFT = "#F0FDFA"
PDF_TEAL_BORDER = "#99F6E4"
PDF_VIOLET = "#7C3AED"
PDF_AMBER = "#F59E0B"
PDF_GREEN = "#10B981"
PDF_PURPLE = "#8B5CF6"
PDF_BAR_MUTED = "#CBD5E1"


def _qr_image(url: str, box_size: int = 10):
    qr = qrcode.QRCode(
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=box_size,
        border=2,
    )
    qr.add_data(url)
    qr.make(fit=True)
    image = qr.make_image(fill_color="#0B1324", back_color="#FFFFFF")
    if hasattr(image, "get_image"):
        image = image.get_image()
    return image.convert("RGB")


@lru_cache(maxsize=64)
def qr_png_bytes(url: str) -> bytes:
    buffer = io.BytesIO()
    _qr_image(url, box_size=8).save(buffer, format="PNG")
    return buffer.getvalue()


def qr_data_uri(url: str) -> str:
    return (
        "data:image/png;base64,"
        + base64.b64encode(qr_png_bytes(url)).decode("ascii")
    )


def _plain(text: str) -> str:
    cleaned = re.sub(r"<[^>]+>", "", str(text))
    return re.sub(r"\s+", " ", unescape(cleaned)).strip()


def _pdf_wrap(
    text: str, width_in: float, fontsize: float, factor: float = 0.52
) -> list[str]:
    chars = max(8, int(width_in * 72 / (fontsize * factor)))
    lines: list[str] = []
    for paragraph in str(text).split("\n"):
        lines.extend(
            textwrap.wrap(
                paragraph,
                width=chars,
                break_long_words=False,
                break_on_hyphens=False,
            )
            or [""]
        )
    return lines


def _pdf_text_block(
    ax,
    x: float,
    y_top: float,
    width_in: float,
    text: str,
    fontsize: float,
    color: str,
    weight: str = "normal",
    line_height: float = 1.4,
    max_lines: int | None = None,
) -> float:
    lines = _pdf_wrap(text, width_in, fontsize)
    if max_lines is not None:
        lines = lines[:max_lines]
    step = fontsize * line_height / 72.0
    y = y_top
    for line in lines:
        ax.text(
            x,
            y,
            line,
            fontsize=fontsize,
            color=color,
            fontweight=weight,
            va="top",
            family=PDF_FONT,
        )
        y -= step
    return y


def _pdf_card(
    ax,
    x: float,
    y: float,
    w: float,
    h: float,
    facecolor: str = "#FFFFFF",
    edgecolor: str = PDF_LINE,
    linewidth: float = 0.8,
    radius: float = 0.09,
) -> None:
    ax.add_patch(
        FancyBboxPatch(
            (x, y),
            w,
            h,
            boxstyle=f"round,pad=0,rounding_size={radius}",
            facecolor=facecolor,
            edgecolor=edgecolor,
            linewidth=linewidth,
            zorder=1,
        )
    )


def _pdf_canvas(fig):
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, PDF_W)
    ax.set_ylim(0, PDF_H)
    ax.axis("off")
    return ax


def _pdf_axes(fig, left: float, bottom: float, width: float, height: float):
    return fig.add_axes(
        [left / PDF_W, bottom / PDF_H, width / PDF_W, height / PDF_H]
    )


def _pdf_footer(ax, page_no: int, total_pages: int, note: str) -> None:
    ax.plot([0.55, PDF_W - 0.55], [0.76, 0.76], color=PDF_LINE, linewidth=0.7)
    ax.text(
        0.55,
        0.56,
        note,
        fontsize=6.2,
        color=PDF_MUTED,
        va="center",
        family=PDF_FONT,
    )
    ax.text(
        PDF_W - 0.55,
        0.56,
        f"Page {page_no} of {total_pages}",
        fontsize=6.2,
        color=PDF_MUTED,
        va="center",
        ha="right",
        family=PDF_FONT,
    )


def _pdf_section_page(
    country: str,
    task_id: str,
    page_no: int,
    total_pages: int,
    eyebrow: str,
    title: str,
    subtitle: str,
    note: str,
):
    fig = Figure(figsize=(PDF_W, PDF_H), dpi=150)
    fig.patch.set_facecolor("#FFFFFF")
    ax = _pdf_canvas(fig)
    ax.add_patch(
        Rectangle(
            (0, PDF_H - 0.34),
            PDF_W,
            0.34,
            facecolor=PDF_INK,
            edgecolor="none",
        )
    )
    ax.add_patch(
        Rectangle(
            (0, PDF_H - 0.375),
            1.9,
            0.035,
            facecolor="#14B8A6",
            edgecolor="none",
        )
    )
    ax.add_patch(
        Rectangle(
            (1.9, PDF_H - 0.375),
            1.0,
            0.035,
            facecolor="#3B82F6",
            edgecolor="none",
        )
    )
    ax.text(
        0.55,
        PDF_H - 0.17,
        "TokWatt · Inference Energy Intelligence",
        fontsize=7.2,
        color="#FFFFFF",
        fontweight="bold",
        va="center",
        family=PDF_FONT,
    )
    ax.text(
        PDF_W - 0.55,
        PDF_H - 0.17,
        f"{country} · {TASK_LABELS[task_id]}",
        fontsize=6.8,
        color="#C7D4E6",
        va="center",
        ha="right",
        family=PDF_FONT,
    )
    ax.text(
        0.55,
        PDF_H - 0.70,
        eyebrow.upper(),
        fontsize=7.0,
        color=PDF_TEAL_DARK,
        fontweight="bold",
        va="center",
        family=PDF_FONT,
    )
    title_fs = min(17.0, max(12.5, (PDF_W - 1.1) * 72 / (max(len(title), 1) * 0.64)))
    ax.text(
        0.55,
        PDF_H - 1.02,
        title,
        fontsize=title_fs,
        color=PDF_TEXT,
        fontweight="bold",
        va="center",
        family=PDF_FONT,
    )
    ax.text(
        0.55,
        PDF_H - 1.28,
        subtitle,
        fontsize=7.8,
        color=PDF_MUTED,
        va="center",
        family=PDF_FONT,
    )
    _pdf_footer(ax, page_no, total_pages, note)
    return fig, ax


def _pdf_chart_heading(ax, y: float, title: str, subtitle: str) -> None:
    ax.text(
        0.55,
        y,
        title,
        fontsize=10.4,
        color=PDF_TEXT,
        fontweight="bold",
        va="top",
        family=PDF_FONT,
    )
    ax.text(
        0.55,
        y - 0.21,
        subtitle,
        fontsize=6.8,
        color=PDF_MUTED,
        va="top",
        family=PDF_FONT,
    )


def _pdf_style_axes(ax, xgrid: bool = True) -> None:
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color("#CBD5E1")
    ax.spines["bottom"].set_linewidth(0.7)
    ax.tick_params(
        axis="x",
        which="major",
        labelsize=6.2,
        colors=PDF_MUTED,
        length=3,
        width=0.6,
        pad=2,
    )
    ax.tick_params(axis="y", which="major", labelsize=6.2, colors=PDF_TEXT, length=0, pad=3)
    if xgrid:
        ax.set_axisbelow(True)
        ax.grid(axis="x", color="#EEF2F7", linewidth=0.75)


def _pdf_add_carbon_top(ax, country: str, intensity: float, x_lo: float, x_hi: float) -> None:
    if not np.isfinite(intensity) or intensity <= 0:
        ax.text(
            0.5,
            1.035,
            f"{country} reports 0 gCO₂e/kWh — carbon values are zero on this grid",
            transform=ax.transAxes,
            ha="center",
            va="bottom",
            fontsize=6.6,
            color=PDF_FAINT,
            family=PDF_FONT,
        )
        return
    top = ax.twiny()
    top.set_xscale("log")
    top.set_xlim(x_lo, x_hi)
    c_lo, c_hi = x_lo * intensity, x_hi * intensity
    k0 = int(np.ceil(np.log10(c_lo)))
    k1 = int(np.floor(np.log10(c_hi)))
    ticks = [10.0**k for k in range(k0, k1 + 1)]
    if not ticks:
        ticks = [10.0 ** round(np.log10((c_lo + c_hi) / 2))]
    top.set_xticks([t / intensity for t in ticks])
    top.set_xticklabels([fmt_carbon_tick(t) for t in ticks], fontsize=6.0, color=PDF_VIOLET)
    top.xaxis.set_minor_locator(mticker.NullLocator())
    top.tick_params(axis="x", colors=PDF_VIOLET, length=3, width=0.6, pad=1.5)
    top.set_xlabel(
        f"mgCO₂e per request on {country}’s grid",
        fontsize=6.5,
        color=PDF_VIOLET,
        labelpad=4,
        family=PDF_FONT,
    )
    top.spines["top"].set_color("#DDD6FE")
    top.spines["top"].set_linewidth(0.7)
    for side in ("bottom", "left", "right"):
        top.spines[side].set_visible(False)
    top.yaxis.set_visible(False)


def _pdf_energy_ladder(
    fig, rect: tuple[float, float, float, float], task_id: str, country: str, metrics: dict
) -> None:
    ax = _pdf_axes(fig, *rect)
    intensity = metrics["intensity"]
    ladder = DEFAULTS.sort_values("central_wh").reset_index(drop=True)
    labels = [
        textwrap.fill(label, 26) if len(label) > 26 else label
        for label in ladder["label"]
    ]
    y_pos = np.arange(len(ladder))
    evidence = EVIDENCE.loc[EVIDENCE["task_id"].isin(ladder["task_id"])].copy()
    label_to_y = {row["label"]: idx for idx, row in ladder.iterrows()}
    ev_y = evidence["label"].map(label_to_y).to_numpy(dtype=float)
    rng = np.random.default_rng(7)
    ev_y = ev_y + rng.uniform(-0.22, 0.22, size=len(ev_y))
    ax.scatter(
        evidence["energy_wh_harmonized"],
        ev_y,
        s=6.5,
        color="#94A3B8",
        alpha=0.42,
        linewidths=0,
        zorder=2,
    )
    low_err = (ladder["central_wh"] - ladder["low_wh"]).to_numpy(dtype=float)
    high_err = (ladder["high_wh"] - ladder["central_wh"]).to_numpy(dtype=float)
    sel_i = int(ladder.index[ladder["task_id"].eq(task_id)][0])
    ref_mask = ladder["task_id"].ne(task_id).to_numpy()
    ax.errorbar(
        ladder.loc[ref_mask, "central_wh"],
        y_pos[ref_mask],
        xerr=[low_err[ref_mask], high_err[ref_mask]],
        fmt="o",
        ms=4.2,
        color="#94A3B8",
        ecolor="#CBD5E1",
        elinewidth=0.8,
        capsize=0,
        zorder=3,
        markeredgecolor="#FFFFFF",
        markeredgewidth=0.5,
    )
    ax.errorbar(
        [ladder.loc[sel_i, "central_wh"]],
        [sel_i],
        xerr=[[low_err[sel_i]], [high_err[sel_i]]],
        fmt="D",
        ms=7.0,
        color=PDF_TEAL,
        ecolor=PDF_TEAL,
        elinewidth=1.4,
        capsize=0,
        zorder=4,
        markeredgecolor="#FFFFFF",
        markeredgewidth=0.7,
    )
    ax.set_xscale("log")
    ax.set_yticks(y_pos)
    ax.set_yticklabels(labels, fontsize=6.0, color=PDF_TEXT)
    ax.set_ylim(-0.7, len(labels) - 0.3)
    x_vals = np.concatenate(
        [
            evidence["energy_wh_harmonized"].to_numpy(dtype=float),
            ladder["low_wh"].to_numpy(dtype=float),
            ladder["high_wh"].to_numpy(dtype=float),
        ]
    )
    x_vals = x_vals[np.isfinite(x_vals) & (x_vals > 0)]
    x_lo = 10 ** (np.floor(np.log10(x_vals.min())) - 0.08)
    x_hi = 10 ** (np.ceil(np.log10(x_vals.max())) + 0.08)
    ax.set_xlim(x_lo, x_hi)
    ax.xaxis.set_minor_locator(mticker.NullLocator())
    ax.set_xlabel(
        "Wh per functional unit (log scale)",
        fontsize=6.6,
        color=PDF_MUTED,
        labelpad=4,
        family=PDF_FONT,
    )
    _pdf_style_axes(ax, xgrid=True)
    for idx, tick in enumerate(ax.get_yticklabels()):
        if idx == sel_i:
            tick.set_color(PDF_TEAL_DARK)
            tick.set_fontweight("bold")
    _pdf_add_carbon_top(ax, country, intensity, x_lo, x_hi)
    handles = [
        Line2D(
            [],
            [],
            marker="o",
            linestyle="none",
            markersize=3.2,
            markerfacecolor="#94A3B8",
            markeredgewidth=0,
            alpha=0.55,
            label="Published estimates",
        ),
        Line2D(
            [],
            [],
            marker="o",
            linestyle="none",
            markersize=4.4,
            markerfacecolor="#94A3B8",
            markeredgecolor="#FFFFFF",
            markeredgewidth=0.5,
            label="Task reference",
        ),
        Line2D(
            [],
            [],
            marker="D",
            linestyle="none",
            markersize=5.6,
            markerfacecolor=PDF_TEAL,
            markeredgecolor="#FFFFFF",
            markeredgewidth=0.6,
            label="Selected task",
        ),
    ]
    ax.legend(
        handles=handles,
        loc="lower right",
        fontsize=5.9,
        frameon=True,
        facecolor="#FFFFFF",
        edgecolor=PDF_LINE,
        framealpha=0.95,
        handletextpad=0.35,
        borderpad=0.45,
        labelspacing=0.35,
    )


def _pdf_grid_context(
    fig, rect: tuple[float, float, float, float], task_id: str, country: str, metrics: dict
) -> None:
    left, bottom, width, height = rect
    strip_height = 0.66
    strip_bottom = bottom + 0.14
    strip_top = strip_bottom + strip_height
    bar_bottom = strip_top + 0.34
    bar_top = bottom + height
    ax = _pdf_axes(fig, left, bar_bottom, width, max(bar_top - bar_bottom, 1.0))
    selected = metrics["selected"]
    intensity = metrics["intensity"]
    carbon = GRID[["region", "year", "carbon_intensity_gco2e_per_kwh"]].copy()
    carbon["central"] = selected["central_wh"] * carbon["carbon_intensity_gco2e_per_kwh"]
    carbon["low"] = selected["low_wh"] * carbon["carbon_intensity_gco2e_per_kwh"]
    carbon["high"] = selected["high_wh"] * carbon["carbon_intensity_gco2e_per_kwh"]
    focus = (
        pd.concat(
            [
                carbon.nsmallest(6, "central"),
                carbon.nlargest(6, "central"),
                carbon.loc[carbon["region"].eq(country)],
            ]
        )
        .drop_duplicates("region")
        .sort_values("central")
        .reset_index(drop=True)
    )
    y_pos = np.arange(len(focus))
    bar_colors = [
        PDF_TEAL if region == country else PDF_BAR_MUTED for region in focus["region"]
    ]
    ax.barh(y_pos, focus["central"], color=bar_colors, height=0.62, zorder=2)
    ax.errorbar(
        focus["central"],
        y_pos,
        xerr=[focus["central"] - focus["low"], focus["high"] - focus["central"]],
        fmt="none",
        ecolor="#94A3B8",
        elinewidth=0.8,
        capsize=0,
        zorder=3,
    )
    ax.set_yticks(y_pos)
    ax.set_yticklabels(focus["region"], fontsize=6.0, color=PDF_TEXT)
    for idx, tick in enumerate(ax.get_yticklabels()):
        if focus.loc[idx, "region"] == country:
            tick.set_color(PDF_TEAL_DARK)
            tick.set_fontweight("bold")
    vmax = float(focus["central"].max())
    x_max = vmax * 1.24 if vmax > 0 else 1.0
    if not np.isfinite(intensity) or intensity <= 0 or vmax <= 0:
        ax.set_xlim(0, x_max)
        sel_y = int(focus.index[focus["region"].eq(country)][0])
        ax.text(
            0.02,
            sel_y,
            f"{country} reports 0 gCO₂e/kWh — carbon is zero on this grid",
            fontsize=6.2,
            color=PDF_TEAL_DARK,
            va="center",
            family=PDF_FONT,
        )
    else:
        ax.set_xlim(0, x_max)
        sel_row = focus.loc[focus["region"].eq(country)].iloc[0]
        sel_y = int(focus.index[focus["region"].eq(country)][0])
        ax.annotate(
            fmt_carbon(sel_row["central"]),
            (sel_row["high"], sel_y),
            xytext=(5, 0),
            textcoords="offset points",
            va="center",
            fontsize=6.4,
            color=PDF_TEAL_DARK,
            fontweight="bold",
            family=PDF_FONT,
        )
    ax.tick_params(axis="x", labelbottom=False)
    _pdf_style_axes(ax, xgrid=True)

    # Where does your grid rank? Histogram strip under the bars.
    strip_ax = _pdf_axes(fig, left, strip_bottom, width, strip_height)
    intensities = carbon["carbon_intensity_gco2e_per_kwh"].to_numpy(dtype=float)
    edges = np.linspace(
        float(intensities.min()), max(float(intensities.max()), 1.0), 41
    )
    counts, edges = np.histogram(intensities, bins=edges)
    centers = (edges[:-1] + edges[1:]) / 2.0
    widths = np.diff(edges)
    selected_bin = int(
        np.clip(np.searchsorted(edges, intensity, side="right") - 1, 0, len(counts) - 1)
    )
    bin_colors = [
        PDF_TEAL if index == selected_bin else PDF_BAR_MUTED
        for index in range(len(counts))
    ]
    strip_ax.bar(
        centers * float(selected["central_wh"]),
        counts.astype(float),
        width=widths * float(selected["central_wh"]) * 0.84,
        color=bin_colors,
        zorder=2,
    )
    peak = max(float(counts.max()), 1.0)
    selected_mg = intensity * float(selected["central_wh"])
    strip_ax.set_xlim(0, x_max)
    strip_ax.set_ylim(0, peak * 1.36)
    strip_ax.axvline(
        selected_mg,
        color=PDF_TEAL,
        linewidth=0.8,
        linestyle=(0, (1.0, 1.6)),
        zorder=4,
    )
    strip_ax.plot(
        [selected_mg],
        [float(counts[selected_bin]) + max(peak * 0.07, 0.35)],
        marker="o",
        markersize=4.6,
        color=PDF_TEAL,
        markeredgecolor="#FFFFFF",
        markeredgewidth=0.6,
        zorder=5,
        clip_on=False,
    )
    strip_ax.set_yticks([])
    strip_ax.set_xlabel(
        "mgCO₂e per request",
        fontsize=6.6,
        color=PDF_MUTED,
        labelpad=3,
        family=PDF_FONT,
    )
    _pdf_style_axes(strip_ax, xgrid=False)
    strip_ax.text(
        0,
        1.22,
        f"Where does your grid rank?  {country} is {grid_rank_phrase(country)}",
        transform=strip_ax.transAxes,
        fontsize=7.3,
        color=PDF_TEXT,
        fontweight="bold",
        va="bottom",
        family=PDF_FONT,
    )


def _pdf_evidence(
    fig, rect: tuple[float, float, float, float], task_id: str, country: str, metrics: dict
) -> None:
    ax = _pdf_axes(fig, *rect)
    intensity = metrics["intensity"]
    evidence = EVIDENCE.loc[EVIDENCE["task"].eq(task_id)].copy()
    evidence["source"] = evidence["short_name"].fillna("Unknown source")
    order = (
        evidence.groupby("source")["energy_wh_harmonized"]
        .median()
        .sort_values()
        .index.tolist()
    )
    labels = [
        textwrap.fill(label, 24) if len(label) > 24 else label for label in order
    ]
    y_base = np.arange(len(order))
    source_to_y = {source: idx for idx, source in enumerate(order)}
    reference = evidence["in_reference_set"].astype(bool).to_numpy()
    outside = ~reference
    y_points = np.zeros(len(evidence), dtype=float)
    for source, idx in source_to_y.items():
        mask = evidence["source"].eq(source).to_numpy()
        n = int(mask.sum())
        if n == 1:
            y_points[mask] = idx
        else:
            y_points[mask] = idx + np.linspace(-0.17, 0.17, n)
    x_vals_all = evidence["energy_wh_harmonized"].to_numpy(dtype=float)
    ax.scatter(
        x_vals_all[outside],
        y_points[outside],
        s=16,
        marker="o",
        color=PDF_PURPLE,
        edgecolors="#FFFFFF",
        linewidths=0.5,
        zorder=3,
        alpha=0.92,
    )
    ax.scatter(
        x_vals_all[reference],
        y_points[reference],
        s=24,
        marker="D",
        color=PDF_AMBER,
        edgecolors="#FFFFFF",
        linewidths=0.5,
        zorder=4,
        alpha=0.95,
    )
    ax.set_xscale("log")
    ax.set_yticks(y_base)
    ax.set_yticklabels(labels, fontsize=6.0, color=PDF_TEXT)
    if len(order) == 1:
        ax.set_ylim(-0.7, 0.7)
    else:
        ax.set_ylim(-0.6, len(order) - 0.4)
    x_lo = 10 ** (np.floor(np.log10(x_vals_all.min())) - 0.1)
    x_hi = 10 ** (np.ceil(np.log10(x_vals_all.max())) + 0.1)
    ax.set_xlim(x_lo, x_hi)
    ax.xaxis.set_minor_locator(mticker.NullLocator())
    ax.set_xlabel(
        "Wh per functional unit (log scale)",
        fontsize=6.6,
        color=PDF_MUTED,
        labelpad=4,
        family=PDF_FONT,
    )
    _pdf_style_axes(ax, xgrid=True)
    _pdf_add_carbon_top(ax, country, intensity, x_lo, x_hi)
    handles = [
        Line2D(
            [],
            [],
            marker="D",
            linestyle="none",
            markersize=5.4,
            markerfacecolor=PDF_AMBER,
            markeredgecolor="#FFFFFF",
            markeredgewidth=0.5,
            label="Reference set",
        ),
        Line2D(
            [],
            [],
            marker="o",
            linestyle="none",
            markersize=4.2,
            markerfacecolor=PDF_PURPLE,
            markeredgecolor="#FFFFFF",
            markeredgewidth=0.5,
            label="Outside reference set",
        ),
    ]
    ax.legend(
        handles=handles,
        loc="lower right",
        fontsize=5.9,
        frameon=True,
        facecolor="#FFFFFF",
        edgecolor=PDF_LINE,
        framealpha=0.95,
        handletextpad=0.35,
        borderpad=0.45,
        labelspacing=0.35,
    )


def _pdf_boundary(fig, rect: tuple[float, float, float, float]) -> None:
    ax = _pdf_axes(fig, *rect)
    components = ["Accelerator", "Host", "Facility overhead", "Idle capacity", "Embodied hardware"]
    plot_components = components[::-1]
    y_pos = np.arange(len(plot_components))
    covered = [
        float(
            BOUNDARY_SUMMARY.loc[
                BOUNDARY_SUMMARY["component"].eq(component)
                & BOUNDARY_SUMMARY["coverage"].eq("Covered or approximated"),
                "share",
            ].sum()
        )
        for component in plot_components
    ]
    not_counted = [100.0 - value for value in covered]
    ax.barh(y_pos, covered, color=PDF_GREEN, height=0.62, zorder=2, label="Covered or approximated")
    ax.barh(
        y_pos,
        not_counted,
        left=covered,
        color=PDF_AMBER,
        height=0.62,
        zorder=2,
        label="Not counted or unknown",
    )
    for idx, value in enumerate(covered):
        if value >= 12:
            ax.text(
                value / 2,
                idx,
                f"{value:.0f}%",
                ha="center",
                va="center",
                fontsize=5.8,
                color="#FFFFFF",
                fontweight="bold",
                family=PDF_FONT,
            )
        if not_counted[idx] >= 12:
            ax.text(
                value + not_counted[idx] / 2,
                idx,
                f"{not_counted[idx]:.0f}%",
                ha="center",
                va="center",
                fontsize=5.8,
                color="#FFFFFF",
                fontweight="bold",
                family=PDF_FONT,
            )
    ax.set_yticks(y_pos)
    ax.set_yticklabels(plot_components, fontsize=6.4, color=PDF_TEXT)
    ax.set_xlim(0, 100)
    ax.set_xticks([0, 25, 50, 75, 100])
    ax.set_xlabel(
        "Share of estimates (%)",
        fontsize=6.6,
        color=PDF_MUTED,
        labelpad=4,
        family=PDF_FONT,
    )
    _pdf_style_axes(ax, xgrid=True)
    handles = [
        Rectangle((0, 0), 1, 1, facecolor=PDF_GREEN, edgecolor="none", label="Covered or approximated"),
        Rectangle((0, 0), 1, 1, facecolor=PDF_AMBER, edgecolor="none", label="Not counted or unknown"),
    ]
    ax.legend(
        handles=handles,
        loc="upper center",
        bbox_to_anchor=(0.5, 1.13),
        ncol=2,
        fontsize=6.0,
        frameon=False,
        handlelength=0.9,
        columnspacing=1.2,
    )


def _pdf_coverage(fig, bottom: float, height: float) -> None:
    source_counts = SOURCE_COUNTS.copy()
    method_labels = METHOD_COUNTS["method"].map(pretty_method)
    source_peak = int(source_counts["n"].max())
    method_peak = int(METHOD_COUNTS["n"].max())
    top_source = source_counts.iloc[-1]
    top_method = METHOD_COUNTS.iloc[-1]

    ax_left = _pdf_axes(fig, 1.82, bottom, 2.38, height)
    y_left = np.arange(len(source_counts))
    left_colors = [
        PDF_TEAL if value == source_peak else PDF_BAR_MUTED for value in source_counts["n"]
    ]
    ax_left.barh(y_left, source_counts["n"], color=left_colors, height=0.68, zorder=2)
    left_labels = [
        textwrap.fill(label, 30) if len(label) > 30 else label
        for label in source_counts["short_name"]
    ]
    ax_left.set_yticks(y_left)
    ax_left.set_yticklabels(left_labels, fontsize=5.4, color=PDF_TEXT)
    ax_left.set_xlim(0, source_peak * 1.38)
    ax_left.set_xlabel(
        "Number of harmonized estimates",
        fontsize=6.2,
        color=PDF_MUTED,
        labelpad=3,
        family=PDF_FONT,
    )
    ax_left.set_title(
        "Estimates by source",
        loc="left",
        fontsize=7.4,
        color=PDF_TEXT,
        fontweight="bold",
        pad=4,
        family=PDF_FONT,
    )
    _pdf_style_axes(ax_left, xgrid=True)
    ax_left.annotate(
        f"{TOP_SOURCE_SHARE:.0f}% of rows",
        (top_source["n"], len(source_counts) - 1),
        xytext=(4, 0),
        textcoords="offset points",
        va="center",
        fontsize=5.9,
        color=PDF_TEAL_DARK,
        fontweight="bold",
        family=PDF_FONT,
    )

    ax_right = _pdf_axes(fig, 5.48, bottom, 2.24, height)
    y_right = np.arange(len(METHOD_COUNTS))
    right_colors = [
        PDF_TEAL if value == method_peak else PDF_BAR_MUTED for value in METHOD_COUNTS["n"]
    ]
    ax_right.barh(y_right, METHOD_COUNTS["n"], color=right_colors, height=0.62, zorder=2)
    right_labels = [
        textwrap.fill(label, 26) if len(label) > 26 else label
        for label in method_labels
    ]
    ax_right.set_yticks(y_right)
    ax_right.set_yticklabels(right_labels, fontsize=5.4, color=PDF_TEXT)
    ax_right.set_xlim(0, method_peak * 1.34)
    ax_right.set_xlabel(
        "Number of harmonized estimates",
        fontsize=6.2,
        color=PDF_MUTED,
        labelpad=3,
        family=PDF_FONT,
    )
    ax_right.set_title(
        "Estimates by method",
        loc="left",
        fontsize=7.4,
        color=PDF_TEXT,
        fontweight="bold",
        pad=4,
        family=PDF_FONT,
    )
    _pdf_style_axes(ax_right, xgrid=True)
    ax_right.annotate(
        f"{top_method['n'] / METHOD_COUNTS['n'].sum() * 100:.0f}% of rows",
        (top_method["n"], len(METHOD_COUNTS) - 1),
        xytext=(4, 0),
        textcoords="offset points",
        va="center",
        fontsize=5.9,
        color=PDF_TEAL_DARK,
        fontweight="bold",
        family=PDF_FONT,
    )


def _cell_text(value) -> str:
    if value is None or (isinstance(value, float) and not np.isfinite(value)):
        return "—"
    try:
        if pd.isna(value):
            return "—"
    except (TypeError, ValueError):
        pass
    return str(value)


def _truncate_cell(text: str, width_in: float, fontsize: float) -> str:
    max_chars = max(4, int(width_in * 72 / (fontsize * 0.53)))
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 1].rstrip() + "…"


def _pdf_evidence_table(
    ax,
    frame: pd.DataFrame,
    left: float,
    top: float,
    bottom: float,
    country: str,
) -> None:
    specs = [
        ("ID", 0.48, "left"),
        ("Source", 0.98, "left"),
        ("Model or system", 1.38, "left"),
        ("Method", 0.96, "left"),
        ("Reported", 0.58, "right"),
        ("Factor", 0.44, "right"),
        ("Harmonized", 0.68, "right"),
        ("CO₂e mg", 0.58, "right"),
        ("Ref.", 0.42, "left"),
        ("Unit", 0.67, "left"),
    ]
    table_w = sum(width for _, width, _ in specs)
    carbon_col = f"CO₂e mg ({country})"
    rows: list[list[str]] = []
    for _, row in frame.iterrows():
        rows.append(
            [
                _cell_text(row["ID"]),
                _cell_text(row["Source"]),
                _cell_text(row["Model or system"]),
                _cell_text(row["Method"]),
                fmt_num(row["Reported Wh"]) if pd.notna(row["Reported Wh"]) else "—",
                fmt_num(row["Factor"]) if pd.notna(row["Factor"]) else "—",
                fmt_num(row["Harmonized Wh"]) if pd.notna(row["Harmonized Wh"]) else "—",
                fmt_num(row[carbon_col]) if pd.notna(row[carbon_col]) else "—",
                _cell_text(row["Reference set"]),
                _cell_text(row["Functional unit"]),
            ]
        )
    n_rows = len(rows)
    available = top - bottom
    header_h = 0.24
    row_h = min(0.30, (available - header_h) / max(n_rows, 1))
    if row_h >= 0.24:
        font_size = 6.4
    elif row_h >= 0.17:
        font_size = 5.8
    elif row_h >= 0.12:
        font_size = 5.4
    else:
        font_size = 4.9
    total_h = header_h + row_h * n_rows
    table_bottom = top - total_h
    ax.add_patch(
        Rectangle(
            (left, table_bottom),
            table_w,
            total_h,
            facecolor="#FFFFFF",
            edgecolor=PDF_LINE,
            linewidth=0.7,
            zorder=1,
        )
    )
    ax.add_patch(
        Rectangle(
            (left, top - header_h),
            table_w,
            header_h,
            facecolor=PDF_SOFT,
            edgecolor=PDF_LINE,
            linewidth=0.6,
            zorder=2,
        )
    )
    col_x = []
    cursor = left
    for _, width, _ in specs:
        col_x.append(cursor)
        cursor += width
    header_y = top - header_h / 2
    for (label, width, align), x in zip(specs, col_x):
        if align == "right":
            ax.text(
                x + width - 0.06,
                header_y,
                label,
                fontsize=font_size,
                color=PDF_MUTED,
                fontweight="bold",
                ha="right",
                va="center",
                family=PDF_FONT,
                zorder=3,
            )
        else:
            ax.text(
                x + 0.06,
                header_y,
                label,
                fontsize=font_size,
                color=PDF_MUTED,
                fontweight="bold",
                ha="left",
                va="center",
                family=PDF_FONT,
                zorder=3,
            )
    for idx, row in enumerate(rows):
        y_center = top - header_h - (idx + 0.5) * row_h
        if idx > 0:
            ax.plot(
                [left, left + table_w],
                [y_center + row_h / 2, y_center + row_h / 2],
                color=PDF_LINE,
                linewidth=0.35,
                zorder=2,
            )
        for col_idx, ((label, width, align), x) in enumerate(zip(specs, col_x)):
            value = _truncate_cell(row[col_idx], width - 0.12, font_size)
            color = PDF_BODY
            weight = "normal"
            if col_idx == 4:  # Reference set column
                color = PDF_TEAL_DARK if value == "Yes" else PDF_FAINT
                weight = "bold" if value == "Yes" else "normal"
            if align == "right":
                ax.text(
                    x + width - 0.06,
                    y_center,
                    value,
                    fontsize=font_size,
                    color=color,
                    fontweight=weight,
                    ha="right",
                    va="center",
                    family=PDF_FONT,
                    zorder=3,
                )
            else:
                ax.text(
                    x + 0.06,
                    y_center,
                    value,
                    fontsize=font_size,
                    color=color,
                    fontweight=weight,
                    ha="left",
                    va="center",
                    family=PDF_FONT,
                    zorder=3,
                )


def _pdf_page_summary(
    pdf: PdfPages,
    metrics: dict,
    task_id: str,
    country: str,
    requests_per_day: int,
    population_millions: int,
    share_url: str,
    qr_array,
    total_pages: int,
    footer_note: str,
) -> None:
    fig = Figure(figsize=(PDF_W, PDF_H), dpi=150)
    fig.patch.set_facecolor("#FFFFFF")
    ax = _pdf_canvas(fig)
    selected = metrics["selected"]
    intensity = metrics["intensity"]
    year = metrics["year"]
    rank = metrics["rank"]
    energy_wh = metrics["energy_wh"]
    request_mg = metrics["request_mg"]

    # Header band
    ax.add_patch(
        Rectangle((0, PDF_H - 0.92), PDF_W, 0.92, facecolor=PDF_INK, edgecolor="none")
    )
    ax.add_patch(
        Rectangle((0, PDF_H - 0.965), 1.9, 0.045, facecolor="#14B8A6", edgecolor="none")
    )
    ax.add_patch(
        Rectangle((1.9, PDF_H - 0.965), 1.0, 0.045, facecolor="#3B82F6", edgecolor="none")
    )
    ax.text(
        0.55,
        PDF_H - 0.29,
        "TOKWATT · INFERENCE ENERGY INTELLIGENCE",
        fontsize=6.8,
        color="#7DD3FC",
        fontweight="bold",
        va="center",
        family=PDF_FONT,
    )
    ax.text(
        0.55,
        PDF_H - 0.59,
        "Country report",
        fontsize=17,
        color="#FFFFFF",
        fontweight="bold",
        va="center",
        family=PDF_FONT,
    )
    today = date.today()
    date_label = f"{today.day} {today.strftime('%B %Y')}"
    ax.text(
        PDF_W - 0.55,
        PDF_H - 0.37,
        date_label,
        fontsize=7.4,
        color="#E2E8F0",
        va="center",
        ha="right",
        family=PDF_FONT,
    )
    ax.text(
        PDF_W - 0.55,
        PDF_H - 0.60,
        "TokWatt v0.1.0 · open data",
        fontsize=6.5,
        color="#93A4BC",
        va="center",
        ha="right",
        family=PDF_FONT,
    )

    # Title + filter chips
    ax.text(
        0.55,
        10.42,
        "SCENARIO REPORT",
        fontsize=7.0,
        color=PDF_TEAL_DARK,
        fontweight="bold",
        va="center",
        family=PDF_FONT,
    )
    country_fs = max(15.0, min(25.0, 5.15 * 72 / (max(len(country), 1) * 0.60)))
    ax.text(
        0.55,
        9.99,
        country,
        fontsize=country_fs,
        color=PDF_INK,
        fontweight="bold",
        va="center",
        family=PDF_FONT,
    )
    chips = [
        ("Task", TASK_LABELS[task_id]),
        ("Grid", country),
        ("Requests", f"{requests_per_day:,}/person/day"),
        ("Population", f"{population_millions:,}M people"),
    ]
    chip_h = 0.25
    chip_gap = 0.07
    x_cursor = 0.55
    y_top_chip = 9.58
    max_x = 5.95
    for key, value in chips:
        label = f"{key}: {value}"
        chip_w = 0.18 + len(label) * 6.6 * 0.52 / 72.0
        if x_cursor + chip_w > max_x and x_cursor > 0.55:
            x_cursor = 0.55
            y_top_chip -= chip_h + chip_gap
        _pdf_card(
            ax,
            x_cursor,
            y_top_chip - chip_h,
            chip_w,
            chip_h,
            facecolor=PDF_SOFT,
            edgecolor=PDF_LINE,
            linewidth=0.7,
            radius=0.12,
        )
        ax.text(
            x_cursor + 0.09,
            y_top_chip - chip_h / 2 + 0.005,
            label,
            fontsize=6.6,
            color=PDF_TEXT,
            va="center",
            family=PDF_FONT,
        )
        x_cursor += chip_w + chip_gap
    low_mg = float(selected["low_wh"]) * intensity
    high_mg = float(selected["high_wh"]) * intensity
    detail_y = y_top_chip - chip_h - 0.16
    ax.text(
        0.55,
        detail_y,
        f"Grid intensity {fmt_num(intensity)} gCO₂e/kWh ({year}) · rank {rank} of {len(GRID)} from cleanest · "
        f"range {fmt_carbon_range(low_mg, high_mg)} per request",
        fontsize=6.8,
        color=PDF_MUTED,
        va="center",
        family=PDF_FONT,
    )

    # QR card
    qr_x, qr_y, qr_w, qr_h = 6.05, 8.55, 1.67, 1.93
    _pdf_card(ax, qr_x, qr_y, qr_w, qr_h, facecolor="#FFFFFF", edgecolor=PDF_LINE, linewidth=0.8, radius=0.10)
    qax = _pdf_axes(fig, qr_x + 0.235, qr_y + 0.66, 1.20, 1.20)
    qax.imshow(qr_array, interpolation="nearest")
    qax.axis("off")
    ax.text(
        qr_x + qr_w / 2,
        qr_y + 0.53,
        "SCAN TO REOPEN THIS VIEW",
        fontsize=5.9,
        color=PDF_TEAL_DARK,
        fontweight="bold",
        ha="center",
        va="center",
        family=PDF_FONT,
    )
    short_url = share_url.replace("https://", "").replace("http://", "")
    url_lines = textwrap.wrap(
        short_url,
        width=42,
        break_long_words=True,
        break_on_hyphens=False,
    )[:3]
    yy = qr_y + 0.395
    for line in url_lines:
        ax.text(
            qr_x + qr_w / 2,
            yy,
            line,
            fontsize=4.7,
            color=PDF_MUTED,
            ha="center",
            va="center",
            family=PDF_FONT,
        )
        yy -= 0.088

    # Live headline box
    hl_y, hl_h = 7.65, 0.78
    _pdf_card(
        ax,
        0.55,
        hl_y,
        7.17,
        hl_h,
        facecolor=PDF_TEAL_SOFT,
        edgecolor=PDF_TEAL_BORDER,
        linewidth=0.8,
        radius=0.09,
    )
    ax.add_patch(
        Rectangle(
            (0.55, hl_y + 0.07),
            0.055,
            hl_h - 0.14,
            facecolor=PDF_TEAL,
            edgecolor="none",
            zorder=2,
        )
    )
    ax.text(
        0.76,
        hl_y + hl_h - 0.15,
        "LIVE HEADLINE",
        fontsize=5.9,
        color=PDF_TEAL_DARK,
        fontweight="bold",
        va="center",
        family=PDF_FONT,
    )
    main_headline, headline_tail = headline_copy(task_id, country, energy_wh, request_mg)
    hl_fs = 10.0 if len(main_headline) <= 76 else 8.7
    main_lines = _pdf_wrap(main_headline, 6.75, hl_fs, factor=0.54)[:2]
    y_line = hl_y + hl_h - 0.31
    for line in main_lines:
        ax.text(
            0.76,
            y_line,
            line,
            fontsize=hl_fs,
            color=PDF_INK,
            fontweight="bold",
            va="top",
            family=PDF_FONT,
        )
        y_line -= hl_fs * 1.28 / 72.0
    tail_fs = 6.6 if len(main_lines) == 2 else 6.9
    tail_lines = _pdf_wrap(headline_tail, 6.75, tail_fs, factor=0.52)[:2]
    y_tail = y_line - 0.005
    for line in tail_lines:
        if y_tail - tail_fs / 72.0 < hl_y + 0.03:
            break
        ax.text(
            0.76,
            y_tail,
            line,
            fontsize=tail_fs,
            color=PDF_MUTED,
            va="top",
            family=PDF_FONT,
        )
        y_tail -= tail_fs * 1.32 / 72.0

    # KPI cards (exact same content as the live page)
    kpi_top = 7.47
    kpi_h = 1.46
    kpi_gap = 0.10
    kpi_w = (7.17 - 4 * kpi_gap) / 5
    kpi_y = kpi_top - kpi_h
    items = kpi_items(
        task_id,
        country,
        requests_per_day,
        population_millions,
        energy_wh,
        request_mg,
        metrics["personal_wh"],
        metrics["personal_g"],
        metrics["population_mw"],
        metrics["annual_twh"],
        selected,
        metrics["selected_grid"],
    )
    for idx, (label, value, detail, _icon, highlight) in enumerate(items):
        x = 0.55 + idx * (kpi_w + kpi_gap)
        _pdf_card(
            ax,
            x,
            kpi_y,
            kpi_w,
            kpi_h,
            facecolor=PDF_TEAL_SOFT if highlight else "#FFFFFF",
            edgecolor=PDF_TEAL_BORDER if highlight else PDF_LINE,
            linewidth=0.8,
            radius=0.08,
        )
        ax.add_patch(
            Rectangle(
                (x, kpi_y + 0.07),
                0.03,
                kpi_h - 0.14,
                facecolor=PDF_TEAL if highlight else PDF_BAR_MUTED,
                edgecolor="none",
                zorder=2,
            )
        )
        ax.text(
            x + 0.12,
            kpi_top - 0.17,
            label.upper(),
            fontsize=5.0,
            color=PDF_TEAL_DARK if highlight else PDF_MUTED,
            fontweight="bold",
            va="center",
            family=PDF_FONT,
        )
        value_fs = max(
            6.8,
            min(12.5, (kpi_w - 0.26) * 72 / (max(len(value), 1) * 0.66)),
        )
        ax.text(
            x + 0.12,
            kpi_top - 0.44,
            value,
            fontsize=value_fs,
            color=PDF_TEAL_DARK if highlight else PDF_INK,
            fontweight="bold",
            va="center",
            family=PDF_FONT,
        )
        _pdf_text_block(
            ax,
            x + 0.12,
            kpi_top - 0.62,
            kpi_w - 0.22,
            detail,
            5.7,
            PDF_MUTED,
            line_height=1.36,
            max_lines=6,
        )

    # Story beats
    ax.text(
        0.55,
        5.69,
        "WHAT THE EVIDENCE SAYS",
        fontsize=6.5,
        color=PDF_TEAL_DARK,
        fontweight="bold",
        va="center",
        family=PDF_FONT,
    )
    ax.text(
        PDF_W - 0.55,
        5.69,
        "The live scenario in three beats: context, conflict, resolution",
        fontsize=6.7,
        color=PDF_MUTED,
        ha="right",
        va="center",
        family=PDF_FONT,
    )
    story_top, story_bottom = 5.47, 3.08
    story_h = story_top - story_bottom
    story_gap = 0.12
    story_w = (7.17 - 2 * story_gap) / 3
    for idx, (kicker, heading, body_html) in enumerate(story_beats(task_id, country)):
        x = 0.55 + idx * (story_w + story_gap)
        highlight = idx == 2
        _pdf_card(
            ax,
            x,
            story_bottom,
            story_w,
            story_h,
            facecolor=PDF_TEAL_SOFT if highlight else "#FFFFFF",
            edgecolor=PDF_TEAL_BORDER if highlight else PDF_LINE,
            linewidth=0.8,
            radius=0.09,
        )
        ax.text(
            x + 0.14,
            story_top - 0.18,
            kicker.upper(),
            fontsize=5.6,
            color=PDF_TEAL_DARK,
            fontweight="bold",
            va="center",
            family=PDF_FONT,
        )
        y_after = _pdf_text_block(
            ax,
            x + 0.14,
            story_top - 0.34,
            story_w - 0.28,
            heading,
            8.1,
            PDF_INK,
            weight="bold",
            line_height=1.25,
        )
        _pdf_text_block(
            ax,
            x + 0.14,
            y_after - 0.05,
            story_w - 0.28,
            _plain(body_html),
            6.65,
            PDF_BODY,
            line_height=1.45,
        )

    # Reading guide + guardrails
    box_top, box_bottom = 2.82, 1.26
    box_h = box_top - box_bottom
    _pdf_card(ax, 0.55, box_bottom, 7.17, box_h, facecolor=PDF_SOFT, edgecolor=PDF_LINE, linewidth=0.8, radius=0.09)
    ax.plot([4.12, 4.12], [box_bottom + 0.14, box_top - 0.16], color=PDF_LINE, linewidth=0.7)
    ax.text(
        0.72,
        box_top - 0.19,
        "HOW TO READ THIS REPORT",
        fontsize=6.1,
        color=PDF_TEAL_DARK,
        fontweight="bold",
        va="center",
        family=PDF_FONT,
    )
    guide = [
        ("01", "Functional unit — the selected task sets the per-request energy used by every tile and chart."),
        ("02", "Electricity grid — carbon changes with the grid; the energy estimate does not."),
        ("03", "Scale — requests/person and population turn per-request values into daily and system numbers."),
        ("04", "Ranges — whiskers are reported low–high ranges, not confidence intervals."),
    ]
    y_guide = box_top - 0.40
    for num, text in guide:
        ax.text(0.72, y_guide, num, fontsize=5.9, color=PDF_TEAL_DARK, fontweight="bold", va="top", family=PDF_FONT)
        y_guide = _pdf_text_block(ax, 1.0, y_guide, 2.98, text, 5.85, PDF_BODY, line_height=1.34)
        y_guide -= 0.055
    ax.text(
        4.32,
        box_top - 0.19,
        "INTERPRETATION GUARDRAILS",
        fontsize=6.1,
        color=PDF_TEXT,
        fontweight="bold",
        va="center",
        family=PDF_FONT,
    )
    _pdf_text_block(
        ax,
        4.32,
        box_top - 0.40,
        3.20,
        "TokWatt harmonizes to a server + facility overhead boundary. Included: active accelerator, "
        "host hardware, facility overhead. Excluded: idle capacity, embodied hardware. Carbon figures "
        "are operational-electricity scenarios on the selected grid — not a full life-cycle footprint.",
        5.85,
        PDF_BODY,
        line_height=1.45,
    )

    _pdf_footer(ax, 1, total_pages, footer_note)
    pdf.savefig(fig)


def _render_report_pdf(
    task_id: str,
    country: str,
    requests_per_day: int,
    population_millions: int,
    origin: str,
) -> bytes:
    metrics = scenario_metrics(task_id, country, requests_per_day, population_millions)
    share_url = scenario_share_url(
        task_id, country, requests_per_day, population_millions, origin=origin
    )
    qr_array = np.asarray(_qr_image(share_url, box_size=10))
    total_pages = 4
    today = date.today()
    date_label = f"{today.day} {today.strftime('%B %Y')}"
    footer_note = (
        f"Generated {date_label} from TokWatt v0.1.0 · Data CC BY 4.0 · code MIT · "
        "scenario carbon is operational electricity only"
    )
    buffer = io.BytesIO()
    rc = {
        "font.family": PDF_FONT,
        "font.size": 7.0,
        "pdf.fonttype": 42,
        "axes.unicode_minus": False,
        "text.color": PDF_TEXT,
    }
    with mpl.rc_context(rc):
        try:
            pdf_ctx = PdfPages(
                buffer,
                metadata={
                    "Title": f"TokWatt country report — {country}",
                    "Author": "TokWatt",
                    "Subject": f"{TASK_LABELS[task_id]} · {requests_per_day} requests/person/day · {population_millions}M people",
                    "Creator": "TokWatt v0.1.0 (Panel + Matplotlib)",
                },
            )
        except TypeError:
            pdf_ctx = PdfPages(buffer)
        with pdf_ctx as pdf:
            _pdf_page_summary(
                pdf,
                metrics,
                task_id,
                country,
                requests_per_day,
                population_millions,
                share_url,
                qr_array,
                total_pages,
                footer_note,
            )
            # Page 2 — Performance landscape
            fig, ax = _pdf_section_page(
                country,
                task_id,
                2,
                total_pages,
                "Performance landscape",
                "How much energy tasks take — and what it means on this grid",
                "Energy per functional unit on a log scale, paired with the operational carbon context of the selected grid.",
                footer_note,
            )
            _pdf_chart_heading(
                ax,
                9.98,
                "Task energy ladder",
                f"Wh per functional unit (bottom, log scale) and mgCO₂e on {country}’s grid (top) · selected task highlighted",
            )
            _pdf_energy_ladder(fig, (1.80, 5.42, 5.92, 3.80), task_id, country, metrics)
            _pdf_chart_heading(
                ax,
                5.02,
                "Grid carbon context",
                f"Operational carbon per request · {country} highlighted · strip: {grid_rank_phrase(country)} (grid year {metrics['year']})",
            )
            _pdf_grid_context(fig, (1.66, 1.00, 6.06, 3.52), task_id, country, metrics)
            pdf.savefig(fig)

            # Page 3 — Measurement and evidence
            fig, ax = _pdf_section_page(
                country,
                task_id,
                3,
                total_pages,
                "Measurement and evidence",
                "Trace each number back to a source and a boundary",
                "Harmonized estimates behind the selected task, and what published estimates actually count across the database.",
                footer_note,
            )
            _pdf_chart_heading(
                ax,
                9.98,
                "Evidence behind this task",
                f"Harmonized estimates grouped by source · Wh (bottom, log scale) and mgCO₂e on {country}’s grid (top) · diamonds = reference set",
            )
            _pdf_evidence(fig, (1.80, 5.32, 5.92, 3.80), task_id, country, metrics)
            _pdf_chart_heading(
                ax,
                4.92,
                "What estimates actually count",
                "Dataset-wide share of all published estimates covering each component · does not depend on task or grid",
            )
            _pdf_boundary(fig, (1.72, 1.76, 6.00, 2.38))
            ax.text(
                0.55,
                1.26,
                "TokWatt harmonizes to a server + facility overhead boundary — carbon figures are operational-electricity scenarios, "
                "not a full life-cycle footprint.",
                fontsize=6.4,
                color=PDF_MUTED,
                va="center",
                family=PDF_FONT,
            )
            pdf.savefig(fig)

            # Page 4 — Concentration, evidence table and data notes
            fig, ax = _pdf_section_page(
                country,
                task_id,
                4,
                total_pages,
                "Concentration and provenance",
                f"{TOP_SOURCE_NAME} supplies {TOP_SOURCE_SHARE:.0f}% of usable estimates",
                "Dataset-wide row counts by source and method · rows are not independent replication · does not depend on task or grid.",
                footer_note,
            )
            _pdf_chart_heading(
                ax,
                9.98,
                "Who supplies the evidence?",
                "Harmonized estimates by source (left) and by method (right) · dataset-wide, independent of task and grid",
            )
            _pdf_coverage(fig, 6.98, 2.38)
            frame = evidence_table(task_id, country)
            n_rows = len(frame)
            ax.text(
                0.55,
                6.38,
                f"Selected-task evidence · {TASK_LABELS[task_id]} · {n_rows} row{'s' if n_rows != 1 else ''}",
                fontsize=8.8,
                color=PDF_TEXT,
                fontweight="bold",
                va="center",
                family=PDF_FONT,
            )
            ax.text(
                PDF_W - 0.55,
                6.38,
                f"CO₂e on {country}’s grid (mg) · {metrics['year']} grid year",
                fontsize=6.2,
                color=PDF_MUTED,
                ha="right",
                va="center",
                family=PDF_FONT,
            )
            _pdf_evidence_table(ax, frame, 0.55, 6.18, 1.66, country)
            ax.text(
                0.55,
                1.38,
                f"About the data — {len(ESTIMATES)} estimates · {len(SOURCES)} sources · {len(DEFAULTS)} task references · "
                f"{len(GRID)} grid records · Data CC BY 4.0 · code MIT · built with Panel, Plotly and Matplotlib.",
                fontsize=6.1,
                color=PDF_MUTED,
                va="center",
                family=PDF_FONT,
            )
            _pdf_text_block(
                ax,
                0.55,
                1.27,
                PDF_W - 1.1,
                "Source: Bahi, A. (2026). TokWatt: an open, boundary-annotated database of AI inference energy · v0.1.0 · "
                "github.com/AraoufBh/tokwatt · kaggle.com/datasets/abderaoufbahi/tokwatt-ai-inference-energy-database",
                5.8,
                PDF_FAINT,
                line_height=1.4,
                max_lines=2,
            )
            pdf.savefig(fig)
    return buffer.getvalue()


@lru_cache(maxsize=32)
def _cached_report_pdf(
    task_id: str,
    country: str,
    requests_per_day: int,
    population_millions: int,
    origin: str,
) -> bytes:
    return _render_report_pdf(
        task_id, country, requests_per_day, population_millions, origin
    )


def report_pdf_bytes(
    task_id: str,
    country: str,
    requests_per_day: int,
    population_millions: int,
    origin: str | None = None,
) -> bytes:
    """Generate (and cache) the print-ready country report PDF for the current filters."""
    return _cached_report_pdf(
        str(task_id),
        str(country),
        int(requests_per_day),
        int(population_millions),
        str(origin or _request_origin()),
    )


def report_card(
    task_id: str,
    country: str,
    requests_per_day: int,
    population_millions: int,
    origin: str | None = None,
) -> pn.Column:
    """Live report block: current filter chips, QR preview and PDF download."""
    share_url = scenario_share_url(
        task_id,
        country,
        requests_per_day,
        population_millions,
        origin=origin or None,
    )
    share_uri = qr_data_uri(share_url)

    # The callback closes over the values this card was rendered with. The card
    # is rebuilt by the dashboard binding whenever a filter or origin changes,
    # so a click always downloads the PDF for the filters shown on screen.
    def _download_report() -> io.BytesIO:
        return io.BytesIO(
            report_pdf_bytes(
                task_id,
                country,
                requests_per_day,
                population_millions,
                origin=origin or None,
            )
        )

    download = pn.widgets.FileDownload(
        callback=_download_report,
        filename=report_filename(task_id, country),
        label="Download PDF report",
        auto=True,
        stylesheets=[REPORT_BUTTON_CSS],
        width=190,
    )
    chips = "".join(
        [
            f"<span><b>Task</b> {escape(TASK_LABELS[task_id])}</span>",
            f"<span><b>Grid</b> {escape(country)}</span>",
            f"<span><b>Requests</b> {requests_per_day:,}/person/day</span>",
            f"<span><b>Population</b> {population_millions:,}M people</span>",
        ]
    )
    html_block = f"""
    <span class="anchor" id="tok-report"></span>
    <div class="report-grid">
      <div class="report-copy">
        <span class="report-eyebrow"><span class="dot"></span>Country report · PDF + QR</span>
        <h3>Take {escape(country)}’s scenario with you</h3>
        <p>Download a print-ready PDF with the live headline, five KPIs, the three-beat story
        and every graph in this view — plus a QR code that reopens the dashboard with these
        exact filters.</p>
        <div class="report-chips">{chips}</div>
      </div>
      <div class="report-qr">
        <img src="{share_uri}" alt="QR code that reopens this scenario for {escape(country)}" width="118" height="118"/>
        <span class="report-qr-cap">Scan to reopen</span>
        <span class="report-qr-url">{escape(share_url)}</span>
      </div>
    </div>
    """
    actions = pn.Row(
        download,
        pn.pane.HTML(
            '<span class="report-hint"><b>A4 PDF</b> · 4 pages · generated locally from TokWatt v0.1.0</span>',
            sizing_mode="stretch_width",
        ),
        css_classes=["report-actions"],
        sizing_mode="stretch_width",
    )
    return pn.Column(
        pn.pane.HTML(html_block, sizing_mode="stretch_width"),
        actions,
        css_classes=["tok-card", "tok-report"],
        sizing_mode="stretch_width",
    )


def build_hero() -> pn.pane.HTML:
    return pn.pane.HTML(
        f"""
        <section class="hero" id="tok-overview">
          <span class="hero-eyebrow">
            <span class="dot"></span>TokWatt intelligence · v0.1.0
          </span>
          <h1>How much energy does an AI request consume?</h1>
          <p class="lede">
            Pick a task and a grid to turn published estimates into per-request energy, grid carbon and population-scale power.
          </p>
          <nav class="hero-nav" aria-label="Dashboard sections">
            <a href="#tok-report" class="nav-cta">Report</a>
            <a href="#tok-scale">Scale</a>
            <a href="#tok-carbon">Grid</a>
            <a href="#tok-evidence">Evidence</a>
            <a href="#tok-boundary">Boundary</a>
            <a href="#tok-concentration">Concentration</a>
            <a href="#tok-data">Data</a>
          </nav>
        </section>
        """,
        sizing_mode="stretch_width",
    )


def build_sidebar(session) -> pn.Column:
    header = pn.pane.HTML(
        """
        <div class="side-head">
          <div class="side-eyebrow">Scenario lab</div>
          <h2>Shape the scenario</h2>
          <p>Adjust the task, grid and usage assumptions. Every tile and chart reacts instantly.</p>
        </div>
        """,
        sizing_mode="stretch_width",
    )
    controls = pn.Column(
        session.task_selector,
        session.region_selector,
        session.country_search,
        session.country_selector,
        session.grid_filter_hint,
        session.requests_slider,
        session.population_slider,
        session.reset_button,
        css_classes=["side-controls"],
        sizing_mode="stretch_width",
    )
    guide = pn.pane.HTML(
        """
        <details class="side-help">
          <summary>How to read this</summary>
          <div class="side-help-body">
            <div class="guide-item">
              <span class="guide-num">01</span>
              <div><strong>Pick a functional unit</strong>
              <p>The task selector sets the per-request unit used by every tile and chart.</p></div>
            </div>
            <div class="guide-item">
              <span class="guide-num">02</span>
              <div><strong>Choose a grid</strong>
              <p>Filter by region or search, then pick a grid. Carbon changes with the electricity grid; the energy estimate does not.</p></div>
            </div>
            <div class="guide-item">
              <span class="guide-num">03</span>
              <div><strong>Set the scale</strong>
              <p>Requests per person and population turn per-request values into daily and system-level numbers.</p></div>
            </div>
            <div class="guide-item">
              <span class="guide-num">04</span>
              <div><strong>Read the boundary</strong>
              <p>Whiskers are reported low–high ranges, not confidence intervals.</p></div>
            </div>
            <div class="guide-item">
              <span class="guide-num">05</span>
              <div><strong>Print or share</strong>
              <p>Download the country PDF report or scan its QR code to reopen these exact filters.</p></div>
            </div>
          </div>
        </details>
        """,
        sizing_mode="stretch_width",
    )
    export_box = pn.Column(
        pn.pane.HTML(
            """
            <div class="side-export-title"><span class="dot"></span>Country report</div>
            <p class="side-export-copy">PDF with your current filters, every graph and a QR code that reopens this exact scenario.</p>
            """,
            sizing_mode="stretch_width",
        ),
        session.sidebar_report_download,
        css_classes=["side-export-wrap"],
        sizing_mode="stretch_width",
    )
    return pn.Column(
        header,
        controls,
        export_box,
        guide,
        css_classes=["tok-side"],
        sizing_mode="stretch_width",
    )


def build_footer() -> pn.pane.HTML:
    return pn.pane.HTML(
        f"""
        <footer class="app-footer" id="tok-about">
          <div>
            <div class="footer-title">About the data</div>
            <p>
              <strong>{len(ESTIMATES)} estimates</strong> · {len(SOURCES)} sources ·
              {len(DEFAULTS)} task references · {len(GRID)} grid records ·
              Data CC BY 4.0 · code MIT · scenario carbon is operational electricity only.
            </p>
            <p>
              <strong>TokWatt v0.1.0</strong> · Bahi, A. (2026).
              <em>TokWatt: an open, boundary-annotated database of AI inference energy.</em>
              Built with Panel and Plotly.
            </p>
          </div>
          <div class="footer-links">
            <a href="https://github.com/AraoufBh/tokwatt" target="_blank">Repository</a>
            <a href="https://www.kaggle.com/datasets/abderaoufbahi/tokwatt-ai-inference-energy-database" target="_blank">Kaggle dataset</a>
            <a href="https://arxiv.org/abs/2610.39846" target="_blank">Paper</a>
          </div>
        </footer>
        """,
        sizing_mode="stretch_width",
    )


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------
def dashboard_view(
    task_id: str,
    country: str,
    requests_per_day: int,
    population_millions: int,
    dark: bool = False,
    origin: str | None = None,
) -> pn.Column:
    metrics = scenario_metrics(task_id, country, requests_per_day, population_millions)
    selected = metrics["selected"]
    selected_grid = metrics["selected_grid"]
    intensity = metrics["intensity"]
    year = metrics["year"]
    rank = metrics["rank"]
    energy_wh = metrics["energy_wh"]
    request_mg = metrics["request_mg"]
    personal_wh = metrics["personal_wh"]
    personal_g = metrics["personal_g"]
    population_mw = metrics["population_mw"]
    annual_twh = metrics["annual_twh"]
    headline = headline_banner(task_id, country, energy_wh, request_mg)
    kpis = kpi_strip(
        task_id,
        country,
        requests_per_day,
        population_millions,
        energy_wh,
        request_mg,
        personal_wh,
        personal_g,
        population_mw,
        annual_twh,
        selected,
        selected_grid,
    )

    frame = evidence_table(task_id, country)

    landscape = pn.GridBox(
        chart_card(
            energy_ladder_figure(task_id, country, dark=dark),
            "Task energy ladder",
            f"Wh per functional unit (bottom) and mgCO₂e on {country}'s grid (top) · selected task highlighted",
            "scale",
            ACCENT,
            chip=f"{fmt_num(intensity)} gCO₂e/kWh",
            anchor="tok-scale",
        ),
        chart_card(
            carbon_context_figure(task_id, country, dark=dark),
            "Grid carbon context",
            f"Operational carbon per request · bars: cleanest & dirtiest grids · strip: where {country} ranks ({rank} of {len(GRID)}, grid year {year})",
            "leaf",
            PURPLE,
            chip="operational",
            anchor="tok-carbon",
        ),
        ncols=2,
        css_classes=["tok-grid"],
        sizing_mode="stretch_width",
    )

    provenance = pn.GridBox(
        chart_card(
            evidence_figure(task_id, country, dark=dark),
            "Evidence behind this task",
            f"Harmonized estimates · Wh (bottom) and mgCO₂e on {country}'s grid (top) · hover for source and method",
            "layers",
            BLUE,
            chip=f"{len(frame)} estimate" + ("" if len(frame) == 1 else "s"),
            anchor="tok-evidence",
        ),
        chart_card(
            boundary_figure(dark=dark),
            "What estimates actually count",
            "Dataset-wide share of all published estimates covering each component · does not depend on task or grid",
            "grid",
            ORANGE,
            chip="dataset-wide",
            anchor="tok-boundary",
        ),
        ncols=2,
        css_classes=["tok-grid"],
        sizing_mode="stretch_width",
    )

    coverage = chart_card(
        coverage_figure(dark=dark),
        f"{TOP_SOURCE_NAME} supplies {TOP_SOURCE_SHARE:.0f}% of usable estimates",
        "Dataset-wide row counts by source and method · does not depend on task or grid · rows are not independent replication",
        "chart",
        BLUE,
        chip="dataset-wide",
        anchor="tok-concentration",
    )

    story = story_card(task_id, country)
    report = report_card(
        task_id, country, requests_per_day, population_millions, origin=origin
    )

    return pn.Column(
        headline,
        kpis,
        story,
        report,
        section_head(
            "Landscape",
            "Performance landscape",
            "How much energy a task takes, and what that means on different electricity grids.",
            "tok-landscape",
        ),
        landscape,
        section_head(
            "Provenance",
            "Measurement and evidence",
            "Trace each number back to a published estimate, a method and a boundary.",
            "tok-provenance",
        ),
        provenance,
        boundary_card(),
        section_head(
            "Concentration",
            "Who supplies the evidence?",
            "Row counts show where the database comes from — not how many independent experiments exist.",
            "tok-concentration-head",
        ),
        coverage,
        section_head(
            "Data",
            "Explore the rows",
            f"Every harmonized estimate behind the current task, with {country} grid carbon and a direct CSV export.",
            "tok-data",
        ),
        evidence_card(frame, task_id, country),
        css_classes=["tok-dashboard"],
        sizing_mode="stretch_width",
    )


# ---------------------------------------------------------------------------
# Per-session application
# ---------------------------------------------------------------------------
def _session_context():
    """Bokeh session context while Panel is building a session, else None."""
    try:
        curdoc = pn.state.curdoc
        if curdoc is not None and curdoc.session_context is not None:
            return curdoc.session_context
    except Exception:
        pass
    return None


class DashboardSession:
    """Widgets, handlers and template for one browser session.

    Panel serves a module-level template object to every visitor unchanged, so
    widget state — including FileDownload transfers — was shared across tabs
    and one click downloaded the report in every open session. Building the
    page in a factory that Panel calls once per session keeps filters, theme,
    share-link restore and downloads isolated per browser tab.
    """

    def __init__(self, session_context=None):
        self.task_selector = pn.widgets.Select(
            name="Inference task",
            options=TASK_OPTIONS,
            value="chat_short",
        )
        self.region_selector = pn.widgets.Select(
            name="Region",
            options=REGION_FILTER_OPTIONS,
            value=ALL_REGIONS_LABEL,
        )
        self.country_search = pn.widgets.TextInput(
            name="Find a grid",
            placeholder="Type a country name…",
            value="",
        )
        self.country_selector = pn.widgets.Select(
            name="Electricity grid",
            groups=GRID_REGION_GROUPS,
            value=DEFAULT_COUNTRY,
        )
        self.grid_filter_hint = pn.pane.HTML(
            "",
            sizing_mode="stretch_width",
            visible=False,
        )
        self.requests_slider = pn.widgets.IntSlider(
            name="Requests per person per day",
            start=1,
            end=500,
            value=20,
            step=1,
        )
        self.population_slider = pn.widgets.IntSlider(
            name="Population scale (millions)",
            start=1,
            end=1000,
            value=1,
            step=1,
        )
        self.reset_button = pn.widgets.Button(
            name="Reset scenario",
            button_type="default",
            sizing_mode="stretch_width",
            stylesheets=[RESET_BUTTON_CSS],
        )
        # Hidden per-session origin used for the QR/share link. It is filled
        # from the browser request before the template is assembled.
        self.report_origin = pn.widgets.TextInput(value="")
        self.dark_mode = pn.widgets.Toggle(value=False)
        self.theme_button = pn.widgets.Button(
            name="Dark mode",
            button_type="default",
            stylesheets=[THEME_BUTTON_CSS],
            css_classes=["tok-theme-btn"],
            width=118,
        )
        self.theme_button.js_on_click(code=_THEME_TOGGLE_JS)

        def _sidebar_report(task_id, country, requests, population, origin):
            return io.BytesIO(
                report_pdf_bytes(
                    task_id, country, requests, population, origin=origin or None
                )
            )

        self.sidebar_report_download = pn.widgets.FileDownload(
            callback=pn.bind(
                _sidebar_report,
                self.task_selector,
                self.country_selector,
                self.requests_slider,
                self.population_slider,
                self.report_origin,
            ),
            filename=report_filename("chat_short", DEFAULT_COUNTRY),
            label="Download PDF report",
            auto=True,
            sizing_mode="stretch_width",
            stylesheets=[SIDEBAR_REPORT_BUTTON_CSS],
        )

        self.theme_button.on_click(self.toggle_theme)
        self.reset_button.on_click(self.reset_scenario)
        self.task_selector.param.watch(self._sync_sidebar_report_filename, "value")
        self.country_selector.param.watch(self._sync_sidebar_report_filename, "value")
        self.region_selector.param.watch(self.refresh_grid_options, "value")
        self.country_search.param.watch(self.refresh_grid_options, "value_input")
        self.country_search.param.watch(self.refresh_grid_options, "value")

        context = session_context if session_context is not None else _session_context()
        if context is not None:
            self.apply_request_state(context)

        self.dashboard = pn.bind(
            dashboard_view,
            task_id=self.task_selector,
            country=self.country_selector,
            requests_per_day=self.requests_slider.param.value_throttled,
            population_millions=self.population_slider.param.value_throttled,
            dark=self.dark_mode.param.value,
            origin=self.report_origin.param.value,
        )
        self.header_status = pn.pane.HTML(
            '<div class="header-status"><span class="header-dot"></span>'
            "<b>v0.1.0</b> · open data</div>",
            sizing_mode="stretch_width",
        )
        self.main = pn.Column(
            shadow_css_bootstrap(),
            build_hero(),
            pn.panel(self.dashboard),
            build_footer(),
            css_classes=["tok-main"],
            sizing_mode="stretch_width",
        )
        self.template = pn.template.FastListTemplate(
            site="TokWatt",
            title="Inference Energy Intelligence",
            logo=LOGO,
            accent_base_color=ACCENT,
            background_color=CANVAS,
            header_background=INK,
            header_color="#FFFFFF",
            header=[self.header_status, self.theme_button],
            sidebar=[build_sidebar(self)],
            main=[self.main],
            main_layout=None,
            main_max_width="1600px",
            sidebar_width=292,
            theme="default",
            theme_toggle=False,
            busy_indicator=None,
            shadow=False,
        )
        self.template.config.raw_css.append(APP_CSS)

    def toggle_theme(self, event=None) -> None:
        self.dark_mode.value = not bool(self.dark_mode.value)
        self.theme_button.name = "Light mode" if self.dark_mode.value else "Dark mode"

    def _sync_sidebar_report_filename(self, *events) -> None:
        self.sidebar_report_download.filename = report_filename(
            self.task_selector.value, self.country_selector.value
        )

    def refresh_grid_options(self, *events) -> None:
        """Narrow the grouped grid picker by region filter and search text."""
        query = self.country_search.value_input or self.country_search.value or ""
        region = self.region_selector.value
        groups = filtered_grid_groups(region, query)
        term = query.strip()
        region_active = bool(region) and region != ALL_REGIONS_LABEL
        if not groups:
            self.country_selector.disabled = True
            self.grid_filter_hint.object = (
                '<div class="grid-filter-hint grid-filter-empty">'
                "No grids match — try another name or region.</div>"
            )
            self.grid_filter_hint.visible = True
            return
        current = self.country_selector.value
        matches = ordered_grid_matches(groups, term)
        self.country_selector.disabled = False
        self.country_selector.groups = groups
        if current in matches:
            if self.country_selector.value != current:
                self.country_selector.value = current
        else:
            self.country_selector.value = matches[0]
        if term or region_active:
            noun = "grid" if len(matches) == 1 else "grids"
            self.grid_filter_hint.object = (
                f'<div class="grid-filter-hint">{len(matches)} of {len(COUNTRIES)} '
                f"{noun} shown</div>"
            )
            self.grid_filter_hint.visible = True
        else:
            self.grid_filter_hint.object = ""
            self.grid_filter_hint.visible = False

    def reset_scenario(self, event=None) -> None:
        self.region_selector.value = ALL_REGIONS_LABEL
        self.country_search.value_input = ""
        self.country_search.value = ""
        self.refresh_grid_options()
        self.task_selector.value = "chat_short"
        self.country_selector.value = DEFAULT_COUNTRY
        self.requests_slider.value = 20
        self.population_slider.value = 1

    def apply_request_state(self, session_context) -> None:
        """Restore the theme cookie and share-link query parameters for this session."""
        try:
            request = session_context.request
        except Exception:
            return
        theme = "light"
        params: dict[str, str] = {}
        try:
            cookies = request.cookies or {}
            cookie_theme = str(cookies.get("tokwatt-theme", "") or "").strip().lower()
            if cookie_theme in ("dark", "light"):
                theme = cookie_theme
        except Exception:
            theme = "light"
        try:
            for key, values in (request.arguments or {}).items():
                value = values[0] if isinstance(values, (list, tuple)) and values else values
                if isinstance(value, bytes):
                    value = value.decode("utf-8", "replace")
                params[str(key)] = str(value)
        except Exception:
            params = {}
        try:
            origin = _origin_from_request(request)
            if origin:
                self.report_origin.value = origin
            self.dark_mode.value = theme == "dark"
            self.theme_button.name = "Light mode" if self.dark_mode.value else "Dark mode"
            # Clear any picker filters so a restored country is always visible.
            if self.region_selector.value != ALL_REGIONS_LABEL:
                self.region_selector.value = ALL_REGIONS_LABEL
            if self.country_search.value or self.country_search.value_input:
                self.country_search.value_input = ""
                self.country_search.value = ""
            self.refresh_grid_options()
            if params:
                task_value = params.get("task", "")
                grid_value = params.get("country", "")
                if task_value in TASK_LABELS:
                    self.task_selector.value = task_value
                if grid_value in COUNTRIES:
                    self.country_selector.value = grid_value
                if "requests" in params:
                    self.requests_slider.value = _initial_int(params, "requests", 20, 1, 500)
                if "population" in params:
                    self.population_slider.value = _initial_int(params, "population", 1, 1, 1000)
        except Exception:
            pass


def create_app() -> pn.template.FastListTemplate:
    """Build a fresh dashboard for one browser session (Panel function app)."""
    return DashboardSession().template


if pn.state.served:
    # ``python -m panel serve panel_dashboard/tokwatt_panel_dashboard.py`` runs
    # this script once per session, so each session gets its own dashboard
    # widgets; ``pn.serve(create_app)`` calls the factory once per session.
    create_app().servable()
