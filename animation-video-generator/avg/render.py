"""Scene rendering (frames -> scene.mp4) and final export (concat + original voice)."""
from __future__ import annotations

import json
import math
import os
import subprocess

import numpy as np
from PIL import Image, ImageDraw

from .config import hex2rgb
from .drawing import fill_pen, pen_at
from .hand import HandSprite, composite_clipped, ease, wrist_angle
from .scene import build_scene

X264 = ["-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart"]


def frame_range(scene, fps):
    f0 = int(round(scene["start"] * fps))
    f1 = int(round(scene["end"] * fps))
    return f0, f1


def _pen_endpoints(e):
    """global pen position where an element starts and ends"""
    s, _ = pen_at(e.plan, 0.0) if e.plan is not None else (np.array([e.size[0] / 2, e.size[1] / 2]), False)
    if e.mode == "draw":
        H, W = e.rgba.shape[:2]
        end = fill_pen((H, W), 1.0, bands=max(2, min(4, H // 220)), alpha=e.rgba[..., 3] > 0)
    else:
        end, _ = pen_at(e.plan, 1.0)
    return (s[0] + e.x, s[1] + e.y), (end[0] + e.x, end[1] + e.y)


class HandPath:
    """target tip position + lift for any time; smoothed per frame by the renderer."""

    def __init__(self, els, W, H, dur, exit_by):
        self.W, self.H = W, H
        self.rest = (W + 0.25 * min(W, H), H + 0.30 * min(W, H))
        self.items = []
        for e in els:
            if e.uses_hand():
                a, b = _pen_endpoints(e)
                self.items.append((e.start, e.end, a, b, e))
        self.items.sort(key=lambda r: r[0])
        self.exit_by = exit_by

    def target(self, t, pen_now):
        if pen_now is not None:
            xy, down = pen_now
            return xy, (0.0 if down else 0.55), True
        prev = [r for r in self.items if r[1] <= t]
        nxt = [r for r in self.items if r[0] > t]
        p = prev[-1] if prev else None
        n = nxt[0] if nxt else None
        if p is None and n is None:
            return self.rest, 1.0, False
        if p is None:                                    # entering before the first element
            k = ease(1 - (n[0] - t) / 0.7)
            return _lerp(self.rest, n[2], k, bow=0.12), 1.0, k > 0
        if n is None or n[0] > self.exit_by:             # leaving at the end
            k = ease((t - p[1]) / 0.55)
            return _lerp(p[3], self.rest, k, bow=-0.1), 1.0, k < 1
        gap = n[0] - p[1]
        if gap <= 1.5:                                   # travel to the next element, pen lifted
            k = ease((t - p[1]) / max(1e-3, gap))
            return _lerp(p[3], n[2], k, bow=0.18), math.sin(math.pi * min(1, k)) * 0.9 + 0.1, True
        if t - p[1] < 0.55:                              # long gap: leave the frame ...
            k = ease((t - p[1]) / 0.55)
            return _lerp(p[3], self.rest, k, bow=-0.1), 1.0, True
        if n[0] - t < 0.65:                              # ... and come back
            k = ease(1 - (n[0] - t) / 0.65)
            return _lerp(self.rest, n[2], k, bow=0.12), 1.0, True
        return self.rest, 1.0, False


def _lerp(a, b, k, bow=0.0):
    x = a[0] + (b[0] - a[0]) * k
    y = a[1] + (b[1] - a[1]) * k
    # curved travel: offset perpendicular to the segment, max at the middle
    dx, dy = b[0] - a[0], b[1] - a[1]
    off = bow * math.sin(math.pi * k)
    return (x - dy * off, y + dx * off)


def render_scene(scene, style, W, H, fps, out_dir, scene_index=0, is_last=False, progress=None):
    os.makedirs(out_dir, exist_ok=True)
    C = style["colors"]
    M = style["motion"]
    els, meta = build_scene(scene, style, W, H, scene_index)
    f0, f1 = frame_range(scene, fps)
    n = f1 - f0
    dur = n / fps
    slide = 0.0 if is_last else M["transition"]["slide_up_duration_s"]
    slide_start = dur - slide
    hand = HandSprite(min(W, H))
    path = HandPath(els, W, H, dur, exit_by=slide_start - 0.15)

    paper = Image.new("RGBA", (W, H), hex2rgb(C["paper_bg"]) + (255,))
    border = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    bw = max(2, round(M["style_metrics"]["frame_border_px_at_360"] * min(W, H) / 360))
    ImageDraw.Draw(border).rectangle([0, 0, W - 1, H - 1], outline=hex2rgb(C["frame_border"]) + (255,), width=bw)
    sketch_rgb = hex2rgb(M["draw_on"]["sketch_line_color"])
    ink_rgb = hex2rgb(C["outline"])

    committed = paper.copy()
    done = set()

    def recommit():
        nonlocal committed
        committed = paper.copy()
        for e in els:
            if e.name in done:
                composite_clipped(committed, Image.fromarray(e.rgba), e.x, e.y)

    mp4 = os.path.join(out_dir, "scene.mp4")
    ff = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                           "-r", str(fps), "-i", "-", *X264, "-r", str(fps), mp4], stdin=subprocess.PIPE)
    sx = sy = None
    lift_s = 1.0
    final_canvas = None
    timeline = []
    for i in range(n):
        t = i / fps
        tt = min(t, slide_start - 1e-3) if slide > 0 else t
        newly = [e for e in els if e.name not in done and tt >= e.end]
        if newly:
            done.update(e.name for e in newly)
            recommit()
        frame = committed.copy()
        pen_now = None
        for e in els:
            if e.name in done or tt < e.start:
                continue
            patch, fin, pen, down = e.layer(tt, sketch_rgb, ink_rgb)
            if patch is not None:
                composite_clipped(frame, Image.fromarray(patch), e.x, e.y)
            if pen is not None and e.uses_hand():
                pen_now = (pen, down)
        if t >= slide_start and slide > 0:
            if final_canvas is None:
                final_canvas = committed.copy()
            u = (t - slide_start) / slide
            off = int(H * min(1.0, u) ** M["transition"]["ease_in_power"])
            moved = paper.copy()
            composite_clipped(moved, frame, 0, -off)
            frame = moved
        else:
            (tx, ty), lift, vis = path.target(t, pen_now)
            if sx is None:
                sx, sy = tx, ty
            # light low-pass filter: smooth but never lagging more than a few px while drawing
            a = 0.75 if pen_now is not None else 0.45
            sx, sy = sx + (tx - sx) * a, sy + (ty - sy) * a
            lift_s += (lift - lift_s) * 0.35
            if pen_now is not None:                      # keep tip glued to the line, inside the paper
                sx, sy = tx * 0.7 + sx * 0.3, ty * 0.7 + sy * 0.3
                sx = min(max(sx, bw + 2), W - bw - 3)
                sy = min(max(sy, bw + 2), H - bw - 3)
            if sx < W + 50 and sy < H + 50:
                hand.draw(frame, (sx, sy), wrist_angle(sx, sy, W, H, t), lift_s)
            timeline.append({"t": round(t, 3), "hand": [round(sx), round(sy)], "drawing": pen_now is not None})
        composite_clipped(frame, border, 0, 0)
        ff.stdin.write(frame.convert("RGB").tobytes())
        if progress and i % 12 == 0:
            progress(i / n)
    ff.stdin.close()
    ff.wait()
    if final_canvas is None:
        final_canvas = committed
    fc = final_canvas.copy()
    composite_clipped(fc, border, 0, 0)
    fc.convert("RGB").save(os.path.join(out_dir, "preview.png"))
    fc.convert("RGB").resize((W // 4, H // 4)).save(os.path.join(out_dir, "thumb.png"))
    info = {"frames": n, "fps": fps, "start": scene["start"], "end": scene["end"],
            "elements": [{"name": e.name, "start": round(e.start, 2), "end": round(e.end, 2), "mode": e.mode}
                         for e in els]}
    json.dump(info, open(os.path.join(out_dir, "render.json"), "w"), indent=1)
    return info


def export_final(scene_mp4s, voice_wav, out_mp4, fps):
    lst = out_mp4 + ".txt"
    with open(lst, "w") as f:
        for p in scene_mp4s:
            f.write(f"file '{os.path.abspath(p)}'\n")
    tmp = out_mp4 + ".video.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", tmp],
                   check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", tmp, "-i", voice_wav, "-map", "0:v", "-map", "1:a",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-shortest",
                    "-movflags", "+faststart", out_mp4], check=True)
    os.remove(tmp)
    os.remove(lst)
    return out_mp4
