"""Source preparation: crop, background removal, shape masks, face detection."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

from .animation import Animation

Box = tuple[int, int, int, int]  # x, y, w, h in source pixels


@dataclass
class PrepOptions:
    crop: Box | None = None
    cutout: bool = False  # AI background removal (needs the `cutout` extra)
    mask: str = "none"  # none | circle | rounded
    feather: float = 0.0  # mask edge softness, fraction of the crop size
    trim: bool = True  # shrink to the visible pixels so the subject fills the emoji


def crop_frames(anim: Animation, box: Box | None) -> Animation:
    if not box:
        return anim
    x, y, w, h = box
    # Image.crop pads with transparency when the box leaves the image, which is what we want.
    return Animation([f.crop((x, y, x + w, y + h)) for f in anim.frames], anim.durations)


def apply_mask(anim: Animation, shape: str, feather: float) -> Animation:
    if shape == "none" and feather <= 0:
        return anim
    w, h = anim.size
    ss = 4  # supersample for smooth edges
    mask = Image.new("L", (w * ss, h * ss), 0)
    draw = ImageDraw.Draw(mask)
    if shape == "circle":
        draw.ellipse((0, 0, w * ss - 1, h * ss - 1), fill=255)
    elif shape == "rounded":
        draw.rounded_rectangle((0, 0, w * ss - 1, h * ss - 1), radius=min(w, h) * ss // 4, fill=255)
    else:
        draw.rectangle((0, 0, w * ss - 1, h * ss - 1), fill=255)
    mask = mask.resize((w, h), Image.Resampling.LANCZOS)
    if feather > 0:
        radius = feather * min(w, h)
        # Shrink before blurring so the feather fades to zero at the edge instead of past it.
        inset = Image.new("L", (w, h), 0)
        pad = int(radius)
        inner = mask.resize((max(1, w - 2 * pad), max(1, h - 2 * pad)), Image.Resampling.LANCZOS)
        inset.paste(inner, (pad, pad))
        mask = inset.filter(ImageFilter.GaussianBlur(radius / 2))

    out = []
    for f in anim.frames:
        f = f.copy()
        f.putalpha(ImageChops.multiply(f.getchannel("A"), mask))
        out.append(f)
    return Animation(out, anim.durations)


def trim(anim: Animation, threshold: int = 16) -> Animation:
    """Crop to the union bounding box of visible pixels across all frames."""
    boxes = [f.getchannel("A").point(lambda a: 255 if a > threshold else 0).getbbox() for f in anim.frames]
    boxes = [b for b in boxes if b]
    if not boxes:
        return anim
    box = (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))
    if box == (0, 0, *anim.size):
        return anim
    return Animation([f.crop(box) for f in anim.frames], anim.durations)


# --- background removal -------------------------------------------------------

CUTOUT_MODEL = "isnet-general-use"


def cutout_available() -> bool:
    try:
        import rembg  # noqa: F401
    except ImportError:
        return False
    return True


@lru_cache(maxsize=1)
def _rembg_session():
    from rembg import new_session

    return new_session(CUTOUT_MODEL)


def cutout(anim: Animation) -> Animation:
    from rembg import remove

    session = _rembg_session()
    out = []
    for f in anim.frames:
        cut = remove(f, session=session)
        # Keep any transparency the source already had.
        cut.putalpha(ImageChops.multiply(cut.getchannel("A"), f.getchannel("A")))
        out.append(cut)
    return Animation(out, anim.durations)


def prepare(anim: Animation, opts: PrepOptions, cutout_fn=cutout) -> Animation:
    anim = crop_frames(anim, opts.crop)
    if opts.cutout:
        anim = cutout_fn(anim)
    anim = apply_mask(anim, opts.mask, opts.feather)
    if opts.trim:
        anim = trim(anim)
    return anim


# --- face detection -----------------------------------------------------------


def face_available() -> bool:
    try:
        import cv2  # noqa: F401
    except ImportError:
        return False
    return True


def detect_head(img: Image.Image) -> Box | None:
    """Find the largest face and return a square box around the whole head (hair and chin included)."""
    import cv2

    gray = np.array(img.convert("L"))
    cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    min_side = max(24, min(gray.shape) // 12)
    faces = cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5, minSize=(min_side, min_side))
    if len(faces) == 0:
        return None
    fx, fy, fw, fh = max(faces, key=lambda f: f[2] * f[3])
    # The Haar box covers roughly brows-to-mouth; grow it and nudge it up to include hair.
    side = int(max(fw, fh) * 1.7)
    cx = fx + fw / 2
    cy = fy + fh / 2 - fh * 0.12
    x = int(round(cx - side / 2))
    y = int(round(cy - side / 2))
    return x, y, side, side
