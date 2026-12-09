"""Sentence splitting rules (avg-audio-transcription):   python3 tests/test_sentence_split.py"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from avg.transcribe import TRAILING, _clean, split_sentences  # noqa: E402

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "transcript_ar.json")
ok = True


def expect(cond, msg):
    global ok
    print(("PASS " if cond else "FAIL ") + msg)
    ok &= bool(cond)


words = json.load(open(FIX, encoding="utf-8"))["words"]
S = split_sentences(words)
texts = [s["text"] for s in S]
expect(all(_clean(t.split()[-1]) not in TRAILING for t in texts), "no sentence ends with a function word (ثم/أن/في…)")
expect(any("راجع ما أنجزته" in t for t in texts), "verb and object kept together across a stray full stop")
expect(any(t.startswith("ثم خصص") for t in texts), "«ثم» opens the next sentence")
expect(any("أن نصف اليوم قد انتهى" in t for t in texts), "«نصف اليوم» not cut in the middle")
expect(any(t.startswith("تذكر دائماً النجاح ليس") for t in texts), "«النجاح ليس…» not cut in the middle")
expect(all(s["end"] - s["start"] <= 12.0 for s in S), "no sentence longer than 12 s")
expect(S[0]["w0"] == 0 and S[-1]["w1"] == len(words) - 1 and
       all(S[i]["w1"] + 1 == S[i + 1]["w0"] for i in range(len(S) - 1)), "every word in exactly one sentence")


def W(txt, t0=0.0, step=0.4, gaps=None):
    out, t = [], t0
    for i, w in enumerate(txt.split()):
        out.append({"w": w, "s": round(t, 2), "e": round(t + step - 0.05, 2), "p": 1.0})
        t += step + (gaps or {}).get(i, 0.0)
    return out


en = split_sentences(W("first write down the three most important tasks of the day and then start with the "
                       "hardest one before you open your email or any chat application at all"))
expect(all(_clean(s["text"].split()[-1]) not in TRAILING for s in en), "English: no sentence ends with and/the/then")

print("ALL PASSED" if ok else "SOME TESTS FAILED")
sys.exit(0 if ok else 1)
