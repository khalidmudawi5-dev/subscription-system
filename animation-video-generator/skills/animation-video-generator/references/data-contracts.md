# Data contracts (shared by every avg-* skill)

All files live in `projects/<name>/`. Times are seconds from the start of the audio (float).
Machine-readable schema of the storyboard: `schemas/storyboard.schema.json`.

## project.json (written by `avg.pipeline`)
```json
{"name": "ep1", "input": "input.mp3", "width": 1080, "height": 1080, "fps": 24, "style": "reference",
 "status": "created|analyzing|analyzed|planned|awaiting_review|rendering|rendered|exported|error",
 "language": "ar", "duration": 66.95, "loudness": {"input_lufs": -17.2, "output_lufs": -16.1}, "scenes": 4,
 "final": "final.mp4"}
```

## transcript.json (avg-audio-transcription)
```json
{"language": "ar", "language_probability": 0.99, "duration": 66.95,
 "words": [{"w": "هل", "s": 0.0, "e": 0.22, "p": 0.99}],
 "sentences": [{"id": 0, "text": "...", "start": 0.0, "end": 6.86, "w0": 0, "w1": 11}]}
```
`w0..w1` = inclusive word-index range. Sentences are visual beats, cut at punctuation / long pauses /
natural break points (never after a function word such as «ثم», «أن», "and").

## storyboard.json (avg-scene-segmentation + avg-visual-script)
```json
{"version": 2, "director": "claude|heuristic|llm", "duration": 66.95, "language": "ar",
 "scenes": [{
   "id": 1, "start": 0.0, "end": 23.33, "text": "spoken words of the scene",
   "title": {"text": "يومك يمر بسرعة"},
   "emotion": "worried|tired|thinking|explaining|happy|calm",
   "hero": {"show": true, "pose": "MediumWB", "face": "Tired"},
   "items": [{
      "at": 7.44,                      "quote": "وتفتح هاتفك",          "quote_match": 0.95,
      "label": "الهاتف أولاً",          "concept": "phone",             "visual": "smartphone full of notifications",
      "icon": "1F4F1",                 "sentence_ids": [1],
      "alternatives": [{"icon": "1F514", "concept": "notifications"}]}]}]}
```
Rules (enforced by `avg.qa content`): scenes contiguous from 0 to the audio end; each ≥ 4 s;
title ≤ ~5 words; ≤ 6 items per scene, in spoken order, each `at` inside its scene and ≥ 0.8 s
before its end; captions ≤ 3–4 words; icons exist in `vendor/openmoji/color/svg/<hex>.svg`;
`hero.pose` ∈ `style/poses.json` (entries with `seeds`), `hero.face` ∈ the Open Peeps faces.
A director may give `quote` + `visual` only; `python3 -m avg.tools resolve` fills `at`, `icon`,
`alternatives`.

## qa_content.json (avg-quality-review, content gate)
```json
{"checked": "...", "storyboard_hash": "md5", "errors": [], "warnings": [], "stats": {},
 "approved": true, "reviewer": "claude", "note": "approved with the user", "approved_at": "..."}
```
Approval is valid only while `storyboard_hash` equals the hash of the current `storyboard.json`.

## scenes/scene_NN/render.json (avg-hand-animation)
Frames, duration, hash of (scene + size + fps + identity + render-code version), render seconds.
`scene.mp4` = video only (H.264, yuv420p), exactly the scene's duration.

## qa_video.json (avg-quality-review, video gate)
```json
{"passed": true, "errors": [], "warnings": [],
 "info": {"video": "h264 1080x1080 24/1", "audio": "aac 48000Hz", "duration": 66.92,
          "loudness_lufs": -16.1, "true_peak_dbfs": -4.5,
          "sync": [{"scene": 1, "label": "...", "at": 7.44, "change": 6.3}],
          "contact_sheet": "qa/contact_sheet.png"}}
```
