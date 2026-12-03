---
description: Run OpenROAD gate-level power analysis from synthesis or P&R outputs using static, synthetic, SAIF, or VCD activity.
---

# Power Analysis

Use `rb power` to estimate how much power your design uses. Both examples below use the same design from the project template. Start with [an estimate from synthesis](#run-power-analysis), then [measure a workload on the routed design](#capture-saif-activity) when you have a simulation trace and want to account for the clock tree and wire capacitance. For an FPGA, see [Read power results](fpga.md#read-power-results).

## Install OpenROAD

OpenROAD 25Q1 or newer must be on `PATH` or configured under `cfg-power-tools`. Only `tool: openroad` is supported; other tools report `SKIP`.

From the project root, run `uv run rb tool-check --explain openroad` to check the installation. [Install external tools](../install.md#external-tools-by-feature)

## Run power analysis

Run a static estimate on the template's ALU subsystem before making a layout or capturing a waveform. Start at the root of a [template project with its environment set up](../quickstart.md#set-up-the-project). You need `curl` to fetch the Nangate45 cell library, [Yosys](synthesis.md#install-the-tools) to map the design to that library, and [OpenROAD](#install-openroad) to estimate power.

```bash
./synth/demo_tiny_alu_subsys/download_pdk.sh
uv run rb synth demo_tiny_alu_subsys_synth_nangate45 -c synth/demo_tiny_alu_subsys/synth.yaml
uv run rb power demo_tiny_alu_subsys_power_static -c power/demo_tiny_alu_subsys/power.yaml -l 1000
```

Look for `PASS` beside `demo_tiny_alu_subsys_power_static`, then open `power/demo_tiny_alu_subsys/artefacts/demo_tiny_alu_subsys_power_static/power.rpt` and find the `Total` row. If OpenROAD fails during power analysis, read `power.log` in that directory. If the power run reports a missing `synth_netlist.v`, check the synthesis result first.

## Capture SAIF activity

Use a routed layout and a simulation trace to estimate the power of a workload. Start from the same template root after [mapped synthesis](#run-power-analysis). You need OpenROAD to route the design and Verilator to run `csr_smoke`, a test that writes to the subsystem's registers and checks the results. The debug test writes an FST waveform. `rb saif` converts it to a record of how often signals transition and how long they spend at each logic value.

```bash
uv run rb pnr demo_tiny_alu_subsys_pnr_nangate45 -c pnr/demo_tiny_alu_subsys/pnr.yaml -l 1000
uv run rb -M debug test csr_smoke -c verif/demo_tiny_alu_subsys/tests.yaml
uv run rb saif verif/demo_tiny_alu_subsys/artefacts/csr_smoke/dump.fst \
  verif/demo_tiny_alu_subsys/artefacts/csr_smoke/dump.saif
uv run rb power demo_tiny_alu_subsys_power_postpnr -c power/demo_tiny_alu_subsys/power.yaml -l 1000
```

Look for `PASS` beside `demo_tiny_alu_subsys_power_postpnr`. In `power/demo_tiny_alu_subsys/artefacts/demo_tiny_alu_subsys_power_postpnr/`, open `power.rpt` for the `Total` row and `activity_census.rpt` for the activity sources OpenROAD used. Before relying on the total for your workload, look for warnings about unused trace activity or a clock-rate mismatch. [Check how the trace was used](#check-how-the-trace-was-used), [Check the trace's clock rates](#check-the-traces-clock-rates)

If the routed database is missing, check the P&R run's `pnr.log`. If `dump.fst` is missing, check that the debug test passed before converting its waveform.

### Convert other waveforms

The converter accepts FST or VCD. If the trace starts at the testbench, set `activity.scope` to the design top. Conversion time grows with the number of value changes, and memory with the number of time steps.

Names are written in the form OpenROAD's `read_saif` reads, so one name cannot fail the whole read. An escaped Verilog name loses its leading backslash: the trace's `\u_a.n1` is written `u_a.n1`, and a bracket in a name is written `\[`. A net or instance whose name has no readable form is left out, an instance with everything beneath it, and `rb saif` warns with the count (`saif.names_skipped`). See [Known Issues](../known-issues.md#rb-saif-leaves-out-names-read_saif-cannot-read).

## Interpret results

The summary names the design source and activity source, then reports total, internal, switching, and leakage power in SI units.

On a multi-corner platform the reported watts are those of the worst corner, the one with the highest design total. `worst_corner` names it, `corners` holds every corner's four figures, and `power.rpt`, `power_instances.rpt` and the physical model describe that corner.

A run passes when OpenROAD exits 0, emits no `[ERROR ...]` line, and produces a readable `Total` row for every corner. For a SAIF run, the [clock-rate check](#check-the-traces-clock-rates) can also fail the run. A run skips when filtered by `reglvl` or when its tool has no backend.

## Choose the design source

| Source | Input | Timing and parasitics | Required upstream runs |
| --- | --- | --- | --- |
| `netlist-source: synth` (default) | `synth_netlist.v` | User SDC, no wire parasitics or clock tree | `rb synth` |
| `netlist-source: pnr` | `<top>.routed.odb` | Routed SDC, CTS, and parasitics | `rb synth`, then `rb pnr` |

The `synth` source suits early leakage and activity comparisons but underestimates switching, which lacks wire capacitance. Use `pnr` for a post-route estimate; if the routed ODB is missing, rerun `rb pnr`.

## Define power runs

Copy the template's `power/demo_tiny_alu_subsys/power.yaml` for the kind of run you need. Update the entry's design source and use `platform` to select a `cfg-pnr-platforms` entry with your process and cell library. Paths in each entry resolve from `power.yaml`. [Configuration example and field reference](../reference/yaml.md#poweryaml)

- A `synth` source requires `synth`, `synth-path` and `constraints`.
- A `pnr` source requires `pnr` and `pnr-path`. It uses the routed SDC unless `constraints` overrides it.
- Use `phys-run` to [pair the model with a synthesis run](#pair-the-model-with-a-synthesis-run).

A platform with `corners:` analyses every listed corner in one session and one SDC mode. [Known Issues](../known-issues.md#rb-power-times-every-corner-in-one-sdc-mode)

## Select activity

| Mode and fields | Applied activity |
| --- | --- |
| `mode: static` | No activity command |
| `mode: dynamic` with `activity.saif` | Per-signal SAIF activity |
| `mode: dynamic` with `activity.vcd` | Per-signal VCD activity |
| `mode: dynamic` with no trace | Synthetic toggle rate and static probability, set globally and on the primary inputs |

Choose one trace and set `activity.scope` to the design's instance in it, such as `tb_top/u_dut`. For synthetic activity, use [the default rates or set your own](../reference/yaml.md#poweryaml). Synthetic values also apply to primary inputs, including those OpenSTA does not time. A `NaN` or infinite total can indicate a clock with no finite period. [Troubleshooting](#troubleshooting)

## Check how the trace was used

OpenROAD can read a pin's value from the trace and still not use it in `report_power`. Its `Annotated N pin activities.` line and `report_activity_annotation` count the pins the trace named, not the activities the analysis used. So after the analysis, a SAIF or VCD run records both:

- `activity_annotation`: the `report_activity_annotation` counts, such as `{"saif": 16, "unannotated": 0}`.
- `activity_origins`: how many pins took their activity from each origin as `report_power` used it. The pins are the top-level ports and every leaf-instance pin except power and internal pins, the set `report_activity_annotation` counts. `saif` or `vcd` is the trace, `propagated` is derived from other pins, `clock` is the SDC clock's rate, `input` is the default input rate, and `unknown` is no activity at all, which counts as zero.
- `activity_unused`: the pins the trace annotated whose activity came from elsewhere, other than the clock pins. It gives the count, the number annotated, the count per origin and the first five pin names.
- `activity_annotated_clock`: the annotated pins that take the SDC clock's rate in place of the trace's. A SAIF run compares them with the SAIF; see [Check the trace's clock rates](#check-the-traces-clock-rates).

When `activity_unused` is not zero, the run warns (`power.trace_activity_unused`):

```text
power run "demo_power_saif": 4 of the 16 pins the SAIF annotated do not take that activity in report_power (unknown: 4) — m, um/Q, uo/A, uo/Y. ...
```

This warning leaves the verdict unchanged. Check whether the named pins belong to a RAM or another macro whose outputs OpenROAD leaves at zero activity. [Known Issues](../known-issues.md#annotated-activity-on-a-macros-outputs-is-not-used)

Look for the fields in `--machine` output. `activity_annotation.rpt` lists the smaller of the annotated and unannotated pin sets. If another input also annotated pins, it lists the annotated pins with their sources. `activity_census.rpt` lists per-origin counts, plus the origin, density and duty for pins that got their activity from somewhere other than the trace or propagation. On a multi-corner platform the census reads the corner with the highest total. Set `activity.origin-census: false` to skip the per-pin census and the clock-rate check while keeping the counts.

## Check the trace's clock rates

If a clock stops in simulation or runs at a different rate, check which rate OpenROAD used for power. Pins on the SDC clock network that have no propagated activity use the SDC clock period, at two transitions per period. `report_activity_annotation` can still count them as trace-annotated. A clock network reached by a data input, such as the output of a clock-gating cell, can receive propagated activity.

A SAIF run compares each pin in `activity_annotated_clock` with the SAIF's own record for it. The SAIF's transition density is `TC` over `DURATION` times `TIMESCALE` and its duty `T1` over `DURATION`, as `read_saif` computes them. A pin disagrees when the two densities differ by more than `activity.clock-rate-tolerance` (default `0.1`, 10%) of the rate `report_power` used. The default allows for a trace that is not a whole number of periods long or whose clock starts after a short window; a stopped clock, or one at half or twice the SDC rate, is far outside it.

A disagreement has a direction:

- **above**: the SAIF's clock is faster than the SDC's. `report_power` costs the clock network at the slower SDC rate, so the watts understate the workload.
- **below**: the SAIF's clock is slower, stopped or gated at its source. The watts overstate the workload.

The result is `activity_clock_rate`:

| Field | Meaning |
| --- | --- |
| `tolerance` | The tolerance applied |
| `compared` | Annotated clock pins compared with their SAIF record |
| `mismatched`, `mismatched_above`, `mismatched_below` | Compared pins that disagree, in all and in each direction |
| `unmatched` | Annotated clock pins with no single SAIF record rb could find; not compared, and never counted as agreeing |
| `groups` | One entry per rate used: `clocks` (the SDC clocks of that period), `used_density` and `used_duty`, the same four counts, the SAIF's `trace_density_min` and `trace_density_max` over the compared pins, and up to five mismatched `examples` per direction with the SAIF's `density` and `duty` and the `direction` |

Densities are transitions per second. `activity.clock-rate-check` decides what a disagreement does:

| Value | Above (watts understate) | Below (watts overstate) |
| --- | --- | --- |
| `fail-above` (default) | The run fails | The run passes with a warning |
| `fail` | The run fails | The run fails |
| `warn` | The run passes with a warning | The run passes with a warning |
| `off` | No comparison and no `activity_clock_rate` | |

The description names the clocks and both rates. The `power.trace_clock_rate_mismatch` event records `direction`, `action` (`fail` or `warn`), and `check` for each direction. When the check fails, read `activity_annotation.rpt` and `activity_census.rpt` for evidence. The run withholds the watts and physical model. `xfail` applies as for any other design failure.

The clock-rate check requires SAIF and the activity origin census. With VCD or `activity.origin-census: false`, the default check skips. An explicit `activity.clock-rate-check: fail-above` or `fail` fails setup in either case. Neither option is in the options digest because neither changes the watts.

When a clock disagrees:

- If it should run at the SDC period, align the testbench clock with the SDC and capture the trace again.
- If the stopped or slower clock is the workload being measured, the totals overstate what that clock's network and the registers it clocks burn, which `power.rpt` books under `Clock` and `Sequential`. rb has no workaround: deleting or redefining the clock in the SDC would change the timing constraints the analysis also uses.

Look for `power.trace_clock_rate_unchecked` if some pins could not be compared. The check matches SAIF `NET` records below `activity.scope` after removing name escapes. Missing or conflicting records count in `unmatched`, as do all pins if the trace changed after OpenROAD read it. Unmatched pins warn without changing the verdict.

A VCD run records no `activity_clock_rate`: OpenROAD reads the VCD itself, and rb does not read it again for the per-pin rates. Convert the waveform with [`rb saif`](#capture-saif-activity) to have the clock rates checked.

## Map renamed instances

A netlist prepared for a simulator often renames instances, for example `u_a.u0` to `u_a__u0`, so the trace's instance names differ from the database's and their pins read no activity. Give `rb power` the pairs in a file and point `activity.instance-map` at it:

```text
# trace name    database name
u_a__u0         u_a.u0
u_a__mem_3_     u_a.mem[3]
```

```yaml
    activity:
      saif: ../../verif/demo/artefacts/gate_smoke/dump.saif
      scope: tb_top/u_dut
      instance-map: sim_names.map
```

- One pair per line; blank lines and lines starting with `#` are skipped. A backslash escapes the next character, so `\u_a.u0`, `u_a\.u0` and `u_a.u0` are one name.
- Each pair renames every SAIF `INSTANCE` of that name, at any depth, where the keyword and the name share a line, as SAIF writers put them. `activity.scope` names the instances as the file has them after the rename.
- A gzip-compressed SAIF works too; the renamed copy is plain text.
- The map applies to `activity.saif` only. `rb power` writes the renamed copy to [`activity.mapped.saif`](#inspect-artefacts) and reads that; the recorded trace and its hash stay the SAIF's, and the map's hash joins the options digest.
- A malformed line, a trace name given two database names, or a database name `read_saif` cannot read fails setup. A map that renames nothing warns (`power.instance_map_applied`).

## Extracted parasitics

A `pnr` source reads the P&R run's extracted `<top>.routed.spef` when the PDK sets [`rcx-rules`](pnr-floorplan.md#configure-the-physical-platform). Otherwise it estimates parasitics from global routing with the wire RC the P&R run timed and repaired with, sourcing the PDK's [`layer-rc-tcl`](pnr-timing.md#set-wire-rc) first when set. A configured `layer-rc-tcl` or `platform-tcl` missing from disk fails the run at `setup`.

Power analysis reruns the P&R [`session` hooks](pnr-runs.md#run-tcl-hooks) after setting wire RC and applying `dont-use-cells` and `keep-sizing-vt`. The hooks run from the P&R directory before reading or estimating parasitics. `$OUT_DIR` points to the power run and `$NETLIST` to the synthesis netlist. Power uses one SDC mode even when P&R used one per corner. Missing hooks fail at setup. The run fingerprints the hooks, P&R `inputs:`, and `layer-rc-tcl` when estimating.

Check the Parasitics column or the `parasitics` result field (`spef` or `estimated`). A `power.spef_rejected` warning means the run fell back to the estimate. The SPEF must come from the P&R run and be at least as recent as its `pnr.tcl`, which must contain `write_spef`. Rerun P&R to refresh those files before comparing estimates.

Extraction and the estimate can differ in either direction: switching power and slack move with the wire capacitance each one gives.

## Give hard macros a library

The `platform` corner characterises standard cells only. A hard macro such as an SRAM, PLL or hardened partition needs its own Liberty. Without one, the macro stays in `power_instances.rpt` but contributes exactly zero:

```text
Macro                  0.00e+00   0.00e+00   0.00e+00   0.00e+00   0.0%
```

The power run inherits the libraries of the run it references, so the usual case needs no configuration:

| `netlist-source` | Inherited from the upstream entry |
| --- | --- |
| `pnr` | `lib-paths` |
| `synth` | `lib-paths` and `lef-paths` |

A hardened block named under [`blocks:`](pnr-hierarchy.md#assemble-hardened-blocks) is resolved too. A block with no abstract fails the run before OpenROAD starts and names the block. Do not add the abstract's `.lib` to `lib-paths`: it has timing arcs but no power tables, and loading it makes OpenROAD ignore SAIF, VCD and `set_power_activity` values on the block's outputs. Without it the block reports 0 W and appears in the [unpowered-cell warning](#read-the-unpowered-cell-warning).

To add a library only the analysis needs, such as a corner the upstream run was not routed against, set `lib-paths` on the `power.yaml` entry:

```yaml
runs:
  - name: demo_power_macro
    netlist-source: pnr
    pnr: demo_pnr
    pnr-path: ../../pnr/demo/pnr.yaml
    platform: sky130hd_tt
    lib-paths: ["../../pdk/sram/sram_TT_1p8V_25C.lib"]
```

Paths resolve from `power.yaml`.

An entry, here or inherited, can map each corner to the macro's Liberty for it, as in [Sign off at several corners](pnr-timing.md#sign-off-at-several-corners). Each file is read into its corner only. A map must name every corner of the platform, or the run fails at setup with `power.lib_paths_corners`. Corners the platform lacks are ignored, so `rb power` accepts a map written for a platform with more corners than its own, unlike `rb pnr`. On a single-corner platform, such as the one [Known Issues](../known-issues.md#rb-power-times-every-corner-in-one-sdc-mode) recommends for one corner's figures, the entry is that corner's file. A file listed both as a plain entry and in a map fails setup with `power.lib_paths_duplicate`; drop the plain entry.

## Read the unpowered-cell warning

An instance whose master no Liberty covers reports `0.00e+00` in every column, the same as a cell that burns nothing. A run that finds one warns:

```text
power run "demo_power_macro": 1 instance(s) have no Liberty power data and report 0 W — sram_32x256.
```

`--machine` output adds `unpowered_cells`, `unpowered_cell_count` and `unpowered_instance_count`; all three are absent when nothing was found. To fix it, supply the cell's Liberty as described in [Give hard macros a library](#give-hard-macros-a-library).

The warning leaves the verdict unchanged. The estimate covers the cells with power data. Gate on `unpowered_cell_count` if you use the result for sign-off. PDK `fill-cells` are excluded from the count.

## Run a power regression

Use `--list` to see the named runs in a suite. To run several power suites, use a regression manifest:

```bash
rb power --list -c power/demo_tiny_alu_subsys/power.yaml
rb power-regression -c power_regression.yaml -l 1000
```

List configs in the [regression manifest](../reference/yaml.md#power_regressionyaml) relative to the manifest. See [OpenROAD threads](pnr-runs.md#openroad-threads) to set the thread count.

## Read a tagged P&R run

P&R runs made with [`rb pnr --run-tag`](pnr-runs.md#run-several-pr-calls-at-once) are read by `rb power` under the same tag:

```bash
rb pnr blk_a_pnr -c pnr/pnr.yaml --run-tag a &
rb pnr blk_b_pnr -c pnr/pnr.yaml --run-tag b &
wait
rb power blk_a_power -c power/power.yaml --run-tag a
```

A tagged call writes each power run under `artefacts/.runs/<tag>/<run>/`, with its own lock and `rtl_buddy.log` in `artefacts/.runs/<tag>/`, so tagged power calls run side by side as tagged P&R calls do.

- A `pnr` source reads the P&R result under the same tag, resolving `pnr-path` symlinks to their target directory. For a missing result, setup prints the `rb pnr ... --run-tag <tag>` command to create it. The run uses that result's SPEF timestamps and recorded block abstracts. Its `session` hooks run from the tagged P&R directory. [Read tagged P&R results](pnr-runs.md#export-and-read-tagged-results)
- With suites in separate directories, `rb power` can wait for the tagged P&R result (`artifact_lock.wait`). When both configs share a directory, wait for P&R to finish before starting power or the power call fails with `artifact_lock.contended`.
- The power suite keeps input copies under `artefacts/.runs/<tag>/.pnr/`. If a changed copy fails validation, remove the directory named in the error. A failed copy withdraws the run's previous outputs. Rebuilding P&R under the same tag can add another copy. Remove the tag's artefact tree when you no longer need it.
- A `synth` source uses the untagged synthesis result. `phys-run` fails setup under a tag because it would publish into that untagged directory.

## Pair the model with a synthesis run

A complete physical model needs the synthesis run's per-module cells and area and the power run's per-instance watts in one artefact directory. Each run publishes into its own directory by default. If the suites are split into `synth/` and `power/`, or the runs have different names, the halves land apart: `rb phys instance` exits 2 on the synthesis directory, and `rb phys module` finds no modules in the power run's.

`phys-run` pairs them explicitly:

```yaml
runs:
  - name: demo_power_static
    synth: demo_synth_nangate45
    synth-path: ../../synth/demo/synth.yaml
    phys-run: demo_synth_nangate45
```

- The value names a run in the `synth.yaml` that `synth-path` points at. The model and manifest are published into that run's `artefacts/<run>/`; the log, reports and netlist copy stay in the power run's own directory. The synthesis directory need not exist yet.
- A `phys-run` that names no entry in `synth.yaml`, or resolves outside the project, is a configuration error.
- `phys-run` requires `netlist-source: synth`.
- One directory holds one power half. Two power runs with the same `phys-run`, such as a static and a dynamic analysis of one design, overwrite each other. Leave `phys-run` off runs whose breakdowns must stay apart.
- Removing or changing `phys-run` leaves the old directory's power half in place. Rerun the analysis or delete the directory.

`phys-run` does not force a merge. The halves merge only when the synthesis and the power run used the same netlist. Otherwise the run warns and publishes its half alone; rerun the synthesis and the power analysis over one netlist. A later synthesis likewise keeps the power rows only if its netlist is unchanged. A `pnr` source never merges. See [Read a model with only one half](phys.md#read-a-model-with-only-one-half).

## Inspect artefacts

Outputs land under `<power-dir>/artefacts/<run>/`, or `<power-dir>/artefacts/.runs/<tag>/<run>/` under [`--run-tag`](#read-a-tagged-pr-run):

| File | Purpose |
| --- | --- |
| `power.tcl`, `power.log` | Generated OpenROAD script and its output |
| `power.rpt` | Raw `report_power` report (worst corner on a multi-corner platform) |
| `power.<corner>.rpt` | Each corner's report, multi-corner platforms only |
| `power_netlist.v` | This run's copy of the upstream netlist, the file OpenROAD reads |
| `activity.mapped.saif` | The SAIF with [`activity.instance-map`](#map-renamed-instances) applied, the file OpenROAD reads; only with a map |
| `power_instances.rpt` | Raw `report_power -instances`, one line per leaf instance |
| `activity_annotation.rpt`, `activity_census.rpt` | How the trace's activity was used; SAIF and VCD runs only. See [Check how the trace was used](#check-how-the-trace-was-used) |
| `phys-model.json`, `phys-manifest.json` | Physical model and its manifest; query with `rb phys` ([Physical Metrics](phys.md)) |

With `phys-run` set, the model and manifest are written to the synthesis run's directory instead.

An FPGA run and a power run must not share a name within one suite. Both own `artefacts/<name>/power.rpt`, and the second to run overwrites the first.

## Troubleshooting

Read `power.log` for tool and input errors, then `power.rpt` for missing or malformed totals. A failed run deletes `power.rpt` and the netlist copy, so it never leaves an earlier run's numbers.

- **`N instance(s) have no Liberty power data and report 0 W`:** see [Read the unpowered-cell warning](#read-the-unpowered-cell-warning).
- **`N configured macro input(s) not on disk`:** the run stops. Fix the listed `lib-paths` or `lef-paths` on this entry or the upstream run.
- **`Total line of report_power output is NaN/inf`:** OpenSTA converted an activity against a zero clock period. Check that every clock the SDC's I/O delays reference has a finite period; `create_generated_clock` clocks are derived before the activity is read.
- **`N of the M pins the SAIF annotated do not take that activity`:** see [Check how the trace was used](#check-how-the-trace-was-used).
- **`the SAIF's clock rate exceeds the SDC rate report_power used`** or **`the SAIF switches slower than the SDC clock rate`:** see [Check the trace's clock rates](#check-the-traces-clock-rates).
- **`power.spef_rejected`:** the SPEF is unreadable or stale and the estimate was used. Rerun `rb pnr`, then the power run.
- **`phys-model.json has no per-instance breakdown`:** the per-instance report was missing or unreadable. Totals are still recorded and the run passes, but `rb phys instance` has nothing for it.
- **`phys-model.json was not written`:** publishing failed. Any model in the directory belongs to an earlier run.
- **Previous run's per-instance rows could not be withdrawn:** the run stops rather than leave stale rows over cleared reports. Fix the error the message names and rerun.
