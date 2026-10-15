# Display recovery

The 15 October 2026 incident had working ICMP but a nonresponsive firmware HTTP
server. The old coordinator logged an 80-minute retry interval while dashboard
entity events bypassed it, producing over 1,500 failed probes and 77 failed
firmware reboot attempts. USB power cycling restored the device. The internal
firmware freeze cause remains unconfirmed.

Every coordinator update now respects a monotonic offline deadline. Recovery
intervals are capped at five minutes, independently of the dashboard interval.
A successful connectivity probe does not clear failures until the full display
update succeeds. Ordinary telemetry changes coalesce for up to ten seconds
after a successful upload; online scene changes remain immediate.

Transport requests are serialized, explicitly bounded to 30 seconds even with
Home Assistant's shared client session, and send Connection: close. The existing
raw firmware parser path is bounded too. Upload FAIL bodies and failed response
body reads propagate as errors. Device-state failures stop the update instead
of claiming a successful built-in display or continuing with a blind upload.

The Status sensor stays available while disconnected. It exposes retry delay,
failure count, recovery result and the last successful upload timestamp.

Firmware reboot still uses the HTTP server, so it cannot reliably recover a
server that no longer accepts connections. Do not promise that software can
power-cycle an unmanageable USB supply. Do not reset a shared USB dock.

## Verification

Run tests/test_resilience.py plus test_device.py, test_coordinator.py and
test_recovery.py. After deploying Python changes, restart Home Assistant, confirm
the assigned view and online status, then retrieve current images directly from
the display. A Home Assistant preview alone does not prove device delivery.

The October repair passed all nine new regressions; the full local suite had
1007 passes and two failures in unchanged dashboard-generation/design tests.
Repository-wide type checks also reported existing diagnostics; these were not
suppressed. The frontend dist hook requires a Bash path unavailable to its
Windows launcher. The changed Python files passed Ruff.
