---
description: Configure and run FPGA synthesis, placement, routing, reports, and optional bitstream generation with Vivado or openXC7.
---

# FPGA Implementation

Use `rb fpga` to see whether your design fits an FPGA and meets timing. The run synthesizes, places, and routes the design, then reports its resource use and timing. Add `--bitstream` when you need a file to program the device.

## Choose and install a backend

Each `fpga.yaml` run selects one backend:

| Tool | Supports | Required setup |
| --- | --- | --- |
| `vivado` (default) | All parts supported by the installed Vivado | Vivado executable and any required license |
| [`openxc7`](#set-up-openxc7) | Xilinx 7-series parts whose names start with `xc7` | Yosys, nextpnr-xilinx, chip database, and prjxray for bitstreams |

For Vivado, source the vendor settings, or set an absolute executable in `cfg-fpga-tools` in `root_config.yaml`:

```bash
source /opt/Xilinx/Vivado/<version>/settings64.sh
rb tool-check --explain vivado
```

Vivado generally belongs on local or licensed lab runners, not public CI.

## Configure `fpga.yaml`

Save this Vivado example as `fpga/demo/fpga.yaml`. It expects an RTL model named `fpga_counter` in `fpga/src/models.yaml` and an XDC constraints file at `fpga/demo/constraints/clocks.xdc`. Use an available part on your Vivado installation or reference a [shared platform](#share-parts-with-platforms).

```yaml
rtl-buddy-filetype: fpga_config

runs:
  - name: demo_fpga
    desc: Counter on a ZU7EV
    tool: vivado
    model: fpga_counter
    model_path: ../src/models.yaml
    part: xczu7ev-ffvc1156-2-e
    xdc: [constraints/clocks.xdc]
    reglvl: 1000
    require-timing-met: true
```

`model_path` and XDC paths are relative to `fpga.yaml`. The synthesis top is the model's root module (its `top:` in `models.yaml`, defaulting to the model name), and it names the bitstream `<top>.bit`. `part` and `platform` are mutually exclusive; naming both is an exit-2 configuration error. Expected-failure fields follow [Expected Failures](expected-failures.md).

`require-timing-met` defaults to false, so a completed route that misses timing passes while reporting `timing_met: false`, negative slack and failing paths. Set it to true to make timing closure a regression gate; the failing result still carries the timing metrics. A backend that reports no timing result is not failed by this option.

## Run one suite or a regression

From the project root, run the example:

```bash
rb fpga demo_fpga -c fpga/demo/fpga.yaml -l 1000
```

Look for `PASS` beside `demo_fpga` in the summary. The `WNS` column shows the worst setup slack. Read the description first if the run fails, then check `fpga/demo/artefacts/demo_fpga/vivado.log` if Vivado started. If Vivado is unavailable, run `rb tool-check --explain vivado`.

Use `rb fpga --list -c fpga/demo/fpga.yaml` to see the suite's runs. Add `--bitstream` to generate a programming file. By default the flow ends with reports and `bitstream: null`. Before programming hardware, check `NSTD-1` and `UCIO-1` in `drc.rpt`. [Known Issues](../known-issues.md#fpga-bitstream-generation-relaxes-two-io-drcs)

To run several suites, create a [regression manifest](../reference/yaml.md#fpga_regressionyaml) such as `ci/fpga_regression.yaml`:

```bash
rb fpga-regression -c ci/fpga_regression.yaml -l 1000
```

Runs above `-l/--reg-level` are SKIP. Machine-mode regression results include the originating suite. Selection and output options are in the [CLI reference](../reference/cli.md).

Both backends use the [filelist's include directories and macros](../reference/yaml.md#filelists). Run-level `defines:` override conflicting filelist values and log `fpga.filelist_defines_overridden`. With openXC7, whitespace or `;` in a macro value is a configuration error (exit 2).

## Set up openXC7

Install the [openXC7 toolchain](https://github.com/openXC7/toolchain-installer) and provide its data paths:

```yaml
runs:
  - name: counter_a35t
    tool: openxc7
    model: fpga_counter
    model_path: ../src/models.yaml
    part: xc7a35tcsg324-1
    xdc: [constraints/arty.xdc]
    tool_overrides:
      openxc7:
        chipdb: /opt/nextpnr-xilinx/xc7a35t.bin
        prjxray_db: /opt/prjxray/database
```

`CHIPDB` may instead point to a directory containing `<part>.bin`, and `PRJXRAY_DB_DIR` may supply the prjxray database, which only bitstream generation needs.

A non-7-series part with `tool: openxc7` is a configuration error. Missing tools or databases return SKIP with a `rb tool-check` hint. openXC7 reports utilization, per-clock Fmax, WNS, timing status and failing paths. It reports no power, DRC, methodology, TNS or hold metrics, so machine consumers must treat metrics as optional.

## Measure a block out of context

A block measured on its own, rather than inside a board design, often has more ports than the package has pins, and placement fails with `[Place 30-415] IO Placement failed due to overutilization`. Set `out-of-context: true` to synthesise it without I/O buffers and stop before placement:

```yaml
rtl-buddy-filetype: fpga_config

runs:
  - name: packet_filter_ooc
    desc: Packet filter, out of context
    model: packet_filter
    model_path: ../src/models.yaml
    part: xczu7ev-ffvc1156-2-e
    xdc: [constraints/filter_clocks.xdc]
    out-of-context: true
    defines: {FILTER_STAGES: 4}
```

Vivado runs `synth_design -mode out_of_context` and writes the usual report set from the synthesised design, so the result carries utilization and post-synthesis timing, and `design_state: synthesized` instead of `routed`. Timing uses estimated wiring and unplaced ports: compare it with other out-of-context results, not with a routed run. Constrain the clocks in the XDC as for a routed run. `require-timing-met` gates this post-synthesis timing.

Only Vivado has the mode. `out-of-context` with `tool: openxc7`, or a `--bitstream` request for an out-of-context run, is an exit-2 configuration error.

## Share parts with platforms

Use [`cfg-fpga-platforms`](../reference/yaml.md#fpga-tools-and-platforms) in `root_config.yaml` to share a part and board constraints. Set `platform:` on each run in `fpga.yaml`. The run's XDC files load after the platform's, so they can override board defaults. Each path resolves from the file that declares it.

## Read timing and quality results

Use machine mode to inspect the detailed result or read it from automation. Run from the project root:

```bash
rb --machine fpga demo_fpga -c fpga/demo/fpga.yaml -l 1000 > result.json
```

Every passing result carries `design_state`: `routed`, or `synthesized` for an out-of-context run. Vivado results can include LUT, FF, BRAM and DSP utilization; WNS, TNS and hold slack; timing status and failing paths; power; DRC counts; methodology warnings; and the bitstream path. openXC7 emits the smaller set described above.

Start with `wns_ns`, the worst slack in nanoseconds. Slack measures how much time a path has left to meet its constraint. A negative value identifies a timing miss.

To close timing:

1. Read `timing_met`, `wns_ns` and the worst `failing_paths`.
2. Compare `requirement_ns`, endpoints, logic depth and routing delay where available.
3. Change one constraint, RTL pipeline stage, placement choice or tool directive.
4. Rerun the same command and compare WNS.
5. Stop when timing closes or the change no longer helps.

Choose the change from the path evidence:

- An unrealistic requirement points to a wrong `create_clock`.
- A valid cross-domain or quasi-static path may need a false-path or multicycle exception. Confirm the functional relationship first; do not add exceptions just to silence a path.
- Logic-dominated delay suggests pipelining.
- Routing-dominated delay suggests congestion or placement work.

Methodology warnings are informational and do not change pass/fail.

## Read power results

Vivado runs `report_power` after routing and reports total, dynamic and static watts. These are vectorless estimates, suitable for comparing runs but not for signoff. Check the confidence and activity assumptions in `power.rpt` before treating them as absolute. openXC7 reports no power.

## Generate or audit CDC constraints

Generate CDC timing exceptions from an analyzed crossing set, or audit an existing XDC:

```bash
rb cdc <name> --emit-constraints --format xdc -o constraints/cdc.xdc
rb cdc <name> --check-xdc constraints/board.xdc
```

Add generated constraints to the run's `xdc` list. `--check-xdc` audits CDC exceptions only; Vivado still validates pins, placement and electrical rules.

Xilinx XPM CDC macros need an `rtl-buddy-cdc` that recognizes the XPM family. Register other known synchronizer primitives with the CDC tool's `--sync-primitive MODULE` extra argument. Use the XDC audit's recognition override only when the engine cannot model a legitimate custom macro.

## Find artefacts

Each run writes `<fpga.yaml directory>/artefacts/<run>/`.

- **Vivado**: `fpga.f`, `flow.tcl`, `vivado.log`, utilization, timing, power, DRC and methodology reports, and optionally `<top>.bit`.
- **openXC7**: `fpga.f`, `synth.ys`, `yosys.log`, `<top>.json`, `nextpnr.log`, `<top>.fasm`, and optionally prjxray stage logs and `<top>.bit`.

Both backends clear previous outputs, even `<top>.bit` on a run without `--bitstream`. Copy out anything you want to keep. A skip because the tool is missing leaves outputs intact. A configuration error clears them, including when the tool is missing. Each stage truncates its own log when it starts.

Do not give an FPGA run and a power run the same name within one suite. Both own `artefacts/<name>/power.rpt`, and the second to run overwrites the first. Names shared with a CDC analysis or a simulation test do not clear each other's outputs, but a directory is easier to read when one run owns it.

## Interpret pass, fail, and skip

A run passes when every backend stage exits zero, the logs contain no backend error records, required reports parse, and a requested bitstream exists. Otherwise it fails and names the failing stage or output.

A timing miss alone fails the run only with `require-timing-met: true`. Missing backend tools or data, licensing detected as unavailable during setup, and regression-level filtering return SKIP.

If a run fails:

1. Read the returned description.
2. Inspect `vivado.log` or the named openXC7 stage log.
3. Confirm executable and data paths with `rb tool-check`.
4. Fix configuration or tool errors before interpreting incomplete metrics.
