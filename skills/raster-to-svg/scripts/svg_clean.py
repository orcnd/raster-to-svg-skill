#!/usr/bin/env python3
"""Post-process an SVG from a tracer or a model so a person can edit it.

Usage:
  svg_clean.py IN.svg OUT.svg [--precision 1] [--max-colors N] [--source SRC.png]
               [--text-from SRC.png] [--label text-1="Upload" ...] [--text-as-text]

What it does, in order:
  1. Refuses embedded raster (<image>, data:image, base64): that is not a conversion.
  2. Sets viewBox (from width/height if missing), drops generator comments and metadata.
  3. Rewrites every path in absolute coordinates, bakes translate() transforms, rounds to --precision.
  4. --max-colors N: merges near colours until at most N fills remain.
  5. Names the full-canvas path "background".
  6. --text-from SRC.png: finds text lines in the source raster and moves the glyph paths inside each
     line into <g id="text-N" class="text-label">. --label text-N="Words" adds <title>, aria-label and
     data-text and renames the group (text-upload). --text-as-text replaces the glyph paths of every
     labelled group with a real <text> element sized to the traced glyphs.
  7. Merges consecutive same-colour paths whose boxes do not overlap (safe for any fill rule) and wraps
     runs of one colour in named groups (<g id="navy-1d3557" fill="#1d3557">).
  8. --source SRC.png: when the SVG came from a model that saw a padded square canvas, crops the
     viewBox back to the source aspect ratio and drops the grey padding rectangle.
Prints a size report (bytes, paths, nodes, colours before and after).
"""
import argparse
import json
import math
import os
import re
import sys
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

SVG_NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG_NS)
ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")
TOK = re.compile(r"[MLHVCSQTAZmlhvcsqtaz]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
NARGS = {"M": 2, "L": 2, "T": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "A": 7, "Z": 0}
NAMES = {"black": (0, 0, 0), "white": (255, 255, 255), "gray": (128, 128, 128), "lightgray": (210, 210, 210),
         "darkgray": (60, 60, 60), "red": (220, 40, 40), "darkred": (130, 20, 20), "orange": (245, 150, 70),
         "yellow": (240, 210, 50), "green": (50, 160, 70), "darkgreen": (20, 90, 40), "teal": (40, 155, 145),
         "blue": (40, 100, 220), "lightblue": (200, 225, 250), "navy": (25, 45, 90), "purple": (120, 60, 170),
         "pink": (240, 130, 180), "brown": (120, 75, 40), "beige": (235, 220, 190)}


class RasterInside(Exception):
    pass


def local(tag):
    return tag.rsplit("}", 1)[-1]


def q(tag):
    return f"{{{SVG_NS}}}{tag}"


# ---------- path geometry ----------

def parse_path(d):
    """Return absolute segments [(CMD, [numbers])] with implicit repeats split out."""
    toks = TOK.findall(d or "")
    segs, i, cmd = [], 0, None
    cx = cy = sx = sy = 0.0
    while i < len(toks):
        t = toks[i]
        if t.isalpha():
            cmd = t
            i += 1
            if cmd in "Zz":
                segs.append(("Z", []))
                cx, cy = sx, sy
                continue
        if cmd is None:
            break
        n = NARGS[cmd.upper()]
        vals = [float(v) for v in toks[i:i + n]]
        if len(vals) < n:
            break
        i += n
        up, rel = cmd.upper(), cmd.islower()
        if up == "H":
            x = vals[0] + (cx if rel else 0)
            segs.append(("L", [x, cy]))
            cx = x
        elif up == "V":
            y = vals[0] + (cy if rel else 0)
            segs.append(("L", [cx, y]))
            cy = y
        elif up == "A":
            x, y = vals[5] + (cx if rel else 0), vals[6] + (cy if rel else 0)
            segs.append(("A", vals[:5] + [x, y]))
            cx, cy = x, y
        else:
            pts = []
            for k in range(0, n, 2):
                pts += [vals[k] + (cx if rel else 0), vals[k + 1] + (cy if rel else 0)]
            segs.append((up, pts))
            cx, cy = pts[-2], pts[-1]
            if up == "M":
                sx, sy = cx, cy
                cmd = "l" if rel else "L"  # implicit lineto after moveto
    return segs


def transform_segs(segs, sx=1.0, sy=1.0, dx=0.0, dy=0.0):
    out = []
    for c, v in segs:
        if c == "A":
            out.append((c, [v[0] * abs(sx), v[1] * abs(sy)] + v[2:5] + [v[5] * sx + dx, v[6] * sy + dy]))
        elif c == "Z":
            out.append((c, []))
        else:
            out.append((c, [p * sx + dx if k % 2 == 0 else p * sy + dy for k, p in enumerate(v)]))
    return out


def fmt_num(x, prec):
    s = f"{round(x, prec):.{prec}f}".rstrip("0").rstrip(".") if prec > 0 else str(int(round(x)))
    return "0" if s in ("-0", "") else s


def fmt_path(segs, prec):
    parts = []
    for c, v in segs:
        parts.append(c + " ".join(fmt_num(x, prec) for x in v))
    return "".join(parts)


def bbox_segs(segs):
    xs, ys = [], []
    for c, v in segs:
        if c == "A":
            xs.append(v[5]); ys.append(v[6])
        else:
            xs += v[0::2]; ys += v[1::2]
    if not xs:
        return None
    return (min(xs), min(ys), max(xs), max(ys))


def parse_translate(tr):
    m = re.fullmatch(r"\s*translate\(\s*([-\d.eE+]+)(?:[\s,]+([-\d.eE+]+))?\s*\)\s*", tr or "")
    if not m:
        return None
    return float(m.group(1)), float(m.group(2) or 0)


# ---------- colours ----------

def hex_rgb(h):
    h = (h or "").strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if not re.fullmatch(r"[0-9a-fA-F]{6}", h):
        return None
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def rgb_hex(c):
    return "#%02x%02x%02x" % tuple(int(round(x)) for x in c)


def dist(a, b):
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))


def colour_name(c):
    return min(NAMES, key=lambda n: dist(NAMES[n], c))


def reduce_palette(weights, max_colors):
    """weights: {hex: weight}. Greedy-merge closest colours; returns {old_hex: new_hex}."""
    clusters = [[hex_rgb(h), w, [h]] for h, w in weights.items() if hex_rgb(h)]
    while len(clusters) > max_colors:
        best = None
        for i in range(len(clusters)):
            for j in range(i + 1, len(clusters)):
                d = dist(clusters[i][0], clusters[j][0])
                if best is None or d < best[0]:
                    best = (d, i, j)
        _, i, j = best
        a, b = clusters[i], clusters[j]
        # keep the heavier colour (a real brand colour beats an anti-aliasing blend)
        keep = a if a[1] >= b[1] else b
        merged = [keep[0], a[1] + b[1], a[2] + b[2]]
        clusters = [c for k, c in enumerate(clusters) if k not in (i, j)] + [merged]
    return {h: rgb_hex(c[0]) for c in clusters for h in c[2]}


# ---------- text detection in the source raster ----------

def detect_text_lines(src_png):
    from _venv import ensure
    ensure("PIL", "numpy")
    import numpy as np
    from PIL import Image
    im = Image.open(src_png).convert("RGBA")
    bg = Image.new("RGBA", im.size, "white")
    g = np.asarray(Image.alpha_composite(bg, im).convert("L"), dtype=np.int16)
    H, W = g.shape
    ink = g < 160
    seen = np.zeros_like(ink)
    comps = []
    ys, xs = np.nonzero(ink)
    for y0, x0 in zip(ys.tolist(), xs.tolist()):
        if seen[y0, x0]:
            continue
        stack = [(y0, x0)]
        seen[y0, x0] = True
        x1 = x2 = x0; y1 = y2 = y0; n = 0
        while stack:
            y, x = stack.pop()
            n += 1
            x1, x2, y1, y2 = min(x1, x), max(x2, x), min(y1, y), max(y2, y)
            for ny, nx in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
                if 0 <= ny < H and 0 <= nx < W and ink[ny, nx] and not seen[ny, nx]:
                    seen[ny, nx] = True
                    stack.append((ny, nx))
        comps.append([x1, y1, x2 + 1, y2 + 1, n])
    maxh = max(12, H // 8)
    glyphs = [c for c in comps if 2 <= (c[3] - c[1]) <= maxh and (c[2] - c[0]) <= 2.5 * (c[3] - c[1]) + 4]
    lines = [[g_[0], g_[1], g_[2], g_[3], 1] for g_ in glyphs]
    changed = True
    while changed:
        changed = False
        for i in range(len(lines)):
            for j in range(i + 1, len(lines)):
                a, b = lines[i], lines[j]
                h = max(a[3] - a[1], b[3] - b[1])
                gap_x = max(a[0], b[0]) - min(a[2], b[2])
                gap_y = max(a[1], b[1]) - min(a[3], b[3])
                if gap_x < 0.8 * h and gap_y < 0.3 * h:
                    lines[i] = [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]), a[4] + b[4]]
                    del lines[j]
                    changed = True
                    break
            if changed:
                break
    lines = [l for l in lines if l[4] >= 2 and (l[3] - l[1]) >= 8]
    lines.sort(key=lambda l: (round(l[1] / 10), l[0]))
    return [tuple(l[:4]) for l in lines], (W, H)


# ---------- main clean ----------

def numeric(v):
    m = re.match(r"\s*([-\d.eE+]+)", v or "")
    return float(m.group(1)) if m else None


def clean(text, precision=1, max_colors=None, palette=None, source=None, text_from=None, labels=None, text_as_text=False):
    labels = labels or {}
    if re.search(r"data:image/|;base64,", text, re.I):
        raise RasterInside("embedded raster data found")
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    root = ET.fromstring(text.encode("utf-8") if text.lstrip().startswith("<?xml") else text)
    for el in root.iter():
        if local(el.tag) in ("image", "foreignObject"):
            raise RasterInside(f"<{local(el.tag)}> element found")
    info = {"before": stats(root, len(text.encode()))}
    # viewBox
    vb = root.get("viewBox")
    if vb:
        vx, vy, vw, vh = [float(x) for x in re.split(r"[\s,]+", vb.strip())]
    else:
        vw, vh = numeric(root.get("width")) or 0, numeric(root.get("height")) or 0
        if not (vw and vh):
            bbs = [bbox_segs(parse_path(p.get("d"))) for p in root.iter(q("path"))]
            bbs = [b for b in bbs if b]
            vw, vh = max(b[2] for b in bbs), max(b[3] for b in bbs)
        vx = vy = 0.0
        root.set("viewBox", f"0 0 {fmt_num(vw, 2)} {fmt_num(vh, 2)}")
    for k in ("version",):
        root.attrib.pop(k, None)
    for el in list(root):
        if local(el.tag) == "metadata":
            root.remove(el)
    # flatten paths: absolute coords, baked translate, rounding
    paths = []
    for parent in root.iter():
        for el in list(parent):
            if local(el.tag) != "path":
                continue
            segs = parse_path(el.get("d"))
            tr = parse_translate(el.get("transform"))
            if tr:
                segs = transform_segs(segs, dx=tr[0], dy=tr[1])
                el.attrib.pop("transform")
            el.set("d", fmt_path(segs, precision))
            paths.append((parent, el, bbox_segs(segs)))
    # optional crop of model padding (model saw the image padded onto a square grey canvas)
    if source:
        from _venv import ensure
        ensure("PIL")
        from PIL import Image
        sw, sh = Image.open(source).size
        if abs(vw - vh) < 1e-6 and abs(sw / sh - 1) > 0.02:
            s = vw / max(sw, sh)
            cw, ch = sw * s, sh * s
            root.set("viewBox", f"{fmt_num(vx + (vw - cw) / 2, 2)} {fmt_num(vy + (vh - ch) / 2, 2)} "
                                f"{fmt_num(cw, 2)} {fmt_num(ch, 2)}")
            for parent in root.iter():
                for el in list(parent):
                    if local(el.tag) == "rect" and (el.get("fill") or "").lower() in ("#7f7f7f", "#808080", "rgb(127,127,127)"):
                        parent.remove(el)
            vx, vy, vw, vh = vx + (vw - cw) / 2, vy + (vh - ch) / 2, cw, ch
        root.set("width", fmt_num(sw, 0)); root.set("height", fmt_num(sh, 0))
    # palette
    if max_colors:
        weights = {}
        for _, el, bb in paths:
            f = (el.get("fill") or "").lower()
            if hex_rgb(f) and bb:
                weights[f] = weights.get(f, 0) + max(1.0, (bb[2] - bb[0]) * (bb[3] - bb[1]))
        mapping = reduce_palette(weights, max_colors)
        for _, el, _ in paths:
            f = (el.get("fill") or "").lower()
            if f in mapping:
                el.set("fill", mapping[f])
    # snap fills to a known palette (convert.py passes the source's flat colours)
    if palette:
        for _, el, _ in paths:
            rgb = hex_rgb(el.get("fill"))
            if rgb:
                el.set("fill", rgb_hex(min(palette, key=lambda p: dist(p, rgb))))
    # background
    for _, el, bb in paths:
        if bb and (bb[2] - bb[0]) >= 0.98 * vw and (bb[3] - bb[1]) >= 0.98 * vh:
            el.set("id", "background")
            break
    # text groups
    text_groups = []
    if text_from:
        lines, (sw, sh) = detect_text_lines(text_from)
        sx_, sy_ = vw / sw, vh / sh
        claimed = set()
        for n, (x1, y1, x2, y2) in enumerate(lines, 1):
            m = 2.5
            box = ((x1 - m) * sx_ + vx, (y1 - m) * sy_ + vy, (x2 + m) * sx_ + vx, (y2 + m) * sy_ + vy)
            members = [(p, el, bb) for p, el, bb in paths if bb and id(el) not in claimed and el.get("id") != "background"
                       and bb[0] >= box[0] and bb[1] >= box[1] and bb[2] <= box[2] and bb[3] <= box[3]]
            if not members:
                continue
            gid = f"text-{n}"
            g = ET.Element(q("g"), {"id": gid, "class": "text-label",
                                    "data-bbox": " ".join(fmt_num(v, 1) for v in (box[0], box[1], box[2] - box[0], box[3] - box[1]))})
            for p, el, bb in members:
                claimed.add(id(el))
                p.remove(el)
                g.append(el)
            root.append(g)
            text_groups.append((g, box, members))
        paths = [(p, el, bb) for p, el, bb in paths if id(el) not in claimed]
    info["text_groups"] = []
    for g, box, members in text_groups:
        gid = g.get("id")
        label = labels.get(gid)
        entry = {"id": gid, "bbox": [round(v, 1) for v in box], "glyph_paths": len(members)}
        if label:
            slug = re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")[:40] or gid
            g.set("id", f"text-{slug}")
            g.set("data-text", label)
            g.set("aria-label", label)
            t = ET.Element(q("title")); t.text = label
            g.insert(0, t)
            entry.update(id=g.get("id"), text=label)
            if text_as_text:
                # text lines are found as dark ink, so the darkest member fill is the glyph colour;
                # lighter fills are anti-aliasing fringes or counters (the hole in an "o")
                fills = [hex_rgb(m[1].get("fill")) for m in members if hex_rgb(m[1].get("fill"))]
                fill = rgb_hex(min(fills, key=sum)) if fills else "#000000"
                tb = bbox_union([m[2] for m in members])
                x, y, size = fit_text(label, tb)
                for _, el, _ in members:
                    g.remove(el)
                te = ET.SubElement(g, q("text"), {"x": fmt_num(x, 1), "y": fmt_num(y, 1),
                                                  "font-family": "Arial, Helvetica, sans-serif",
                                                  "font-size": fmt_num(size, 1), "fill": fill})
                te.text = label
                entry["as_text"] = True
        info["text_groups"].append(entry)
    # merge + group consecutive same-fill siblings
    used_ids = {el.get("id") for el in root.iter() if el.get("id")}
    for parent in [root] + [g for g, _, _ in text_groups]:
        regroup(parent, precision, used_ids, wrap=(parent is root))
    out = ET.tostring(root, encoding="unicode")
    out = out.replace("><", ">\n<")
    info["after"] = stats(root, len(out.encode()))
    return out, info


def bbox_union(bbs):
    return (min(b[0] for b in bbs), min(b[1] for b in bbs), max(b[2] for b in bbs), max(b[3] for b in bbs))


def fit_text(label, tb):
    """Font size and baseline so that Arial-like text covers the traced glyph box tb."""
    from _venv import ensure
    ensure("PIL")
    from PIL import ImageFont
    font = None
    for f in ("/System/Library/Fonts/Supplemental/Arial.ttf", "/Library/Fonts/Arial.ttf",
              "/usr/share/fonts/truetype/msttcorefonts/Arial.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "C:/Windows/Fonts/arial.ttf"):
        if os.path.exists(f):
            font = ImageFont.truetype(f, 100)
            break
    if font is None:
        font = ImageFont.load_default(size=100)
    l, t, r, b = font.getbbox(label, anchor="ls")
    s_h = (tb[3] - tb[1]) / max(1, b - t)
    s_w = (tb[2] - tb[0]) / max(1, r - l)
    s = (s_h + s_w) / 2 if abs(s_h - s_w) / max(s_h, s_w) > 0.15 else s_h
    return tb[0] - l * s, tb[1] - t * s, 100 * s


def regroup(parent, precision, used_ids, wrap=True):
    kids = list(parent)
    runs, cur = [], []
    for el in kids:
        is_path = local(el.tag) == "path" and el.get("id") != "background" and set(el.attrib) <= {"d", "fill"}
        if is_path and cur and (cur[-1].get("fill") or "").lower() == (el.get("fill") or "").lower():
            cur.append(el)
        else:
            if cur:
                runs.append(cur)
            cur = [el] if is_path else []
    if cur:
        runs.append(cur)
    counter = {}
    for run in runs:
        # merge paths whose boxes do not overlap: their union is exactly the same drawing
        merged, boxes = [run[0]], [bbox_segs(parse_path(run[0].get("d")))]
        for el in run[1:]:
            bb = bbox_segs(parse_path(el.get("d")))
            if bb and boxes[-1] and not any(overlap(bb, b) for b in boxes if b):
                merged[-1].set("d", merged[-1].get("d") + el.get("d"))
                boxes.append(bb)
                parent.remove(el)
            else:
                merged.append(el)
                boxes = [bb]
        if not wrap:
            continue
        fill = (run[0].get("fill") or "#000000").lower()
        rgb = hex_rgb(fill)
        base = f"{colour_name(rgb)}-{fill.lstrip('#')}" if rgb else "shape"
        counter[base] = counter.get(base, 0) + 1
        gid = base if counter[base] == 1 else f"{base}-{counter[base]}"
        while gid in used_ids:
            gid += "x"
        used_ids.add(gid)
        if len(merged) == 1:
            merged[0].set("id", gid)
            continue
        idx = list(parent).index(merged[0])
        g = ET.Element(q("g"), {"id": gid, "fill": fill})
        for k, el in enumerate(merged, 1):
            parent.remove(el)
            el.attrib.pop("fill", None)
            el.set("id", f"{gid}-{k}")
            g.append(el)
        parent.insert(idx, g)


def overlap(a, b):
    return not (a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1])


def stats(root, nbytes):
    cmd = re.compile(r"[MLHVCSQTAZmlhvcsqtaz]")
    fills = {(el.get("fill") or "").lower() for el in root.iter() if el.get("fill") not in (None, "none")}
    return {"bytes": nbytes, "paths": sum(1 for el in root.iter() if local(el.tag) == "path"),
            "path_nodes": sum(len(cmd.findall(el.get("d", ""))) for el in root.iter() if local(el.tag) == "path"),
            "texts": sum(1 for el in root.iter() if local(el.tag) == "text"),
            "groups": sum(1 for el in root.iter() if local(el.tag) == "g"), "fill_colours": len(fills)}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("inp")
    ap.add_argument("out")
    ap.add_argument("--precision", type=int, default=1)
    ap.add_argument("--max-colors", type=int)
    ap.add_argument("--source", help="source raster; crops a model's square padding back to its aspect ratio")
    ap.add_argument("--text-from", help="source raster used to find text lines")
    ap.add_argument("--label", action="append", default=[], help='text-N="Words" (repeatable)')
    ap.add_argument("--text-as-text", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    labels = {}
    for item in a.label:
        k, _, v = item.partition("=")
        labels[k.strip()] = v.strip().strip('"')
    try:
        out, info = clean(open(a.inp, encoding="utf-8").read(), a.precision, a.max_colors, None, a.source,
                          a.text_from, labels, a.text_as_text)
    except RasterInside as e:
        sys.exit(f"REJECTED: {e}. An SVG that wraps a bitmap is not a vector conversion.")
    open(a.out, "w", encoding="utf-8").write(out)
    if a.json:
        print(json.dumps(info, indent=2))
    else:
        b, f = info["before"], info["after"]
        print(f"wrote {a.out}: bytes {b['bytes']} -> {f['bytes']}, paths {b['paths']} -> {f['paths']}, "
              f"nodes {b['path_nodes']} -> {f['path_nodes']}, colours {b['fill_colours']} -> {f['fill_colours']}, "
              f"groups {f['groups']}, <text> {f['texts']}")
        for t in info["text_groups"]:
            print(f"  {t['id']}: bbox={t['bbox']} glyph_paths={t['glyph_paths']}" + (f" text={t['text']!r}" if t.get("text") else ""))


if __name__ == "__main__":
    main()
