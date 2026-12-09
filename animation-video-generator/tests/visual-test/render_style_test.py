"""Phase-1 visual test: can the extracted style be reproduced programmatically?

Renders a short ORIGINAL clip (new character / new text, no assets copied from the
reference) that applies the rules documented in reference-style.md:
  * palette from style/palette.json
  * paper background + frame border + beige organic blob
  * flat fills with near-black outlines, no gradients / shadows
  * "draw-on" reveal: gray pencil sketch -> flat colour (see style/animation-rules.md)
  * Arabic text written right-to-left in the final ink colour
  * static camera, slide-up transition to blank paper, then the next scene draws in

Usage (from the animation-video-generator folder):
    python3 tests/visual-test/render_style_test.py
Outputs go to tests/visual-test/output/.
"""
import json
import math
import os
import subprocess
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
OUT = os.path.join(ROOT, "tests", "visual-test", "output")
os.makedirs(OUT, exist_ok=True)

PAL = json.load(open(os.path.join(ROOT, "style", "palette.json"), encoding="utf-8"))
MOT = json.load(open(os.path.join(ROOT, "style", "motion.json"), encoding="utf-8"))


def C(group, name, key="hex"):
    return PAL[group][name][key]


SIZE = 1080                     # render size (reference is 360 -> scale 3)
K = SIZE / 360                  # scale factor vs. reference measurements
FPS = MOT["fps"]
OUTLINE_W = round(MOT["style_metrics"]["outline_px_at_360"] * K)
BORDER_W = round(MOT["style_metrics"]["frame_border_px_at_360"] * K)
FONT = os.path.join(ROOT, "assets", "fonts", "Cairo-Bold-ArabicLatin.ttf")
SKETCH_GRAY = MOT["draw_on"]["sketch_line_color"]


def rgba(hexstr, a=255):
    hexstr = hexstr.lstrip("#")
    return tuple(int(hexstr[i:i + 2], 16) for i in (0, 2, 4)) + (a,)


# ----------------------------------------------------------------------------
# Element = ordered list of parts (mask, fill). Each part gets an ink outline
# ring, painted back-to-front so later parts occlude earlier lines.
# Two layers are produced: "color" (final look) and "line" (pencil sketch).
# ----------------------------------------------------------------------------
class Element:
    def __init__(self, name):
        self.name = name
        self.parts = []          # (mask L-image, fill hex or None, extra_lines)
        self.strokes = []        # open strokes drawn on top: (points, width)

    def _mask(self):
        return Image.new("L", (SIZE, SIZE), 0)

    def ellipse(self, box, fill):
        m = self._mask(); ImageDraw.Draw(m).ellipse(box, fill=255); self.parts.append((m, fill)); return self

    def poly(self, pts, fill):
        m = self._mask(); ImageDraw.Draw(m).polygon(pts, fill=255); self.parts.append((m, fill)); return self

    def rrect(self, box, r, fill):
        m = self._mask(); ImageDraw.Draw(m).rounded_rectangle(box, r, fill=255); self.parts.append((m, fill)); return self

    def union(self, shapes, fill):
        m = self._mask(); d = ImageDraw.Draw(m)
        for kind, box in shapes:
            getattr(d, kind)(box, fill=255)
        self.parts.append((m, fill)); return self

    def stroke(self, pts, width=None):
        self.strokes.append((pts, width or OUTLINE_W)); return self

    def render(self):
        color = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
        line = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
        ink = rgba(C("ink", "outline"))
        sk = rgba(SKETCH_GRAY)
        clear = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
        ksz = OUTLINE_W * 2 + 1
        for m, fill in self.parts:
            ring = m.filter(ImageFilter.MaxFilter(ksz if ksz % 2 else ksz + 1))
            color.paste(Image.new("RGBA", (SIZE, SIZE), ink), (0, 0), ring)
            line.paste(Image.new("RGBA", (SIZE, SIZE), sk), (0, 0), ring)
            if fill:
                color.paste(Image.new("RGBA", (SIZE, SIZE), rgba(fill)), (0, 0), m)
            line.paste(clear, (0, 0), m)         # occlude lines behind this part
        dc, dl = ImageDraw.Draw(color), ImageDraw.Draw(line)
        for pts, w in self.strokes:
            dc.line(pts, fill=ink, width=w, joint="curve")
            dl.line(pts, fill=sk, width=w, joint="curve")
        self.color, self.line = color, line
        self.bbox = color.getbbox()
        return self


def text_layer(txt, size, center, angle=0.0, color_hex=None):
    font = ImageFont.truetype(FONT, size, layout_engine=ImageFont.Layout.RAQM)
    tmp = Image.new("RGBA", (SIZE, SIZE // 3), (0, 0, 0, 0))
    d = ImageDraw.Draw(tmp)
    d.text((SIZE // 2, SIZE // 6), txt, font=font, fill=rgba(color_hex or C("ink", "text")),
           anchor="mm", direction="rtl", language="ar")
    tmp = tmp.crop(tmp.getbbox()).rotate(angle, expand=True, resample=Image.BICUBIC)
    layer = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    layer.paste(tmp, (int(center[0] - tmp.width / 2), int(center[1] - tmp.height / 2)), tmp)
    return layer, layer.getbbox()


# ----------------------------------------------------------------------------
# Scene A assets (original character + icons, built from primitives)
# ----------------------------------------------------------------------------
def s(*v):
    """scale reference-space (360) coordinates to render space"""
    return [x * K for x in v]


def blob_mask():
    m = Image.new("L", (SIZE, SIZE), 0)
    pts = []
    rng = np.random.default_rng(7)
    cx, cy = 200 * K, 230 * K
    for i in range(14):
        a = 2 * math.pi * i / 14
        r = (150 + rng.uniform(-25, 25)) * K
        pts.append((cx + r * math.cos(a) * 1.05, cy + r * math.sin(a) * 0.9))
    # smooth with Chaikin
    for _ in range(4):
        new = []
        for i in range(len(pts)):
            p, q = pts[i], pts[(i + 1) % len(pts)]
            new += [(0.75 * p[0] + 0.25 * q[0], 0.75 * p[1] + 0.25 * q[1]),
                    (0.25 * p[0] + 0.75 * q[0], 0.25 * p[1] + 0.75 * q[1])]
        pts = new
    ImageDraw.Draw(m).polygon(pts, fill=255)
    return m


def character():
    suit, shade = C("character", "suit_gray"), C("character", "suit_gray", "shade")
    skin, hair = C("character", "skin"), C("character", "hair_orange")
    shoes, white = C("character", "shoes"), C("base", "card_white")
    e = Element("character")
    # legs
    e.poly([tuple(s(48, 250)), tuple(s(66, 250)), tuple(s(64, 335)), tuple(s(50, 335))], suit)
    e.poly([tuple(s(70, 250)), tuple(s(88, 250)), tuple(s(86, 335)), tuple(s(72, 335))], suit)
    e.ellipse(s(40, 330, 66, 342), shoes)
    e.ellipse(s(70, 330, 98, 342), shoes)
    # arms (left down-out, right raised open palm)
    e.poly([tuple(s(44, 175)), tuple(s(54, 180)), tuple(s(34, 245)), tuple(s(24, 240))], suit)
    e.ellipse(s(16, 236, 34, 252), skin)
    e.poly([tuple(s(86, 176)), tuple(s(96, 186)), tuple(s(128, 158)), tuple(s(122, 150))], suit)
    e.ellipse(s(120, 140, 140, 160), skin)
    # torso + shirt + tie
    e.poly([tuple(s(44, 172)), tuple(s(92, 172)), tuple(s(96, 258)), tuple(s(42, 258))], suit)
    e.poly([tuple(s(60, 172)), tuple(s(76, 172)), tuple(s(68, 200))], white)
    e.poly([tuple(s(66, 178)), tuple(s(70, 178)), tuple(s(72, 205)), tuple(s(68, 212)), tuple(s(64, 205))], shade)
    # neck + head
    e.rrect(s(61, 158, 75, 176), 4 * K, skin)
    e.ellipse(s(48, 112, 88, 160), skin)
    # curly hair: union of circles
    e.union([("ellipse", s(46 + i * 7, 98 + (i % 2) * 4, 62 + i * 7, 116 + (i % 2) * 4)) for i in range(6)], hair)
    # beard
    e.poly([tuple(s(50, 140)), tuple(s(86, 140)), tuple(s(80, 168)), tuple(s(68, 176)), tuple(s(56, 168))], hair)
    # eyes (big round, outlined) + pupils
    e.ellipse(s(56, 126, 66, 137), white)
    e.ellipse(s(71, 126, 81, 137), white)
    e.ellipse(s(60, 129, 64, 134), C("ink", "outline"))
    e.ellipse(s(75, 129, 79, 134), C("ink", "outline"))
    # brows + mouth line
    e.stroke([tuple(s(56, 121)), tuple(s(65, 119))], round(OUTLINE_W * 0.8))
    e.stroke([tuple(s(72, 119)), tuple(s(81, 121))], round(OUTLINE_W * 0.8))
    e.stroke([tuple(s(63, 151)), tuple(s(73, 151))], round(OUTLINE_W * 0.8))
    return e.render()


def thought_cloud():
    e = Element("cloud")
    circles = [(170, 70, 230, 120), (205, 55, 270, 110), (245, 65, 305, 118),
               (265, 95, 320, 145), (235, 120, 295, 165), (190, 118, 250, 165),
               (160, 95, 210, 145), (200, 80, 290, 150)]
    e.union([("ellipse", s(*c)) for c in circles], C("base", "card_white"))
    e.ellipse(s(150, 160, 166, 174), C("base", "card_white"))
    e.ellipse(s(136, 178, 146, 188), C("base", "card_white"))
    return e.render()


def clock():
    e = Element("clock")
    e.ellipse(s(250, 215, 300, 265), C("ink", "clock_rim"))
    e.ellipse(s(255, 220, 295, 260), C("accent", "clock_face"))
    for i in range(12):
        a = 2 * math.pi * i / 12
        cx, cy, r1, r2 = 275, 240, 16, 18.5
        e.stroke([tuple(s(cx + r1 * math.cos(a), cy + r1 * math.sin(a))),
                  tuple(s(cx + r2 * math.cos(a), cy + r2 * math.sin(a)))], max(2, OUTLINE_W // 2))
    e.stroke([tuple(s(275, 240)), tuple(s(275, 227))], OUTLINE_W)
    e.stroke([tuple(s(275, 240)), tuple(s(285, 244))], OUTLINE_W)
    return e.render()


def heart():
    e = Element("heart")
    e.union([("ellipse", s(150, 245, 168, 263)), ("ellipse", s(164, 245, 182, 263)),
              ("polygon", [tuple(s(151, 257)), tuple(s(181, 257)), tuple(s(166, 278))])],
             C("accent", "blue_heart"))
    return e.render()


def triangle():
    e = Element("triangle")
    e.parts.append((_poly_mask([tuple(s(266, 186)), tuple(s(284, 186)), tuple(s(275, 199))]),
                    C("base", "marker_triangle")))
    # triangle in the reference has no ink outline -> render fill only
    e.color = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    e.color.paste(Image.new("RGBA", (SIZE, SIZE), rgba(C("base", "marker_triangle"))), (0, 0), e.parts[0][0])
    e.line = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    e.bbox = e.color.getbbox()
    return e


def _poly_mask(pts):
    m = Image.new("L", (SIZE, SIZE), 0); ImageDraw.Draw(m).polygon(pts, fill=255); return m


# Scene B assets ---------------------------------------------------------------
def phone_card():
    e = Element("phone")
    e.rrect(s(120, 120, 240, 320), 14 * K, C("base", "card_white"))
    e.rrect(s(128, 132, 232, 308), 8 * K, C("base", "card_white"))
    for i in range(4):
        y = 160 + i * 36
        e.rrect(s(140, y, 160, y + 20), 3 * K, C("base", "card_white"))
        e.stroke([tuple(s(170, y + 6)), tuple(s(220, y + 6))], max(2, OUTLINE_W - 1))
        e.stroke([tuple(s(170, y + 15)), tuple(s(205, y + 15))], max(2, OUTLINE_W - 1))
    return e.render()


def checks():
    """one Element per check mark so they can tick one after the other"""
    out = []
    for i in range(4):
        y = 160 + i * 36
        e = Element(f"check{i}")
        e.strokes.append(([tuple(s(142, y + 9)), tuple(s(149, y + 17)), tuple(s(164, y - 2))], OUTLINE_W + 2))
        e.render()
        out.append(e)
    return out


def underline_layer(y, x0, x1):
    lay = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    tan = rgba(C("base", "muted_tan"))
    d.line([(x0, y), (x1, y)], fill=tan, width=round(1.2 * K))
    d.line([(x0, y + 3 * K), (x1, y + 3 * K)], fill=tan, width=round(1.2 * K))
    return lay, lay.getbbox()


# ----------------------------------------------------------------------------
# Animation helpers
# ----------------------------------------------------------------------------
def clamp01(x):
    return max(0.0, min(1.0, x))


YY, XX = np.mgrid[0:SIZE, 0:SIZE].astype(np.float32)


def wipe_mask(bbox, p, direction, soft=0.06):
    """reveal mask (L) for progress p in [0,1] over bbox; direction 'ttb' or 'rtl'"""
    x0, y0, x1, y1 = bbox
    if direction == "rtl":
        u = (x1 - XX) / max(1, x1 - x0)
    else:   # top-to-bottom with a slight diagonal, like a hand sketching downward
        u = ((YY - y0) / max(1, y1 - y0)) * 0.85 + ((XX - x0) / max(1, x1 - x0)) * 0.15
    a = np.clip((p * (1 + soft) - u) / soft, 0, 1)
    return Image.fromarray((a * 255).astype(np.uint8), "L")


def pencil_tip(bbox, p, direction, t):
    x0, y0, x1, y1 = bbox
    if direction == "rtl":
        x = x1 - p * (x1 - x0)
        y = (y0 + y1) / 2 + math.sin(t * 40) * (y1 - y0) * 0.35
    else:
        y = y0 + p * (y1 - y0)
        x = x0 + (0.5 + 0.45 * math.sin(t * 22)) * (x1 - x0)
    return x, y


def draw_pencil(img, tip):
    """stylised wooden pencil entering from bottom-right (placeholder for the real
    hand-with-pencil asset the reference uses - see animation-rules.md)."""
    d = ImageDraw.Draw(img)
    tx, ty = tip
    ang = math.radians(MOT["draw_on"]["pencil_angle_deg"])
    L, W = 230 * K, 9 * K
    dx, dy = math.cos(ang), math.sin(ang)
    nx, ny = -dy, dx
    cone = 16 * K
    bx, by = tx + dx * cone, ty + dy * cone
    ex, ey = tx + dx * L, ty + dy * L
    d.polygon([(tx, ty), (bx + nx * W / 2, by + ny * W / 2), (bx - nx * W / 2, by - ny * W / 2)], fill=rgba("#E9D3B4"))
    d.polygon([(tx, ty), (tx + dx * cone * 0.35 + nx * W * 0.12, ty + dy * cone * 0.35 + ny * W * 0.12),
               (tx + dx * cone * 0.35 - nx * W * 0.12, ty + dy * cone * 0.35 - ny * W * 0.12)], fill=rgba("#3A3A3A"))
    d.polygon([(bx + nx * W / 2, by + ny * W / 2), (ex + nx * W / 2, ey + ny * W / 2),
               (ex - nx * W / 2, ey - ny * W / 2), (bx - nx * W / 2, by - ny * W / 2)], fill=rgba("#E6C9A2"))
    d.line([(bx, by), (ex, ey)], fill=rgba("#D2B28A"), width=max(1, int(W / 4)))


# ----------------------------------------------------------------------------
# Timeline (seconds). Timings follow style/motion.json.
# ----------------------------------------------------------------------------
def build():
    dm = MOT["draw_on"]
    blob = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    blob.paste(Image.new("RGBA", (SIZE, SIZE), rgba(C("base", "blob_beige"))), (0, 0), blob_mask())

    ch, cl, ck, hr, tri = character(), thought_cloud(), clock(), heart(), triangle()
    t_cloud, b_cloud = text_layer("خطوة صغيرة", int(17 * K), s(240, 112), angle=12)
    t_clock, b_clock = text_layer("كل يوم !!", int(14 * K), s(275, 285))
    t_heart, b_heart = text_layer("بتفرق", int(13 * K), s(166, 298))

    ph, cks = phone_card(), checks()
    t_head, b_head = text_layer("كل خطوة صغيرة بتقربك", int(19 * K), s(180, 40))
    ul, b_ul = underline_layer(58 * K, 40 * K, 320 * K)
    t_ph, b_ph = text_layer("إنجازات اليوم", int(14 * K), s(285, 200), angle=-10)

    A = [  # (start, duration, kind, payload) - list order = z-order (blob first = behind)
        (0.80, 0.50, "fade", (blob, None)),
        (0.00, 1.20, "draw", ch),
        (1.40, 1.00, "draw", cl),
        (2.40, 0.80, "text", (t_cloud, b_cloud)),
        (3.30, 0.80, "draw", ck),
        (3.90, 0.25, "fade", (tri.color, tri.bbox)),
        (4.15, 0.55, "text", (t_clock, b_clock)),
        (4.80, 0.60, "draw", hr),
        (5.40, 0.45, "text", (t_heart, b_heart)),
    ]
    B = [
        (0.20, 1.30, "text", (t_head, b_head)),
        (1.50, 0.35, "text", (ul, b_ul)),
        (1.90, 1.00, "draw", ph),
        (2.95, 0.55, "text", (t_ph, b_ph)),
    ] + [(3.55 + i * 0.30, 0.25, "tick", c) for i, c in enumerate(cks)]
    return A, B, dm


def compose(events, t, dm, with_pencil=True):
    frame = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    tip = None
    for (st, du, kind, obj) in events:
        if t < st:
            continue
        p = clamp01((t - st) / du)
        active = p < 1.0
        if kind == "draw":
            sk_end = dm["sketch_fraction"]
            if p < sk_end:
                q = p / sk_end
                frame.alpha_composite(Image.composite(obj.line, Image.new("RGBA", (SIZE, SIZE)),
                                                      wipe_mask(obj.bbox, q, "ttb")))
                if active:
                    tip = pencil_tip(obj.bbox, q, "ttb", t)
            else:
                q = (p - sk_end) / (1 - sk_end)
                frame.alpha_composite(Image.blend(obj.line, obj.color, q))
        elif kind in ("text", "tick"):
            layer, bbox = (obj if kind == "text" else (obj.color, obj.bbox))
            frame.alpha_composite(Image.composite(layer, Image.new("RGBA", (SIZE, SIZE)),
                                                  wipe_mask(bbox, p, "rtl" if kind == "text" else "ttb")))
            if active:
                tip = pencil_tip(bbox, p, "rtl" if kind == "text" else "ttb", t)
        elif kind == "fade":
            layer, _ = obj
            a = np.array(layer); a[..., 3] = (a[..., 3] * p).astype(np.uint8)
            frame.alpha_composite(Image.fromarray(a, "RGBA"))
    if with_pencil and tip:
        draw_pencil(frame, tip)
    return frame


def main():
    A, B, dm = build()
    tr = MOT["transition"]
    hold_a = 6.2
    slide = tr["slide_up_duration_s"]
    blank = tr["blank_after_slide_s"]
    b_start = hold_a + slide + blank
    total = b_start + 5.2
    paper = Image.new("RGBA", (SIZE, SIZE), rgba(C("base", "paper_bg")))
    border = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    ImageDraw.Draw(border).rectangle([0, 0, SIZE - 1, SIZE - 1], outline=rgba(C("base", "frame_border")), width=BORDER_W)

    mp4 = os.path.join(OUT, "style_test.mp4")
    ff = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
                           "-s", f"{SIZE}x{SIZE}", "-r", str(FPS), "-i", "-",
                           "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", mp4], stdin=subprocess.PIPE)
    n = int(total * FPS)
    snaps = {int(x * FPS): name for x, name in [(0.5, "01_sketch_phase"), (1.1, "02_colour_phase"),
                                                (2.7, "03_text_writing"), (hold_a - 0.1, "04_scene_a_final"),
                                                (hold_a + slide * 0.5, "05_slide_up"), (b_start + 1.0, "06_scene_b_writing"),
                                                (total - 0.1, "07_scene_b_final")]}
    for i in range(n):
        t = i / FPS
        f = paper.copy()
        if t < hold_a + slide:
            sc = compose(A, t, dm)
            if t >= hold_a:   # slide up (eased, as measured: ~linear with slight ease-in)
                u = (t - hold_a) / slide
                off = int(SIZE * (u ** tr["ease_in_power"]))
                moved = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
                moved.alpha_composite(sc.crop((0, off, SIZE, SIZE)), (0, 0))
                sc = moved
            f.alpha_composite(sc)
        elif t >= b_start:
            f.alpha_composite(compose(B, t - b_start, dm))
        f.alpha_composite(border)
        rgb = f.convert("RGB")
        if i in snaps:
            rgb.save(os.path.join(OUT, f"{snaps[i]}.png"))
        ff.stdin.write(rgb.tobytes())
        if i % 48 == 0:
            print(f"frame {i}/{n}", file=sys.stderr)
    ff.stdin.close(); ff.wait()
    print("wrote", mp4)


if __name__ == "__main__":
    main()
