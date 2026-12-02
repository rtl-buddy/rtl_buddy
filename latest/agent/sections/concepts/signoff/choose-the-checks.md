## Choose the checks

Without `checks:`, a run runs every check the PDK configures and every external check it defines, in that order. `checks:` lists the ones to run; a name the PDK and the run do not configure is a configuration error that lists the available ones. `--check <name>` on the command line narrows one invocation further. With a run name, a `--check` the run does not configure is an error; without one, each run in the suite runs the selected checks it configures and a run with none of them is `SKIP`.

`advisory:` lists checks whose violations are reported but do not fail the run. Use it for a check the acceptance flow treats as informational. A check that cannot run (`ERROR`) still fails the run.

```yaml
    checks: [klayout-drc, klayout-antenna, magic-drc, lvs]
    advisory: [magic-drc]
```
