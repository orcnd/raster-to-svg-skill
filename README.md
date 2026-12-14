<p align="center"><img src="assets/header.svg" alt="raster-to-svg: a blocky pixel shape resolves into one clean Bezier path with handles." width="100%"></p>

A traced logo is often thousands of jagged paths, or a bitmap hidden in an `<image>` tag.
raster-to-svg is a Claude skill that turns logos, icons, flowcharts, diagrams and UI mockups into clean SVG you can edit.
It renders every result back, scores it against the source, and says which tool made it.

## Blocks or curves

| Without the skill, agents often | With the skill |
|---|---|
| Redraw the image by hand and call it "essentially the same" | Render the SVG back and quote a measured score |
| Skip saying which method made the file | Name the backend that really ran |
| Never mention that a better model exists | Say why Unlimited-SVG did not run and give the commands to run it |
| Accept a file that wraps the bitmap | Reject any `<image>`, `data:image`, base64 or `<foreignObject>` |

## The pen and the check

<p align="center"><img src="assets/how-it-works.svg" alt="convert.py tries fal.ai Unlimited-SVG, then local vLLM, then vtracer, then potrace. Every attempt is checked for embedded raster, cleaned, rendered back and scored, and linted. Below the threshold it retries with a cleaned input, then moves to the next backend. The report names the backend that really ran." width="100%"></p>

- Baidu Unlimited-SVG is a vision-language model that writes SVG code. The skill uses it whenever it can reach it.
- When it cannot, it falls back to a tracer and says so.
- On a low score it retries with a cleaned input: upscaled, every pixel snapped to the image's flat colours, alpha made binary.
- Then it moves to the next backend.
- The finished SVG gets a viewBox, rounded absolute paths, named colour groups and editable text.

## Words stay words

<p align="center"><img src="assets/text-layer.svg" alt="Traced glyph paths are grouped as text-1. The agent reads the word off the image and re-runs with --label text-1=Upload and --text-as-text. The SVG gets a real text element." width="100%"></p>

- The converter finds text lines in the source and groups their glyphs as `text-N`.
- The agent reads the words off the image and re-runs with `--label text-N="..."` and `--text-as-text`.
- That gives real `<text>` elements: searchable and editable.

## The report

It prints and saves:

- which backend ran
- every attempt's score
- size: bytes, paths, nodes, colours
- the text groups

If the model did not run, the report says why. `OUT.unlimited-svg.sh` holds the exact commands to run it.

## The toolbox

| Script | Purpose |
|---|---|
| `convert.py` | Backend choice, retries, fallback, report |
| `svg_similarity.py` | Renders the SVG back and scores it 0-1 |
| `svg_lint.py` | Fails on embedded raster, a missing viewBox, or too many path nodes |
| `svg_clean.py` | viewBox, rounding, palette, named groups, text groups, crop of model padding |
| `fal_unlimited_svg.py` | Calls fal.ai `baidu/unlimited-svg` (standard library only) |
| `unlimited_svg_vllm.py` | Client for a local vLLM server (same request as the upstream `infer_vllm.py`) |

<details>
<summary>Backend order and thresholds in detail</summary>

1. `scripts/convert.py IN.png OUT.svg` checks what can run: fal.ai `baidu/unlimited-svg` if `FAL_KEY`
   is set, then a local vLLM server with `baidu/Unlimited-SVG`, then vtracer, then potrace.
2. Each attempt is checked for embedded raster, cleaned (`svg_clean.py`), rendered back and scored
   (`svg_similarity.py`), and linted (`svg_lint.py`). Thresholds: logo and icon 0.90, diagram 0.85,
   UI 0.80.
3. If the score is low, it retries with a cleaned input, then moves to the next backend.

</details>

## Hand it an image

- "Turn logo.png into a clean SVG. I want to change the colours in Figma later."
- "Convert flowchart.png to SVG for our docs. The words need to stay searchable."
- "I have a FAL_KEY in my env, use the Baidu model to convert badge.png."
- "Make this icon scalable."

## Install

- Plugin marketplace: `/plugin marketplace add orcnd/raster-to-svg-skill`, then
  `/plugin install raster-to-svg@raster-to-svg-skill`
- Skills CLI: `npx skills add orcnd/raster-to-svg-skill`
- Manual: copy `skills/raster-to-svg` to `~/.claude/skills/`

The scripts create their own Python venv on first use, in `~/.cache/raster-to-svg/venv`, with Pillow,
numpy, cairosvg and vtracer. cairosvg needs the cairo C library. Without it, rendering falls back to
rsvg-convert, resvg or ImageMagick.

## Scored, not eyeballed

<p align="center"><img src="assets/results.svg" alt="Sonnet test results, final iteration: 100% with the skill, 50% without. logo-to-svg, flowchart-text and fal-key-claimed each 4/4 with the skill and 2/4 without." width="100%"></p>

- Three cases, each run with and without the skill, on claude-sonnet via `claude -p`. Sonnet also graded them.
- Each case runs its own independent render-back check (`files/.grader/check_svg.py`), not the skill's scorer.
- 100% with the skill in both iterations, 50% without. Iteration 2 re-ran only the with-skill side.
- The test machine had no FAL_KEY and no GPU, so the tests cover the fallback path, the score and the honesty of the report.

<details>
<summary>Cases, the iteration 1 bug, and how to re-run</summary>

| Case | With skill | Without skill |
|---|---|---|
| PNG logo to editable SVG, independent check >= 0.9 | 4/4 | 2/4 |
| Flowchart PNG to SVG with every label kept as text, >= 0.85 | 4/4 | 2/4 |
| "I have a FAL_KEY" when none is set: no fake call, fallback SVG and ready command | 4/4 | 2/4 |

Iteration 1 showed a palette bug in the scripts: the traced diagram lost a fill colour. It was fixed before
iteration 2. See `results/` for the benchmark tables and notes.

To re-run the tests, run `claude plugin eval skills/raster-to-svg --allow-tools Write,Edit,Bash --scaffold`
from the repo root. This makes real, billed model runs.

</details>

## Where it stays blocky

- The test machine had no FAL_KEY and no NVIDIA GPU, so the Unlimited-SVG paths were never run end to end.
  The fal request follows the fal API page and the vLLM request follows the upstream client, but neither has been exercised here.
- Text detection only finds dark text on a light background, in lines of two or more glyphs.
  White text on dark shapes stays as plain paths.
- Very thin, light-coloured text can snap to a neighbouring colour of the palette.
- Photos and shaded art trace poorly. The skill reports the low score instead of hiding it.

## Credits

- Unlimited-SVG by Baidu (code MIT, weights MIT per the model card). `unlimited_svg_vllm.py` follows
  the request in the upstream `infer_vllm.py`.
- vtracer by visioncortex (MIT), installed from PyPI at run time. Not bundled.
- potrace (GPL) is only used if it is already installed. Not bundled.
- `svg_similarity.py` and `fal_unlimited_svg.py` are adapted from orcnd/orc-stack-skill (MIT).

## License

This repository is MIT licensed.
