"""GIF encoding with transparency, and shrinking output to fit Slack's upload limit."""

from __future__ import annotations

import io
from dataclasses import dataclass, field

import numpy as np
from PIL import Image

from .effects import parse_color

SLACK_MAX_BYTES = 128 * 1024


@dataclass
class EncodeResult:
    data: bytes
    size: int
    frames: int
    colors: int
    dither: bool
    notes: list[str] = field(default_factory=list)

    @property
    def fits(self) -> bool:
        return len(self.data) <= SLACK_MAX_BYTES


def encode_gif(
    frames: list[Image.Image],
    durations: list[int],
    colors: int = 256,
    dither: bool = True,
    background: str | None = None,
) -> bytes:
    """Encode RGBA frames. With `background=None` the GIF is transparent, else flattened onto that color."""
    dith = Image.Dither.FLOYDSTEINBERG if dither else Image.Dither.NONE
    transparent = background is None

    if transparent:
        alphas = [np.asarray(f.getchannel("A")) for f in frames]
        masks = [a < 128 for a in alphas]
        rgbs = [f.convert("RGB") for f in frames]
        n = min(colors, 255)  # reserve one palette slot for transparency
    else:
        bg = Image.new("RGBA", frames[0].size, (*parse_color(background), 255))
        rgbs = [Image.alpha_composite(bg, f).convert("RGB") for f in frames]
        masks = None
        n = min(colors, 256)

    # One shared palette built from every visible pixel of every frame, so colors don't flicker.
    pixels = np.concatenate(
        [np.asarray(im).reshape(-1, 3)[~m.reshape(-1)] if masks else np.asarray(im).reshape(-1, 3) for im, m in zip(rgbs, masks or [None] * len(rgbs))]
    )
    if len(pixels) == 0:
        pixels = np.zeros((1, 3), np.uint8)
    palette_img = Image.fromarray(pixels.reshape(1, -1, 3), "RGB").quantize(n, method=Image.Quantize.MEDIANCUT)
    palette = palette_img.getpalette()[: 3 * n]
    palette += [0] * (3 * n - len(palette))

    out = []
    for i, im in enumerate(rgbs):
        idx = np.array(im.quantize(palette=palette_img, dither=dith))
        if transparent:
            idx[masks[i]] = n
        p = Image.fromarray(idx.astype(np.uint8), "P")
        p.putpalette(palette + ([255, 0, 255] if transparent else []))
        out.append(p)

    buf = io.BytesIO()
    extra = {"transparency": n, "disposal": 2} if transparent else {}
    out[0].save(
        buf,
        "GIF",
        save_all=True,
        append_images=out[1:],
        duration=durations,
        loop=0,
        optimize=False,
        **extra,
    )
    return buf.getvalue()


def _decimate(frames, durations):
    """Drop every other frame, keeping total loop time the same."""
    if len(frames) < 4:
        return None
    kept = frames[::2]
    durs = [durations[i] + (durations[i + 1] if i + 1 < len(durations) else 0) for i in range(0, len(durations), 2)]
    return kept, durs


def encode_for_slack(
    frames: list[Image.Image],
    durations: list[int],
    background: str | None = None,
    max_bytes: int = SLACK_MAX_BYTES,
    dither: bool = True,
) -> EncodeResult:
    """Encode, degrading quality step by step until the file fits in `max_bytes`."""
    notes: list[str] = []
    size = frames[0].width

    def attempt(fr, du, colors, dith):
        data = encode_gif(fr, du, colors=colors, dither=dith, background=background)
        # Report what's in the file: the GIF writer merges identical consecutive frames.
        stored = Image.open(io.BytesIO(data)).n_frames
        return EncodeResult(data, fr[0].width, stored, colors, dith, notes)

    ladder = [(256, dither), (256, False), (128, False), (96, False), (64, False), (48, False), (32, False)]
    while True:
        result = None
        for colors, dith in ladder:
            result = attempt(frames, durations, colors, dith)
            if len(result.data) <= max_bytes:
                if (colors, dith) != ladder[0]:
                    notes.append(f"reduced to {colors} colors{'' if dith else ', no dithering'} to fit")
                return result
        decimated = _decimate(frames, durations)
        if decimated:
            frames, durations = decimated
            notes.append(f"dropped to {len(frames)} frames to fit")
            continue
        if size > 48:
            size = int(size * 0.85)
            frames = [f.convert("RGBa").resize((size, size), Image.Resampling.LANCZOS).convert("RGBA") for f in frames]
            notes.append(f"shrunk to {size}px to fit")
            continue
        notes.append("could not get under the size limit")
        return result
