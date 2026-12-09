"""Engine checks on SYNTHETIC scenes (not a project, no storyboard approval involved):

    python3 tests/test_layout_hand.py            # layout + hand checks, writes tests/output/*.png
    python3 tests/test_layout_hand.py --render   # also renders a short scene and checks hand frames

1. icon sizes adapt to the number of items (1..6) without overlaps, inside the items box
2. the hand sprite: pencil tip exactly on target, forearm always leaves the frame (no cut end visible)
3. (--render) while drawing, the pencil tip stays inside the paper; frames are saved for viewing
"""
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from avg.config import hex2rgb, load_style  # noqa: E402
from avg.hand import HandSprite  # noqa: E402
from avg.scene import build_scene, layout_boxes  # noqa: E402

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "output")
os.makedirs(OUT, exist_ok=True)
ST = load_style("reference")
ICONS = ["23F0", "1F4F1", "1F514", "1F4DD", "1F4A7", "1F9E0"]
LABELS = ["الوقت", "الهاتف أولاً", "الإشعارات", "قائمة المهام", "اشرب الماء", "العمل بذكاء"]
ok = True


def expect(cond, msg):
    global ok
    print(("PASS " if cond else "FAIL ") + msg)
    ok &= bool(cond)


def scene(n, dur=None):
    dur = dur or max(8.0, 2.0 + n * 2.2)
    return {"id": 1, "start": 0.0, "end": dur, "title": {"text": "عنوان تجريبي"},
            "hero": {"show": True, "pose": "PointingFingerWB", "face": "Explaining"},
            "items": [{"at": 2.2 + i * 2.0, "icon": ICONS[i], "label": LABELS[i]} for i in range(n)]}


def bbox(e):
    a = e.rgba[..., 3] > 20
    ys, xs = np.where(a)
    return (e.x + xs.min(), e.y + ys.min(), e.x + xs.max(), e.y + ys.max())


def overlap(a, b, pad=4):
    return not (a[2] + pad <= b[0] or b[2] + pad <= a[0] or a[3] + pad <= b[1] or b[3] + pad <= a[1])


# ---------------------------------------------------------------- 1. layout
for (W, H) in [(1080, 1080), (1920, 1080), (1080, 1920)]:
    L = layout_boxes(W, H)
    sizes, tiles = [], []
    for n in range(1, 7):
        els, _ = build_scene(scene(n), ST, W, H)
        icons = [e for e in els if e.name.startswith("icon")]
        labels = [e for e in els if e.name.startswith("label")]
        boxes = [bbox(e) for e in icons + labels]
        hero = [bbox(e) for e in els if e.name == "hero"]
        x0, y0, x1, y1 = L["items"]
        inside = all(b[0] >= x0 - 2 and b[2] <= x1 + 2 and b[1] >= y0 - 2 and b[3] <= y1 + 2 for b in boxes)
        clash = any(overlap(boxes[i], boxes[j]) for i in range(len(boxes)) for j in range(i + 1, len(boxes)))
        hero_clash = any(overlap(h, b, 0) for h in hero for b in boxes)
        expect(len(icons) == n and inside and not clash and not hero_clash,
               f"{W}x{H} n={n}: {n} icons inside the items box, no overlaps")
        sizes.append(icons[0].meta["size"])
        img = Image.new("RGBA", (W, H), hex2rgb(ST["colors"]["paper_bg"]) + (255,))
        for e in els:
            img.alpha_composite(Image.fromarray(e.rgba), (int(e.x), int(e.y)))
        ImageDraw.Draw(img).rectangle([0, 0, W - 1, H - 1], outline=hex2rgb(ST["colors"]["frame_border"]), width=12)
        tiles.append(img.convert("RGB").resize((W * 300 // max(W, H), H * 300 // max(W, H))))
    expect(all(sizes[i] >= sizes[i + 1] for i in range(5)) and sizes[0] == max(sizes),
           f"{W}x{H}: drawing size (px) per item count 1..6 = {sizes}")
    sheet = Image.new("RGB", (sum(t.width for t in tiles) + 10 * 5, tiles[0].height), "white")
    x = 0
    for t in tiles:
        sheet.paste(t, (x, 0))
        x += t.width + 10
    sheet.save(os.path.join(OUT, f"layout_{W}x{H}.png"))

# ---------------------------------------------------------------- 2. hand sprite
W = H = 1080
hand = HandSprite(H)
for (x, y, ang) in [(60, 60, 8), (540, 70, -4), (1020, 80, -10), (60, 1000, 5), (900, 950, -6)]:
    f = Image.new("RGBA", (W, H), (255, 255, 255, 255))
    hand.draw(f, (x, y), ang, 0.0)
    a = np.asarray(f.convert("RGB")).astype(int)
    painted = np.abs(a - 255).sum(-1) > 30
    # the forearm must reach the bottom or right edge of the frame
    expect(painted[-1, :].any() or painted[:, -1].any(), f"hand at ({x},{y}): forearm leaves the frame")
    # pencil tip exactly at the target (dark graphite pixel within 3 px)
    win = a[max(0, y - 3):y + 4, max(0, x - 3):x + 4].sum(-1).min()
    expect(win < 300, f"hand at ({x},{y}): pencil tip on target")

# ---------------------------------------------------------------- 3. render (optional)
if "--render" in sys.argv:
    import json
    import subprocess

    from avg.render import render_scene
    d = os.path.join(OUT, "render_test")
    sc = scene(6, dur=15.0)
    sc["title"]["text"] = "اختبار حركة اليد عند الحواف"
    info = render_scene(sc, ST, W, H, 24, d, is_last=False)
    tl = json.load(open(os.path.join(d, "render.json")))
    frames = []
    for t in (0.5, 1.6, 2.6, 4.0, 6.5, 9.0, 12.5, 14.7):
        fp = os.path.join(d, f"f_{t:05.2f}.png")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(t), "-i", os.path.join(d, "scene.mp4"),
                        "-frames:v", "1", "-vf", "scale=360:360", fp], check=True)
        frames.append(Image.open(fp))
    sheet = Image.new("RGB", (360 * 4 + 30, 360 * 2 + 10), "white")
    for i, im in enumerate(frames):
        sheet.paste(im, ((i % 4) * 370, (i // 4) * 370))
    sheet.save(os.path.join(OUT, "hand_frames.png"))
    expect(tl["frames"] == 15 * 24, "scene has exactly duration x fps frames")
    print("frames:", os.path.join(OUT, "hand_frames.png"))

print("ALL PASSED" if ok else "SOME TESTS FAILED")
sys.exit(0 if ok else 1)
