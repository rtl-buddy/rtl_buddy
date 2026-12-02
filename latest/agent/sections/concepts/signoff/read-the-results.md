## Read the results

Each check writes `artefacts/<run>/<check>/check.json` next to `signoff.yaml`, with its tool's report and log:

| Check | Report | Count |
|---|---|---|
| `klayout-<deck>` | `<check>.lyrdb`, KLayout's report database | Marker items, per category in `rules` |
| `magic-drc` | `magic-drc.rpt`, each rule with its error boxes | Error boxes, per rule in `rules` |
| `lvs` | `lvs.rpt` and `lvs.json` from Netgen, the extracted `<top>.spice` | Device, net, pin and property differences, as LibreLane counts them |
| external | `<name>.log` | None; the exit status decides |

A check ends in one of three results:

- `PASS`: no violations.
- `FAIL`: the tool ran and found violations, or an external command exited non-zero.
- `ERROR`: the check could not run. Its `stage` is `setup` (a missing tool, input, runset or working directory) or `tool` (the tool exited non-zero or wrote no readable report, or the check stopped on an unexpected error).

The run is `PASS` when no check is `ERROR` and every non-advisory check passed. A run that failed only on violations has no `fail_stage`; one with an `ERROR` check has `fail_stage` `dispatch`, `tool` or `setup`, the first of those that any check reached. `xfail` follows [Expected Failures](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/expected-failures/) and never excuses an `ERROR`.

`artefacts/<run>/result.json` holds the whole verdict. `rb --machine signoff` prints the same rows, with `checks`, `failed_checks`, `error_checks` and `advisory_failed_checks`, in the [machine envelope](https://rtl-buddy.github.io/rtl_buddy/latest/agents/). A `--check` invocation replaces `result.json` with a verdict on the selected checks only, marked `partial: true` with `selected_checks` listing them; a full run's verdict has neither field. A run skipped by `--check` leaves `result.json` as it was.
