---
name: avg-style-identity
description: Extracts, documents and saves a reusable visual identity (palette, line weights, frame, hand/text motion rules, hero character, layout) from a reference whiteboard-animation video, or selects an already saved identity, for the animation-video-generator workflow. Use when the user provides a new reference video/style, asks which identities exist, or wants to adjust colours/characters of an identity. Step 0 of animation-video-generator.
---

# avg-style-identity — saved visual identities

> Engine: run commands from `AVG_HOME` = the folder containing `avg/` (in this repository
> `animation-video-generator/`). Part of the `animation-video-generator` workflow — see its SKILL.md for
> the full order, gates and data contracts (`references/data-contracts.md`).

## Purpose
An identity is the set of files every other skill reads, so all videos of a channel look the same.
The default identity `reference` was extracted in phase 1 from `reference/reference.mp4`.

## Files of an identity (`style/`, name `reference`)
| File | Content | Read by |
|---|---|---|
| `palette.json` | named colours (paper_bg, frame_border, outline, skin, hair_orange, suit_gray, blob_beige, accents …) | all |
| `motion.json` | fps, line widths @360px, frame border, sketch colour, slide-up 0.55 s, blank 0.45 s, writing speed 8–11 chars/s | hand-animation, illustration |
| `cast.json` | hero: Open Peeps hair/beard + colour mapping + default outfits; extras | illustration |
| `poses.json` | allowed body poses, crop boxes, colour seed points | illustration, quality-review |
| `concepts.json` | curated meaning → icon list (97 entries, AR+EN meanings) | visual-script |
| `colors.md`, `animation-rules.md` | human documentation | — |
| `../reference-style.md` | full analysis of the reference | — |

Other identities: `styles/<name>/` with the same files (see `avg/config.py: load_style, list_styles`).

## Steps — new identity from a reference video
1. `ffprobe` the video; extract frames: `ffmpeg -i ref.mp4 -vf fps=1 frames/%03d.png` and contact sheets.
2. Measure colours on flat areas (never invent colours): k-means on pixels of each element type;
   write `palette.json` with names that match the keys above.
3. Measure motion: transition type/duration frame-by-frame, writing speed (chars/s), line widths at 360 px.
4. Describe characters, layout, text style in `reference-style.md`; set `cast.json` (hair, beard, colours).
5. Visual test: `python3 tests/visual-test/render_style_test.py` and
   `python3 tests/visual-test/compare_with_reference.py` → compare side by side; iterate.
6. Show the palette swatches and the test frame to the user — **gate: user approves the identity**.

## Rules
- The reference is the source of truth: do not invent colours or effects that are not in it.
- Never copy the reference channel's characters, logo or watermark — reproduce the *style* only.
- Keep keys stable: code looks up colours by name (`outline`, `paper_bg`, `frame_border`, …).

## Tools
ffmpeg/ffprobe, Pillow, numpy, scikit-image (see `../animation-video-generator/references/tools-and-licences.md`).

## Next
`avg-audio-transcription`.
