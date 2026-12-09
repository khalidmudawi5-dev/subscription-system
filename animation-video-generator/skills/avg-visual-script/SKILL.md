---
name: avg-visual-script
description: Writes the visual script of each scene of a whiteboard animation - headline title, hero character pose and expression, and 3-6 illustrated beats (exact spoken quote, short caption, what to draw) timed to the words - for the animation-video-generator workflow. Claude acts as the art director here. Use after scene segmentation, when titles/captions/drawings do not express the meaning, or when the user asks to change what a scene shows. Step 3 of animation-video-generator.
---

# avg-visual-script — Claude is the art director

> Engine: run commands from `AVG_HOME` = the folder containing `avg/` (in this repository
> `animation-video-generator/`). Part of the `animation-video-generator` workflow — see its SKILL.md for
> the full order, gates and data contracts (`references/data-contracts.md`).

## Inputs → outputs
`transcript.json` + scene boundaries in `storyboard.json` → each scene gets `title`, `emotion`,
`hero`, `items[]` (see data contracts). Set `"director": "claude"` at the top level.

## Steps
1. For each scene read its words with times: `python3 -m avg.tools words <p> --from S --to E`.
2. Write, in the speech language (Arabic → simple Modern Standard Arabic, correct spelling):
   - **title**: 2–5 words naming the scene's main idea, rephrased — never a phrase cut from a sentence
     (✗ «أحياناً أن يومك يمر», ✓ «يومك يمر بسرعة»).
   - **emotion** → hero (pose, face) using the table below.
   - **items**: one per key idea in spoken order, ≈ one every 3–5 s, max 6:
     - `quote`: 2–5 consecutive words copied exactly from the speech where the idea is said (gives the time);
     - `label`: 1–3 words a viewer understands alone, carrying the idea (✓ «ساعة تركيز», ✗ «ساعة»,
       ✗ «مهام فقط وابدأ»);
     - `concept`: an id from `style/concepts.json` if one fits exactly, else omit;
     - `visual`: concrete English description of one drawable object ("smartphone full of notifications").
3. Check the drawable meaning: `python3 -m avg.tools icon-search "<visual>"` (AR or EN). Pick an icon
   whose meaning matches — never one that contradicts the text (✗ snail for "passes quickly"). Set
   `icon` directly when you pick from the search results; keep 3–5 `alternatives` for the editor.
4. Fill times/icons deterministically: `python3 -m avg.tools resolve <p>` (prints quotes not found —
   fix them to the exact spoken words).
5. Show the user the storyboard table; then hand over to `avg-quality-review` (content gate).

## Hero emotion table (`style/poses.json`, Open Peeps faces)
| emotion | when | pose | face |
|---|---|---|---|
| worried | problem, pressure, loss | BlazerPantsWB | Concerned |
| tired | exhaustion, wasted day | MediumWB | Tired |
| thinking | question, reflection, doubt | CrossedArmsWB | Suspicious |
| explaining | advice, steps, solution | PointingFingerWB | Explaining |
| happy | success, celebration, positive end | WalkingWB | SmileBig |
| calm | rest, balance | EasingWB | Calm |
The hero is the same person in every scene (`style/cast.json`); only pose and face change.

## Rules
- Text inside images is never generated; titles/captions are typeset by the engine (Cairo, RTL).
- No repeated icon inside a scene; avoid repeating the previous scene's icons.
- Items must start ≥ 0.8 s before the scene ends; leave ≥ 1.2 s between items.
- Offline fallback without Claude: `python3 -m avg.pipeline plan` heuristics (embeddings), or the optional
  local LLM (`AVG_LLM`, see tools-and-licences) — both need this review afterwards.

## Tools
Claude; `avg/tools.py` (words, icon-search, resolve); `avg/library.py` (OpenMoji + concepts search);
`avg/align.py` (quote → word time, Arabic-normalised fuzzy match).

## Next
`avg-image-prompts` (optional) → `avg-quality-review` (content).
