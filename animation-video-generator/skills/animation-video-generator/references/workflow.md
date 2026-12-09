# Full workflow — what Claude does, what the user sees

Explain to the user in their language (Arabic by default for this user); keep commands, paths and
technical terms in English.

## 0. Before anything
- `python3 -m avg.doctor` — every check must be OK. If not, `bash setup.sh` or fix the item named.
- Confirm with the user: audio file, project name, identity (`style/` = `reference`), size, fps.
- Make sure no paid service is involved. If the user wants AI-generated images from an external
  service, stop and get explicit approval first (cost + licence).

## 1. Audio → transcript (`avg-audio-transcription`)
`python3 -m avg.pipeline create <p> <audio> --size 1080x1080` then `python3 -m avg.pipeline analyze <p>`.
**Show**: language, duration, loudness before/after, number of words/sentences, and the sentence list
(`python3 -m avg.tools sentences <p>`). **G1**: ask the user to confirm the transcript or correct words.
Corrections go into `transcript.json` (`words[].w` and the sentence `text`), never into the audio.

## 2. Scenes (`avg-scene-segmentation`)
`python3 -m avg.pipeline plan <p>` writes an automatic draft (topic-change segmentation). Read it,
then adjust boundaries by meaning (problem → explanation → solution → conclusion). **Show** the scene
table (id, start–end, one-line idea).

## 3. Visual script (`avg-visual-script`)
Claude writes, per scene: title, hero pose+face, 3–6 items (quote, label, concept/visual). Then
`python3 -m avg.tools resolve <p>` fills times and icons. **Show** the storyboard table:
scene · time · title · items (time, caption, icon) · hero mood.

## 4. Prompts (`avg-image-prompts`) — optional
`python3 -m avg.tools prompts <p>` → `prompts.md`. Only needed if the user wants external generation.

## 5. Content gate (`avg-quality-review`, content) — BLOCKING
`python3 -m avg.qa content <p>` → fix every ERROR, judge every warning, re-run until 0 errors.
Present the storyboard + remaining warnings to the user. After their OK:
`python3 -m avg.qa content <p> --approve --reviewer claude --note "<what the user approved>"`.

## 6. Illustration check (`avg-illustration`)
`python3 -m avg.tools still <p>` → `scenes/scene_NN/still.png`. Look at every still (Read the PNG):
composition, sizes, overlaps, meaning of each icon, Arabic shaping, hero consistency. **Show** the
stills (G3). Changing the storyboard after this requires a new content approval (step 5).

## 7–9. Produce (`avg-hand-animation`, `avg-audio-sync`, `avg-assembly-export`)
`python3 -m avg.pipeline produce <p>` (render all scenes, then export). One scene only:
`python3 -m avg.pipeline render <p> --scene N` then `python3 -m avg.pipeline export <p>`.

## 10. Video gate (`avg-quality-review`, video)
`python3 -m avg.qa video <p>` → specs, length = audio, loudness, black frames, sync table, contact sheet.
Look at `qa/contact_sheet.png` and a few mid-drawing frames. **Show** the result and the MP4.
If anything is below the bar (wrong meaning, clutter, hand glitches, late items), fix and repeat
from the step that owns the problem — do not declare the video done.

## Editing one scene later
Edit that scene in `storyboard.json` (or in the web UI) → step 5 → `render --scene N` → export →
step 10. Cached scenes (same hash) are not re-rendered.
