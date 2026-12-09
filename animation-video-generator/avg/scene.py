"""Scene builder: storyboard scene -> positioned, timed drawing Elements.

Layout follows the reference (reference-style.md §3-§8):
  hero character on one side over a beige organic blob, header title on top with
  a double tan underline, icon+label pairs filling the rest in RTL order.
Timing follows motion.json: hero sketch -> colour, title written, then one
icon+label per spoken sentence starting at the moment that sentence starts.
"""
from __future__ import annotations

import math

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from . import library
from .characters import build_character
from .drawing import Element
from .text import render_text

STANDING_UNITS = 2950.0       # typical Open Peeps standing height in SVG units


def layout_boxes(W, H):
    a = W / H
    if a >= 1.3:      # landscape
        return {"header": (0.06 * W, 0.03 * H, 0.94 * W, 0.15 * H),
                "hero": (0.03 * W, 0.20 * H, 0.27 * W, 0.965 * H),
                "items": (0.30 * W, 0.19 * H, 0.97 * W, 0.97 * H), "grid": (3, 2)}
    if a <= 0.8:      # portrait
        return {"header": (0.06 * W, 0.03 * H, 0.94 * W, 0.11 * H),
                "hero": (0.04 * W, 0.60 * H, 0.52 * W, 0.975 * H),
                "items": (0.05 * W, 0.13 * H, 0.95 * W, 0.60 * H), "grid": (2, 3),
                "extra": (0.52 * W, 0.63 * H, 0.96 * W, 0.97 * H)}
    return {"header": (0.06 * W, 0.025 * H, 0.94 * W, 0.15 * H),          # square (reference)
            "hero": (0.03 * W, 0.20 * H, 0.39 * W, 0.965 * H),
            "items": (0.40 * W, 0.17 * H, 0.975 * W, 0.975 * H), "grid": (2, 3)}


def cell_metrics(cw, ch, u):
    """label font px and icon size for one cell (shared by the grid choice and the builder)"""
    lpx = int(max(30 * u, min(44 * u, ch * 0.13)))
    isz = int(min(cw * 0.66, ch - lpx * 2.9, 300 * u))
    return lpx, isz


def slots(W, H, n=6):
    """icon cells in RTL reading order. Every grid that fits n items is tried and the one giving the
    biggest drawings wins, so fewer ideas -> bigger drawings, never empty quadrants, and the icon size
    can only shrink when items are added. An incomplete last row is centred."""
    L = layout_boxes(W, H)
    x0, y0, x1, y1 = L["items"]
    u = min(W, H) / 1080.0
    n = max(1, n)
    best = None
    for cols in range(1, n + 1):
        rows = -(-n // cols)
        if (rows - 1) * cols >= n:
            continue
        cw, ch = (x1 - x0) / cols, (y1 - y0) / rows
        isz = cell_metrics(cw, ch, u)[1]
        key = (isz, -(cols * rows - n))
        if best is None or key > best[0]:
            best = (key, cols, rows, cw, ch)
    _, cols, rows, cw, ch = best
    out = []
    for r in range(rows):
        in_row = min(cols, n - r * cols)
        shift = (cols - in_row) * cw / 2                  # centre an incomplete row
        for c in range(in_row):                           # RTL: right column first
            out.append((x1 - shift - cw * (c + 0.5), y0 + ch * (r + 0.5), cw, ch))
    return out


def blob_rgba(w, h, color_rgb, seed=3):
    rng = np.random.default_rng(seed)
    img = Image.new("L", (w, h), 0)
    cx, cy = w / 2, h / 2
    pts = []
    n = 11
    for i in range(n):
        ang = 2 * math.pi * i / n + rng.uniform(-0.12, 0.12)
        r = 0.5 * (0.78 + rng.uniform(-0.1, 0.2))
        pts.append((cx + math.cos(ang) * r * w * 0.98, cy + math.sin(ang) * r * h * 0.98))
    for _ in range(4):        # Chaikin smoothing -> organic paint-spill shape
        new = []
        for i in range(len(pts)):
            p, q = pts[i], pts[(i + 1) % len(pts)]
            new += [(0.75 * p[0] + 0.25 * q[0], 0.75 * p[1] + 0.25 * q[1]),
                    (0.25 * p[0] + 0.75 * q[0], 0.25 * p[1] + 0.75 * q[1])]
        pts = new
    ImageDraw.Draw(img).polygon(pts, fill=255)
    img = img.filter(ImageFilter.GaussianBlur(1.2))
    a = np.asarray(img)
    out = np.zeros((h, w, 4), np.uint8)
    out[..., :3] = color_rgb
    out[..., 3] = a
    return out


def underline_rgba(w, lw, gap, color_rgb):
    h = lw * 2 + gap + 2
    out = np.zeros((h, w, 4), np.uint8)
    out[:lw, :, :3] = color_rgb
    out[:lw, :, 3] = 255
    out[lw + gap:lw * 2 + gap, :, :3] = color_rgb
    out[lw + gap:lw * 2 + gap, :, 3] = 255
    return out


def _fit(img, max_w, max_h):
    h, w = img["rgba"].shape[:2]
    s = min(1.0, max_w / w, max_h / h)
    if s >= 0.999:
        return img
    nw, nh = max(1, int(w * s)), max(1, int(h * s))
    rgba = np.asarray(Image.fromarray(img["rgba"]).resize((nw, nh), Image.LANCZOS))
    ink = np.asarray(Image.fromarray(img["ink"].astype(np.uint8) * 255).resize((nw, nh), Image.BILINEAR)) > 100
    return {"rgba": rgba, "ink": ink}


def build_scene(scene: dict, style: dict, W: int, H: int, scene_index: int = 0):
    """Returns (elements sorted by z, meta). Times are relative to scene start."""
    C = style["colors"]
    M = style["motion"]
    from .config import hex2rgb
    L = layout_boxes(W, H)
    u = min(W, H) / 1080.0
    dur = scene["end"] - scene["start"]
    els: list[Element] = []
    cursor = 0.35

    # ---------------- hero + blob
    hero = scene.get("hero") or {}
    if hero.get("show", True):
        cast = style["cast"]["hero"]
        cols = {k: C[v] for k, v in cast["colors"].items()}
        hx0, hy0, hx1, hy1 = L["hero"]
        unit_px = (hy1 - hy0) / STANDING_UNITS
        ch = build_character({"body": hero.get("pose", cast["outfit"]["standing_default"]),
                              "face": hero.get("face", "Calm"), "hair": cast["hair"],
                              "facialHair": cast["facialHair"]}, cols, unit_px=unit_px)
        ch = _fit(ch, hx1 - hx0, hy1 - hy0)
        h, w = ch["rgba"].shape[:2]
        x = int((hx0 + hx1) / 2 - w / 2)
        y = int(hy1 - h)
        # blob behind hero, reaching into the centre (reference: big beige spill)
        bw, bh = int((hx1 - hx0) * 1.55), int((hy1 - hy0) * 0.88)
        brgba = blob_rgba(bw, bh, hex2rgb(C["blob_beige"]), seed=7 + scene_index)
        bx, by = int(hx0 + (hx1 - hx0) * 0.12), int(hy1 - bh * 0.97)
        e_h = Element("hero", ch["rgba"], ch["ink"], x, y, "draw", "ttb", cursor, 1.05, 0.38,
                      meta={"z": 1})
        e_b = Element("blob", brgba, np.zeros(brgba.shape[:2], bool), bx, by, "fade", "ttb",
                      cursor + 1.05, 0.38, meta={"z": 0})
        els += [e_b, e_h]
        cursor = e_h.end + 0.15

    # ---------------- title (header with double underline)
    title = (scene.get("title") or {}).get("text", "").strip()
    if title:
        x0, y0, x1, y1 = L["header"]
        tpx = int(54 * u)
        tx = render_text(title, tpx, C["text"], max_w=(x1 - x0))
        tx = _fit(tx, x1 - x0, (y1 - y0) * 0.95)
        h, w = tx["rgba"].shape[:2]
        x, y = int((x0 + x1) / 2 - w / 2), int(y0 + ((y1 - y0) - h) / 2 - 6 * u)
        wd = min(3.2, max(1.0, len(title) / M["text"]["speed_chars_per_s"][1]))
        e_t = Element("title", tx["rgba"], tx["ink"], x, y, "write", "rtl", cursor, wd, meta={"z": 5})
        ul = underline_rgba(int(min(x1 - x0, w * 1.12)), max(2, int(3 * u)), max(3, int(6 * u)),
                            hex2rgb(C["muted_tan"]))
        e_u = Element("underline", ul, ul[..., 3] > 0, int((x0 + x1) / 2 - ul.shape[1] / 2), y + h + int(10 * u),
                      "write", "rtl", e_t.end + 0.05, 0.35, meta={"z": 5})
        els += [e_t, e_u]
        cursor = e_u.end + 0.15

    # ---------------- items: icon + label, one per sentence
    sl = slots(W, H, len(scene.get("items", [])))
    items = scene.get("items", [])[:len(sl)]
    # desired starts follow the voice
    plan = []
    for i, it in enumerate(items):
        want = max(0.0, float(it.get("at", scene["start"])) - scene["start"])
        plan.append(want)
    for i, it in enumerate(items):
        cx, cy, cw, chh = sl[i]
        lpx, isz = cell_metrics(cw, chh, u)
        ic = library.render(it["icon"], isz, C)
        h, w = ic["rgba"].shape[:2]
        block = h + 12 * u + lpx * 1.45            # icon + gap + one label line
        ix, iy = int(cx - w / 2), int(cy - block / 2)
        lab = render_text(it.get("label", ""), lpx, C["text"], max_w=cw * 0.92) if it.get("label") else None
        start = max(plan[i], cursor + 0.1)
        e_i = Element(f"icon{i}", ic["rgba"], ic["ink"], ix, iy, "draw", "ttb", start, 0.72, 0.28,
                      meta={"z": 10 + i, "item": i, "size": isz})
        els.append(e_i)
        cursor = e_i.end + 0.08
        if lab is not None:
            lh, lw = lab["rgba"].shape[:2]
            e_l = Element(f"label{i}", lab["rgba"], lab["ink"], int(cx - lw / 2), int(iy + h + 12 * u), "write",
                          "rtl", cursor, min(1.5, max(0.45, len(it["label"]) / M["text"]["speed_chars_per_s"][1])),
                          meta={"z": 10 + i, "item": i})
            els.append(e_l)
            cursor = e_l.end + 0.1

    # ---------------- fit everything before the scene ends (keep 0.55 s slide + 0.4 s hold)
    limit = dur - (M["transition"]["slide_up_duration_s"] + 0.4)
    last = max((e.end for e in els), default=0)
    if last > limit and last > 0:
        k = max(0.35, limit / last)
        for e in els:
            e.start *= k
            e.sketch *= max(0.55, k)
            e.color *= max(0.55, k)
    els.sort(key=lambda e: e.meta.get("z", 0))
    for e in els:
        e.prepare()
    return els, {"layout": L}
