"""Regression coverage for the October display outage."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.helpers.update_coordinator import UpdateFailed

from custom_components.geekmagic.coordinator import GeekMagicCoordinator
from custom_components.geekmagic.device import ConnectionResult
from custom_components.geekmagic.entities.sensor import GeekMagicStatusSensor
from custom_components.geekmagic.transport import DeviceRejectedError, DeviceTransport


def coordinator(hass):
    device = MagicMock()
    device.host = "display"
    device.test_connection = AsyncMock(
        return_value=ConnectionResult(success=False, error="timeout")
    )
    device.get_state = AsyncMock(return_value=None)
    device.get_space = AsyncMock(return_value=None)
    device.get_brightness = AsyncMock(return_value=50)
    device.display_rendered_dashboard = AsyncMock()
    return GeekMagicCoordinator(hass, device, {"refresh_interval": 300})


async def test_event_storm_cannot_bypass_offline_deadline(hass):
    c = coordinator(hass)
    c._device_offline = True
    with patch("custom_components.geekmagic.coordinator.time.monotonic", return_value=100):
        with pytest.raises(UpdateFailed):
            await c._async_update_data()
        deadline = c._next_retry_at
        for _ in range(20):
            with pytest.raises(UpdateFailed, match="scheduled recovery"):
                await c._async_update_data()
        assert c._next_retry_at == deadline
        assert c._consecutive_failures == 1
        c.device.test_connection.assert_awaited_once()
    with patch("custom_components.geekmagic.coordinator.time.monotonic", return_value=deadline):
        with pytest.raises(UpdateFailed):
            await c._async_update_data()
        assert c.device.test_connection.await_count == 2


def test_slow_dashboard_poll_does_not_delay_recovery_eighty_minutes(hass):
    c = coordinator(hass)
    c._consecutive_failures = 99
    c._apply_backoff()
    assert c.update_interval.total_seconds() == 300


def test_telemetry_is_coalesced_but_scene_preempts_it(hass):
    c = coordinator(hass)
    c._last_delivery_monotonic = 100
    with (
        patch("custom_components.geekmagic.coordinator.time.monotonic", return_value=101),
        patch("custom_components.geekmagic.coordinator.async_call_later") as later,
    ):
        c._schedule_event_refresh("entity")
        assert later.call_args.args[1] == 9
        cancel = later.return_value
        c._schedule_event_refresh("scene")
        cancel.assert_called_once()
        assert later.call_args.args[1] == 0.25
        c.stop_event_refresh()


async def test_probe_success_upload_failure_keeps_failure_streak(hass):
    c = coordinator(hass)
    c._device_offline = True
    c._consecutive_failures = 3
    c.device.test_connection.return_value = ConnectionResult(success=True)
    c.device.display_rendered_dashboard.side_effect = TimeoutError()
    with (
        patch.object(c, "_render_display", return_value=(b"jpeg", b"png", "dashboard.jpg")),
        pytest.raises(UpdateFailed),
    ):
        await c._async_update_data()
    assert c._consecutive_failures == 4
    assert c._device_offline


async def test_failed_state_read_does_not_upload_or_claim_builtin_success(hass):
    c = coordinator(hass)
    c._display_mode = "builtin"
    c.device.get_state.side_effect = TimeoutError()
    with pytest.raises(UpdateFailed):
        await c._async_update_data()
    c.device.display_rendered_dashboard.assert_not_awaited()
    assert c._device_offline


def test_status_remains_visible_when_offline(hass):
    c = coordinator(hass)
    c.config_entry = MagicMock(entry_id="display-entry", title="Display")
    c.last_update_success = False
    c.device.recovery_diagnostics = {"last_recovery_result": "failed"}
    sensor = GeekMagicStatusSensor(c)
    assert sensor.available
    assert sensor.native_value == "Disconnected"
    assert sensor.extra_state_attributes["last_recovery_result"] == "failed"


async def test_transport_serializes_and_closes_shared_session_connections():
    entered = asyncio.Event()
    release = asyncio.Event()
    response = MagicMock()
    response.__aenter__ = AsyncMock(return_value=response)
    response.__aexit__ = AsyncMock(return_value=False)

    async def body():
        entered.set()
        await release.wait()
        return b"ok"

    response.read = body
    session = MagicMock()
    session.get.return_value = response
    transport = DeviceTransport("display", session)
    first = asyncio.create_task(transport.get_bytes("/one"))
    await entered.wait()
    second = asyncio.create_task(transport.get_bytes("/two"))
    await asyncio.sleep(0)
    assert session.get.call_count == 1
    release.set()
    assert await asyncio.gather(first, second) == [b"ok", b"ok"]
    for call in session.get.call_args_list:
        assert call.kwargs["timeout"].total == 30
        assert call.kwargs["headers"] == {"Connection": "close"}


async def test_upload_fail_body_and_body_timeout_are_not_success():
    response = MagicMock()
    response.__aenter__ = AsyncMock(return_value=response)
    response.__aexit__ = AsyncMock(return_value=False)
    response.text = AsyncMock(return_value="FAIL")
    session = MagicMock()
    session.post.return_value = response
    transport = DeviceTransport("display", session)
    with pytest.raises(DeviceRejectedError):
        await transport.post_file("/upload", "file", b"image", "image.jpg", "image/jpeg")
    response.text.side_effect = TimeoutError()
    with pytest.raises(TimeoutError):
        await transport.check_device_response(response, "write")


async def test_raw_firmware_read_is_bounded_and_releases_socket():
    transport = DeviceTransport("display")
    reader = MagicMock()
    async def stalled_read():
        await asyncio.Future()

    reader.read = stalled_read
    real_timeout = asyncio.timeout
    writer = MagicMock()
    writer.drain = AsyncMock()
    writer.wait_closed = AsyncMock()
    with (
        patch("asyncio.open_connection", AsyncMock(return_value=(reader, writer))),
        patch("asyncio.timeout", side_effect=lambda _seconds: real_timeout(0.01)),
        pytest.raises(TimeoutError),
    ):
        await transport.raw_http_get("/image/test.jpg")
    writer.close.assert_called_once()
    assert not transport._request_lock.locked()
