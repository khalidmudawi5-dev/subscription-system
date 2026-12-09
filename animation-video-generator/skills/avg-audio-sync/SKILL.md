---
name: avg-audio-sync
description: Keeps a whiteboard animation in sync with the original narration - scene boundaries in pauses, each drawing starting on the word that names it, scene videos summing exactly to the audio length, original voice untouched apart from loudness normalisation - and diagnoses drift or late drawings. Use when drawings appear too early/late, a scene ends mid-word, or the final video and audio lengths differ. Step 8 of animation-video-generator.
---

# avg-audio-sync

> Engine: run commands from `AVG_HOME` = the folder containing `avg/` (in this repository
> `animation-video-generator/`). Part of the `animation-video-generator` workflow — see its SKILL.md for
> the full order, gates and data contracts (`references/data-contracts.md`).

## Principles
- **The voice is the master clock.** Video is built to the audio, never the reverse; the audio is not
  cut, stretched or re-timed. Only its level changes (two-pass linear `loudnorm` → -16 LUFS, TP ≤ -1.5).
- Scene `start/end` are cut in the silence between sentences (midpoint − 0.25 s) so the slide-up happens
  while nobody speaks.
- Each item's `at` = start time of the first word of its `quote` (from Whisper word timestamps).
- Scene MP4s have exactly `round((end − start) · fps)` frames; concatenated they equal the audio length.

## Checks
```bash
cd "$AVG_HOME"
python3 -m avg.qa content <p>      # items inside scenes, order, spacing (before rendering)
python3 -m avg.qa video <p>        # after export: length = audio ±0.15 s, sync table per item
```
The video QA `sync` table measures how much the picture changes in the 1.6 s after each item's `at`;
a value < 0.6 means nothing was drawn then (late or missing drawing) → warning.

## Fixing
| Symptom | Cause | Fix |
|---|---|---|
| drawing late | items too close (< 1.2 s) or scene over-full → engine delays/compresses | fewer items, spread `quote`s |
| drawing early | wrong `quote` matched | correct the quote; `avg.tools resolve`; check `quote_match` ≥ 0.8 |
| slide-up over speech | boundary not in a pause | move boundary to the silence (`avg.tools sentences`) |
| lengths differ | stale scene MP4 | `render --force` that scene, export again |

## Tools
ffmpeg/ffprobe, Whisper word timestamps (`transcript.json`), `avg/align.py`, `avg/qa.py`.

## Next
`avg-assembly-export`.
