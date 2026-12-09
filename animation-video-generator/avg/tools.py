"""Small command-line tools used by the Claude Skills (one per job, all deterministic, no network).

    python3 -m avg.tools words     <project> [--from S] [--to E]      timed words (for directing scenes)
    python3 -m avg.tools sentences <project>                          timed sentences
    python3 -m avg.tools icon-search "<meaning>" [-k 8]               OpenMoji/concept icons by meaning (AR/EN)
    python3 -m avg.tools resolve   <project>                          fill item times from quotes, icons from visuals
    python3 -m avg.tools prompts   <project>                          image prompts per scene/item -> prompts.md/json
    python3 -m avg.tools still     <project> [--scene N ...]          final-layout PNG per scene (no video)
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import numpy as np

from .pipeline import Project


def _project(name):
    p = Project(name)
    if not os.path.exists(p.meta_path):
        sys.exit(f"no project '{name}' (expected {p.meta_path})")
    return p


# ---------------------------------------------------------------- words / sentences
def cmd_words(a):
    tr = _project(a.project).load("transcript.json")
    for i, w in enumerate(tr["words"]):
        if a.start is not None and w["e"] < a.start:
            continue
        if a.end is not None and w["s"] > a.end:
            break
        print(f'{i:4d} {w["s"]:7.2f} {w["e"]:7.2f}  {w["w"]}')


def cmd_sentences(a):
    tr = _project(a.project).load("transcript.json")
    print(f'language={tr["language"]} duration={tr["duration"]}s words={len(tr["words"])}')
    for s in tr["sentences"]:
        print(f'[{s["id"]:3d}] {s["start"]:7.2f} -> {s["end"]:7.2f}  {s["text"]}')


# ---------------------------------------------------------------- icons
def cmd_icon_search(a):
    from . import library, nlp
    for r in library.search(nlp.embed([a.query])[0], k=a.k):
        print(f'{r["hex"]:12s} {r["score"]:.3f} {r["src"]:8s} {r["name"]}')


def resolve(p: Project, verbose=True):
    """storyboard items written by the director may carry `quote` (exact spoken words) instead of `at`,
    and `visual` (what to draw) instead of `icon`. Fill the missing fields deterministically."""
    from . import library, nlp
    from .align import locate
    sb = p.load("storyboard.json")
    tr = p.load("transcript.json")
    words = tr["words"]
    cons = {c["id"]: c for c in library.concepts()}
    changed = 0
    for sc in sb["scenes"]:
        sw = [(i, w) for i, w in enumerate(words) if sc["start"] - 0.05 <= w["s"] < sc["end"]]
        if not sc.get("text"):
            sc["text"] = " ".join(w["w"] for _, w in sw)
        used = set()
        for it in sc.get("items", []):
            if it.get("at") is None and it.get("quote"):
                k, conf = locate(it["quote"], [w["w"] for _, w in sw])
                if k is None or conf < 0.55:
                    print(f'  ! scene {sc["id"]}: quote not found in speech: "{it["quote"]}"')
                    continue
                it["at"] = round(sw[k][1]["s"], 3)
                it["quote_match"] = round(conf, 2)
                changed += 1
            if not it.get("icon"):
                c = cons.get(it.get("concept", ""))
                q = " ".join(x for x in (it.get("visual"), it.get("label")) if x)
                cands = library.search(nlp.embed([q or it.get("concept", "")])[0], k=6, exclude=used)
                if c:
                    it["icon"] = c["icon"]
                else:
                    it["icon"], it["concept"] = cands[0]["hex"], cands[0]["name"]
                it["alternatives"] = [{"icon": x["hex"], "concept": x["name"]} for x in cands if x["hex"] != it["icon"]][:5]
                changed += 1
            used.add(it.get("icon"))
        sc["items"] = sorted([i for i in sc.get("items", []) if i.get("at") is not None], key=lambda i: i["at"])
        sc.setdefault("hero", {"show": True})
        sc.setdefault("title", {"text": ""})
    p.save("storyboard.json", sb)
    if verbose:
        print(f"resolved {changed} fields")
    return sb


def cmd_resolve(a):
    resolve(_project(a.project))


# ---------------------------------------------------------------- prompts
POSE_DESC = {
    "BlazerPantsWB": "standing upright, arms relaxed", "PointingFingerWB": "standing, pointing up with index finger",
    "CrossedArmsWB": "standing with arms crossed", "RestingWB": "standing, resting hands on hips",
    "WalkingWB": "walking forward confidently", "EasingWB": "relaxed standing, easing", "ShirtPantsWB": "standing casually",
    "HandsBackWB": "standing with hands behind the back", "MediumWB": "crouching tiredly, elbows on knees",
    "ClosedLegWB": "sitting with legs closed",
}
def build_prompts(p: Project):
    """text prompts for every visual in the storyboard, from prompts/prompts.json (phase-1 identity).
    They are for OPTIONAL external image generators; the default engine draws from free local assets."""
    from .config import ROOT
    tpl = json.load(open(os.path.join(ROOT, "prompts", "prompts.json"), encoding="utf-8"))
    core, neg = tpl["style_core"], tpl["negative"]
    T = tpl["templates"]
    sb = p.load("storyboard.json")
    out = []
    for sc in sb["scenes"]:
        hero = sc.get("hero", {})
        entry = {"scene": sc["id"], "title": sc["title"]["text"], "items": []}
        if hero.get("show", True):
            entry["hero"] = T["hero_character"].replace("{STYLE_CORE}", core).format(
                gender="male", age="35", hair_description="short curly hair and full beard", outfit="suit",
                pose=POSE_DESC.get(hero.get("pose"), hero.get("pose") or "standing"),
                emotion=sc.get("emotion", "calm"))
        for it in sc.get("items", []):
            obj = it.get("visual") or it.get("concept") or it.get("label")
            entry["items"].append({"label": it.get("label"), "at": it.get("at"),
                                   "prompt": T["icon"].replace("{STYLE_CORE}", core).format(object=obj)})
        entry["negative"] = neg
        out.append(entry)
    p.save("prompts.json", out)
    md = ["# Image prompts (optional external generators — free local assets are used by default)\n",
          f"Negative prompt for all: `{neg}`\n"]
    for e in out:
        md.append(f'\n## Scene {e["scene"]} — {e["title"]}\n')
        if e.get("hero"):
            md.append(f'- **hero**: {e["hero"]}')
        for it in e["items"]:
            md.append(f'- **{it["label"]}** (@{it["at"]}s): {it["prompt"]}')
    open(p.path("prompts.md"), "w", encoding="utf-8").write("\n".join(md) + "\n")
    return out


def cmd_prompts(a):
    p = _project(a.project)
    build_prompts(p)
    print("wrote", p.path("prompts.md"), "and prompts.json")


# ---------------------------------------------------------------- stills
def still(p: Project, sid: int, out_png: str | None = None):
    """the scene's final composition (every element fully drawn) - for reviewing illustrations fast."""
    from PIL import Image, ImageDraw

    from .config import hex2rgb, load_style
    from .scene import build_scene
    m = p.meta
    st = load_style(m.get("style", "reference"))
    sb = p.load("storyboard.json")
    sc = next(s for s in sb["scenes"] if s["id"] == sid)
    W, H = m["width"], m["height"]
    C, M = st["colors"], st["motion"]
    els, _ = build_scene(sc, st, W, H, scene_index=sb["scenes"].index(sc))
    img = Image.new("RGBA", (W, H), hex2rgb(C["paper_bg"]) + (255,))
    for e in els:
        img.alpha_composite(Image.fromarray(e.rgba), (max(0, int(e.x)), max(0, int(e.y))))
    bw = max(2, round(M["style_metrics"]["frame_border_px_at_360"] * min(W, H) / 360))
    ImageDraw.Draw(img).rectangle([0, 0, W - 1, H - 1], outline=hex2rgb(C["frame_border"]) + (255,), width=bw)
    out_png = out_png or os.path.join(p.scene_dir(sid), "still.png")
    os.makedirs(os.path.dirname(out_png), exist_ok=True)
    img.convert("RGB").save(out_png)
    return out_png


def cmd_still(a):
    p = _project(a.project)
    ids = a.scene or [s["id"] for s in p.load("storyboard.json")["scenes"]]
    for sid in ids:
        print(still(p, sid))


def main():
    ap = argparse.ArgumentParser(prog="python3 -m avg.tools")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("words"); s.add_argument("project")
    s.add_argument("--from", dest="start", type=float); s.add_argument("--to", dest="end", type=float)
    s.set_defaults(fn=cmd_words)
    s = sub.add_parser("sentences"); s.add_argument("project"); s.set_defaults(fn=cmd_sentences)
    s = sub.add_parser("icon-search"); s.add_argument("query"); s.add_argument("-k", type=int, default=8)
    s.set_defaults(fn=cmd_icon_search)
    s = sub.add_parser("resolve"); s.add_argument("project"); s.set_defaults(fn=cmd_resolve)
    s = sub.add_parser("prompts"); s.add_argument("project"); s.set_defaults(fn=cmd_prompts)
    s = sub.add_parser("still"); s.add_argument("project"); s.add_argument("--scene", type=int, nargs="*")
    s.set_defaults(fn=cmd_still)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
