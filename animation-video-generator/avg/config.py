"""Shared paths and style loading (style files come from phase 1)."""
import json
import os

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
CACHE = os.environ.get("AVG_CACHE", os.path.join(ROOT, "cache"))
MODELS = os.environ.get("AVG_MODELS", "/home/user/models")
STYLES_DIR = os.path.join(ROOT, "style")
FONT_AR = os.path.join(ROOT, "assets", "fonts", "Cairo-Bold-ArabicLatin.ttf")
OPENMOJI = os.path.join(ROOT, "vendor", "openmoji")


def hex2rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def load_style(name="reference"):
    """A 'visual identity' = palette.json + motion.json (+ cast.json) in style/ (or style/<name>/)."""
    d = STYLES_DIR if name == "reference" else os.path.join(STYLES_DIR, name)
    pal = json.load(open(os.path.join(d, "palette.json"), encoding="utf-8"))
    mot = json.load(open(os.path.join(d, "motion.json"), encoding="utf-8"))
    cast = json.load(open(os.path.join(STYLES_DIR, "cast.json"), encoding="utf-8"))
    flat = {}
    for g in ("base", "ink", "character", "accent"):
        for k, v in pal[g].items():
            flat[k] = v["hex"]
            for sub in ("shade", "alt", "light"):
                if sub in v:
                    flat[f"{k}_{sub}"] = v[sub]
    return {"name": name, "palette": pal, "colors": flat, "motion": mot, "cast": cast}


def list_styles():
    out = ["reference"]
    for n in sorted(os.listdir(STYLES_DIR)):
        if os.path.isdir(os.path.join(STYLES_DIR, n)) and os.path.exists(os.path.join(STYLES_DIR, n, "palette.json")):
            out.append(n)
    return out
