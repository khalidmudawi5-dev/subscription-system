"""Environment check for the animation-video-generator skills:  python3 -m avg.doctor

Checks every tool, library, model and asset each skill needs and says which skill is affected.
Exit code 0 = ready.
"""
import importlib
import os
import shutil
import subprocess
import sys

from .config import FONT_AR, MODELS, OPENMOJI, ROOT

CHECKS = []


def check(skill):
    def deco(fn):
        CHECKS.append((skill, fn))
        return fn
    return deco


def _mod(name):
    importlib.import_module(name)
    return "ok"


@check("all")
def ffmpeg():
    for b in ("ffmpeg", "ffprobe"):
        if not shutil.which(b):
            raise RuntimeError(f"{b} not found (apt-get install ffmpeg)")
    out = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True).stdout
    if "libx264" not in out:
        raise RuntimeError("ffmpeg without libx264")
    return "ffmpeg + libx264"


@check("avg-audio-transcription")
def whisper():
    _mod("faster_whisper")
    d = os.path.join(MODELS, "faster-whisper-large-v3")
    if not os.path.exists(os.path.join(d, "model.bin")):
        raise RuntimeError(f"model missing: {d} (bash setup.sh)")
    return "faster-whisper + large-v3"


@check("avg-scene-segmentation / avg-visual-script")
def embeddings():
    _mod("onnxruntime"), _mod("tokenizers")
    d = os.path.join(MODELS, "mpnet-multilingual")
    for f in ("tokenizer.json", "onnx/model.onnx"):
        if not os.path.exists(os.path.join(d, f)):
            raise RuntimeError(f"missing {d}/{f} (bash setup.sh)")
    return "mpnet multilingual (ONNX)"


@check("avg-illustration")
def illustration_libs():
    for m in ("numpy", "scipy", "skimage", "PIL", "cairosvg", "skia", "svgelements"):
        _mod(m)
    from PIL import features
    if not features.check("raqm"):
        raise RuntimeError("Pillow without raqm (Arabic shaping): apt-get install libraqm0")
    return "numpy scipy scikit-image Pillow+raqm cairosvg skia svgelements"


@check("avg-illustration")
def peeps():
    if not shutil.which("node"):
        raise RuntimeError("node not found")
    if not os.path.isdir(os.path.join(ROOT, "tools", "peeps", "node_modules", "react-peeps")):
        raise RuntimeError("cd tools/peeps && npm install")
    return "node + react-peeps"


@check("avg-illustration")
def assets():
    n = len(os.listdir(os.path.join(OPENMOJI, "color", "svg"))) if os.path.isdir(os.path.join(OPENMOJI, "color", "svg")) else 0
    if n < 4000:
        raise RuntimeError("OpenMoji SVGs missing (bash setup.sh)")
    if not os.path.exists(FONT_AR):
        raise RuntimeError(f"font missing: {FONT_AR}")
    for f in ("style/palette.json", "style/motion.json", "style/cast.json", "style/poses.json",
              "style/concepts.json", "assets/hand/hand_pencil.svg", "prompts/prompts.json"):
        if not os.path.exists(os.path.join(ROOT, f)):
            raise RuntimeError(f"missing {f}")
    return f"OpenMoji ({n} icons), Cairo font, identity files, hand"


@check("web UI")
def flask():
    _mod("flask")
    return "flask"


@check("optional: offline director")
def local_llm():
    from .director import MODEL_FILE, available
    if not os.environ.get("AVG_LLM"):
        return "off (not needed - Claude directs inside the skills)"
    return f"on: {MODEL_FILE}" if available() else "AVG_LLM set but llama-cpp-python/model missing"


def main():
    bad = 0
    print(f"AVG_HOME   = {ROOT}\nAVG_MODELS = {MODELS}\n")
    for skill, fn in CHECKS:
        try:
            msg, ok = fn(), True
        except Exception as e:
            msg, ok = str(e), False
            bad += 1
        print(f"[{'OK ' if ok else 'ERR'}] {fn.__name__:18s} {skill:42s} {msg}")
    print("\nready" if not bad else f"\n{bad} problem(s) - fix them before running the skills")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
