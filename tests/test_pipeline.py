import io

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
