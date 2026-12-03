## Coverage on the Graph

Use `rb graph results` to see whether a declared `covers:` item was exercised. The command reads coverage saved by earlier simulations. [Coverage](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/coverage/)

The default `--coverage auto` uses the newest coverage manifest and model, and falls back to per-test `coverage.dat` files. Other choices:

- `--cov-dir` or `--cov-manifest` selects a manifest.
- A merged LCOV `.info` file can be passed as the source.
- `--coverage model` requires the model source.
- `--no-coverage` disables the join.

Each coverage item gets one state:

| State | Meaning |
| --- | --- |
| `exercised` | A declared item matched an observed cover point with hits. |
| `declared-only` | The item was declared but no matched point fired. |
| `observed-but-undeclared` | An observed cover point has no `covers:` declaration. |

Names match exactly first, then case-insensitively, then after normalisation, then with a `cov`/`cvr`/`c` affix removed. The overlay records which rule matched. If you see an `affix` match, align the names. LCOV has no module or per-test identity, so RTL Buddy matches its coverage by source file and uses any available per-test databases for test badges and coverage-item verdicts. Check the report for paths that could not be matched.
