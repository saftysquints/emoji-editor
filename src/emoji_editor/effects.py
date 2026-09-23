"""Effect library.

Every effect is a function ``(img, ctx, params) -> img`` operating on a square RGBA
canvas. ``ctx.t`` runs from 0 to 1 over one loop of the output GIF, so effects that
only use whole-number ``cycles`` of ``t`` loop seamlessly. Distances are fractions of
the canvas size so effects look the same at any resolution.
"""

from __future__ import annotations

import colorsys
import math
import random
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any, Callable

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

if TYPE_CHECKING:
    from .animation import Animation


@dataclass
class Param:
    name: str
    label: str
    kind: str  # float | int | choice | color | text | bool | image
    default: Any
    min: float | None = None
    max: float | None = None
    step: float | None = None
    choices: list[str] | None = None


@dataclass
class Effect:
    name: str
    label: str
    description: str
    params: list[Param]
    fn: Callable[[Image.Image, "Ctx", dict], Image.Image] = field(repr=False)

    def resolve(self, given: dict | None) -> dict:
        """Fill in defaults and coerce/clamp user-provided values."""
        given = given or {}
        out = {}
        for p in self.params:
            v = given.get(p.name, p.default)
            try:
                if p.kind == "float":
                    v = float(v)
                elif p.kind == "int":
                    v = int(round(float(v)))
                elif p.kind == "bool":
                    v = v if isinstance(v, bool) else str(v).lower() in ("1", "true", "yes", "on")
                elif p.kind == "choice" and v not in (p.choices or []):
                    v = p.default
                else:
                    v = str(v)
            except (TypeError, ValueError):
                v = p.default
            if p.kind in ("float", "int"):
                if p.min is not None:
                    v = max(p.min, v)
                if p.max is not None:
                    v = min(p.max, v)
            out[p.name] = v
        return out

    def schema(self) -> dict:
        return {
            "name": self.name,
            "label": self.label,
            "description": self.description,
            "params": [{k: v for k, v in asdict(p).items() if v is not None} for p in self.params],
        }


@dataclass
class Ctx:
    t: float  # 0..1 position in the loop
    index: int
    count: int
    ms: float = 0.0  # time since the loop started
    # Looks up an overlay image by reference: (ref, remove_background) -> Animation
    assets: Callable[[str, bool], "Animation"] | None = None

    def phase(self, cycles: float) -> float:
        return 2 * math.pi * self.t * cycles


EFFECTS: dict[str, Effect] = {}


def effect(name: str, label: str, description: str, *params: Param):
    def register(fn):
        EFFECTS[name] = Effect(name, label, description, list(params), fn)
        return fn

    return register


def cycles_param(default: int = 1) -> Param:
    return Param("cycles", "Cycles per loop", "int", default, 0, 8, 1)


def direction_param() -> Param:
    return Param("direction", "Direction", "choice", "clockwise", choices=["clockwise", "counter-clockwise"])


# --- helpers ------------------------------------------------------------------


def affine(
    img: Image.Image,
    dx: float = 0.0,
    dy: float = 0.0,
    angle: float = 0.0,
    sx: float = 1.0,
    sy: float = 1.0,
    pivot: tuple[float, float] | None = None,
) -> Image.Image:
    """Scale then rotate (degrees, counter-clockwise) about `pivot`, then translate by (dx, dy) pixels."""
    w, h = img.size
    px, py = pivot if pivot else (w / 2, h / 2)
    sx = math.copysign(max(abs(sx), 1e-3), sx)
    sy = math.copysign(max(abs(sy), 1e-3), sy)
    c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    # PIL wants the inverse mapping: output pixel -> input pixel.
    a, b = c / sx, -s / sx
    d, e = s / sy, c / sy
    ox, oy = px + dx, py + dy
    data = (a, b, px - a * ox - b * oy, d, e, py - d * ox - e * oy)
    # Premultiplied alpha avoids dark fringes when resampling transparent edges.
    out = img.convert("RGBa").transform((w, h), Image.Transform.AFFINE, data, Image.Resampling.BICUBIC)
    return out.convert("RGBA")


def hue_color(hue: float, sat: float = 1.0, val: float = 1.0) -> np.ndarray:
    return np.array(colorsys.hsv_to_rgb(hue % 1.0, sat, val), dtype=np.float32)


def parse_color(value: str) -> tuple[int, int, int]:
    value = value.strip().lstrip("#")
    if len(value) == 3:
        value = "".join(ch * 2 for ch in value)
    try:
        return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)
    except (ValueError, IndexError):
        return 255, 255, 255


def to_array(img: Image.Image) -> np.ndarray:
    return np.asarray(img, dtype=np.float32) / 255.0


def from_array(arr: np.ndarray) -> Image.Image:
    return Image.fromarray((np.clip(arr, 0, 1) * 255 + 0.5).astype(np.uint8), "RGBA")


FONT_CANDIDATES = ["Impact.ttf", "Anton-Regular.ttf", "DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf"]


def load_font(size: int) -> ImageFont.ImageFont:
    for name in FONT_CANDIDATES:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


# --- color effects ------------------------------------------------------------


@effect(
    "rainbow_tint",
    "Rainbow tint",
    "Recolor the image through a cycling hue, like the party parrot. Set cycles to 0 for a static tint.",
    Param("strength", "Strength", "float", 0.8, 0, 1, 0.05),
    cycles_param(),
    Param("hue", "Starting hue", "float", 0.0, 0, 1, 0.01),
    Param("saturation", "Saturation", "float", 1.0, 0, 1, 0.05),
)
def rainbow_tint(img, ctx, p):
    arr = to_array(img)
    rgb = arr[..., :3]
    lum = rgb @ np.array([0.299, 0.587, 0.114], dtype=np.float32)
    color = hue_color(p["hue"] + ctx.t * p["cycles"], p["saturation"])
    lum = lum[..., None]
    # Shadows stay dark, mid-tones take the color, highlights lift toward white.
    tinted = color * (0.15 + 1.05 * lum) + (lum**4) * 0.5 * (1 - color)
    arr[..., :3] = rgb * (1 - p["strength"]) + tinted * p["strength"]
    return from_array(arr)


@effect(
    "hue_shift",
    "Hue shift",
    "Rotate every color around the color wheel, keeping the image's own contrast.",
    cycles_param(),
    Param("offset", "Offset", "float", 0.0, 0, 1, 0.01),
)
def hue_shift(img, ctx, p):
    shift = int(((p["offset"] + ctx.t * p["cycles"]) % 1.0) * 256)
    if shift == 0:
        return img
    alpha = img.getchannel("A")
    h, s, v = img.convert("RGB").convert("HSV").split()
    h = h.point(lambda x: (x + shift) % 256)
    out = Image.merge("HSV", (h, s, v)).convert("RGB")
    out.putalpha(alpha)
    return out


@effect(
    "fade",
    "Blink / fade",
    "Pulse the opacity.",
    Param("minimum", "Minimum opacity", "float", 0.2, 0, 1, 0.05),
    cycles_param(),
)
def fade(img, ctx, p):
    k = p["minimum"] + (1 - p["minimum"]) * (math.cos(ctx.phase(p["cycles"])) + 1) / 2
    alpha = img.getchannel("A").point(lambda a: int(a * k))
    out = img.copy()
    out.putalpha(alpha)
    return out


# --- motion effects -----------------------------------------------------------


@effect(
    "orbit",
    "Party bob",
    "Move in a loop while leaning into the motion — the party parrot head-bang.",
    Param("radius", "Radius", "float", 0.08, 0, 0.3, 0.01),
    Param("vertical", "Vertical ratio", "float", 0.6, 0, 1.5, 0.05),
    Param("tilt", "Lean (degrees)", "float", 12, 0, 45, 1),
    cycles_param(),
    direction_param(),
)
def orbit(img, ctx, p):
    w, _ = img.size
    sign = 1 if p["direction"] == "clockwise" else -1
    ph = ctx.phase(p["cycles"]) * sign
    dx = p["radius"] * w * math.sin(ph)
    dy = -p["radius"] * p["vertical"] * w * math.cos(ph)
    return affine(img, dx, dy, angle=-p["tilt"] * math.sin(ph))


@effect(
    "spin",
    "Spin",
    "Rotate all the way around.",
    cycles_param(),
    direction_param(),
)
def spin(img, ctx, p):
    sign = -1 if p["direction"] == "clockwise" else 1
    return affine(img, angle=sign * 360 * ctx.t * p["cycles"])


@effect(
    "shake",
    "Intensify / shake",
    "Random jitter, as in [THING INTENSIFIES].",
    Param("amount", "Amount", "float", 0.05, 0, 0.3, 0.01),
    Param("rotation", "Rotation jitter (degrees)", "float", 4, 0, 45, 1),
    Param("seed", "Seed", "int", 1, 0, 999, 1),
)
def shake(img, ctx, p):
    rng = random.Random(p["seed"] * 100003 + ctx.index)
    w, _ = img.size
    amt = p["amount"] * w
    return affine(img, rng.uniform(-amt, amt), rng.uniform(-amt, amt), rng.uniform(-p["rotation"], p["rotation"]))


@effect(
    "bounce",
    "Bounce",
    "Hop up and down with a squash on landing.",
    Param("height", "Height", "float", 0.15, 0, 0.5, 0.01),
    Param("squash", "Squash", "float", 0.2, 0, 0.5, 0.01),
    cycles_param(),
)
def bounce(img, ctx, p):
    w, h = img.size
    phase = (ctx.t * p["cycles"]) % 1.0
    lift = abs(math.sin(math.pi * phase))
    # Squash only near the ground.
    squash = p["squash"] * max(0.0, 1 - lift * 4)
    sy, sx = 1 - squash, 1 + squash * 0.8
    # Offset so the scaled content keeps the same bottom edge, and start from lower in the canvas.
    dy = -lift * p["height"] * h + (1 - sy) * h / 2 + p["height"] * h / 2
    return affine(img, 0, dy, sx=sx, sy=sy)


@effect(
    "pulse",
    "Pulse",
    "Grow and shrink.",
    Param("amount", "Amount", "float", 0.12, 0, 0.5, 0.01),
    cycles_param(),
)
def pulse(img, ctx, p):
    s = 1 + p["amount"] * math.sin(ctx.phase(p["cycles"]))
    return affine(img, sx=s, sy=s)


def _ease(u: float, style: str) -> float:
    # Gentle curves: the zoom is already in log space, so strong easing looks like a jump cut.
    if style == "accelerate":
        return u * u
    if style == "decelerate":
        return 1 - (1 - u) ** 2
    if style == "overshoot":  # past the target, then settle back
        c1 = 1.1
        return 1 + (c1 + 1) * (u - 1) ** 3 + c1 * (u - 1) ** 2
    return u * u * (3 - 2 * u)  # smooth


@effect(
    "zoom",
    "Zoom",
    "Start zoomed out and zoom in, then hold. Push the end zoom past 100% to fill the frame "
    "with a face; move the focus point to zoom toward something off-center.",
    Param("start", "Start zoom", "float", 0.1, 0.02, 1.5, 0.01),
    Param("end", "End zoom", "float", 1.3, 0.2, 4, 0.05),
    Param("duration", "Zoom time", "float", 0.35, 0.05, 1, 0.05),
    Param("wait", "Pause first", "float", 0.1, 0, 0.8, 0.05),
    Param("easing", "Easing", "choice", "smooth", choices=["smooth", "accelerate", "decelerate", "overshoot"]),
    Param("finish", "Afterwards", "choice", "jump back", choices=["jump back", "zoom back out"]),
    Param("focus_x", "Focus (horizontal)", "float", 0.5, 0, 1, 0.01),
    Param("focus_y", "Focus (vertical)", "float", 0.5, 0, 1, 0.01),
)
def zoom(img, ctx, p):
    t, wait = ctx.t, p["wait"]
    back = p["finish"] == "zoom back out"
    d = max(0.01, min(p["duration"], 1 - wait, (1 - wait) / 2 if back else 1))
    if t < wait:
        e = 0.0
    elif t < wait + d:
        e = _ease((t - wait) / d, p["easing"])
    elif back and t > 1 - d:
        e = _ease((1 - t) / d, p["easing"])
    else:
        e = 1.0
    # Interpolate in log space so the zoom rate looks steady.
    s = p["start"] * (p["end"] / p["start"]) ** e
    # Zoomed out, the image is centered; zoomed in, the focus point is centered.
    w, h = img.size
    k = min(max(e, 0.0), 1.0)
    qx = w / 2 + (p["focus_x"] - 0.5) * w * k
    qy = h / 2 + (p["focus_y"] - 0.5) * h * k
    return affine(img, w / 2 - qx, h / 2 - qy, sx=s, sy=s, pivot=(qx, qy))


@effect(
    "wobble",
    "Rock / wobble",
    "Rock side to side. Pivot at the bottom for a head-nodding jam.",
    Param("angle", "Angle (degrees)", "float", 15, 0, 90, 1),
    Param("pivot", "Pivot", "choice", "bottom", choices=["bottom", "center", "top"]),
    cycles_param(),
)
def wobble(img, ctx, p):
    w, h = img.size
    py = {"bottom": 0.92, "center": 0.5, "top": 0.08}[p["pivot"]] * h
    return affine(img, angle=p["angle"] * math.sin(ctx.phase(p["cycles"])), pivot=(w / 2, py))


@effect(
    "flip",
    "Coin flip",
    "Spin in 3D around an axis.",
    Param("axis", "Axis", "choice", "vertical", choices=["vertical", "horizontal"]),
    cycles_param(),
)
def flip(img, ctx, p):
    k = math.cos(ctx.phase(p["cycles"]))
    return affine(img, sx=k, sy=1) if p["axis"] == "vertical" else affine(img, sx=1, sy=k)


@effect(
    "slide",
    "Slide",
    "Travel across and wrap around, like a marquee.",
    Param("axis", "Direction", "choice", "left", choices=["left", "right", "up", "down"]),
    cycles_param(),
)
def slide(img, ctx, p):
    w, h = img.size
    frac = (ctx.t * p["cycles"]) % 1.0
    dx, dy = {"left": (-frac * w, 0), "right": (frac * w, 0), "up": (0, -frac * h), "down": (0, frac * h)}[p["axis"]]
    a = affine(img, dx, dy)
    # A second copy trails behind so the edge wraps.
    b = affine(img, dx + (w if dx < 0 else -w if dx > 0 else 0), dy + (h if dy < 0 else -h if dy > 0 else 0))
    return Image.alpha_composite(a, b)


@effect(
    "wave",
    "Wave",
    "Ripple like a flag.",
    Param("amplitude", "Amplitude", "float", 0.04, 0, 0.2, 0.005),
    Param("wavelength", "Wavelength", "float", 0.7, 0.1, 3, 0.05),
    Param("axis", "Ripple", "choice", "horizontal", choices=["horizontal", "vertical"]),
    cycles_param(),
)
def wave(img, ctx, p):
    arr = np.asarray(img)
    if p["axis"] == "vertical":
        arr = arr.transpose(1, 0, 2)
    h, w = arr.shape[:2]
    rows = np.arange(h)
    shift = p["amplitude"] * w * np.sin(2 * math.pi * (rows / (p["wavelength"] * h) - ctx.t * p["cycles"]))
    src_x = np.round(np.arange(w)[None, :] - shift[:, None]).astype(int)
    valid = (src_x >= 0) & (src_x < w)
    out = arr[rows[:, None], np.clip(src_x, 0, w - 1)].copy()
    out[~valid] = 0
    if p["axis"] == "vertical":
        out = out.transpose(1, 0, 2)
    return Image.fromarray(np.ascontiguousarray(out), "RGBA")


@effect("mirror", "Mirror", "Flip the image (static).", Param("axis", "Flip", "choice", "horizontal", choices=["horizontal", "vertical"]))
def mirror(img, ctx, p):
    return img.transpose(Image.Transpose.FLIP_LEFT_RIGHT if p["axis"] == "horizontal" else Image.Transpose.FLIP_TOP_BOTTOM)


# --- decoration ---------------------------------------------------------------


@effect(
    "outline",
    "Outline",
    "Sticker-style outline, so the emoji stands out on light and dark themes.",
    Param("color", "Color", "color", "#ffffff"),
    Param("width", "Width", "float", 0.03, 0.005, 0.1, 0.005),
)
def outline(img, ctx, p):
    w, _ = img.size
    size = max(3, int(p["width"] * w) * 2 + 1)
    alpha = img.getchannel("A").point(lambda a: 255 if a > 40 else 0)
    # Repeated small max-filters approximate a round dilation and stay fast.
    grown = alpha
    remaining = size
    while remaining > 1:
        step = min(remaining, 7)
        step -= 1 - step % 2
        grown = grown.filter(ImageFilter.MaxFilter(step))
        remaining -= step - 1
    grown = grown.filter(ImageFilter.GaussianBlur(0.8))
    layer = Image.new("RGBA", img.size, (*parse_color(p["color"]), 255))
    layer.putalpha(grown)
    return Image.alpha_composite(layer, img)


@effect(
    "background",
    "Background",
    "Fill behind the image. Rainbow mode cycles the color.",
    Param("mode", "Mode", "choice", "solid", choices=["solid", "rainbow", "circle", "rainbow circle"]),
    Param("color", "Color", "color", "#ffcc00"),
    cycles_param(),
)
def background(img, ctx, p):
    if "rainbow" in p["mode"]:
        rgb = tuple(int(c * 255) for c in hue_color(ctx.t * p["cycles"], 0.75, 1.0))
    else:
        rgb = parse_color(p["color"])
    w, h = img.size
    if "circle" in p["mode"]:
        bg = Image.new("RGBA", img.size, (0, 0, 0, 0))
        ImageDraw.Draw(bg).ellipse((0, 0, w - 1, h - 1), fill=(*rgb, 255))
    else:
        bg = Image.new("RGBA", img.size, (*rgb, 255))
    return Image.alpha_composite(bg, img)


@effect(
    "confetti",
    "Confetti",
    "Falling party confetti.",
    Param("count", "Pieces", "int", 24, 1, 120, 1),
    Param("size", "Piece size", "float", 0.05, 0.01, 0.15, 0.005),
    Param("layer", "Layer", "choice", "front", choices=["front", "behind"]),
    Param("seed", "Seed", "int", 7, 0, 999, 1),
    cycles_param(),
)
def confetti(img, ctx, p):
    w, h = img.size
    rng = random.Random(p["seed"])
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    size = p["size"] * w
    cycles = max(1, p["cycles"])
    for _ in range(p["count"]):
        x0, y0 = rng.random(), rng.random()
        speed = rng.choice([1, 1, 2]) * cycles  # whole numbers keep the loop seamless
        phase, spin_dir = rng.random(), rng.choice([-1, 1])
        color = tuple(int(c * 255) for c in hue_color(rng.random(), 0.85, 1.0))
        y = ((y0 + ctx.t * speed) % 1.0) * (h + 2 * size) - size
        x = x0 * w + size * 1.5 * math.sin(2 * math.pi * (ctx.t * speed + phase))
        ang = spin_dir * 2 * math.pi * (ctx.t * speed + phase)
        # A flat rectangle whose apparent width flutters as it tumbles.
        half_w = size / 2 * abs(math.cos(ang)) + 0.5
        half_h = size / 4
        ca, sa = math.cos(ang * 0.5), math.sin(ang * 0.5)
        pts = [(x + cx * ca - cy * sa, y + cx * sa + cy * ca) for cx, cy in ((-half_w, -half_h), (half_w, -half_h), (half_w, half_h), (-half_w, half_h))]
        draw.polygon(pts, fill=(*color, 255))
    return Image.alpha_composite(layer, img) if p["layer"] == "behind" else Image.alpha_composite(img, layer)


@effect(
    "caption",
    "Caption",
    "Add bold text with an outline.",
    Param("text", "Text", "text", "NICE"),
    Param("position", "Position", "choice", "bottom", choices=["top", "center", "bottom"]),
    Param("size", "Text size", "float", 0.28, 0.08, 0.6, 0.01),
    Param("color", "Color", "color", "#ffffff"),
    Param("stroke", "Outline color", "color", "#000000"),
    Param("rainbow", "Rainbow text", "bool", False),
)
def caption(img, ctx, p):
    text = p["text"].strip()
    if not text:
        return img
    w, h = img.size
    size = max(6, int(p["size"] * h))
    font = load_font(size)
    stroke = max(1, size // 10)
    draw = ImageDraw.Draw(img := img.copy())
    # Shrink until it fits the width.
    while size > 6:
        left, top, right, bottom = draw.textbbox((0, 0), text, font=font, stroke_width=stroke)
        if right - left <= w * 0.96:
            break
        size = int(size * 0.9)
        font, stroke = load_font(size), max(1, size // 10)
    left, top, right, bottom = draw.textbbox((0, 0), text, font=font, stroke_width=stroke)
    tw, th = right - left, bottom - top
    x = (w - tw) / 2 - left
    margin = h * 0.03
    y = {"top": margin, "center": (h - th) / 2, "bottom": h - th - margin}[p["position"]] - top
    fill = parse_color(p["color"])
    if p["rainbow"]:
        fill = tuple(int(c * 255) for c in hue_color(ctx.t, 0.8, 1.0))
    draw.text((x, y), text, font=font, fill=(*fill, 255), stroke_width=stroke, stroke_fill=(*parse_color(p["stroke"]), 255))
    return img


@effect(
    "overlay",
    "Overlay image",
    "Layer another image or GIF over (or behind) the subject. Effects listed after this one also "
    "apply to it, so move it above a motion effect to make it move with the subject.",
    Param("image", "Image", "image", ""),
    Param("x", "Horizontal", "float", 0.5, -0.25, 1.25, 0.01),
    Param("y", "Vertical", "float", 0.5, -0.25, 1.25, 0.01),
    Param("scale", "Size", "float", 0.5, 0.05, 2, 0.01),
    Param("rotation", "Rotation", "float", 0, -180, 180, 1),
    Param("opacity", "Opacity", "float", 1.0, 0, 1, 0.05),
    Param("layer", "Layer", "choice", "front", choices=["front", "behind"]),
    Param("timing", "GIF timing", "choice", "own speed", choices=["own speed", "fit to loop"]),
    Param("flip", "Mirror", "bool", False),
    Param("cutout", "Remove background", "bool", False),
)
def overlay(img, ctx, p):
    if not p["image"] or ctx.assets is None:
        return img
    anim = ctx.assets(p["image"], p["cutout"])
    if p["timing"] == "fit to loop":
        frame = anim.frame_at(ctx.t * anim.total_ms)
    else:
        frame = anim.frame_at(ctx.ms)

    w, h = img.size
    fw, fh = frame.size
    k = p["scale"] * w / max(fw, fh)
    ov = frame.convert("RGBa").resize((max(1, round(fw * k)), max(1, round(fh * k))), Image.Resampling.LANCZOS)
    if p["flip"]:
        ov = ov.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    if p["rotation"]:
        ov = ov.rotate(p["rotation"], resample=Image.Resampling.BICUBIC, expand=True)
    ov = ov.convert("RGBA")
    if p["opacity"] < 1:
        ov.putalpha(ov.getchannel("A").point(lambda a: int(a * p["opacity"])))

    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    layer.paste(ov, (round(p["x"] * w - ov.width / 2), round(p["y"] * h - ov.height / 2)))
    return Image.alpha_composite(layer, img) if p["layer"] == "behind" else Image.alpha_composite(img, layer)


def apply_effects(img: Image.Image, ctx: Ctx, stack: list[tuple[Effect, dict]]) -> Image.Image:
    for eff, params in stack:
        img = eff.fn(img, ctx, params)
    return img
