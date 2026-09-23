import io

import numpy as np
import pytest
from PIL import Image, ImageDraw

from emoji_editor import animation, prep
from emoji_editor.effects import EFFECTS
from emoji_editor.export import SLACK_MAX_BYTES, encode_for_slack
from emoji_editor.presets import PRESETS
from emoji_editor.render import RenderOptions, render


@pytest.fixture
def blob():
    im = Image.new("RGBA", (200, 160), (0, 0, 0, 0))
    ImageDraw.Draw(im).ellipse((40, 20, 160, 140), fill=(220, 120, 60, 255))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return animation.load(buf.getvalue())


@pytest.mark.parametrize("name", list(EFFECTS))
def test_every_effect_renders(blob, name):
    frames, durations = render(blob, RenderOptions(size=64, frames=4, effects=[(name, {})]))
    assert len(frames) == 4 and all(f.size == (64, 64) and f.mode == "RGBA" for f in frames)


@pytest.mark.parametrize("key", list(PRESETS))
def test_presets_fit_slack(blob, key):
    p = PRESETS[key]
    frames, durations = render(blob, RenderOptions(frames=p["frames"], delay=p["delay"], scale=p["scale"], effects=p["effects"]))
    result = encode_for_slack(frames, durations)
    assert len(result.data) <= SLACK_MAX_BYTES


def test_gif_roundtrip_keeps_transparency_and_timing(blob):
    frames, durations = render(blob, RenderOptions(frames=6, delay=40, effects=[("spin", {})]))
    data = encode_for_slack(frames, durations).data
    again = animation.load(data)
    assert len(again.frames) == 6
    assert again.durations == [40] * 6
    assert again.frames[2].getpixel((0, 0))[3] == 0  # corner stays transparent


def test_animated_source_follows_its_own_timing(blob):
    frames, durations = render(blob, RenderOptions(frames=5, delay=70, effects=[("spin", {})]))
    gif = animation.load(encode_for_slack(frames, durations).data)
    out, durs = render(gif, RenderOptions(frames=None))
    assert len(out) == 5 and durs == [70] * 5


def test_trim_and_mask(blob):
    trimmed = prep.prepare(blob, prep.PrepOptions(mask="circle"))
    assert all(abs(d - 120) <= 2 for d in trimmed.size)  # tight around the ellipse
    assert trimmed.frames[0].getpixel((0, 0))[3] == 0


def _solid(color, size=(40, 40), frames=1):
    return animation.Animation([Image.new("RGBA", size, color) for _ in range(frames)], [100] * frames)


def test_overlay_front_behind_and_position(blob):
    red = _solid((255, 0, 0, 255))
    assets = lambda ref, cutout: red  # noqa: E731
    front = {"image": "r", "x": 0.5, "y": 0.5, "scale": 0.2}
    frames, _ = render(blob, RenderOptions(size=64, frames=2, effects=[("overlay", front)], assets=assets))
    assert frames[0].getpixel((32, 32))[:3] == (255, 0, 0)  # covers the subject
    frames, _ = render(blob, RenderOptions(size=64, frames=2, effects=[("overlay", {**front, "layer": "behind"})], assets=assets))
    assert frames[0].getpixel((32, 32))[:3] != (255, 0, 0)  # hidden behind the subject
    corner = {"image": "r", "x": 0.1, "y": 0.1, "scale": 0.1}
    frames, _ = render(blob, RenderOptions(size=64, frames=2, effects=[("overlay", corner)], assets=assets))
    assert frames[0].getpixel((6, 6))[:3] == (255, 0, 0)


def test_animated_overlay_timing(blob):
    anim = animation.Animation([Image.new("RGBA", (10, 10), c) for c in [(255, 0, 0, 255), (0, 0, 255, 255)]], [100, 100])
    effect = ("overlay", {"image": "a", "scale": 0.3})
    frames, _ = render(blob, RenderOptions(size=64, frames=4, delay=100, effects=[effect], assets=lambda r, c: anim))
    colors = [f.getpixel((32, 32))[:3] for f in frames]
    assert colors == [(255, 0, 0), (0, 0, 255), (255, 0, 0), (0, 0, 255)]  # own speed: 100ms per overlay frame
    fit = ("overlay", {"image": "a", "scale": 0.3, "timing": "fit to loop"})
    frames, _ = render(blob, RenderOptions(size=64, frames=4, delay=100, effects=[fit], assets=lambda r, c: anim))
    assert [f.getpixel((32, 32))[:3] for f in frames] == [(255, 0, 0), (255, 0, 0), (0, 0, 255), (0, 0, 255)]


def test_zoom_starts_small_and_ends_filling_the_frame():
    full = animation.Animation([Image.new("RGBA", (100, 100), (200, 150, 100, 255))], [100])
    opts = RenderOptions(size=64, frames=10, scale=1.0, effects=[("zoom", {"start": 0.1, "end": 1.3, "wait": 0})])
    frames, _ = render(full, opts)
    visible = [float((np.asarray(f.getchannel("A")) > 128).mean()) for f in frames]
    assert visible[0] < 0.05  # zoomed way out
    assert visible[-1] == 1.0  # zoomed in past the edges
    assert visible == sorted(visible)  # never zooms back out in "jump back" mode
    back = RenderOptions(size=64, frames=10, scale=1.0, effects=[("zoom", {"finish": "zoom back out", "wait": 0})])
    frames, _ = render(full, back)
    assert (np.asarray(frames[-1].getchannel("A")) > 128).mean() < 0.2  # heading back out
