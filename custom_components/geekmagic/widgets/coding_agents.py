"""240px Agents face, from the approved AgentsA2 canvas.

Only observed provider outcomes become completion/error. Homebot remains a
separate feed; its ledger route supplies Fast/Power identity.
"""

from __future__ import annotations

import json
import math
from datetime import UTC, datetime
from html import escape
from typing import Any, ClassVar

from ._textfit import TextMetrics
from .base import Widget
from .state import WidgetState

DEFAULT_ALIASES = {"windows": "PC", "e1": "MAC", "homeberry": "PI"}
COLORS = {"codex": "#8A9DFF", "claude": "#D97757"}
CODEX_PATH = (
    "M8.086.457a6.105 6.105 0 013.046-.415c1.333.153 2.521.72 3.564 1.7a.117.117 0 00"
    ".107.029c1.408-.346 2.762-.224 4.061.366l.063.03.154.076c1.357.703 2.33 1.77 2.9"
    "18 3.198.278.679.418 1.388.421 2.126a5.655 5.655 0 01-.18 1.631.167.167 0 00.04."
    "155 5.982 5.982 0 011.578 2.891c.385 1.901-.01 3.615-1.183 5.14l-.182.22a6.063 6"
    ".063 0 01-2.934 1.851.162.162 0 00-.108.102c-.255.736-.511 1.364-.987 1.992-1.19"
    "9 1.582-2.962 2.462-4.948 2.451-1.583-.008-2.986-.587-4.21-1.736a.145.145 0 00-."
    "14-.032c-.518.167-1.04.191-1.604.185a5.924 5.924 0 01-2.595-.622 6.058 6.058 0 0"
    "1-2.146-1.781c-.203-.269-.404-.522-.551-.821a7.74 7.74 0 01-.495-1.283 6.11 6.11"
    " 0 01-.017-3.064.166.166 0 00.008-.074.115.115 0 00-.037-.064 5.958 5.958 0 01-1"
    ".38-2.202 5.196 5.196 0 01-.333-1.589 6.915 6.915 0 01.188-2.132c.45-1.484 1.309"
    "-2.648 2.577-3.493.282-.188.55-.334.802-.438.286-.12.573-.22.861-.304a.129.129 0"
    " 00.087-.087A6.016 6.016 0 015.635 2.31C6.315 1.464 7.132.846 8.086.457zm-.804 7"
    ".85a.848.848 0 00-1.473.842l1.694 2.965-1.688 2.848a.849.849 0 001.46.864l1.94-3"
    ".272a.849.849 0 00.007-.854l-1.94-3.393zm5.446 6.24a.849.849 0 000 1.695h4.848a."
    "849.849 0 000-1.696h-4.848z"
)
CLAUDE_PATH = (
    "M4.709 15.955l4.72-2.647.08-.23-.08-.128H9.2l-.79-.048-2.698-.073-2.339-.097-2.2"
    "66-.122-.571-.121L0 11.784l.055-.352.48-.321.686.06 1.52.103 2.278.158 1.652.097"
    " 2.449.255h.389l.055-.157-.134-.098-.103-.097-2.358-1.596-2.552-1.688-1.336-.972"
    "-.724-.491-.364-.462-.158-1.008.656-.722.881.06.225.061.893.686 1.908 1.476 2.49"
    "1 1.833.365.304.145-.103.019-.073-.164-.274-1.355-2.446-1.446-2.49-.644-1.032-.1"
    "7-.619a2.97 2.97 0 01-.104-.729L6.283.134 6.696 0l.996.134.42.364.62 1.414 1.002"
    " 2.229 1.555 3.03.456.898.243.832.091.255h.158V9.01l.128-1.706.237-2.095.23-2.69"
    "5.08-.76.376-.91.747-.492.584.28.48.685-.067.444-.286 1.851-.559 2.903-.364 1.94"
    "2h.212l.243-.242.985-1.306 1.652-2.064.73-.82.85-.904.547-.431h1.033l.76 1.129-."
    "34 1.166-1.064 1.347-.881 1.142-1.264 1.7-.79 1.36.073.11.188-.02 2.856-.606 1.5"
    "43-.28 1.841-.315.833.388.091.395-.328.807-1.969.486-2.309.462-3.439.813-.042.03"
    ".049.061 1.549.146.662.036h1.622l3.02.225.79.522.474.638-.079.485-1.215.62-1.64-"
    ".389-3.829-.91-1.312-.329h-.182v.11l1.093 1.068 2.006 1.81 2.509 2.33.127.578-.3"
    "22.455-.34-.049-2.205-1.657-.851-.747-1.926-1.62h-.128v.17l.444.649 2.345 3.521."
    "122 1.08-.17.353-.608.213-.668-.122-1.374-1.925-1.415-2.167-1.143-1.943-.14.08-."
    "674 7.254-.316.37-.729.28-.607-.461-.322-.747.322-1.476.389-1.924.315-1.53.286-1"
    ".9.17-.632-.012-.042-.14.018-1.434 1.967-2.18 2.945-1.726 1.845-.414.164-.717-.3"
    "7.067-.662.401-.589 2.388-3.036 1.44-1.882.93-1.086-.006-.158h-.055L4.132 18.56l"
    "-1.13.146-.487-.456.061-.746.231-.243 1.908-1.312-.006.006z"
)
BERRY = (
    '<path d="M12 6.5C11.2 3.8 8.6 2.6 6 3.2c1 2.4 3.4 3.5 6 3.3zm0 0c.8-2.7 3.4-3.9 '
    '6-3.3-1 2.4-3.4 3.5-6 3.3z" fill="#32D74B"/><g fill="#E8457A" stroke="#000000" s'
    'troke-width="0.8"><circle cx="8.6" cy="10.4" r="3.1"/><circle cx="15.4" cy="10.4'
    '" r="3.1"/><circle cx="12" cy="9.6" r="3.1"/><circle cx="7.6" cy="15" r="3.1"/><'
    'circle cx="16.4" cy="15" r="3.1"/><circle cx="12" cy="14.2" r="3.1"/><circle cx='
    '"12" cy="19.2" r="3.1"/></g>'
)
# Simple Icons "apple" mark; the Windows mark is drawn as four squares.
APPLE_PATH = (
    "M12.152 6.896c-.948 0-2.415-1.078-3.96-1.04-2.04.027-3.91 1.183-4.961 3.014-2.117 "
    "3.675-.546 9.103 1.519 12.09 1.013 1.454 2.208 3.09 3.792 3.039 1.52-.065 2.09-.987 "
    "3.935-.987 1.831 0 2.35.987 3.96.948 1.637-.026 2.676-1.48 3.676-2.948 1.156-1.688 "
    "1.636-3.325 1.662-3.415-.039-.013-3.182-1.221-3.22-4.857-.026-3.04 2.48-4.494 "
    "2.597-4.559-1.429-2.09-3.623-2.324-4.39-2.376-2-.156-3.675 1.09-4.61 1.09zM15.53 "
    "3.83c.843-1.012 1.4-2.427 1.245-3.83-1.207.052-2.662.805-3.532 1.818-.78.896-1.454 "
    "2.338-1.273 3.714 1.338.104 2.715-.688 3.559-1.701"
)
WINDOWS = (
    '<g fill="#4CC2FF"><rect x="2" y="2" width="9.5" height="9.5" rx="0.8"/>'
    '<rect x="12.5" y="2" width="9.5" height="9.5" rx="0.8"/>'
    '<rect x="2" y="12.5" width="9.5" height="9.5" rx="0.8"/>'
    '<rect x="12.5" y="12.5" width="9.5" height="9.5" rx="0.8"/></g>'
)


def logo(provider: str, identity: str, size: int = 13) -> str:
    if provider in {"homebot", "pi"}:
        content = BERRY
    elif provider == "windows":
        content = WINDOWS
    elif provider == "apple":
        content = f'<path fill="#E3E5E8" d="{APPLE_PATH}"/>'
    elif provider == "claude":
        content = f'<path fill="#D97757" d="{CLAUDE_PATH}"/>'
    else:
        content = (
            f'<defs><linearGradient id="cg-{identity}" x1="0" y1="0" x2="0" y2="1">'
            '<stop stop-color="#B1A7FF"/><stop offset=".5" stop-color="#7A9DFF"/>'
            '<stop offset="1" stop-color="#5560FF"/></linearGradient></defs>'
            f'<path fill="url(#cg-{identity})" d="{CODEX_PATH}"/>'
        )
    return f'<svg viewBox="0 0 24 24" width="{size}" height="{size}">{content}</svg>'


def instant(value: Any) -> datetime | None:
    if isinstance(value, (int, float)) and math.isfinite(value):
        return datetime.fromtimestamp(value, UTC)
    if isinstance(value, str):
        try:
            result = datetime.fromisoformat(value)
            return result if result.tzinfo else result.replace(tzinfo=UTC)
        except ValueError:
            return None
    return None


def stamp(record: dict) -> float:
    value = instant(record.get("updated_at") or record.get("occurred_at"))
    return value.timestamp() if value else 0


def age(record: dict, now: datetime, *, alert: bool = False) -> str:
    value = instant(
        record.get("started_at") if record.get("display_state") == "working" and not alert else None
    )
    value = value or instant(record.get("updated_at") or record.get("occurred_at"))
    if not value:
        return "--"
    minutes = max(0, int((now - value).total_seconds() / 60))
    return (
        f"{minutes}m"
        if minutes < 60
        else f"{minutes // 60}h"
        if minutes < 1440
        else f"{minutes // 1440}d"
    )


def job_state(record: dict, notifications: list[dict]) -> str:
    if record.get("stale"):
        return "unknown"
    status = record.get("state")
    if status in {"working", "waiting", "interrupted", "unknown"}:
        return status
    if status == "failed" or record.get("task_status") == "failed":
        return "error"
    task_state = {"completed": "done", "interrupted": "interrupted", "in_progress": "working"}
    if record.get("task_status") in task_state:
        return task_state[record["task_status"]]
    if status == "idle" and any(
        n.get("notification_type") == "reply_complete"
        and n.get("session_id") == record.get("session_id")
        and n.get("turn_id") == record.get("turn_id")
        and n.get("provider") == record.get("provider")
        and n.get("host") == record.get("host")
        and stamp(n) >= stamp(record)
        for n in notifications
    ):
        return "done"
    return "idle" if status == "idle" else "unknown"


def collect_jobs(data: dict, *, homebot: bool = False) -> list[dict]:
    tasks, sessions = data.get("tasks", []), data.get("sessions", [])
    notifications = data.get("notifications", [])
    records = []
    covered = set()
    for session in sessions:
        related = [
            t
            for t in tasks
            if all(t.get(k) == session.get(k) for k in ("provider", "host", "session_id"))
        ]
        if homebot and related:
            continue  # Homebot ledger tasks retain individual turn/lane identity.
        current = [t for t in related if t.get("turn_id") == session.get("turn_id")]
        active = [t for t in current if t.get("task_status") == "in_progress"]
        task = max(active or current, key=stamp, default={})
        merged = {
            **task,
            **session,
            "name": task.get("name")
            or session.get("name")
            or session.get("project")
            or "Untitled session",
        }
        # Session state is current; an older completed plan must not complete it.
        if session.get("state") in {"working", "waiting", "failed", "unknown", "interrupted"}:
            merged.pop("task_status", None)
        records.append(merged)
        covered.add((session.get("provider"), session.get("host"), session.get("session_id")))
    for task in tasks:
        identity = (task.get("provider"), task.get("host"), task.get("session_id"))
        if homebot or identity not in covered:
            records.append(dict(task))
    for record in records:
        record["display_state"] = job_state(record, notifications)
        record["display_provider"] = "homebot" if homebot else record.get("provider", "codex")
    return records


CSS = """<style>
.ag{position:absolute;
inset:0;
width:240px;
height:240px;
overflow:hidden;
box-sizing:border-box;
padding:6px 1px;
background:#000000;
color:#F0F0F2;
font-family:Nunito,'DejaVu Sans',sans-serif;
display:flex;
flex-direction:column}

.ag-head{height:16px;
flex:none;
padding:0 2px;
display:flex;
align-items:center;
justify-content:space-between;
font-size:11px;
font-weight:800;
letter-spacing:.6px;
color:#9E9EA1}

.ag-counts{display:flex;
gap:7px;
letter-spacing:0}
.ag-count-working{color:#32D74B}
.ag-count-waiting{color:#FF9F0A}
.ag-count-error{color:#FF5A5F}

.ag-list{margin-top:6px;
display:flex;
flex-direction:column;
gap:2px}

.ag-row{height:24px;
flex:none;
display:flex;
align-items:center;
gap:6px;
padding:0 3px 0 1px;
border-radius:8px;
box-sizing:border-box}

.ag-chip{flex:none;
height:19px;
box-sizing:border-box;
display:flex;
align-items:center;
gap:4px;
padding:0 6px 0 3px;
border-radius:10px;
background:#1C1D20}

.ag-chip svg,.ag-provider svg{flex:none}
.ag-host{font-size:10px;
font-weight:600;
letter-spacing:.5px;
color:#A1A1A6}

.ag-title{flex:1;
min-width:0;
font-size:13px;
font-weight:800;
white-space:nowrap;
overflow:hidden;
text-overflow:ellipsis}

.ag-age{flex:none;
min-width:22px;
text-align:right;
font-size:11px;
font-weight:900;
font-variant-numeric:tabular-nums;
color:#32D74B}

.ag-row.waiting{background:rgba(255,159,10,.16);
color:#FFFFFF}
.ag-row.waiting .ag-age{color:#FF9F0A}

.ag-row.error{background:rgba(255,90,95,.16);
color:#FFFFFF}
.ag-row.error .ag-age{color:#FF5A5F}

.ag-row.done{color:#8A8A8E}
.ag-row.done .ag-chip{opacity:.5}
.ag-row.done .ag-age{color:#666669}

.ag-row.unknown,.ag-row.idle,.ag-row.interrupted{color:#8A8A8E}
.ag-row.unknown .ag-age,.ag-row.idle .ag-age,.ag-row.interrupted .ag-age{color:#A1A1A6}

.ag-bottom{margin-top:auto;
padding-top:7px;
border-top:1px solid #2F3136}

.ag-usage{display:grid;
grid-template-columns:1fr 1fr;
gap:12px;
padding:0 2px}

.ag-column{min-width:0;
display:flex;
flex-direction:column;
gap:4px}

.ag-provider{height:14px;
display:flex;
align-items:center;
gap:5px}
.ag-provider-name{flex:1;
font-size:11px;
font-weight:900;
letter-spacing:.4px}
.ag-percent{font-size:13px;
font-weight:1000;
font-variant-numeric:tabular-nums;
color:#F0F0F2}

.ag-bar{height:8px;
flex:none;
border-radius:4px;
background:#2F3136;
overflow:hidden}
.ag-fill{height:100%;
border-radius:inherit}
.ag-fill.unknown{width:100%;
background:repeating-linear-gradient(135deg,#3A3C42 0 3px,transparent 3px 6px)}

.ag-five{display:flex;
align-items:center;
gap:5px;
color:#9E9EA1;
font-size:9px;
font-weight:800}
.ag-five-label{width:13px}
.ag-five .ag-bar{height:4px;
border-radius:2px;
flex:1}
.ag-five-value{width:22px;
text-align:right}

.ag-reset-line{height:12px;
font-size:10px;
font-weight:800;
white-space:nowrap;
overflow:hidden;
color:#8A8A8E}

.ag-alert{height:49px;
box-sizing:border-box;
border-radius:12px;
border:1.5px solid;
display:flex;
align-items:center;
gap:7px;
padding:0 6px 0 4px}

.ag-alert .ag-chip{height:26px;
border-radius:13px;
padding:0 7px 0 5px}
.ag-alert .ag-chip svg{width:15px;
height:15px}
.ag-alert .ag-host{font-size:11px}

.ag-alert-copy{flex:1;
min-width:0;
display:flex;
flex-direction:column;
gap:1px}
.ag-alert-label{font-size:10px;
font-weight:1000;
letter-spacing:.8px;
white-space:nowrap}
.ag-alert-title{font-size:14px;
font-weight:900;
color:#FFFFFF;
white-space:nowrap;
overflow:hidden;
text-overflow:ellipsis}
.ag-alert-age{flex:none;
font-size:12px;
font-weight:1000}

.ag-empty{font-size:12px;
color:#A1A1A6;
padding:4px 2px}

.ag-reset{position:absolute;
inset:0;
display:flex;
align-items:center;
justify-content:center;
background:#000000;
color:#32D74B;
font-size:52px;
text-align:center;
animation:ag-reset 2s steps(1,end) infinite}

@keyframes ag-reset{0%,49%{opacity:0}
50%,100%{opacity:1}
}

.gl{position:absolute;
inset:0;
width:240px;
height:240px;
overflow:hidden;
box-sizing:border-box;
padding:4px 2px;
background:#000000;
color:#F5F7FA;
font-family:Nunito,'DejaVu Sans',sans-serif;
font-weight:900;
display:flex;
flex-direction:column;
gap:7px}

.gl-rows{flex:1;
min-height:0;
display:flex;
flex-direction:column;
gap:4px}

.gl-card{flex:1;
min-height:0;
box-sizing:border-box;
border-radius:12px;
border:1.5px solid;
overflow:hidden;
display:flex;
align-items:center;
gap:10px;
padding:0 10px 0 8px}

.gl-num{flex:none;
text-align:center;
font-weight:1000;
line-height:1;
letter-spacing:-1px;
font-variant-numeric:tabular-nums}
.gl-devices{flex:1;
min-width:0;
display:flex;
align-items:center;
gap:8px}
.gl-divider{flex:none;
width:1.5px;
align-self:stretch;
margin:8px 0}
.gl-providers{flex:none;
display:flex;
align-items:center;
gap:8px}
.gl-pair{display:flex;
align-items:center;
gap:3px}
.gl-count{font-weight:1000;
line-height:1;
font-variant-numeric:tabular-nums}
.gl-host{font-size:13px;
font-weight:1000;
color:#A9ACB2}
.gl-n4 .gl-num{width:34px;
font-size:32px}
.gl-n4 .gl-count{font-size:19px}
.gl-n3 .gl-num{width:38px;
font-size:38px}
.gl-n3 .gl-count{font-size:21px}
.gl-n2 .gl-num{width:44px;
font-size:48px}
.gl-n2 .gl-count{font-size:24px}
.gl-n1 .gl-num{width:auto;
min-width:64px;
font-size:100px;
letter-spacing:-4px}
.gl-n1 .gl-count{font-size:28px}
.gl-groups{flex:1;
min-width:0;
display:flex;
flex-direction:column;
justify-content:center;
gap:7px}
.gl-groups .gl-devices,.gl-groups .gl-providers{flex:none;
gap:12px}
.gl-rule{height:1.5px}

.gl-quiet{flex:1;
display:flex;
flex-direction:column;
justify-content:center;
padding-left:6px;
color:#8A8A8E}
.gl-quiet strong{font-size:44px;
font-weight:1000;
line-height:1}
.gl-quiet span{margin-top:6px;
font-size:17px;
font-weight:1000}

.gl-usage{flex:none;
display:flex;
flex-direction:column;
gap:7px;
padding:0 2px 1px}
.gl-meter{display:flex;
flex-direction:column;
gap:4px}
.gl-meter-head{height:22px;
display:flex;
align-items:center;
gap:7px}
.gl-percent{font-size:24px;
font-weight:1000;
line-height:1;
letter-spacing:-.5px;
font-variant-numeric:tabular-nums}
.gl-eta{flex:1;
text-align:right;
font-size:15px;
font-weight:1000;
white-space:nowrap;
color:#C7CBD1}
.gl .ag-bar{height:12px;
border-radius:6px}

</style>"""


class CodingAgentsWidget(Widget):
    WIDGET_TYPE: ClassVar[str] = "coding_agents"
    SCHEMA: ClassVar[dict[str, Any]] = {
        "name": "Coding Agents",
        "needs_entity": True,
        "entity_domains": ["sensor"],
        "options": [
            {
                "key": "layout",
                "type": "select",
                "label": "Layout",
                "options": ["glance", "list"],
                "default": "glance",
            },
            {
                "key": "show_five_hour",
                "type": "boolean",
                "label": "Show 5-hour usage",
                "default": False,
            },
            {
                "key": "host_aliases",
                "type": "text",
                "label": "Host aliases (JSON, maximum 3 letters)",
                "default": json.dumps(DEFAULT_ALIASES),
            },
            {
                "key": "homebot_entity_id",
                "type": "entity",
                "domains": ["sensor"],
                "label": "Homebot state",
            },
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
        for key in ("homebot_entity_id", "scene_entity_id"):
            if key == "scene_entity_id" and not self.is_animated():
                continue
            if self.config.options.get(key):
                entities.append(self.config.options[key])
        return list(dict.fromkeys(entities))

    def is_animated(self) -> bool:
        return self.config.options.get("reset_flash_enabled") is True

    def aliases(self) -> dict[str, str]:
        aliases = self.config.options.get("host_aliases", DEFAULT_ALIASES)
        if isinstance(aliases, str):
            aliases = json.loads(aliases)
        if not isinstance(aliases, dict) or any(
            not isinstance(k, str) or not isinstance(v, str) or not v.strip()
            for k, v in aliases.items()
        ):
            raise ValueError("host_aliases must be a JSON object of non-empty names")
        return {k.casefold(): v.strip().upper()[:3] for k, v in aliases.items()}

    @staticmethod
    def host_label(job: dict, aliases: dict) -> str:
        if job["display_provider"] == "homebot":
            name = {"fast": "HBF", "power": "HBP"}.get(job.get("homebot_lane"), "HB?")
        else:
            keys = [str(job.get(k) or "") for k in ("host", "display_name", "hostname")]
            name = next((aliases[k.casefold()] for k in keys if k.casefold() in aliases), None)
            name = name or next((k.upper()[:3] for k in keys if k), "???")
        return name

    def chip(self, job: dict, aliases: dict, identity: str) -> str:
        name = self.host_label(job, aliases)
        return (
            f'<span class="ag-chip">{logo(job["display_provider"], identity)}'
            f'<span class="ag-host">{escape(name)}</span></span>'
        )

    def title(self, job: dict, aliases: dict, right: str, *, alert: bool = False) -> str:
        # Blitz has no native text-overflow ellipsis. Use its own font shaper,
        # as the other widgets do, with the exact row/chip/gap dimensions.
        metrics = TextMetrics()
        host = self.host_label(job, aliases)
        host_px = 11 if alert else 10
        chip_width = (31 if alert else 26) + metrics.width(
            host, host_px, "semibold", tracking=0.5 / host_px
        )
        age_width = metrics.width(right, 12 if alert else 11, "extrabold")
        width = 211 - chip_width - age_width if alert else 222 - chip_width - max(22, age_width)
        return escape(
            metrics.truncate(
                job.get("name") or "Untitled task", 14 if alert else 13, width, "extrabold"
            )
        )

    @staticmethod
    def bar(window: dict, color: str, stale: bool) -> tuple[str, str]:
        remaining = window.get("remaining_percent")
        known = (
            not stale
            and isinstance(remaining, (int, float))
            and not isinstance(remaining, bool)
            and math.isfinite(remaining)
            and 0 <= remaining <= 100
        )
        if not known:
            return '<div class="ag-bar"><div class="ag-fill unknown"></div></div>', "--"
        fill = "#FF5A5F" if remaining < 15 else color
        return (
            (
                f'<div class="ag-bar">'
                f'<div class="ag-fill" style="width:{remaining}%;background:{fill}">'
                f"</div>"
                f"</div>"
            ),
            f"{round(remaining)}%",
        )

    @staticmethod
    def reset_line(window: dict, now: datetime, stale: bool) -> str:
        reset = instant(window.get("resets_at") or window.get("reset_at"))
        projected = instant(window.get("projected_exhaustion_at")) if not stale else None
        if projected and window.get("remaining_percent", 0) > 0:
            if reset and projected >= reset:
                return "Lasts to reset"
            local = projected.astimezone(now.tzinfo)
            period = (
                "morning"
                if 6 <= local.hour < 12
                else "afternoon"
                if 12 <= local.hour < 18
                else "evening"
                if 18 <= local.hour < 22
                else "night"
            )
            return f"ETA {local:%a} {period}"
        if not reset:
            return "Reset --"
        local = reset.astimezone(now.tzinfo)
        minute = f":{local.minute:02d}" if local.minute else ""
        return f"Resets {local:%a} {local.hour % 12 or 12}{minute} {local:%p}"

    def render_html(self, ctx: Any, state: WidgetState) -> str:
        del ctx
        now = state.now or datetime.now(UTC)
        data = (
            state.entity.attributes
            if state.entity and state.entity.state not in {"unavailable", "unknown"}
            else {}
        )
        hb = state.entities.get(self.config.options.get("homebot_entity_id", ""))
        homebot = hb.attributes if hb and hb.state not in {"unavailable", "unknown"} else {}
        jobs = collect_jobs(data) + collect_jobs(homebot, homebot=True)
        priority = {
            "working": 0,
            "waiting": 0,
            "error": 0,
            "done": 1,
            "idle": 2,
            "interrupted": 2,
            "unknown": 3,
        }
        jobs.sort(key=lambda j: (priority[j["display_state"]], -stamp(j)))
        aliases = self.aliases()
        if self.config.options.get("layout", "glance") == "list":
            body = self.list_body(jobs, aliases, data, now)
        else:
            body = self.glance(jobs, aliases, data, now)
        return CSS + body + self.reset_flash(state)

    def reset_flash(self, state: WidgetState) -> str:
        scene = state.entities.get(self.config.options.get("scene_entity_id", ""))
        activity = scene.attributes.get("codex_weekly_activity", {}) if scene else {}
        if (
            self.is_animated()
            and activity.get("state") == "fresh"
            and activity.get("celebration_active")
        ):
            return '<div class="ag-reset">CODEX<br>RESET!!</div>'
        return ""

    def device(self, job: dict, aliases: dict) -> str:
        if job["display_provider"] == "homebot":
            return "pi"
        label = self.host_label(job, aliases)
        return {"PC": "windows", "MAC": "apple", "PI": "pi"}.get(label, label)

    def pairs(self, keys: list[str], size: int, identity: str) -> str:
        # Unmapped hosts stay visible as their 3-letter label instead of an icon.
        known = {"windows", "apple", "pi", "claude", "codex", "homebot"}
        order = ["windows", "apple", "pi", "claude", "codex", "homebot"]
        counts = {k: keys.count(k) for k in dict.fromkeys(keys)}
        ranked = sorted(counts, key=lambda k: (order.index(k) if k in known else 99, k))
        return "".join(
            '<span class="gl-pair">'
            + (
                logo(k, f"{identity}-{k}", size)
                if k in known
                else f'<span class="gl-host">{escape(k)}</span>'
            )
            + f'<span class="gl-count">{counts[k]}</span></span>'
            for k in ranked
        )

    @staticmethod
    def unread_jobs(jobs: list[dict], data: dict) -> list[dict]:
        """Finished conversations the desktop app still marks unread.

        Done comes only from the apps' own unread lists, never from a reply finishing,
        so it clears exactly when the conversation is opened. Active, errored and
        sub-agent sessions are excluded.
        """
        known = {(j.get("provider"), j.get("host"), j.get("session_id")): j for j in jobs}
        busy = {"working", "waiting", "error"}
        done = []
        for read in data.get("read_states", []):
            provider, host = read.get("provider"), read.get("host")
            for session_id in read.get("unread_session_ids", []):
                job = known.get((provider, host, session_id), {})
                if job.get("parent_id") or job.get("display_state") in busy:
                    continue
                done.append({**job, "provider": provider, "host": host})
                done[-1]["display_provider"] = provider
        return done

    def glance(self, jobs: list[dict], aliases: dict, data: dict, now: datetime) -> str:
        states = [
            ("done", "#409CFF", "64,156,255", ".14", ".4"),
            ("working", "#32D74B", "50,215,75", ".10", ".35"),
            ("waiting", "#FF9F0A", "255,159,10", ".14", ".4"),
            ("error", "#FF5A5F", "255,90,95", ".14", ".4"),
        ]
        members = {"done": self.unread_jobs(jobs, data)}
        for key in ("working", "waiting", "error"):
            members[key] = [j for j in jobs if j["display_state"] == key]
        active = [s for s in states if members[s[0]]]
        n = len(active)
        size = {1: 24, 2: 21, 3: 19}.get(n, 17)
        cards = []
        for key, color, rgb, alpha, divider in active:
            group = members[key]
            devices = self.pairs([self.device(j, aliases) for j in group], size, key + "-d")
            providers = self.pairs([j["display_provider"] for j in group], size, key + "-p")
            line = f"background:rgba({rgb},{divider})"
            # Tall rows stack devices over providers; short rows keep them on one line.
            groups = (
                f'<div class="gl-groups"><div class="gl-devices">{devices}</div>'
                f'<div class="gl-rule" style="{line}"></div>'
                f'<div class="gl-providers">{providers}</div></div>'
                if n <= 2
                else f'<div class="gl-devices">{devices}</div>'
                f'<div class="gl-divider" style="{line}"></div>'
                f'<div class="gl-providers">{providers}</div>'
            )
            cards.append(
                f'<div class="gl-card" data-state="{key}" '
                f'style="border-color:{color};background:rgba({rgb},{alpha})">'
                f'<span class="gl-num" style="color:{color}">{len(group)}</span>{groups}</div>'
            )
        top = (
            f'<div class="gl-rows gl-n{n}">{"".join(cards)}</div>'
            if cards
            else '<div class="gl-quiet"><strong>All quiet</strong>'
            "<span>No agents running</span></div>"
        )
        meters = []
        for provider in ("claude", "codex"):
            sample = max(
                (u for u in data.get("usage", []) if u.get("provider") == provider),
                key=stamp,
                default={},
            )
            weekly = {w.get("name"): w for w in sample.get("windows", [])}.get("seven_day", {})
            color, stale = COLORS[provider], bool(sample.get("stale"))
            bar, percent = self.bar(weekly, color, stale)
            remaining = weekly.get("remaining_percent")
            percent_color = (
                "#8A8A8E"
                if percent == "--"
                else color
                if percent == "0%"
                else "#FF5A5F"
                if isinstance(remaining, (int, float)) and remaining < 15
                else "#F5F7FA"
            )
            captured = instant(sample.get("occurred_at"))
            if stale and captured:
                line, line_color = f"Stale · {captured.astimezone(now.tzinfo):%H:%M}", "#9E9EA1"
            else:
                line = self.reset_line(weekly, now, stale)
                line_color = color if line.startswith("Resets") else "#C7CBD1"
            meters.append(
                f'<section class="gl-meter" data-provider="{provider}">'
                f'<div class="gl-meter-head">{logo(provider, "meter-" + provider, 20)}'
                f'<span class="gl-percent" style="color:{percent_color}">{percent}</span>'
                f'<span class="gl-eta" style="color:{line_color}">{line}</span></div>'
                f"{bar}</section>"
            )
        return f'<div class="gl">{top}<div class="gl-usage">{"".join(meters)}</div></div>'

    def list_body(self, jobs: list[dict], aliases: dict, data: dict, now: datetime) -> str:
        counts = "".join(
            f'<span class="ag-count-{s}">● {n} {caption}</span>'
            for s, caption in (("working", "working"), ("waiting", "waiting"), ("error", "error"))
            if (n := sum(j["display_state"] == s for j in jobs))
        )
        rows = []
        five = self.config.options.get("show_five_hour") is True
        for i, job in enumerate(jobs[: 4 if five else 5]):
            status = job["display_state"]
            right = (
                "ERR"
                if status == "error"
                else "✓"
                if status == "done"
                else "?"
                if status == "unknown"
                else "STOP"
                if status == "interrupted"
                else "idle"
                if status == "idle"
                else age(job, now)
            )
            rows.append(
                f'<div class="ag-row {status}">{self.chip(job, aliases, str(i))}'
                f'<span class="ag-title">'
                f"{self.title(job, aliases, right)}</span>"
                f'<span class="ag-age">{right}</span>'
                f"</div>"
            )
        attention = max(
            (j for j in jobs if j["display_state"] in {"waiting", "error"}), key=stamp, default=None
        )
        if attention:
            error = attention["display_state"] == "error"
            color, rgb, label = (
                ("#FF5A5F", "255,90,95", "STOPPED WITH ERROR")
                if error
                else ("#FF9F0A", "255,159,10", "NEEDS YOU")
            )
            attention_title = self.title(
                attention, aliases, age(attention, now, alert=True), alert=True
            )
            bottom = (
                f'<div class="ag-alert" style="color:{color};border-color:{color};'
                f'background:rgba({rgb},.14)">{self.chip(attention, aliases, "alert")}'
                f'<div class="ag-alert-copy">'
                f'<span class="ag-alert-label">{label}</span>'
                f'<span class="ag-alert-title">'
                f"{attention_title}</span>"
                f"</div>"
                f'<span class="ag-alert-age">{age(attention, now, alert=True)}</span>'
                f"</div>"
            )
        else:
            columns = []
            for provider, label in (("codex", "Codex"), ("claude", "Claude")):
                sample = max(
                    (u for u in data.get("usage", []) if u.get("provider") == provider),
                    key=stamp,
                    default={},
                )
                windows = {w.get("name"): w for w in sample.get("windows", [])}
                weekly = windows.get("seven_day", {})
                color, stale = COLORS[provider], bool(sample.get("stale"))
                bar, percent = self.bar(weekly, color, stale)
                percent_style = f' style="color:{color}"' if percent == "0%" else ""
                short = ""
                if five:
                    shortbar, shortpct = self.bar(windows.get("five_hour", {}), color, stale)
                    short = (
                        f'<div class="ag-five">'
                        f'<span class="ag-five-label">5h</span>{shortbar}'
                        f'<span class="ag-five-value">{shortpct}</span>'
                        f"</div>"
                    )
                reset_text = self.reset_line(weekly, now, stale)
                linecolor = color if reset_text.startswith("Resets") else "#8A8A8E"
                columns.append(
                    f'<section class="ag-column" data-provider="{provider}">'
                    f'<div class="ag-provider">{logo(provider, "usage-" + provider)}'
                    f'<span class="ag-provider-name" style="color:{color}">{label}</span>'
                    f'<span class="ag-percent"{percent_style}>{percent}</span>'
                    f"</div>{short}{bar}"
                    f'<div class="ag-reset-line" style="color:{linecolor}">{reset_text}</div>'
                    f"</section>"
                )
            bottom = '<div class="ag-usage">' + "".join(columns) + "</div>"
        empty = '<div class="ag-empty">No reported jobs</div>' if not jobs else ""
        return (
            f'<div class="ag">'
            f'<header class="ag-head">'
            f"<span>AGENTS</span>"
            f'<span class="ag-counts">{counts}</span>'
            f"</header>"
            f'<div class="ag-list">{"".join(rows)}{empty}</div>'
            f'<div class="ag-bottom">{bottom}</div>'
            f"</div>"
        )
