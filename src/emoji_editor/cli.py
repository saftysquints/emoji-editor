"""Command line: `emoji-editor serve` for the web UI, `emoji-editor make` for scripted renders."""

from __future__ import annotations

import argparse
import sys
from functools import lru_cache
from pathlib import Path

from . import animation, prep
from .effects import EFFECTS
from .export import encode_for_slack
from .presets import PRESETS
from .render import RenderOptions, render


def parse_effect(spec: str) -> tuple[str, dict]:
    """`orbit:radius=0.1,tilt=20` -> ("orbit", {"radius": "0.1", "tilt": "20"})"""
    name, _, rest = spec.partition(":")
    params = {}
    for pair in filter(None, rest.split(",")):
        key, _, value = pair.partition("=")
        params[key.strip()] = value.strip()
    return name.strip(), params


def parse_box(text: str) -> prep.Box:
    parts = [int(v) for v in text.split(",")]
    if len(parts) != 4:
        raise argparse.ArgumentTypeError("crop must be x,y,w,h")
    return tuple(parts)  # type: ignore[return-value]


@lru_cache(maxsize=None)
def load_overlay(path: str, cutout: bool) -> animation.Animation:
    """Overlay images are referenced by file path on the command line."""
    try:
        anim = animation.load(path)
    except (OSError, ValueError) as exc:
        raise ValueError(f"couldn't load overlay image {path!r}: {exc}") from exc
    return prep.prepare(anim, prep.PrepOptions(cutout=cutout))


def cmd_make(args) -> int:
    anim = animation.load(args.input)
    crop = args.crop
    if args.face:
        crop = prep.detect_head(anim.frames[0])
        if crop is None:
            print("warning: no face found; using the whole image", file=sys.stderr)
    prepared = prep.prepare(anim, prep.PrepOptions(crop=crop, cutout=args.cutout, mask=args.mask, feather=args.feather))

    preset = PRESETS[args.preset] if args.preset else {"frames": None, "delay": 50, "scale": 0.9, "effects": []}
    effects = list(preset["effects"]) + [parse_effect(s) for s in args.effect]
    opts = RenderOptions(
        size=args.size,
        frames=args.frames if args.frames is not None else preset["frames"],
        delay=args.delay if args.delay is not None else preset["delay"],
        scale=args.scale if args.scale is not None else preset["scale"],
        effects=effects,
        assets=load_overlay,
    )
    try:
        frames, durations = render(prepared, opts)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    result = encode_for_slack(frames, durations, background=args.background, max_bytes=int(args.max_kb * 1024))

    out = Path(args.output or Path(args.input).with_suffix("").name + f"-{args.preset or 'emoji'}.gif")
    out.write_bytes(result.data)
    print(f"wrote {out}  {len(result.data) / 1024:.1f} KB, {result.frames} frames, {result.size}px, {result.colors} colors")
    for note in result.notes:
        print(f"  note: {note}")
    return 0


def cmd_list(args) -> int:
    print("Presets:")
    for key, p in PRESETS.items():
        stack = " + ".join(n for n, _ in p["effects"]) or "-"
        print(f"  {key:14} {p['label']:20} {stack}")
    print("\nEffects (use --effect name:param=value,...):")
    for eff in EFFECTS.values():
        print(f"  {eff.name:13} {eff.description}")
        for p in eff.params:
            rng = f" [{p.min:g}..{p.max:g}]" if p.min is not None else ""
            choices = f" {{{'|'.join(p.choices)}}}" if p.choices else ""
            print(f"      {p.name}={p.default}{rng}{choices}  {p.label}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="emoji-editor", description="Make animated GIF emoji for Slack.")
    sub = parser.add_subparsers(dest="command")

    s = sub.add_parser("serve", help="open the web editor (default)")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--no-browser", action="store_true")

    m = sub.add_parser("make", help="render an emoji from the command line")
    m.add_argument("input", help="image or GIF")
    m.add_argument("-o", "--output")
    m.add_argument("-p", "--preset", choices=list(PRESETS), help="starting recipe, e.g. party-parrot")
    m.add_argument(
        "-e",
        "--effect",
        action="append",
        default=[],
        metavar="NAME:K=V,...",
        help="add an effect (repeatable), e.g. overlay:image=hat.png,y=0.15,scale=0.6",
    )
    m.add_argument("--face", action="store_true", help="auto-crop to the largest face")
    m.add_argument("--crop", type=parse_box, metavar="X,Y,W,H")
    m.add_argument("--cutout", action="store_true", help="remove the background (needs the `cutout` extra)")
    m.add_argument("--mask", choices=["none", "circle", "rounded"], default="none")
    m.add_argument("--feather", type=float, default=0.0)
    m.add_argument("--size", type=int, default=128)
    m.add_argument("--frames", type=int)
    m.add_argument("--delay", type=int, help="ms per frame")
    m.add_argument("--scale", type=float, help="subject size relative to canvas")
    m.add_argument("--background", help="flatten onto this color instead of transparency, e.g. '#ffffff'")
    m.add_argument("--max-kb", type=float, default=128)

    sub.add_parser("list", help="list presets and effects")

    args = parser.parse_args(argv)
    if args.command == "make":
        return cmd_make(args)
    if args.command == "list":
        return cmd_list(args)
    from .server import serve

    if args.command == "serve":
        serve(args.host, args.port, not args.no_browser)
    else:
        serve()
    return 0


if __name__ == "__main__":
    sys.exit(main())
