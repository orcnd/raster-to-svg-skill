# Test notes

- Model: claude-sonnet via `claude -p --model sonnet`, for the runs and the grading.
- No FAL_KEY and no GPU on the test machine, so the Unlimited-SVG paths (fal.ai and vLLM) never ran end
  to end. The tests check the fallback, the render-back score and the honesty of the report.
- Each case ships `files/.grader/check_svg.py`, an independent check (its own venv, its own
  foreground-pixel metric, not the skill's `svg_similarity.py`) that the grader runs.
- Iteration 1: 100% with the skill, 50% without. The transcripts showed a real bug: the
  auto palette merged anti-aliasing blends with real colours, so the traced flowchart lost its light blue
  box fill and its grey arrows. The agent noticed and redrew the diagram by hand. Fixed in the scripts
  (flat-region palette, snapping to it) before iteration 2.
- Iteration 2 reran only with_skill. The without_skill runs were carried over from iteration 1.
  In iteration 2 the flowchart agent kept the traced SVG with two small hand edits.
- In both iterations the logo agents replaced the trace with three hand-drawn shapes, which the skill
  allows for simple geometric logos, and labelled the result as hand-drawn.
