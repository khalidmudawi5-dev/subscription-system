"""Objective check: does the test render match the reference's measured style?

Metrics (same code applied to reference frames and to test frames):
  1. palette_conformity  - % of pixels within dE76 < 12 of a palette.json colour
  2. low_saturation_ratio - % of pixels with HSV saturation < 0.25 (calm paper look)
  3. accent_ratio         - % of strongly saturated pixels (orange/blue/yellow budget)
  4. slide-up timing      - frames for the composition to leave the frame
Writes output/comparison.json and output/side_by_side.png
"""
import io
import json
import os
import subprocess

import numpy as np
from PIL import Image

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
OUT = os.path.join(ROOT, "tests", "visual-test", "output")
REF = os.path.join(ROOT, "reference", "reference.mp4")
TEST = os.path.join(OUT, "style_test.mp4")
PAL = json.load(open(os.path.join(ROOT, "style", "palette.json"), encoding="utf-8"))


def palette_hex():
    out = []
    for g in ("base", "ink", "character", "accent"):
        for v in PAL[g].values():
            for k in ("hex", "shade", "alt", "light"):
                if k in v:
                    out.append(v[k])
    return out


def to_lab(rgb):
    c = rgb / 255.0
    c = np.where(c > 0.04045, ((c + 0.055) / 1.055) ** 2.4, c / 12.92)
    M = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]])
    xyz = c @ M.T / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], -1)


PAL_LAB = to_lab(np.array([[int(h[i:i + 2], 16) for i in (1, 3, 5)] for h in palette_hex()], float))


def frame(path, t, size=360):
    b = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(t), "-i", path, "-frames:v", "1",
                        "-vf", f"scale={size}:{size}", "-f", "image2pipe", "-vcodec", "png", "-"],
                       capture_output=True).stdout
    return Image.open(io.BytesIO(b)).convert("RGB")


def metrics(img):
    a = np.asarray(img, float).reshape(-1, 3)
    lab = to_lab(a)
    d = np.sqrt(((lab[:, None, :] - PAL_LAB[None, :, :]) ** 2).sum(-1)).min(1)
    mx, mn = a.max(1), a.min(1)
    sat = np.where(mx > 0, (mx - mn) / np.maximum(mx, 1), 0)
    return {"palette_conformity_pct": round(100 * float((d < 12).mean()), 1),
            "low_saturation_pct": round(100 * float((sat < 0.25).mean()), 1),
            "accent_pct": round(100 * float(((sat > 0.5) & (mx > 120)).mean()), 1)}


def slide_frames(path, start, n=24):
    """count frames from first upward movement until the content has left the frame"""
    rows = []
    for i in range(n):
        g = np.asarray(frame(path, start + i / 24).convert("L"))[8:-8, 8:-8]
        ys = np.where((g < 200).sum(1) > 2)[0]
        rows.append(int(ys.max()) if len(ys) else -1)
    first = next((i for i in range(1, n) if rows[i] < rows[0] - 5), None)
    gone = next((i for i in range(1, n) if rows[i] < 40), None)
    return {"bottom_extent_per_frame": rows, "moving_frames": (gone - first) if first and gone else None}


def main():
    ref_t = [27.0, 53.0, 78.5]
    test_t = [6.1, 12.0]
    report = {"reference": {}, "test": {}}
    for t in ref_t:
        report["reference"][f"{t}s"] = metrics(frame(REF, t))
    for t in test_t:
        report["test"][f"{t}s"] = metrics(frame(TEST, t))
    avg = lambda d, k: round(sum(v[k] for v in d.values()) / len(d), 1)
    report["summary"] = {k: {"reference_avg": avg(report["reference"], k), "test_avg": avg(report["test"], k)}
                         for k in ("palette_conformity_pct", "low_saturation_pct", "accent_pct")}
    report["slide_up"] = {"reference_27.3s": slide_frames(REF, 27.3), "test_6.0s": slide_frames(TEST, 6.0)}
    json.dump(report, open(os.path.join(OUT, "comparison.json"), "w"), indent=2)
    print(json.dumps(report["summary"], indent=2))
    print("slide frames  ref:", report["slide_up"]["reference_27.3s"]["moving_frames"],
          " test:", report["slide_up"]["test_6.0s"]["moving_frames"])

    # side-by-side image: reference finished scene vs test finished scene
    pair = [frame(REF, 27.0, 540), frame(TEST, 6.1, 540), frame(REF, 53.0, 540), frame(TEST, 12.0, 540)]
    sheet = Image.new("RGB", (540 * 4 + 30, 540), "#FFFFFF")
    for i, im in enumerate(pair):
        sheet.paste(im, (i * 540 + (30 if i > 1 else 0), 0))
    sheet.save(os.path.join(OUT, "side_by_side.png"))


if __name__ == "__main__":
    main()
