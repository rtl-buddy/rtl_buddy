---
name: rtl-buddy-signoff
description: Set up, run and triage rtl_buddy layout sign-off (rb signoff) — KLayout DRC decks, Magic DRC, Magic/Netgen LVS and external acceptance commands — and gate-level simulation of a P&R or synthesis netlist.
---

# rtl_buddy sign-off

Report `rb --version` at the top of every run summary.

Use `rb --machine`. Behaviour and result fields: `rb --machine docs show concepts/signoff` (one section: `concepts/signoff#<anchor>`). Keys: `rb --machine docs show reference/yaml#signoffyaml` and `reference/yaml#pdk-sign-off-and-simulation-models`. Gate tools with `rb --machine tool-check --required-for signoff`.

## Set up

- The PDK entry's `signoff:` block in `root_config.yaml` holds the decks and setup files: `klayout.<deck>` (check `klayout-<deck>`), `magic` (`magic-drc`), `lvs` (`lvs`, also needs `magic`). Do not confuse it with the `signoff:` timing gates of a `cfg-pnr-platforms` entry or `pnr.yaml` run.
- A `signoff.yaml` run names `pnr` + `pnr-path`; the P&R run must have been run with `--gds`. For a layout from elsewhere, give `gds` + `pdk` (and `netlist`, `top`).
- Pass the job's CPU count to a deck through `cpus-define`, not a fixed define, so local and Slurm runs both use what they have.
- Put foundry or shuttle acceptance scripts under `external:`. Their exit status is the verdict, so check that the script exits non-zero on a rejected layout before trusting a `PASS`.

## Run loop

```bash
rb --machine signoff --list -c <signoff.yaml>
rb --machine signoff <run> -c <signoff.yaml>                     # every configured check, here
rb --machine signoff <run> -c <signoff.yaml> --check lvs          # one check
rb --machine signoff <run> -c <signoff.yaml> --dispatch slurm     # one job per check
```

- Full-chip KLayout DRC and LVS are heavy: use `--dispatch slurm` and size each check in `resources.checks.<check>`. Without `resources:` every check gets the dispatch defaults and the run warns.
- Re-running a check replaces its directory, so copy a report you want to keep before a rerun.

## Read results

- Exit 0 when the run is `PASS` (or an accepted `XFAIL`), 1 otherwise, 2 for a fatal config error.
- Per check: `result` (`PASS`, `FAIL`, `ERROR`), `count`, `rules` (top rules by count), `report`, `log`. `failed_checks` lists violations, `error_checks` checks that did not run, `advisory_failed_checks` violations that do not fail the run.
- No `fail_stage` means the layout has violations. `fail_stage` `setup`, `tool` or `dispatch` means a check did not run, and the layout is unjudged; never report it as clean or dirty.
- `xfail` never excuses an `ERROR`.

## Triage

- `ERROR` stage `setup`: a missing tool (`rb tool-check --explain <tool>`), GDS or netlist (`desc` names the `rb pnr ... --gds` to run), runset, rc file or working directory.
- `ERROR` stage `tool` on a KLayout deck: read `<check>.log`. A Ruby `SyntaxError` while loading the deck means the KLayout is built against a Ruby too old for the PDK's deck.
- `ERROR` stage `dispatch`: the job ended without `check.json`; read `dispatch/<check>.slurm.log` and raise that check's `mem` or `time`.
- A DRC flood of rules on layers the design never drew (deep N-well, wells, implants) usually means the GDS layer numbers are wrong: check that stream-out used the PDK's LEF/DEF layer map before reading individual rules.
- Magic DRC errors only inside foundry cells (I/O pads, SRAMs): add their sub-cells to `magic.flatglob`, or make `magic-drc` advisory when the acceptance flow treats it so.
- LVS: read `lvs.rpt` from the end. `unmatched_pin` on supply nets with all else matching usually means the power grid does not reach the cell rails (check the P&R run's PDN connectivity) or the layout has no supply labels. `device_difference` or `net_difference` points at a real mismatch; open `lvs.rpt` at the first unmatched net.
- `property_fail` only: device sizes differ, often a cell SPICE that does not match the cell GDS.

## Gate-level simulation

- A `models.yaml` model with `netlist: {pnr: <run>, config: <pnr.yaml>}` (or `synth:`) compiles that run's netlist with the PDK's `sim-models`. `power-pins: true` uses the netlist with supply ports; check whether the PDK's models need them driven.
- Use the `icarus` builder for cell models with UDPs; Verilator handles them poorly.
- A missing netlist fails the filelist and names the command that writes it; run that instead of pointing `filelist:` at the file by hand.
