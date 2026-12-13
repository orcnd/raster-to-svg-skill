#!/usr/bin/env python3
"""Lint an SVG that is meant to be a real vector conversion of a raster image.

Usage: svg_lint.py FILE.svg [--kind logo|icon|diagram|ui] [--max-nodes N] [--json]

Fails (exit 1) on:
  - not a complete, parseable <svg> document
  - embedded raster: <image>, data:image/..., base64 payloads, href to .png/.jpg/.webp/.gif,
    <foreignObject>. Wrapping the source bitmap in an SVG is not a conversion.
  - missing viewBox (the file will not scale)
  - more path nodes than the kind allows (default: logo/icon 1500, diagram 6000, ui 12000)
Warns on: no ids on groups, more than 32 distinct fill colours, file larger than 200 KB.
Standard library only.
"""
import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET

LIMITS = {"logo": 1500, "icon": 1500, "diagram": 6000, "ui": 12000}
CMD = re.compile(r"[MLHVCSQTAZmlhvcsqtaz]")
RASTER_HREF = re.compile(r"\.(png|jpe?g|gif|webp|bmp|tiff?|avif)(\?|#|$)", re.I)


def local(tag):
    return tag.rsplit("}", 1)[-1]


def count_nodes(root):
    n = 0
    for el in root.iter():
        t = local(el.tag)
        if t == "path":
            n += len(CMD.findall(el.get("d", "")))
        elif t in ("polygon", "polyline"):
            n += len(re.findall(r"-?[\d.]+(?:e-?\d+)?", el.get("points", ""))) // 2
        elif t in ("rect", "circle", "ellipse", "line"):
            n += 1
    return n


def lint(path, kind="logo", max_nodes=None):
    errors, warnings, stats = [], [], {}
    text = open(path, encoding="utf-8", errors="replace").read()
    stats["bytes"] = len(text.encode())
    if "<svg" not in text or "</svg>" not in text:
        return {"ok": False, "errors": ["incomplete SVG: no <svg>...</svg>"], "warnings": [], "stats": stats}
    if re.search(r"data:image/|;base64,", text, re.I):
        errors.append("embedded raster data (data:image or base64) - a bitmap inside an SVG is not a conversion")
    try:
        root = ET.fromstring(text)
    except ET.ParseError as e:
        return {"ok": False, "errors": errors + [f"XML parse error: {e}"], "warnings": [], "stats": stats}
    if local(root.tag) != "svg":
        errors.append("root element is not <svg>")
    for el in root.iter():
        t = local(el.tag)
        if t == "image":
            errors.append("<image> element found (embedded or linked raster)")
        if t == "foreignObject":
            errors.append("<foreignObject> found (can smuggle HTML/raster content)")
        for k, v in el.attrib.items():
            if local(k) == "href" and RASTER_HREF.search(v or ""):
                errors.append(f"href to a raster file: {v[:60]}")
    if not root.get("viewBox"):
        errors.append("missing viewBox on <svg> (the drawing will not scale)")
    nodes = count_nodes(root)
    limit = max_nodes or LIMITS.get(kind, 1500)
    stats.update({"path_nodes": nodes, "node_limit": limit,
                  "paths": sum(1 for el in root.iter() if local(el.tag) == "path"),
                  "texts": sum(1 for el in root.iter() if local(el.tag) == "text"),
                  "groups": sum(1 for el in root.iter() if local(el.tag) == "g")})
    if nodes > limit:
        errors.append(f"{nodes} path nodes > {limit} allowed for a {kind}: simplify (palette reduction, "
                      f"filter_speckle, fewer colours) or redraw as shapes")
    fills = {(el.get("fill") or "").lower() for el in root.iter() if el.get("fill") not in (None, "none")}
    stats["fill_colours"] = len(fills)
    if len(fills) > 32:
        warnings.append(f"{len(fills)} distinct fill colours: consider --max-colors")
    if stats["groups"] and not any(el.get("id") for el in root.iter() if local(el.tag) == "g"):
        warnings.append("groups have no ids: harder to edit")
    if stats["bytes"] > 200_000:
        warnings.append(f"file is {stats['bytes'] // 1024} KB")
    return {"ok": not errors, "errors": errors, "warnings": warnings, "stats": stats}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("svg")
    ap.add_argument("--kind", default="logo", choices=sorted(LIMITS))
    ap.add_argument("--max-nodes", type=int)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    res = lint(a.svg, a.kind, a.max_nodes)
    if a.json:
        print(json.dumps(res, indent=2))
    else:
        print(("PASS" if res["ok"] else "FAIL") + f" {a.svg} " + " ".join(f"{k}={v}" for k, v in res["stats"].items()))
        for e in res["errors"]:
            print("  error:", e)
        for w in res["warnings"]:
            print("  warning:", w)
    sys.exit(0 if res["ok"] else 1)


if __name__ == "__main__":
    main()
