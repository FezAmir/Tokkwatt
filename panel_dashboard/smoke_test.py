"""Headless smoke test for the standalone TokWatt Panel dashboard.

Run from this folder::

    python smoke_test.py

It exercises the dashboard for every task and grid, checks the selected-task
CSV download, the light/dark figure palettes, the share link, QR code and PDF
report, the per-session state restore and verifies the key data tables are
present. No browser is needed.
"""

from __future__ import annotations

import base64
import re
import warnings

warnings.filterwarnings("ignore")

import panel as pn  # noqa: E402

from tokwatt_panel_dashboard import (  # noqa: E402
    ALL_REGIONS_LABEL,
    COUNTRIES,
    DEFAULT_COUNTRY,
    DEFAULTS,
    ESTIMATES,
    GRID,
    GRID_REGION_GROUPS,
    REGION_FILTER_OPTIONS,
    TASK_LABELS,
    DashboardSession,
    carbon_context_figure,
    chart_colors,
    coverage_figure,
    create_app,
    dashboard_view,
    energy_ladder_figure,
    evidence_csv,
    evidence_table,
    filtered_grid_groups,
    fmt_carbon,
    grid_intensity,
    grid_rank,
    grid_rank_phrase,
    headline_banner,
    ordered_grid_matches,
    ordinal,
    qr_data_uri,
    report_card,
    report_filename,
    report_pdf_bytes,
    scenario_share_url,
    story_card,
)


def main() -> None:
    assert len(ESTIMATES) == 134, f"expected 134 estimates, got {len(ESTIMATES)}"
    assert len(DEFAULTS) == 19, f"expected 19 task defaults, got {len(DEFAULTS)}"
    assert len(COUNTRIES) == 220, f"expected 220 grids, got {len(COUNTRIES)}"

    views = 0
    for task_id in TASK_LABELS:
        view = dashboard_view(task_id, DEFAULT_COUNTRY, 20, 1)
        assert isinstance(view, pn.Column)
        views += 1

    for country in COUNTRIES:
        view = dashboard_view("chat_short", country, 1, 1)
        assert isinstance(view, pn.Column)
        views += 1

    # Extreme scenario: one billion people, 500 video requests each per day.
    dashboard_view("video_generation", DEFAULT_COUNTRY, 500, 1000)
    views += 1

    table = evidence_table("chat_short")
    assert not table.empty
    assert list(table.columns) == [
        "ID",
        "Source",
        "Model or system",
        "Method",
        "Reported Wh",
        "Factor",
        "Harmonized Wh",
        f"CO₂e mg ({DEFAULT_COUNTRY})",
        "Reference set",
        "Functional unit",
    ]

    # Grid changes must propagate into the carbon column and the view outputs.
    france = evidence_table("chat_short", "France")
    nigeria = evidence_table("chat_short", DEFAULT_COUNTRY)
    assert (fr_vals := france["CO₂e mg (France)"]).gt(0).all()
    assert (ng_vals := nigeria[f"CO₂e mg ({DEFAULT_COUNTRY})"]).gt(0).all()
    assert fr_vals.iloc[0] < ng_vals.iloc[0]

    payload = evidence_csv("chat_short")
    assert payload.decode("utf-8-sig").startswith("ID,")
    assert payload.decode("utf-8-sig").count("\n") >= len(table)

    assert GRID["carbon_intensity_gco2e_per_kwh"].between(0, 1500).all()

    # Live headline and three-beat story react to task/grid and survive zero-carbon grids.
    def request_energy(task_id: str) -> float:
        return float(
            DEFAULTS.loc[DEFAULTS["task_id"].eq(task_id), "central_wh"].iloc[0]
        )

    energy = request_energy("extractive_qa")
    request_mg = energy * grid_intensity("Djibouti")
    djibouti_headline = headline_banner(
        "extractive_qa", "Djibouti", energy, request_mg
    ).object
    assert "Extractive question answering" in djibouti_headline
    assert fmt_carbon(request_mg) in djibouti_headline
    assert "Live headline" in djibouti_headline
    assert "headline-chip" not in djibouti_headline
    assert "requests/person/day" not in djibouti_headline

    energy_fr = request_energy("extractive_qa")
    request_mg_fr = energy_fr * grid_intensity("France")
    france_headline = headline_banner(
        "extractive_qa", "France", energy_fr, request_mg_fr
    ).object
    assert france_headline != djibouti_headline
    assert fmt_carbon(request_mg_fr) in france_headline

    zero = request_energy("chat_short") * grid_intensity("Central African Republic")
    zero_headline = headline_banner(
        "chat_short", "Central African Republic", request_energy("chat_short"), zero
    ).object
    assert "zero-carbon" in zero_headline

    story_html = story_card("extractive_qa", "Djibouti").object
    for beat in ("01 · Context", "02 · Conflict", "03 · Resolution"):
        assert beat in story_html
    assert "reported range and source count" in story_html

    # Decluttered layout: one highlighted KPI, no micro-badge chips, no hero dataset aside.
    view = dashboard_view("chat_short", DEFAULT_COUNTRY, 20, 1)
    kpi_html = view[1].object
    assert kpi_html.count("kpi-highlight") == 1
    assert "kpi-chip" not in kpi_html
    assert "kpi-foot" not in kpi_html

    coverage = coverage_figure()
    assert any("% of rows" in (a.text or "") for a in coverage.layout.annotations)
    ladder = energy_ladder_figure("extractive_qa", "Djibouti")
    # Grid carbon context: bars plus the where-does-your-grid-rank strip.
    context = carbon_context_figure("chat_short", "Nigeria")
    assert context.layout.height == 430
    assert [trace.name for trace in context.data] == [
        "Cleanest and dirtiest grids",
        "All grid records",
        "Selected grid",
    ]
    strip = context.data[1]
    assert len(strip.x) == 40 and int(round(sum(strip.y))) == len(GRID)
    marker = context.data[2]
    expected_mg = request_energy("chat_short") * grid_intensity("Nigeria")
    assert abs(float(marker.x[0]) - expected_mg) < 1e-9
    assert any(
        "Where does your grid rank?" in (a.text or "")
        and "106th cleanest of 220" in (a.text or "")
        for a in context.layout.annotations
    )
    zero_context = carbon_context_figure("chat_short", "Central African Republic")
    assert "cleanest of 220 grid records" in zero_context.layout.annotations[0].text
    assert "1st" not in zero_context.layout.annotations[0].text
    assert grid_rank("Central African Republic") == 1
    assert grid_rank_phrase("Nigeria") == "the 106th cleanest of 220 grid records"
    assert [ordinal(n) for n in (1, 2, 3, 4, 11, 12, 13, 21, 22, 23, 111)] == [
        "1st", "2nd", "3rd", "4th", "11th", "12th", "13th", "21st", "22nd", "23rd", "111th",
    ]

    # Grouped, searchable grid picker data.
    assert len(GRID_REGION_GROUPS) == 6
    assert sum(len(v) for v in GRID_REGION_GROUPS.values()) == len(COUNTRIES) == 220
    assert REGION_FILTER_OPTIONS[0] == ALL_REGIONS_LABEL
    assert len(GRID_REGION_GROUPS["Regional aggregates"]) == 8
    europe = filtered_grid_groups("Europe")
    assert list(europe) == ["Europe"] and "France" in europe["Europe"]
    assert filtered_grid_groups("Europe", "fra") == {"Europe": ["France"]}
    assert filtered_grid_groups("Oceania", "zzz") == {}
    assert ordered_grid_matches(filtered_grid_groups("All regions", "ger"), "ger")[0] == "Germany"
    united = ordered_grid_matches(filtered_grid_groups("All regions", "united"), "united")
    assert united[0].startswith("United") and "United States" in united
    assert sorted(ordered_grid_matches(filtered_grid_groups("All regions"), "")) == COUNTRIES

    assert sum(1 for trace in ladder.data if trace.name == "Selected task") == 1
    assert sum(1 for trace in ladder.data if trace.name == "Task reference") == 1

    # Light/dark palettes: the theme toggle re-renders Plotly figures server-side.
    light_colors = chart_colors(False)
    dark_colors = chart_colors(True)
    assert light_colors["text"] != dark_colors["text"]
    assert light_colors["grid"] != dark_colors["grid"]
    ladder_dark = energy_ladder_figure("extractive_qa", "Djibouti", dark=True)
    assert ladder.layout.font.color == light_colors["ink"]
    assert ladder_dark.layout.font.color == dark_colors["ink"]
    assert ladder.layout.xaxis.gridcolor == light_colors["grid"]
    assert ladder_dark.layout.xaxis.gridcolor == dark_colors["grid"]
    assert ladder.layout.hoverlabel.bgcolor != ladder_dark.layout.hoverlabel.bgcolor
    dark_selected = next(t for t in ladder_dark.data if t.name == "Selected task")
    assert dark_selected.marker.color == dark_colors["accent"]
    coverage_dark = coverage_figure(dark=True)
    assert coverage_dark.layout.font.color == dark_colors["ink"]
    dark_view = dashboard_view("chat_short", DEFAULT_COUNTRY, 20, 1, dark=True)
    assert isinstance(dark_view, pn.Column)
    assert len(view) == 13 and len(dark_view) == 13

    # Share link, QR code and country report card.
    share = scenario_share_url(
        "video_generation",
        "Central African Republic",
        100,
        50,
        origin="http://example.test:5031",
    )
    assert share == (
        "http://example.test:5031/?task=video_generation"
        "&country=Central+African+Republic&requests=100&population=50"
    )
    named_route = scenario_share_url(
        "chat_short", "Nigeria", 20, 1,
        origin="http://example.test:5033/tokwatt_panel_dashboard",
    )
    assert named_route == (
        "http://example.test:5033/tokwatt_panel_dashboard"
        "?task=chat_short&country=Nigeria&requests=20&population=1"
    )
    assert report_filename("video_generation", "France") == (
        "tokwatt_france_video_generation_report.pdf"
    )
    assert report_filename("chat_short", "Central African Republic") == (
        "tokwatt_central_african_republic_chat_short_report.pdf"
    )
    qr_uri = qr_data_uri(share)
    assert qr_uri.startswith("data:image/png;base64,")
    qr_bytes = base64.b64decode(qr_uri.split(",", 1)[1])
    assert qr_bytes.startswith(b"\x89PNG\r\n\x1a\n") and len(qr_bytes) > 500

    card = report_card(
        "chat_short", DEFAULT_COUNTRY, 20, 1, origin="http://example.test:5031"
    )
    card_html = card[0].object
    assert "tok-report" in card_html
    assert "data:image/png;base64," in card_html
    assert "http://localhost:5006" not in card_html  # custom origin is used
    assert (
        "http://example.test:5031/?task=chat_short&amp;country=Nigeria"
        "&amp;requests=20&amp;population=1"
    ) in card_html
    card_downloads = [w for w in card[1] if isinstance(w, pn.widgets.FileDownload)]
    assert len(card_downloads) == 1
    assert card_downloads[0].auto is True
    assert card_downloads[0].filename == report_filename("chat_short", DEFAULT_COUNTRY)
    # The rendered dashboard places the report card right after the story card.
    assert "tok-report" in view[3][0].object

    # PDF report: valid, 4 pages, cached, and carries the share link.
    pdf = report_pdf_bytes(
        "chat_short", DEFAULT_COUNTRY, 20, 1, origin="http://example.test:5031"
    )
    assert pdf.startswith(b"%PDF-") and pdf.rstrip().endswith(b"%%EOF")
    page_count = len(re.findall(rb"/Type\s*/Page\b", pdf))
    assert page_count == 4, f"expected 4 PDF pages, got {page_count}"
    assert len(pdf) > 60_000
    cached_pdf = report_pdf_bytes(
        "chat_short", DEFAULT_COUNTRY, 20, 1, origin="http://example.test:5031"
    )
    assert cached_pdf is pdf
    zero_pdf = report_pdf_bytes(
        "video_generation",
        "Central African Republic",
        500,
        1000,
        origin="http://example.test:5031",
    )
    assert zero_pdf.startswith(b"%PDF-")
    assert len(re.findall(rb"/Type\s*/Page\b", zero_pdf)) == 4
    assert zero_pdf != pdf

    # Per-session restore from a shared query string + theme cookie.
    class _FakeRequest:
        def __init__(self, cookies, arguments, host="example.test:5031"):
            self.cookies = cookies
            self.arguments = arguments
            self.headers = {"Host": host, "X-Forwarded-Proto": "http"}
            self.protocol = "http"
            self.host = host

    class _FakeSessionContext:
        def __init__(self, request):
            self.request = request

    session = DashboardSession(
        _FakeSessionContext(
            _FakeRequest(
                {"tokwatt-theme": "dark"},
                {
                    "task": [b"video_generation"],
                    "country": [b"France"],
                    "requests": [b"100"],
                    "population": [b"50"],
                },
            )
        )
    )
    assert session.task_selector.value == "video_generation"
    assert session.country_selector.value == "France"
    assert session.requests_slider.value == 100
    assert session.population_slider.value == 50
    assert session.dark_mode.value is True
    assert session.theme_button.name == "Light mode"
    assert session.report_origin.value == "http://example.test:5031"
    assert session.sidebar_report_download.filename == report_filename(
        "video_generation", "France"
    )
    assert session.template is not DashboardSession().template

    # A second session with its own link stays completely independent.
    other = DashboardSession(
        _FakeSessionContext(
            _FakeRequest(
                {},
                {
                    "task": [b"extractive_qa"],
                    "country": [b"Brazil"],
                    "requests": [b"5"],
                    "population": [b"10"],
                },
            )
        )
    )
    assert other.task_selector.value == "extractive_qa"
    assert other.country_selector.value == "Brazil"
    assert other.dark_mode.value is False
    assert session.task_selector.value == "video_generation"
    assert session.country_selector.value == "France"
    assert session.population_slider.value == 50

    # Grouped picker filters: region narrows, search narrows and auto-selects,
    # no-match disables only that session's picker, reset restores everything.
    session.country_search.value_input = "germ"
    session.country_search.value = "germ"
    session.refresh_grid_options()
    assert session.country_selector.value == "Germany"
    assert list(session.country_selector.groups) == ["Europe"]
    assert "1 of 220 grid shown" in session.grid_filter_hint.object
    assert session.grid_filter_hint.visible is True
    assert other.country_selector.value == "Brazil" and other.country_search.value == ""

    session.country_search.value_input = ""
    session.country_search.value = ""
    session.region_selector.value = "Europe"
    session.refresh_grid_options()
    assert session.country_selector.value == "Germany"
    assert len(session.country_selector.groups["Europe"]) == 41
    assert "41 of 220 grids shown" in session.grid_filter_hint.object

    session.region_selector.value = "Asia"
    session.refresh_grid_options()
    assert session.country_selector.value == "Afghanistan"
    assert list(session.country_selector.groups) == ["Asia"]
    session.country_search.value_input = "zzz"
    session.country_search.value = "zzz"
    session.refresh_grid_options()
    assert session.country_selector.disabled is True
    assert "No grids match" in session.grid_filter_hint.object
    assert session.country_selector.value == "Afghanistan"  # last valid selection kept

    session.reset_scenario()
    assert session.task_selector.value == "chat_short"
    assert session.country_selector.value == DEFAULT_COUNTRY
    assert session.requests_slider.value == 20 and session.population_slider.value == 1
    assert session.region_selector.value == ALL_REGIONS_LABEL
    assert session.country_search.value == "" and session.country_search.value_input == ""
    assert session.country_selector.disabled is False
    assert session.grid_filter_hint.visible is False
    assert session.country_selector.groups == GRID_REGION_GROUPS
    assert session.sidebar_report_download.filename == report_filename(
        "chat_short", DEFAULT_COUNTRY
    )

    # Invalid parameters fall back safely and are clamped to slider bounds.
    fallback = DashboardSession(
        _FakeSessionContext(
            _FakeRequest(
                {},
                {
                    "task": [b"not_a_task"],
                    "country": [b"Atlantis"],
                    "requests": [b"9999"],
                    "population": [b"nope"],
                },
            )
        )
    )
    assert fallback.task_selector.value == "chat_short"
    assert fallback.country_selector.value == DEFAULT_COUNTRY
    assert fallback.requests_slider.value == 500
    assert fallback.population_slider.value == 1
    assert fallback.dark_mode.value is False
    assert fallback.theme_button.name == "Dark mode"

    # ``create_app`` is the per-session function app handed to ``pn.serve`` and
    # ``panel serve``; every call must return a fresh template instance.
    app_one = create_app()
    app_two = create_app()
    assert isinstance(app_one, pn.template.FastListTemplate)
    assert app_one is not app_two

    print(
        f"OK: {views} dashboard views, {len(table)} evidence rows, "
        f"{len(payload)} CSV bytes, {len(pdf)} PDF bytes ({page_count} pages), "
        f"{len(GRID_REGION_GROUPS)} grid groups"
    )


if __name__ == "__main__":
    main()
