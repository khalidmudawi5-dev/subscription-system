"""Arabic / English text as drawable elements (Cairo Bold, HarfBuzz shaping via raqm)."""
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .config import FONT_AR, hex2rgb

ARABIC = range(0x0600, 0x06FF + 1)


def is_rtl(text):
    return any(ord(ch) in ARABIC for ch in text)


def _font(px):
    return ImageFont.truetype(FONT_AR, px, layout_engine=ImageFont.Layout.RAQM)


def wrap(text, px, max_w):
    font = _font(px)
    words = text.split()
    lines, cur = [], []
    d = ImageDraw.Draw(Image.new("L", (10, 10)))
    for w in words:
        trial = " ".join(cur + [w])
        width = d.textlength(trial, font=font, direction="rtl" if is_rtl(trial) else None)
        if cur and width > max_w:
            lines.append(" ".join(cur))
            cur = [w]
        else:
            cur.append(w)
    if cur:
        lines.append(" ".join(cur))
    return lines


def render_text(text, px, color_hex, max_w=None, line_gap=0.25, angle=0.0, align="center"):
    """returns {"rgba", "ink"}; every text pixel is ink (text is written, not coloured)."""
    lines = wrap(text, px, max_w) if max_w else [text]
    font = _font(px)
    rtl = is_rtl(text)
    d = ImageDraw.Draw(Image.new("L", (10, 10)))
    widths = [int(d.textlength(l, font=font, direction="rtl" if rtl else None)) + 4 for l in lines]
    lh = int(px * (1.25 + line_gap))
    W, H = max(widths) + px // 2, lh * len(lines) + px // 2
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    dr = ImageDraw.Draw(img)
    for i, l in enumerate(lines):
        if align == "center":
            x, anchor = W / 2, "mm"
        elif (align == "right") == True:
            x, anchor = W - px / 4, "rm"
        else:
            x, anchor = px / 4, "lm"
        dr.text((x, px / 4 + lh * i + lh / 2), l, font=font, fill=hex2rgb(color_hex) + (255,), anchor=anchor,
                direction="rtl" if rtl else None, language="ar" if rtl else None)
    if angle:
        img = img.rotate(angle, expand=True, resample=Image.BICUBIC)
    a = np.asarray(img)
    ys, xs = np.nonzero(a[..., 3])
    a = a[ys.min():ys.max() + 1, xs.min():xs.max() + 1].copy()
    return {"rgba": a, "ink": a[..., 3] > 60, "rtl": rtl, "lines": len(lines)}
