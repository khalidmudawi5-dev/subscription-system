"""Hand + pencil: sprite and motion.

Motion model (what makes it read as a real hand, not a pasted image):
  * the pencil tip is driven by the draw-on engine, point for point
  * travel between strokes / elements = pen lifted: the hand rises (scale + larger,
    softer shadow), follows an eased curved path, settles back down
  * long gaps: the hand leaves the frame (bottom-right, where the arm comes from)
    and re-enters before the next element - exactly what the reference does
  * the wrist rotates a little with the tip position (pivot at the forearm) and
    has a small writing tremor; the tip position is lightly low-pass filtered
"""
import io
import math
from collections import OrderedDict
import os

import cairosvg
import numpy as np
from PIL import Image, ImageFilter

from .config import ROOT

SVG = os.path.join(ROOT, "assets", "hand", "hand_pencil.svg")
TIP = (40.0, 40.0)            # tip position in SVG units
SVG_W, SVG_H = 1300.0, 1700.0
HAND_H = 800.0                # the hand itself (without the long forearm) fits 700x800 units


class HandSprite:
    def __init__(self, canvas_h: int, scale_of_canvas: float = 0.62, cache_size: int = 110):
        self.s = canvas_h * scale_of_canvas / HAND_H
        w, h = int(SVG_W * self.s), int(SVG_H * self.s)
        png = cairosvg.svg2png(url=SVG, output_width=w, output_height=h)
        self.img = Image.open(io.BytesIO(png)).convert("RGBA")
        a = self.img.split()[-1]
        self.shadow = a.point(lambda v: int(v * 0.30)).filter(ImageFilter.GaussianBlur(max(2, int(10 * self.s))))
        self.shadow_rgb = (60, 45, 35)
        self.tip = (TIP[0] * self.s, TIP[1] * self.s)
        self._cache = OrderedDict()
        self._cache_size = cache_size

    def _rotated(self, angle_deg, lift):
        key = (round(angle_deg * 2) / 2, round(lift * 5) / 5)
        hit = self._cache.get(key)
        if hit is not None:
            self._cache.move_to_end(key)
            return hit
        sc = 1.0 + 0.045 * key[1]
        img, sh = self.img, self.shadow
        if sc != 1.0:
            size = (int(img.width * sc), int(img.height * sc))
            img = img.resize(size, Image.BILINEAR)
            sh = sh.resize(size, Image.BILINEAR)
        tip = (self.tip[0] * sc, self.tip[1] * sc)
        if key[0]:
            # rotate about the pencil tip; expand so nothing is clipped, then find the tip again
            ang = math.radians(key[0])
            cx, cy = img.width / 2, img.height / 2
            img = img.rotate(key[0], resample=Image.BILINEAR, center=(cx, cy), expand=True)
            sh = sh.rotate(key[0], resample=Image.BILINEAR, center=(cx, cy), expand=True)
            dx, dy = tip[0] - cx, tip[1] - cy           # PIL rotates counter-clockwise for +angle
            rx = dx * math.cos(ang) + dy * math.sin(ang)
            ry = -dx * math.sin(ang) + dy * math.cos(ang)
            tip = (img.width / 2 + rx, img.height / 2 + ry)
        val = (img, sh, tip)
        self._cache[key] = val
        if len(self._cache) > self._cache_size:
            self._cache.popitem(last=False)
        return val

    def draw(self, frame: Image.Image, tip_xy, angle_deg=0.0, lift=0.0):
        """composite the hand (and its soft shadow) so the pencil tip sits on tip_xy."""
        img, sh, (tx, ty) = self._rotated(angle_deg, lift)
        x, y = int(round(tip_xy[0] - tx)), int(round(tip_xy[1] - ty))
        off = int((10 + 26 * lift) * self.s * 1.6)
        paste_mask_clipped(frame, self.shadow_rgb, sh, x + off, y + int(off * 1.25))
        composite_clipped(frame, img, x, y)


def paste_mask_clipped(frame: Image.Image, rgb, mask: Image.Image, x: int, y: int):
    """blend a solid colour through an L mask, accepting positions outside the frame"""
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(frame.width, x + mask.width), min(frame.height, y + mask.height)
    if x1 <= x0 or y1 <= y0:
        return
    m = mask.crop((x0 - x, y0 - y, x1 - x, y1 - y))
    frame.paste(rgb + (255,), (x0, y0, x1, y1), m)


def composite_clipped(frame: Image.Image, img: Image.Image, x: int, y: int):
    """alpha_composite that accepts positions partly/fully outside the frame"""
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(frame.width, x + img.width), min(frame.height, y + img.height)
    if x1 <= x0 or y1 <= y0:
        return
    frame.alpha_composite(img, (x0, y0), (x0 - x, y0 - y, x1 - x, y1 - y))


def ease(u):
    u = min(1.0, max(0.0, u))
    return u * u * (3 - 2 * u)


def wrist_angle(x, y, W, H, t):
    """small rotation: hand turns a bit when reaching left/up; tremor while writing"""
    ax = (x / W - 0.55) * -9.0
    ay = (y / H - 0.5) * 4.0
    return ax + ay + 0.9 * math.sin(t * 2 * math.pi * 2.7) + 0.5 * math.sin(t * 2 * math.pi * 5.3 + 1.0)
