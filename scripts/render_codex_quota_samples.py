#!/usr/bin/env python3
"""Render deterministic Codex quota review samples and validate the artifacts."""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageSequence

sys.path.insert(0, str(Path(__file__).parent.parent))

from custom_components.geekmagic.render_context import RenderContext
from custom_components.geekmagic.renderer import Renderer
from custom_components.geekmagic.widgets.codex_quota import (
    CRITICAL_RED,
    EMPTY_RING,
    HEALTHY_GREEN,
    WARNING_AMBER,
    CodexQuotaDisplay,
    build_quota_snapshot,
)
from custom_components.geekmagic.widgets.state import EntityState
from custom_components.geekmagic.widgets.theme import get_theme

OUTPUT_DIR = Path(__file__).parent.parent / "artifacts" / "codex_quota"
NOW = datetime(2026, 8, 8, 12, 0, tzinfo=UTC)
ENTITY_ID = "sensor.codex_usage_codex_weekly_remaining"


def render_canvas(remaining: str, reset_seconds: int | None, frame: int = 0):
    """Render one deterministic supersampled quota canvas."""
    attributes: dict[str, object] = {}
    if reset_seconds is not None:
        attributes = {
            "secondary_reset_at": (NOW + timedelta(seconds=reset_seconds)).timestamp(),
            "secondary_reset_after_seconds": reset_seconds,
            "captured_at": NOW.isoformat(),
        }
    entity = EntityState(ENTITY_ID, remaining, attributes)
    snapshot = build_quota_snapshot(entity, NOW)
    renderer = Renderer()
    canvas, draw = renderer.create_canvas(background=(0, 0, 0))
    context = RenderContext(draw, (0, 0, 240, 240), renderer, theme=get_theme("watchos"))
    CodexQuotaDisplay(snapshot, frame).render(context, 0, 0, 240, 240)
    return renderer, canvas


def write_png(name: str, remaining: str, reset_seconds: int | None, frame: int = 0) -> Path:
    """Render, encode, and write one PNG sample."""
    renderer, canvas = render_canvas(remaining, reset_seconds, frame)
    path = OUTPUT_DIR / name
    path.write_bytes(renderer.to_png(canvas))
    return path


def assert_color(path: Path, expected: tuple[int, int, int]) -> None:
    """Assert an expected semantic color appears in a sample."""
    with Image.open(path) as image:
        assert expected in set(image.convert("RGB").getdata()), (
            f"{expected} missing from {path.name}"
        )


def main() -> int:
    """Generate and validate the complete requested artifact set."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    outputs = [
        write_png("codex-100-frame-a.png", "100", 2601, 0),
        write_png("codex-100-frame-b.png", "100", 2601, 1),
        write_png("codex-73-green.png", "73", 136800),
        write_png("codex-18-amber.png", "18", 43200),
        write_png("codex-5-red.png", "5", 11520),
        write_png("codex-0-empty-days.png", "0", 136800),
        write_png("codex-0-empty-hours.png", "0", 11520),
        write_png("codex-0-empty-seconds.png", "0", 2601),
        write_png("codex-unavailable.png", "unknown", None),
    ]

    renderer_a, frame_a = render_canvas("100", 2601, 0)
    _, frame_b = render_canvas("100", 2601, 1)
    gif_path = OUTPUT_DIR / "codex-reset.gif"
    gif_path.write_bytes(renderer_a.to_gif([frame_a, frame_b], [1000, 1000], loop=0))

    for path in outputs:
        with Image.open(path) as image:
            assert image.size == (240, 240), path
            assert image.getbbox() is not None, path
            assert len(set(image.convert("RGB").getdata())) > 1, path

    with Image.open(gif_path) as image:
        frames = [frame.copy() for frame in ImageSequence.Iterator(image)]
        assert image.size == (240, 240)
        assert len(frames) == 2
        assert [frame.info.get("duration") for frame in frames] == [1000, 1000]
        assert image.info.get("loop") == 0
        assert len(gif_path.read_bytes()) > 1000

    assert_color(OUTPUT_DIR / "codex-73-green.png", HEALTHY_GREEN)
    assert_color(OUTPUT_DIR / "codex-18-amber.png", WARNING_AMBER)
    assert_color(OUTPUT_DIR / "codex-5-red.png", CRITICAL_RED)
    assert_color(OUTPUT_DIR / "codex-0-empty-days.png", EMPTY_RING)

    # The renderer receives only metric/countdown strings plus the exact reset announcement.
    source = (
        Path(__file__).parent.parent / "custom_components/geekmagic/widgets/codex_quota.py"
    ).read_text()
    assert '"remaining"' not in source.lower()
    assert '"CODEX"' in source
    assert '"RESET!!"' in source

    with Image.open(BytesIO(gif_path.read_bytes())) as image:
        assert image.n_frames == 2

    for path in [*outputs, gif_path]:
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
