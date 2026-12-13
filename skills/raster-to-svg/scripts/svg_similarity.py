#!/usr/bin/env python3
"""Render an SVG back to PNG and score how close it is to the source raster (0..1).

Usage: svg_similarity.py SOURCE.png OUT.svg [--threshold 0.90] [--size 256] [--out-render render.png] [--json]

Score = mean of a pixel score (1 - mean abs gray difference) and an edge score (overlap of edges, with
2 px tolerance), both on images composited onto white and fitted to SIZE x SIZE. Prints PASS/RETRY and
exits 0 on PASS, 1 on RETRY. Renderer order: cairosvg, rsvg-convert, resvg, ImageMagick.

Adapted from orcnd/orc-stack-skill (scripts/svg_similarity.py, MIT): added the venv bootstrap, a
library entry point and --json.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _venv  # noqa: E402

_venv.ensure("PIL", "cairosvg")
from PIL import Image, ImageChops, ImageFilter, ImageOps  # noqa: E402


def render(svg, png, width):
    if _venv.has("cairosvg"):
        import cairosvg
        cairosvg.svg2png(url=svg, write_to=png, output_width=width)
        return "cairosvg"
    for name, cmd in (("rsvg-convert", ["rsvg-convert", "-w", str(width), "-o", png, svg]),
                      ("resvg", ["resvg", "-w", str(width), svg, png]),
                      ("magick", ["magick", "-background", "none", "-density", "300", svg, "-resize",
                                  f"{width}x", png])):
        if shutil.which(name):
            subprocess.run(cmd, check=True, capture_output=True)
            return name
    sys.exit("No SVG renderer: pip install cairosvg (needs the cairo library), or install librsvg "
             "(rsvg-convert), resvg or ImageMagick. agent-browser screenshot also works for a visual check.")


def prep(path, size):
    im = Image.open(path).convert("RGBA")
    bg = Image.new("RGBA", im.size, "white")
    im = Image.alpha_composite(bg, im).convert("L")
    return ImageOps.pad(im, (size, size), color=255)


def edges(im):
    return im.filter(ImageFilter.FIND_EDGES).point(lambda v: 255 if v > 40 else 0)


def score(source, svg, size=256, out_render=None):
    text = open(svg, encoding="utf-8", errors="replace").read()
    if "<svg" not in text or "</svg>" not in text:
        return {"similarity": 0.0, "reason": "incomplete-svg"}
    out = out_render or os.path.join(tempfile.mkdtemp(), "render.png")
    used = render(svg, out, size * 2)
    s, r = prep(source, size), prep(out, size)
    n = size * size
    pixel = 1 - sum(ImageChops.difference(s, r).tobytes()) / (255 * n)
    es, er = edges(s).tobytes(), edges(r).tobytes()
    bs = edges(s).filter(ImageFilter.MaxFilter(5)).tobytes()
    br = edges(r).filter(ImageFilter.MaxFilter(5)).tobytes()
    ns, nr = sum(1 for x in es if x), sum(1 for x in er if x)
    hit_s = sum(1 for x, y in zip(es, br) if x and y) / max(1, ns)
    hit_r = sum(1 for x, y in zip(er, bs) if x and y) / max(1, nr)
    edge = (hit_s + hit_r) / 2 if (ns or nr) else 1.0
    return {"similarity": round((pixel + edge) / 2, 4), "pixel": round(pixel, 4), "edge": round(edge, 4),
            "renderer": used, "render": out}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("source")
    ap.add_argument("svg")
    ap.add_argument("--threshold", type=float, default=0.90)
    ap.add_argument("--size", type=int, default=256)
    ap.add_argument("--out-render")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    res = score(a.source, a.svg, a.size, a.out_render)
    res["verdict"] = "PASS" if res["similarity"] >= a.threshold else "RETRY"
    res["threshold"] = a.threshold
    if a.json:
        print(json.dumps(res))
    else:
        print(" ".join(f"{k}={v}" for k, v in res.items()))
    sys.exit(0 if res["verdict"] == "PASS" else 1)


if __name__ == "__main__":
    main()
