---
name: avg-hand-animation
description: Animates whiteboard scenes with a realistic hand holding a pencil that actually draws - grey pencil sketch first, then colour fill, Arabic text written right-to-left stroke by stroke, pen lifts and curved travel between strokes, hand leaving and re-entering the frame, slide-up transition, no zoom or pan - and renders each scene to its own MP4. Use when rendering or re-rendering one or all scenes, or when the hand, strokes, timing or transition look unnatural. Step 7 of animation-video-generator.
---

# avg-hand-animation

> Engine: run commands from `AVG_HOME` = the folder containing `avg/` (in this repository
> `animation-video-generator/`). Part of the `animation-video-generator` workflow — see its SKILL.md for
> the full order, gates and data contracts (`references/data-contracts.md`).

## Inputs → outputs
Approved storyboard (content gate passed) → `scenes/scene_NN/scene.mp4` (+ `preview.png`, `thumb.png`,
`render.json`). Video only; audio is added at export.

## Steps
```bash
cd "$AVG_HOME"
python3 -m avg.pipeline render <p>               # all scenes (cached scenes skipped)
python3 -m avg.pipeline render <p> --scene 3     # only scene 3
python3 -m avg.pipeline render <p> --scene 3 --force
```
Render refuses to start without content approval (`avg-quality-review`). Speed ≈ real time on 4 cores.
The cache key = scene JSON + size + fps + identity + hash of the drawing code/assets, so editing a scene
or upgrading the engine re-renders exactly what changed.

## Technique (why it reads as a real hand)
1. **Draw-on from the artwork itself** (`avg/drawing.py`): the ink mask is skeletonised, strokes are
   ordered (top-to-bottom for drawings; right-to-left with dots allowed for Arabic), and every ink pixel
   inherits its reveal time from the nearest skeleton pixel. The pencil tip position comes from the same
   plan, so the line appears exactly under the tip — hand and line can never drift apart.
2. **Two phases** per drawing: light-grey sketch (identity `sketch_line_color`, alpha 0.85), then colour
   revealed in soft zig-zag bands with the pencil hatching inside the shape.
3. **Hand** (`avg/hand.py`, `assets/hand/hand_pencil.svg`): original semi-realistic hand + wooden pencil,
   tip at a known point; the forearm is long enough to always leave the frame. Pen lifts = small scale-up
   and a softer, offset shadow; travel between strokes follows an eased bowed curve; gaps > 1.5 s → the
   hand exits bottom-right and re-enters; wrist rotation follows position + writing tremor; light EMA
   smoothing.
4. **Timing**: each item starts when its quote is spoken (`at`); the title is written at 8–11 chars/s;
   everything is compressed if needed to finish before the slide-up; the hand leaves before it.
5. **Transition**: the composition slides up out of frame in the last 0.55 s (ease-in), the frame border
   stays fixed; the next scene starts on blank paper. No zoom, no pan.

## Review
Look at 6–8 frames mid-drawing (e.g. `ffmpeg -ss T -i scene.mp4 -frames:v 1 f.png`): tip on the line,
no hand cut-off, no flicker, sketch before colour, Arabic written right-to-left.

## Tools
numpy, scipy (`distance_transform_edt`), scikit-image (`skeletonize`), Pillow, cairosvg, ffmpeg/libx264
(crf 18, yuv420p).

## Next
`avg-audio-sync`.
