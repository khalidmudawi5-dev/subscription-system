#!/usr/bin/env bash
# One-time setup of the animation video generator (Linux / WSL / macOS with Homebrew equivalents).
# Everything installed here is free and open source. Download ~4.5 GB (Whisper large-v3 + embeddings).
#   bash setup.sh            # full setup
#   WITH_LOCAL_LLM=1 bash setup.sh  # also the OPTIONAL offline director model (+4.7 GB). Not needed when
#                                   # Claude runs the skills: Claude writes the visual script itself.
set -euo pipefail
cd "$(dirname "$0")"
MODELS="${AVG_MODELS:-$HOME/models}"
# keep in step with avg/config.py: it reads AVG_MODELS too (default /home/user/models)
export AVG_MODELS="$MODELS"

echo "== system packages (ffmpeg, node, EGL for skia)"
if command -v apt-get >/dev/null; then
  sudo_cmd=""; [ "$(id -u)" -ne 0 ] && sudo_cmd="sudo"
  $sudo_cmd apt-get update -y
  $sudo_cmd apt-get install -y ffmpeg nodejs npm libegl1 libraqm0 build-essential cmake
fi

echo "== python packages"
python3 -m pip install --upgrade \
  faster-whisper onnxruntime tokenizers huggingface_hub \
  numpy scipy scikit-image pillow cairosvg skia-python svgelements fonttools \
  flask
if [ -n "${WITH_LOCAL_LLM:-}" ]; then python3 -m pip install llama-cpp-python; fi

echo "== Open Peeps renderer (react-peeps, CC0 characters)"
(cd tools/peeps && npm install --no-audit --no-fund)

echo "== OpenMoji icons (CC BY-SA 4.0)"
if [ ! -d vendor/openmoji/color/svg ]; then
  tmp=$(mktemp -d)
  (cd "$tmp" && npm pack openmoji@17.0.0 >/dev/null && tar xzf openmoji-17.0.0.tgz)
  mkdir -p vendor/openmoji/color
  cp -r "$tmp/package/color/svg" vendor/openmoji/color/
  cp "$tmp/package/data/openmoji.json" vendor/openmoji/openmoji.json
  rm -rf "$tmp"
fi

echo "== models -> $MODELS"
mkdir -p "$MODELS/llm"
WITH_LOCAL_LLM="${WITH_LOCAL_LLM:-}" python3 - <<EOF
import os
from huggingface_hub import snapshot_download, hf_hub_download
M = "$MODELS"
snapshot_download("Systran/faster-whisper-large-v3", local_dir=os.path.join(M, "faster-whisper-large-v3"))
snapshot_download("sentence-transformers/paraphrase-multilingual-mpnet-base-v2",
                  allow_patterns=["onnx/model.onnx", "tokenizer.json", "tokenizer_config.json", "config.json"],
                  local_dir=os.path.join(M, "mpnet-multilingual"))
if os.environ.get("WITH_LOCAL_LLM"):
    for f in ["qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf", "qwen2.5-7b-instruct-q4_k_m-00002-of-00002.gguf"]:
        hf_hub_download("Qwen/Qwen2.5-7B-Instruct-GGUF", f, local_dir=os.path.join(M, "llm"))
EOF

echo
echo "Done. Start the web UI:   AVG_MODELS=$MODELS python3 webui/app.py   ->  http://127.0.0.1:8090"
echo "or the command line:      AVG_MODELS=$MODELS python3 -m avg.pipeline all my_project path/to/voice.mp3"
