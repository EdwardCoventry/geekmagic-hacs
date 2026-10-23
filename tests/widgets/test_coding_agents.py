from datetime import UTC, datetime

import pytest

from custom_components.geekmagic.widgets.base import WidgetConfig
from custom_components.geekmagic.widgets.coding_agents import CodingAgentsWidget, collect_jobs
from custom_components.geekmagic.widgets.state import EntityState, WidgetState

NOW = datetime(2026, 10, 23, 12, tzinfo=UTC)


def render(
    sessions=None,
    usage=None,
    tasks=None,
    notifications=None,
    homebot=None,
    *,
    reads=None,
    **options,
):
    options.setdefault("layout", "list")
    widget = CodingAgentsWidget(
        WidgetConfig(widget_type="coding_agents", entity_id="sensor.agents", options=options)
    )
    state = WidgetState(
        entity=EntityState(
            "sensor.agents",
            "1",
            {
                "sessions": sessions or [],
                "tasks": tasks or [],
                "usage": usage or [],
                "notifications": notifications or [],
                "read_states": reads or [],
            },
        ),
        entities={"sensor.homebot": EntityState("sensor.homebot", "0", homebot or {})},
        now=NOW,
    )
    return widget.render_html(None, state)


def job(status="working", **extra):
    return {
        "provider": "codex",
        "host": "windows",
        "session_id": "s",
        "turn_id": "t",
        "name": "Test <bridge>",
        "state": status,
        "occurred_at": "2026-10-23T11:56:00Z",
        **extra,
    }


def usage(remaining=36, **window):
    return [
        {
            "provider": "codex",
            "windows": [
                {
                    "name": "seven_day",
                    "remaining_percent": remaining,
                    "resets_at": NOW.timestamp() + 86400,
                    **window,
                }
            ],
        }
    ]


@pytest.mark.parametrize(
    ("status", "css", "right"),
    [
        ("working", "working", "4m"),
        ("waiting", "waiting", "NEEDS YOU"),
        ("failed", "error", "ERR"),
        ("unknown", "unknown", "?"),
        ("interrupted", "interrupted", "STOP"),
        ("idle", "idle", "idle"),
    ],
)
def test_observed_states(status, css, right):
    html = render([job(status)])
    assert f"ag-row {css}" in html and right in html
    assert "Test &lt;bridge&gt;" in html
    assert "PC</span>" in html and "windows</span>" not in html
    assert 'ag-usage">' not in html if status in {"waiting", "failed"} else 'ag-usage">' in html


def test_completion_requires_actual_task_or_current_reply():
    task = {**job("idle"), "task_status": "completed"}
    assert "ag-row done" in render(tasks=[task])
    reply = {**job("idle"), "notification_type": "reply_complete"}
    assert "ag-row done" in render([job("idle")], notifications=[reply])
    assert "ag-row done" not in render([job("working")], tasks=[task], notifications=[reply])
    assert "ag-row done" not in render([job("idle")], notifications=[{**reply, "turn_id": "old"}])


def test_stale_failure_does_not_create_attention_alert():
    html = render([job("failed", stale=True)])
    assert "ag-row unknown" in html and 'ag-usage">' in html


def test_latest_attention_replaces_usage_and_is_html_escaped():
    html = render(
        [
            job("failed"),
            job(
                "waiting",
                session_id="new",
                name="New & pending",
                occurred_at="2026-10-23T11:59:00Z",
            ),
        ],
        usage=usage(),
    )
    assert "NEEDS YOU" in html and "New &amp; pending" in html
    assert 'ag-usage">' not in html and "data-provider=" not in html
    assert 'ag-alert-age">1m' in html


def test_five_hour_option_changes_capacity_and_unknown_bar():
    jobs = [job(session_id=str(i)) for i in range(6)]
    normal = render(jobs, usage=usage())
    five = render(jobs, usage=usage(), show_five_hour=True)
    assert normal.count("ag-row working") == 5
    assert five.count("ag-row working") == 4 and five.count('ag-five-label">5h') == 2
    assert "ag-fill unknown" in five and 'ag-five-label">5h' not in normal


@pytest.mark.parametrize(
    ("forecast", "text"),
    [
        ("2026-10-23T16:00:00Z", "ETA Fri afternoon"),
        ("2026-10-25T00:00:00Z", "Lasts to reset"),
        (None, "Resets Sat 12 PM"),
    ],
)
def test_eta_vs_reset(forecast, text):
    assert text in render(usage=usage(projected_exhaustion_at=forecast))


def test_exhausted_quota_and_stale_values():
    html = render(usage=usage(0, projected_exhaustion_at="2026-10-23T12:00:00Z"))
    assert 'ag-percent" style="color:#8A9DFF">0%' in html
    assert "Resets Sat 12 PM" in html
    assert 'color:#8A9DFF">Resets' in html
    assert "background:#FF5A5F" in render(usage=usage(14))
    stale = usage()
    stale[0]["stale"] = True
    assert 'ag-percent">--' in render(usage=stale)


def test_aliases_unknown_hosts_and_missing_lane_are_visible():
    assert "ZZZ</span>" in render([job(host="zzz-machine")])
    assert "LAP</span>" in render([job()], host_aliases='{"windows":"laptop"}')
    with pytest.raises(ValueError, match="Expecting value"):
        render(host_aliases="invalid")
    hb = {"tasks": [{**job(), "task_status": "in_progress"}]}
    assert "HB?</span>" in render(homebot=hb, homebot_entity_id="sensor.homebot")


def test_homebot_mix_preserves_lanes_and_does_not_add_usage_column():
    hb = {
        "tasks": [
            {**job(), "homebot_lane": "fast", "task_status": "completed", "state": "idle"},
            {**job(session_id="p", homebot_lane="power"), "task_status": "in_progress"},
        ]
    }
    html = render([job()], homebot=hb, homebot_entity_id="sensor.homebot")
    assert "HBF</span>" in html and "HBP</span>" in html
    assert "● 2 working" in html and html.count("data-provider=") == 2
    assert len(collect_jobs({"sessions": [job()]})) == 1


def test_extra_entities_and_reset_flash_preserved():
    widget = CodingAgentsWidget(
        WidgetConfig(
            widget_type="coding_agents",
            options={"homebot_entity_id": "sensor.hb", "scene_entity_id": "sensor.scene"},
        )
    )
    assert widget.get_entities() == ["sensor.hb"] and not widget.is_animated()
    widget.config.options["reset_flash_enabled"] = True
    assert set(widget.get_entities()) == {"sensor.hb", "sensor.scene"}
    html = widget.render_html(
        None,
        WidgetState(
            entities={
                "sensor.scene": EntityState(
                    "sensor.scene",
                    "ok",
                    {"codex_weekly_activity": {"state": "fresh", "celebration_active": True}},
                )
            },
            now=NOW,
        ),
    )
    assert '<div class="ag-reset">' in html


def test_long_job_titles_are_measured_and_end_with_visible_ellipsis():
    name = "A very long task title that must never run into its age or off the display"
    html = render([job(name=name)])
    assert name not in html and "…</span>" in html
    alert = render([job("waiting", name=name)])
    assert name not in alert and "…</span>" in alert
    assert 'ag-alert-age">4m' in alert


def glance(*args, **options):
    return render(*args, layout="glance", **options).split("</style>", 1)[1]


def test_glance_is_the_default_layout():
    config = WidgetConfig(widget_type="coding_agents", entity_id="sensor.agents")
    widget = CodingAgentsWidget(config)
    state = WidgetState(entity=EntityState("sensor.agents", "1", {}), now=NOW)
    html = widget.render_html(None, state).split("</style>", 1)[1]
    assert 'class="gl"' in html and "ag-list" not in html


def read(*ids, provider="codex", host="windows"):
    return {"provider": provider, "host": host, "unread_session_ids": list(ids)}


def test_glance_single_state_row_has_device_and_provider_counts():
    jobs = [
        job(session_id="a"),
        job(session_id="b"),
        job(session_id="c", host="e1", provider="claude"),
    ]
    html = glance(jobs, usage=usage())
    assert html.count("data-state=") == 1 and "gl-n1" in html
    assert 'class="gl-num" style="color:#32D74B">3<' in html
    # PC then Mac in the device group, Claude then Codex after the divider.
    devices = html.split('class="gl-devices"')[1].split("gl-divider")[0]
    providers = html.split('class="gl-providers"')[1]
    assert devices.index("#4CC2FF") < devices.index("#E3E5E8")
    assert devices.split('gl-count">')[1].startswith("2")
    assert providers.index("#D97757") < providers.index("cg-")


def test_glance_orders_done_running_waiting_error():
    jobs = [
        job("failed", session_id="e"),
        job("waiting", session_id="w"),
        job(session_id="r"),
        job("idle", session_id="d"),
    ]
    html = glance(jobs, reads=[read("d")])
    assert html.count("data-state=") == 4 and "gl-n4" in html
    order = [html.index(f'data-state="{s}"') for s in ("done", "working", "waiting", "error")]
    assert order == sorted(order)
    assert 'style="color:#409CFF">1<' in html
    two = glance([job("waiting", session_id="w"), job(session_id="r")])
    assert "gl-n2" in two and 'data-state="done"' not in two


def test_done_is_only_unread_finished_top_level_work():
    jobs = [
        job("idle", session_id="read"),
        job(session_id="busy"),
        job("idle", session_id="child", parent_id="read"),
    ]
    notification = {**job("idle"), "notification_type": "reply_complete", "session_id": "read"}
    # A finished reply alone is not done; it must still be unread in its app.
    assert 'data-state="done"' not in glance(jobs, notifications=[notification])
    html = glance(
        jobs,
        reads=[read("busy", "child", "old"), read("x", provider="claude", host="e1")],
    )
    done = html.split('data-state="done"')[1].split('data-state="working"')[0]
    # "old" finished days ago and has no current session; it still counts.
    assert 'color:#409CFF">2<' in done
    assert "#4CC2FF" in done and "#E3E5E8" in done and "#D97757" in done


def test_glance_quiet_unmapped_hosts_and_homebot():
    assert "All quiet" in glance([job("idle")])
    assert 'gl-host">ZZZ<' in glance([job(host="zzz-machine")])
    hb = {"tasks": [{**job(session_id="p", homebot_lane="power"), "task_status": "in_progress"}]}
    html = glance(homebot=hb, homebot_entity_id="sensor.homebot")
    assert html.count("#E8457A") == 2  # Pi device and Homebot provider marks


def test_glance_usage_rows_are_full_width_claude_first():
    claude = {
        "provider": "claude",
        "occurred_at": "2026-10-23T10:36:00Z",
        "stale": True,
        "windows": [{"name": "seven_day", "remaining_percent": 95}],
    }
    html = glance(usage=[*usage(5, projected_exhaustion_at="2026-10-23T16:00:00Z"), claude])
    assert html.index('data-provider="claude"') < html.index('data-provider="codex"')
    assert "Stale · 10:36" in html and 'color:#8A8A8E">--' in html
    assert 'color:#FF5A5F">5%' in html and "ETA Fri afternoon" in html
    out = glance(usage=usage(0))
    assert 'color:#8A9DFF">0%' in out and 'color:#8A9DFF">Resets Sat 12 PM' in out
