"""Speech-to-text with word timestamps (faster-whisper large-v3, local, free).

Output transcript.json:
  language, duration,
  words:     [{w, s, e, p}]             word, start, end, probability
  sentences: [{id, text, start, end, w0, w1}]   w0..w1 = word index range (inclusive)
Sentences are cut on punctuation, on long pauses and on a max length, so every
sentence is one visual "beat" (the reference shows one new element per phrase).
"""
import os
import re

from .audio import load_mono16k, probe_duration
from .config import MODELS

_MODEL = None
END_PUNCT = re.compile(r"[.!?؟…]+[\"'»)]*$")
MID_PUNCT = re.compile(r"[،,؛;:]+$")


def get_model(name="faster-whisper-large-v3"):
    global _MODEL
    if _MODEL is None:
        from faster_whisper import WhisperModel
        path = os.path.join(MODELS, name)
        _MODEL = WhisperModel(path if os.path.isdir(path) else name, device="cpu",
                              compute_type="int8", cpu_threads=os.cpu_count() or 4)
    return _MODEL


def transcribe(path: str, language: str | None = None, progress=None) -> dict:
    audio = load_mono16k(path)
    model = get_model()
    segs, info = model.transcribe(audio, language=language, word_timestamps=True, vad_filter=True,
                                  beam_size=5, condition_on_previous_text=True)
    words = []
    for s in segs:
        for w in s.words:
            words.append({"w": w.word.strip(), "s": round(w.start, 3), "e": round(w.end, 3),
                          "p": round(w.probability, 3)})
        if progress:
            progress(min(0.99, s.end / max(1e-6, len(audio) / 16000)))
    words = [w for w in words if w["w"]]
    return {"language": info.language, "language_probability": round(info.language_probability, 3),
            "duration": round(probe_duration(path), 3), "words": words,
            "sentences": split_sentences(words)}


TRAILING = set("""ثم و ف أن ان إن في من على إلى الى عن مع لكن بل أو او لأن لان حتى كي لكي الذي التي ما لا لم لن قد
اللي إن عشان علشان and or but then the a an to of in on for that which with because so""".split())
CONTINUATION = set("""ما أن ان بأن الذي التي الذين اللذين اللتين حتى كي لكي
that which who whom whose""".split())          # cannot open a new sentence after a short pause
LEADING_CONJ = ("و", "ف")
LEADING_WORDS = set("ثم لكن ولكن بل لأن لذلك إذن أيضا أيضاً تذكر وتذكر but then so because however remember".split())


def _clean(w):
    return re.sub(r"[^\w\u0600-\u06FF']+", "", w).lower()


def _break_score(words, i):
    """how good is a sentence break right AFTER word i."""
    if i + 1 >= len(words):
        return 9.0
    w, n = words[i], words[i + 1]
    sc = min(n["s"] - w["e"], 1.0) * 2.0
    nw = _clean(n["w"])
    if nw in LEADING_WORDS:
        sc += 1.0
    elif nw.startswith(LEADING_CONJ) and len(nw) > 3:
        sc += 0.6
    if _clean(w["w"]) in TRAILING:
        sc -= 2.0
    if MID_PUNCT.search(w["w"]):
        sc += 1.0
    return sc


def split_sentences(words, max_len_s=9.0, pause_s=0.65, min_words=3):
    """cut on end punctuation / long pauses; a too-long run is cut at the most natural point
    (pause, conjunction, comma) instead of mid-phrase, and never right after a function word."""
    sents, cur = [], []

    def flush(upto=None):
        if not cur:
            return
        k = len(cur) if upto is None else upto
        sents.append(cur[:k])
        del cur[:k]

    for i, w in enumerate(words):
        cur.append(i)
        nxt = words[i + 1] if i + 1 < len(words) else None
        gap = (nxt["s"] - w["e"]) if nxt else 99
        dur = w["e"] - words[cur[0]]["s"]
        trailing = _clean(w["w"]) in TRAILING
        if END_PUNCT.search(w["w"]):
            flush()
        elif MID_PUNCT.search(w["w"]) and (dur > 3.0 or gap > 0.25) and len(cur) >= min_words and not trailing:
            flush()
        elif gap > pause_s and len(cur) >= min_words and not trailing:
            flush()
        elif dur > max_len_s and len(cur) >= min_words + 2:
            cand = range(min_words - 1, len(cur) - 1)
            best = max(cand, key=lambda k: _break_score(words, cur[k]) - abs(k - len(cur) * 0.6) * 0.05)
            flush(best + 1)
    flush()
    # move dangling function words ("ثم", "and") to the start of the next sentence
    for a in range(len(sents) - 1):
        while len(sents[a]) > 1 and _clean(words[sents[a][-1]]["w"]) in TRAILING \
                and not END_PUNCT.search(words[sents[a][-1]]["w"]):
            sents[a + 1].insert(0, sents[a].pop())
    # merge very short fragments, and sentences wrongly closed by the recogniser before a continuation
    # word («راجع. ما أنجزته» -> «راجع ما أنجزته»): the full stop is dropped from the text
    merged, strip = [], set()
    for s in sents:
        if merged:
            prev = merged[-1]
            gap = words[s[0]]["s"] - words[prev[-1]]["e"]
            span = words[s[-1]]["e"] - words[prev[0]]["s"]
            if len(s) < 2 and gap < 0.4:
                merged[-1] = prev + s
                continue
            if _clean(words[s[0]]["w"]) in CONTINUATION and gap < 0.4 and span <= 12.0:
                if END_PUNCT.search(words[prev[-1]]["w"]):
                    strip.add(prev[-1])
                merged[-1] = prev + s
                continue
        merged.append(s)
    out = []
    for k, s in enumerate(merged):
        text = " ".join(END_PUNCT.sub("", words[i]["w"]) if i in strip else words[i]["w"] for i in s)
        out.append({"id": k, "text": text, "start": words[s[0]]["s"], "end": words[s[-1]]["e"],
                    "w0": s[0], "w1": s[-1]})
    return out
