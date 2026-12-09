"""Package the skills for reuse elsewhere:   python3 tools/package_skills.py

dist/skills/<skill>.zip   one zip per skill (SKILL.md + references) - e.g. to upload to claude.ai / another
                          Claude Code project (.claude/skills/<skill>/)
dist/avg-engine.zip       the engine the skills call (code, identity, assets, web UI, setup.sh) without
                          models, OpenMoji SVGs, node_modules, projects or caches - `bash setup.sh` restores them
"""
import os
import zipfile

AVG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST = os.path.join(AVG, "dist")
ENGINE = ["avg", "style", "assets", "prompts", "schemas", "webui", "tools/peeps/package.json",
          "tools/peeps/render_peep.js", "tools/package_skills.py", "tests", "skills", "setup.sh", "CREDITS.md",
          "README.md", "reference-style.md", "vendor/openmoji/LICENSE.txt", ".gitignore"]
SKIP_DIRS = {"__pycache__", "node_modules", "cache", "projects", "dist"}


def add(z, path, arc):
    if os.path.isdir(path):
        for root, dirs, files in os.walk(path):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
            for f in files:
                full = os.path.join(root, f)
                z.write(full, os.path.join(arc, os.path.relpath(full, path)))
    elif os.path.exists(path):
        z.write(path, arc)


def main():
    os.makedirs(os.path.join(DIST, "skills"), exist_ok=True)
    sk = os.path.join(AVG, "skills")
    for s in sorted(os.listdir(sk)):
        if os.path.isdir(os.path.join(sk, s)):
            out = os.path.join(DIST, "skills", s + ".zip")
            with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
                add(z, os.path.join(sk, s), s)
            print(out)
    out = os.path.join(DIST, "avg-engine.zip")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for item in ENGINE:
            add(z, os.path.join(AVG, item), os.path.join("animation-video-generator", item))
    print(out, f"{os.path.getsize(out) / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
