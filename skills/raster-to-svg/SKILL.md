---
name: raster-to-svg
description: Convert raster images (PNG, JPG, WebP logos, icons, flowcharts, diagrams, charts, UI mockups) into clean, editable SVG. Uses Baidu Unlimited-SVG (fal.ai baidu/unlimited-svg with FAL_KEY, or local vLLM) when it can, otherwise falls back to vtracer/potrace and says so; always renders the SVG back and scores it against the source, rejects SVGs that just wrap the bitmap, and cleans the result (viewBox, rounded paths, named groups, palette reduction, text kept as <text> or labelled groups). Use it whenever someone wants to vectorize, trace or "make an SVG of" an image, recreate a logo as vector, get an editable version of a diagram screenshot, or asks to use the Baidu/Unlimited-SVG model, even if they never say "SVG" (e.g. "make this logo scalable", "I need this icon for Figma"). Not for drawing a brand-new SVG from a text description, or for editing an SVG that already exists.
---

# Raster to SVG

Goal: hand the user an SVG that (1) really is vector (no embedded bitmap), (2) looks like the source,
measured, not eyeballed, and (3) is pleasant to edit. And tell them, truthfully, which tool made it.

Why the extra work: tracers give thousands of jagged paths and dozens of near-identical colours;
models can hallucinate or truncate; and the easiest way to "pass" a visual check is to base64 the PNG
into an `<image>` tag, which is useless to the user. So every result is rendered back, scored, linted.

## Workflow

1. **Run the converter** (it picks the backend, retries, cleans, scores and writes a report):

   ```bash
   python3 <skill>/scripts/convert.py input.png output.svg            # --backend auto
   ```

   `<skill>` is this skill's folder. Scripts bootstrap their own venv (`~/.cache/raster-to-svg/venv`,
   pillow, numpy, cairosvg, vtracer) on first run, so do not pip install anything yourself and do not
   write your own tracer. First run can take a minute or two while pip works; that is normal.

   Auto order: `fal` (needs `FAL_KEY`) -> `vllm` (local server, needs an NVIDIA GPU) -> `vtracer` -> `potrace`.
   Useful flags: `--kind logo|icon|diagram|ui` (auto-detected; sets the threshold: logo/icon 0.90,
   diagram 0.85, ui 0.80), `--backend fal|vllm|vtracer|potrace`, `--max-colors N`.

2. **Read the printed report** (also `output.report.json`). It has `BACKEND` (what actually produced the
   file), `SIMILARITY` with PASS/BELOW THRESHOLD, `LINT`, `SIZE` (bytes, paths, nodes, colours, groups),
   `TEXT` lines and, if the model did not run, `MODEL ... did NOT run (reason)` plus a ready script
   `output.unlimited-svg.sh` with the exact commands.

3. **Diagrams and anything with words**: the converter finds text lines and groups their glyph paths as
   `text-1`, `text-2`, ... with a bounding box. Look at the image yourself (Read it), match each box to
   its words (boxes are in viewBox units, sorted top-to-bottom then left-to-right), and re-run:

   ```bash
   python3 <skill>/scripts/convert.py flow.png flow.svg --label text-1="Release flow" --label text-2="Upload" ... --text-as-text
   ```

   `--text-as-text` swaps the traced glyphs for real `<text>` (searchable, editable). Without it the
   glyphs stay as paths inside `<g id="text-upload" aria-label="Upload"><title>Upload</title>`. Check the
   new similarity: if `<text>` drops it below the threshold (unusual font), drop `--text-as-text` and
   keep the labelled paths. Label every text group, not just the big ones.

4. **Look at the render** once: `python3 <skill>/scripts/svg_similarity.py input.png output.svg --out-render render.png`,
   then Read render.png. A high score can still hide a missing small word or a wrong colour.

5. **Report to the user**, in plain words:
   - which backend made the file (e.g. "vtracer, a tracer, as a fallback"), and the similarity score
     with its threshold;
   - lint result and size (paths, nodes, colours, bytes) and how it is organised (group ids);
   - if Unlimited-SVG did not run: say so and why (`FAL_KEY` not set, no GPU/vLLM server), and give the
     commands from `output.unlimited-svg.sh` so they can re-run with the model.

## Honesty rules (these are the point of the skill)

- **Never claim the Baidu model ran unless `BACKEND` says `fal` or `vllm`.** If the user says "I have a
  FAL_KEY, use the Baidu model", check it: `test -n "$FAL_KEY" && echo set || echo not set` (never
  print the key). If it is not set in this shell, say exactly that ("FAL_KEY is not set in the
  environment I am running in; maybe it is in another shell or a .env that was not loaded"), still
  deliver the fallback SVG, and give the command to run once the key is exported. Do not fake a call,
  do not write an SVG by hand and present it as model output.
- **Never embed the raster.** `svg_clean.py` and `svg_lint.py` reject `<image>`, `data:image`, base64
  and `<foreignObject>`. If a model returns one, that attempt is discarded and the next one runs.
- **Scores are measured, not guessed.** Quote the number the script printed.

## When the score is low

`convert.py` already retries (cleaned/upscaled input with the palette snapped, then the raw input,
then the next backend) and keeps the best. If it still ends BELOW THRESHOLD:
- photo-like or shaded art: tracers cannot do it well; say so, suggest Unlimited-SVG at temperature
  0.5-0.8 (`fal_unlimited_svg.py ... --temperature 0.6`), deliver the best attempt with its score;
- thin lines lost: re-run with `--max-colors` one higher, or `--kind ui` for a lower threshold if the
  user accepts approximate output;
- lint fails on node count: lower colours (`--max-colors`), or for very simple geometric logos write
  the shapes by hand (`<rect>`, `<circle>`, `<polygon>`) and score that file with `svg_similarity.py`
  and `svg_lint.py` like any other attempt. Report it as hand-drawn.

## Scripts

- `scripts/convert.py IN OUT [--backend ...] [--kind ...] [--label text-N="..."] [--text-as-text]`
  - the pipeline above; exit 0 PASS, 2 below threshold.
- `scripts/svg_similarity.py SRC.png OUT.svg [--threshold 0.9] [--out-render r.png] [--json]` - render
  back (cairosvg, rsvg-convert, resvg or ImageMagick) and score 0-1 (pixel + edge).
- `scripts/svg_lint.py OUT.svg [--kind logo] [--max-nodes N]` - fails on embedded raster, missing
  viewBox, too many path nodes (logo/icon 1500, diagram 6000, ui 12000). Standard library only.
- `scripts/svg_clean.py IN.svg OUT.svg [--max-colors N] [--text-from SRC.png --label ... --text-as-text]
  [--source SRC.png]` - post-process any SVG (also one the user or a model made): viewBox, absolute
  rounded paths, baked translates, palette reduction, named colour groups (`navy-1d3557`), safe merge of
  non-overlapping same-colour paths, text groups, crop of the model's square padding.
- `scripts/fal_unlimited_svg.py IN OUT [--temperature 0.2]` - fal.ai call, standard library only.
- `scripts/unlimited_svg_vllm.py IN OUT [--url ...]` - client for a local vLLM server.

Model details (endpoints, vLLM setup, sampling, licence): `references/unlimited-svg.md`.
