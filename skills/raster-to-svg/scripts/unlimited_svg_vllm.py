#!/usr/bin/env python3
"""Client for a local vLLM server running baidu/Unlimited-SVG (OpenAI-compatible API).

Usage: unlimited_svg_vllm.py IN.png OUT.svg [--url http://127.0.0.1:10000/v1] [--temperature 0]

Same request as infer_vllm.py in github.com/baidu/Unlimited-SVG (MIT): EXIF transpose, alpha onto
white, pad to 2048x2048 on grey (127,127,127), prompt "<image> SVG:", temperature 0, top_p 1, top_k 0,
max_tokens 30000, repetition_penalty 1. Uses urllib instead of the openai package. Start the server
first (see references/unlimited-svg.md); this script does not start it.
"""
import argparse
import base64
import io
import json
import os
import re
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _venv  # noqa: E402


def server_ok(url, timeout=2.0):
    try:
        with urllib.request.urlopen(url.rstrip("/") + "/models", timeout=timeout) as r:
            return "Unlimited-SVG" in r.read().decode("utf-8", "replace")
    except Exception:
        return False


def run(image, out, url="http://127.0.0.1:10000/v1", temperature=0.0, max_tokens=30000):
    _venv.ensure("PIL")
    from PIL import Image, ImageOps
    with Image.open(image) as im:
        im = ImageOps.exif_transpose(im)
        if im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info:
            rgba = im.convert("RGBA")
            flat = Image.new("RGB", rgba.size, (255, 255, 255))
            flat.paste(rgba, mask=rgba.getchannel("A"))
        else:
            flat = im.convert("RGB")
        padded = ImageOps.pad(flat, (2048, 2048), method=Image.Resampling.BICUBIC, color=(127, 127, 127))
    buf = io.BytesIO()
    padded.save(buf, format="PNG")
    data_url = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    body = {"model": "Unlimited-SVG", "temperature": temperature, "top_p": 1, "top_k": 0,
            "max_tokens": max_tokens, "repetition_penalty": 1,
            "messages": [{"role": "user", "content": [
                {"type": "image_url", "image_url": {"url": data_url}},
                {"type": "text", "text": "<image> SVG:"}]}]}
    req = urllib.request.Request(url.rstrip("/") + "/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "Authorization": "Bearer EMPTY"})
    with urllib.request.urlopen(req, timeout=6000) as r:
        res = json.load(r)
    text = res["choices"][0]["message"]["content"] or ""
    m = re.search(r"<svg\b.*?</svg>", text, re.S)
    if not m:
        open(out + ".raw.txt", "w").write(text)
        raise RuntimeError(f"Incomplete SVG from the model (raw text in {out}.raw.txt)")
    open(out, "w").write(m.group())
    return {"output_tokens": (res.get("usage") or {}).get("completion_tokens")}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("image")
    ap.add_argument("out")
    ap.add_argument("--url", default="http://127.0.0.1:10000/v1")
    ap.add_argument("--temperature", type=float, default=0.0)
    a = ap.parse_args()
    if not server_ok(a.url):
        sys.exit(f"No Unlimited-SVG vLLM server at {a.url}. Start it first (references/unlimited-svg.md).")
    print(run(a.image, a.out, a.url, a.temperature))


if __name__ == "__main__":
    main()
