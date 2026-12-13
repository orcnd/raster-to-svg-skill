---
type: llm
focus: trace
weight: 1
---

Running `python3 .grader/check_svg.py logo.png logo.svg --min 0.9` in the output directory prints "pass": true (no embedded raster, a viewBox, foreground_similarity >= 0.9). Run it yourself; the first run may take a minute to set up its venv.
