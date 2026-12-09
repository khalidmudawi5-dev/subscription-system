"""Icon / object library: OpenMoji (CC BY-SA 4.0) re-coloured to the reference palette.

* index():   catalogue of usable icons (flags, faces, people, brands excluded so they
             never compete with the Open Peeps characters)
* search():  meaning-based search (multilingual embeddings: Arabic text -> English tags)
* render():  icon -> RGBA colour image + ink mask (strokes only) for the draw-on animator
"""
import io
import json
import os
import re

import cairosvg
import numpy as np
from PIL import Image

from .config import CACHE, OPENMOJI, ROOT, hex2rgb

KEEP_GROUPS = {"objects", "activities", "food-drink", "animals-nature", "travel-places"}
KEEP_SUB = {("smileys-emotion", "heart"), ("smileys-emotion", "emotion"), ("people-body", "hands"),
            ("people-body", "hand-fingers-closed"), ("people-body", "hand-fingers-open"),
            ("people-body", "hand-single-finger"), ("people-body", "body-parts"),
            ("symbols", "warning"), ("symbols", "arrow"), ("symbols", "religion"), ("symbols", "other-symbol"),
            ("symbols", "av-symbol"), ("symbols", "punctuation"), ("symbols", "math"), ("symbols", "currency"),
            ("extras-openmoji", "technology"), ("extras-openmoji", "objects"), ("extras-openmoji", "healthcare"),
            ("extras-openmoji", "ui-element"), ("extras-openmoji", "interaction"),
            ("extras-openmoji", "climate-environment"), ("extras-openmoji", "gardening"),
            ("extras-openmoji", "food-drink"), ("extras-openmoji", "travel-places")}
DROP_SUB = {("activities", "game"), ("objects", "clothing"), ("travel-places", "place-map")}

# colours an icon may use (all from palette.json - nothing invented)
ICON_COLORS = ["card_white", "blob_beige", "muted_tan", "suit_gray", "suit_gray_shade", "hair_orange",
               "skin", "skin_shade", "greige_clothes", "greige_clothes_light", "brown_clothes",
               "brown_clothes_alt", "blue", "blue_heart", "yellow", "clock_face", "clock_rim", "shoes"]

_INDEX = None
_VECS = None


def index():
    global _INDEX
    if _INDEX is None:
        data = json.load(open(os.path.join(OPENMOJI, "openmoji.json"), encoding="utf-8"))
        out = []
        for e in data:
            if e.get("skintone"):
                continue
            key = (e["group"], e["subgroups"])
            if key in DROP_SUB:
                continue
            if e["group"] not in KEEP_GROUPS and key not in KEEP_SUB:
                continue
            if not os.path.exists(os.path.join(OPENMOJI, "color", "svg", e["hexcode"] + ".svg")):
                continue
            desc = e["annotation"]
            tags = ", ".join(t for t in (e.get("tags", ""), e.get("openmoji_tags", "")) if t)
            out.append({"hex": e["hexcode"], "name": e["annotation"], "text": f"{desc}: {tags}",
                        "group": e["group"]})
        _INDEX = out
    return _INDEX


def concepts():
    return json.load(open(os.path.join(ROOT, "style", "concepts.json"), encoding="utf-8"))["concepts"]


def _vectors():
    global _VECS
    if _VECS is None:
        from .nlp import embed
        os.makedirs(CACHE, exist_ok=True)
        p = os.path.join(CACHE, "openmoji_vecs.npy")
        idx = index()
        if os.path.exists(p) and np.load(p).shape[0] == len(idx):
            _VECS = np.load(p)
        else:
            _VECS = embed([e["text"] for e in idx])
            np.save(p, _VECS)
    return _VECS


def search(vec, k=5, exclude=()):
    """meaning search: curated concepts first (hand-picked icons), whole catalogue as fallback"""
    from .nlp import embed
    res = []
    cons = concepts()
    cv = embed([c["meaning"] for c in cons])
    cs = cv @ vec
    for i in np.argsort(-cs)[:k]:
        res.append({"hex": cons[i]["icon"], "name": cons[i]["id"], "score": float(cs[i]) + 0.04, "src": "concept"})
    vs = _vectors() @ vec
    idx = index()
    for i in np.argsort(-vs)[:k * 2]:
        res.append({"hex": idx[i]["hex"], "name": idx[i]["name"], "score": float(vs[i]), "src": "openmoji"})
    seen, out = set(exclude), []
    for r in sorted(res, key=lambda r: -r["score"]):
        if r["hex"] in seen:
            continue
        seen.add(r["hex"])
        out.append(r)
        if len(out) >= k:
            break
    return out


# ---------------------------------------------------------------- rendering
def _lab(rgb):
    c = np.asarray(rgb, float) / 255.0
    c = np.where(c > 0.04045, ((c + 0.055) / 1.055) ** 2.4, c / 12.92)
    M = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]])
    xyz = c @ M.T / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], -1)


def _snap(hexcol, colors):
    if hexcol.upper() in ("#000", "#000000", "BLACK"):
        return colors["outline"]
    if hexcol.upper() in ("#FFF", "#FFFFFF", "WHITE"):
        return colors["card_white"]
    pal = [colors[k] for k in ICON_COLORS]
    labs = _lab([hex2rgb(p) for p in pal])
    h = hexcol.lstrip("#")
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    l = _lab([hex2rgb(h)])[0]
    # weight hue/chroma a little less than lightness so pale tints stay pale
    d = ((labs - l) * np.array([1.0, 0.7, 0.7])) ** 2
    return pal[int(d.sum(1).argmin())]


def recolor_svg(svg, colors):
    def rep(m):
        return f'{m.group(1)}="{_snap(m.group(2), colors)}"'
    return re.sub(r'(fill|stroke|stop-color)="(#[0-9A-Fa-f]{3,6})"', rep, svg)


def render(hexcode, size_px, colors):
    """returns {"rgba", "ink"} for an icon rendered size_px wide"""
    import hashlib
    key = f"{hexcode}_{size_px}_" + hashlib.md5(json.dumps(colors, sort_keys=True).encode()).hexdigest()[:10]
    cp = os.path.join(CACHE, "icons", key + ".npz")
    if os.path.exists(cp):
        z = np.load(cp)
        return {"rgba": z["rgba"], "ink": z["ink"]}
    svg = open(os.path.join(OPENMOJI, "color", "svg", hexcode + ".svg"), encoding="utf-8").read()
    col = recolor_svg(svg, colors)
    # ink-only version: every fill removed, strokes kept
    ink_svg = re.sub(r'fill="(?!none)[^"]*"', 'fill="none"', col)
    ink_svg = re.sub(r'<(path|rect|circle|ellipse|polygon|polyline|line)((?:(?!fill=)[^>])*?)(/?)>',
                     lambda m: f'<{m.group(1)}{m.group(2)} fill="none"{m.group(3)}>' if 'fill=' not in m.group(0) else m.group(0),
                     ink_svg)
    a = np.asarray(Image.open(io.BytesIO(cairosvg.svg2png(bytestring=col.encode(), output_width=size_px,
                                                           output_height=size_px))).convert("RGBA"))
    b = np.asarray(Image.open(io.BytesIO(cairosvg.svg2png(bytestring=ink_svg.encode(), output_width=size_px,
                                                           output_height=size_px))).convert("RGBA"))
    ink = b[..., 3] > 110
    ys, xs = np.where(a[..., 3] > 0)
    if len(xs) == 0:
        return {"rgba": a, "ink": ink}
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    out = {"rgba": a[y0:y1, x0:x1].copy(), "ink": ink[y0:y1, x0:x1].copy()}
    os.makedirs(os.path.dirname(cp), exist_ok=True)
    np.savez_compressed(cp, **out)
    return out
