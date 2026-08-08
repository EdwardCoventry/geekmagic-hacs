"""Purpose-built fullscreen Codex weekly remaining-quota widget."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING, Any, ClassVar

from .base import Widget
from .components import Component
from .state import EntityState

if TYPE_CHECKING:
    from ..render_context import RenderContext
    from .state import WidgetState

BACKGROUND = (0, 0, 0)
TRACK = (47, 49, 54)
HEALTHY_GREEN = (57, 211, 83)
WARNING_AMBER = (230, 162, 60)
CRITICAL_RED = (229, 72, 77)
EMPTY_RING = (154, 157, 163)
FOOTER_GREY = (199, 203, 209)
EMPTY_TEXT = (235, 237, 240)


class QuotaMode(StrEnum):
    """Visual modes for the remaining quota."""

    UNAVAILABLE = "unavailable"
    FULL = "full"
    HEALTHY = "healthy"
    WARNING = "warning"
    CRITICAL = "critical"
    EMPTY = "empty"


def parse_remaining_percent(entity: EntityState | None) -> int | None:
    """Parse the entity's existing remaining percentage without inversion."""
    if entity is None or entity.state.lower() in {"unknown", "unavailable"}:
        return None
    try:
        value = float(entity.state)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value):
        return None
    return max(0, min(100, round(value)))


def _aware(value: datetime) -> datetime:
    """Treat a naive backend timestamp as UTC and retain aware timestamps."""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


def resolve_reset_at(
    entity: EntityState | None,
    now: datetime,
    reset_at_attribute: str = "secondary_reset_at",
    reset_after_attribute: str = "secondary_reset_after_seconds",
    captured_at_attribute: str = "captured_at",
) -> datetime | None:
    """Resolve an absolute reset instant from stable entity attributes."""
    del now  # Deliberately never extend a relative countdown from render time.
    if entity is None:
        return None

    raw_reset_at = entity.get(reset_at_attribute)
    if raw_reset_at is not None and not isinstance(raw_reset_at, bool):
        try:
            epoch = float(raw_reset_at)
            if math.isfinite(epoch):
                return datetime.fromtimestamp(epoch, tz=UTC)
        except (OSError, OverflowError, TypeError, ValueError):
            pass

    raw_after = entity.get(reset_after_attribute)
    raw_captured = entity.get(captured_at_attribute)
    if raw_after is None or raw_captured is None or isinstance(raw_after, bool):
        return None
    try:
        after_seconds = float(raw_after)
        if not math.isfinite(after_seconds):
            return None
        captured = datetime.fromisoformat(str(raw_captured))
        return _aware(captured) + timedelta(seconds=after_seconds)
    except (OverflowError, TypeError, ValueError):
        return None


def seconds_until(reset_at: datetime | None, now: datetime) -> int | None:
    """Return whole non-negative seconds until reset."""
    if reset_at is None:
        return None
    return max(0, math.floor((_aware(reset_at) - _aware(now)).total_seconds()))


def format_reset_countdown(seconds: int | None) -> str:
    """Format reset time with the exact precision appropriate to its distance."""
    if seconds is None:
        return "--"
    seconds = max(0, seconds)
    if seconds >= 86_400:
        days, remainder = divmod(seconds, 86_400)
        return f"{days}d {remainder // 3_600}h"
    if seconds >= 3_600:
        hours, remainder = divmod(seconds, 3_600)
        return f"{hours}h {remainder // 60:02d}m"
    minutes, remainder = divmod(seconds, 60)
    return f"{minutes}m {remainder:02d}s"


def quota_mode(remaining: int | None) -> QuotaMode:
    """Classify a remaining percentage into its exact visual threshold."""
    if remaining is None:
        return QuotaMode.UNAVAILABLE
    if remaining == 100:
        return QuotaMode.FULL
    if remaining >= 21:
        return QuotaMode.HEALTHY
    if remaining >= 6:
        return QuotaMode.WARNING
    if remaining >= 1:
        return QuotaMode.CRITICAL
    return QuotaMode.EMPTY


def color_for_mode(mode: QuotaMode) -> tuple[int, int, int]:
    """Return the opinionated quota color for a visual mode."""
    return {
        QuotaMode.FULL: HEALTHY_GREEN,
        QuotaMode.HEALTHY: HEALTHY_GREEN,
        QuotaMode.WARNING: WARNING_AMBER,
        QuotaMode.CRITICAL: CRITICAL_RED,
        QuotaMode.EMPTY: EMPTY_RING,
        QuotaMode.UNAVAILABLE: EMPTY_RING,
    }[mode]


@dataclass(frozen=True)
class CodexQuotaSnapshot:
    """Fully resolved render input for the Codex quota display."""

    remaining_percent: int | None
    reset_at: datetime | None
    reset_seconds: int | None
    reset_text: str
    mode: QuotaMode
    color: tuple[int, int, int]


def build_quota_snapshot(
    entity: EntityState | None,
    now: datetime,
    *,
    reset_at_attribute: str = "secondary_reset_at",
    reset_after_attribute: str = "secondary_reset_after_seconds",
    captured_at_attribute: str = "captured_at",
) -> CodexQuotaSnapshot:
    """Build a stable snapshot used by rendering and coordinator scheduling."""
    remaining = parse_remaining_percent(entity)
    reset_at = resolve_reset_at(
        entity,
        now,
        reset_at_attribute,
        reset_after_attribute,
        captured_at_attribute,
    )
    reset_seconds = seconds_until(reset_at, now)
    mode = quota_mode(remaining)
    return CodexQuotaSnapshot(
        remaining_percent=remaining,
        reset_at=reset_at,
        reset_seconds=reset_seconds,
        reset_text=format_reset_countdown(reset_seconds),
        mode=mode,
        color=color_for_mode(mode),
    )


@dataclass
class CodexQuotaDisplay(Component):
    """Direct-drawing fullscreen component for the Codex quota."""

    snapshot: CodexQuotaSnapshot
    animation_frame: int = 0

    def measure(self, ctx: RenderContext, max_width: int, max_height: int) -> tuple[int, int]:
        """Use all available fullscreen space."""
        return max_width, max_height

    @staticmethod
    def _geometry(x: int, y: int, width: int, height: int) -> tuple[float, float, float]:
        scale = min(width / 240, height / 240)
        return x + (width - 240 * scale) / 2, y + (height - 240 * scale) / 2, scale

    def _draw_centered_text(
        self,
        ctx: RenderContext,
        text: str,
        center: tuple[float, float],
        box: tuple[float, float],
        color: tuple[int, int, int],
        scale: float,
    ) -> None:
        font = ctx.fit_text(
            text,
            max_width=max(1, round(box[0] * scale)),
            max_height=max(1, round(box[1] * scale)),
            bold=True,
        )
        ctx.draw_text(text, (round(center[0]), round(center[1])), font, color, "mm")

    def _draw_footer(
        self,
        ctx: RenderContext,
        origin_x: float,
        origin_y: float,
        scale: float,
        color: tuple[int, int, int],
    ) -> None:
        text = self.snapshot.reset_text
        icon_size = max(1, round(18 * scale))
        gap = round(6 * scale)
        font = ctx.fit_text(text, max_width=180, max_height=max(1, round(20 * scale)), bold=True)
        text_width, _ = ctx.get_text_size(text, font)
        group_width = icon_size + gap + text_width
        left = origin_x + 120 * scale - group_width / 2
        center_y = origin_y + 225 * scale
        ctx.draw_icon(
            "mdi:refresh",
            (round(left), round(center_y - icon_size / 2)),
            icon_size,
            color,
        )
        ctx.draw_text(
            text,
            (round(left + icon_size + gap), round(center_y)),
            font,
            color,
            "lm",
        )

    def _draw_percentage(
        self,
        ctx: RenderContext,
        origin_x: float,
        origin_y: float,
        scale: float,
    ) -> None:
        remaining = self.snapshot.remaining_percent
        if remaining is None:
            return
        center = (round(origin_x + 120 * scale), round(origin_y + 104 * scale))
        radius = max(1, round(82 * scale))
        stroke = max(1, round(38 * scale))
        ctx.draw_ring_gauge(center, radius, remaining, self.snapshot.color, TRACK, stroke)

        if 0 < remaining < 100:
            cap_radius = stroke / 2
            end_angle = math.radians(-90 + remaining * 3.6)
            for cap_x, cap_y in (
                (center[0], center[1] - radius),
                (
                    center[0] + radius * math.cos(end_angle),
                    center[1] + radius * math.sin(end_angle),
                ),
            ):
                ctx.draw_ellipse(
                    (
                        round(cap_x - cap_radius),
                        round(cap_y - cap_radius),
                        round(cap_x + cap_radius),
                        round(cap_y + cap_radius),
                    ),
                    fill=self.snapshot.color,
                )

        self._draw_centered_text(
            ctx,
            f"{remaining}%",
            (origin_x + 120 * scale, origin_y + 104 * scale),
            (132, 80),
            self.snapshot.color,
            scale,
        )
        footer_color = (
            self.snapshot.color
            if self.snapshot.mode in {QuotaMode.WARNING, QuotaMode.CRITICAL}
            else FOOTER_GREY
        )
        self._draw_footer(ctx, origin_x, origin_y, scale, footer_color)

    def _draw_reset_announcement(
        self,
        ctx: RenderContext,
        origin_x: float,
        origin_y: float,
        scale: float,
    ) -> None:
        self._draw_centered_text(
            ctx,
            "CODEX",
            (origin_x + 120 * scale, origin_y + 70 * scale),
            (232, 88),
            HEALTHY_GREEN,
            scale,
        )
        self._draw_centered_text(
            ctx,
            "RESET!!",
            (origin_x + 120 * scale, origin_y + 169 * scale),
            (232, 98),
            HEALTHY_GREEN,
            scale,
        )

    def _draw_empty(
        self,
        ctx: RenderContext,
        origin_x: float,
        origin_y: float,
        scale: float,
    ) -> None:
        center = (round(origin_x + 120 * scale), round(origin_y + 120 * scale))
        ctx.draw_ring_gauge(
            center,
            max(1, round(100 * scale)),
            100,
            EMPTY_RING,
            EMPTY_RING,
            max(1, round(38 * scale)),
        )
        text = "--" if self.snapshot.mode is QuotaMode.UNAVAILABLE else self.snapshot.reset_text
        self._draw_centered_text(
            ctx,
            text,
            (origin_x + 120 * scale, origin_y + 120 * scale),
            (164, 82),
            EMPTY_TEXT,
            scale,
        )

    def render(self, ctx: RenderContext, x: int, y: int, width: int, height: int) -> None:
        """Draw the selected state-dependent fullscreen layout."""
        ctx.draw_rect((x, y, x + width, y + height), fill=BACKGROUND)
        origin_x, origin_y, scale = self._geometry(x, y, width, height)
        if self.snapshot.mode is QuotaMode.FULL and self.animation_frame % 2 == 1:
            self._draw_reset_announcement(ctx, origin_x, origin_y, scale)
        elif self.snapshot.mode in {QuotaMode.EMPTY, QuotaMode.UNAVAILABLE}:
            self._draw_empty(ctx, origin_x, origin_y, scale)
        else:
            self._draw_percentage(ctx, origin_x, origin_y, scale)


class CodexQuotaWidget(Widget):
    """Render weekly Codex remaining capacity as a dedicated fullscreen display."""

    WIDGET_TYPE: ClassVar[str] = "codex_quota"
    SCHEMA: ClassVar[dict[str, Any]] = {
        "name": "Codex Weekly Quota",
        "needs_entity": True,
        "entity_domains": ["sensor"],
        "options": [
            {
                "key": "reset_at_attribute",
                "type": "text",
                "label": "Reset timestamp attribute",
                "default": "secondary_reset_at",
            },
            {
                "key": "reset_after_attribute",
                "type": "text",
                "label": "Reset seconds attribute",
                "default": "secondary_reset_after_seconds",
            },
            {
                "key": "captured_at_attribute",
                "type": "text",
                "label": "Captured timestamp attribute",
                "default": "captured_at",
            },
        ],
    }

    def snapshot(self, state: WidgetState) -> CodexQuotaSnapshot:
        """Resolve the current immutable quota snapshot."""
        now = state.now or datetime.now(tz=UTC)
        return build_quota_snapshot(
            state.entity,
            now,
            reset_at_attribute=self.config.options.get("reset_at_attribute", "secondary_reset_at"),
            reset_after_attribute=self.config.options.get(
                "reset_after_attribute", "secondary_reset_after_seconds"
            ),
            captured_at_attribute=self.config.options.get("captured_at_attribute", "captured_at"),
        )

    def render(self, ctx: RenderContext, state: WidgetState) -> Component:
        """Return a pure state-dependent direct-drawing component."""
        return CodexQuotaDisplay(self.snapshot(state), animation_frame=state.animation_frame)
