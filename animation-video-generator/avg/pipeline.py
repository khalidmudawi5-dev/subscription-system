"""Project pipeline + CLI.

  python3 -m avg.pipeline all     <project> <audio.mp3|wav> [--size 1080x1080] [--style reference]
  python3 -m avg.pipeline analyze <project>        # loudness-matched voice + transcript
  python3 -m avg.pipeline plan    <project>        # storyboard.json
  python3 -m avg.pipeline render  <project> [--scene N ...]
  python3 -m avg.pipeline export  <project>        # final.mp4

Every scene lives in projects/<name>/scenes/scene_NN/ (scene.mp4, preview.png,
render.json), so one scene can be edited and re-rendered without touching the others.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import time

from .config import ROOT, load_style

PROJECTS = os.path.join(ROOT, "projects")
_RENDER_SOURCES = ["avg/scene.py", "avg/render.py", "avg/drawing.py", "avg/hand.py", "avg/characters.py",
                   "avg/library.py", "avg/text.py", "assets/hand/hand_pencil.svg", "style/poses.json",
                   "style/cast.json"]


def render_code_version():
    """hash of everything that changes how a scene looks -> cached scenes re-render after an upgrade"""
    h = hashlib.md5()
    for f in _RENDER_SOURCES:
        p = os.path.join(ROOT, f)
        if os.path.exists(p):
            h.update(open(p, "rb").read())
    return h.hexdigest()[:12]


class Project:
    def __init__(self, name):
        self.name = name
        self.dir = os.path.join(PROJECTS, name)
        self.meta_path = os.path.join(self.dir, "project.json")

    # ---------------------------------------------------------------- state
    @property
    def meta(self):
        return json.load(open(self.meta_path, encoding="utf-8")) if os.path.exists(self.meta_path) else {}

    def save_meta(self, **kw):
        m = self.meta
        m.update(kw)
        os.makedirs(self.dir, exist_ok=True)
        json.dump(m, open(self.meta_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        return m

    def path(self, *p):
        return os.path.join(self.dir, *p)

    def load(self, fn):
        p = self.path(fn)
        return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else None

    def save(self, fn, data):
        json.dump(data, open(self.path(fn), "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    def scene_dir(self, sid):
        return self.path("scenes", f"scene_{int(sid):02d}")

    def log(self, msg):
        with open(self.path("log.txt"), "a", encoding="utf-8") as f:
            f.write(time.strftime("%H:%M:%S ") + msg + "\n")

    # ---------------------------------------------------------------- steps
    def create(self, audio_path, size="1080x1080", style="reference", fps=24):
        os.makedirs(self.dir, exist_ok=True)
        ext = os.path.splitext(audio_path)[1].lower() or ".wav"
        if ext not in (".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"):
            raise ValueError("unsupported audio type: " + ext)
        dst = self.path("input" + ext)
        if os.path.abspath(audio_path) != os.path.abspath(dst):
            shutil.copyfile(audio_path, dst)
        W, H = [int(v) for v in size.lower().split("x")]
        return self.save_meta(name=self.name, input=os.path.basename(dst), width=W, height=H, fps=fps, style=style,
                              status="created", created=time.strftime("%Y-%m-%d %H:%M"))

    def analyze(self, progress=None):
        from .audio import prepare_master
        from .transcribe import transcribe
        m = self.meta
        self.save_meta(status="analyzing")
        loud = prepare_master(self.path(m["input"]), self.path("voice_master.wav"))
        self.log(f"audio master: {loud}")
        tr = transcribe(self.path(m["input"]), progress=progress)
        self.save("transcript.json", tr)
        self.log(f"transcript: {len(tr['words'])} words, {len(tr['sentences'])} sentences, lang={tr['language']}")
        return self.save_meta(status="analyzed", loudness=loud, language=tr["language"], duration=tr["duration"])

    def plan(self):
        from .planner import plan
        st = load_style(self.meta.get("style", "reference"))
        sb = plan(self.load("transcript.json"), st)
        self.save("storyboard.json", sb)
        self.log(f"storyboard: {len(sb['scenes'])} scenes")
        return self.save_meta(status="planned", scenes=len(sb["scenes"]))

    def scene_hash(self, sc, W, H, fps, style):
        return hashlib.md5(json.dumps([sc, W, H, fps, style, render_code_version()], sort_keys=True, ensure_ascii=False).encode()).hexdigest()

    def render(self, scene_ids=None, force=False, progress=None, skip_qa=False):
        from .qa import is_approved
        from .render import render_scene
        if not skip_qa and not is_approved(self):
            raise PermissionError("content review gate: the current storyboard is not approved. Run "
                                  "`python3 -m avg.qa content " + self.name + "`, fix the errors, review, then approve "
                                  "with --approve (or pass --skip-qa).")
        m = self.meta
        st = load_style(m.get("style", "reference"))
        sb = self.load("storyboard.json")
        W, H, fps = m["width"], m["height"], m["fps"]
        scenes = sb["scenes"]
        todo = [s for s in scenes if scene_ids is None or s["id"] in scene_ids]
        self.save_meta(status="rendering")
        for k, sc in enumerate(scenes):
            if sc not in todo:
                continue
            d = self.scene_dir(sc["id"])
            h = self.scene_hash(sc, W, H, fps, m.get("style"))
            info_p = os.path.join(d, "render.json")
            if not force and os.path.exists(os.path.join(d, "scene.mp4")) and os.path.exists(info_p) \
                    and json.load(open(info_p)).get("hash") == h:
                continue
            t0 = time.time()
            cb = (lambda p, k=k: progress((k + p) / len(scenes))) if progress else None
            info = render_scene(sc, st, W, H, fps, d, scene_index=k, is_last=(k == len(scenes) - 1), progress=cb)
            info["hash"] = h
            info["render_seconds"] = round(time.time() - t0, 1)
            json.dump(info, open(info_p, "w"), indent=1)
            self.log(f"scene {sc['id']} rendered in {info['render_seconds']}s")
        return self.save_meta(status="rendered")

    def export(self):
        from .render import export_final
        m = self.meta
        sb = self.load("storyboard.json")
        mp4s = [os.path.join(self.scene_dir(s["id"]), "scene.mp4") for s in sb["scenes"]]
        out = self.path("final.mp4")
        export_final(mp4s, self.path("voice_master.wav"), out, m["fps"])
        shutil.copyfile(os.path.join(ROOT, "CREDITS.md"), self.path("CREDITS.md"))
        self.log("exported final.mp4")
        return self.save_meta(status="exported", final="final.mp4", exported=time.strftime("%Y-%m-%d %H:%M"))

    def prepare(self, progress=None):
        """analysis + automatic storyboard draft, then STOP for the content review (quality gate)."""
        from .qa import content
        self.analyze(progress=(lambda p: progress(0.9 * p)) if progress else None)
        self.plan()
        res = content(self)
        self.log(f"content QA: {len(res['errors'])} errors, {len(res['warnings'])} warnings - awaiting review")
        if progress:
            progress(1.0)
        return self.save_meta(status="awaiting_review")

    def produce(self, progress=None, skip_qa=False):
        """render (only after approval) + export."""
        self.render(progress=(lambda p: progress(0.97 * p)) if progress else None, skip_qa=skip_qa)
        self.export()
        if progress:
            progress(1.0)
        return self.meta

    def run_all(self, progress=None, skip_qa=False):
        """prepare; produce only if the storyboard is already approved (or skip_qa)."""
        from .qa import is_approved
        self.prepare(progress=(lambda p: progress(0.4 * p)) if progress else None)
        if skip_qa or is_approved(self):
            self.produce(progress=(lambda p: progress(0.4 + 0.6 * p)) if progress else None, skip_qa=skip_qa)
        return self.meta


def main():
    ap = argparse.ArgumentParser(prog="python3 -m avg.pipeline")
    ap.add_argument("cmd", choices=["create", "analyze", "plan", "prepare", "render", "export", "produce", "all"],
                    help="create: new project from audio | analyze: loudness master + transcript | "
                         "plan: automatic storyboard draft | prepare: create+analyze+plan, then stop for review | "
                         "render: scenes (needs approved storyboard) | export: final.mp4 | produce: render+export")
    ap.add_argument("project")
    ap.add_argument("audio", nargs="?")
    ap.add_argument("--size", default="1080x1080")
    ap.add_argument("--style", default="reference")
    ap.add_argument("--fps", type=int, default=24)
    ap.add_argument("--scene", type=int, nargs="*")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--skip-qa", action="store_true", help="bypass the content review gate (not recommended)")
    a = ap.parse_args()
    p = Project(a.project)
    prog = lambda x: print(f"\r{a.cmd}: {x * 100:5.1f}%", end="", flush=True)
    if a.cmd in ("create", "prepare", "all") and a.audio:
        p.create(a.audio, a.size, a.style, a.fps)
    try:
        if a.cmd == "create":
            pass
        elif a.cmd == "prepare":
            p.prepare(progress=prog)
        elif a.cmd == "all":
            p.run_all(progress=prog, skip_qa=a.skip_qa)
        elif a.cmd == "render":
            p.render(a.scene, force=a.force, progress=prog, skip_qa=a.skip_qa)
        elif a.cmd == "produce":
            p.produce(progress=prog, skip_qa=a.skip_qa)
        elif a.cmd == "analyze":
            p.analyze(progress=prog)
        else:
            getattr(p, a.cmd)()
    except PermissionError as e:
        print("\n" + str(e))
        raise SystemExit(2)
    print("\n", json.dumps(p.meta, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
