---
name: avg-audio-transcription
description: Analyses and transcribes a voice recording (MP3/WAV/M4A, Arabic or English) for the animation-video-generator workflow - loudness-normalised master copy, full transcript with word-level timestamps, and sentence beats. Use when a new audio file enters a whiteboard-video project, when the transcript must be checked or corrected, or when the user asks what was said and when. Step 1 of animation-video-generator.
---

# avg-audio-transcription

> Engine: run commands from `AVG_HOME` = the folder containing `avg/` (in this repository
> `animation-video-generator/`). Part of the `animation-video-generator` workflow — see its SKILL.md for
> the full order, gates and data contracts (`references/data-contracts.md`).

## Inputs → outputs
`projects/<p>/input.*` → `voice_master.wav` (48 kHz stereo, -16 LUFS integrated, true peak ≤ -1.5 dBTP,
linear two-pass `loudnorm` = same voice, only the level changes) + `transcript.json` (see data contracts).

## Steps
```bash
cd "$AVG_HOME"
python3 -m avg.pipeline create <p> path/to/voice.mp3 --size 1080x1080 --style reference
python3 -m avg.pipeline analyze <p>          # ~1.3x real time on 4 CPU cores
python3 -m avg.tools sentences <p>           # read the result
python3 -m avg.tools words <p> --from 20 --to 30   # word timings of a span
```

## Review (gate G1)
1. Language detected correctly (`language`, `language_probability` ≥ 0.8). Force it if needed:
   `transcribe(path, language="ar")` in `avg/transcribe.py`.
2. Read every sentence: names, numbers, technical terms. Correct words in `transcript.json`
   (`words[i].w`, and the `text` of the sentence) — never cut or alter the audio.
3. Sentences must not end on a function word («ثم», «أن», «في», "and", "the"). Re-split with
   `avg.transcribe.split_sentences(words)` after edits.
4. Report to the user: duration, language, loudness before/after, words, sentences.

## How it works
- Decode with ffmpeg → 16 kHz mono float → faster-whisper large-v3 (int8, CPU), VAD filter, beam 5,
  `word_timestamps=True`.
- `split_sentences`: cut at end punctuation; at commas only if long/paused; at pauses > 0.65 s; a run
  longer than 9 s is cut at the most natural point (pause, conjunction «و/ف/ثم/لكن», comma) and never
  right after a function word; dangling function words move to the next sentence.

## Tools
ffmpeg, faster-whisper (CTranslate2), Whisper large-v3 in `$AVG_MODELS/faster-whisper-large-v3`.

## Next
`avg-scene-segmentation`.
