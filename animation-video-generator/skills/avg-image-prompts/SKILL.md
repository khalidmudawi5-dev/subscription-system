---
name: avg-image-prompts
description: Generates consistent text-to-image prompts (style core, negative prompt, hero, icons, vignettes) for every scene of a whiteboard-animation storyboard, from the saved visual identity, for the animation-video-generator workflow. Use when the user wants custom illustrations from an external or local image generator, or needs a prompt sheet for designers. Optional step 4 - the default engine draws from free local assets and does not need these prompts.
---

# avg-image-prompts

> Engine: run commands from `AVG_HOME` = the folder containing `avg/` (in this repository
> `animation-video-generator/`). Part of the `animation-video-generator` workflow — see its SKILL.md for
> the full order, gates and data contracts (`references/data-contracts.md`).

## Inputs → outputs
`storyboard.json` + `prompts/prompts.json` (identity templates) → `prompts.json` + `prompts.md` in the project.

## Steps
```bash
cd "$AVG_HOME" && python3 -m avg.tools prompts <p>
```
Then review `prompts.md`: one hero prompt per scene (same character description every time = consistency),
one icon prompt per item built from its `visual`, one shared negative prompt.

## Rules
- **Never send prompts to a paid service without the user's explicit approval** (state the service and
  its cost first). Free/local options (e.g. a locally run open model) still need the user's OK because of
  install size and licence.
- Prompts never ask for text/letters — captions are typeset by the engine.
- Keep `style_core` and the hero description identical across all prompts (+ fixed seed when supported).
- Generated images must be palette-snapped to `style/palette.json`, background-removed, and given an
  ink mask before `avg-illustration` can animate them (sketch = outlines, then colour).
- Do not imitate the reference channel's characters or watermark.

## Templates
`prompts/prompts.json` (`style_core`, `negative`, `templates.hero_character|icon|vignette|big_symbol|…`),
explained in `prompts/image-prompts.md`.

## Next
`avg-quality-review` (content gate).
