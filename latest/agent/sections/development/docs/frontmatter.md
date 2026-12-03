## Frontmatter

Start each page with an accurate one- or two-sentence `description`. The CLI reference generator supplies its own.

```markdown
---
description: One or two sentences describing what this page covers.
---

# Page Title
```

`rb docs list` and `rb docs show --machine` use the description as the page summary. State what the reader will find on the page so people and agents can decide whether to open it. CI checks it with `scripts/check_docs_frontmatter.py --check`.

Start with one H1 and a sentence stating what the page helps the reader do. Include only sections the reader needs.
