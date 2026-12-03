---
description: Check a finished layout with `rb signoff`, running the PDK's KLayout DRC decks, Magic DRC, Magic-and-Netgen LVS and external acceptance commands, locally or on Slurm.
---

# Sign-off

Use `rb signoff` to check a finished layout before tape-out. It reads the GDS layout and the netlist with its power connections. Run the checks for your process and, if needed, add your foundry or shuttle's acceptance command. The result shows which checks passed and which need attention.

## Install the sign-off tools

The checks supplied by a process design kit (PDK) use KLayout, Magic and Netgen. Put the tools for your chosen checks on `PATH`. To check the tools for sign-off, run:

```bash
rb tool-check --required-for signoff
```

A check whose tool is missing ends in `ERROR` and names `rb tool-check --explain <tool>`. A PDK's KLayout decks may need a KLayout built with a recent Ruby; `rb tool-check --explain klayout` says what to check.

## Write a sign-off run

Start with a completed `rb pnr <run> -c <pnr.yaml> --gds` run. Make sure its process design kit already defines the [checks to run](#configure-the-pdk). Save this example as `signoff/signoff.yaml` for a run named `chip_pnr` in `pnr/pnr.yaml`:

```yaml
rtl-buddy-filetype: signoff_config
runs:
  - name: chip
    desc: Sign-off of the routed chip
    pnr: chip_pnr
    pnr-path: ../pnr/pnr.yaml
```

From the project root, run:

```bash
rb signoff chip -c signoff/signoff.yaml
```

Look for `PASS` and the per-check verdicts in `signoff/artefacts/chip/result.json`. If a check reports `FAIL` or `ERROR`, read its report and log under `signoff/artefacts/chip/<check>/`. For a walkthrough with a complete template layout and shuttle checks, see [Tape Out on wafer.space](../wafer-space.md#check-the-gds-and-submit-it).

The layout is `<pnr dir>/artefacts/<run>/<top>.gds`, the netlist `<top>.routed.pwr.v`, and the PDK the one the P&R run's platform uses. To check a layout produced by another flow, set `gds` and `pdk`. Set `netlist` for LVS and set `top` if the top cell has a different name from the file.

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

## Configure the PDK

Set `signoff-tools:` on a `cfg-pdks` entry to select the rule files and tool settings for your process. Design-rule checks (DRC) look for shapes that break manufacturing rules. Layout versus schematic (LVS) compares the connections in the layout with the intended circuit. Add blocks for the checks you need.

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

- Use `{gds}`, `{netlist}`, `{top}`, `{check_dir}` (the check's own artefact directory), or `{cpus}` in `command`, `cwd` and `env`. Write `{{` and `}}` for literal braces. In a string command, leave the placeholders unquoted. RTL Buddy quotes their values for the shell. A list command receives each value as a literal argument.
- A relative `cwd` resolves from `signoff.yaml` after substitution. The default is `{check_dir}`. Look for the command's output in `<check_dir>/<name>.log`. A command that cannot start, including a shell exit of 126 or 127, is an `ERROR`.
- The command inherits RTL Buddy's environment. If it launches `python3` and needs a different Python environment, put that environment first on `PATH`. For example, use `command: "PATH=/opt/precheck/.venv/bin:$PATH python precheck.py --input {gds}"`.
- Choose a name separate from the built-in checks and output files. The reserved names are `lvs`, `magic-drc` and `dispatch`, and the reserved prefixes are `klayout-` and `result.json`.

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
