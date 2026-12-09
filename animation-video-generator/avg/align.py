"""Align text written by the director (quotes) with the timed words of the transcript."""
import re
from difflib import SequenceMatcher


def _norm(w):
    w = re.sub(r"[ً-ْـ]", "", w)                 # diacritics, tatweel
    w = re.sub(r"[إأآا]", "ا", w).replace("ى", "ي").replace("ة", "ه")
    return re.sub(r"[^\w]+", "", w.lower())


def locate(quote, words):
    """index of the first word of the best fuzzy match of `quote` inside `words` (list of str)"""
    q = [_norm(x) for x in quote.split() if _norm(x)]
    nw = [_norm(x) for x in words]
    if not q:
        return None, 0.0
    best, best_i = 0.0, None
    L = len(q)
    for i in range(len(nw)):
        for span in (L - 1, L, L + 1):
            if span < 1 or i + span > len(nw):
                continue
            r = SequenceMatcher(None, " ".join(q), " ".join(nw[i:i + span])).ratio()
            if r > best:
                best, best_i = r, i
    return best_i, best
