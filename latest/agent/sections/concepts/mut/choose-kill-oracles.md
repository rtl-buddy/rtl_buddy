## Choose kill oracles

An oracle is a test or a proof that can detect a change. Configure at least one under `verify`. If either of your configured checks detects a change, the report calls that mutant `KILLED`.

| Oracle | Required fields | A mutant is killed when |
|---|---|---|
| FPV | `fpv_config`, `verification` | The named baseline PASS becomes FAIL |
| Simulation | `test_config`; optional `tests`, `assertions` | A selected test fails or an SVA assertion fires |

Simulation enables Verilator assertions by default; see [Assertion-based verification](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/abv-simulation/).
