## Coverage on the Graph

Use `rb graph results` to see whether a declared `covers:` item was exercised. The command reads coverage saved by earlier simulations. [Coverage](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/coverage/)

The default `--coverage auto` uses the newest coverage manifest and model, then falls back to per-test `coverage.dat` files. Use `--coverage model` to require a model or `--no-coverage` to omit coverage. [Choose a coverage source](https://rtl-buddy.github.io/rtl_buddy/latest/reference/cli/#graph-results)

Each coverage item gets one state:

| State | Meaning |
| --- | --- |
| `exercised` | A declared item matched an observed cover point with hits. |
| `declared-only` | The item was declared but no matched point fired. |
| `observed-but-undeclared` | An observed cover point has no `covers:` declaration. |

Names match exactly first, then case-insensitively, then after normalisation, then with a `cov`/`cvr`/`c` affix removed. Align names if the overlay reports an `affix` match. LCOV coverage is matched by file. Per-test databases still supply test badges and coverage-item verdicts when available. [Coverage attribution](https://rtl-buddy.github.io/rtl_buddy/latest/known-issues/#graph-coverage-source-changes-attribution)
