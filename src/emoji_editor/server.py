"""Local web UI: Flask API around the render pipeline plus a static single-page editor."""

from __future__ import annotations

import io
import threading
import uuid
from collections import OrderedDict
from pathlib import Path

from flask import Flask, abort, jsonify, request, send_file
from PIL import UnidentifiedImageError

from . import animation, prep
from .effects import EFFECTS
from .export import SLACK_MAX_BYTES, encode_for_slack
from .presets import PRESETS
from .render import RenderOptions, render

STATIC = Path(__file__).parent / "static"
MAX_SOURCES = 30

app = Flask(__name__, static_folder=str(STATIC), static_url_path="/static")
app.config["MAX_CONTENT_LENGTH"] = 40 * 1024 * 1024
app.json.sort_keys = False  # keep presets in their curated order

_sources: OrderedDict[str, dict] = OrderedDict()
_cutouts: OrderedDict[tuple, animation.Animation] = OrderedDict()
_lock = threading.Lock()
_cutout_lock = threading.Lock()  # the ONNX session is not safe to share across threads


def _remember(cache: OrderedDict, key, value, limit: int):
    with _lock:
        cache[key] = value
        cache.move_to_end(key)
        while len(cache) > limit:
            cache.popitem(last=False)


def _source(source_id: str) -> dict:
    with _lock:
        src = _sources.get(source_id)
        if src is not None:
            _sources.move_to_end(source_id)
    if src is None:
        abort(404, "Source expired; please upload it again.")
    return src


def _cached_cutout(source_id: str, crop: prep.Box | None, anim: animation.Animation) -> animation.Animation:
    key = (source_id, crop)
    with _lock:
        hit = _cutouts.get(key)
    if hit is None:
        with _cutout_lock:
            hit = prep.cutout(anim)
        _remember(_cutouts, key, hit, 20)
    return hit


@app.get("/")
def index():
    return send_file(STATIC / "index.html")


@app.get("/api/config")
def config():
    return jsonify(
        effects=[e.schema() for e in EFFECTS.values()],
        presets={k: {**v, "effects": [{"name": n, "params": p} for n, p in v["effects"]]} for k, v in PRESETS.items()},
        cutout=prep.cutout_available(),
        face=prep.face_available(),
        max_bytes=SLACK_MAX_BYTES,
    )


@app.post("/api/upload")
def upload():
    file = request.files.get("file")
    if not file:
        abort(400, "No file uploaded.")
    try:
        anim = animation.load(file.read())
    except (UnidentifiedImageError, OSError):
        abort(400, f"Couldn't read {file.filename or 'that file'} as an image. Try a PNG, JPEG, GIF, WebP or HEIC.")

    source_id = uuid.uuid4().hex[:12]
    preview = io.BytesIO()
    anim.frames[0].save(preview, "PNG")
    _remember(_sources, source_id, {"anim": anim, "preview": preview.getvalue()}, MAX_SOURCES)

    head = None
    if request.args.get("kind") != "overlay" and prep.face_available():
        head = prep.detect_head(anim.frames[0])
    w, h = anim.size
    return jsonify(
        id=source_id,
        name=Path(file.filename or "emoji").stem,
        width=w,
        height=h,
        frames=len(anim.frames),
        animated=anim.animated,
        duration=anim.total_ms,
        head=head,
    )


@app.get("/api/source/<source_id>.png")
def source_preview(source_id: str):
    return send_file(io.BytesIO(_source(source_id)["preview"]), mimetype="image/png")


@app.delete("/api/source/<source_id>")
def forget_source(source_id: str):
    with _lock:
        _sources.pop(source_id, None)
        for key in [k for k in _cutouts if k[0] == source_id]:
            del _cutouts[key]
    return "", 204


def _parse_crop(value, size) -> prep.Box | None:
    if not value:
        return None
    x, y, w, h = (int(round(float(v))) for v in value)
    if w < 2 or h < 2:
        return None
    if (x, y, w, h) == (0, 0, *size):
        return None
    return x, y, w, h


@app.post("/api/render")
def render_gif():
    body = request.get_json(force=True)
    source_id = body.get("id")
    anim = _source(source_id)["anim"]
    p, r, o = body.get("prep", {}), body.get("render", {}), body.get("output", {})

    crop = _parse_crop(p.get("crop"), anim.size)
    opts = prep.PrepOptions(
        crop=crop,
        cutout=bool(p.get("cutout")) and prep.cutout_available(),
        mask=p.get("mask", "none") if p.get("mask") in ("none", "circle", "rounded") else "none",
        feather=max(0.0, min(0.5, float(p.get("feather", 0)))),
        trim=bool(p.get("trim", True)),
    )

    overlays: dict[tuple[str, bool], animation.Animation] = {}

    def overlay_asset(ref: str, cutout: bool) -> animation.Animation:
        key = (ref, cutout and prep.cutout_available())
        if key not in overlays:
            with _lock:
                src = _sources.get(ref)
            if src is None:
                raise ValueError("An overlay image has expired; please choose it again.")
            overlays[key] = prep.prepare(
                src["anim"], prep.PrepOptions(cutout=key[1]), cutout_fn=lambda a: _cached_cutout(ref, None, a)
            )
        return overlays[key]

    try:
        prepared = prep.prepare(anim, opts, cutout_fn=lambda a: _cached_cutout(source_id, crop, a))
        frames_opt = r.get("frames")
        ropts = RenderOptions(
            size=max(16, min(512, int(r.get("size", 128)))),
            frames=None if frames_opt in (None, "", "auto") else max(1, min(120, int(frames_opt))),
            delay=max(20, min(2000, int(r.get("delay", 50)))),
            scale=max(0.1, min(2.0, float(r.get("scale", 0.9)))),
            effects=[(e["name"], e.get("params", {})) for e in r.get("effects", []) if e.get("enabled", True)],
            assets=overlay_asset,
        )
        frames, durations = render(prepared, ropts)
    except ValueError as exc:
        abort(400, str(exc))

    max_kb = o.get("max_kb")
    result = encode_for_slack(
        frames,
        durations,
        background=o.get("background") or None,
        max_bytes=int(float(max_kb) * 1024) if max_kb else SLACK_MAX_BYTES,
        dither=bool(o.get("dither", True)),
    )
    resp = send_file(io.BytesIO(result.data), mimetype="image/gif")
    resp.headers.update(
        {
            "X-Emoji-Bytes": str(len(result.data)),
            "X-Emoji-Frames": str(result.frames),
            "X-Emoji-Size": str(result.size),
            "X-Emoji-Colors": str(result.colors),
            "X-Emoji-Duration": str(sum(durations)),
            "X-Emoji-Notes": "; ".join(result.notes),
            "Cache-Control": "no-store",
        }
    )
    return resp


@app.errorhandler(400)
@app.errorhandler(404)
def json_error(err):
    return jsonify(error=getattr(err, "description", str(err))), err.code


def serve(host: str = "127.0.0.1", port: int = 8765, open_browser: bool = True):
    url = f"http://{host}:{port}/"
    if open_browser:
        import webbrowser

        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    print(f"Emoji editor running at {url}  (Ctrl+C to stop)")
    app.run(host=host, port=port, threaded=True)
