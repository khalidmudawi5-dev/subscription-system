---
name: animation-video-generator
description: Turns a voice recording (MP3/WAV, Arabic or English) into a hand-drawn whiteboard explainer video (MP4) in a saved visual identity - cream paper, tan frame, flat palette, realistic hand drawing with a pencil, RTL Arabic writing, slide-up transitions. Orchestrates the avg-* sub-skills (transcription, scene segmentation, visual script, prompts, illustration, hand animation, audio sync, quality review, export) with mandatory quality gates. Use when the user asks to make a whiteboard / doodle / hand-drawn animation video from audio, to edit or re-render one scene of such a project, or to review or export one.
---

# Animation Video Generator — orchestrator

Audio → transcript → scenes → visual script → (content review gate) → illustrations → hand-drawn
animation → audio sync → video QA → final MP4. Every step is a sub-skill that can also be called alone.

## Where the engine lives

`AVG_HOME` = the folder that contains `avg/`, `style/`, `assets/` (in this repository:
`animation-video-generator/`). All commands below run from there:

```bash
cd "$AVG_HOME"
```

First use on a machine: `bash setup.sh` (free/open-source tools only — see
`references/tools-and-licences.md`). Check with `python3 -m avg.doctor`.

## Workflow (run the sub-skills in this order)

| # | Sub-skill | Produces | Gate |
|---|---|---|---|
| 0 | `avg-style-identity` | `style/` (palette, motion, cast) — once per identity | identity approved by the user |
| 1 | `avg-audio-transcription` | `voice_master.wav`, `transcript.json` | G1: transcript read back and correct |
| 2 | `avg-scene-segmentation` | `storyboard.json` (scene boundaries) | scenes follow topic changes, not pauses only |
| 3 | `avg-visual-script` | `storyboard.json` (titles, hero, items, timing) | — |
| 4 | `avg-image-prompts` | `prompts.md/json` (optional external generators) | no paid service without user approval |
| 5 | `avg-quality-review` → **content** | `qa_content.json` | **G2 (blocking): content approved** |
| 6 | `avg-illustration` | `scenes/scene_NN/still.png` | G3: stills reviewed visually |
| 7 | `avg-hand-animation` | `scenes/scene_NN/scene.mp4` | — |
| 8 | `avg-audio-sync` | sync report | items appear on their words |
| 9 | `avg-assembly-export` | `final.mp4`, `CREDITS.md` | — |
| 10 | `avg-quality-review` → **video** | `qa_video.json`, `qa/contact_sheet.png` | **G4: video QA passed** |

Rules for the orchestrator:

1. **Never render before G2.** `avg.pipeline render/produce` refuses to run unless `qa_content.json`
   approves the *current* storyboard (hash-checked). Do not use `--skip-qa` unless the user asks.
2. Show the user the result of each important stage (transcript summary, storyboard table, stills,
   contact sheet) and wait for approval when the stage is a gate.
3. To change one scene: edit only that scene in `storyboard.json` → content QA → approve →
   `python3 -m avg.pipeline render <project> --scene N` → export. Other scenes stay cached.
4. Keep the original voice unchanged (only loudness-normalised). No music unless the user asks.
5. Output defaults: 1080×1080, 24 fps, H.264 + AAC. Other sizes: 1920x1080, 1080x1920.
6. Do not use paid images, APIs or services without the user's explicit approval
   (see `references/tools-and-licences.md`).

## Quick paths

```bash
# new project: analysis + automatic draft, stops at the review gate
python3 -m avg.pipeline prepare <project> path/to/voice.mp3 --size 1080x1080 --style reference
# ... run avg-visual-script + avg-quality-review (content) ...
python3 -m avg.qa content <project> --approve --reviewer claude --note "reviewed with user"
python3 -m avg.pipeline produce <project>         # render all scenes + export
python3 -m avg.qa video <project>                 # final QA + contact sheet
```

Web UI for the user (upload, identity, size, review/approve, scene preview, edit one scene, export):
`python3 webui/app.py` → http://127.0.0.1:8090

## Project folder

`projects/<name>/` — see `references/data-contracts.md` for every file and its schema:
`input.*`, `project.json`, `voice_master.wav`, `transcript.json`, `storyboard.json`,
`qa_content.json`, `prompts.md`, `scenes/scene_NN/{still.png, scene.mp4, preview.png, thumb.png, render.json}`,
`final.mp4`, `qa_video.json`, `qa/contact_sheet.png`, `CREDITS.md`, `log.txt`.

## References

- `references/workflow.md` — the full step-by-step run with the user, including what to show at each gate.
- `references/data-contracts.md` — JSON schemas shared by all sub-skills.
- `references/tools-and-licences.md` — every tool/library/model per skill, licences, paid/API notes.
- `../../reference-style.md` — the visual identity extracted from the reference video (phase 1).
