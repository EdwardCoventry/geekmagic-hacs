"""Data update coordinator for GeekMagic integration."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, cast

from PIL import ImageEnhance

if TYPE_CHECKING:
    from collections.abc import Callable

from homeassistant.const import __version__ as ha_version
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_utc_time_change,
)
from homeassistant.helpers.network import NoURLAvailableError, get_url
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .const import (
    ANIMATION_FPS,
    ANIMATION_SECONDS,
    BACKOFF_LOG_INTERVAL,
    CONF_DISPLAY_ROTATION,
    CONF_ENABLE_ANIMATIONS,
    CONF_JPEG_QUALITY,
    CONF_LAYOUT,
    CONF_MANAGE_PRO_ALBUM,
    CONF_REFRESH_INTERVAL,
    CONF_SCREEN_CYCLE_INTERVAL,
    CONF_SCREEN_THEME,
    CONF_SCREENS,
    CONF_WIDGETS,
    DEFAULT_DISPLAY_ROTATION,
    DEFAULT_ENABLE_ANIMATIONS,
    DEFAULT_JPEG_QUALITY,
    DEFAULT_REFRESH_INTERVAL,
    DEFAULT_SCREEN_CYCLE_INTERVAL,
    DOMAIN,
    LAYOUT_FULLSCREEN,
    LAYOUT_GRID_2X2,
    LAYOUT_GRID_2X3,
    LAYOUT_GRID_3X2,
    LAYOUT_GRID_3X3,
    LAYOUT_HERO,
    LAYOUT_HERO_BL,
    LAYOUT_HERO_BR,
    LAYOUT_HERO_SIMPLE,
    LAYOUT_HERO_TL,
    LAYOUT_HERO_TR,
    LAYOUT_SIDEBAR_LEFT,
    LAYOUT_SIDEBAR_RIGHT,
    LAYOUT_SPLIT_H,
    LAYOUT_SPLIT_H_1_2,
    LAYOUT_SPLIT_H_2_1,
    LAYOUT_SPLIT_V,
    LAYOUT_THREE_COLUMN,
    LAYOUT_THREE_ROW,
    MAX_BACKOFF_MULTIPLIER,
    MAX_IMAGE_SIZE,
    THEME_WATCHOS,
)
from .device import DeviceState, GeekMagicDevice, RenderedDashboardRequest, SpaceInfo
from .htmldoc import HAS_FRAMES
from .layouts.corner_hero import HeroCornerBL, HeroCornerBR, HeroCornerTL, HeroCornerTR
from .layouts.fullscreen import FullscreenLayout
from .layouts.grid import Grid2x2, Grid2x3, Grid3x2, Grid3x3
from .layouts.hero import HeroLayout
from .layouts.hero_simple import HeroSimpleLayout
from .layouts.sidebar import SidebarLeft, SidebarRight
from .layouts.split import (
    SplitHorizontal,
    SplitHorizontal1To2,
    SplitHorizontal2To1,
    SplitVertical,
    ThreeColumnLayout,
    ThreeRowLayout,
)
from .renderer import Renderer
from .time_utils import resolve_hass_timezone
from .widgets import WIDGET_CLASSES
from .widgets.base import WidgetConfig
from .widgets.camera import CameraWidget
from .widgets.candlestick import (
    CandlestickWidget,
    aggregate_ohlc,
    extract_timestamped_values,
)
from .widgets.chart import ChartWidget
from .widgets.clock import ClockWidget
from .widgets.icon import IconWidget
from .widgets.media import MediaWidget
from .widgets.state import WidgetState, build_entity_states
from .widgets.text import TextWidget
from .widgets.theme import get_theme
from .widgets.weather import WeatherWidget

EVENT_REFRESH_DEBOUNCE_SECONDS = 0.25

if TYPE_CHECKING:
    from .layouts.base import Layout
    from .store import GeekMagicStore

_LOGGER = logging.getLogger(__name__)

# Config key for new global views format
CONF_ASSIGNED_VIEWS = "assigned_views"

LAYOUT_CLASSES = {
    LAYOUT_GRID_2X2: Grid2x2,
    LAYOUT_GRID_2X3: Grid2x3,
    LAYOUT_GRID_3X2: Grid3x2,
    LAYOUT_GRID_3X3: Grid3x3,
    LAYOUT_HERO: HeroLayout,
    LAYOUT_HERO_SIMPLE: HeroSimpleLayout,
    LAYOUT_SPLIT_H: SplitHorizontal,
    LAYOUT_SPLIT_H_1_2: SplitHorizontal1To2,
    LAYOUT_SPLIT_H_2_1: SplitHorizontal2To1,
    LAYOUT_SPLIT_V: SplitVertical,
    LAYOUT_THREE_COLUMN: ThreeColumnLayout,
    LAYOUT_THREE_ROW: ThreeRowLayout,
    LAYOUT_SIDEBAR_LEFT: SidebarLeft,
    LAYOUT_SIDEBAR_RIGHT: SidebarRight,
    LAYOUT_HERO_TL: HeroCornerTL,
    LAYOUT_HERO_TR: HeroCornerTR,
    LAYOUT_HERO_BL: HeroCornerBL,
    LAYOUT_HERO_BR: HeroCornerBR,
    LAYOUT_FULLSCREEN: FullscreenLayout,
}


# Binary states that should be converted to 1.0 (on/true)
BINARY_ON_STATES = frozenset({"on", "true", "open", "home", "unlocked", "playing", "active"})
# Binary states that should be converted to 0.0 (off/false)
BINARY_OFF_STATES = frozenset(
    {"off", "false", "closed", "not_home", "locked", "paused", "idle", "standby"}
)


def extract_numeric_values(history_states: list) -> list[float]:
    """Extract numeric values from recorder history states.

    Handles both State objects (with .state attribute) and
    dictionaries (from minimal_response=True format).

    Also converts binary states (on/off, open/closed, etc.) to 1.0/0.0
    for charting binary_sensor entities.

    Args:
        history_states: List of State objects or dicts from recorder

    Returns:
        List of numeric float values, non-numeric states are skipped
    """
    values: list[float] = []
    for state in history_states:
        try:
            # Handle both State objects and minimal_response dicts
            state_value = state.state if hasattr(state, "state") else state.get("state")
            if state_value is None:
                continue

            # Try numeric conversion first
            try:
                values.append(float(state_value))
            except (ValueError, TypeError):
                # Check for binary states
                state_lower = str(state_value).lower()
                if state_lower in BINARY_ON_STATES:
                    values.append(1.0)
                elif state_lower in BINARY_OFF_STATES:
                    values.append(0.0)
                # Skip other non-numeric states (unavailable, unknown, etc.)
        except AttributeError:
            continue
    return values


# Number of evenly-spaced time slices a chart's history is resampled into.
CHART_RESAMPLE_BUCKETS = 96


def extract_timestamped_numeric_values(history_states: list) -> list[tuple[float, float]]:
    """Extract (timestamp, value) pairs from recorder history states.

    Like extract_numeric_values, but keeps each state's last_changed
    timestamp so history can be resampled onto an evenly-spaced time axis.
    Binary states (on/off, open/closed, ...) are converted to 1.0/0.0.

    Args:
        history_states: List of State objects or dicts from recorder

    Returns:
        List of (timestamp_seconds, value) tuples sorted by timestamp.
        States without a usable timestamp or value are skipped.
    """
    result: list[tuple[float, float]] = []
    for state in history_states:
        try:
            state_value = state.state if hasattr(state, "state") else state.get("state")
            if state_value is None:
                continue

            last_changed = (
                state.last_changed if hasattr(state, "last_changed") else state.get("last_changed")
            )
            if last_changed is None:
                continue
            ts = (
                last_changed.timestamp()
                if hasattr(last_changed, "timestamp")
                else float(last_changed)
            )

            try:
                value = float(state_value)
            except (ValueError, TypeError):
                state_lower = str(state_value).lower()
                if state_lower in BINARY_ON_STATES:
                    value = 1.0
                elif state_lower in BINARY_OFF_STATES:
                    value = 0.0
                else:
                    continue
        except (AttributeError, ValueError, TypeError):
            continue
        result.append((ts, value))

    result.sort(key=lambda pair: pair[0])
    return result


def resample_history(
    history_states: list,
    start: datetime,
    end: datetime,
    buckets: int = CHART_RESAMPLE_BUCKETS,
) -> list[float]:
    """Resample recorder history onto an evenly-spaced time axis.

    The recorder stores state *changes*, not periodic samples, so a value
    held steady for hours is a single point. Plotting those points at even
    horizontal spacing distorts time: long flat stretches (e.g. power at
    0 W) collapse to a sliver while busy periods get stretched.

    This buckets the window into `buckets` equal time slices. Each slice
    holds the time-weighted average of the value over that slice, treating
    the signal as a step function (each value held until the next recorded
    change). The result is a time-faithful series suitable for a sparkline.

    Args:
        history_states: State objects/dicts from the recorder.
        start: Window start (inclusive).
        end: Window end (exclusive).
        buckets: Number of evenly-spaced slices to produce.

    Returns:
        Resampled values. Empty when there is no usable data.
    """
    timestamped = extract_timestamped_numeric_values(history_states)
    if not timestamped:
        return []

    start_ts = start.timestamp()
    end_ts = end.timestamp()
    if end_ts <= start_ts or buckets < 1:
        return [value for _, value in timestamped]

    is_binary = all(value in (0.0, 1.0) for _, value in timestamped)
    bucket_dur = (end_ts - start_ts) / buckets

    # Seed the carried-forward value from the last point at or before the
    # window start (recorder include_start_time_state provides one).
    idx = 0
    n = len(timestamped)
    carried: float | None = None
    while idx < n and timestamped[idx][0] <= start_ts:
        carried = timestamped[idx][1]
        idx += 1

    raw: list[float | None] = []
    for b in range(buckets):
        b_start = start_ts + b * bucket_dur
        b_end = b_start + bucket_dur
        weighted = 0.0
        known_dur = 0.0
        cursor = b_start
        seg_val = carried
        while idx < n and timestamped[idx][0] < b_end:
            ts, value = timestamped[idx]
            if ts > cursor and seg_val is not None:
                weighted += seg_val * (ts - cursor)
                known_dur += ts - cursor
            cursor = ts
            seg_val = value
            idx += 1
        if b_end > cursor and seg_val is not None:
            weighted += seg_val * (b_end - cursor)
            known_dur += b_end - cursor
        carried = seg_val
        raw.append(weighted / known_dur if known_dur > 0 else None)

    # Drop leading buckets with no data, forward-fill any interior gaps.
    first = next((i for i, value in enumerate(raw) if value is not None), None)
    if first is None:
        return []
    result: list[float] = []
    last = cast("float", raw[first])
    for value in raw[first:]:
        last = value if value is not None else last
        result.append(last)

    if is_binary:
        return [1.0 if value >= 0.5 else 0.0 for value in result]
    return result


class GeekMagicCoordinator(DataUpdateCoordinator):
    """Coordinator for GeekMagic display updates."""

    def __init__(
        self,
        hass: HomeAssistant,
        device: GeekMagicDevice,
        options: dict[str, Any],
        config_entry: Any = None,
    ) -> None:
        """Initialize the coordinator.

        Args:
            hass: Home Assistant instance
            device: GeekMagic device client
            options: Integration options
            config_entry: Config entry reference for entity registration
        """
        self.device = device
        self.options = self._migrate_options(options)
        self.renderer = Renderer()
        self._animation_renderer_warmed = False
        self.applied_pixel_brightness: int | None = None
        self._layouts: list = []  # List of layouts for each screen
        self._current_screen: int = 0
        self._last_screen_change: float = time.time()
        self._last_image: bytes | None = None  # PNG bytes for camera preview
        self._last_update_success: bool = False
        self._last_update_time: float | None = None
        self.config_entry = config_entry
        self._camera_images: dict[str, bytes] = {}  # Pre-fetched camera images
        self._media_images: dict[str, bytes] = {}  # Pre-fetched media player album art
        # Entities whose last media-art fetch produced a WARNING (cleared on success)
        self._media_image_warned: set[str] = set()
        self._chart_history: dict[str, list[float]] = {}  # Pre-fetched chart history
        self._candlestick_data: dict[str, list[tuple[float, float, float, float]]] = {}
        self._weather_forecasts: dict[str, list[dict[str, Any]]] = {}  # Pre-fetched forecasts
        self._update_preview: bool = True  # Update preview on next refresh
        self._preview_just_updated: bool = False  # True if preview was updated in last refresh
        self._event_listener_cancels: list[Callable[[], None]] = []
        self._event_refresh_cancel: Callable[[], None] | None = None
        self._event_refresh_started = False
        self._pending_event_refresh_reasons: set[str] = set()
        self._last_event_refresh_reasons: tuple[str, ...] = ()
        self._last_event_refresh_at: str | None = None
        self._event_refresh_count = 0
        self._scene_refresh_task: asyncio.Task | None = None
        self._scene_refresh_pending = False
        self._display_update_lock = asyncio.Lock()
        self._homeberry_health_severity: dict[str, str] = {}
        self._homeberry_health_revision: dict[str, int] = {}

        # Device state (updated on refresh)
        self._device_state: DeviceState | None = None
        self._space_info: SpaceInfo | None = None
        self._device_brightness: int | None = None
        self._last_brightness_poll: float = 0  # Timestamp of last brightness poll
        self._brightness_poll_interval: float = 600  # 10 minutes

        # Notification state
        self._notification_expiry: float = 0
        self._notification_data: dict[str, Any] | None = None
        self._notification_clear_handle: asyncio.TimerHandle | None = None

        # Display mode tracking
        # "custom" = integration renders views, "builtin" = device shows built-in mode
        self._display_mode: str = "custom"
        self._builtin_theme: int = 0  # Device theme when in builtin mode
        self._custom_display_requested: bool = bool(self.options.get(CONF_ASSIGNED_VIEWS))

        # Sleep/wake state — when paused, the render/upload cycle is skipped entirely
        self._paused: bool = False
        self._pre_pause_brightness: int | None = None

        # Backoff state for handling offline devices
        # When device is unreachable, increase update interval exponentially
        # to reduce log spam and resource usage
        self._consecutive_failures: int = 0
        self._device_offline: bool = False
        self._next_retry_at: float = 0
        self._last_delivery_monotonic: float = 0
        self._base_update_interval: int = int(
            options.get(CONF_REFRESH_INTERVAL, DEFAULT_REFRESH_INTERVAL)
        )

        # Get refresh interval from options
        interval = self.options.get(CONF_REFRESH_INTERVAL, DEFAULT_REFRESH_INTERVAL)

        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=interval),
        )

        _LOGGER.debug(
            "Initialized GeekMagic coordinator for %s with refresh interval %ds",
            device.host,
            interval,
        )

        # Initialize screens
        self._setup_screens()

        # Create welcome layout for when no screens are configured
        self._welcome_layout: Layout | None = None

    def start_event_refresh(self) -> None:
        """Refresh on entity changes and minute boundaries.

        The coordinator interval remains a recovery poll. Normal display updates
        are driven immediately by Home Assistant state events, while the minute
        boundary advances clocks and countdowns. Closely grouped changes are
        coalesced into one render and upload.
        """
        self._event_refresh_started = True
        self._subscribe_event_sources()

    def stop_event_refresh(self) -> None:
        """Remove all event listeners and pending refresh callbacks."""
        self._event_refresh_started = False
        self._clear_event_listeners()
        if self._event_refresh_cancel is not None:
            self._event_refresh_cancel()
            self._event_refresh_cancel = None
        self._pending_event_refresh_reasons.clear()
        self._scene_refresh_pending = False
        if self._scene_refresh_task is not None:
            self._scene_refresh_task.cancel()
            self._scene_refresh_task = None

    @property
    def event_refresh_diagnostics(self) -> dict[str, Any]:
        """Return non-secret event subscription diagnostics."""
        return {
            "enabled": self._event_refresh_started,
            "tracked_entities": sorted(self._tracked_entity_ids()),
            "last_reasons": list(self._last_event_refresh_reasons),
            "last_requested_at": self._last_event_refresh_at,
            "request_count": self._event_refresh_count,
            "debounce_seconds": EVENT_REFRESH_DEBOUNCE_SECONDS,
            "retry_in_seconds": max(0, round(self._next_retry_at - time.monotonic(), 1)),
            "consecutive_failures": self._consecutive_failures,
            "last_successful_upload": self._last_update_time,
        }

    def _tracked_entity_ids(self) -> set[str]:
        """Return every entity dependency declared by configured widgets."""
        return {
            entity_id
            for layout in self._layouts
            for slot in layout.slots
            if slot.widget is not None
            for entity_id in slot.widget.get_entities()
            if entity_id
        }

    def _clear_event_listeners(self) -> None:
        for cancel in self._event_listener_cancels:
            cancel()
        self._event_listener_cancels.clear()

    def _subscribe_event_sources(self) -> None:
        self._clear_event_listeners()
        entity_ids = sorted(self._tracked_entity_ids())
        if entity_ids:
            self._event_listener_cancels.append(
                async_track_state_change_event(
                    self.hass,
                    entity_ids,
                    self._handle_dependency_change,
                )
            )
        self._event_listener_cancels.append(
            async_track_utc_time_change(
                self.hass,
                self._handle_minute_boundary,
                second=0,
            )
        )
        _LOGGER.debug(
            "Subscribed %s to %d entity dependencies and minute boundaries",
            self.device.host,
            len(entity_ids),
        )

    @callback
    def _handle_dependency_change(self, event: Any) -> None:
        self._handle_homeberry_health_alert(event)
        data = getattr(event, "data", {}) or {}
        entity_id = data.get("entity_id")
        is_scene = any(
            slot.widget is not None
            and slot.widget.config.widget_type == "homeberry_dashboard"
            and slot.widget.config.options.get("scene_entity_id") == entity_id
            for layout in self._layouts
            for slot in layout.slots
        )
        old = data.get("old_state")
        new = data.get("new_state")
        scene_changed = is_scene and (
            getattr(old, "state", None) != getattr(new, "state", None)
            or any(
                (getattr(old, "attributes", {}) or {}).get(key)
                != (getattr(new, "attributes", {}) or {}).get(key)
                for key in ("scene_chips", "active_scene_modes", "resolved_scene")
            )
        )
        self._schedule_event_refresh("scene" if scene_changed else "entity")

    @callback
    def _handle_homeberry_health_alert(self, event: Any) -> None:
        """Show one overlay for each new critical/recovery health revision."""
        data = getattr(event, "data", {}) or {}
        entity_id = str(data.get("entity_id") or "")
        if not entity_id or not self._is_homeberry_health_entity(entity_id):
            return
        state = data.get("new_state")
        attributes = getattr(state, "attributes", {}) or {}
        severity = str(attributes.get("overall_severity") or "").casefold()
        try:
            revision = int(attributes.get("revision"))
        except (TypeError, ValueError):
            return
        if self._homeberry_health_revision.get(entity_id) == revision:
            return
        previous = self._homeberry_health_severity.get(entity_id)
        self._homeberry_health_revision[entity_id] = revision
        self._homeberry_health_severity[entity_id] = severity
        if previous is None:
            return
        if severity == "critical" and previous != "critical":
            top_issues = attributes.get("top_issues") or ()
            first = top_issues[0] if isinstance(top_issues, list) and top_issues else {}
            subject = (
                str(first.get("asset_id") or "Homeberry")
                if isinstance(first, dict)
                else "Homeberry"
            )
            message = f"Critical device issue: {subject}"
            color = "#EF5350"
            icon = "alert-circle"
        elif previous == "critical" and severity != "critical":
            message = "Critical device issue recovered"
            color = "#65C18C"
            icon = "check-circle"
        else:
            return
        self.hass.async_create_task(
            self.trigger_notification(
                {"message": message, "icon": icon, "color": color, "duration": 10}
            )
        )

    def _is_homeberry_health_entity(self, entity_id: str) -> bool:
        return any(
            str(slot.widget.config.options.get("health_entity_id") or "") == entity_id
            for layout in self._layouts
            for slot in layout.slots
            if slot.widget is not None and slot.widget.config.widget_type == "homeberry_dashboard"
        )

    @callback
    def _handle_minute_boundary(self, _now: datetime) -> None:
        self._schedule_event_refresh("minute")

    @callback
    def _schedule_event_refresh(self, reason: str = "event") -> None:
        self._pending_event_refresh_reasons.add(reason)
        if self._event_refresh_cancel is not None:
            if reason != "scene":
                return
            self._event_refresh_cancel()
        now = time.monotonic()
        delay = EVENT_REFRESH_DEBOUNCE_SECONDS
        if self._device_offline:
            delay = max(delay, self._next_retry_at - now)
        elif reason != "scene":
            # Coalesce telemetry bursts; explicit scene changes remain immediate.
            delay = max(delay, self._last_delivery_monotonic + 10 - now)
        self._event_refresh_cancel = async_call_later(
            self.hass,
            delay,
            self._dispatch_event_refresh,
        )

    @callback
    def _dispatch_event_refresh(self, _now: datetime) -> None:
        self._event_refresh_cancel = None
        self._last_event_refresh_reasons = tuple(sorted(self._pending_event_refresh_reasons))
        self._pending_event_refresh_reasons.clear()
        self._last_event_refresh_at = dt_util.utcnow().isoformat()
        self._event_refresh_count += 1
        if "scene" in self._last_event_refresh_reasons:
            self._scene_refresh_pending = True
            if self._scene_refresh_task is None or self._scene_refresh_task.done():
                self._scene_refresh_task = self.hass.async_create_task(self._async_refresh_scenes())
        else:
            self.hass.async_create_task(self.async_request_refresh())

    async def _async_refresh_scenes(self) -> None:
        """Bypass the polling cooldown and retain changes arriving during upload."""
        while self._scene_refresh_pending:
            self._scene_refresh_pending = False
            await self.async_refresh()

    def _migrate_options(self, options: dict[str, Any]) -> dict[str, Any]:
        """Migrate old single-screen options to new multi-screen format.

        Args:
            options: Original options dictionary

        Returns:
            Migrated options with screens structure
        """
        if CONF_SCREENS in options:
            return options  # Already in new format

        # Convert old format to new format
        return {
            **options,
            CONF_REFRESH_INTERVAL: options.get(CONF_REFRESH_INTERVAL, DEFAULT_REFRESH_INTERVAL),
            CONF_SCREEN_CYCLE_INTERVAL: DEFAULT_SCREEN_CYCLE_INTERVAL,
            CONF_SCREENS: [
                {
                    "name": "Screen 1",
                    CONF_LAYOUT: options.get(CONF_LAYOUT, LAYOUT_GRID_2X2),
                    CONF_WIDGETS: options.get(CONF_WIDGETS, [{"type": "clock", "slot": 0}]),
                }
            ],
        }

    def _setup_screens(self) -> None:
        """Set up all screens with their layouts and widgets.

        Supports two config formats:
        - New format: assigned_views list referencing global views in store
        - Legacy format: screens list with inline config (for backward compatibility)
        """
        self._layouts = []

        # Check for new format first (global views)
        assigned_views = self.options.get(CONF_ASSIGNED_VIEWS, [])
        if assigned_views:
            self._setup_from_global_views(assigned_views)
        else:
            # Fall back to legacy format
            self._setup_from_legacy_screens()

        # Ensure current screen is valid
        if self._current_screen >= len(self._layouts):
            _LOGGER.debug(
                "Current screen %d out of range, resetting to 0",
                self._current_screen,
            )
            self._current_screen = 0

    def _setup_from_global_views(self, view_ids: list[str]) -> None:
        """Set up layouts from global views in store.

        Args:
            view_ids: List of view IDs to load
        """
        store = self._get_store()
        if not store:
            _LOGGER.warning("Store not available, falling back to legacy config")
            self._setup_from_legacy_screens()
            return

        _LOGGER.debug("Setting up %d view(s) from global store", len(view_ids))

        for i, view_id in enumerate(view_ids):
            view_config = store.get_view(view_id)
            if not view_config:
                _LOGGER.warning("View %s not found in store, skipping", view_id)
                continue

            view_name = view_config.get("name", f"View {i + 1}")
            layout = self._create_layout(view_config)
            self._layouts.append(layout)
            _LOGGER.debug(
                "Created view %d '%s' with layout %s (%d slots)",
                i,
                view_name,
                view_config.get("layout", LAYOUT_GRID_2X2),
                layout.get_slot_count(),
            )

    def _setup_from_legacy_screens(self) -> None:
        """Set up layouts from legacy screens config (backward compatibility)."""
        screens = self.options.get(CONF_SCREENS, [])
        _LOGGER.debug("Setting up %d screen(s) from legacy config", len(screens))

        for i, screen_config in enumerate(screens):
            screen_name = screen_config.get("name", f"Screen {i + 1}")
            layout = self._create_layout(screen_config)
            self._layouts.append(layout)
            _LOGGER.debug(
                "Created screen %d '%s' with layout %s (%d slots)",
                i,
                screen_name,
                screen_config.get(CONF_LAYOUT, LAYOUT_GRID_2X2),
                layout.get_slot_count(),
            )

    def _get_store(self) -> GeekMagicStore | None:
        """Get the global view store.

        Returns:
            Store instance or None if not available
        """
        return self.hass.data.get(DOMAIN, {}).get("store")

    def _create_welcome_layout(self) -> Layout:
        """Create a welcome layout showcasing widgets with HA info.

        Returns:
            A HeroLayout with clock, HA version, and entity stats.
        """
        layout = HeroLayout(footer_slots=3, hero_ratio=0.65, padding=8, gap=8)

        # Hero: Clock widget showing current time. No explicit color — the
        # widget defaults to theme.text_primary so the welcome screen reads
        # correctly under light themes too.
        clock = ClockWidget(
            WidgetConfig(
                widget_type="clock",
                slot=0,
                options={"show_date": True, "show_seconds": False},
            )
        )
        layout.set_widget(0, clock)

        # Footer: HA version, entity count, setup hint — uniform
        # text_primary values under text_secondary captions, in the
        # watchOS three-band style.
        for slot, label, text in (
            (1, "HA", self._get_ha_version()),
            (2, "Entities", str(self._get_entity_count())),
            (3, "Setup", "Ready"),
        ):
            layout.set_widget(
                slot,
                TextWidget(
                    WidgetConfig(
                        widget_type="text",
                        slot=slot,
                        label=label,
                        options={"text": text, "size": "small", "align": "center"},
                    )
                ),
            )

        return layout

    def _get_ha_version(self) -> str:
        """Get Home Assistant version string."""
        return ha_version

    def _get_entity_count(self) -> int:
        """Get total number of entities in Home Assistant."""
        try:
            return len(self.hass.states.async_all())
        except Exception:
            return 0

    def _create_layout(self, screen_config: dict[str, Any]):
        """Create a layout from screen configuration.

        Args:
            screen_config: Screen configuration dictionary

        Returns:
            Configured layout instance
        """
        layout_type = screen_config.get(CONF_LAYOUT, LAYOUT_GRID_2X2)
        layout_class = LAYOUT_CLASSES.get(layout_type, Grid2x2)
        layout = layout_class()

        # Set theme on layout
        theme_name = screen_config.get(CONF_SCREEN_THEME, THEME_WATCHOS)
        layout.theme = get_theme(theme_name)

        widgets_config = screen_config.get(CONF_WIDGETS, [])

        # If no widgets configured, add default clock widget
        if not widgets_config:
            widgets_config = [{"type": "clock", "slot": 0}]

        for widget_config in widgets_config:
            widget_type = str(widget_config.get("type", "text"))
            slot = int(widget_config.get("slot", 0))

            if slot >= layout.get_slot_count():
                continue

            widget_class = WIDGET_CLASSES.get(widget_type)
            if widget_class is None:
                continue

            entity_id = widget_config.get("entity_id")
            label = widget_config.get("label")
            raw_color = widget_config.get("color")
            widget_options = widget_config.get("options") or {}

            # Parse color - can be tuple/list of RGB values
            parsed_color: tuple[int, int, int] | None = None
            if isinstance(raw_color, list | tuple) and len(raw_color) == 3:
                parsed_color = (int(raw_color[0]), int(raw_color[1]), int(raw_color[2]))

            config = WidgetConfig(
                widget_type=widget_type,
                slot=slot,
                entity_id=str(entity_id) if entity_id is not None else None,
                label=str(label) if label is not None else None,
                color=parsed_color,
                options=cast("dict[str, Any]", widget_options),
            )

            widget = widget_class(config)
            layout.set_widget(slot, widget)

        return layout

    @property
    def current_screen(self) -> int:
        """Get current screen index."""
        return self._current_screen

    @property
    def screen_count(self) -> int:
        """Get total number of screens."""
        return len(self._layouts)

    @property
    def current_screen_name(self) -> str:
        """Get current screen name."""
        # Check for new format first
        assigned_views = self.options.get(CONF_ASSIGNED_VIEWS, [])
        if assigned_views:
            if 0 <= self._current_screen < len(assigned_views):
                store = self._get_store()
                if store:
                    view = store.get_view(assigned_views[self._current_screen])
                    if view:
                        return view.get("name", f"View {self._current_screen + 1}")
            return "Unknown"

        # Legacy format
        screens = self.options.get(CONF_SCREENS, [])
        if 0 <= self._current_screen < len(screens):
            return screens[self._current_screen].get("name", f"Screen {self._current_screen + 1}")
        return "Unknown"

    async def async_set_screen(self, screen_index: int) -> None:
        """Switch to a specific screen.

        Args:
            screen_index: Screen index (0-based)
        """
        if 0 <= screen_index < len(self._layouts):
            self._current_screen = screen_index
            self._last_screen_change = time.time()
            self._custom_display_requested = True

            # If in builtin mode, switch to custom mode so the screen change is rendered
            if self._display_mode == "builtin":
                _LOGGER.debug("Switching from builtin to custom mode for screen change")
                self._display_mode = "custom"
                await self.device.set_theme_custom()

            await self.async_request_refresh()

    async def async_next_screen(self) -> None:
        """Switch to the next screen."""
        if len(self._layouts) > 0:
            next_screen = (self._current_screen + 1) % len(self._layouts)
            await self.async_set_screen(next_screen)

    async def async_previous_screen(self) -> None:
        """Switch to the previous screen."""
        if len(self._layouts) > 0:
            prev_screen = (self._current_screen - 1) % len(self._layouts)
            await self.async_set_screen(prev_screen)

    def update_options(self, options: dict[str, Any]) -> None:
        """Update coordinator options.

        Args:
            options: New options dictionary
        """
        old_assigned_views = list(self.options.get(CONF_ASSIGNED_VIEWS, []))
        self.options = self._migrate_options(options)
        new_assigned_views = list(self.options.get(CONF_ASSIGNED_VIEWS, []))

        if new_assigned_views and new_assigned_views != old_assigned_views:
            _LOGGER.debug("Assigned views changed; switching device to custom render mode")
            self._display_mode = "custom"
            self._custom_display_requested = True
            self._current_screen = min(self._current_screen, len(new_assigned_views) - 1)
            self._last_screen_change = time.time()

        # Update refresh interval
        interval = int(self.options.get(CONF_REFRESH_INTERVAL, DEFAULT_REFRESH_INTERVAL))
        self._base_update_interval = interval
        self.update_interval = timedelta(seconds=interval)

        # Rebuild all screens
        self._setup_screens()
        if self._event_refresh_started:
            self._subscribe_event_sources()

        # Update preview on next refresh (config changed)
        self._update_preview = True

    def _build_widget_states(self, layout: Layout) -> dict[int, WidgetState]:
        """Build WidgetState for all widgets in a layout.

        Args:
            layout: Layout with widgets to build states for

        Returns:
            Dict mapping slot index to WidgetState
        """
        from zoneinfo import ZoneInfo

        states: dict[int, WidgetState] = {}

        # Get current time with HA timezone
        tz = resolve_hass_timezone(self.hass.config)
        now = datetime.now(tz=tz)

        for slot in layout.slots:
            widget = slot.widget
            if widget is None:
                continue

            # Snapshot primary + additional entity dependencies
            primary_entity, additional = build_entity_states(self.hass.states.get, widget)

            # Get pre-fetched chart history
            history: list[float] = []
            if isinstance(widget, ChartWidget) and widget.config.entity_id:
                history = self._chart_history.get(widget.config.entity_id, [])

            # Get pre-fetched candlestick data
            candlestick_data: list[tuple[float, float, float, float]] = []
            if isinstance(widget, CandlestickWidget) and widget.config.entity_id:
                candlestick_data = self._candlestick_data.get(widget.config.entity_id, [])

            # Get pre-fetched camera image or media album art
            image = None
            if isinstance(widget, CameraWidget) and widget.config.entity_id:
                image_bytes = self._camera_images.get(widget.config.entity_id)
                if image_bytes:
                    image = self._decode_cached_image(
                        widget.config.entity_id, image_bytes, "camera"
                    )
            elif isinstance(widget, MediaWidget) and widget.config.entity_id:
                image_bytes = self._media_images.get(widget.config.entity_id)
                if image_bytes:
                    image = self._decode_cached_image(widget.config.entity_id, image_bytes, "media")

            # Get pre-fetched weather forecast
            forecast: list[dict[str, Any]] = []
            if isinstance(widget, WeatherWidget) and widget.config.entity_id:
                forecast = self._weather_forecasts.get(widget.config.entity_id, [])

            # Handle clock widget timezone override
            widget_now = now
            if isinstance(widget, ClockWidget) and hasattr(widget, "timezone") and widget.timezone:
                with contextlib.suppress(Exception):
                    widget_tz = ZoneInfo(widget.timezone)
                    widget_now = datetime.now(tz=widget_tz)

            states[slot.index] = WidgetState(
                entity=primary_entity,
                entities=additional,
                history=history,
                candlestick_data=candlestick_data,
                image=image,
                forecast=forecast,
                now=widget_now,
            )

        return states

    def _render_display(self, pixel_brightness: int | None = None) -> tuple[bytes, bytes, str]:
        """Render the display image (runs in executor thread).

        Returns:
            Tuple of (payload_bytes, png_preview, filename). The payload
            is a JPEG for still screens, or an animated GIF when the
            Animations switch is on and the current view contains
            animated widgets.
        """
        # Resolve the layout to render (current screen, notification
        # override, or the welcome screen).
        if self._layouts and 0 <= self._current_screen < len(self._layouts):
            layout = self._layouts[self._current_screen]
            if time.time() < self._notification_expiry and self._notification_data:
                _LOGGER.debug("Rendering active notification")
                layout = self._create_notification_layout(self._notification_data)
        else:
            _LOGGER.debug("No screens configured, rendering welcome screen")
            layout = self._create_welcome_layout()

        _LOGGER.debug(
            "Rendering layout %s with %d widgets",
            type(layout).__name__,
            sum(1 for s in layout.slots if s.widget is not None),
        )
        widget_states = self._build_widget_states(layout)
        rotation = self.options.get(CONF_DISPLAY_ROTATION, DEFAULT_DISPLAY_ROTATION)
        pixel_factor = (
            self.options.get("pixel_brightness", 100)
            if pixel_brightness is None
            else pixel_brightness
        ) / 100.0
        if not 0 <= pixel_factor <= 1:
            raise ValueError("Pixel brightness must be between 0 and 100")

        # Animated path (opt-in): render CSS animations to a looping GIF.
        if (
            self.options.get(CONF_ENABLE_ANIMATIONS, DEFAULT_ENABLE_ANIMATIONS)
            and HAS_FRAMES
            and layout.has_animated_widgets()
        ):
            # The loop is the longest any animated widget asks for
            # (ambient animations want 2-4s; a short loop would visibly
            # jump). Frame count is capped to bound GIF size.
            requested = [
                slot.widget.animation_seconds()
                for slot in layout.slots
                if slot.widget is not None and slot.widget.is_animated()
            ]
            loop = max((s for s in requested if s), default=ANIMATION_SECONDS)
            loop = min(4.0, max(0.8, loop))
            # Slow ambient loops don't need full temporal resolution —
            # drop the rate so long loops stay within the size budget.
            fps = ANIMATION_FPS if loop <= 2.0 else 7
            frame_count = min(32, round(loop * fps))
            times = [i / fps for i in range(frame_count)]
            render_times = [0.0, *times] if not self._animation_renderer_warmed else times
            frames = layout.render_animation(self.renderer, widget_states, render_times)
            if frames and not self._animation_renderer_warmed:
                frames = frames[1:]
                self._animation_renderer_warmed = True
            if frames:
                frames = [ImageEnhance.Brightness(frame).enhance(pixel_factor) for frame in frames]
                gif_data = self.renderer.to_gif(frames, fps=fps, rotation=rotation)
                png_data = self.renderer.to_png(frames[0], rotation=rotation)
                if len(gif_data) <= MAX_IMAGE_SIZE:
                    return gif_data, png_data, "dashboard.gif"
                # The frame cap bounds typical output but not the encoded
                # byte size — high-entropy content can still blow the
                # device's upload budget. Ship the first frame as a still
                # instead of an upload the device would reject.
                _LOGGER.warning(
                    "Animated GIF is %d bytes (budget %d); uploading a still frame instead",
                    len(gif_data),
                    MAX_IMAGE_SIZE,
                )
                jpeg_quality = self.options.get(CONF_JPEG_QUALITY, DEFAULT_JPEG_QUALITY)
                jpeg_data = self.renderer.to_jpeg(
                    frames[0], quality=jpeg_quality, rotation=rotation
                )
                return jpeg_data, png_data, "dashboard.jpg"
            _LOGGER.warning("Animated render failed; falling back to a still frame")

        img, draw = self.renderer.create_canvas(background=layout.theme.background)
        layout.render(self.renderer, draw, widget_states)
        img = ImageEnhance.Brightness(img).enhance(pixel_factor)

        jpeg_quality = self.options.get(CONF_JPEG_QUALITY, DEFAULT_JPEG_QUALITY)
        jpeg_data = self.renderer.to_jpeg(img, quality=jpeg_quality, rotation=rotation)
        png_data = self.renderer.to_png(img, rotation=rotation)

        return jpeg_data, png_data, "dashboard.jpg"

    async def trigger_notification(self, data: dict[str, Any]) -> None:
        """Trigger a notification on this device.

        Args:
            data: Notification data (message, title, icon, duration, etc.)
        """
        duration = data.get("duration", 10)
        self._notification_data = data
        self._notification_expiry = time.time() + duration

        # Cancel any pending clear callback to prevent race conditions
        if self._notification_clear_handle is not None:
            self._notification_clear_handle.cancel()

        # Schedule cleanup and store handle for potential cancellation
        self._notification_clear_handle = self.hass.loop.call_later(
            duration, self._clear_notification
        )

        # Force immediate refresh
        await self.async_request_refresh()

    def _clear_notification(self) -> None:
        """Clear the active notification and refresh."""
        self._notification_expiry = 0
        self._notification_data = None
        self._notification_clear_handle = None
        # Use fire-and-forget for the refresh since this is a callback
        self.hass.async_create_task(self.async_request_refresh())

    def _create_notification_layout(self, data: dict[str, Any]) -> Layout:
        """Create a layout for a notification.

        Args:
            data: Notification data

        Returns:
            Layout: HeroSimpleLayout (with message) or FullscreenLayout (image only)
        """
        message = data.get("message")

        # Scenario 1: No message -> Fullscreen Layout (Image/Icon only)
        if not message:
            layout = FullscreenLayout()
            # Apply theme if specified
            theme_name = data.get("theme", THEME_WATCHOS)
            layout.theme = get_theme(theme_name)

            hero_widget = None
            image_url = data.get("image")

            if image_url:
                hero_widget = CameraWidget(
                    WidgetConfig(
                        widget_type="camera",
                        slot=0,
                        entity_id=image_url,
                        options={
                            # contain ensures full image visible, cover fills screen
                            "fit": "contain",
                        },
                    )
                )

            if not hero_widget:
                # Default to Icon — IconWidget falls back to the active
                # theme's accent color (matches whatever theme the user
                # picked for the notification).
                icon = data.get("icon", "mdi:bell-ring")
                hero_widget = IconWidget(
                    WidgetConfig(
                        widget_type="icon",
                        slot=0,
                        options={
                            "icon": icon,
                            "size": "huge",  # This option is now supported by IconWidget
                            "show_panel": False,  # Clean fullscreen look
                        },
                    )
                )
            layout.set_widget(0, hero_widget)
            return layout

        # Scenario 2: Message exists -> Hero Simple Layout
        layout = HeroSimpleLayout()

        # Apply theme if specified
        theme_name = data.get("theme", THEME_WATCHOS)
        layout.theme = get_theme(theme_name)

        # Slot 0 (Hero): Icon or Image
        hero_widget = None
        image_url = data.get("image")
        if image_url:
            hero_widget = CameraWidget(
                WidgetConfig(
                    widget_type="camera", slot=0, entity_id=image_url, options={"fit": "contain"}
                )
            )

        if not hero_widget:
            # Default to Icon — falls back to the active theme's accent color.
            icon = data.get("icon", "mdi:bell-ring")
            hero_widget = IconWidget(
                WidgetConfig(
                    widget_type="icon",
                    slot=0,
                    options={
                        "icon": icon,
                        "size": "huge",  # Force huge icon
                    },
                )
            )
        layout.set_widget(0, hero_widget)

        # Slot 1 (Footer): Message — defaults to theme.text_primary.
        text_widget = TextWidget(
            WidgetConfig(
                widget_type="text",
                slot=1,
                options={
                    "text": message,
                    "size": "medium",
                    "align": "center",
                },
            )
        )
        layout.set_widget(1, text_widget)

        return layout

    async def _async_update_data(self) -> dict[str, Any]:
        """Serialize event, manual, and polling uploads to the same display."""
        async with self._display_update_lock:
            return await self._async_update_display()

    async def _async_update_display(self) -> dict[str, Any]:
        """Fetch data and update display.

        Implements exponential backoff when device is offline to reduce
        log spam and resource usage. When the device comes back online,
        the update interval is restored to normal.

        Returns:
            Dictionary with update status
        """
        try:
            if self._paused:
                return {"success": True, "paused": True}

            # Every caller, including events and manual refresh, respects the
            # same deadline. Changing HA's polling interval alone is insufficient.
            if self._device_offline and time.monotonic() < self._next_retry_at:
                raise UpdateFailed("Device offline: waiting for scheduled recovery probe")  # noqa: TRY301

            # If device was offline, do a lightweight connectivity check first
            # to avoid expensive rendering operations
            if self._device_offline:
                try:
                    result = await self.device.test_connection()
                except Exception as conn_err:
                    # test_connection itself failed - treat as still offline
                    self._consecutive_failures += 1
                    self._apply_backoff()
                    self._log_offline_status(str(conn_err))
                    raise UpdateFailed(f"Device offline: {conn_err}") from conn_err

                if not result.success:
                    # Still offline - update backoff and raise
                    self._consecutive_failures += 1
                    self._apply_backoff()
                    error_msg = result.message or "Connection failed"
                    self._log_offline_status(error_msg)
                    raise UpdateFailed(f"Device offline: {error_msg}")  # noqa: TRY301

                # Verify delivery before clearing the failure streak.
                _LOGGER.info(
                    "GeekMagic device %s probe succeeded after %d failures; "
                    "verifying display update",
                    self.device.host,
                    self._consecutive_failures,
                )
                # A probe alone does not prove dashboard delivery recovered.

            _LOGGER.debug(
                "Starting display update for screen %d/%d (%s)",
                self._current_screen + 1,
                len(self._layouts),
                self.current_screen_name,
            )

            # Check for auto-cycling
            cycle_interval = self.options.get(
                CONF_SCREEN_CYCLE_INTERVAL, DEFAULT_SCREEN_CYCLE_INTERVAL
            )
            if cycle_interval > 0 and len(self._layouts) > 1:
                now = time.time()
                if now - self._last_screen_change >= cycle_interval:
                    old_screen = self._current_screen
                    self._current_screen = (self._current_screen + 1) % len(self._layouts)
                    self._last_screen_change = now
                    _LOGGER.debug(
                        "Auto-cycled screen from %d to %d",
                        old_screen,
                        self._current_screen,
                    )

            # Poll device brightness on first update and every 10 minutes
            now = time.time()
            if (
                self._device_brightness is None
                or now - self._last_brightness_poll >= self._brightness_poll_interval
            ):
                try:
                    self._device_brightness = await self.device.get_brightness()
                    self._last_brightness_poll = now
                    _LOGGER.debug("Polled device brightness: %d", self._device_brightness)
                except Exception as e:
                    _LOGGER.debug("Failed to poll device brightness: %s", e)

            # Fetch device state and storage info
            self._device_state = await self.device.get_state()
            self._space_info = await self.device.get_space()

            # Sync display mode with device state on first poll
            # If device is in a built-in theme, respect that
            if self._device_state and self._device_state.theme is not None:
                device_theme = self._device_state.theme
                if (
                    self.device.is_builtin_theme(device_theme)
                    and self._display_mode == "custom"
                    and not self._custom_display_requested
                ):
                    # Device is in built-in mode but we thought we were in custom
                    # This can happen on startup - sync to device state
                    _LOGGER.debug(
                        "Syncing display mode from device: builtin (theme=%d)",
                        device_theme,
                    )
                    self._display_mode = "builtin"
                    self._builtin_theme = device_theme

            # Skip rendering when in built-in mode
            # The device handles display in built-in modes (Clock, Weather, System Info)
            if self._display_mode == "builtin":
                _LOGGER.debug(
                    "Skipping render - device in built-in mode (theme=%d)",
                    self._builtin_theme,
                )
                self._reset_backoff()
                return {
                    "success": True,
                    "builtin_mode": True,
                    "theme": self._builtin_theme,
                }

            # Pre-fetch async data (camera images, media art, chart history, weather forecasts)
            # (must be done in async context)
            await self._async_fetch_camera_images()
            await self._async_fetch_media_images()
            await self._async_fetch_chart_history()
            await self._async_fetch_candlestick_history()
            await self._async_fetch_weather_forecasts()

            # Render image in executor to avoid blocking the event loop
            # (Pillow image operations are CPU-intensive)
            rendered_pixel_brightness = self.options.get("pixel_brightness", 100)
            payload, png_data, filename = await self.hass.async_add_executor_job(
                self._render_display, rendered_pixel_brightness
            )

            # Only update preview image on config changes or manual refresh
            # (prevents HA UI from refreshing during periodic updates)
            self._preview_just_updated = self._update_preview
            if self._update_preview:
                self._last_image = png_data
                self._update_preview = False

            _LOGGER.debug(
                "Rendered %s: %d bytes (PNG preview %d bytes)",
                filename,
                len(payload),
                len(png_data),
            )

            manage_album = bool(self.options.get(CONF_MANAGE_PRO_ALBUM, False))
            await self.device.display_rendered_dashboard(
                RenderedDashboardRequest(
                    image_data=payload,
                    filename=filename,
                    allow_destructive_album_management=manage_album,
                    try_menu_navigation=False,
                )
            )

            # Track success status
            self.applied_pixel_brightness = rendered_pixel_brightness
            self._last_update_success = True
            self._last_update_time = time.time()
            self._last_delivery_monotonic = time.monotonic()
            self._reset_backoff()

            _LOGGER.debug(
                "Display update completed: screen=%s, size=%.1fKB",
                self.current_screen_name,
                len(payload) / 1024,
            )

            return {
                "success": True,
                "size_kb": len(payload) / 1024,
                "current_screen": self._current_screen,
                "screen_name": self.current_screen_name,
            }

        except UpdateFailed:
            # Re-raise UpdateFailed without additional logging (already logged)
            self._last_update_success = False
            raise
        except Exception as err:
            self._last_update_success = False
            self._consecutive_failures += 1
            self._device_offline = True
            self._apply_backoff()
            self._log_connection_error(err)
            raise UpdateFailed(f"Error updating display: {err}") from err

    def _apply_backoff(self) -> None:
        """Apply exponential backoff to update interval.

        Increases the update interval based on consecutive failures,
        capped at MAX_BACKOFF_MULTIPLIER times the base interval.
        """
        # Calculate backoff: 1, 2, 4, 8, ... up to MAX_BACKOFF_MULTIPLIER
        multiplier = min(2 ** min(self._consecutive_failures, 10), MAX_BACKOFF_MULTIPLIER)
        new_interval = min(300, min(self._base_update_interval, 30) * multiplier)
        self._next_retry_at = time.monotonic() + new_interval
        self.update_interval = timedelta(seconds=new_interval)
        _LOGGER.debug(
            "Applied backoff: interval=%ds (multiplier=%dx, failures=%d)",
            new_interval,
            multiplier,
            self._consecutive_failures,
        )

    def _reset_backoff(self) -> None:
        """Reset backoff state after successful connection."""
        self._consecutive_failures = 0
        self._device_offline = False
        self._next_retry_at = 0
        self.update_interval = timedelta(seconds=self._base_update_interval)

    def _log_offline_status(self, message: str) -> None:
        """Log device offline status with smart verbosity.

        Logs at warning level on first failure and periodically,
        debug level otherwise to reduce log spam.

        Args:
            message: Error message to include
        """
        if self._consecutive_failures == 1:
            # First failure - log at warning level with full details
            _LOGGER.warning(
                "GeekMagic device %s is offline: %s. Will retry with exponential backoff.",
                self.device.host,
                message,
            )
        elif self._consecutive_failures % BACKOFF_LOG_INTERVAL == 0:
            # Periodic summary - log at warning level
            interval = (
                int(self.update_interval.total_seconds())
                if self.update_interval
                else self._base_update_interval
            )
            _LOGGER.warning(
                "GeekMagic device %s still offline after %d attempts (retry interval: %ds)",
                self.device.host,
                self._consecutive_failures,
                interval,
            )
        else:
            # Subsequent failures - log at debug level only
            _LOGGER.debug(
                "GeekMagic device %s offline (attempt %d): %s",
                self.device.host,
                self._consecutive_failures,
                message,
            )

    def _log_connection_error(self, err: Exception) -> None:
        """Log connection error with smart verbosity.

        Logs full exception on first failure and periodically,
        abbreviated message otherwise to reduce log spam.

        Args:
            err: The exception that occurred
        """
        if self._consecutive_failures == 1:
            # First failure - log at warning level with exception info
            _LOGGER.warning(
                "GeekMagic device %s connection failed: %s. Will retry with exponential backoff.",
                self.device.host,
                err,
            )
        elif self._consecutive_failures % BACKOFF_LOG_INTERVAL == 0:
            # Periodic summary - log at warning level
            interval = (
                int(self.update_interval.total_seconds())
                if self.update_interval
                else self._base_update_interval
            )
            _LOGGER.warning(
                "GeekMagic device %s still failing after %d attempts: %s (retry interval: %ds)",
                self.device.host,
                self._consecutive_failures,
                err,
                interval,
            )
        else:
            # Subsequent failures - log at debug level only
            _LOGGER.debug(
                "GeekMagic update failed (attempt %d): %s",
                self._consecutive_failures,
                err,
            )

    @property
    def last_image(self) -> bytes | None:
        """Get the last rendered image as PNG bytes."""
        return self._last_image

    @property
    def preview_just_updated(self) -> bool:
        """Check if preview was updated in the last refresh cycle."""
        return self._preview_just_updated

    @property
    def device_name(self) -> str:
        """Get device display name."""
        if self.config_entry and self.config_entry.title:
            return self.config_entry.title
        return f"GeekMagic {self.device.host}"

    @property
    def device_version(self) -> str | None:
        """Get device firmware version."""
        return self.device.firmware_version

    @property
    def last_update_success(self) -> bool:
        """Check if last update was successful."""
        return self._last_update_success

    @last_update_success.setter
    def last_update_success(self, value: bool) -> None:
        """Set last update success status."""
        self._last_update_success = value

    @property
    def last_update_time(self) -> float | None:
        """Get timestamp of last successful update."""
        return self._last_update_time

    @property
    def brightness(self) -> int:
        """Get current brightness setting."""
        return self.options.get("brightness", 50)

    @property
    def entry(self):
        """Get config entry (alias for config_entry)."""
        return self.config_entry

    @property
    def device_state(self) -> DeviceState | None:
        """Get current device state."""
        return self._device_state

    @property
    def device_brightness(self) -> int | None:
        """Get device brightness from /brt.json endpoint."""
        return self._device_brightness

    @device_brightness.setter
    def device_brightness(self, value: int) -> None:
        """Set device brightness cache."""
        self._device_brightness = value

    @property
    def is_active(self) -> bool:
        """Return True when the display is active (not paused/sleeping)."""
        return not self._paused

    @property
    def space_info(self) -> SpaceInfo | None:
        """Get device storage info."""
        return self._space_info

    def get_store(self) -> GeekMagicStore | None:
        """Get global views store."""
        return self._get_store()

    def set_current_screen(self, index: int) -> None:
        """Set current screen index."""
        self._current_screen = index

    @property
    def display_mode(self) -> str:
        """Get current display mode ('custom' or 'builtin')."""
        return self._display_mode

    @property
    def builtin_theme(self) -> int:
        """Get current builtin theme number when in builtin mode."""
        return self._builtin_theme

    def set_display_mode(self, mode: str, value: int = 0) -> None:
        """Set display mode.

        Args:
            mode: Either 'custom' or 'builtin'
            value: For 'custom', the view index. For 'builtin', the theme number.
        """
        self._display_mode = mode
        if mode == "builtin":
            self._builtin_theme = value
            self._custom_display_requested = False
        else:
            # Custom mode - value is view index
            self._current_screen = value
            self._last_screen_change = time.time()
            self._custom_display_requested = True

    async def async_set_brightness(self, brightness: int) -> None:
        """Set display brightness.

        Args:
            brightness: Brightness level 0-100
        """
        await self.device.set_brightness(brightness)

    async def async_set_active(self, active: bool) -> None:
        """Pause or resume the render/upload cycle.

        When paused: stores current brightness, dims screen to 0, and skips
        all rendering and uploading until resumed. Intended for presence-based
        automation (turn off when room is empty).

        When resumed: restores brightness and triggers an immediate refresh.

        Args:
            active: True to resume, False to pause/sleep
        """
        if active:
            self._paused = False
            if self._pre_pause_brightness is not None:
                await self.device.set_brightness(self._pre_pause_brightness)
                self._device_brightness = self._pre_pause_brightness
                self._pre_pause_brightness = None
            _LOGGER.debug("Display activated, triggering refresh")
            await self.async_request_refresh()
        else:
            if not self._paused:
                self._pre_pause_brightness = self._device_brightness
            await self.device.set_brightness(0)
            self._device_brightness = 0
            self._paused = True
            _LOGGER.debug("Display paused (pre-pause brightness: %s)", self._pre_pause_brightness)
            self.async_update_listeners()

    async def async_refresh_display(self) -> None:
        """Force an immediate display refresh.

        If we were in builtin mode, this switches back to custom mode
        and ensures the device is in custom image mode.
        """
        # If switching from builtin to custom, ensure device is in custom image mode
        if self._display_mode == "builtin":
            _LOGGER.debug("Switching from builtin to custom mode")
            self._display_mode = "custom"
        self._custom_display_requested = True

        # Ensure device is in custom image mode
        await self.device.set_theme_custom()

        self._update_preview = True  # Update preview on manual refresh
        await self.async_request_refresh()

    async def async_reload_views(self) -> None:
        """Reload views from store and refresh display.

        Call this when a global view's content has been updated.
        """
        self._setup_screens()
        if self.options.get(CONF_ASSIGNED_VIEWS):
            self._display_mode = "custom"
            self._custom_display_requested = True
        self._update_preview = True
        await self.async_request_refresh()

    async def _async_fetch_camera_images(self) -> None:
        """Pre-fetch camera images for all camera widgets.

        This must be called from the async context before rendering,
        since camera.async_get_image() is async.
        """
        from homeassistant.components.camera import async_get_image

        # Find all camera/image widgets in current layout
        camera_entity_ids: set[str] = set()
        other_entity_ids: set[str] = set()

        if self._layouts and 0 <= self._current_screen < len(self._layouts):
            layout = self._layouts[self._current_screen]
            for slot in layout.slots:
                if slot.widget and isinstance(slot.widget, CameraWidget):
                    entity_id = slot.widget.config.entity_id
                    if entity_id:
                        if entity_id.startswith("camera."):
                            camera_entity_ids.add(entity_id)
                        else:
                            other_entity_ids.add(entity_id)

        # Also collect entities from notification
        if self._notification_data:
            image_source = self._notification_data.get("image")
            if image_source:
                if image_source.startswith("camera."):
                    camera_entity_ids.add(image_source)
                else:
                    other_entity_ids.add(image_source)

        # Fetch non-camera entities first (they populate the same cache)
        for entity_id in other_entity_ids:
            await self._async_fetch_url_image_to_cache(entity_id)

        # Fetch images for each camera
        for entity_id in camera_entity_ids:
            try:
                image = await async_get_image(self.hass, entity_id)
                if image and image.content:
                    self._camera_images[entity_id] = image.content
                    _LOGGER.debug(
                        "Fetched camera image for %s: %d bytes",
                        entity_id,
                        len(image.content),
                    )
            except Exception as e:
                _LOGGER.debug("Failed to fetch camera image for %s: %s", entity_id, e)

    async def _async_fetch_url_image_to_cache(self, source: str) -> None:
        """Fetch image from entity_picture and save to camera image cache.

        Args:
            source: Entity ID
        """
        # Get state for the entity
        image_url = None
        state = self.hass.states.get(source)
        if state:
            image_url = state.attributes.get("entity_picture")

        # Only allow internal Home Assistant URLs (starting with /)
        if not image_url or not image_url.startswith("/"):
            return

        try:
            base_url = get_url(self.hass)
        except NoURLAvailableError:
            _LOGGER.debug("No base URL available for entity picture fetch")
            return

        # Ensure base_url doesn't have trailing slash and image_url has leading slash
        full_url = f"{base_url.rstrip('/')}/{image_url.lstrip('/')}"

        try:
            # Use Home Assistant's managed session for proper SSL/auth handling
            session = async_get_clientsession(self.hass)
            async with session.get(full_url, timeout=10) as response:
                if response.status == 200:
                    image_data = await response.read()
                    self._camera_images[source] = image_data
                    _LOGGER.debug(
                        "Fetched image for notification from %s: %d bytes",
                        source,
                        len(image_data),
                    )
                else:
                    _LOGGER.debug(
                        "Failed to fetch notification image from %s: HTTP %d",
                        source,
                        response.status,
                    )
        except Exception as e:
            _LOGGER.debug("Failed to fetch notification image from %s: %s", source, e)

    def get_camera_image(self, entity_id: str) -> bytes | None:
        """Get pre-fetched camera image.

        Args:
            entity_id: Camera entity ID

        Returns:
            Image bytes or None if not available
        """
        return self._camera_images.get(entity_id)

    async def _async_fetch_media_images(self) -> None:
        """Pre-fetch album art images for all media player widgets.

        Fetches entity_picture URLs from media player entities and downloads
        the album art images for display.
        """
        # Find all media widgets in current layout
        media_entity_ids: set[str] = set()

        if self._layouts and 0 <= self._current_screen < len(self._layouts):
            layout = self._layouts[self._current_screen]
            for slot in layout.slots:
                if slot.widget and isinstance(slot.widget, MediaWidget):
                    entity_id = slot.widget.config.entity_id
                    if entity_id:
                        media_entity_ids.add(entity_id)

        if not media_entity_ids:
            return

        # Fetch album art for each media player
        for entity_id in media_entity_ids:
            state = self.hass.states.get(entity_id)
            if state is None:
                continue

            entity_picture = state.attributes.get("entity_picture")
            if not entity_picture:
                # No art available — drop cached bytes and reset warn state
                self._media_images.pop(entity_id, None)
                self._media_image_warned.discard(entity_id)
                continue

            # Some integrations (Music Assistant, certain Spotify/Sonos configs)
            # expose entity_picture as a full http(s):// URL — fetch those directly.
            # Internal paths like /api/media_player_proxy/... are joined with the
            # configured HA base URL.
            if entity_picture.startswith(("http://", "https://")):
                image_url = entity_picture
            elif entity_picture.startswith("/"):
                try:
                    base_url = get_url(self.hass)
                except NoURLAvailableError:
                    _LOGGER.debug(
                        "No base URL available to fetch album art for %s",
                        entity_id,
                    )
                    continue
                image_url = f"{base_url.rstrip('/')}/{entity_picture.lstrip('/')}"
            else:
                self._media_images.pop(entity_id, None)
                self._log_media_fetch_failure(
                    entity_id,
                    entity_picture,
                    f"unsupported entity_picture scheme: {entity_picture[:40]!r}",
                )
                continue

            try:
                # Use Home Assistant's managed session so media proxy requests
                # carry the right auth/cookies.
                session = async_get_clientsession(self.hass)
                async with session.get(image_url, timeout=10) as response:
                    if response.status == 200:
                        image_data = await response.read()
                        self._media_images[entity_id] = image_data
                        self._media_image_warned.discard(entity_id)
                        _LOGGER.debug(
                            "Fetched album art for %s: %d bytes",
                            entity_id,
                            len(image_data),
                        )
                    else:
                        self._media_images.pop(entity_id, None)
                        self._log_media_fetch_failure(
                            entity_id, image_url, f"HTTP {response.status}"
                        )
            except Exception as e:
                self._media_images.pop(entity_id, None)
                self._log_media_fetch_failure(entity_id, image_url, str(e) or type(e).__name__)

    def _log_media_fetch_failure(self, entity_id: str, url: str, reason: str) -> None:
        """Log a media-image fetch failure WARNING once per entity, then DEBUG.

        On the first failure for an entity since its last success, log at WARNING
        so users notice missing album art without enabling DEBUG. Subsequent
        failures for the same entity log at DEBUG to avoid spam. A successful
        fetch clears the warned flag — see ``_async_fetch_media_images``.
        """
        if entity_id in self._media_image_warned:
            _LOGGER.debug(
                "Failed to fetch album art for %s from %s: %s",
                entity_id,
                url,
                reason,
            )
            return
        self._media_image_warned.add(entity_id)
        _LOGGER.warning(
            "Failed to fetch album art for %s from %s: %s "
            "(further failures for this entity will be logged at DEBUG)",
            entity_id,
            url,
            reason,
        )

    def _decode_cached_image(self, entity_id: str, image_bytes: bytes, kind: str):
        """Decode pre-fetched image bytes for an entity; log+evict on failure.

        ``Image.open`` is lazy and only reads the header — the actual decode
        happens later (e.g. in widget render code) where there is no logging
        hook and a corrupt image silently downgrades to a text fallback.
        Calling ``.load()`` here forces the decode so errors surface where we
        can log them and drop the bad bytes from the cache.
        """
        from io import BytesIO

        from PIL import Image

        cache = self._media_images if kind == "media" else self._camera_images
        try:
            decoded = Image.open(BytesIO(image_bytes))
            decoded.load()
        except Exception as e:
            _LOGGER.warning(
                "Failed to decode %s image for %s (%d bytes): %s",
                kind,
                entity_id,
                len(image_bytes),
                e,
            )
            cache.pop(entity_id, None)
            return None
        else:
            return decoded

    def _fetch_entity_history(self, entity_id: str, start: datetime, end: datetime) -> list:
        """Fetch history for an entity (sync, runs in executor).

        Uses keyword arguments for state_changes_during_period since
        async_add_executor_job passes positional args and the function
        has many optional parameters with defaults.

        Args:
            entity_id: Entity ID to fetch history for
            start: Start time (datetime)
            end: End time (datetime)

        Returns:
            List of State objects for the entity
        """
        from homeassistant.components.recorder import history

        # state_changes_during_period returns dict[entity_id, list[State]]
        # We need keyword arguments here since the function has many optional params
        result = history.state_changes_during_period(
            self.hass,
            start,
            end,
            entity_id,
            include_start_time_state=True,
            no_attributes=True,
        )
        return result.get(entity_id, [])

    async def _async_fetch_chart_history(self) -> None:
        """Pre-fetch history data for all chart widgets.

        This must be called from the async context before rendering,
        since recorder queries are async.
        """
        # Find all chart widgets in current layout
        chart_widgets: list[tuple[str, ChartWidget]] = []

        if self._layouts and 0 <= self._current_screen < len(self._layouts):
            layout = self._layouts[self._current_screen]
            for slot in layout.slots:
                if slot.widget and isinstance(slot.widget, ChartWidget):
                    entity_id = slot.widget.config.entity_id
                    if entity_id:
                        chart_widgets.append((entity_id, slot.widget))

        if not chart_widgets:
            return

        # Get recorder instance
        try:
            from homeassistant.components.recorder import get_instance
        except ImportError:
            _LOGGER.debug("Recorder not available, charts will show no data")
            return

        # get_instance() raises KeyError if recorder not available
        try:
            recorder = get_instance(self.hass)
        except KeyError:
            _LOGGER.debug("Recorder instance not available")
            return

        now = dt_util.utcnow()

        for entity_id, widget in chart_widgets:
            try:
                hours = widget.hours
                start_time = now - timedelta(hours=hours)

                # Use wrapper method to fetch history with keyword arguments
                # (async_add_executor_job only supports positional args, but
                # state_changes_during_period needs keyword args for its many optional params)
                history_states = await recorder.async_add_executor_job(
                    self._fetch_entity_history,
                    entity_id,
                    start_time,
                    now,
                )

                if history_states:
                    values = resample_history(history_states, start_time, now)

                    if values:
                        # Store in coordinator for state building
                        self._chart_history[entity_id] = values
                        _LOGGER.debug(
                            "Fetched %d history points for %s",
                            len(values),
                            entity_id,
                        )
                    else:
                        _LOGGER.debug(
                            "No numeric values in history for %s",
                            entity_id,
                        )
                else:
                    _LOGGER.debug("No history returned for %s", entity_id)
            except Exception as e:
                _LOGGER.warning("Failed to fetch history for %s: %s", entity_id, e)

    async def _async_fetch_candlestick_history(self) -> None:
        """Pre-fetch history and aggregate OHLC data for all candlestick widgets."""
        # Find all candlestick widgets in current layout
        candlestick_widgets: list[tuple[str, CandlestickWidget]] = []

        if self._layouts and 0 <= self._current_screen < len(self._layouts):
            layout = self._layouts[self._current_screen]
            for slot in layout.slots:
                if slot.widget and isinstance(slot.widget, CandlestickWidget):
                    entity_id = slot.widget.config.entity_id
                    if entity_id:
                        candlestick_widgets.append((entity_id, slot.widget))

        if not candlestick_widgets:
            return

        # Get recorder instance
        try:
            from homeassistant.components.recorder import get_instance
        except ImportError:
            _LOGGER.debug("Recorder not available, candlestick charts will show no data")
            return

        try:
            recorder = get_instance(self.hass)
        except KeyError:
            _LOGGER.debug("Recorder instance not available")
            return

        now = dt_util.utcnow()

        for entity_id, widget in candlestick_widgets:
            try:
                hours = widget.hours
                start_time = now - timedelta(hours=hours)

                history_states = await recorder.async_add_executor_job(
                    self._fetch_entity_history,
                    entity_id,
                    start_time,
                    now,
                )

                if history_states:
                    timestamped = extract_timestamped_values(history_states)

                    if timestamped:
                        candles = aggregate_ohlc(
                            timestamped,
                            widget.interval_seconds,
                            widget.candle_count,
                        )
                        if candles:
                            self._candlestick_data[entity_id] = candles
                            _LOGGER.debug(
                                "Aggregated %d candles for %s",
                                len(candles),
                                entity_id,
                            )
                    else:
                        _LOGGER.debug(
                            "No numeric timestamped values for %s",
                            entity_id,
                        )
                else:
                    _LOGGER.debug("No history returned for candlestick %s", entity_id)
            except Exception as e:
                _LOGGER.warning("Failed to fetch candlestick history for %s: %s", entity_id, e)

    async def _async_fetch_weather_forecasts(self) -> None:
        """Pre-fetch forecast data for all weather widgets.

        This must be called from the async context before rendering,
        since weather.get_forecasts is a service call that requires async.

        Uses the weather.get_forecasts service introduced in Home Assistant 2023.9,
        since the forecast attribute was removed from weather entities in 2024.3.
        """
        # Find all weather widgets in current layout
        weather_entity_ids: set[str] = set()

        if self._layouts and 0 <= self._current_screen < len(self._layouts):
            layout = self._layouts[self._current_screen]
            for slot in layout.slots:
                if slot.widget and isinstance(slot.widget, WeatherWidget):
                    entity_id = slot.widget.config.entity_id
                    if entity_id:
                        weather_entity_ids.add(entity_id)

        if not weather_entity_ids:
            return

        # Fetch forecast for each weather entity
        for entity_id in weather_entity_ids:
            try:
                # Use daily forecast type (most common for weather displays)
                response = await self.hass.services.async_call(
                    "weather",
                    "get_forecasts",
                    {"type": "daily"},
                    target={"entity_id": entity_id},
                    blocking=True,
                    return_response=True,
                )

                forecast_response = response.get(entity_id) if isinstance(response, dict) else None
                if isinstance(forecast_response, dict):
                    forecast = forecast_response.get("forecast", [])
                    self._weather_forecasts[entity_id] = forecast
                    _LOGGER.debug(
                        "Fetched %d forecast days for %s",
                        len(forecast),
                        entity_id,
                    )
            except Exception as e:
                _LOGGER.debug("Failed to fetch forecast for %s: %s", entity_id, e)
