---
name: avg-assembly-export
description: Assembles the rendered scene clips of a whiteboard-animation project into the final MP4 with the loudness-normalised original voice (H.264 + AAC 48 kHz, faststart, 1080x1080 24 fps by default), copies the asset credits, and supports re-exporting after a single scene is re-rendered. Use when scenes are rendered and the final video is needed, after editing one scene, or to change the output size. Step 9 of animation-video-generator.
---

# avg-assembly-export

> Engine: run commands from `AVG_HOME` = the folder containing `avg/` (in this repository
> `animation-video-generator/`). Part of the `animation-video-generator` workflow — see its SKILL.md for
> the full order, gates and data contracts (`references/data-contracts.md`).

## Steps
```bash
cd "$AVG_HOME"
python3 -m avg.pipeline export <p>           # concat scenes + mux voice -> projects/<p>/final.mp4
python3 -m avg.pipeline produce <p>          # render (cached) + export in one go
```
- Scenes are joined with the ffmpeg concat demuxer (stream copy — no re-encode, no quality loss).
- The voice master is muxed as AAC 192 kb/s, 48 kHz; `-shortest`; `+faststart` for web playback.
- `CREDITS.md` is copied next to the video (OpenMoji attribution must go into the video description).

## Changing format
Size/identity are project settings: `project.json` (`width`, `height`, `style`) or the web UI settings →
all scenes re-render (different cache key) → export. Supported sizes: 1080x1080 (reference),
1920x1080, 1080x1920; fps 24 (reference).

## After export
Run `avg-quality-review` (video gate). Deliver: `final.mp4`, `CREDITS.md`, and the contact sheet.

## Tools
ffmpeg (concat demuxer, AAC encoder), `avg/render.py: export_final`.
