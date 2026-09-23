"""Turn a prepared source animation plus an effect stack into output frames."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from PIL import Image

from .animation import Animation
from .effects import EFFECTS, Ctx, apply_effects


@dataclass
class RenderOptions:
    size: int = 128
    # None = follow the source: its own frames if animated, otherwise 12.
    frames: int | None = None
    delay: int = 50  # ms per frame (ignored when following an animated source's timing)
    scale: float = 0.9  # subject size relative to the canvas; leave room for motion
    effects: list[tuple[str, dict]] = field(default_factory=list)
    supersample: int = 2  # render bigger, then downscale, for smooth motion
    # Resolves overlay image references: (ref, remove_background) -> Animation. Raise ValueError if missing.
    assets: Callable[[str, bool], Animation] | None = None


def resolve_stack(effects: list[tuple[str, dict]]):
    stack = []
    for name, params in effects:
        if name not in EFFECTS:
            raise ValueError(f"unknown effect: {name!r} (choose from {', '.join(EFFECTS)})")
        eff = EFFECTS[name]
        stack.append((eff, eff.resolve(params)))
    return stack


def fit(frame: Image.Image, canvas: int, scale: float) -> Image.Image:
    w, h = frame.size
    k = canvas * scale / max(w, h)
    nw, nh = max(1, round(w * k)), max(1, round(h * k))
    out = Image.new("RGBA", (canvas, canvas), (0, 0, 0, 0))
    resized = frame.convert("RGBa").resize((nw, nh), Image.Resampling.LANCZOS).convert("RGBA")
    out.paste(resized, ((canvas - nw) // 2, (canvas - nh) // 2))
    return out


def timeline(anim: Animation, opts: RenderOptions) -> tuple[list[Image.Image], list[int]]:
    """Pick the source frame and duration for each output frame."""
    if opts.frames is None and anim.animated:
        return list(anim.frames), list(anim.durations)
    count = opts.frames or 12
    delay = max(20, opts.delay)
    return [anim.frame_at(i * delay) for i in range(count)], [delay] * count


def render(anim: Animation, opts: RenderOptions) -> tuple[list[Image.Image], list[int]]:
    stack = resolve_stack(opts.effects)
    work = min(opts.size * max(1, opts.supersample), 640)
    sources, durations = timeline(anim, opts)
    # GIF delays are stored in 10ms units.
    durations = [max(20, round(d / 10) * 10) for d in durations]

    fitted: dict[int, Image.Image] = {}
    total = sum(durations)
    out, start = [], 0
    for i, (src, dur) in enumerate(zip(sources, durations)):
        base = fitted.get(id(src))
        if base is None:
            base = fitted[id(src)] = fit(src, work, opts.scale)
        frame = apply_effects(base, Ctx(t=start / total, index=i, count=len(sources), ms=start, assets=opts.assets), stack)
        if work != opts.size:
            frame = frame.convert("RGBa").resize((opts.size, opts.size), Image.Resampling.LANCZOS).convert("RGBA")
        out.append(frame)
        start += dur
    return out, durations
