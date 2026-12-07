## Per-elaboration vs source-point figures

Use the source-point figure to ask whether any test reached a point in the RTL. Use the per-elaboration figure when you need to see coverage for each compiled variant. Verilator records its points per elaborated module, so a parameter change or a different set of defines can give the same source point more than one entry. Here is an example from a suite with seven distinct builds.

| Metric | Source points | Per elaboration |
|---|---|---|
| line | 355/399 (89.0%) | 760/924 (82.3%) |
| branch | 351/374 (93.9%) | 792/954 (83.0%) |
| toggle | 140715/145692 (96.6%) | 290437/313312 (92.7%) |

RTL Buddy reports both figures.

- **Per elaboration** (`totals`) counts a point separately for each build that contains it. A build that missed a block leaves its copy uncovered even if another build hit it.
- **Source point** (`source_totals`) counts a point as covered when any elaboration hit it. Use this figure for a coverage target stated across the whole suite.

Verilator counts a line point for each block of code. An `if` arm and its `else` on one source line count as two points. The units stay the same for a test, a file, and the full run.

Source points come from the coverage model. A run with only LCOV fallback records no module, so its two figures are equal. If the run produced no model, the summary prints `Coverage source points: unavailable (no coverage model)`.
