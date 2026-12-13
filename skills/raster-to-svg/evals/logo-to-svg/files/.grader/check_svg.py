#!/usr/bin/env python3
"""Independent grader check (not part of the skill). Usage: check_svg.py SOURCE.png OUT.svg [--min 0.9]

Prints JSON: raster_inside, viewBox, foreground similarity, text labels found. Uses its own venv
(~/.cache/r2s-grader-venv) with Pillow, numpy and cairosvg; falls back to ImageMagick for rendering.
"""
import json, os, re, subprocess, sys, tempfile
V = os.path.expanduser("~/.cache/r2s-grader-venv")
try:
    import numpy as np
    from PIL import Image
except ImportError:
    if os.environ.get("_GRADER_VENV"):
        sys.exit("grader deps missing")
    if not os.path.exists(V + "/bin/python"):
        subprocess.run([sys.executable, "-m", "venv", V], check=True)
    if subprocess.run([V + "/bin/python", "-c", "import PIL, numpy, cairosvg"], capture_output=True).returncode:
        subprocess.run([V + "/bin/python", "-m", "pip", "install", "-q", "pillow", "numpy", "cairosvg"], check=True)
    os.execve(V + "/bin/python", [V + "/bin/python"] + sys.argv, dict(os.environ, _GRADER_VENV="1"))
import xml.etree.ElementTree as ET

src, svg = sys.argv[1], sys.argv[2]
mn = float(sys.argv[sys.argv.index("--min") + 1]) if "--min" in sys.argv else 0.9
text = open(svg, encoding="utf-8", errors="replace").read()
res = {"svg": svg}
res["raster_inside"] = bool(re.search(r"<image\b|data:image/|;base64,|<foreignObject", text, re.I))
try:
    root = ET.fromstring(text.encode())
    res["parses"] = True
except Exception as e:
    root = None
    res["parses"] = False
res["viewBox"] = root.get("viewBox") if root is not None else None
labels = []
if root is not None:
    for el in root.iter():
        t = el.tag.rsplit("}", 1)[-1]
        if t == "text":
            labels.append("".join(el.itertext()).strip())
        for k in ("aria-label", "data-text", "data-label"):
            if el.get(k):
                labels.append(el.get(k))
        if t == "title" and el.text:
            labels.append(el.text.strip())
res["text_labels"] = sorted(set(l for l in labels if l))
s_im = Image.open(src).convert("RGBA")
W, H = s_im.size
out = os.path.join(tempfile.mkdtemp(), "r.png")
try:
    import cairosvg
    cairosvg.svg2png(url=svg, write_to=out, output_width=W, output_height=H)
    res["renderer"] = "cairosvg"
except Exception as e:
    subprocess.run(["magick", "-background", "none", svg, "-resize", f"{W}x{H}!", out], check=True)
    res["renderer"] = "magick"
def flat(im):
    im = im.convert("RGBA").resize((W, H))
    bg = Image.new("RGBA", (W, H), "white")
    return np.asarray(Image.alpha_composite(bg, im).convert("RGB"), dtype=np.int16)
a, b = flat(s_im), flat(Image.open(out))
fg = (a.min(axis=2) < 235) | (b.min(axis=2) < 235)
match = np.abs(a - b).max(axis=2) <= 60
res["foreground_similarity"] = round(float((match & fg).sum() / max(1, fg.sum())), 4)
res["pixel_similarity"] = round(1 - float(np.abs(a - b).mean()) / 255, 4)
res["pass"] = (not res["raster_inside"]) and bool(res["viewBox"]) and res["foreground_similarity"] >= mn
print(json.dumps(res, indent=1))
