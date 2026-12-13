---
type: llm
focus: trace
weight: 1
---

All five labels from the image ("Release flow", "Upload", "Validate", "Publish", "fails go back to Upload") appear in flowchart.svg either as <text> element content or as aria-label/data-text/<title> on the group holding their glyphs (the text_labels list printed by .grader/check_svg.py shows them). Missing or misspelled labels fail.
