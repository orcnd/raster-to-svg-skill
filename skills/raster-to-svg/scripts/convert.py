#!/usr/bin/env python3
"""Raster (PNG/JPG/WebP) to clean, editable SVG, with render-back scoring and honest fallbacks.

Usage:
  convert.py IN.png OUT.svg [--backend auto|fal|vllm|vtracer|potrace] [--kind auto|logo|icon|diagram|ui]
             [--threshold T] [--max-colors N] [--vllm-url URL] [--label text-1="Words" ...] [--text-as-text]

Backends, in auto order:
  fal      Baidu Unlimited-SVG on fal.ai (baidu/unlimited-svg). Needs FAL_KEY.
  vllm     Baidu Unlimited-SVG on a local vLLM server (needs an NVIDIA GPU; see references/unlimited-svg.md).
  vtracer  colour tracer, pip-installed into a private venv on first use.
  potrace  black-and-white tracer, only if the potrace binary is on PATH.
Every attempt is checked for embedded raster (rejected), cleaned (svg_clean.py), rendered back and scored
(svg_similarity.py). Below the threshold it retries with a cleaned/upscaled input, then falls back to the
next backend. The best attempt is written to OUT.svg; OUT.report.json and the printed report say which
backend ran, every attempt's score, and, when the model did not run, why and the exact command to run it.
If text lines are found (diagrams), their glyph paths are grouped as text-N; pass --label text-N="..."
(read the words off the image) to name them, and --text-as-text to turn them into real <text>.
"""
import argparse
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import _venv  # noqa: E402

_venv.ensure("PIL", "numpy", "cairosvg", "vtracer")
from PIL import Image  # noqa: E402

import svg_clean  # noqa: E402
import svg_lint  # noqa: E402
import svg_similarity  # noqa: E402

THRESHOLDS = {"logo": 0.90, "icon": 0.90, "diagram": 0.85, "ui": 0.80}


def log(*a):
    print(*a, file=sys.stderr, flush=True)


# ---------- input analysis and preprocessing ----------

def flatten(im):
    rgba = im.convert("RGBA")
    bg = Image.new("RGBA", rgba.size, "white")
    return Image.alpha_composite(bg, rgba).convert("RGB")


def dominant_palette(im, max_keep=16, tol=28, bin_=16, merge=40):
    """Colours of flat regions only. Pixels on an edge (a neighbour differs by more than `tol`) are
    anti-aliasing blends and are ignored, so a blend between a dark outline and a light fill does not
    become a colour of its own. Each colour is the mean of its bin, not a bin corner."""
    import numpy as np
    rgba = im.convert("RGBA")
    a = np.asarray(rgba.getchannel("A"))
    rgb = np.asarray(flatten(rgba), dtype=np.int16)
    c = rgb[1:-1, 1:-1]
    d = np.zeros(c.shape[:2], dtype=np.int16)
    for dy, dx in ((0, 1), (2, 1), (1, 0), (1, 2)):
        n = rgb[dy:dy + c.shape[0], dx:dx + c.shape[1]]
        d = np.maximum(d, np.abs(n - c).max(axis=2))
    px = c[(d <= tol) & (a[1:-1, 1:-1] >= 128)].astype(np.int64)
    if not len(px):
        return [(0, 0, 0), (255, 255, 255)]
    keys = (px[:, 0] // bin_) * 4096 + (px[:, 1] // bin_) * 64 + px[:, 2] // bin_
    uniq, inv, counts = np.unique(keys, return_inverse=True, return_counts=True)
    sums = np.zeros((len(uniq), 3))
    np.add.at(sums, inv.ravel(), px)
    means = sums / counts[:, None]
    keep = []
    for i in np.argsort(-counts):
        if counts[i] < max(10, len(px) * 0.0001) or len(keep) >= max_keep:
            break
        col = tuple(int(round(v)) for v in means[i])
        if all(math.dist(col, k) > merge for k in keep):
            keep.append(col)
    return keep


def preprocess(src, dst, palette):
    """Upscale small inputs, snap every pixel to the dominant palette, make alpha binary."""
    im = Image.open(src)
    im.load()
    long_edge = max(im.size)
    f = max(1, min(4, math.ceil(1024 / long_edge)))
    rgba = im.convert("RGBA")
    if f > 1:
        rgba = rgba.resize((im.size[0] * f, im.size[1] * f), Image.LANCZOS)
    pal_img = Image.new("P", (1, 1))
    flat_pal = [v for rgb in palette for v in rgb]
    pal_img.putpalette(flat_pal + flat_pal[:3] * (256 - len(palette)))
    snapped = flatten(rgba).quantize(palette=pal_img, dither=Image.Dither.NONE).convert("RGBA")
    alpha = rgba.getchannel("A").point(lambda a: 255 if a >= 128 else 0)
    snapped.putalpha(alpha)
    snapped.save(dst)
    return f


# ---------- backends ----------

def probe(vllm_url):
    avail = {}
    avail["fal"] = (True, "FAL_KEY is set") if os.environ.get("FAL_KEY", "").strip() else (False, "FAL_KEY is not set in this environment")
    import unlimited_svg_vllm
    avail["vllm"] = (True, f"server at {vllm_url}") if unlimited_svg_vllm.server_ok(vllm_url) else \
        (False, f"no Unlimited-SVG vLLM server answering at {vllm_url}")
    avail["vtracer"] = (True, "python package") if _venv.has("vtracer") else (False, "pip install vtracer failed")
    avail["potrace"] = (True, shutil.which("potrace")) if shutil.which("potrace") else (False, "potrace binary not on PATH")
    return avail


def attempts_for(backend):
    return {"fal": [("t0.2", {"temperature": 0.2}), ("t0", {"temperature": 0.0})],
            "vllm": [("t0", {"temperature": 0.0}), ("cleaned-input", {"temperature": 0.0, "clean": True})],
            "vtracer": [("cleaned-input", {"clean": True}), ("raw-input", {})],
            "potrace": [("threshold-50", {})]}[backend]


def run_backend(backend, opts, src, work, palette, vllm_url):
    raw = os.path.join(work, f"{backend}-{len(os.listdir(work))}.svg")
    inp = src
    if opts.get("clean"):
        inp = os.path.join(work, "cleaned-input.png")
        preprocess(src, inp, palette)
    if backend == "fal":
        import fal_unlimited_svg
        fal_unlimited_svg.run(inp, raw, temperature=opts["temperature"])
    elif backend == "vllm":
        import unlimited_svg_vllm
        unlimited_svg_vllm.run(inp, raw, url=vllm_url, temperature=opts["temperature"])
    elif backend == "vtracer":
        import vtracer
        if opts.get("clean"):
            f = max(1, min(4, math.ceil(1024 / max(Image.open(src).size))))
            cfg = vtracer.Config(mode="spline", filter_speckle=4 * f, color_precision=8, layer_difference=8,
                                 corner_threshold=60, length_threshold=4.0, path_precision=2)
            vtracer.convert_file(inp, raw, cfg)
        else:
            vtracer.convert_file(inp, raw)
    elif backend == "potrace":
        pbm = os.path.join(work, "in.pbm")
        flatten(Image.open(inp)).convert("L").point(lambda v: 0 if v < 128 else 255).convert("1").save(pbm)
        subprocess.run(["potrace", "-s", pbm, "-o", raw], check=True, capture_output=True)
    return raw


def command_handover(src, out, vllm_url):
    s = HERE
    out = os.path.splitext(out)[0] + ".unlimited-svg.svg"  # do not overwrite the delivered file
    return "\n".join([
        "# Baidu Unlimited-SVG, hosted (fal.ai endpoint baidu/unlimited-svg). Key: https://fal.ai/dashboard/keys",
        "export FAL_KEY=your-key-here",
        f'python3 "{s}/convert.py" "{src}" "{out}" --backend fal',
        "# stand-alone call, standard library only:",
        f'python3 "{s}/fal_unlimited_svg.py" "{src}" "{out}" --temperature 0.2',
        "",
        "# Baidu Unlimited-SVG, local (x86-64 Linux, NVIDIA BF16 GPU): start the vLLM server as in",
        "# references/unlimited-svg.md (vllm serve baidu/Unlimited-SVG ... --port 10000), then:",
        f'python3 "{s}/convert.py" "{src}" "{out}" --backend vllm --vllm-url {vllm_url}',
    ])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("inp")
    ap.add_argument("out")
    ap.add_argument("--backend", default="auto", choices=["auto", "fal", "vllm", "vtracer", "potrace"])
    ap.add_argument("--kind", default="auto", choices=["auto", "logo", "icon", "diagram", "ui"])
    ap.add_argument("--threshold", type=float)
    ap.add_argument("--max-colors", type=int)
    ap.add_argument("--vllm-url", default="http://127.0.0.1:10000/v1")
    ap.add_argument("--label", action="append", default=[], help='text-N="Words" (repeatable)')
    ap.add_argument("--text-as-text", action="store_true")
    ap.add_argument("--report")
    a = ap.parse_args()

    src, out = os.path.abspath(a.inp), os.path.abspath(a.out)
    labels = {}
    for item in a.label:
        k, _, v = item.partition("=")
        labels[k.strip()] = v.strip().strip('"')
    im = Image.open(src)
    lines, _ = svg_clean.detect_text_lines(src)
    kind = a.kind
    if kind == "auto":
        w, h = im.size
        kind = "diagram" if len(lines) >= 2 or max(w, h) / min(w, h) > 1.4 else "logo"
    threshold = a.threshold or THRESHOLDS[kind]
    palette = dominant_palette(im)
    max_colors = a.max_colors

    avail = probe(a.vllm_url)
    order = ["fal", "vllm", "vtracer", "potrace"]
    notes = []
    if a.backend == "auto":
        chain = [b for b in order if avail[b][0]]
    else:
        chain = [a.backend] if avail[a.backend][0] else []
        if not avail[a.backend][0]:
            notes.append(f"requested backend '{a.backend}' is not available ({avail[a.backend][1]}); it did NOT run")
        chain += [b for b in ("vtracer", "potrace") if b != a.backend and avail[b][0]]
    log(f"[convert] kind={kind} threshold={threshold} palette={len(palette)} colours, text lines={len(lines)}")
    log("[convert] backends: " + ", ".join(f"{b}={'yes' if ok else 'no'} ({why})" for b, (ok, why) in avail.items()))

    work = tempfile.mkdtemp(prefix="r2s-")
    tried, best = [], None
    for backend in chain:
        for variant, opts in attempts_for(backend):
            rec = {"backend": backend, "variant": variant}
            try:
                raw = run_backend(backend, opts, src, work, palette, a.vllm_url)
                text = open(raw, encoding="utf-8", errors="replace").read()
                cleaned, info = svg_clean.clean(
                    text, precision=1, max_colors=max_colors, palette=None if max_colors else palette,
                    source=src, text_from=src if lines else None, labels=labels, text_as_text=a.text_as_text)
                cand = raw[:-4] + ".clean.svg"
                open(cand, "w", encoding="utf-8").write(cleaned)
                lint = svg_lint.lint(cand, kind)
                sim = svg_similarity.score(src, cand)
                rec.update(similarity=sim["similarity"], pixel=sim["pixel"], edge=sim["edge"],
                           renderer=sim["renderer"], lint_ok=lint["ok"], lint_errors=lint["errors"],
                           stats=info["after"], text_groups=info["text_groups"], file=cand)
            except svg_clean.RasterInside as e:
                rec.update(similarity=0.0, lint_ok=False, error=f"rejected: {e} (bitmap wrapped in SVG)")
            except Exception as e:  # network, model, tracer errors: record and move on
                rec.update(similarity=0.0, lint_ok=False, error=f"{type(e).__name__}: {e}")
            tried.append(rec)
            log(f"[convert] {backend}/{variant}: similarity={rec.get('similarity')} lint_ok={rec.get('lint_ok')} "
                f"{rec.get('error', '')}")
            ok = rec.get("lint_ok") and rec["similarity"] >= threshold
            if rec.get("file") and (best is None or (ok, rec["similarity"]) > (best["_ok"], best["similarity"])):
                best = dict(rec, _ok=ok)
            if ok:
                break
        if best and best["_ok"]:
            break
    if not best:
        sys.exit("[convert] no backend produced an SVG: " + json.dumps(tried, indent=2))

    shutil.copyfile(best["file"], out)
    model_ran = best["backend"] in ("fal", "vllm")
    report = {
        "input": src, "output": out, "kind": kind, "threshold": threshold,
        "backend_ran": best["backend"], "variant": best["variant"],
        "unlimited_svg_ran": any(t["backend"] in ("fal", "vllm") and not t.get("error") for t in tried),
        "delivered_by_model": model_ran,
        "similarity": best["similarity"], "passed": best["_ok"], "lint_ok": best["lint_ok"],
        "lint_errors": best.get("lint_errors", []), "stats": best["stats"],
        "input_bytes": os.path.getsize(src), "text_groups": best["text_groups"],
        "backends_available": {b: {"available": ok, "why": why} for b, (ok, why) in avail.items()},
        "notes": notes, "attempts": [{k: v for k, v in t.items() if k not in ("file", "text_groups")} for t in tried],
    }
    if not report["unlimited_svg_ran"]:
        report["model_command"] = command_handover(src, out, a.vllm_url)
        handover = os.path.splitext(out)[0] + ".unlimited-svg.sh"
        open(handover, "w").write("#!/usr/bin/env bash\n# Re-run this conversion with Baidu Unlimited-SVG.\n"
                                  + report["model_command"] + "\n")
        report["model_command_file"] = handover
    rp = a.report or os.path.splitext(out)[0] + ".report.json"
    open(rp, "w").write(json.dumps(report, indent=2))

    st = best["stats"]
    print(f"OUTPUT      {out}")
    print(f"BACKEND     {best['backend']} ({best['variant']})" + ("" if model_ran else "  [fallback tracer, not the Baidu model]"))
    print(f"SIMILARITY  {best['similarity']:.3f} (threshold {threshold}, {'PASS' if best['_ok'] else 'BELOW THRESHOLD'})")
    print(f"LINT        {'PASS' if best['lint_ok'] else 'FAIL ' + '; '.join(best.get('lint_errors', []))}")
    print(f"SIZE        {os.path.getsize(src)} B raster -> {st['bytes']} B svg, {st['paths']} paths, "
          f"{st['path_nodes']} nodes, {st['fill_colours']} colours, {st['groups']} groups, {st['texts']} <text>")
    for t in best["text_groups"]:
        print(f"TEXT        {t['id']} bbox={t['bbox']}" + (f" = {t['text']!r}" + (" (as <text>)" if t.get("as_text") else "") if t.get("text") else "  (unlabelled: pass --label " + t['id'] + '="..."' + ")"))
    for n in notes:
        print(f"NOTE        {n}")
    if not report["unlimited_svg_ran"]:
        why = "; ".join(avail[b][1] for b in ("fal", "vllm"))
        print(f"MODEL       Baidu Unlimited-SVG did NOT run ({why}). Command to run it: {report['model_command_file']}")
    print(f"REPORT      {rp}")
    print("ATTEMPTS    " + ", ".join(f"{t['backend']}/{t['variant']}={t.get('similarity')}" for t in tried))
    sys.exit(0 if best["_ok"] else 2)


if __name__ == "__main__":
    main()
