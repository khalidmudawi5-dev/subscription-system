"""Draw-on engine.

Every visual element is an RGBA image + an ink mask (its lines). To animate it the
way a hand really draws:
  1. the ink mask is skeletonised -> centre-lines of every stroke
  2. the skeleton is walked into ordered pen strokes (continue in the current
     direction, then lift the pen to the nearest unfinished line)
  3. every skeleton pixel gets a time; every ink pixel inherits the time of its
     nearest skeleton pixel  -> "reveal map" R (0..1)
  4. at progress p the visible ink is R <= p, and the pencil tip is exactly at
     the skeleton point with time p (so hand and line never drift apart)
  5. colour phase: a soft diagonal fill sweeps the element (hand follows it)
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from scipy import ndimage as ndi
from skimage.morphology import skeletonize

N8 = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]


def order_strokes(skel: np.ndarray, mode: str = "ttb", min_len: int = 3):
    """Return list of strokes, each an (n,2) int array of (y,x) skeleton points, in drawing order."""
    ys, xs = np.nonzero(skel)
    if len(ys) == 0:
        return []
    n = len(ys)
    idx = -np.ones(skel.shape, np.int64)
    idx[ys, xs] = np.arange(n)
    H, W = skel.shape
    # neighbour table
    nb = -np.ones((n, 8), np.int64)
    for k, (dy, dx) in enumerate(N8):
        yy, xx = ys + dy, xs + dx
        ok = (yy >= 0) & (yy < H) & (xx >= 0) & (xx < W)
        nb[ok, k] = idx[yy[ok], xx[ok]]
    deg = (nb >= 0).sum(1)
    visited = np.zeros(n, bool)

    comp, ncomp = ndi.label(skel, structure=np.ones((3, 3)))
    comp_of = comp[ys, xs]
    comp_size = np.bincount(comp_of)

    strokes = []
    pen = None

    def start_score(cand):
        if mode == "rtl":
            return -xs[cand] * 1.0 + ys[cand] * 0.15
        return ys[cand] * 1.0 + xs[cand] * 0.25

    while not visited.all():
        rem = np.nonzero(~visited)[0]
        if pen is None:
            cand = rem
            # prefer endpoints of big components
            first = cand[np.argmin(start_score(cand))]
            s = first
        else:
            py, px = pen
            d2 = (ys[rem] - py) ** 2 + (xs[rem] - px) ** 2
            if mode == "rtl":
                # writing: never jump far to the right of where we are (words go right->left),
                # small dots/marks of the current word are allowed
                small = comp_size[comp_of[rem]] < 45          # dots, hamza, short marks
                right_jump = (xs[rem] > px + 25) & ~(small & (xs[rem] < px + 160))
                d2 = d2 + np.where(right_jump, 4e6, 0) + np.maximum(0, px - xs[rem] - 60) ** 2 * 0.3
            s = rem[np.argmin(d2)]
            # if s is in the middle of a line, try to begin from an endpoint of that run instead
            if deg[s] == 2 and pen is not None:
                pass
        path = [s]
        visited[s] = True
        dirv = None
        cur = s
        while True:
            cands = [c for c in nb[cur] if c >= 0 and not visited[c]]
            if not cands:
                break
            if dirv is None or len(cands) == 1:
                nxt = cands[0] if dirv is None else cands[0]
                if dirv is None and len(cands) > 1:
                    # start heading in the "natural" direction
                    nxt = min(cands, key=lambda c: start_score(np.array([c]))[0])
            else:
                def turn(c):
                    v = (ys[c] - ys[cur], xs[c] - xs[cur])
                    return -(v[0] * dirv[0] + v[1] * dirv[1]) / (math.hypot(*v) * math.hypot(*dirv) + 1e-9)
                nxt = min(cands, key=turn)
            dirv = (ys[nxt] - ys[cur] + (dirv[0] * 0.6 if dirv else 0), xs[nxt] - xs[cur] + (dirv[1] * 0.6 if dirv else 0))
            visited[nxt] = True
            path.append(nxt)
            cur = nxt
        if len(path) >= min_len or comp_size[comp_of[s]] < min_len * 2:
            strokes.append(np.stack([ys[path], xs[path]], 1))
        pen = (ys[cur], xs[cur])
    return strokes


@dataclass
class DrawPlan:
    reveal: np.ndarray            # float32 HxW, time 0..1 for ink pixels, inf elsewhere
    pen_t: np.ndarray             # (m,) times 0..1
    pen_xy: np.ndarray            # (m,2) x,y local coords
    pen_down: np.ndarray          # (m,) bool (False while travelling between strokes)


def plan_draw(ink: np.ndarray, mode: str = "ttb", lift_cost_px: float = 60.0, max_points: int = 4000) -> DrawPlan:
    H, W = ink.shape
    if not ink.any():
        return DrawPlan(np.full((H, W), np.inf, np.float32), np.array([0.0, 1.0]),
                        np.array([[W / 2, H / 2], [W / 2, H / 2]]), np.array([False, False]))
    skel = skeletonize(ink)
    strokes = order_strokes(skel, mode)
    # time budget: drawn length + a fixed cost per pen lift (travel)
    seg_len = [max(1.0, len(s)) for s in strokes]
    lifts = []
    for a, b in zip(strokes[:-1], strokes[1:]):
        lifts.append(min(lift_cost_px * 2, lift_cost_px * 0.4 + 0.25 * math.hypot(*(a[-1] - b[0]))))
    total = sum(seg_len) + sum(lifts)
    t = 0.0
    tmap = np.full((H, W), np.inf, np.float32)
    pts_t, pts_xy, pts_down = [], [], []
    for i, s in enumerate(strokes):
        L = seg_len[i]
        ts = (t + np.arange(len(s)) / max(1, len(s) - 1) * L) / total if len(s) > 1 else np.array([t / total])
        tmap[s[:, 0], s[:, 1]] = ts
        step = max(1, len(s) // 60)
        sel = list(range(0, len(s), step)) + [len(s) - 1]
        pts_t += list(ts[sel]); pts_xy += [(s[j, 1], s[j, 0]) for j in sel]; pts_down += [True] * len(sel)
        t += L
        if i < len(lifts):
            t += lifts[i]
            pts_t.append(t / total); pts_xy.append((strokes[i + 1][0, 1], strokes[i + 1][0, 0])); pts_down.append(False)
    # inherit times to every ink pixel from its nearest skeleton pixel
    known = np.isfinite(tmap)
    _, (iy, ix) = ndi.distance_transform_edt(~known, return_indices=True)
    reveal = np.where(ink, tmap[iy, ix], np.inf).astype(np.float32)
    order = np.argsort(pts_t, kind="stable")
    return DrawPlan(reveal, np.asarray(pts_t)[order], np.asarray(pts_xy, float)[order], np.asarray(pts_down)[order])


def pen_at(plan: DrawPlan, p: float):
    """pencil tip (x,y) and pen-down flag at progress p"""
    t = plan.pen_t
    if p <= t[0]:
        return plan.pen_xy[0], bool(plan.pen_down[0])
    if p >= t[-1]:
        return plan.pen_xy[-1], False
    j = int(np.searchsorted(t, p))
    a, b = j - 1, j
    f = (p - t[a]) / max(1e-9, t[b] - t[a])
    xy = plan.pen_xy[a] * (1 - f) + plan.pen_xy[b] * f
    return xy, bool(plan.pen_down[b])


def fill_map(alpha: np.ndarray, bands: int = 3):
    """colour-phase order: zig-zag diagonal bands (like quick shading strokes)."""
    H, W = alpha.shape
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    u = (yy / max(1, H - 1)) * 0.8 + (xx / max(1, W - 1)) * 0.2          # mostly top -> bottom
    b = np.minimum(bands - 1, (u * bands).astype(np.int32))
    v = xx / max(1, W - 1)
    v = np.where(b % 2 == 0, v, 1 - v)
    return ((b + v) / bands).astype(np.float32)


def fill_pen(alpha_shape, p: float, bands: int = 3, alpha=None):
    H, W = alpha_shape
    q = min(0.9999, max(0.0, p)) * bands
    b = int(q)
    f = q - b
    x = f * (W - 1) if b % 2 == 0 else (1 - f) * (W - 1)
    y = (b + 0.5) / bands * (H - 1)
    if alpha is not None:
        # keep the pencil on the shape: nearest opaque pixel on this row band
        row = alpha[int(y)]
        xs = np.nonzero(row)[0]
        if len(xs):
            x = float(np.clip(x, xs.min(), xs.max()))
    return np.array([x, y])


@dataclass
class Element:
    name: str
    rgba: np.ndarray                     # final look (HxWx4 uint8)
    ink: np.ndarray                      # HxW bool
    x: int                               # top-left on canvas
    y: int
    mode: str = "draw"                   # draw | write | fade
    order: str = "ttb"                   # ttb | rtl
    start: float = 0.0                   # seconds (scene-relative)
    sketch: float = 1.0                  # duration of sketch/write phase
    color: float = 0.35                  # duration of colour phase (draw only)
    meta: dict = field(default_factory=dict)
    plan: DrawPlan | None = None
    fmap: np.ndarray | None = None

    @property
    def end(self):
        return self.start + self.sketch + (self.color if self.mode == "draw" else 0.0)

    @property
    def size(self):
        return self.rgba.shape[1], self.rgba.shape[0]

    def prepare(self):
        if self.mode in ("draw", "write") and self.plan is None:
            self.plan = plan_draw(self.ink, self.order)
        if self.mode == "draw" and self.fmap is None:
            self.fmap = fill_map(self.rgba[..., 3] > 0, bands=max(2, min(4, self.rgba.shape[0] // 220)))
        return self

    def uses_hand(self):
        return self.mode in ("draw", "write")

    # ----------------------------------------------------------------- state at time t
    def layer(self, t: float, sketch_rgb, ink_rgb):
        """RGBA patch (same size as rgba) at scene time t, or None if not started.
        Returns (patch, finished, pen_xy_global|None, pen_down)."""
        if t < self.start:
            return None, False, None, False
        if t >= self.end:
            return self.rgba, True, None, False
        H, W = self.rgba.shape[:2]
        out = np.zeros((H, W, 4), np.uint8)
        if self.mode == "fade":
            a = (t - self.start) / max(1e-6, self.sketch)
            out[...] = self.rgba
            out[..., 3] = (self.rgba[..., 3] * min(1, a)).astype(np.uint8)
            return out, False, None, False
        p = (t - self.start) / max(1e-6, self.sketch)
        if p < 1.0:
            vis = self.plan.reveal <= p
            if self.mode == "write":
                out[vis] = self.rgba[vis]
            else:
                out[vis, :3] = sketch_rgb
                out[vis, 3] = (self.rgba[vis, 3].astype(np.float32) * 0.85).astype(np.uint8)
            xy, down = pen_at(self.plan, p)
            return out, False, (xy[0] + self.x, xy[1] + self.y), down
        # colour phase
        q = (t - self.start - self.sketch) / max(1e-6, self.color)
        out[self.ink, :3] = sketch_rgb
        out[self.ink, 3] = (self.rgba[self.ink, 3].astype(np.float32) * 0.85).astype(np.uint8)
        a = np.clip((q * 1.08 - self.fmap) / 0.08, 0, 1)
        a = (a * (self.rgba[..., 3] > 0))
        col = self.rgba.astype(np.float32)
        base = out.astype(np.float32)
        alpha_c = a[..., None]
        mixed = base * (1 - alpha_c) + col * alpha_c
        mixed[..., 3] = np.maximum(base[..., 3], col[..., 3] * a)
        xy = fill_pen((H, W), q, bands=max(2, min(4, H // 220)), alpha=self.rgba[..., 3] > 0)
        return mixed.astype(np.uint8), False, (xy[0] + self.x, xy[1] + self.y), True
