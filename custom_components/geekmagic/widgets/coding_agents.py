"""Temporary coding-agent diagnostic view; layout can evolve independently of telemetry."""

from __future__ import annotations

from html import escape
from typing import Any, ClassVar

from .base import Widget
from .state import WidgetState


class CodingAgentsWidget(Widget):
    WIDGET_TYPE: ClassVar[str] = "coding_agents"
    SCHEMA: ClassVar[dict[str, Any]] = {
        "name": "Coding Agents",
        "needs_entity": True,
        "entity_domains": ["sensor"],
        "options": [
            {
                "key": "reset_flash_enabled",
                "type": "boolean",
                "label": "Flash on Codex reset",
                "default": False,
            },
            {
                "key": "scene_entity_id",
                "type": "entity",
                "domains": ["sensor"],
                "label": "Reset activity source",
            },
        ],
    }

    def get_entities(self) -> list[str]:
        entities = super().get_entities()
        if self.config.options.get("reset_flash_enabled") and self.config.options.get(
            "scene_entity_id"
        ):
            entities.append(self.config.options["scene_entity_id"])
        return entities

    def is_animated(self) -> bool:
        return self.config.options.get("reset_flash_enabled") is True

    def render_html(self, ctx: Any, state: WidgetState) -> str:
        del ctx
        data = (
            state.entity.attributes
            if state.entity and state.entity.state not in {"unavailable", "unknown"}
            else {}
        )
        sessions = data.get("sessions", [])
        usage = data.get("usage", [])
        tasks = data.get("tasks", [])
        panels = []
        for provider, label in (("codex", "CODEX"), ("claude", "CLAUDE CODE")):
            current = [s for s in sessions if s.get("provider") == provider]
            working = sum(s.get("state") == "working" for s in current)
            waiting = sum(s.get("state") == "waiting" for s in current)
            online = any(
                h.get("online") and h.get("provider") == provider for h in data.get("hosts", [])
            )
            status = f"{working} working / {waiting} waiting" if online else "OFFLINE / UNKNOWN"
            sample = next((u for u in usage if u.get("provider") == provider), {})
            windows = {w.get("name"): w for w in sample.get("windows", [])}
            parts = []
            for name, caption in (("five_hour", "5h"), ("seven_day", "7d")):
                window = windows.get(name, {})
                remaining = window.get("remaining_percent")
                parts.append(
                    f"{caption} {round(remaining)}%"
                    if isinstance(remaining, (int, float))
                    else f"{caption} --"
                )
            stale = " · stale" if sample.get("stale") else ""
            active = next(
                (
                    t
                    for t in reversed(tasks)
                    if t.get("provider") == provider and t.get("task_status") == "in_progress"
                ),
                None,
            )
            task = (active.get("name") or "Unnamed task") if active else "No reported active task"
            panels.append(
                f'<section class="ag-panel"><div class="ag-name">{label}</div>'
                f'<div class="ag-state">{escape(status)}</div>'
                f'<div class="ag-usage">{escape(" · ".join(parts) + stale)}</div>'
                f'<div class="ag-task">{escape(task[:32])}</div></section>'
            )
        notifications = data.get("notifications", [])
        last = notifications[-1] if notifications else {}
        message = (
            f"{last.get('provider', '')} · {last.get('message', '')}"
            if last
            else "No notifications received"
        )
        css = """<style>
.ag{position:absolute;
inset:0;
background:var(--bg);
color:var(--text-primary);
font-family:Nunito,sans-serif;
padding:6px;
box-sizing:border-box;
display:flex;
flex-direction:column;
gap:5px}
.ag-heading{font-size:13px;
color:var(--text-secondary);
height:17px;
flex:none}
.ag-panel{height:82px;
flex:none;
display:flex;
flex-direction:column;
justify-content:space-evenly;
border-bottom:1px solid var(--text-tertiary)}
.ag-name{font-size:17px;
font-weight:900;
color:var(--primary)}
.ag-state{font-size:13px;
font-weight:800}.ag-usage{font-size:14px;
color:var(--text-secondary)}
.ag-task{font-size:11px;
color:var(--text-secondary)}.ag-alert{font-size:11px;
color:var(--warning);
height:28px;
overflow:hidden}
.ag-reset{position:absolute;
inset:0;
display:flex;
align-items:center;
justify-content:center;
background:var(--bg);
color:var(--success);
font-size:52px;
text-align:center;
animation:ag-reset 2s steps(1,end) infinite}
@keyframes ag-reset{0%,49%{opacity:0}50%,100%{opacity:1}}
</style>"""
        body = (
            '<div class="ag"><div class="ag-heading">AGENTS · LIVE DIAGNOSTICS</div>'
            + "".join(panels)
            + f'<div class="ag-alert">{escape(message[:70])}</div></div>'
        )
        scene = state.entities.get(self.config.options.get("scene_entity_id", ""))
        activity = scene.attributes.get("codex_weekly_activity", {}) if scene else {}
        if (
            self.is_animated()
            and activity.get("state") == "fresh"
            and activity.get("celebration_active")
        ):
            body += '<div class="ag-reset">CODEX<br>RESET!!</div>'
        return css + body
