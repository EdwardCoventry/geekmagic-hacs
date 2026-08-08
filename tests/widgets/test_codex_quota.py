"""Tests for the purpose-built Codex weekly remaining-quota widget."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from custom_components.geekmagic.render_context import RenderContext
from custom_components.geekmagic.renderer import Renderer
from custom_components.geekmagic.widgets import WIDGET_CLASSES, WIDGET_TYPE_SCHEMAS
from custom_components.geekmagic.widgets.base import WidgetConfig
from custom_components.geekmagic.widgets.codex_quota import (
    CRITICAL_RED,
    EMPTY_RING,
    HEALTHY_GREEN,
    TRACK,
    WARNING_AMBER,
    CodexQuotaDisplay,
    CodexQuotaWidget,
    QuotaMode,
    build_quota_snapshot,
    color_for_mode,
    format_reset_countdown,
    parse_remaining_percent,
    quota_mode,
    resolve_reset_at,
    seconds_until,
)
from custom_components.geekmagic.widgets.state import EntityState, WidgetState
from custom_components.geekmagic.widgets.theme import get_theme

NOW = datetime(2026, 8, 8, 12, 0, tzinfo=UTC)


def entity(state: str, **attributes: object) -> EntityState:
    """Build a minimal weekly-remaining entity snapshot."""
    return EntityState("sensor.codex_usage_codex_weekly_remaining", state, attributes)


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        ("100", 100),
        ("18", 18),
        ("5.4", 5),
        ("0", 0),
        ("120", 100),
        ("-4", 0),
        ("unknown", None),
        ("unavailable", None),
        ("not-a-number", None),
    ],
)
def test_parse_remaining_percent(state: str, expected: int | None) -> None:
    """Parse, round, and clamp the already-remaining state without inversion."""
    assert parse_remaining_percent(entity(state)) == expected


def test_parse_remaining_percent_none_entity() -> None:
    """A missing entity is unavailable."""
    assert parse_remaining_percent(None) is None


@pytest.mark.parametrize(
    ("remaining", "mode", "color"),
    [
        (100, QuotaMode.FULL, HEALTHY_GREEN),
        (99, QuotaMode.HEALTHY, HEALTHY_GREEN),
        (21, QuotaMode.HEALTHY, HEALTHY_GREEN),
        (20, QuotaMode.WARNING, WARNING_AMBER),
        (6, QuotaMode.WARNING, WARNING_AMBER),
        (5, QuotaMode.CRITICAL, CRITICAL_RED),
        (1, QuotaMode.CRITICAL, CRITICAL_RED),
        (0, QuotaMode.EMPTY, EMPTY_RING),
        (None, QuotaMode.UNAVAILABLE, EMPTY_RING),
    ],
)
def test_threshold_mapping(
    remaining: int | None, mode: QuotaMode, color: tuple[int, int, int]
) -> None:
    """Map exact remaining thresholds to modes and colors."""
    assert quota_mode(remaining) is mode
    assert color_for_mode(mode) == color


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [
        (604800, "7d 0h"),
        (136800, "1d 14h"),
        (86400, "1d 0h"),
        (86399, "23h 59m"),
        (11520, "3h 12m"),
        (3600, "1h 00m"),
        (3599, "59m 59s"),
        (2601, "43m 21s"),
        (129, "2m 09s"),
        (0, "0m 00s"),
        (-4, "0m 00s"),
        (None, "--"),
    ],
)
def test_countdown_boundaries(seconds: int | None, expected: str) -> None:
    """Use exact day/hour/second formatting boundaries."""
    assert format_reset_countdown(seconds) == expected


def test_resolve_numeric_reset_at() -> None:
    """Prefer a numeric absolute reset epoch and return an aware datetime."""
    expected = NOW + timedelta(hours=2)
    actual = resolve_reset_at(entity("50", secondary_reset_at=expected.timestamp()), NOW)
    assert actual == expected
    assert actual is not None and actual.tzinfo is not None


def test_resolve_numeric_string_reset_at() -> None:
    """Accept a numeric-string absolute reset epoch."""
    expected = NOW + timedelta(minutes=30)
    assert (
        resolve_reset_at(entity("50", secondary_reset_at=str(expected.timestamp())), NOW)
        == expected
    )


def test_resolve_captured_at_relative_fallback() -> None:
    """Anchor relative reset seconds to captured_at, never render time."""
    captured = NOW - timedelta(minutes=5)
    actual = resolve_reset_at(
        entity("50", secondary_reset_after_seconds=3600, captured_at=captured.isoformat()), NOW
    )
    assert actual == captured + timedelta(hours=1)
    assert actual is not None and actual.tzinfo is not None


@pytest.mark.parametrize(
    "attributes",
    [
        {"secondary_reset_at": "invalid"},
        {"secondary_reset_after_seconds": 60},
        {"secondary_reset_after_seconds": "invalid", "captured_at": NOW.isoformat()},
        {"captured_at": NOW.isoformat()},
    ],
)
def test_invalid_reset_data_returns_none(attributes: dict[str, object]) -> None:
    """Invalid or stale relative data does not create a moving deadline."""
    assert resolve_reset_at(entity("50", **attributes), NOW) is None


def test_seconds_until_clamps_elapsed_deadline() -> None:
    """Elapsed deadlines display zero rather than negative time."""
    assert seconds_until(NOW - timedelta(seconds=1), NOW) == 0
    assert seconds_until(None, NOW) is None


class RecordingContext:
    """Small drawing recorder for geometry and content assertions."""

    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def draw_rect(self, rect, fill=None, outline=None, width=1) -> None:
        self.calls.append(("rect", rect, fill, outline, width))

    def draw_ring_gauge(self, center, radius, percent, color, background, width) -> None:
        self.calls.append(("ring", center, radius, percent, color, background, width))

    def draw_ellipse(self, rect, fill=None, outline=None, width=1) -> None:
        self.calls.append(("ellipse", rect, fill, outline, width))

    def fit_text(self, text, max_width=None, max_height=None, bold=False):
        self.calls.append(("fit", text, max_width, max_height, bold))
        return object()

    def get_text_size(self, text, font=None) -> tuple[int, int]:
        return len(text) * 10, 16

    def draw_text(self, text, position, font=None, color=None, anchor=None) -> None:
        self.calls.append(("text", text, position, color, anchor))

    def draw_icon(self, name, position, size=16, color=None) -> None:
        self.calls.append(("icon", name, position, size, color))


def render_calls(remaining: str, *, frame: int = 0) -> list[tuple]:
    """Render one mode into a recording context."""
    snapshot = build_quota_snapshot(
        entity(remaining, secondary_reset_at=(NOW + timedelta(seconds=2601)).timestamp()), NOW
    )
    context = RecordingContext()
    CodexQuotaDisplay(snapshot, frame).render(context, 0, 0, 240, 240)  # type: ignore[arg-type]
    return context.calls


def texts(calls: list[tuple]) -> list[str]:
    """Extract all rendered text strings."""
    return [call[1] for call in calls if call[0] == "text"]


def test_full_frame_a_geometry_and_footer() -> None:
    """Full frame A is a full green percentage ring plus countdown footer."""
    calls = render_calls("100", frame=0)
    assert ("ring", (120, 104), 82, 100, HEALTHY_GREEN, TRACK, 38) in calls
    assert texts(calls) == ["100%", "43m 21s"]
    assert any(call[0] == "icon" and call[1] == "mdi:refresh" for call in calls)


def test_full_frame_b_is_reset_announcement_only() -> None:
    """Full frame B contains only the two reset-announcement lines."""
    calls = render_calls("100", frame=1)
    assert texts(calls) == ["CODEX", "RESET!!"]
    assert not any(call[0] in {"ring", "icon", "ellipse"} for call in calls)


@pytest.mark.parametrize(("remaining", "color"), [("18", WARNING_AMBER), ("5", CRITICAL_RED)])
def test_percentage_warning_and_critical_modes(remaining: str, color: tuple[int, int, int]) -> None:
    """Warning and critical percentages tint ring, text, and footer."""
    calls = render_calls(remaining)
    ring = next(call for call in calls if call[0] == "ring")
    assert ring[1:4] == ((120, 104), 82, int(remaining))
    assert ring[4] == color
    assert texts(calls)[0] == f"{remaining}%"
    assert any(call[0] == "icon" and call[4] == color for call in calls)


def test_empty_is_grey_center_countdown_without_footer() -> None:
    """Empty state replaces 0% with a centered countdown."""
    calls = render_calls("0")
    assert ("ring", (120, 120), 100, 100, EMPTY_RING, EMPTY_RING, 38) in calls
    assert texts(calls) == ["43m 21s"]
    assert not any(call[0] == "icon" for call in calls)


def test_unavailable_is_grey_dash_without_footer() -> None:
    """Unavailable state renders a non-misleading grey dash display."""
    calls = render_calls("unknown")
    assert texts(calls) == ["--"]
    assert not any(call[0] == "icon" for call in calls)


@pytest.mark.parametrize(
    ("remaining", "frame"),
    [("100", 0), ("100", 1), ("18", 0), ("5", 0), ("0", 0), ("unknown", 0)],
)
def test_actual_render_is_nonempty_240_square(remaining: str, frame: int) -> None:
    """Every state produces a non-empty 240 by 240 final image."""
    renderer = Renderer()
    canvas, draw = renderer.create_canvas()
    context = RenderContext(draw, (0, 0, 240, 240), renderer, theme=get_theme("watchos"))
    snapshot = build_quota_snapshot(
        entity(remaining, secondary_reset_at=(NOW + timedelta(seconds=2601)).timestamp()), NOW
    )
    CodexQuotaDisplay(snapshot, frame).render(context, 0, 0, 240, 240)
    final = renderer.finalize(canvas)
    assert final.size == (240, 240)
    assert final.getbbox() is not None


def test_widget_snapshot_and_registration() -> None:
    """The widget uses frame state and is exposed through the panel schema."""
    widget = CodexQuotaWidget(
        WidgetConfig(
            widget_type="codex_quota", entity_id="sensor.codex_usage_codex_weekly_remaining"
        )
    )
    state = WidgetState(
        entity=entity("73", secondary_reset_at=(NOW + timedelta(days=1)).timestamp()),
        now=NOW,
        animation_frame=1,
    )
    component = widget.render(None, state)  # type: ignore[arg-type]
    assert isinstance(component, CodexQuotaDisplay)
    assert component.snapshot.remaining_percent == 73
    assert component.animation_frame == 1
    assert WIDGET_CLASSES["codex_quota"] is CodexQuotaWidget
    assert WIDGET_TYPE_SCHEMAS["codex_quota"]["name"] == "Codex Weekly Quota"


def test_no_forbidden_labels_are_rendered() -> None:
    """Normal screens contain no title spam or standalone reset label."""
    lowered = [text.lower() for text in [*texts(render_calls("73")), *texts(render_calls("0"))]]
    assert "remaining" not in lowered
    assert "weekly" not in lowered
    assert "reset" not in lowered
