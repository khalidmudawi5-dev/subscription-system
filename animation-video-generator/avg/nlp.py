"""Meaning: multilingual sentence embeddings (paraphrase-multilingual-mpnet-base-v2,
ONNX, local) + small helpers for Arabic/English keyphrases and emotion."""
import os
import re

import numpy as np

from .config import MODELS

_SESS = None
_TOK = None
_CACHE = {}

AR_STOP = set("""
في من على إلى الى عن مع أن ان إن لا ما لم لن هل هو هي هم هن أنا انا أنت انت نحن انتم أنتم هذا هذه ذلك تلك
الذي التي الذين كان كانت يكون تكون قد لقد ثم أو او بل لكن لكن ولكن حتى إذا اذا كل بعض أي اي كما لأن لان
عند بين قبل بعد فقط أيضا ايضا جدا جداً دون غير منذ وهو وهي وفي ومن وعلى وأن وان فإن فان فهو لك لي له لها لهم
يا وما ولا فلا وقد وكل بها به فيه فيها عليه عليها منه منها عنه عنها اللي ده دي دا كده عشان علشان يعني بس مش
إيه ايه ازاي إزاي فين امتى ليه أكتر اكتر كتير ممكن لازم عايز عاوز احنا انتو هو كمان برضه بقى خلاص طيب
""".split())
EN_STOP = set("""a an the and or but if then so to of in on at for with by from as is are was were be been being
it its this that these those you your i we they he she them his her our their not no do does did have has had
will would can could should may might just very really more most some any all each every""".split())

EMOTIONS = {
    "worried": "قلق وتوتر وضغط ومشكلة وخوف stress worry anxiety problem overwhelmed",
    "tired": "تعب وإرهاق ونوم وملل exhausted tired sleepy bored lost time",
    "thinking": "سؤال وتفكير وحيرة هل لماذا كيف question wondering confused thinking",
    "explaining": "نصيحة وحل وخطوات اعمل ابدأ خصص advice solution steps tip do this",
    "happy": "نجاح وفرح وإنجاز واحتفال success happy achievement celebrate proud",
    "calm": "راحة وهدوء وتوازن ورحمة calm relax balance peace kindness",
}


def _load():
    global _SESS, _TOK
    if _SESS is None:
        import onnxruntime as ort
        from tokenizers import Tokenizer
        d = os.path.join(MODELS, "mpnet-multilingual")
        _TOK = Tokenizer.from_file(os.path.join(d, "tokenizer.json"))
        _TOK.enable_padding()
        _TOK.enable_truncation(256)
        so = ort.SessionOptions()
        so.intra_op_num_threads = os.cpu_count() or 4
        _SESS = ort.InferenceSession(os.path.join(d, "onnx", "model.onnx"), so,
                                     providers=["CPUExecutionProvider"])
    return _SESS, _TOK


def embed(texts):
    """L2-normalised embeddings, cached per string."""
    texts = list(texts)
    todo = [t for t in dict.fromkeys(texts) if t not in _CACHE]
    if todo:
        sess, tok = _load()
        for i in range(0, len(todo), 32):
            batch = todo[i:i + 32]
            enc = tok.encode_batch(batch)
            ids = np.array([e.ids for e in enc], np.int64)
            am = np.array([e.attention_mask for e in enc], np.int64)
            out = sess.run(None, {"input_ids": ids, "attention_mask": am})[0]
            v = (out * am[..., None]).sum(1) / am.sum(1, keepdims=True)
            v /= np.linalg.norm(v, axis=1, keepdims=True)
            for t, e in zip(batch, v):
                _CACHE[t] = e.astype(np.float32)
    return np.stack([_CACHE[t] for t in texts]) if texts else np.zeros((0, 768), np.float32)


def clean_token(w):
    return re.sub(r"[^\w؀-ۿ]+", "", w)


def is_stop(w):
    c = clean_token(w).lower()
    if not c:
        return True
    if c in AR_STOP or c in EN_STOP:
        return True
    # strip common Arabic proclitics (و ف ب ل ك ال) before testing
    for pre in ("وال", "فال", "بال", "كال", "لل", "ال", "و", "ف"):
        if c.startswith(pre) and c[len(pre):] in AR_STOP:
            return True
    return len(c) <= 1


def candidate_phrases(words, max_n=3):
    """contiguous 1..max_n word spans that start and end with a content word"""
    out = []
    for i in range(len(words)):
        if is_stop(words[i]):
            continue
        for n in range(1, max_n + 1):
            j = i + n
            if j > len(words):
                break
            if is_stop(words[j - 1]):
                continue
            span = [clean_token(w) for w in words[i:j]]
            if all(span):
                out.append((i, j, " ".join(span)))
    return out


def keyphrase(words, target_vec, max_n=3):
    """best short on-screen phrase (Arabic stays Arabic) closest to target meaning"""
    cands = candidate_phrases(words, max_n)
    if not cands:
        return " ".join(clean_token(w) for w in words[:3])
    vecs = embed([c[2] for c in cands])
    sims = vecs @ target_vec
    lens = np.array([c[1] - c[0] for c in cands])
    score = sims + 0.035 * (lens - 1)          # mild preference for 2-3 word labels
    return cands[int(score.argmax())][2]


def emotion(text_vec):
    keys = list(EMOTIONS)
    sims = embed([EMOTIONS[k] for k in keys]) @ text_vec
    return keys[int(sims.argmax())], {k: round(float(s), 3) for k, s in zip(keys, sims)}
