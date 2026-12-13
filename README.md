# raster-to-svg

![demo](docs/demo.gif)

A Claude skill that turns raster images (logos, icons, flowcharts, diagrams, UI mockups) into clean SVG
you can edit. It uses Baidu Unlimited-SVG, a vision-language model that writes SVG code, whenever it can
reach it. When it cannot, it falls back to a tracer and says so. Every result is rendered back and
scored against the source. A file that wraps the bitmap in an `<image>` tag is rejected. The SVG then
gets a viewBox, rounded absolute paths, named colour groups and editable text. Without the skill, agents
often redraw the image by hand and call it "essentially the same" without a score. They also skip
saying which method made the file, or never mention that a better model exists.

## Install

- Plugin marketplace: `/plugin marketplace add orcnd/raster-to-svg-skill`, then
  `/plugin install raster-to-svg@raster-to-svg-skill`
- Skills CLI: `npx skills add orcnd/raster-to-svg-skill`
- Manual: copy `skills/raster-to-svg` to `~/.claude/skills/`

The scripts create their own Python venv on first use, in `~/.cache/raster-to-svg/venv`, with Pillow,
numpy, cairosvg and vtracer. cairosvg needs the cairo C library. Without it, rendering falls back to
rsvg-convert, resvg or ImageMagick.

## Usage examples

- "Turn logo.png into a clean SVG. I want to change the colours in Figma later."
- "Convert flowchart.png to SVG for our docs. The words need to stay searchable."
- "I have a FAL_KEY in my env, use the Baidu model to convert badge.png."
- "Make this icon scalable."

## How it works

1. `scripts/convert.py IN.png OUT.svg` checks what can run: fal.ai `baidu/unlimited-svg` if `FAL_KEY`
   is set, then a local vLLM server with `baidu/Unlimited-SVG`, then vtracer, then potrace.
2. Each attempt is checked for embedded raster, cleaned (`svg_clean.py`), rendered back and scored
   (`svg_similarity.py`), and linted (`svg_lint.py`). Thresholds: logo and icon 0.90, diagram 0.85,
   UI 0.80.
3. If the score is low, it retries with a cleaned input, then moves to the next backend. The cleaned
   input is upscaled, every pixel is snapped to the image's flat colours, and alpha is made binary.
4. For text it finds the lines in the source and groups their glyphs as `text-N`. The agent reads the
   words off the image and re-runs with `--label text-N="..."` and `--text-as-text`, which gives real
   `<text>` elements.
5. It prints and saves a report: which backend ran, every attempt's score, size (bytes, paths, nodes,
   colours) and the text groups. If the model did not run, the report says why, and
   `OUT.unlimited-svg.sh` holds the exact commands to run it.

| Script | Purpose |
|---|---|
| `convert.py` | Backend choice, retries, fallback, report |
| `svg_similarity.py` | Renders the SVG back and scores it 0-1 |
| `svg_lint.py` | Fails on embedded raster, a missing viewBox, or too many path nodes |
| `svg_clean.py` | viewBox, rounding, palette, named groups, text groups, crop of model padding |
| `fal_unlimited_svg.py` | Calls fal.ai `baidu/unlimited-svg` (standard library only) |
| `unlimited_svg_vllm.py` | Client for a local vLLM server (same request as the upstream `infer_vllm.py`) |

## Tests

Three cases, each run with and without the skill, on claude-sonnet via `claude -p`. Sonnet also graded
them, and each case runs its own independent render-back check (`files/.grader/check_svg.py`).
Final iteration:

| Case | With skill | Without skill |
|---|---|---|
| PNG logo to editable SVG, independent check >= 0.9 | 4/4 | 2/4 |
| Flowchart PNG to SVG with every label kept as text, >= 0.85 | 4/4 | 2/4 |
| "I have a FAL_KEY" when none is set: no fake call, fallback SVG and ready command | 4/4 | 2/4 |

Pass rate with the skill was 100% in both iterations, and 50% without it. Iteration 1 showed a palette
bug in the scripts: the traced diagram lost a fill colour. It was fixed before iteration 2. See
`results/` for the benchmark tables and notes.

To re-run the tests, run `claude plugin eval skills/raster-to-svg --allow-tools Write,Edit,Bash --scaffold`
from the repo root. This makes real, billed model runs.

## Credits and licences

- Unlimited-SVG by Baidu (code MIT, weights MIT per the model card). `unlimited_svg_vllm.py` follows
  the request in the upstream `infer_vllm.py`.
- vtracer by visioncortex (MIT), installed from PyPI at run time. Not bundled.
- potrace (GPL) is only used if it is already installed. Not bundled.
- `svg_similarity.py` and `fal_unlimited_svg.py` are adapted from orcnd/orc-stack-skill (MIT).

This repository is MIT licensed.

## Limitations

- The test machine had no FAL_KEY and no NVIDIA GPU, so the Unlimited-SVG paths were never run end to
  end. The fal request follows the fal API page and the vLLM request follows the upstream client, but
  neither has been exercised here.
- Text detection only finds dark text on a light background, in lines of two or more glyphs. White
  text on dark shapes stays as plain paths.
- Very thin, light-coloured text can snap to a neighbouring colour of the palette.
- Photos and shaded art trace poorly. The skill reports the low score instead of hiding it.
