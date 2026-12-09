"""Validates the Claude Skills of animation-video-generator:   python3 tests/test_skills.py

* every skill folder has SKILL.md with YAML front matter (name = folder, description <= 1024 chars)
* the orchestrator lists every sub-skill and every sub-skill points back to the orchestrator
* every `python3 -m avg.<module> <sub-command>` written in a skill exists in that module's CLI
* every repository file path quoted in backticks exists
* every skill is registered for Claude Code in <repo>/.claude/skills
"""
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
AVG = os.path.dirname(HERE)
SK = os.path.join(AVG, "skills")
REPO = os.path.dirname(AVG)
errors = []


def front(text):
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    if not m:
        return None
    out = {}
    for line in m.group(1).splitlines():
        k, _, v = line.partition(":")
        out[k.strip()] = v.strip()
    return out


def cli_subcommands(module):
    r = subprocess.run([sys.executable, "-m", module, "-h"], cwd=AVG, capture_output=True, text=True)
    m = re.search(r"\{([a-z,\-]+)\}", r.stdout)
    return set(m.group(1).split(",")) if m else set()


skills = sorted(d for d in os.listdir(SK) if os.path.isdir(os.path.join(SK, d)))
texts = {}
for s in skills:
    p = os.path.join(SK, s, "SKILL.md")
    if not os.path.exists(p):
        errors.append(f"{s}: no SKILL.md")
        continue
    t = open(p, encoding="utf-8").read()
    texts[s] = t
    fm = front(t)
    if not fm:
        errors.append(f"{s}: missing front matter")
        continue
    if fm.get("name") != s:
        errors.append(f"{s}: name '{fm.get('name')}' != folder")
    if not re.fullmatch(r"[a-z0-9-]{1,64}", fm.get("name", "")):
        errors.append(f"{s}: bad name")
    d = fm.get("description", "")
    if not (50 <= len(d) <= 1024):
        errors.append(f"{s}: description length {len(d)}")
    if not re.search(r"Use (when|before|after)", d):
        errors.append(f"{s}: description should say when to use it")
    if len(t.splitlines()) > 500:
        errors.append(f"{s}: SKILL.md longer than 500 lines")
    if s != "animation-video-generator" and "animation-video-generator" not in t:
        errors.append(f"{s}: does not reference the orchestrator")
    reg = os.path.join(REPO, ".claude", "skills", s, "SKILL.md")
    if not os.path.exists(reg):
        errors.append(f"{s}: not registered in .claude/skills")

orch = texts.get("animation-video-generator", "")
for s in skills:
    if s != "animation-video-generator" and f"`{s}`" not in orch:
        errors.append(f"orchestrator does not list {s}")

subs = {m: cli_subcommands(m) for m in ("avg.pipeline", "avg.tools", "avg.qa")}
for s, t in texts.items():
    for mod, sub in re.findall(r"python3 -m (avg\.\w+)(?: ([a-z][a-z\-]*))?", t):
        if mod in subs:
            if sub and sub not in subs[mod]:
                errors.append(f"{s}: `{mod} {sub}` is not a command")
        elif mod not in ("avg.doctor",):
            errors.append(f"{s}: unknown module {mod}")
    for path in re.findall(r"`((?:avg|style|assets|prompts|schemas|tools|tests|webui|vendor)/[\w./\-]+)`", t):
        if "<" in path or "NN" in path:
            continue
        if not os.path.exists(os.path.join(AVG, path)):
            errors.append(f"{s}: path `{path}` does not exist")
    for ref in re.findall(r"`(references/[\w.\-]+)`", t):
        if not os.path.exists(os.path.join(SK, s, ref)) and not os.path.exists(
                os.path.join(SK, "animation-video-generator", ref)):
            errors.append(f"{s}: reference `{ref}` missing")

# ---------------------------------------------------------------- all-in-one markdown
sys.path.insert(0, os.path.join(AVG, "tools"))
import package_skills as P  # noqa: E402

combined = open(P.build_combined(), encoding="utf-8").read()
cfm = front(combined)
if not cfm or cfm.get("name") != "animation-video-generator" or not (50 <= len(cfm.get("description", "")) <= 1024):
    errors.append("combined md: invalid front matter")
if set(P.ORDER) != set(skills) - {"animation-video-generator"}:
    errors.append("combined md: ORDER does not list exactly the sub-skills")
for s, t in texts.items():
    _, body = t.split("\n---\n", 1)
    for line in body.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or line.startswith("> ") or "references/" in line:
            continue
        if line not in combined:
            errors.append(f"combined md: line of {s} missing: {line[:60]}")
            break
for bad in ("`references/", "../animation-video-generator/references"):
    if bad in combined:
        errors.append(f"combined md: unresolved link {bad}")
for fn, title in P.REFS:
    if f"## {title}" not in combined:
        errors.append(f"combined md: reference section {title} missing")

print(f"{len(skills)} skills checked + all-in-one markdown ({len(combined.splitlines())} lines)")
for e in errors:
    print("FAIL", e)
print("OK" if not errors else f"{len(errors)} problem(s)")
sys.exit(1 if errors else 0)
