---
name: avg-scene-segmentation
description: Splits a timed transcript into connected scenes by meaning (topic change, discourse markers, narrative role) - not by pauses alone - for the animation-video-generator workflow, writing scene boundaries into storyboard.json. Use after transcription, when the user wants scenes merged/split/moved, or when a whiteboard video's scenes feel too long, too short or cut mid-idea. Step 2 of animation-video-generator.
---

# avg-scene-segmentation

> Engine: run commands from `AVG_HOME` = the folder containing `avg/` (in this repository
> `animation-video-generator/`). Part of the `animation-video-generator` workflow — see its SKILL.md for
> the full order, gates and data contracts (`references/data-contracts.md`).

## Inputs → outputs
`transcript.json` → `storyboard.json` with `scenes[].{id,start,end,text}` (plus a draft of the rest).

## Steps
1. Automatic draft:
   ```bash
   cd "$AVG_HOME" && python3 -m avg.pipeline plan <p>
   ```
   `avg/planner.py: segment()` = dynamic programming over sentence cuts maximising
   topic change (1 − cosine of multilingual sentence embeddings either side) + discourse markers
   («لكن، الحل، تذكر، أخيراً، أولاً…», "but, the solution, remember…") + a small pause bonus,
   minus deviation from the target length (~22 s; reference 25 s) and overflow (> 6 visual beats).
2. Claude reviews the draft against the meaning of the talk. Typical narrative roles:
   hook / problem → cause → solution / steps → reminder / conclusion. Move a boundary when a scene
   starts in the middle of an idea or mixes two ideas. Use `python3 -m avg.tools sentences <p>` to see
   sentence times; a boundary always sits between two sentences.
3. Boundary time = midpoint of the silence between the two sentences − 0.25 s (so the slide-up
   happens during the pause). First scene starts at 0, the last ends at the audio duration, scenes are
   contiguous.
4. Show the user the scene table (id · start–end · one-line idea).

## Rules
- Scene length 8–35 s (hard minimum 4 s); ~3 scenes per 80 s as in the reference.
- Never split inside a sentence; never cut on pauses only.
- An opening question stays with the hook scene.
- Changing boundaries invalidates items' times: re-run `avg-visual-script` for the affected scenes.

## Tools
numpy, onnxruntime + tokenizers (paraphrase-multilingual-mpnet-base-v2), `avg/planner.py`, `avg/nlp.py`.

## Next
`avg-visual-script`.
