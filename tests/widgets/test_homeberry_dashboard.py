"""Tests for the fullscreen Homeberry dashboard widget."""

from datetime import UTC, datetime, timedelta

import pytest

from custom_components.geekmagic.htmldoc import CellContext, mdi_span
from custom_components.geekmagic.widgets import WIDGET_CLASSES, WidgetConfig
from custom_components.geekmagic.widgets.homeberry_dashboard import HomeberryDashboardWidget
from custom_components.geekmagic.widgets.state import EntityState, WidgetState
from custom_components.geekmagic.widgets.theme import DEFAULT_THEME

NOW = datetime(2026, 8, 11, 9, 42, tzinfo=UTC)
CTX = CellContext(width=240, height=240, slot_index=0, theme=DEFAULT_THEME)
WEATHER = "weather.forecast_home"
SCENE = "sensor.homeberry_runtime_active_scene"
CODEX = "sensor.codex_usage_codex_weekly_remaining"
INDOOR = "sensor.homeberry_runtime_indoor_temperature"
OUTDOOR = "sensor.homeberry_runtime_outdoor_temperature"
HEALTH = "sensor.homeberry_runtime_device_health"
CONNECTION = "sensor.homeberry_runtime_connection"
SCENE_CHIPS = [
    {"id": "movie", "label": "Movie", "icon": "movie-open", "color": "#D477FF"},
    {
        "id": "curtains_close",
        "label": "Close",
        "icon": "curtains-closed",
        "color": "#72849A",
    },
    {"id": "lunch", "label": "Lunch", "icon": "food", "color": "#F4A261"},
    {"id": "pause", "label": "Pause", "icon": "pause", "color": "#A9ADB5"},
]


def widget() -> HomeberryDashboardWidget:
    return HomeberryDashboardWidget(
        WidgetConfig(
            widget_type="homeberry_dashboard",
            entity_id=SCENE,
            options={
                "weather_entity_id": WEATHER,
                "scene_entity_id": SCENE,
                "indoor_temperature_entity_id": INDOOR,
                "outdoor_temperature_entity_id": OUTDOOR,
                "health_entity_id": HEALTH,
                "connection_entity_id": CONNECTION,
            },
        )
    )


def state(quota: str = "68", *, activity_state: str = "used", celebration=False) -> WidgetState:
    return WidgetState(
        entity=EntityState(
            SCENE,
            quota,
            {"secondary_reset_at": (NOW + timedelta(days=3, hours=5)).timestamp()},
        ),
        entities={
            WEATHER: EntityState(WEATHER, "partlycloudy", {"temperature": 20}),
            SCENE: EntityState(
                SCENE,
                "Pause",
                {
                    "active_scene_id": "pause",
                    "scene_chips": SCENE_CHIPS,
                    "thermal_guidance": {
                        "kind": "window_open",
                        "icon": "window-open-variant",
                        "until_at": (NOW + timedelta(hours=4, minutes=18)).isoformat(),
                        "all_day": False,
                        "target_temperature_c": 21,
                    },
                    "codex_weekly_activity": {
                        "state": activity_state,
                        "celebration_active": celebration,
                    },
                },
            ),
            INDOOR: EntityState(INDOOR, "22.4", {"quality": "measured", "fallback": False}),
            OUTDOOR: EntityState(OUTDOOR, "27.6", {"quality": "measured", "fallback": False}),
            HEALTH: EntityState(
                HEALTH,
                "0",
                {
                    "category_counts": {"battery": 0, "connectivity": 0, "other": 0},
                    "overall_severity": "healthy",
                },
            ),
            CONNECTION: EntityState(CONNECTION, "online", {}),
        },
        now=NOW,
    )


def test_dashboard_resolves_all_homeberry_glance_values():
    snapshot = widget().snapshot(state())

    assert snapshot.time_text == "09:42"
    assert snapshot.weekday_text == "TUE"
    assert snapshot.date_text == "11 AUG"
    assert [(item.label, item.value_text) for item in snapshot.temperatures] == [
        ("OUT", "28°"),
        ("IN", "22°"),
    ]
    assert snapshot.weather_condition == "partlycloudy"
    assert [chip.scene_id for chip in snapshot.scene_chips] == [
        "movie",
        "curtains_close",
        "lunch",
        "pause",
    ]


def test_dashboard_declares_all_entity_dependencies():
    assert widget().get_entities() == [
        SCENE,
        WEATHER,
        SCENE,
        INDOOR,
        OUTDOOR,
        HEALTH,
        CONNECTION,
    ]


def test_offline_runtime_replaces_generic_unknowns_with_recovery_diagnosis():
    current = state()
    current.entities[CONNECTION] = EntityState(CONNECTION, "offline", {})
    for entity_id in (SCENE, INDOOR, OUTDOOR, HEALTH):
        current.entities[entity_id] = EntityState(entity_id, "unavailable", {})

    snapshot = widget().snapshot(current)
    html = widget().render_html(CTX, current)

    assert snapshot.runtime_connection == "offline"
    assert [item.value_text for item in snapshot.temperatures] == ["--°", "--°"]
    assert snapshot.scene_chips == ()
    assert "HOMEBERRY OFFLINE" in html
    assert "WI-FI / MQTT · RECONNECTING" in html
    assert "NETWORK" in html and "OFFLINE" in html
    assert "NO SCENE DATA" not in html
    assert "STATUS" not in html and "UNKNOWN" not in html


def test_unknown_runtime_connection_explains_that_homeberry_is_pending():
    current = state()
    current.entities.pop(CONNECTION)

    snapshot = widget().snapshot(current)
    html = widget().render_html(CTX, current)

    assert snapshot.runtime_connection == "unknown"
    assert "CONNECTION UNKNOWN" in html
    assert "WAITING FOR HOMEBERRY" in html


def test_dashboard_renders_home_state_without_coding_dependency():
    current = state()
    from dataclasses import replace

    current = replace(current, entity=None)
    html = widget().render_html(CTX, current)
    assert "09:42" in html and "TUE 11 AUG" in html
    assert "OUT" in html and "28°" in html and "IN" in html and "22°" in html
    assert "hbd-weather-art" in html
    assert "Pause" in html and "Lunch" in html and "Close" in html
    assert "WINDOW" in html and "OPEN" in html
    assert "68%" not in html and "CODEX" not in html and "RESET!!" not in html
    assert "codex" not in " ".join(widget().get_entities())
    assert not widget().is_animated()


@pytest.mark.parametrize(
    ("outdoor", "indoor", "outlined_labels"),
    [
        (27.6, 22.4, {"OUT"}),
        (18.2, 23.1, {"IN"}),
        (22.4, 22.3, set()),
    ],
)
def test_hottest_displayed_temperature_labels_are_outlined(outdoor, indoor, outlined_labels):
    current = state()
    current.entities[OUTDOOR] = EntityState(OUTDOOR, str(outdoor), {})
    current.entities[INDOOR] = EntityState(INDOOR, str(indoor), {})

    snapshot = widget().snapshot(current)
    assert {item.label for item in snapshot.temperatures if item.is_hottest} == (outlined_labels)

    html = widget().render_html(CTX, current)
    for label in ("OUT", "IN"):
        class_name = (
            "hbd-temperature-label hbd-temperature-hottest"
            if label in outlined_labels
            else "hbd-temperature-label"
        )
        assert f'<span class="{class_name}">{label}</span>' in html
    assert "hbd-temperature-value hbd-temperature-hottest" not in html
    assert ".hbd-temperature-hottest{color:#F5F7FA;background:#E5484D;" in html


@pytest.mark.parametrize(
    "missing_entities",
    [
        (INDOOR,),
        (OUTDOOR,),
        (INDOOR, OUTDOOR),
    ],
)
def test_unavailable_temperatures_do_not_receive_hotter_underlines(
    missing_entities,
):
    current = state()
    for entity_id in missing_entities:
        current.entities.pop(entity_id)

    snapshot = widget().snapshot(current)

    assert not any(item.is_hottest for item in snapshot.temperatures)


def test_widget_is_registered():
    assert WIDGET_CLASSES["homeberry_dashboard"] is HomeberryDashboardWidget


def test_missing_scene_metadata_is_explicitly_unavailable():
    current = state()
    current.entities[SCENE] = EntityState(SCENE, "Movie", {"active_scene_id": "movie"})

    html = widget().render_html(CTX, current)

    assert "NO SCENE DATA" in html
    assert mdi_span("alert-circle-outline", "hbd-chip-icon") in html


def test_missing_homeberry_temperatures_are_explicitly_unavailable():
    current = state()
    current.entities.pop(INDOOR)
    current.entities.pop(OUTDOOR)

    html = widget().render_html(CTX, current)

    assert html.count("--°") == 2


def test_fallback_temperature_has_question_mark_provenance():
    current = state()
    current.entities[OUTDOOR] = EntityState(
        OUTDOOR, "28.8", {"quality": "estimated", "fallback": True}
    )

    snapshot = widget().snapshot(current)

    assert snapshot.temperatures[0].label == "OUT?"
    html = widget().render_html(CTX, current)
    assert "OUT?" in html
    assert "width:max-content;min-width:30px" in html
    assert "padding:0 7px" in html


def test_health_chips_reserve_scene_width_and_show_category_counts():
    current = state()
    current.entities[HEALTH] = EntityState(
        HEALTH,
        "3",
        {
            "category_counts": {"battery": 1, "connectivity": 2, "other": 0},
            "overall_severity": "critical",
            "category_severity": {
                "battery": "critical",
                "connectivity": "warning",
                "other": "healthy",
            },
        },
    )

    html = widget().render_html(CTX, current)

    assert mdi_span("battery-alert", "hbd-chip-icon") in html
    assert mdi_span("wifi-alert", "hbd-chip-icon") in html
    assert "#E5484D" in html
    assert html.index('class="hbd-scene-lane"') < html.index('class="hbd-health-lane"')
    assert ".hbd-health-lane{justify-content:flex-end;margin-left:auto" in html


def test_health_chip_expands_into_available_right_side_space():
    current = state()
    current.entities[SCENE].attributes["scene_chips"] = [SCENE_CHIPS[-1]]
    current.entities[HEALTH] = EntityState(
        HEALTH,
        "1",
        {
            "category_counts": {"battery": 1, "connectivity": 0, "other": 0},
            "category_severity": {
                "battery": "warning",
                "connectivity": "healthy",
                "other": "healthy",
            },
        },
    )

    html = widget().render_html(CTX, current)

    assert "hbd-health-chip hbd-health-chip-expanded" in html
    assert '<span class="hbd-health-label">BATTERY</span>' in html
    assert html.index("Pause") < html.index("BATTERY")


def test_health_chip_names_the_device_and_problem_when_published():
    current = state()
    current.entities[SCENE].attributes["scene_chips"] = [SCENE_CHIPS[-1]]
    current.entities[HEALTH] = EntityState(
        HEALTH,
        "1",
        {
            "category_counts": {"battery": 0, "connectivity": 0, "other": 1},
            "category_severity": {
                "battery": "healthy",
                "connectivity": "healthy",
                "other": "warning",
            },
            "top_issues": [
                {
                    "asset_id": "device.temp",
                    "display_name": "Temp",
                    "category": "other",
                    "short_label": "Temp STALE",
                    "summary": "Temp: Data age is unknown",
                }
            ],
        },
    )

    html = widget().render_html(CTX, current)
    body = html.split("</style>", 1)[1]

    assert '<span class="hbd-health-label">TEMP STALE</span>' in body
    assert "OTHER" not in body
    assert '<span class="hbd-health-count">1</span>' not in body
    assert html.index("Pause") < html.index("TEMP STALE")


def test_health_chip_names_all_devices_when_they_share_a_warning():
    current = state()
    current.entities[SCENE].attributes["scene_chips"] = [SCENE_CHIPS[-1]]
    current.entities[HEALTH] = EntityState(
        HEALTH,
        "2",
        {
            "category_counts": {"battery": 0, "connectivity": 0, "other": 2},
            "category_severity": {
                "battery": "healthy",
                "connectivity": "healthy",
                "other": "warning",
            },
            "top_issues": [
                {"category": "other", "short_label": "Rad STALE"},
                {"category": "other", "short_label": "Temp STALE"},
            ],
        },
    )

    body = widget().render_html(CTX, current).split("</style>", 1)[1]

    assert '<span class="hbd-health-label">RAD + TEMP STALE</span>' in body
    assert '<span class="hbd-health-count">2</span>' not in body


def test_health_chips_collapse_to_icon_and_count_when_row_is_full():
    current = state()
    current.entities[HEALTH] = EntityState(
        HEALTH,
        "6",
        {
            "category_counts": {"battery": 1, "connectivity": 2, "other": 3},
            "category_severity": {
                "battery": "critical",
                "connectivity": "warning",
                "other": "warning",
            },
        },
    )

    html = widget().render_html(CTX, current)

    body = html.split("</style>", 1)[1]
    assert "hbd-health-chip-expanded" not in body
    assert '<span class="hbd-health-label">' not in body
    assert "+3" in body


def test_compact_thermal_guidance_variants_render_semantic_icons_and_text():
    cases = [
        (
            "window_open",
            "window-open-variant",
            ("WINDOW", "OPEN", "UNTIL", "2PM"),
            NOW.replace(hour=14, minute=0),
        ),
        ("window_closed", "window-closed-variant", ("WINDOW", "CLOSED"), None),
        ("heating", "radiator", ("HEATING", "TO 21°"), None),
        ("holding", "thermostat", ("HOLDING", "AT 21°"), None),
        (
            "heating_off",
            "radiator-off",
            ("HEATING", "OFF", "UNTIL", "2:30AM"),
            NOW.replace(hour=2, minute=30),
        ),
    ]
    for kind, icon, expected_parts, until_at in cases:
        current = state()
        current.entities[SCENE].attributes["thermal_guidance"] = {
            "kind": kind,
            "icon": icon,
            "until_at": None if until_at is None else until_at.isoformat(),
            "all_day": False,
            "target_temperature_c": 21,
        }

        html = widget().render_html(CTX, current)

        for expected in expected_parts:
            assert f"<span>{expected}</span>" in html
        assert mdi_span(icon, "hbd-guidance-icon") in html


def test_all_day_window_guidance_uses_compact_copy():
    current = state()
    current.entities[SCENE].attributes["thermal_guidance"]["all_day"] = True

    html = widget().render_html(CTX, current)

    assert '<span class="hbd-guidance-primary"><span>WINDOW</span><span>OPEN</span>' in html
    assert '<span class="hbd-guidance-detail"><span>ALL</span><span>DAY</span>' in html


def test_closed_window_guidance_shows_forecast_reopening_time():
    current = state()
    current.entities[SCENE].attributes["thermal_guidance"] = {
        "kind": "window_closed",
        "icon": "window-closed-variant",
        "until_at": NOW.replace(hour=23, minute=0).isoformat(),
        "all_day": False,
        "target_temperature_c": 21,
    }

    html = widget().render_html(CTX, current)

    assert '<span class="hbd-guidance-stacked-copy"><span>WINDOW CLOSED</span>' in html
    assert "<span>UNTIL 11PM</span>" in html
    assert "hbd-guidance-stacked" in html


def test_primary_scene_is_read_from_the_renderer_primary_entity():
    from dataclasses import replace

    sample = state()
    scene = sample.entities[SCENE]
    additional = {key: value for key, value in sample.entities.items() if key != SCENE}
    snapshot = widget().snapshot(replace(sample, entity=scene, entities=additional))
    assert [chip.scene_id for chip in snapshot.scene_chips] == [chip["id"] for chip in SCENE_CHIPS]
    assert snapshot.thermal_guidance.kind == "window_open"
