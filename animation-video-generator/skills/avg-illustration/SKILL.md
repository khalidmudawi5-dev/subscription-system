---
name: avg-illustration
description: Builds the illustrations and layout of each whiteboard-animation scene in the saved identity - consistent hero character (Open Peeps, recoloured), meaning-matched OpenMoji icons recoloured to the palette, beige blob, header title with double underline, RTL Arabic captions - and renders a still of every scene's final composition for review. Use after the content gate, when drawings look wrong, sparse, cluttered or off-palette, or to add new poses/icons/characters. Step 6 of animation-video-generator.
---

# avg-illustration

> Engine: run commands from `AVG_HOME` = the folder containing `avg/` (in this repository
> `animation-video-generator/`). Part of the `animation-video-generator` workflow — see its SKILL.md for
> the full order, gates and data contracts (`references/data-contracts.md`).

## Inputs → outputs
Approved `storyboard.json` + identity → `scenes/scene_NN/still.png` (final composition, no animation).
The same builder (`avg/scene.py: build_scene`) feeds `avg-hand-animation`, so the still is exactly
the last frame before the slide-up.

## Steps
```bash
cd "$AVG_HOME" && python3 -m avg.tools still <p>            # all scenes
python3 -m avg.tools still <p> --scene 2                    # one scene
```
Look at every still (open the PNG) and check: hero same person and same scale in all scenes; icons
express the caption; nothing overlaps; captions readable (≥ 30 px at 1080) and correctly shaped RTL;
title one line if possible; balanced composition (no big empty quadrant); colours only from the palette.
Show the stills to the user (gate G3). Changes to the storyboard need a new content approval.

## How it works
- **Hero** (`avg/characters.py`): Open Peeps body/face/hair rendered by `tools/peeps/render_peep.js`
  (react-peeps), key-coloured layers classified back (skin/hair/beard/clothes), filled with the
  identity's colours via seed points in `style/poses.json`; fixed `unit_px` keeps the scale constant.
- **Icons** (`avg/library.py`): OpenMoji SVG, every colour snapped to the nearest palette colour in Lab;
  ink mask from a fill-less render (needed for the sketch phase).
- **Layout** (`avg/scene.py`): square / landscape / portrait boxes; hero left over a beige blob; header
  title with double tan underline; icon grid filled right-to-left that adapts to the number of items:
  every grid that fits them is tried and the one with the biggest drawings wins (size never grows when
  items are added; an incomplete last row is centred). Checked by `tests/test_layout_hand.py`.
- **Text** (`avg/text.py`): Cairo Bold with raqm shaping, wrapped to the cell width.

## Extending
- New pose: add it to `style/poses.json` (view_box + seeds; label seeds with
  `characters.debug_components(body, out.png, h)`).
- New concept icon: add `{id, meaning (AR+EN), icon}` to `style/concepts.json`.
- Extra characters: `style/cast.json` → `extras`.

## Tools
node + react-peeps, skia-python, svgelements, cairosvg, Pillow, numpy, scipy, scikit-image, raqm;
assets: Open Peeps (CC0), OpenMoji (CC BY-SA 4.0), Cairo (OFL).

## Next
`avg-hand-animation`.
