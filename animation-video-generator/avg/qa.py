"""Quality gates.

    python3 -m avg.qa content <project>                       check the storyboard (blocking errors + warnings)
    python3 -m avg.qa content <project> --approve --reviewer claude --note "..."
                                                              record approval (only possible with 0 errors)
    python3 -m avg.qa video   <project>                       check the exported MP4 (specs, loudness, sync,
                                                              black frames) + contact sheet for visual review

The render step refuses to start unless qa_content.json holds an approval for the CURRENT storyboard
(its hash). Any edit to storyboard.json therefore needs a new content review. Override: --skip-qa.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time

from .config import ROOT
from .pipeline import Project

TRAILING = set("""ثم و ف أن ان إن في من على إلى الى عن مع لكن بل أو او لأن لان حتى كي لكي الذي التي ما لا لم لن قد
عشان علشان and or but then the a an to of in on for that which with because so""".split())
FACES = {"Calm", "Smile", "SmileBig", "Explaining", "Concerned", "Tired", "Suspicious", "Serious", "Driven", "Cheeky",
         "Awe", "Hectic", "Solemn", "EyesClosed", "SmileLOL", "SmileTeethGap", "Old", "Blank", "Cute", "ConcernedFear",
         "Fear", "LovingGrin1", "LovingGrin2", "Contempt", "EatingHappy", "Rage", "VeryAngry", "AngryWithFang"}
ARABIC = re.compile(r"[\u0600-\u06FF]")
MAX_ITEMS = 6


def storyboard_hash(sb):
    return hashlib.md5(json.dumps(sb, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _words(t):
    return [w for w in re.split(r"\s+", t.strip()) if w]


def check_content(p: Project):
    """returns (errors, warnings, stats). Errors block production."""
    E, W = [], []
    sb, tr, m = p.load("storyboard.json"), p.load("transcript.json"), p.meta
    if not sb:
        return ["storyboard.json is missing - run the scene-segmentation / visual-script skills"], [], {}
    if not tr:
        E.append("transcript.json is missing - run the audio-transcription skill")
        return E, W, {}
    dur = tr["duration"]
    poses = {k for k, v in json.load(open(os.path.join(ROOT, "style", "poses.json"), encoding="utf-8")).items()
             if isinstance(v, dict) and v.get("seeds")}
    icons_dir = os.path.join(ROOT, "vendor", "openmoji", "color", "svg")
    lang_ar = (tr.get("language") or "").startswith("ar")
    scenes = sb.get("scenes", [])
    if not scenes:
        E.append("storyboard has no scenes")
    titles = []
    prev_icons = set()
    for k, sc in enumerate(scenes):
        tag = f"scene {sc.get('id', k + 1)}"
        s, e = sc.get("start"), sc.get("end")
        if s is None or e is None or e <= s:
            E.append(f"{tag}: invalid start/end ({s}, {e})")
            continue
        if k == 0 and abs(s) > 0.05:
            E.append(f"{tag}: the first scene must start at 0 (starts at {s})")
        if k > 0 and abs(s - scenes[k - 1]["end"]) > 0.05:
            E.append(f"{tag}: gap/overlap with the previous scene ({scenes[k - 1]['end']} -> {s})")
        if k == len(scenes) - 1 and abs(e - dur) > 0.15:
            E.append(f"{tag}: the last scene must end with the audio ({e} vs {dur})")
        d = e - s
        if d < 4:
            E.append(f"{tag}: too short ({d:.1f}s < 4s) - merge it with a neighbour")
        elif d < 8:
            W.append(f"{tag}: short scene ({d:.1f}s); the reference scenes are ~25s")
        if d > 40:
            W.append(f"{tag}: long scene ({d:.1f}s > 40s); consider splitting at a topic change")
        # title
        title = (sc.get("title") or {}).get("text", "").strip()
        if not title:
            E.append(f"{tag}: empty title")
        else:
            tw = _words(title)
            if len(tw) > 7 or len(title) > 45:
                E.append(f"{tag}: title too long ({len(tw)} words) - max ~5 words")
            if tw[-1] in TRAILING or tw[0] in TRAILING - {"و"}:
                W.append(f'{tag}: title "{title}" starts/ends with a function word - looks like a cut fragment')
            if lang_ar and not ARABIC.search(title):
                W.append(f'{tag}: title "{title}" is not in Arabic but the speech is')
            if title in titles:
                W.append(f'{tag}: title repeats an earlier scene')
            titles.append(title)
        # hero
        hero = sc.get("hero") or {}
        if hero.get("show", True):
            if hero.get("pose") and hero["pose"] not in poses:
                E.append(f'{tag}: unknown hero pose "{hero["pose"]}" (use one of {sorted(poses)})')
            if hero.get("face") and hero["face"] not in FACES:
                E.append(f'{tag}: unknown face "{hero["face"]}"')
        # items
        items = sc.get("items", [])
        if not items:
            W.append(f"{tag}: no illustrations - only the title will be drawn")
        if len(items) > MAX_ITEMS:
            E.append(f"{tag}: {len(items)} items > {MAX_ITEMS} slots - remove or move some")
        if items and d / max(1, len(items)) > 9:
            W.append(f"{tag}: sparse ({len(items)} items in {d:.0f}s); the reference adds an element every ~3-5s")
        last_at, icons = None, []
        for i, it in enumerate(items):
            itag = f"{tag} item {i + 1}"
            at = it.get("at")
            if at is None:
                E.append(f"{itag}: no time (at) - run `python3 -m avg.tools resolve`")
                continue
            if not (s - 0.01 <= at <= e - 0.8):
                E.append(f"{itag}: time {at} outside the scene ({s}..{e - 0.8:.2f})")
            if last_at is not None and at < last_at:
                E.append(f"{itag}: items are not in spoken order")
            elif last_at is not None and at - last_at < 1.2:
                W.append(f"{itag}: only {at - last_at:.1f}s after the previous item - will be delayed when drawn")
            last_at = at
            ic = it.get("icon")
            if not ic or not os.path.exists(os.path.join(icons_dir, ic + ".svg")):
                E.append(f"{itag}: icon {ic!r} not found")
            icons.append(ic)
            label = (it.get("label") or "").strip()
            if not label:
                W.append(f"{itag}: no caption")
            else:
                lw = _words(label)
                if len(lw) > 4:
                    E.append(f'{itag}: caption "{label}" too long ({len(lw)} words, max 3-4)')
                if lw[-1] in TRAILING or (lw[0] in TRAILING - {"و"}):
                    W.append(f'{itag}: caption "{label}" starts/ends with a function word - fragment?')
                if lang_ar and not ARABIC.search(label):
                    W.append(f'{itag}: caption "{label}" is not in Arabic but the speech is')
        dup = {x for x in icons if icons.count(x) > 1}
        if dup:
            W.append(f"{tag}: the same icon is used twice ({', '.join(sorted(dup))})")
        rep = prev_icons & set(icons)
        if rep:
            W.append(f"{tag}: icons repeated from the previous scene ({', '.join(sorted(rep))})")
        prev_icons = set(icons)
    if sb.get("director") == "heuristic":
        W.append("storyboard is an automatic draft (heuristic) - titles/captions/icons must be reviewed by the "
                 "visual-script skill before approval")
    stats = {"scenes": len(scenes), "items": sum(len(s.get("items", [])) for s in scenes), "duration": dur,
             "director": sb.get("director")}
    return E, W, stats


def content(p: Project, approve=False, reviewer=None, note=None):
    E, W, stats = check_content(p)
    sb = p.load("storyboard.json")
    res = {"checked": time.strftime("%Y-%m-%d %H:%M"), "storyboard_hash": storyboard_hash(sb) if sb else None,
           "errors": E, "warnings": W, "stats": stats, "approved": False}
    old = p.load("qa_content.json") or {}
    if approve:
        if E:
            print("cannot approve: fix the errors first")
        else:
            res.update(approved=True, reviewer=reviewer or "unknown", note=note or "",
                       approved_at=res["checked"])
    elif old.get("approved") and old.get("storyboard_hash") == res["storyboard_hash"]:
        res.update({k: old[k] for k in ("approved", "reviewer", "note", "approved_at") if k in old})
    p.save("qa_content.json", res)
    return res


def is_approved(p: Project):
    q, sb = p.load("qa_content.json"), p.load("storyboard.json")
    return bool(q and sb and q.get("approved") and q.get("storyboard_hash") == storyboard_hash(sb))


# ---------------------------------------------------------------- video
def _probe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                          "stream=codec_type,codec_name,width,height,r_frame_rate,sample_rate:format=duration",
                          "-of", "json", path], capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def _loudness(path):
    err = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", path, "-af", "ebur128=peak=true", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    i = re.findall(r"I:\s+(-?[\d.]+) LUFS", err)
    tp = re.findall(r"Peak:\s+(-?[\d.]+) dBFS", err)
    return (float(i[-1]) if i else None), (float(tp[-1]) if tp else None)


def _frame(path, t, size=270):
    import numpy as np
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{max(0, t):.3f}", "-i", path, "-frames:v", "1",
                          "-vf", f"scale={size}:{size}:force_original_aspect_ratio=decrease,pad={size}:{size}",
                          "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(size, size).astype(float) if len(raw) == size * size else None


def check_video(p: Project):
    import numpy as np
    from PIL import Image
    E, W, info = [], [], {}
    m, sb = p.meta, p.load("storyboard.json")
    f = p.path("final.mp4")
    if not os.path.exists(f):
        return ["final.mp4 not found - run the assembly-export skill"], W, info
    pr = _probe(f)
    v = next((s for s in pr["streams"] if s["codec_type"] == "video"), None)
    a = next((s for s in pr["streams"] if s["codec_type"] == "audio"), None)
    dur = float(pr["format"]["duration"])
    info.update(duration=dur)
    if not v:
        E.append("no video stream")
    else:
        info.update(video=f'{v["codec_name"]} {v["width"]}x{v["height"]} {v["r_frame_rate"]}')
        if (v["width"], v["height"]) != (m["width"], m["height"]):
            E.append(f'size {v["width"]}x{v["height"]} != project {m["width"]}x{m["height"]}')
        if v["r_frame_rate"] != f'{m["fps"]}/1':
            E.append(f'fps {v["r_frame_rate"]} != {m["fps"]}')
        if v["codec_name"] != "h264":
            W.append(f'video codec {v["codec_name"]} (h264 expected)')
    if not a:
        E.append("no audio stream")
    else:
        info.update(audio=f'{a["codec_name"]} {a["sample_rate"]}Hz')
    src = float(_probe(p.path("voice_master.wav"))["format"]["duration"])
    if abs(dur - src) > 0.15:
        E.append(f"video length {dur:.2f}s != voice length {src:.2f}s")
    I, TP = _loudness(f)
    info.update(loudness_lufs=I, true_peak_dbfs=TP)
    if I is None or abs(I + 16) > 1.0:
        W.append(f"integrated loudness {I} LUFS (target -16 ±1)")
    if TP is not None and TP > -1.0:
        W.append(f"true peak {TP} dBFS > -1")
    # black / frozen detection
    err = subprocess.run(["ffmpeg", "-hide_banner", "-i", f, "-vf", "blackdetect=d=0.3:pic_th=0.9", "-an", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    blacks = re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", err)
    if blacks:
        E.append(f"black segments: {blacks[:5]}")
    # sync: something must be drawn around each item's spoken time
    sync = []
    for sc in sb["scenes"]:
        for it in sc.get("items", []):
            t = float(it["at"])
            a0, a1 = _frame(f, t - 0.15), _frame(f, min(dur - 0.05, t + 1.6))
            if a0 is None or a1 is None:
                continue
            change = float(np.abs(a1 - a0).mean())
            sync.append({"scene": sc["id"], "label": it.get("label"), "at": t, "change": round(change, 2)})
            if change < 0.6:
                W.append(f'scene {sc["id"]} "{it.get("label")}": nothing visibly drawn within 1.6s of {t:.1f}s')
    info["sync"] = sync
    # contact sheet: 4 frames per scene (25/50/75/98 %)
    os.makedirs(p.path("qa"), exist_ok=True)
    rows = []
    for sc in sb["scenes"]:
        tiles = []
        for q in (0.25, 0.5, 0.75, 0.98):
            t = sc["start"] + (sc["end"] - sc["start"]) * q
            raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.3f}", "-i", f, "-frames:v", "1", "-vf",
                                  "scale=300:300:force_original_aspect_ratio=decrease,pad=300:300:color=white",
                                  "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
            if len(raw) == 300 * 300 * 3:
                tiles.append(np.frombuffer(raw, np.uint8).reshape(300, 300, 3))
        if tiles:
            rows.append(np.concatenate(tiles + [np.full((300, 300, 3), 255, np.uint8)] * (4 - len(tiles)), 1))
    if rows:
        Image.fromarray(np.concatenate(rows, 0)).save(p.path("qa", "contact_sheet.png"))
        info["contact_sheet"] = "qa/contact_sheet.png"
    return E, W, info


def video(p: Project):
    E, W, info = check_video(p)
    res = {"checked": time.strftime("%Y-%m-%d %H:%M"), "errors": E, "warnings": W, "info": info,
           "passed": not E}
    p.save("qa_video.json", res)
    return res


def _print(res):
    for k in ("stats", "info"):
        if k in res:
            print(json.dumps({x: y for x, y in res[k].items() if x != "sync"}, ensure_ascii=False))
    for e in res["errors"]:
        print("ERROR  ", e)
    for w in res["warnings"]:
        print("warning", w)
    if "approved" in res:
        print("APPROVED" if res["approved"] else ("NOT APPROVED" + (" - fix errors" if res["errors"] else
                                                                     " - review, then --approve")))
    else:
        print("PASSED" if res["passed"] else "FAILED")


def main():
    ap = argparse.ArgumentParser(prog="python3 -m avg.qa")
    ap.add_argument("kind", choices=["content", "video"])
    ap.add_argument("project")
    ap.add_argument("--approve", action="store_true")
    ap.add_argument("--reviewer")
    ap.add_argument("--note")
    a = ap.parse_args()
    p = Project(a.project)
    res = content(p, a.approve, a.reviewer, a.note) if a.kind == "content" else video(p)
    _print(res)
    sys.exit(1 if res["errors"] else 0)


if __name__ == "__main__":
    main()
