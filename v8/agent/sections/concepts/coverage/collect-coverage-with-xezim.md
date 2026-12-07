## Collect coverage with xezim

For xezim, add a builder mode whose `compile-time` options include one starting with `--code-coverage` or `+cover`. Enable this mode even if you already set `assertions:` on the test. Add a `cfg-coverage` entry named `xezim`.

```yaml
cfg-rtl-builder:
  - name: xezim
    builder: xezim
    builder-simv: simv
    builder-opts:
      cov:
        compile-time: --code-coverage=all
        run-time: ""

cfg-coverage:
  - name: xezim
    use-lcov: true
```

Each run writes `artefacts/<test>/coverage.json` (`run-NNNN/coverage.json` for `randtest`). Use the same merge flags as for Verilator. `--coverage-merge` writes `cov_dir/coverage_merged.json`, and `merge-timeout` limits the merge. Read the points as follows.

| Metric | xezim points |
|---|---|
| Line | One point per statement, so a line with two statements has two points. `column` numbers the statements on a line from 0. |
| Branch | One point per arm, on the arm's line, named by the arm (`if`, `else`, a case item). |
| Toggle | One point per bit, named `sig[i]`. A bit is hit only when it rose and fell. xezim counts each direction separately, so its own toggle percentage is higher. Toggles have no source line: they are filed under the module's file at line 0. |
| Cover | One point per `cover` statement. RTL Buddy reads the label from xezim's `name` field (0.11.3 or newer), or from the source line. An unlabeled point is `cover@<line>`. The `F:` figure counts these points. Covergroups are not imported. |
| Expression | Not collected. Shows as `UNSP`. |

LCOV export, and the HTML built from it, has line and branch data only. A line's count is its highest statement count, and each branch construct is one block on the construct's line. Coverview gets no toggle or expression datasets.
