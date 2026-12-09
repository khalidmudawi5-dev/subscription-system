"""OPTIONAL offline scene "director" (off by default; enable with AVG_LLM=<path to .gguf>).

Inside the Claude Skills workflow Claude itself is the director (skill avg-visual-script), so no
local model is needed. This module only serves headless use without Claude (e.g. the web UI's
"re-plan" button on an offline machine). A small local LLM turns the words of one scene into a visual plan.

Model: Qwen2.5-7B-Instruct (Apache-2.0; fallback Qwen3-4B-Instruct-2507), GGUF Q4_K_M, run on CPU
by llama.cpp (llama-cpp-python). Free, offline, no API key. ~40-70 s per scene on 4 CPU cores.

For each scene it returns (JSON, constrained by a grammar so it always parses):
  title  - a short natural headline in the speech language (not a phrase cut from a sentence)
  mood   - one of the hero emotions
  items  - 4..6 visual beats, each: the exact quote where it is spoken (-> timing),
           a 1-3 word caption, a concept id from style/concepts.json or "other",
           and a concrete English description of the object to draw (-> icon search)
If the model is missing the planner falls back to the embedding heuristics.
"""
from __future__ import annotations

import json
import os
import re

from .align import locate  # noqa: F401  (kept for backwards compatibility)
from .config import MODELS

CANDIDATES = [os.path.join(MODELS, "llm", f) for f in (
    "qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf",     # best Arabic quality (Apache-2.0)
    "Qwen3-4B-Instruct-2507-Q4_K_M.gguf")]                  # lighter fallback (Apache-2.0)
MODEL_FILE = os.environ.get("AVG_LLM") or next((c for c in CANDIDATES if os.path.exists(c)), CANDIDATES[0])
MOODS = ["worried", "tired", "thinking", "explaining", "happy", "calm"]
_LLM = None


def available():
    if not os.path.exists(MODEL_FILE):
        return False
    try:
        import llama_cpp  # noqa: F401
        return True
    except Exception:
        return False


def _llm():
    global _LLM
    if _LLM is None:
        from llama_cpp import Llama
        _LLM = Llama(model_path=MODEL_FILE, n_ctx=4096, n_threads=os.cpu_count() or 4, verbose=False)
    return _LLM


SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "mood": {"type": "string", "enum": MOODS},
        "items": {"type": "array", "minItems": 3, "maxItems": 7, "items": {
            "type": "object",
            "properties": {"quote": {"type": "string"}, "label": {"type": "string"},
                           "concept": {"type": "string"}, "visual": {"type": "string"}},
            "required": ["quote", "label", "concept", "visual"]}},
    },
    "required": ["title", "mood", "items"],
}

SYSTEM = """You are the art director of hand-drawn whiteboard explainer videos.
A narrator speaks; while he speaks, a hand draws a header title and small icons with short captions
that illustrate the key ideas, in the order they are spoken. Captions are written in the narrator's language,
in correct, simple, everyday words (Modern Standard Arabic for Arabic).
Rules:
- title: 2-5 words, a clear natural headline that names the scene's main idea (rephrase; never cut words
  out of the middle of a sentence; no ending punctuation).
- mood = how the main character should look in this scene:
  worried (a problem, pressure, stress, losing something), tired (exhaustion, wasted day, no energy),
  thinking (a question, reflection, doubt), explaining (advice, steps, instructions, a solution),
  happy (success, achievement, celebration, a positive ending), calm (rest, peace, balance).
- items: one per key idea, in spoken order, spread over the whole scene, normally one every 3-5 seconds
  of speech. Prefer concrete things that can be drawn (phone, clock, checklist, water glass, brain, trophy).
- quote: copy 2-5 CONSECUTIVE words exactly as they appear in the scene text, where the idea is spoken.
- label: 1-3 words (2 is best), a meaningful caption that a viewer understands alone and that carries the
  idea, not just the object ("ساعة تركيز" rather than "ساعة"); never a sentence fragment, never an invented word.
- concept: the best id from the concept list, or "other" if none fits the exact meaning.
- visual: a concrete English description of the single object to draw, 2-6 words.
- Never pick an image whose meaning contradicts the text (e.g. a snail for "passes quickly").
Answer with JSON only."""

EXAMPLE_IN = """Narrator language: Arabic
Plan 4-6 items.

Scene text:
كثير منا يؤجل أعماله إلى آخر لحظة، فتتراكم المهام ويزيد التوتر ونسهر الليل لننهيها. والسبب غالباً هو الخوف من البداية، لا صعوبة العمل نفسه."""
EXAMPLE_OUT = """{"title": "فخ التأجيل", "mood": "worried", "items": [
{"quote": "يؤجل أعماله إلى آخر", "label": "التأجيل", "concept": "deadline", "visual": "calendar with last day circled"},
{"quote": "فتتراكم المهام", "label": "مهام متراكمة", "concept": "tasks", "visual": "tall stack of papers"},
{"quote": "ويزيد التوتر", "label": "التوتر", "concept": "stress", "visual": "anxious face with sweat drop"},
{"quote": "ونسهر الليل لننهيها", "label": "السهر", "concept": "night", "visual": "moon and stars at night"},
{"quote": "الخوف من البداية", "label": "الخوف من البداية", "concept": "other", "visual": "fearful face"}]}"""


def direct_scene(text, lang, concepts, prev_titles=(), n_items=None, duration=None):
    if n_items is None:
        n = int(round((duration or 20) / 4.2))
        n_items = (max(3, min(6, n - 1)), max(3, min(6, n)))
    concept_list = ", ".join(c["id"] for c in concepts)
    language = "Arabic" if (lang or "").startswith("ar") else "English" if (lang or "").startswith("en") else lang
    user = (f"Narrator language: {language}\n"
            f"Concept ids: {concept_list}\n"
            + (f"Titles already used in earlier scenes (do not repeat): {' | '.join(prev_titles)}\n" if prev_titles else "")
            + f"Scene length: {duration or 0:.0f} seconds of speech. Plan {n_items[0]}-{n_items[1]} items.\n\nScene text:\n{text}")
    schema = json.loads(json.dumps(SCHEMA))
    schema["properties"]["items"]["minItems"] = n_items[0]
    schema["properties"]["items"]["maxItems"] = n_items[1]
    out = _llm().create_chat_completion(
        messages=[{"role": "system", "content": SYSTEM},
                  {"role": "user", "content": EXAMPLE_IN}, {"role": "assistant", "content": EXAMPLE_OUT},
                  {"role": "user", "content": user}],
        response_format={"type": "json_object", "schema": schema},
        temperature=0.2, top_p=0.9, max_tokens=900)
    data = json.loads(out["choices"][0]["message"]["content"])
    data["title"] = re.sub(r"[.،,:؛!?؟]+$", "", data.get("title", "").strip())
    ids = {c["id"] for c in concepts}
    for it in data.get("items", []):
        it["label"] = re.sub(r"[.،,:؛]+$", "", it.get("label", "").strip())
        if it.get("concept") not in ids:
            it["concept"] = "other"
    return data
