"""Coordinator tests for Codex quota formats and one-shot refresh timing."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from io import BytesIO
from unittest.mock import AsyncMock, MagicMock

import pytest
from PIL import Image

from custom_components.geekmagic.const import (
    CONF_LAYOUT,
    CONF_REFRESH_INTERVAL,
    CONF_SCREENS,
    CONF_WIDGETS,
    LAYOUT_FULLSCREEN,
)
from custom_components.geekmagic.coordinator import GeekMagicCoordinator
from custom_components.geekmagic.models import FirmwareCapabilities

ENTITY_ID = "sensor.codex_usage_codex_weekly_remaining"


def quota_options() -> dict:
    """Build the exact one-widget fullscreen view configuration."""
    return {
        CONF_REFRESH_INTERVAL: 60,
        CONF_SCREENS: [
            {
                "name": "Codex Weekly",
                CONF_LAYOUT: LAYOUT_FULLSCREEN,
                CONF_WIDGETS: [
                    {
                        "type": "codex_quota",
                        "slot": 0,
                        "entity_id": ENTITY_ID,
                        "options": {
                            "reset_at_attribute": "secondary_reset_at",
                            "reset_after_attribute": "secondary_reset_after_seconds",
                            "captured_at_attribute": "captured_at",
                        },
                    }
                ],
            }
        ],
    }


def device(*, supports_gif: bool) -> MagicMock:
    """Build a coordinator-ready display mock."""
    result = MagicMock()
    result.host = "192.168.0.146"
    result.model = "ultra"
    result.capabilities = FirmwareCapabilities(
        profile_id="ultra",
        display_name="HelloCubic-Lite",
        supports_rendered_dashboard=True,
        supports_animated_gif=supports_gif,
    )
    result.display_rendered_dashboard = AsyncMock()
    result.get_brightness = AsyncMock(return_value=50)
    result.get_state = AsyncMock(return_value=None)
    result.get_space = AsyncMock(return_value=None)
    result.is_builtin_theme = MagicMock(return_value=False)
    return result


def set_quota(hass, remaining: int, seconds: int) -> None:
    """Set a live HA entity with one stable absolute reset epoch."""
    reset_at = datetime.now(tz=UTC) + timedelta(seconds=seconds)
    hass.states.async_set(
        ENTITY_ID,
        str(remaining),
        {
            "secondary_reset_at": reset_at.timestamp(),
            "secondary_reset_after_seconds": seconds,
            "captured_at": datetime.now(tz=UTC).isoformat(),
        },
    )


def test_normal_quota_renders_dashboard_jpg(hass) -> None:
    """Normal Codex states retain the existing JPEG transport."""
    set_quota(hass, 73, 7200)
    coordinator = GeekMagicCoordinator(hass, device(supports_gif=True), quota_options())

    rendered = coordinator._render_display()

    assert rendered.filename == "dashboard.jpg"
    assert rendered.media_type == "image/jpeg"
    assert rendered.image_data.startswith(b"\xff\xd8")
    assert rendered.preview_png.startswith(b"\x89PNG")


def test_full_quota_with_gif_capability_has_two_frames(hass) -> None:
    """A capable device receives one looping two-frame GIF."""
    set_quota(hass, 100, 7200)
    coordinator = GeekMagicCoordinator(hass, device(supports_gif=True), quota_options())

    rendered = coordinator._render_display()

    assert rendered.filename == "dashboard.gif"
    assert rendered.media_type == "image/gif"
    image = Image.open(BytesIO(rendered.image_data))
    assert image.n_frames == 2
    assert image.info["loop"] == 0
    assert [(image.seek(index), image.info["duration"])[1] for index in range(image.n_frames)] == [
        1000,
        1000,
    ]


def test_full_quota_without_gif_capability_stays_jpeg(hass) -> None:
    """An unconfirmed device uses the explicit alternating-JPEG fallback."""
    set_quota(hass, 100, 7200)
    coordinator = GeekMagicCoordinator(hass, device(supports_gif=False), quota_options())

    rendered = coordinator._render_display()

    assert rendered.filename == "dashboard.jpg"
    assert rendered.image_data.startswith(b"\xff\xd8")


def test_under_hour_schedules_one_tick_without_duplicates(hass) -> None:
    """Second-bearing countdowns maintain exactly one one-shot timer."""
    set_quota(hass, 18, 3599)
    coordinator = GeekMagicCoordinator(hass, device(supports_gif=False), quota_options())
    snapshot = coordinator._active_codex_quota_snapshot()

    coordinator._schedule_codex_tick_if_needed(snapshot, "dashboard.jpg")
    first_handle = coordinator._codex_tick_handle
    coordinator._schedule_codex_tick_if_needed(snapshot, "dashboard.jpg")

    assert first_handle is not None and first_handle.cancelled()
    assert coordinator._codex_tick_handle is not None
    coordinator._cancel_codex_tick()


def test_hour_or_more_does_not_schedule_fast_tick(hass) -> None:
    """Minute-precision countdowns rely on the configured base interval."""
    set_quota(hass, 18, 3601)
    coordinator = GeekMagicCoordinator(hass, device(supports_gif=False), quota_options())

    coordinator._schedule_codex_tick_if_needed(
        coordinator._active_codex_quota_snapshot(), "dashboard.jpg"
    )

    assert coordinator._codex_tick_handle is None


def test_local_full_gif_does_not_schedule_network_tick(hass) -> None:
    """A local animated GIF is not re-uploaded every second."""
    set_quota(hass, 100, 120)
    coordinator = GeekMagicCoordinator(hass, device(supports_gif=True), quota_options())

    coordinator._schedule_codex_tick_if_needed(
        coordinator._active_codex_quota_snapshot(), "dashboard.gif"
    )

    assert coordinator._codex_tick_handle is None


def test_full_jpeg_fallback_schedules_tick_even_with_long_reset(hass) -> None:
    """The fallback alternates frames every second regardless of reset distance."""
    set_quota(hass, 100, 7200)
    coordinator = GeekMagicCoordinator(hass, device(supports_gif=False), quota_options())

    coordinator._schedule_codex_tick_if_needed(
        coordinator._active_codex_quota_snapshot(), "dashboard.jpg"
    )

    assert coordinator._codex_tick_handle is not None
    coordinator._cancel_codex_tick()


@pytest.mark.asyncio
async def test_update_uploads_rendered_filename_and_shutdown_cancels_tick(hass) -> None:
    """Live update uses RenderedDisplay filename and shutdown cancels its timer."""
    set_quota(hass, 100, 7200)
    mock_device = device(supports_gif=False)
    coordinator = GeekMagicCoordinator(hass, mock_device, quota_options())

    result = await coordinator._async_update_data()

    request = mock_device.display_rendered_dashboard.await_args.args[0]
    assert request.filename == "dashboard.jpg"
    assert result["filename"] == "dashboard.jpg"
    assert coordinator._codex_tick_handle is not None
    await coordinator.async_shutdown()
    assert coordinator._codex_tick_handle is None
