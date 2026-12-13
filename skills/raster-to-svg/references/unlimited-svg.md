# Baidu Unlimited-SVG

Source: https://github.com/baidu/Unlimited-SVG (code MIT). Weights: Hugging Face `baidu/Unlimited-SVG`
(model card: MIT, about 3B parameters in BF16, mixture-of-experts decoder with about 0.5B active per
token, built on DeepSeek-OCR; its encoder turns a 2048 x 2048 image into 1024 vision tokens).
Hosted: fal.ai endpoint `baidu/unlimited-svg`. Checked against the README, model card and fal API page
in December 2026; pins move, so re-check before installing.

It writes SVG code (shapes, groups, text) instead of tracing pixel edges, so its output is usually far
easier to edit than a tracer's. It loses fine detail (thin strokes, small text, gradients) and can
loop on photos, which is why every result is rendered back and scored.

## Option A: fal.ai (no GPU; works on macOS)

```bash
export FAL_KEY=...                      # https://fal.ai/dashboard/keys
python3 scripts/convert.py logo.png logo.svg --backend fal
python3 scripts/fal_unlimited_svg.py logo.png logo.svg --temperature 0.2   # stand-alone
```

Inputs: `image_url` (required; URL or data URI), `temperature` (default 0.5; 0-0.3 for logos, CAD,
charts, diagrams; 0.5-0.8 for photos), `max_tokens` (default 30720), `seed` (only used when
temperature > 0), `sync_mode` (true returns the SVG as a data URI). Output: `image` (File with `url`),
`seed`, `output_tokens`. Billed per 1,000 output tokens. The script posts to
`https://fal.run/baidu/unlimited-svg` with `Authorization: Key $FAL_KEY`. JS client equivalent:
`fal.subscribe("baidu/unlimited-svg", { input: { image_url, temperature: 0.2 } })`.

## Option B: local vLLM (x86-64 Linux, NVIDIA GPU with BF16, uv)

From the README (it pins vllm, torch, cudnn, openai and pillow versions; use its pins):

```bash
uv venv .venv-svg-vllm --python 3.12
uv pip install --python .venv-svg-vllm/bin/python vllm torch openai pillow   # README pins
# README step: a Python snippet patches vLLM's deepseek_ocr.py processor to BASE_SIZE = IMAGE_SIZE = 2048
# and CROP_MODE = False (no tiling). Run it before serving.
CUDA_VISIBLE_DEVICES=0 vllm serve baidu/Unlimited-SVG --served-model-name Unlimited-SVG --trust-remote-code \
  --max-model-len 32768 --max-num-seqs 1 --gpu-memory-utilization 0.8 --host 127.0.0.1 --port 10000
# (the README also disables prefix caching)
python3 scripts/convert.py diagram.png diagram.svg --backend vllm --vllm-url http://127.0.0.1:10000/v1
```

Request (same as the README's `infer_vllm.py`, done by `scripts/unlimited_svg_vllm.py`): EXIF transpose,
alpha onto white, `ImageOps.pad` to 2048 x 2048 on grey (127,127,127), one user message with the image
and the text `<image> SVG:`, `temperature=0, top_p=1, top_k=0, max_tokens=30000, repetition_penalty=1`.
Keep the first `<svg ...>...</svg>`; if there is none, the output was truncated.
A Transformers path also exists (`infer_hf.py`, writes `output.svg` and `output.txt`).

Because the model sees a padded square, its SVG may cover the grey padding. `svg_clean.py --source
input.png` (done by convert.py) crops the viewBox back to the source aspect ratio and drops a grey
background rect.

## Fallbacks

- `vtracer` (pip, MIT): colour tracer. convert.py first traces a cleaned input (upscaled to at least
  1024 px, every pixel snapped to the dominant palette, alpha made binary), which removes the
  anti-aliasing colours that otherwise become dozens of hairline paths; then the raw input.
- `potrace` (GPL binary, not bundled): black-and-white only; used only if on PATH.
- Hand-drawn shapes for very simple geometric logos: often the most editable result. Score and lint
  them like any other attempt and call them hand-drawn.
