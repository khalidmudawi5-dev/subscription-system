---
name: avg-quality-review
description: Quality gates of the animation-video-generator workflow. Content review (blocking) checks the storyboard - scene coverage, titles, captions, Arabic wording, icon meaning, timing, hero poses - and records an approval that rendering requires; video review checks the exported MP4 - specs, length vs audio, loudness, black frames, drawing/speech sync - and builds a contact sheet for visual inspection. Use before any rendering, after any storyboard edit, and before declaring a video finished.
---

# avg-quality-review

> Engine: run commands from `AVG_HOME` = the folder containing `avg/` (in this repository
> `animation-video-generator/`). Part of the `animation-video-generator` workflow — see its SKILL.md for
> the full order, gates and data contracts (`references/data-contracts.md`).

## Gate G2 — content review (before production, blocking)
```bash
cd "$AVG_HOME"
python3 -m avg.qa content <p>                       # errors (block) + warnings
python3 -m avg.qa content <p> --approve --reviewer claude --note "approved with the user on <date>"
```
Automatic checks (`avg/qa.py: check_content`):
- **errors**: missing transcript/storyboard; scenes not contiguous / not covering 0→audio end; scene < 4 s;
  empty or > ~5-word title; > 6 items; item without time, outside its scene or out of spoken order;
  caption > 4 words; missing icon file; unknown pose/face.
- **warnings**: title/caption starting or ending with a function word (fragment); caption not in the
  speech language; repeated title; repeated icons (scene / previous scene); items < 1.2 s apart; sparse
  scene (> 9 s per item); scene < 8 s or > 40 s; storyboard still an automatic draft.

Claude's manual review — do all of these before approving:
1. Read each scene's text, title and captions together: does every caption mean what is said at its time?
   Is the Arabic correct and natural? No invented words.
2. Does each icon express its caption (`avg.tools icon-search` to compare)? Nothing contradictory or
   culturally inappropriate.
3. Do scenes follow the narrative (problem → solution → conclusion)? Hero mood fits?
4. Present the storyboard table and the remaining warnings to the user; approve only after their OK.

Approval is stored in `qa_content.json` with the storyboard's hash: any later edit voids it, and
`avg.pipeline render` refuses to run until the storyboard is approved again.

## Gate G4 — video review (after export)
```bash
python3 -m avg.qa video <p>         # writes qa_video.json + qa/contact_sheet.png; exit 1 on errors
```
Checks: H.264/AAC streams; size and fps = project; video length = voice length ±0.15 s; loudness -16 ±1
LUFS, true peak ≤ -1 dBFS; no black segments; sync table (see `avg-audio-sync`).
Then look at `qa/contact_sheet.png` (4 frames per scene) and some mid-drawing frames and judge like a
viewer: meaning, clutter, hand realism, transitions, text readability. **If below the required level,
fix in the owning skill and repeat — do not declare the video complete.**

## Tools
`avg/qa.py`, ffmpeg/ffprobe (`ebur128`, `blackdetect`), numpy, Pillow.

## Next
After G2 → `avg-illustration`. After G4 → deliver to the user.
