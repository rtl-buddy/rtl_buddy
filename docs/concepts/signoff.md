---
description: Check a finished layout with `rb signoff`, running the PDK's KLayout DRC decks, Magic DRC, Magic-and-Netgen LVS and external acceptance commands, locally or on Slurm.
---

# Sign-off

`rb signoff` checks a layout before tape-out. It reads the GDS and powered netlist of a finished `rb pnr` run, or a layout you name, and runs the checks the PDK configures: KLayout rule decks (DRC, antenna, density), Magic DRC, and LVS by Magic extraction compared with Netgen. A run can add external acceptance commands, such as a foundry's or shuttle's own precheck. The run ends with one verdict and a result for each check.

Sign-off does not re-run P&R. It reads the run's `<top>.gds` and `<top>.routed.pwr.v`, so `rb pnr <run> -c <pnr.yaml> --gds` must have finished first.

## Install the sign-off tools

The PDK checks need KLayout, Magic and Netgen on `PATH`. A run that uses only some checks needs only their tools. Check them with:

```bash
rb tool-check --required-for signoff
```

A check whose tool is missing ends in `ERROR` and names `rb tool-check --explain <tool>`. A PDK's KLayout decks may need a KLayout built with a recent Ruby; `rb tool-check --explain klayout` says what to check.

## Configure the PDK

The `signoff-tools:` block of a `cfg-pdks` entry names the decks and setup files. Each block is optional, and each one present makes checks available:

| Block | Check names | What runs |
|---|---|---|
| `klayout.<deck>` | `klayout-<deck>` | `klayout -b -zz -r <runset>` with `input`, `topcell`, `report` and the deck's `defines` as `-rd name=value` |
| `magic` | `magic-drc` | Magic reads the GDS, flattens the `flatglob` cells and runs `drc check` in `drc-style` |
| `lvs` (needs `magic`) | `lvs` | Magic extracts a SPICE netlist from the GDS; Netgen compares it with the powered netlist using the PDK's setup |

```yaml
cfg-pdks:
  - name: mypdk
    # ...
    signoff-tools:
      env: {PDK_ROOT: /opt/pdks}
      klayout:
        drc:
          runset: /opt/pdks/mypdk/libs.tech/klayout/drc/mypdk.drc
          defines: {feol: true, beol: true}
          cpus-define: threads
        antenna:
          runset: /opt/pdks/mypdk/libs.tech/klayout/drc/mypdk_antenna.drc
      magic:
        rcfile: /opt/pdks/mypdk/libs.tech/magic/mypdk.magicrc
        flatglob: ["*_CDNS_*"]
      lvs:
        setup: /opt/pdks/mypdk/libs.tech/netgen/mypdk_setup.tcl
        spice: /opt/pdks/mypdk/libs.ref/cells/spice/cells.spice
```

`env` is set for every sign-off tool and external check, for example the variables a Magic rc file reads. `cpus-define` names the deck define that receives the CPU count the check runs with. `spice` names the cell SPICE netlists: Magic reads them for port order and Netgen for the cells' contents. Every key is in the [YAML reference](../reference/yaml.md#signoffyaml).

## Write a sign-off run

A `signoff.yaml` run names the P&R run to check, by name and `pnr.yaml`:

```yaml
rtl-buddy-filetype: signoff_config
runs:
  - name: chip
    desc: Sign-off of the routed chip
    pnr: chip_pnr
    pnr-path: ../pnr/pnr.yaml
```

```bash
rb signoff chip
```

The layout is `<pnr dir>/artefacts/<run>/<top>.gds`, the netlist `<top>.routed.pwr.v`, and the PDK the one the P&R run's platform uses. To check a layout that `rb pnr` did not write, give `gds` and `pdk` instead, with `netlist` for LVS and `top` when the top cell is not named after the file.

## Choose the checks

Without `checks:`, a run runs every check the PDK configures and every external check it defines, in that order. `checks:` lists the ones to run; a name the PDK and the run do not configure is a configuration error that lists the available ones. `--check <name>` on the command line narrows one invocation further. With a run name, a `--check` the run does not configure is an error; without one, each run in the suite runs the selected checks it configures and a run with none of them is `SKIP`.

`advisory:` lists checks whose violations are reported but do not fail the run. Use it for a check the acceptance flow treats as informational. A check that cannot run (`ERROR`) still fails the run.

```yaml
    checks: [klayout-drc, klayout-antenna, magic-drc, lvs]
    advisory: [magic-drc]
```

## Adjust a check for one run

A run can change what the PDK sets for its own layout:

- `klayout.<deck>.defines` merge over the deck's defines, key by key; `cpus-define` replaces the deck's.
- `magic.flatglob` patterns are added to the PDK's, for cells whose internal geometry Magic should check flat.
- `lvs.extract-unique`, `abstract-cells`, `flatten-cells`, `ignore-cells` and `short-resistor` replace the PDK's values.

```yaml
    klayout:
      drc: {defines: {feol: false}}
    magic:
      flatglob: ["sram_*"]
```

## Add an external acceptance check

An `external.<name>` entry runs a command on the layout. It passes when the command exits 0 and fails on any other exit status. The command is an argument list, or one string that `/bin/sh -c` runs:

```yaml
    external:
      precheck:
        command: [precheck, --input, "{gds}", --top, "{top}", --jobs, "{cpus}"]
        cwd: /opt/precheck
        env: {PRECHECK_MODE: strict}
```

`command`, `cwd` and `env` values may use `{gds}`, `{netlist}`, `{top}`, `{check_dir}` (the check's own artefact directory) and `{cpus}`; write `{{` and `}}` for literal braces. In a string command, each value goes in shell-quoted, so a path with spaces or shell characters stays one argument; write the placeholder without quotes of your own. A list command gets the values as they are. A relative `cwd` is relative to `signoff.yaml` after its placeholders are filled; without `cwd` the command runs in `{check_dir}`. Its output goes to `<check_dir>/<name>.log`. A command that cannot start, including a shell exit of 126 or 127, is an `ERROR`. The command inherits rb's environment, including the `PATH` of the Python environment rb runs from; a Python tool that starts `python3` itself needs its own environment first on `PATH`, for example `command: "PATH=/opt/precheck/.venv/bin:$PATH python precheck.py --input {gds}"`. An external check's name cannot be `lvs`, `magic-drc` or `dispatch`, or start with `klayout-` or `result.json`: those name built-in checks and the run's own files.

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

The run is `PASS` when no check is `ERROR` and every non-advisory check passed. A run that failed only on violations has no `fail_stage`; one with an `ERROR` check has `fail_stage` `dispatch`, `tool` or `setup`, the first of those that any check reached. `xfail` follows [Expected Failures](expected-failures.md) and never excuses an `ERROR`.

`artefacts/<run>/result.json` holds the whole verdict. `rb --machine signoff` prints the same rows, with `checks`, `failed_checks`, `error_checks` and `advisory_failed_checks`, in the [machine envelope](../agents.md). A `--check` invocation replaces `result.json` with a verdict on the selected checks only, marked `partial: true` with `selected_checks` listing them; a full run's verdict has neither field. A run skipped by `--check` leaves `result.json` as it was.

## Run the checks on Slurm

Full-chip DRC can take hours and many CPUs. `--dispatch slurm` submits one job per check through the project's `cfg-dispatch` and waits for them all:

```bash
rb signoff chip --dispatch slurm
```

Each job's reservation comes from built-in defaults, then `cfg-dispatch.resources`, then the run's `resources:`, then `resources.checks.<check>`, field by field. A `resources.checks` key that names no check the PDK or the run configures is a configuration error. A run without `resources:` warns that its checks get the dispatch defaults.

```yaml
    resources:
      cpus: 2
      mem: 4G
      time: "01:00:00"
      checks:
        klayout-drc: {cpus: 16, mem: 32G, time: "06:00:00"}
        lvs: {mem: 16G}
```

A check sees the CPUs of its job and passes their count to `cpus-define` and `{cpus}`. Scheduler logs go to `artefacts/<run>/dispatch/<check>.slurm.log`, and rtl_buddy's own log for the job to `<check>.rtl_buddy.log`. A job that ends without a `check.json`, for example one killed for time or memory, makes that check `ERROR` with stage `dispatch` and names the log. Interrupting `rb signoff` cancels the jobs it submitted.

## Simulate the signed-off netlist

A test model can simulate the same P&R netlist with the PDK's cell models; see [Gate-level simulation](tests.md#simulate-a-gate-level-netlist).
