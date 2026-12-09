"""Workflow test of the skills chain - NO video is rendered:   python3 tests/test_workflow.py

avg-audio-transcription (fixture transcript) -> avg-visual-script (storyboard written by Claude with
quotes + visuals, fixture) -> avg.tools resolve -> avg-image-prompts -> avg-quality-review (content)
-> approval -> render gate (must allow) -> edit -> gate (must block) -> broken storyboard (must error).
"""
import json
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from avg import qa, tools  # noqa: E402
from avg.pipeline import Project  # noqa: E402

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
NAME = "_test_workflow"
ok = True


def expect(cond, msg):
    global ok
    print(("PASS " if cond else "FAIL ") + msg)
    ok &= bool(cond)


p = Project(NAME)
shutil.rmtree(p.dir, ignore_errors=True)
os.makedirs(p.dir)
shutil.copy(os.path.join(FIX, "transcript_ar.json"), p.path("transcript.json"))
shutil.copy(os.path.join(FIX, "storyboard_claude_ar.json"), p.path("storyboard.json"))
p.save_meta(name=NAME, input="input.mp3", width=1080, height=1080, fps=24, style="reference", status="planned")

# visual script -> times + icons
sb = tools.resolve(p, verbose=False)
items = [i for s in sb["scenes"] for i in s["items"]]
expect(all(i.get("at") is not None for i in items), f"all {len(items)} quotes resolved to word times")
expect(all(i.get("quote_match", 0) >= 0.8 for i in items), "every quote matched the speech (>= 0.8)")
expect(all(i.get("icon") for i in items), "every item has an icon")
first = sb["scenes"][1]["items"][0]
w = next(w for w in json.load(open(p.path("transcript.json")))["words"] if w["w"] == "اكتب")
expect(abs(first["at"] - w["s"]) < 0.01, f'"{first["quote"]}" timed at {first["at"]}s = start of the spoken word')

# prompts
pr = tools.build_prompts(p)
expect(len(pr) == len(sb["scenes"]) and os.path.exists(p.path("prompts.md")), "prompts.md generated")

# content gate
res = qa.content(p)
print("   warnings:", *res["warnings"], sep="\n   - ")
expect(not res["errors"], f"content QA: 0 errors ({len(res['warnings'])} warnings)")
expect(not qa.is_approved(p), "not approved before review")
try:
    p.render(skip_qa=False)
    expect(False, "render must be blocked before approval")
except PermissionError:
    expect(True, "render blocked before approval")
res = qa.content(p, approve=True, reviewer="test", note="automated test")
expect(res["approved"] and qa.is_approved(p), "approved after review")

# an edit voids the approval
sb = p.load("storyboard.json")
sb["scenes"][0]["title"]["text"] = "عنوان جديد"
p.save("storyboard.json", sb)
expect(not qa.is_approved(p), "editing the storyboard voids the approval")

# broken storyboard must produce errors
sb["scenes"][1]["start"] = 25.0
sb["scenes"][2]["items"][0]["at"] = 80.0
sb["scenes"][3]["title"]["text"] = "عنوان طويل جداً لا يصلح أبداً أن يكون عنواناً"
p.save("storyboard.json", sb)
res = qa.content(p, approve=True, reviewer="test")
expect(len(res["errors"]) >= 3 and not res["approved"], f"broken storyboard rejected ({len(res['errors'])} errors)")

shutil.rmtree(p.dir, ignore_errors=True)
print("ALL PASSED" if ok else "SOME TESTS FAILED")
sys.exit(0 if ok else 1)
