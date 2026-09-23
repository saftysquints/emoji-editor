"""Named recipes: an effect stack plus sensible timing."""

PRESETS: dict[str, dict] = {
    "party-parrot": {
        "label": "Party Parrot",
        "frames": 10,
        "delay": 40,
        "scale": 0.8,
        "effects": [
            ("rainbow_tint", {"strength": 0.8}),
            ("orbit", {"radius": 0.08, "tilt": 12}),
        ],
    },
    "fast-parrot": {
        "label": "Fast Parrot",
        "frames": 10,
        "delay": 20,
        "scale": 0.8,
        "effects": [
            ("rainbow_tint", {"strength": 0.8}),
            ("orbit", {"radius": 0.08, "tilt": 12}),
        ],
    },
    "disco": {
        "label": "Disco",
        "frames": 16,
        "delay": 50,
        "scale": 0.78,
        "effects": [
            ("rainbow_tint", {"strength": 0.55, "cycles": 2}),
            ("wobble", {"angle": 10, "cycles": 2}),
            ("confetti", {"count": 20, "layer": "behind"}),
        ],
    },
    "intensifies": {
        "label": "Intensifies",
        "frames": 8,
        "delay": 30,
        "scale": 0.85,
        "effects": [("shake", {"amount": 0.05, "rotation": 3})],
    },
    "spin": {
        "label": "Spin",
        "frames": 16,
        "delay": 40,
        "scale": 0.8,
        "effects": [("spin", {})],
    },
    "jam": {
        "label": "Jam (head nod)",
        "frames": 12,
        "delay": 50,
        "scale": 0.85,
        "effects": [("wobble", {"angle": 12, "pivot": "bottom", "cycles": 2})],
    },
    "bounce": {
        "label": "Bounce",
        "frames": 14,
        "delay": 40,
        "scale": 0.75,
        "effects": [("bounce", {})],
    },
    "rainbow": {
        "label": "Rainbow",
        "frames": 12,
        "delay": 60,
        "scale": 0.9,
        "effects": [("hue_shift", {})],
    },
    "coin": {
        "label": "Coin flip",
        "frames": 16,
        "delay": 40,
        "scale": 0.9,
        "effects": [("flip", {})],
    },
    "flag": {
        "label": "Waving flag",
        "frames": 12,
        "delay": 50,
        "scale": 0.85,
        "effects": [("wave", {})],
    },
    "blink": {
        "label": "Blink",
        "frames": 10,
        "delay": 60,
        "scale": 0.9,
        "effects": [("fade", {})],
    },
    "none": {
        "label": "Blank (no effects)",
        "frames": None,
        "delay": 50,
        "scale": 1.0,
        "effects": [],
    },
}
