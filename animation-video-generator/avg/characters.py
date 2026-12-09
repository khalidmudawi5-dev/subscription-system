"""Characters: Open Peeps (CC0 artwork by Pablo Stanley, rendered through react-peeps)
re-coloured with the reference palette.

Pipeline
  1. node tools/peeps/render_peep.js -> raw SVG (black ink / white fill)
  2. every layer gets a KEY colour (body fill, skin, hair ink, beard ink ...)
  3. cairosvg renders the keyed SVG, pixels are classified back to their layer
  4. thick ink blobs inside hair / beard / clothing become flat colour with an
     ink rim (the reference look: flat fill + near-black outline)
  5. body fill regions are split into skin / shirt / top using per-pose seed
     points (style/poses.json) so hands and neck get skin colour
Result: RGBA colour image + ink mask (used by the draw-on animator).
"""
from __future__ import annotations

import functools
import hashlib
import io
import json
import os
import re
import subprocess
import xml.etree.ElementTree as ET

import cairosvg
import numpy as np
from PIL import Image
from scipy import ndimage as ndi

from .config import ROOT, CACHE, hex2rgb

PEEPS_DIR = os.path.join(ROOT, "tools", "peeps")
POSES = json.load(open(os.path.join(ROOT, "style", "poses.json"), encoding="utf-8"))

KEYS = {  # unique key colours used only for classification
    "body_fill": "#FF0000", "body_ink": "#000000", "skin": "#00FF00", "hair": "#0000FF",
    "face_ink": "#000001", "face_fill": "#FFFFFF", "beard": "#FFFF00", "acc_ink": "#000002",
}


def _render_svgs(specs: list[dict]) -> list[str]:
    inp = "\n".join(json.dumps(s) for s in specs) + "\n"
    out = subprocess.run(["node", "render_peep.js"], input=inp, capture_output=True, text=True,
                         cwd=PEEPS_DIR, check=True).stdout
    return [l for l in out.split("\n") if l.strip()]


def _key_svg(svg: str, view_box: str) -> str:
    ET.register_namespace("", "http://www.w3.org/2000/svg")
    root = ET.fromstring(svg)
    root.set("viewBox", view_box)
    root.set("xmlns", "http://www.w3.org/2000/svg")
    outer = list(root)[0]
    groups = list(outer)
    body, headwrap = groups[0], groups[1]
    parts = list(headwrap)          # head(hair), face, facialHair, accessory

    def paint(g, white, black):
        for p in g.iter():
            if p.tag.endswith("path") or p.tag.endswith("circle") or p.tag.endswith("ellipse"):
                f = (p.get("fill") or "").upper()
                if f in ("#FFFFFF", "WHITE"):
                    p.set("fill", white)
                elif f in ("#000000", "BLACK", ""):
                    p.set("fill", black)
                else:       # coloured paths (e.g. Doc outfits) -> treat as fill
                    p.set("fill", white)
    paint(body, KEYS["body_fill"], KEYS["body_ink"])
    if len(parts) > 0: paint(parts[0], KEYS["skin"], KEYS["hair"])
    if len(parts) > 1: paint(parts[1], KEYS["face_fill"], KEYS["face_ink"])
    if len(parts) > 2: paint(parts[2], KEYS["face_fill"], KEYS["beard"])
    if len(parts) > 3: paint(parts[3], KEYS["face_fill"], KEYS["acc_ink"])
    return ET.tostring(root, encoding="unicode")


def _classify(rgba: np.ndarray) -> np.ndarray:
    """label map: 0 = empty, i+1 = index into KEY_ORDER"""
    order = list(KEYS)
    cols = np.array([hex2rgb(KEYS[k]) for k in order], float)
    rgb = rgba[..., :3].astype(float)
    d = ((rgb[..., None, :] - cols[None, None]) ** 2).sum(-1)
    lab = d.argmin(-1) + 1
    lab[rgba[..., 3] < 40] = 0
    # the three near-black inks are indistinguishable after AA -> merge to body_ink
    for k in ("face_ink", "acc_ink"):
        lab[lab == order.index(k) + 1] = order.index("body_ink") + 1
    return lab


def _disk(r):
    r = max(1, int(round(r)))
    y, x = np.ogrid[-r:r + 1, -r:r + 1]
    return x * x + y * y <= r * r


def _thick_split(mask: np.ndarray, lw: float, k: float = 1.15, solid: bool = False):
    """split an ink mask into (thick blob interior, thin line) parts.
    solid=True: fill the whole silhouette (closing holes between strands) and keep
    only an outer ink rim - used for hair/beard so they read as flat colour."""
    if not mask.any():
        return np.zeros_like(mask), mask
    if solid:
        filled = ndi.binary_closing(mask, _disk(lw * 1.2))
        filled = ndi.binary_fill_holes(filled)
        interior = ndi.binary_erosion(filled, _disk(lw * 0.9))
        return interior, (mask | filled) & ~interior
    dt = ndi.distance_transform_edt(mask)
    core = dt > lw * k
    thick = ndi.binary_dilation(core, _disk(lw * k)) & mask
    interior = ndi.binary_erosion(thick, _disk(lw * 0.9))
    return interior, mask & ~interior


def build_character(spec: dict, colors: dict, unit_px: float = 0.3) -> dict:
    """spec: {body, face, hair, facialHair, accessory}
    colors: {skin, hair, beard, top, shirt, bottom, ink}
    returns {"rgba": HxWx4 uint8, "ink": HxW bool, "anchor": (x_frac, y_frac)}"""
    key = hashlib.md5(json.dumps([spec, colors, unit_px, 3], sort_keys=True).encode()).hexdigest()[:16]
    cpath = os.path.join(CACHE, "characters", key + ".npz")
    if os.path.exists(cpath):
        z = np.load(cpath)
        return {"rgba": z["rgba"], "ink": z["ink"]}

    pose = POSES.get(spec["body"], {})
    vb = pose.get("view_box", "-200 -100 1250 2800")
    svg = _render_svgs([spec])[0]
    ksvg = _key_svg(svg, vb)
    vbx, vby, vbw, vbh = [float(v) for v in vb.split()]
    sc = unit_px            # pixels per SVG unit -> same scale for every pose
    png = cairosvg.svg2png(bytestring=ksvg.encode(), output_width=int(vbw * sc), output_height=int(vbh * sc))
    rgba = np.asarray(Image.open(io.BytesIO(png)).convert("RGBA"))
    lab = _classify(rgba)
    order = list(KEYS)
    L = lambda k: lab == order.index(k) + 1

    body_ink = L("body_ink")
    # line width estimate from body ink
    dt = ndi.distance_transform_edt(body_ink)
    lw = float(np.percentile(dt[dt > 0], 75)) if (dt > 0).any() else 3.0
    lw = max(1.5, min(lw, 8.0))

    H, W = lab.shape
    out = np.zeros((H, W, 4), np.uint8)
    ink_rgb = hex2rgb(colors.get("ink", "#1E2828"))

    def put(mask, col):
        out[mask, :3] = hex2rgb(col)
        out[mask, 3] = 255

    # body fill regions -> skin / shirt / top via seeds
    bf = L("body_fill")
    comp, n = ndi.label(bf)
    assign = {}
    for role, pts in pose.get("seeds", {}).items():
        for (sx, sy) in pts:
            px, py = int((sx - vbx) * sc), int((sy - vby) * sc)
            if 0 <= px < W and 0 <= py < H:
                # nearest component pixel within 6px
                win = comp[max(0, py - 6):py + 7, max(0, px - 6):px + 7]
                ids = win[win > 0]
                if ids.size:
                    assign[int(np.bincount(ids).argmax())] = role
    role_map = np.full(n + 1, "top", object)
    # components touching the render border are background artefacts -> drop
    border = set(np.unique(np.concatenate([comp[0], comp[-1], comp[:, 0], comp[:, -1]]))) - {0}
    for cid in border:
        role_map[cid] = "none"
    for cid, role in assign.items():
        role_map[cid] = role
    lab[bf & (role_map[comp] == "none")] = 0
    for role in ("top", "shirt", "skin", "bottom", "shoes"):
        m = bf & (role_map[comp] == role)
        if m.any():
            put(m, colors.get(role, colors["top"]))

    put(L("skin"), colors["skin"])
    put(L("face_fill"), "#FDFDFC")

    # ink layers with thick interiors recoloured
    hair_in, hair_line = _thick_split(L("hair"), lw)
    beard_in, beard_line = _thick_split(L("beard"), lw, solid=True)
    body_in, body_line = _thick_split(body_ink, lw)
    put(hair_in, colors["hair"])
    put(beard_in, colors.get("beard", colors["hair"]))
    put(body_in, colors.get("bottom", colors["top"]))
    ink = hair_line | beard_line | body_line
    out[ink, :3] = ink_rgb
    out[ink, 3] = 255
    # keep anti-aliasing on the silhouette edge
    edge_alpha = rgba[..., 3]
    out[..., 3] = np.where(lab > 0, np.maximum(out[..., 3], 0), 0)
    out[..., 3] = np.minimum(out[..., 3], edge_alpha)

    # crop to content
    ys, xs = np.where(out[..., 3] > 0)
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    out, ink = out[y0:y1, x0:x1].copy(), ink[y0:y1, x0:x1].copy()
    os.makedirs(os.path.dirname(cpath), exist_ok=True)
    np.savez_compressed(cpath, rgba=out, ink=ink)
    return {"rgba": out, "ink": ink}


def debug_components(body: str, out_png: str, height_px: int = 1000):
    """Draw numbered fill components with their SVG coordinates (for seed labelling)."""
    from PIL import ImageDraw
    pose = POSES.get(body, {})
    vb = pose.get("view_box", "-200 -100 1250 2800")
    svg = _render_svgs([{"body": body, "face": "Calm", "hair": "ShortCurly", "facialHair": "None"}])[0]
    ksvg = _key_svg(svg, vb)
    vbx, vby, vbw, vbh = [float(v) for v in vb.split()]
    sc = height_px / vbh
    png = cairosvg.svg2png(bytestring=ksvg.encode(), output_width=int(vbw * sc), output_height=height_px)
    rgba = np.asarray(Image.open(io.BytesIO(png)).convert("RGBA"))
    lab = _classify(rgba)
    bf = lab == list(KEYS).index("body_fill") + 1
    comp, n = ndi.label(bf)
    from PIL import ImageFont
    font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 15)
    bg = Image.new("RGBA", (rgba.shape[1], rgba.shape[0]), (255, 255, 255, 255))
    bg.alpha_composite(Image.fromarray(rgba))
    im = bg.convert("RGB")
    rng = np.random.default_rng(1)
    arr = np.asarray(im).copy()
    for i in range(1, n + 1):
        m = comp == i
        if m.sum() < 30:
            continue
        arr[m] = rng.integers(120, 255, 3)
    im = Image.fromarray(arr)
    d = ImageDraw.Draw(im)
    for i in range(1, n + 1):
        ys, xs = np.where(comp == i)
        if len(xs) < 150:
            continue
        cy, cx = int(np.median(ys)), int(np.median(xs))
        # pick a pixel inside the component closest to the median
        k = np.argmin((ys - cy) ** 2 + (xs - cx) ** 2)
        cx, cy = xs[k], ys[k]
        d.text((cx - 30, cy - 8), f"{int(cx / sc + vbx)},{int(cy / sc + vby)}", fill="black", font=font, stroke_width=2, stroke_fill="white")
    im.save(out_png)
