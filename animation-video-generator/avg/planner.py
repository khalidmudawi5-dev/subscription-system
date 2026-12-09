"""Storyboard planner: transcript -> scenes -> per-scene visual plan.

Scene boundaries are NOT taken from pauses alone. A dynamic program chooses the
cut points that maximise:
    topic change      (low embedding similarity between the two sides of the cut)
  + discourse markers (but / the solution / remember / finally / question openers ...)
  + a small pause bonus
  - deviation from a target scene length (reference: ~25 s, 3 scenes / 79 s)
  - overflow (a scene can hold at most `max_items` icon slots)
Each scene then gets: a title (key phrase closest to the scene's meaning), a hero
pose+face from the scene's emotion, and one icon+label per sentence chosen by
meaning (multilingual embeddings against curated concepts + the OpenMoji catalogue).
"""
from __future__ import annotations

import os
import re

import numpy as np

from . import director, library, nlp

MARKERS_STRONG = ["لكن", "ولكن", "بس", "الحل", "والحل", "تذكر", "وتذكر", "أخيرا", "أخيراً", "وأخيرا", "في النهاية",
                  "وفي النهاية", "إذن", "لذلك", "عشان كده", "علشان كده", "طيب", "أولا", "أولاً", "ثانيا", "ثانياً",
                  "but", "however", "so", "the solution", "remember", "finally", "in the end", "first", "second"]
QUESTION = re.compile(r"[?؟]\s*$")
HERO_BY_EMOTION = {
    "worried": ("BlazerPantsWB", "Concerned"),
    "tired": ("MediumWB", "Tired"),
    "thinking": ("CrossedArmsWB", "Suspicious"),
    "explaining": ("PointingFingerWB", "Explaining"),
    "happy": ("WalkingWB", "SmileBig"),
    "calm": ("EasingWB", "Calm"),
}


def _marker_score(text):
    t = text.strip().lower()
    for m in MARKERS_STRONG:
        if t.startswith(m + " ") or t.startswith(m + "،") or t.startswith(m + ","):
            return 1.0
    return 0.0


def segment(sentences, vecs, target_s=22.0, min_s=9.0, max_s=34.0, max_items=6):
    n = len(sentences)
    if n == 0:
        return []
    starts = [s["start"] for s in sentences]
    ends = [s["end"] for s in sentences]

    def boundary_gain(j):          # cut before sentence j
        a = vecs[max(0, j - 2):j].mean(0)
        b = vecs[j:j + 2].mean(0)
        sim = float(a @ b / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9))
        pause = starts[j] - ends[j - 1]
        g = (1 - sim) * 2.2 + _marker_score(sentences[j]["text"]) * 0.8 + min(pause, 1.5) * 0.4
        if QUESTION.search(sentences[j - 1]["text"]) and j - 1 == 0:
            g -= 0.6                # an opening question usually belongs to the hook scene
        return g

    gains = [0.0] + [boundary_gain(j) for j in range(1, n)]

    def scene_cost(i, j):          # sentences i..j-1
        d = ends[j - 1] - starts[i] if i > 0 else ends[j - 1]
        c = ((d - target_s) / target_s) ** 2 * 3.0
        if d < min_s:
            c += (min_s - d) * 0.6
        if d > max_s:
            c += (d - max_s) * 0.8
        if j - i > max_items:
            c += (j - i - max_items) * 1.5
        return c

    INF = 1e18
    best = [INF] * (n + 1)
    back = [0] * (n + 1)
    best[0] = 0.0
    for j in range(1, n + 1):
        for i in range(0, j):
            c = best[i] + scene_cost(i, j) - (gains[i] if i > 0 else 0.0)
            if c < best[j]:
                best[j], back[j] = c, i
    cuts, j = [], n
    while j > 0:
        cuts.append((back[j], j))
        j = back[j]
    return cuts[::-1]


def plan(transcript: dict, style: dict, max_items=6, target_scene_s=22.0, use_llm=None) -> dict:
    if use_llm is None:      # optional offline director; inside Claude Skills, Claude itself directs
        use_llm = bool(os.environ.get("AVG_LLM")) and director.available()
    sents = transcript["sentences"]
    words = transcript["words"]
    dur = transcript["duration"]
    vecs = nlp.embed([s["text"] for s in sents])
    groups = segment(sents, vecs, target_s=target_scene_s, max_items=max_items)
    scenes = []
    used_global = []
    for k, (i, j) in enumerate(groups):
        ss = sents[i:j]
        sv = vecs[i:j]
        centroid = sv.mean(0)
        centroid /= np.linalg.norm(centroid) + 1e-9
        start = 0.0 if k == 0 else round((sents[i - 1]["end"] + sents[i]["start"]) / 2 - 0.25, 3)
        end = dur if j == len(sents) else round((sents[j - 1]["end"] + sents[j]["start"]) / 2 - 0.25, 3)
        # title: key phrase of the whole scene, closest to its meaning
        sw = [w["w"] for w in words[ss[0]["w0"]:ss[-1]["w1"] + 1]]
        title = nlp.keyphrase(sw, centroid, max_n=4)
        emo, emo_scores = nlp.emotion(centroid)
        pose, face = HERO_BY_EMOTION[emo]
        items = None
        if use_llm:
            try:
                items, title, emo = _direct(ss, words, transcript.get("language"), [x["title"]["text"] for x in scenes],
                                            used_global, title, emo)
                pose, face = HERO_BY_EMOTION[emo]
            except Exception as e:  # never let the LLM break production
                print("director failed, using heuristics:", e)
                items = None
        if items is None:
            items = _heuristic_items(ss, words, used_global, max_items)
        scenes.append({"id": k + 1, "start": start, "end": end, "text": " ".join(s["text"] for s in ss),
                       "title": {"text": title}, "emotion": emo, "emotion_scores": emo_scores,
                       "hero": {"show": True, "pose": pose, "face": face}, "items": items})
    return {"version": 2, "director": "llm" if use_llm else "heuristic", "duration": dur, "language": transcript.get("language"), "scenes": scenes}


def _heuristic_items(ss, words, used_global, max_items):
    chunks = [[x] for x in range(len(ss))]
    while len(chunks) > max_items:
        lens = [ss[c[-1]]["end"] - ss[c[0]]["start"] for c in chunks]
        m = int(np.argmin([lens[a] + lens[a + 1] for a in range(len(chunks) - 1)]))
        chunks[m] = chunks[m] + chunks.pop(m + 1)
    items, used = [], set()
    for ch in chunks:
        text = " ".join(ss[c]["text"] for c in ch)
        v = nlp.embed([text])[0]
        cands = library.search(v, k=5, exclude=used | set(used_global[-4:]))
        pick = cands[0]
        used.add(pick["hex"])
        used_global.append(pick["hex"])
        cw = [w["w"] for w in words[ss[ch[0]]["w0"]:ss[ch[-1]]["w1"] + 1]]
        target = v * 0.6 + nlp.embed([pick["name"]])[0] * 0.4
        target /= np.linalg.norm(target) + 1e-9
        label = nlp.keyphrase(cw, target, max_n=3)
        items.append({"sentence_ids": [ss[c]["id"] for c in ch], "at": ss[ch[0]]["start"], "text": text,
                      "icon": pick["hex"], "concept": pick["name"], "label": label,
                      "alternatives": [{"icon": c["hex"], "concept": c["name"]} for c in cands[1:]]})
    return items


def _direct(ss, words, lang, prev_titles, used_global, title, emo):
    """LLM director for one scene -> items timed on the words where each idea is spoken."""
    sw = words[ss[0]["w0"]:ss[-1]["w1"] + 1]
    text = " ".join(s["text"] for s in ss)
    cons = library.concepts()
    by_id = {c["id"]: c for c in cons}
    d = director.direct_scene(text, lang, cons, prev_titles, duration=ss[-1]["end"] - ss[0]["start"])
    items, used = [], set()
    min_gap = 1.6
    for it in d["items"]:
        i, conf = director.locate(it["quote"], [w["w"] for w in sw])
        if i is None or conf < 0.55:
            continue
        at = sw[i]["s"]
        if items and at < items[-1]["at"] + min_gap:
            if at <= items[-1]["at"] - 0.5:     # out of order -> keep spoken order
                continue
            at = items[-1]["at"] + min_gap
        if at > ss[-1]["end"] - 0.8:
            continue
        query = f'{it["visual"]} {it["label"]}'
        v = nlp.embed([query])[0]
        cands = library.search(v, k=6, exclude=used | set(used_global[-3:]))
        pick = cands[0]
        c = by_id.get(it["concept"])
        if c and c["icon"] not in used:
            cs = float(nlp.embed([c["meaning"]])[0] @ v)
            if cs >= pick["score"] - 0.12:      # trust the director unless its id clearly mismatches the visual
                pick = {"hex": c["icon"], "name": c["id"], "score": cs, "src": "director"}
        used.add(pick["hex"])
        used_global.append(pick["hex"])
        sid = [s["id"] for s in ss if s["start"] - 0.05 <= at <= s["end"] + 0.05][:1]
        items.append({"sentence_ids": sid, "at": round(at, 3), "text": it["quote"], "visual": it["visual"],
                      "icon": pick["hex"], "concept": pick["name"], "label": it["label"],
                      "alternatives": [{"icon": x["hex"], "concept": x["name"]} for x in cands if x["hex"] != pick["hex"]][:5]})
    if len(items) < 2:
        raise ValueError("director gave too few usable items")
    t = d.get("title") or title
    return items, t, d.get("mood", emo) if d.get("mood") in HERO_BY_EMOTION else emo
