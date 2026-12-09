# Tools, libraries, models — per skill

Everything below is free and open source and runs locally. **No paid API, subscription or stock
image is used.** Install with `bash setup.sh`; verify with `python3 -m avg.doctor`.

| Skill | Tools / libraries | Models / assets | Licence |
|---|---|---|---|
| avg-style-identity | ffmpeg, Pillow, numpy, scikit-image | reference video (user's) | — |
| avg-audio-transcription | ffmpeg (decode, `loudnorm`), faster-whisper (CTranslate2) | Whisper large-v3 (≈3 GB) | MIT |
| avg-scene-segmentation | onnxruntime, tokenizers, numpy | paraphrase-multilingual-mpnet-base-v2 (ONNX, ≈1.1 GB) | Apache-2.0 |
| avg-visual-script | Claude (the agent running the skill), `avg.tools resolve`, embeddings | `style/concepts.json`, OpenMoji catalogue | — |
| avg-image-prompts | `avg.tools prompts` | `prompts/prompts.json` (phase-1 templates) | — |
| avg-illustration | node + react-peeps (Open Peeps), skia-python, svgelements, cairosvg, Pillow, scipy, scikit-image, raqm (Arabic shaping) | Open Peeps; OpenMoji 17; Cairo font | CC0; CC BY-SA 4.0 (attribution!); OFL 1.1 |
| avg-hand-animation | numpy, scipy (distance transform), scikit-image (skeleton), Pillow, ffmpeg/libx264 | original hand+pencil SVG (`assets/hand/`) | project's own |
| avg-audio-sync | ffmpeg | — | — |
| avg-quality-review | ffmpeg/ffprobe (`ebur128`, `blackdetect`), numpy, Pillow | — | — |
| avg-assembly-export | ffmpeg (concat, AAC 192k, faststart) | — | — |
| web UI | Flask | — | BSD-3 |

System packages: `ffmpeg`, `nodejs`/`npm`, `libegl1` (skia), `libraqm0`.
Python: faster-whisper onnxruntime tokenizers huggingface_hub numpy scipy scikit-image pillow cairosvg
skia-python svgelements fonttools flask. Node (in `tools/peeps`): react, react-dom, react-peeps.

## Is a separate LLM needed? — No (decision)

The "director" job (titles, captions, choosing what to draw, scene ideas) needs language understanding.
Inside Claude Skills **Claude is that LLM**: the `avg-visual-script` skill makes Claude write the visual
script, and deterministic tools turn it into timings and icons. A second local model would only
duplicate Claude, add ~5 GB, slow CPU runs (~1 min/scene) and gave weaker Arabic in tests
(Qwen3-4B produced wrong words such as «مضيوف» and a snail icon for "passes quickly").

`avg/director.py` (llama.cpp + a GGUF model) stays as an **optional, off-by-default** fallback for
fully offline use without Claude (e.g. the web UI's "re-plan" on an air-gapped machine). It is enabled
only when `AVG_LLM=/path/model.gguf` is set and `WITH_LOCAL_LLM=1 bash setup.sh` installed
`llama-cpp-python`. Without it the offline draft uses embedding heuristics and must be reviewed.

## Optional paid / API services (NOT used; need the user's explicit approval)

| Service | Would be used for | Cost model |
|---|---|---|
| Claude API (Anthropic) | running the visual-script step from the web UI without a Claude session | per token |
| Image generators (e.g. OpenAI Images, Midjourney, Ideogram, Stability API) | custom illustrations from `prompts.md` | per image / subscription |
| Stock illustration sites | ready-made drawings | per asset / subscription |
| Cloud speech-to-text | faster transcription on weak hardware | per minute |

## Attribution to publish with every video
"Icons: OpenMoji – the open-source emoji and icon project. License: CC BY-SA 4.0" (see `CREDITS.md`,
copied into every project).
