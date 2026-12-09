"""Simple local web UI for the animation video generator.

    python3 webui/app.py            -> http://127.0.0.1:8090

1 upload audio  2 choose saved visual identity  3 choose size  4 start
5 preview scenes  6 edit one scene + re-render it  7 export / download final MP4
Long jobs run in a background thread; the page polls /api/job/<project>.
"""
import json
import os
import re
import sys
import threading
import traceback

from flask import Flask, abort, jsonify, render_template, request, send_from_directory

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from avg.config import ROOT, list_styles, load_style  # noqa: E402
from avg.pipeline import PROJECTS, Project  # noqa: E402

app = Flask(__name__, template_folder="templates", static_folder="static")
app.config["MAX_CONTENT_LENGTH"] = 300 * 1024 * 1024
JOBS = {}
LOCK = threading.Lock()
FACES = ["Calm", "Smile", "SmileBig", "Explaining", "Concerned", "Tired", "Suspicious", "Serious", "Driven",
         "Cheeky", "Awe", "Hectic", "Solemn", "EyesClosed"]
SIZES = {"1080x1080": "مربع 1:1 (المرجع)", "1920x1080": "أفقي 16:9", "1080x1920": "عمودي 9:16"}


def safe_name(s):
    s = re.sub(r"[^\w\-]+", "_", s, flags=re.U).strip("_")
    return s[:60] or "project"


def run_job(name, label, fn):
    def progress(p):
        JOBS[name].update(progress=round(float(p), 3))

    def target():
        try:
            fn(progress)
            JOBS[name].update(state="done", progress=1.0)
        except Exception as e:  # report to UI
            JOBS[name].update(state="error", error=f"{e}", trace=traceback.format_exc()[-2000:])
            Project(name).save_meta(status="error")

    with LOCK:
        if JOBS.get(name, {}).get("state") == "running":
            abort(409, "a job is already running for this project")
        JOBS[name] = {"state": "running", "label": label, "progress": 0.0}
    threading.Thread(target=target, daemon=True).start()


@app.get("/")
def index():
    projects = []
    if os.path.isdir(PROJECTS):
        for n in sorted(os.listdir(PROJECTS)):
            p = Project(n)
            if os.path.exists(p.meta_path):
                projects.append(p.meta)
    return render_template("index.html", projects=projects, styles=list_styles(), sizes=SIZES)


@app.post("/api/projects")
def create_project():
    f = request.files.get("audio")
    if not f or not f.filename:
        abort(400, "no audio file")
    ext = os.path.splitext(f.filename)[1].lower()
    if ext not in (".mp3", ".wav", ".m4a", ".ogg", ".flac"):
        abort(400, "use MP3 or WAV")
    name = safe_name(request.form.get("name") or os.path.splitext(f.filename)[0])
    p = Project(name)
    os.makedirs(p.dir, exist_ok=True)
    tmp = p.path("upload" + ext)
    f.save(tmp)
    size = request.form.get("size", "1080x1080")
    if size not in SIZES:
        abort(400, "bad size")
    style = request.form.get("style", "reference")
    if style not in list_styles():
        abort(400, "bad style")
    p.create(tmp, size=size, style=style)
    os.remove(tmp)
    run_job(name, "تحليل الصوت وإعداد المسودة", p.prepare)
    return jsonify({"project": name})


@app.get("/p/<name>")
def project_page(name):
    p = Project(safe_name(name))
    if not os.path.exists(p.meta_path):
        abort(404)
    poses = [k for k, v in json.load(open(os.path.join(ROOT, "style", "poses.json"), encoding="utf-8")).items()
             if isinstance(v, dict) and v.get("seeds")]
    from avg.qa import is_approved
    return render_template("project.html", meta=p.meta, sb=p.load("storyboard.json"), poses=poses, faces=FACES,
                           qa=p.load("qa_content.json"), approved=is_approved(p),
                           sizes=SIZES, styles=list_styles())


@app.get("/api/job/<name>")
def job(name):
    p = Project(safe_name(name))
    return jsonify({"job": JOBS.get(p.name, {"state": "idle"}), "meta": p.meta})


@app.post("/api/p/<name>/scene/<int:sid>")
def edit_scene(name, sid):
    """save edits for one scene and re-render only that scene, then re-export."""
    p = Project(safe_name(name))
    sb = p.load("storyboard.json")
    data = request.get_json(force=True)
    for sc in sb["scenes"]:
        if sc["id"] == sid:
            sc["title"]["text"] = data.get("title", sc["title"]["text"])
            hero = data.get("hero") or {}
            sc["hero"].update({k: v for k, v in hero.items() if k in ("pose", "face", "show")})
            for i, it in enumerate(data.get("items", [])):
                if i < len(sc["items"]):
                    for k in ("label", "icon"):
                        if it.get(k):
                            sc["items"][i][k] = it[k]
                    if isinstance(it.get("at"), (int, float)):
                        sc["items"][i]["at"] = min(max(float(it["at"]), sc["start"]), sc["end"] - 0.5)
            sc["items"].sort(key=lambda x: x["at"])
            break
    else:
        abort(404)
    p.save("storyboard.json", sb)
    from avg.qa import content
    res = content(p)
    if res["errors"]:
        return jsonify({"ok": False, "errors": res["errors"]}), 422
    # an edit saved by the user counts as their review of the content
    content(p, approve=True, reviewer="user (web UI edit)", note=f"scene {sid} edited")
    if not p.meta.get("final"):
        return jsonify({"ok": True, "rendered": False})

    def job_fn(progress):
        p.render([sid], progress=lambda x: progress(x * 0.9))
        p.export()

    run_job(p.name, f"إعادة إنتاج المشهد {sid}", job_fn)
    return jsonify({"ok": True, "rendered": True})


@app.get("/api/p/<name>/qa")
def qa_content(name):
    from avg.qa import content
    return jsonify(content(Project(safe_name(name))))


@app.post("/api/p/<name>/approve")
def approve(name):
    """content review gate passed by the user -> produce the video."""
    from avg.qa import content
    p = Project(safe_name(name))
    res = content(p, approve=True, reviewer="user (web UI)", note=(request.get_json(silent=True) or {}).get("note"))
    if not res["approved"]:
        return jsonify({"ok": False, "errors": res["errors"]}), 422
    run_job(p.name, "إنتاج الفيديو", p.produce)
    return jsonify({"ok": True})


@app.post("/api/p/<name>/settings")
def settings(name):
    """change size / identity -> re-render every scene."""
    p = Project(safe_name(name))
    data = request.get_json(force=True)
    upd = {}
    if data.get("size") in SIZES:
        W, H = [int(v) for v in data["size"].split("x")]
        upd.update(width=W, height=H)
    if data.get("style") in list_styles():
        upd["style"] = data["style"]
    p.save_meta(**upd)

    def job_fn(progress):
        p.render(progress=lambda x: progress(x * 0.95))
        p.export()

    run_job(p.name, "إعادة إنتاج كل المشاهد", job_fn)
    return jsonify({"ok": True})


@app.post("/api/p/<name>/replan")
def replan(name):
    p = Project(safe_name(name))

    def job_fn(progress):
        from avg.qa import content
        p.plan()
        content(p)
        p.save_meta(status="awaiting_review")
        progress(1.0)

    run_job(p.name, "إعادة إعداد المسودة", job_fn)
    return jsonify({"ok": True})


@app.get("/api/icons")
def icons():
    from avg import library, nlp
    q = request.args.get("q", "").strip()
    if not q:
        return jsonify([])
    res = library.search(nlp.embed([q])[0], k=12)
    return jsonify(res)


@app.get("/icon/<hexcode>.svg")
def icon_svg(hexcode):
    from avg import library
    if not re.fullmatch(r"[0-9A-F\-]+", hexcode):
        abort(404)
    svg = open(os.path.join(library.OPENMOJI, "color", "svg", hexcode + ".svg"), encoding="utf-8").read()
    return app.response_class(library.recolor_svg(svg, load_style()["colors"]), mimetype="image/svg+xml")


@app.get("/font/<fn>")
def font(fn):
    return send_from_directory(os.path.join(ROOT, "assets", "fonts"), fn)


@app.get("/files/<name>/<path:fn>")
def files(name, fn):
    p = Project(safe_name(name))
    if ".." in fn:
        abort(404)
    return send_from_directory(p.dir, fn, conditional=True)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8090))
    app.run(host=os.environ.get("HOST", "127.0.0.1"), port=port, debug=False, threaded=True)
