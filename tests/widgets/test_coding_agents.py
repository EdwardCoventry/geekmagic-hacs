from custom_components.geekmagic.widgets.base import WidgetConfig
from custom_components.geekmagic.widgets.coding_agents import CodingAgentsWidget
from custom_components.geekmagic.widgets.state import EntityState, WidgetState


def test_diagnostic_displays_both_providers_and_escapes_task_names():
    widget = CodingAgentsWidget(
        WidgetConfig(widget_type="coding_agents", entity_id="sensor.agents")
    )
    state = WidgetState(
        entity=EntityState(
            "sensor.agents",
            "1",
            {
                "hosts": [{"provider": "codex", "online": True}],
                "sessions": [{"provider": "codex", "state": "working"}],
                "tasks": [
                    {"provider": "codex", "task_status": "in_progress", "name": "Test <bridge>"}
                ],
                "usage": [
                    {
                        "provider": "codex",
                        "windows": [{"name": "five_hour", "remaining_percent": 68}],
                    }
                ],
            },
        )
    )
    html = widget.render_html(None, state)
    assert "CODEX" in html and "CLAUDE CODE" in html
    assert "1 working" in html and "5h 68%" in html
    assert "Test &lt;bridge&gt;" in html
    assert "OFFLINE / UNKNOWN" in html


def test_missing_usage_remains_unknown_and_reset_flash_defaults_off():
    widget = CodingAgentsWidget(WidgetConfig(widget_type="coding_agents"))
    html = widget.render_html(None, WidgetState())
    assert "5h --" in html and "7d --" in html
    assert not widget.is_animated()
