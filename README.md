# 🦜 Emoji Editor

Make animated GIF emoji for Slack from photos and GIFs, e.g. turn a coworker's face into a party parrot.

## Setup

```sh
uv sync --all-extras   # core + face detection + AI background removal
uv run emoji-editor    # opens the editor at http://127.0.0.1:8765
```

The extras are optional: `face` (OpenCV, auto-crops to a face) and `cutout` (rembg, removes the
background; its first use downloads a ~180 MB model to `~/.rembg`). With plain `uv sync` those
controls are just disabled.

## Web editor

1. **Source**: drop, paste, or browse for an image or GIF (HEIC works too). Faces are auto-detected
   and cropped. Drag to adjust the crop, tick *Remove background*, and pick a shape.
2. **Effects**: start from a preset (Party Parrot, Intensifies, Disco, Jam, …), then tweak, reorder,
   toggle, or stack more effects. Timing and subject size are under *Timing & framing*.
   **Overlays:** pick *🖼 Overlay image or GIF…* under *Add effect* (or drop a file on the preview)
   to layer hats, sunglasses, sparkles or other GIFs over or behind the subject. Drag on the preview
   to move the overlay and scroll to resize it. Effects run top to bottom, so an overlay placed
   above a motion effect (like *Party bob*) moves with the subject, and one placed below stays put.
3. **Preview & export**: live preview plus Slack mock-ups at real sizes (inline, reaction, jumbo) on
   dark and light themes. Download the GIF and upload it via Slack's *Add Emoji*.

Output is 128×128 and is automatically fit under Slack's 128 KB limit, first by reducing colors,
then frames, then size. The stats line tells you what was changed.

## Command line

```sh
uv run emoji-editor make face.jpg --face --cutout -p party-parrot -o party-me.gif
uv run emoji-editor make cat.gif -e spin:cycles=2 -e caption:text=WHEE
uv run emoji-editor make face.jpg --face -p party-parrot -e overlay:image=hat.png,y=0.15,scale=0.5
uv run emoji-editor list   # every preset, effect, and parameter
```

## Effects

rainbow tint · hue shift · blink/fade · party bob · spin · intensify/shake · bounce · pulse · zoom ·
rock/wobble · coin flip · slide · wave · mirror · outline · background · confetti · caption ·
overlay image/GIF

Each effect is a function of `t` (0→1 over the loop) in `src/emoji_editor/effects.py`. To add one,
write a function with the `@effect(...)` decorator. The web UI builds its controls from the
declared `Param`s automatically.

## Layout

```
src/emoji_editor/
  animation.py  load images/GIFs → RGBA frames + durations
  prep.py       crop, background removal, masks, face detection
  effects.py    effect registry
  render.py     timeline + effect stack → frames
  export.py     GIF encoding with transparency and Slack size fitting
  presets.py    named recipes
  server.py     Flask API;  static/ = the single-page UI
  cli.py        `emoji-editor serve | make | list`
```

Tests: `uv run pytest`

## Deployment

A push to `main`, normally a merged pull request, runs the tests and publishes `ghcr.io/saftysquints/emoji-editor:latest` through `.github/workflows/image.yml`. The image (`deploy/`) serves the web editor on port 8080 with the background-removal model included. A pull request builds the image without publishing it.
