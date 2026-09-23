"""Loading images/GIFs into a simple list-of-RGBA-frames representation."""

from __future__ import annotations

import io
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageOps, ImageSequence

try:  # iPhone photos are usually HEIC
    from pillow_heif import register_heif_opener

    register_heif_opener()
except ImportError:  # pragma: no cover
    pass

# Sources bigger than this are downscaled on load; emoji end up at 128px anyway.
MAX_SOURCE_DIM = 1024
MAX_SOURCE_FRAMES = 300
DEFAULT_DELAY = 100


@dataclass
class Animation:
    frames: list[Image.Image]  # all RGBA, all the same size
    durations: list[int]  # milliseconds per frame

    @property
    def animated(self) -> bool:
        return len(self.frames) > 1

    @property
    def size(self) -> tuple[int, int]:
        return self.frames[0].size

    @property
    def total_ms(self) -> int:
        return sum(self.durations)

    def frame_at(self, ms: float) -> Image.Image:
        """The frame showing at time `ms`, looping."""
        if not self.animated:
            return self.frames[0]
        ms %= self.total_ms
        for frame, dur in zip(self.frames, self.durations):
            if ms < dur:
                return frame
            ms -= dur
        return self.frames[-1]


def load(source: str | Path | bytes) -> Animation:
    im = Image.open(io.BytesIO(source) if isinstance(source, bytes) else source)

    frames: list[Image.Image] = []
    durations: list[int] = []
    for i, frame in enumerate(ImageSequence.Iterator(im)):
        if i >= MAX_SOURCE_FRAMES:
            break
        dur = frame.info.get("duration") or DEFAULT_DELAY
        # Browsers (and Slack) treat tiny GIF delays as 100ms.
        durations.append(DEFAULT_DELAY if dur < 20 else int(dur))
        frames.append(frame.convert("RGBA"))

    if len(frames) == 1:
        frames[0] = ImageOps.exif_transpose(frames[0])

    w, h = frames[0].size
    scale = MAX_SOURCE_DIM / max(w, h)
    if scale < 1:
        new_size = (max(1, round(w * scale)), max(1, round(h * scale)))
        frames = [f.resize(new_size, Image.Resampling.LANCZOS) for f in frames]

    return Animation(frames, durations)
