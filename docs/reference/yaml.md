---
description: Canonical field reference for rtl_buddy project, model, elaboration, test, regression, implementation, FPGA, formal, lint, CDC, XPLR, mutation, and specification YAML files.
---

# YAML Formats

Look up required keys, defaults, and path rules by filename. If you are setting up a flow for the first time, start with its guide for an example run.

| To configure | Start with |
| --- | --- |
| Shared defaults and tool paths | [`root_config.yaml`](#root_configyaml) |
| Design sources and top modules | [`models.yaml`](#modelsyaml) |
| Simulation tests and regression suites | [`tests.yaml`](#testsyaml) and [`regression.yaml`](#regressionyaml) |
| ASIC implementation and checks | [`synth.yaml`](#synthyaml), [`pnr.yaml`](#pnryaml), and [`signoff.yaml`](#signoffyaml) |

Unless stated otherwise:

- Relative paths resolve from the YAML file that contains them. See [Execution Context](../concepts/execution-context.md).
- `reglvl` lets a regression filter runs by level. It defaults to 0 and accepts an integer or a per-tool or per-builder map with a `default` fallback. The regression selects runs at or below the CLI regression level.
- Mark an expected failure with `xfail: true` or use `xfail_strict: true` to make an unexpected pass fail. To require a specific cause, set `xfail_match: "<regex>"`. RTL Buddy searches the recorded error line and result description. Setup errors, compile errors, timeouts, and lost dispatch jobs still fail because they prevent a verdict. For a test that intentionally exercises a compile failure, set `xfail_stage: compile` and use `xfail_match` to check the compiler's first error line. [Expected Failures](../concepts/expected-failures.md)
- Unknown references and invalid required combinations fail during configuration loading.
- A missing required key fails during configuration loading. The `load_failed` error names the file, the entry by its `name` (or index), and every required key it leaves out, for example `runs 'top': missing required key 'desc'`.
- A key written twice in one mapping fails during configuration loading, naming the file, the key and both line numbers. Plain YAML keeps only the last value. A key set after a `<<:` merge overrides the merged value and is not a duplicate.

## root_config.yaml

`root_config.yaml` lives at the project root. It selects the platform, simulator, shared tools, physical-design data, regression manifests, and dispatch defaults.

Required top-level keys are `rtl-buddy-filetype: project_root_config`, `cfg-platforms`, `cfg-rtl-builder`, `cfg-verible`, and `cfg-rtl-reg`.

```yaml
rtl-buddy-filetype: project_root_config

cfg-platforms:
  - os: osx
    unames: [Darwin]
    builder: verilator
    verible: verible-local

cfg-rtl-builder:
  - name: verilator
    builder: verilator
    builder-simv: obj_dir/simv
    sim-rand-seed: 31310
    sim-rand-seed-prefix: +verilator+seed+
    builder-opts:
      debug:
        compile-time: --binary -sv -o simv
        run-time: +verilator+rand+reset+2

cfg-verible:
  - name: verible-local
    path: /opt/homebrew/bin

cfg-rtl-reg:
  reg-cfg-path: regression.yaml
```

### Platforms and tool paths

| Field | Requirement | Meaning |
|---|---|---|
| `cfg-platforms[].os` | Required | Platform identifier |
| `cfg-platforms[].unames` | Required | `uname` values selecting this platform |
| `cfg-platforms[].builder` | Required | Entry in `cfg-rtl-builder` |
| `cfg-platforms[].verible` | Required | Entry in `cfg-verible` |
| `cfg-platforms[].surfer` | Optional | Entry in `cfg-surfer`; `surfer-default` is used when unset |

Every routed name is validated at load time for every platform entry. CLI selections such as `--builder` and `--surfer` override platform defaults. Per-flow `cfg-*-tools` blocks are selected by the flow YAML's `tool`; they cannot be routed from `cfg-platforms`.

Executable and tool path fields accept a string or an ordered candidate list. This covers `cfg-rtl-builder[].builder`, `cfg-verible[].path`, `cfg-surfer[].path`, `cfg-systemc.home`, and `tool` in `cfg-*-tools` entries.

- `~` and environment variables are expanded.
- Relative paths anchor to `root_config.yaml`.
- The first expanded candidate that exists wins. A bare final name is resolved through `PATH`.
- A candidate containing an unset variable is skipped. If every candidate contains one, rtl_buddy warns and keeps the literal value.

Project-local environment defaults belong in [`.rtl-buddy/.env`](../concepts/root-config.md#project-local-env-defaults-rtl-buddyenv).

### Simulator builders

| Field | Requirement | Meaning |
|---|---|---|
| `name` | Required | Builder identifier |
| `builder` | Required | Compiler executable or candidate list |
| `builder-simv` | Required | Simulation executable path relative to the build directory. An absolute path disables cross-test shared builds |
| `sim-rand-seed` | Required | Default random seed |
| `sim-rand-seed-prefix` | Required | Simulator argument prefix for the seed |
| `builder-opts.<mode>.compile-time` | Required per used mode | Compile arguments |
| `builder-opts.<mode>.run-time` | Required per used mode | Simulation arguments |
| `simulator-family` | Optional | `verilator`, `vcs`, `icarus`, or `xezim`; inferred from the executable when unset |
| `wave-format` | Optional | `fst-postproc` converts VCD to FST with `vcd2fst` before `rb wave`. A missing `vcd2fst` falls back to VCD |
| `extra-sim-timeout` | Optional, default 0 | Non-negative seconds added to each test timeout for this builder. CLI `--extra-sim-timeout` overrides it |
| `relocatable-paths` | Optional, default `false` | Verilator only. Names project files through a link to the project root in the compile directory, so checkouts at different paths generate the same C++. See [Share C++ objects across checkouts](../concepts/tests.md#share-c-objects-across-checkouts) |

`--builder-mode` selects a `builder-opts` key. A missing mode, or a missing compile or run stage, is fatal.

`compile-time` tokens get `~` and `$VAR` expansion, like filelist entries, plus `${RTL_BUDDY_PROJECT_ROOT}`, which rtl_buddy sets to the project root. An unset variable is left as written. The compile runs from the test's artefact directory, whose depth changes under `--run-tag`, so name a project file as `${RTL_BUDDY_PROJECT_ROOT}/design/waive.vlt` instead of by a relative path. See [Simulator support](../concepts/simulators.md).

### Verible, coverage, and Surfer

| Block | Fields and behavior |
|---|---|
| `cfg-verible` | `name`, `path`; optional `extra_args` keyed by `lint`, `format`, `syntax`, or `preprocessor` (default empty); optional `exclude` globs. Configured args precede CLI args. For the active platform, an invalid configured directory warns and falls back to `PATH` when possible |
| `cfg-coverage` | `name` is the simulator family (`verilator` or `xezim`). `use-lcov: true` enables LCOV info and HTML. `merge-timeout` is the seconds the raw merge may run before it is stopped and reported as failed; unset, the default, is no limit, since a merge of a few hundred databases can take minutes |
| `cfg-coverview` | `name`, `generate-tables`, and inline Coverview `config` |
| `cfg-surfer` | `name`, `path`; optional `wcp-port` (0 asks the OS), `editor-cmd` with `%f`/`%l`, `editor-terminal` (`tmux`, `iterm2`, `terminal`, or empty), `editor-sock`, and `ctrl-sock` |

See [Coverage](../concepts/coverage.md), [Waveforms](../concepts/wave.md), and the [CLI reference](cli.md) for lint commands.

### Synthesis and physical-design tools

```yaml
cfg-synth-tools:
  - name: yosys
    tool: yosys
    opts:
      synth-args: ""
      abc-args: ""
      abc-script: ""
      frontend: verilog
      plugin-path: ""
      single-unit: false
      best-effort-hierarchy: false
      static-functions: error
      conflicting-drivers: error
      unresolved-interfaces: warn
      clock-gating-min-flops: 0
      clock-gating-max-flops: 0
      abc-persistent: true

cfg-pdks:
  - name: sky130hd
    site: unithd
    corners:
      tt: pdk/sky130hd/lib/tt.lib
    tech-lef: pdk/sky130hd/tech.lef
    macro-lef: pdk/sky130hd/macros.lef
    cell-gds:
      - pdk/sky130hd/gds/sky130_fd_sc_hd.gds
      - pdk/sky130hd/gds/sky130_fd_sc_hd_fill.gds
    klayout-tech: pdk/sky130hd/sky130hd.lyt
    pin-layers: {horizontal: met3, vertical: met2}
    placement: {density: 0.55, padding: 2, macro-channel: [80, 80]}
    dont-use-cells: ["*_lp__*", "sky130_fd_sc_hd__probe*"]
    pdn-config: pdk/sky130hd/pdn.tcl
    rcx-rules: pdk/sky130hd/rcx_patterns.rules

cfg-synth-platforms:
  - name: sky130hd_tt
    pdk: sky130hd
    corner: tt

cfg-pnr-platforms:
  - name: sky130hd_tt
    pdk: sky130hd
    corner: tt
    cts-buffer: [sky130_fd_sc_hd__clkbuf_4, sky130_fd_sc_hd__clkbuf_8]
    cts-sink-clustering: false
    routing-layers: {signal: met1-met5, clock: met3-met5}
    placement: {density: 0.6}
    dont-use-cells: ["sky130_fd_sc_hd__lpflow_*"]   # added to the PDK's list
```

| Block | Fields and behavior |
|---|---|
| `cfg-synth-tools` | `name`, `tool`, and `opts`. Yosys options are `synth-args`, `abc-args`, `abc-script`, `frontend`, `plugin-path`, `single-unit`, `best-effort-hierarchy`, `static-functions`, `conflicting-drivers`, `unresolved-interfaces`, `clock-gating-min-flops`, `clock-gating-max-flops`, and `abc-persistent`. OpenROAD also accepts `strategy` |
| `cfg-pdks` | `name`, `site`, `corners`; optional `tech-lef`, `macro-lef`, `cell-gds`, `klayout-tech`, `klayout-props`, `tie-hi`, `tie-lo`, `fill-cells`, `pin-layers.horizontal` / `pin-layers.vertical` (both required by `rb pnr` unless the run has a pad ring: `place_pins` has no default layers), `placement.*`, `dont-use-cells`, `match-cell-footprint`, `pdn-config`, `rcx-rules`, `tracks-tcl`, `layer-rc-tcl`, `tapcell-tcl`, `platform-tcl`, `klayout-layer-map`, `pad-ring.*`, `seal-ring.*`, `metal-fill.*`, and `signoff-tools` and `sim-models` (see [PDK sign-off and simulation models](#pdk-sign-off-and-simulation-models)). `corners` maps a corner name to its standard-cell Liberty: one path, or a list for cells split across files. `macro-lef` and `cell-gds` each take one path or a list, read in order. Each path resolves on its own from `root_config.yaml` |
| `cfg-synth-platforms` | `name`, `pdk`; optional `corner` (the first declared corner by default), `dont-use-cells`, `abc-driving-cell` (the Liberty cell ABC assumes drives every primary input), `abc-output-load` (femtofarads on every primary output) `clock-gating-cell` (`'<cell> <enable>:<clock>:<gated clock>'`, the ICG `clockgate` uses instead of choosing one from the Liberty) and `latch-map` (a Yosys techmap file for the library's latches, relative to `root_config.yaml`, run before `dfflibmap` on mapped runs). The two `abc-*` keys are written to `abc.constr` and passed as `abc -constr` on mapped runs; see [Synthesis](../concepts/synthesis.md#give-abc-a-driving-cell-and-output-load), [clock gating](../concepts/synthesis.md#gate-enable-flops-with-clock-gating-cells) and [latch maps](../concepts/synthesis.md#map-latches-with-the-platforms-latch-map) |
| `cfg-pnr-platforms` | `name`, `pdk`; optional `corner` or `corners` (a list, first is primary, excludes `corner`), `routing-layers.signal` / `.clock`, `placement.*`, `dont-use-cells`, and the P&R keys below. See [Place-and-Route](../concepts/pnr.md#configure-the-physical-platform) |
| `cfg-synth-efforts` | Named `yosys.synth-args`, `yosys.abc-args`, `yosys.abc-script`, `yosys.clock-gating-min-flops`, `yosys.clock-gating-max-flops`, `openroad.run`, `openroad.pre-sta-tcl`, and `openroad.repair` settings. `openroad.repair` (default `false`) runs `repair_design` (`-pre_placement` when no instance is placed) and `repair_timing -setup` before the synthesis STA reports. The built-in default is `standard`. Precedence is per-run override, then effort, then tool config |
| `cfg-pnr-tools` | `name`, `tool` |
| `cfg-power-tools` | `name`, `tool` |

An unknown key in a `cfg-pdks` or `cfg-pnr-platforms` entry, including its `pin-layers`, `routing-layers`, `placement`, `pad-ring`, `seal-ring`, `metal-fill`, `signoff-tools` and `sim-models` blocks, is a config error that names the key, the entry and the valid keys. It stops every command that loads `root_config.yaml`. A `corners` mapping takes any corner name.

`placement.*` stands for every `placement.` key in the table below.

P&R keys, all optional. A key set at more than one level takes its value from the most specific: the PDK, then the platform, then the `pnr.yaml` run. `placement.*` and `routing-layers.*` go field by field. A path resolves from the file that sets it. When to use each is in [Tune placement, clock tree and repair](../concepts/pnr.md#tune-placement-clock-tree-and-repair).

| Key | Where | Behavior |
|---|---|---|
| `placement.density` | PDK, platform | Global-placement target density, above 0 and at most 1, and RTL-MP's `-target_util`, as ORFS. Default `0.7` |
| `placement.padding` | PDK, platform | Cell padding in sites on each side. Default `0`, as `global_placement` and ORFS |
| `placement.macro-channel` | PDK, platform | RTL-MP's minimum channel in µm between macros and from the core edge: one number for both, or `[width, height]`. Passed as `rtl_macro_placer -min_channel_size`, as ORFS passes its platform's `RTLMP_MIN_CHANNEL_SIZE` (sky130hd `[80, 80]`, Nangate45 `[44.8, 30.24]`, ASAP7 `[20, 20]`). Unset passes none, so RTL-MP keeps its own channels. `macro-channel: null` on a platform or run clears a channel the PDK or platform sets. Needs OpenROAD 26Q4 or newer |
| `placement.macro-pin-aware-channels` | PDK, platform | `true` (default) adds `-pin_aware_channels`, which trims each channel to the macro pins along it, as ORFS. `false` leaves it out. RTL-MP takes the flag only with a channel, so without one it is not passed |
| `placement.macro-cell-halo` | PDK, platform | Standard-cell keep-out in µm around each macro: a hard placement blockage that leaves the rows whole. Default `0`, no blockage |
| `placement.tie-separation` | PDK, platform | Distance in µm between each constant-driven load and its own tie cell. Default `0` |
| `placement.reference-hpwl` | PDK, platform | Positive number passed as `global_placement -reference_hpwl`. Unset keeps the placer's own |
| `placement.routability-driven` | PDK, platform | `true` adds `-routability_driven`. Default `false` |
| `placement.routability-use-grt` | PDK, platform | `true` adds `-routability_use_grt`. Needs `routability-driven: true` after overrides. Default `false` |
| `placement.timing-driven` | PDK, platform | `true` adds `-timing_driven`; on OpenROAD 26Q4 it also buffers and resizes during placement. Default `false` |
| `placement.rotated-macro-footprint` | PDK, platform | `block` (default), `diamond-legalizer` or `none`. See [Known Issues](../known-issues.md#openroads-legalizer-blocks-a-rotated-macros-unrotated-footprint) |
| `placement.legalizer` | PDK, platform | The engine `detailed_placement` legalizes with: `negotiation`, OpenROAD's default, or `diamond`, passed as `-use_diamond_legalizer`. One value sets every stage; a mapping from `place`, `cts`, `global_route` or `post_route_repair` to one sets those stages. It applies to every `detailed_placement` of `rb pnr` in the stage, `placement.macro-pin-limits` included. Unset, and a stage a mapping leaves out, pass no option. A level's value replaces the one below whole. Needs OpenROAD 26Q4 or newer. See [Choose the legalizer per stage](../concepts/pnr.md#choose-the-legalizer-per-stage) |
| `placement.improve-placement` | PDK, platform | `true` (default) runs `improve_placement` after the placement stage's legalization, as ORFS does unless `ENABLE_DPO` is 0. `false` leaves it out |
| `placement.optimize-mirroring` | PDK, platform | `true` (default) runs `optimize_mirroring` after the placement stage's legalization, as ORFS does. `false` leaves it out |
| `placement.macro-pin-limits` | PDK, platform | Mapping; unset (default) turns the step off. `buffers` (required): buffer cell names, weakest first. `margin`: fraction of a pin's max-slew limit kept in hand, from 0 up to but not including 1, default `0.05`. `capacitance-margin`: the same for max-capacitance, default `margin`. A block replaces a lower level's whole. See [Tune placement, clock tree and repair](../concepts/pnr.md#tune-placement-clock-tree-and-repair) |
| `placement.repair-design` | PDK, platform | The place stage's `repair_design` options: `slew-margin`, `cap-margin` (percent, 0 to 100) and `max-wire-length` (µm, positive), as `global-route-repair.repair-design` takes them. Each key is passed only when set, so unset runs `repair_design` with OpenROAD's defaults, as ORFS does. Merges field by field; `null` for a key or the block clears the levels below. See [Tune placement, clock tree and repair](../concepts/pnr.md#tune-placement-clock-tree-and-repair) |
| `dont-use-cells` | PDK, synth and P&R platforms | Cell names or globs (`*`, `?`), one per entry. Empty by default |
| `match-cell-footprint` | PDK, platform | `true` adds `-match_cell_footprint` to every `repair_design` and `repair_timing` of `rb pnr`, so resizing keeps each cell's footprint, as ORFS does for a platform that sets `MATCH_CELL_FOOTPRINT` (sky130hd, ihp-sg13g2). The platform's value replaces the PDK's. Default `false` |
| `pdn-config` | PDK | Tcl that declares the power grid; the flow calls `pdngen`. Unset means no grid |
| `rcx-rules` | PDK | OpenRCX rules. Enables extraction, `<top>.routed.spef` and `post-route-repair` |
| `layer-rc-tcl` | PDK | `set_layer_rc` / `set_wire_rc` script, sourced after `read_sdc` by `rb pnr`, a `netlist-source: pnr` power run and a synthesis effort with `openroad.repair`. Unset warns `pnr.no_wire_rc`, unless the run's `session` hooks set wire RC in every corner |
| `platform-tcl` | PDK | Sourced before the Liberty reads of `rb pnr` and `rb power` |
| `tracks-tcl` | PDK | `make_tracks` script, replacing the bare `make_tracks` |
| `tapcell-tcl` | PDK, platform, run | Tap and endcap insertion, after macro placement. Unset runs `cut_rows`, which cuts the rows 2 µm around each placed macro, as ORFS does |
| `klayout-layer-map` | PDK | LEF/DEF layer map file for stream-out, passed to KLayout's DEF reader. Unset uses the map the `klayout-tech` file names; without one, KLayout numbers the layers itself. See [Stream out GDS and PNG](../concepts/pnr.md#stream-out-gds-and-png) |
| `pad-ring.io-site`, `pad-ring.corner-site`, `pad-ring.corner` | PDK | Required in a `pad-ring` block: the pads' site, the corner site and the corner cell. These names and those in `fake-sites`, `fill-cells` and `bond-terminals` have no whitespace, braces, quotes, `$`, `;` or backslashes. See [Place a pad ring](../concepts/pnr.md#place-a-pad-ring) |
| `pad-ring.fake-sites` | PDK | Map of site name to `[width, height]` in µm, created with `make_fake_io_site` after the technology LEF, for sites the pad LEFs name and it lacks |
| `pad-ring.fill-cells` | PDK | Pad fill cells, in the order `place_io_fill` tries them. Default none |
| `pad-ring.bond-terminals` | PDK | `'<master>/<pin>'` entries, one per pad master: the pin that becomes the terminal of its net's top-level port. Default none |
| `pad-ring.edge-spacing` | PDK | µm from the die edge to the pads' outer edge, at least 0. Default `0` |
| `pad-ring.spacing-step` | PDK | Positive µm the gaps between pads are rounded down to. Default the IO site width |
| `seal-ring.script`, `metal-fill.script` | PDK | KLayout script that a run with `seal-ring: true` or `metal-fill: true` runs on the streamed GDS as `klayout -b -r <script>`, with `-rd` variables `input`, `output`, `die_width` and `die_height`. Required in its block |
| `seal-ring.defines`, `metal-fill.defines` | PDK | Map of script variable to a string, number or boolean (`true` / `false`), passed as more `-rd` variables. It cannot set the four rb sets |
| `routing-layers.signal`, `routing-layers.clock` | platform, run | Layer ranges for `set_routing_layers -signal` / `-clock`. Each is passed only when set; with neither, the router keeps the technology's routing layers, as without `set_routing_layers` |
| `cts-buffer` | platform, run | One cell or a list, passed as `-buf_list`; CTS picks the root buffer from it unless `cts-root-buffer` is set. Unset passes no `-buf_list`, and CTS picks its buffers from the libraries |
| `cts-root-buffer` | platform, run | One cell, passed as `-root_buf`; `cts-buffer` is then the branch list alone. Not checked against `cts-dont-use-cells` or `dont-use-cells` before the run; a `dont-use-cells` match that CTS places fails the routed-design check. Unset passes no `-root_buf`, and CTS picks the root from the buffer list |
| `cts-clock-nets` | run | One net or a list: `clock_tree_synthesis -clk_nets`, building trees for those clock nets only. Unset lets CTS find every clock |
| `cts-root-taps` | run | One `<instance>/<pin>` or a list: clock-net input pins CTS leaves on the root net instead of putting behind a buffer. The instance part is named as `floorplan.macros` names instances; the pin part is a name or glob, its brackets literal. Each pin is taken off its net just before `clock_tree_synthesis` and put back on the net of that name after `repair_clock_nets`, before the `after-cts` hooks. A pattern that matches no pin, or a pin that is not an input on a clock net, fails the CTS stage. See [Forward a clock with a root tap](../concepts/pnr.md#forward-a-clock-with-a-root-tap) |
| `cts-latency-balancing` | platform, run | `false` adds `-no_insertion_delay`: CTS does not pad shallow branches of a clock net with delay buffers to match its deepest. Default `true` |
| `cts-repair-clock-nets` | platform, run | `true` runs `repair_clock_nets` right after CTS and the `before-repair-clock-nets` hooks, before the `after-cts` hooks. A mapping `{max-wire-length: <µm>}`, a positive number, runs it with `-max_wire_length`. A run's value replaces the platform's whole. Default `false` |
| `cts-dont-use-cells` | platform, run | Cell names or globs, one per entry, excluded for CTS and `repair_clock_nets` only: `set_dont_use` just before `clock_tree_synthesis`, then, before the `after-cts` hooks, `unset_dont_use` on the matching cells that were not dont-use before it. Cells that Liberty `dont_use`, `dont-use-cells` or an earlier hook excluded stay excluded. The routed-design check does not read it. A run's list replaces the platform's; `[]` clears it. Empty by default |
| `cts-sink-clustering` | platform, run | `true` passes `-sink_clustering_enable` to CTS; `false` passes no clustering option. A mapping takes `enable` (default `true`), `size` (a positive integer, `-sink_clustering_size`) and `max-diameter` (a positive number of µm, `-sink_clustering_max_diameter`); with `enable` true it adds `-sink_clustering_enable` and the sizes given, and CTS picks those left out. A run's value replaces the platform's whole, sizes included. Default `true` |
| `cts-obstruction-aware` | platform, run | `false` adds `-no_obstruction_aware`, so CTS does not steer its buffers around macro blockages. Unset (default) leaves OpenROAD's behavior: obstruction-aware on every build whose `clock_tree_synthesis` takes `-no_obstruction_aware` (builds since 20 January 2025, so 25Q2 and newer), off before that. `true` adds no flag on such a build and `-obstruction_aware` on an older one. rb asks OpenROAD at setup, and `false` on a build without `-no_obstruction_aware` fails setup naming the key and the version |
| `cts-apply-ndr` | platform | `none`, `root_only`, `half` or `full`. Unset keeps OpenROAD's `half` |
| `port-buffer` | platform, run | Cell `buffer_ports` inserts. Unset lets OpenROAD choose |
| `floorplan-setup-repair` | platform, run | `true` (default) ends the floorplan with ORFS's setup repair before placement, `repair_timing -setup -sequence "unbuffer,sizeup,swap,vt_swap" -skip_last_gasp`: buffer removal and sizing only. `false` leaves it out. Needs wire RC; see [Set wire RC](../concepts/pnr.md#set-wire-rc) |
| `cts-repair-clock-inverters` | platform, run | `true` (default) runs `repair_clock_inverters` before CTS, after the `before-cts` hooks, as ORFS does: each inverter in the clock tree is cloned next to its register loads, so CTS does not buffer an inverted clock. `false` leaves it out |
| `post-cts-setup-repair` | platform, run | `true` (default) runs `repair_timing -setup` after CTS, before the hold repair, as ORFS repairs both; `false` repairs hold only. Setup repair needs wire RC: with none, OpenROAD stops with `RSZ-0089`. See [Set wire RC](../concepts/pnr.md#set-wire-rc) |
| `post-cts-repair` | platform, run | Margins of the post-CTS repair: `setup-margin` and `hold-margin`, in ns, at least 0. `setup-margin` goes to `repair_timing -setup`; `hold-margin` and a set `setup-margin` go to `repair_timing -hold`. Unset or 0 passes none. With `post-cts-setup-repair: false`, a `setup-margin` still goes to the hold repair. `max-buffer-percent` (0 to 100) goes to `repair_timing -hold` as `-max_buffer_percent`; unset leaves OpenROAD's default. A run overrides it field by field; `null` clears the margins. See [Repair timing after CTS](../concepts/pnr.md#repair-timing-after-cts) |
| `setup-repair-calls` | platform, run | Positive integer, default `3`: the most `repair_timing -setup` calls each post-CTS, global-route and post-route setup repair makes. `1` makes one call, as ORFS does. See [Repeat setup repair until the margin is met](../concepts/pnr-timing.md#repeat-setup-repair-until-the-margin-is-met) |
| `global-route-hold-repair` | platform, run | `true` is `global-route-repair: {hold-margin: 0}`; not with `global-route-repair` at the same level. On a run, `false` drops the hold repair from the platform's block, or from the default block when nothing writes one, and turns the block off when nothing is left. Default `false` |
| `global-route-repair` | platform, run | Repair after global route; on by default. See below |
| `global-route-antenna-repair` | platform, run | `true` (default) runs `repair_antennas -iterations 5` after the global-route repair and the `after-global-route-repair` hooks, then `check_antennas` into `grt_antennas.rpt`, as ORFS does. It inserts diodes and legalizes them. `false` leaves it out |
| `detailed-route-antenna-repair` | platform, run | `true` (default) repairs antennas after detailed route as ORFS does: while violations remain, `repair_antennas` and a detailed route, at most five more detailed routes, then `check_antennas` into `drt_antennas.rpt`. Each `post-route-repair` round does the same after its detailed route, and `drt_antennas.rpt` is the kept round's. `route.drc.rpt` is the last detailed route's. `false` leaves it out |
| `post-route-repair` | platform, run | Repair rounds after detailed route. See below |
| `signoff` | platform, run | Signoff corners and the gates that fail a routed run. See below |
| `routing-layer-adjustment` | platform, run | 0 to 1: signal-layer capacity withheld from the global router, over `routing-layers.signal`, or every layer when that is unset. Unset keeps the router's default |
| `global-route` | platform, run | `global_route` options. See below |
| `max-fanout` | platform | Positive integer; `set_max_fanout` after each `read_sdc` in `rb pnr` and `rb power` |
| `keep-sizing-vt` | platform, run | `true` runs `set_opt_config -keep_sizing_vt true` after `set_dont_use` in every OpenROAD session of the run: resizing keeps each cell's threshold-voltage flavour. Default `false` |

`global-route-repair` and `post-route-repair` take:

| Key | Behavior |
|---|---|
| `repair-design` | `repair_design` with `slew-margin`, `cap-margin` (percent) and `max-wire-length` (µm); `{}` uses OpenROAD's defaults |
| `repair-design.wire-rc` | `post-route-repair` only. Signal wire RC for each round's repairs, `repair_design` and `repair_timing`: `{resistance: <kohm/um>, capacitance: <fF/um>}` or `{layer: <name>}`. The session's RC is restored after the round's last repair; changed nets keep this estimate until they are estimated again. Needs OpenSTA scenes (OpenROAD 26Q2 or newer). Unset uses the session's |
| `timing-wire-rc` | `post-route-repair` only. Signal wire RC for each round's `repair_timing` calls and `after-timing-repair` hooks, in either form `repair-design.wire-rc` takes; `repair_design` keeps `repair-design.wire-rc`, else the session's. Needs a margin and OpenSTA scenes (OpenROAD 26Q2 or newer). Unset leaves the timing repairs at `repair-design.wire-rc`, else the session's |
| `repair-design.after-timing` | `post-route-repair` only. `true` runs `repair_design` again after timing repair in each round; needs a margin. Default `false` |
| `setup-margin`, `hold-margin` | `repair_timing -setup` / `-hold` with that margin in ns, at least 0. An `eco` round of `post-route-repair` calls its hold repair up to 3 times, again only while the call before added instances and left endpoints under the margin; see [Post-route repair rounds](../concepts/pnr-timing.md#post-route-repair-rounds) |
| `max-buffer-percent` | `repair_timing -hold -max_buffer_percent`: the hold repair's buffer budget as a percentage of the design's instances, 0 to 100. Unset leaves OpenROAD's default |
| `reroute` | `incremental` (default) or `full` for `global-route-repair`; `eco` (default) or `full` for `post-route-repair` |
| `rounds` | `post-route-repair` only. Positive, default 1; above 1 needs a margin |
| `margin-step` | `post-route-repair` only. ns added to the margins each round after the first. Default 0 |
| `electrical-repair` | `post-route-repair` only. `{slew-margin, cap-margin}` (percent): one more round runs `repair_design`, then setup and hold repair at the block's margins, when the best round has max-slew or max-capacitance violators, and lists those it leaves that are within limits on the placement estimate. Unset runs none |

When neither the platform nor the run sets `global-route-repair` or `global-route-hold-repair`, the repair after global route is `{repair-design: {}, setup-margin: 0, hold-margin: 0}`: `repair_design`, then setup and hold repair with no margin, as ORFS repairs after global route. A block that is written runs only what it sets, and `global-route-repair: null` runs no repair after global route. `post-route-repair` is off unless set. The block a run ends up with must set at least one of `repair-design`, `setup-margin` and `hold-margin`. A run's block overrides the platform's field by field; `null` turns a field or the block off. See [Repair timing after routing](../concepts/pnr.md#repair-timing-after-routing).

`signoff` takes:

| Key | Behavior |
|---|---|
| `setup-corners`, `hold-corners` | Non-empty lists of the platform's corners at which setup and hold are signed off. Default every corner. A corner the platform does not analyse is a config error naming it |
| `fail-on` | List of `timing`, `drc` and `electrical`. `timing` fails a routed run whose setup WNS over `setup-corners` or hold WNS over `hold-corners` is negative (`-0.00` is) or not reported, or whose setup is unconstrained at every one of its corners; `drc` one whose detailed route has violations or wrote no DRC report; `electrical` one with a max-slew, max-capacitance or max-fanout violator or a count not reported, and is `fail-on-electrical`. Default none |

A run's block overrides the platform's field by field; `null` sets a key to its default or turns the block off. On a multi-corner platform the post-route repair rounds judge setup at `setup-corners` and hold at `hold-corners` only. See [Gate signoff](../concepts/pnr.md#gate-signoff).

`global-route` takes the keys below; a run's block overrides the platform's field by field, and an unset key keeps OpenROAD's default. A full global route is the flow's first, a `reroute: full` global-route repair's and a `reroute: full` post-route round's. See [Tune global routing](../concepts/pnr.md#tune-global-routing).

| Key | Behavior |
|---|---|
| `congestion-iterations` | Positive integer: `-congestion_iterations` of every full global route. Default `30`, as ORFS |
| `congestion-report-iter-step` | Non-negative integer: `-congestion_report_iter_step` of every full global route. An overflowing route writes `congestion-<i>.rpt` beside `congestion.rpt` every that many iterations |
| `grid-origin` | `[x, y]` in DBU: `-grid_origin` of every `global_route` call, incremental ones included. Before each detailed route the flow writes and reads back the guides, which rebuilds the GCell grid at the origin; in the main flow it does so at the start of the `detailed_route` stage, after the `global_route` checkpoint. `[0, 0]` is set too: it adds the option and the round trip |
| `layer-adjustment` | Map of routing layer to 0–1: `set_global_routing_layer_adjustment <layer>` after the all-layers `routing-layer-adjustment` |
| `critical-nets-percentage` | 0 to 100: `-critical_nets_percentage` of every full global route |
| `resistance-aware` | `true` adds `-resistance_aware` to every full global route |
| `allow-congestion` | `true` adds `-allow_congestion` to every `global_route` call. Diagnosis only: the run is never reported as a clean pass, and cannot be `harden: true` |

On a run, `null` is the same as leaving the key out: the platform's value stands, so a run cannot clear a platform's `grid-origin` or `critical-nets-percentage`. A run's `layer-adjustment` replaces the platform's whole map.

`dont-use-cells` scope: the PDK's list applies to synthesis and P&R, a synth or P&R platform's list is added to it for that flow only, and P&R fails a run whose routed design still uses an excluded cell.

For synthesis, `frontend: verilog` is the default. `frontend: slang` requires `plugin-path` or `RTL_BUDDY_SLANG_PLUGIN`; relative plugin paths resolve from the project root. `single-unit` and `best-effort-hierarchy` are slang-only booleans. `best-effort-hierarchy: true` asks yosys-slang to keep module instances as hierarchy instead of inlining them, which a design that relies on `(* keep_hierarchy *)` for mapping needs. See [Synthesis](../concepts/synthesis.md#systemverilog-frontend).

`abc-args` is the argument string of the `abc` command an unmapped `tool: yosys` run adds after `synth`; empty adds none. `abc-script` is the ABC script of a Liberty-mapped run's `abc -liberty` command, on both backends; `default` and `delay` name the built-in presets. Empty selects `delay`, which also omits `&dch -f`, when the run's `synth-args` pass `-extra-map +/choices/<map>`, and otherwise `default`, which omits `dc2` and `&fraig -x`. A script is one line of `;`-separated ABC commands without double quotes, and `{D}` in it takes the SDC delay target. A mapped run ignores `abc-args` and warns. See [Synthesis](../concepts/synthesis.md#choose-the-mapped-run-abc-script).

`clock-gating-min-flops` (default `0`, off) makes a Liberty-mapped run insert integrated clock-gating cells with Yosys `clockgate` after `synth` and `chformal -remove`, before `dfflibmap`, for each set of at least that many rising-edge flops sharing a clock and enable, and the reset of a flop whose synchronous reset has priority over its enable. An unmapped run warns `synth.clock_gating_ignored` and gates nothing. `clock-gating-max-flops` (default `0`, no limit) splits each set above that many flops across copies of its ICG; it must not be below `clock-gating-min-flops`. See [Synthesis](../concepts/synthesis.md#gate-enable-flops-with-clock-gating-cells).

`abc-persistent` (default `true`) lets Yosys reuse one `yosys-abc` process for every ABC call. `false` runs each call as its own `yosys-abc` process, through a link `yosys-tmp/abc-batch` to the same binary, on both backends; the mapping is unchanged. A run without `yosys-abc` next to its Yosys or on `PATH` is fatal. The setting joins the options fingerprint only when `false`. See [Synthesis](../concepts/synthesis.md#run-abc-in-batch-mode).

In `synth.yaml` overrides, use snake-case keys such as `plugin_path` and `single_unit`. Unknown keys warn and are ignored; a non-mapping override or a wrongly typed value, such as a quoted `single_unit` or `abc_persistent`, is fatal. The elaboration override key is `yosys` for both Yosys and OpenROAD runs. An OpenROAD run's Yosys stage also reads `tool_overrides.openroad`, with `yosys` winning per key, and takes its tool options from the `yosys` entry of `cfg-synth-tools`, or from the `openroad` entry when there is no `yosys` entry. `strategy` is read only from `openroad`. Keys that no stage reads warn. See [Synthesis](../concepts/synthesis.md#systemverilog-frontend).

`static-functions`, `conflicting-drivers`, and `unresolved-interfaces` are correctness gates on the Yosys elaboration stage, which the `yosys` and `openroad` backends both use. Omit an option to take its default. An unrecognized value is fatal.

| Option | Values | Default | Behavior |
|---|---|---|---|
| `static-functions` | `error`, `warn`, `allow` | `error` with `frontend: slang`, `warn` with `frontend: verilog` | Before Yosys starts, scans the filelist sources and the headers they `` `include `` for `function` or `task` declarations with no explicit `automatic` lifetime. `error` fails the run and names each `file:line: function <name>`. `warn` logs one warning per finding and records `static_function_findings` in the result envelope and machine output. `allow` skips the scan |
| `conflicting-drivers` | `error`, `allow` | `error` | After Yosys exits, fails the run if its log contains `multiple conflicting drivers` warnings, reporting the count and the log path. Warnings whose drivers are all tristate buffers and module ports are a working bus and are not counted |
| `unresolved-interfaces` | `error`, `warn`, `allow` | `warn` | After Yosys exits, reports each ``Could not find interface instance for `<inst>' in `<module>'`` warning, de-duplicated across `hierarchy` passes. `read_verilog` cannot bind an interface instance to a child's interface port, which leaves signals such as `clk` or `rst_n` undriven. `warn` logs one `synth.unresolved_interface` per instance and records `unresolved_interfaces` in the result envelope and machine output. `error` fails the run and drops the netlist. `allow` skips the scan. `frontend: slang` binds the instance and never warns |

The `static-functions` scan follows the same macro and include rules Yosys does. See [Synthesis](../concepts/synthesis.md#gate-static-lifetime-subroutines).

- `` `include `` resolves against the including file's directory, then the filelist's `+incdir+` entries.
- `` `ifdef ``, `` `ifndef ``, `` `elsif ``, `` `else ``, and `` `endif `` are evaluated against the macros Yosys is given: the filelist's `+define+` entries, then the run's `defines:` (which win on conflict), plus the frontend's predefined macros. Those are `SYNTHESIS` and `YOSYS` for `read_verilog`, and `SYNTHESIS` plus slang's built-ins for `read_slang`.
- A bare `+define+X` takes the frontend's meaning of a valueless macro: empty under `read_verilog`, `1` under slang.
- A run whose `defines:` override a filelist entry logs one `synth.filelist_defines_overridden` warning naming both values.
- The macro table is reset per source by default and shared across sources when `single-unit` makes slang read them as one compilation unit.
- `` `undefineall `` follows the frontend: slang re-applies the command-line macros, `read_verilog` does not.

### PDK sign-off and simulation models

A `cfg-pdks` entry's `signoff-tools:` block configures the checks `rb signoff` runs, and its `sim-models:` block the cell models a gate-level model compiles with. Paths resolve from `root_config.yaml`.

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
      magic:
        rcfile: /opt/pdks/mypdk/libs.tech/magic/mypdk.magicrc
        flatglob: ["*_CDNS_*"]
      lvs:
        setup: /opt/pdks/mypdk/libs.tech/netgen/mypdk_setup.tcl
        spice: [/opt/pdks/mypdk/libs.ref/cells/spice/cells.spice]
    sim-models:
      files: [/opt/pdks/mypdk/libs.ref/cells/verilog/primitives.v, /opt/pdks/mypdk/libs.ref/cells/verilog/cells.v]
      defines: {FUNCTIONAL: null}
      power-defines: {USE_POWER_PINS: null}
```

| Key | Behavior |
|---|---|
| `signoff-tools.env` | Environment variables set for every sign-off tool and external check |
| `signoff-tools.klayout.<deck>` | One KLayout rule deck, run as the check `klayout-<deck>`. `<deck>` is letters, digits, `_`, `.` and `-` |
| `signoff-tools.klayout.<deck>.runset` | Required. The deck, run as `klayout -b -zz -r <runset> -rd input=<gds> -rd topcell=<top> -rd report=<lyrdb>` |
| `signoff-tools.klayout.<deck>.defines` | Further `-rd name=value` pairs. A `null` value passes `-rd name` alone. Values are strings, numbers or booleans |
| `signoff-tools.klayout.<deck>.cpus-define` | The define that receives the check's CPU count |
| `signoff-tools.magic.rcfile` | Required for `magic-drc` and `lvs`. Magic's rc file, passed with `-rcfile` |
| `signoff-tools.magic.tech` | Tech file passed with `-T`. Unset leaves the rc file to load it |
| `signoff-tools.magic.drc-style` | DRC style for `magic-drc`. Default `drc(full)` |
| `signoff-tools.magic.flatglob` | `gds flatglob` patterns applied before `magic-drc` reads the GDS |
| `signoff-tools.lvs.setup` | Required for `lvs`. Netgen's setup file for the process |
| `signoff-tools.lvs.spice` | Cell SPICE netlists, one path or a list. Magic reads them for port order; Netgen reads them before the layout's netlist |
| `signoff-tools.lvs.extract-unique` | Option of Magic's `extract unique`, which renames disconnected nets that share a label: `all` (default), `notopports` or `noports`. `none` skips the command |
| `signoff-tools.lvs.abstract-cells` | Regular expressions; Magic extracts the matching cells as black boxes, from their LEF view |
| `signoff-tools.lvs.flatten-cells` | Cells Netgen flattens in both netlists before comparing |
| `signoff-tools.lvs.ignore-cells` | Cells Netgen leaves out of both netlists, such as fill and tap cells |
| `signoff-tools.lvs.short-resistor` | `true` runs `ext2spice short resistor`: ports shorted together in the layout keep their names, joined by a zero-ohm resistor. Default `false` |
| `sim-models.files` | Required. Cell models, one path or a list, compiled before the netlist |
| `sim-models.defines` | `+define+` macros for the models, held to the name and value rules of an [elaboration profile's `defines`](#elaboration-profiles); a `null` value defines the name alone |
| `sim-models.power-defines` | Further defines for a netlist with supply pins (`netlist.power-pins: true`) |

See [Sign-off](../concepts/signoff.md) and [Simulate a gate-level netlist](../concepts/tests.md#simulate-a-gate-level-netlist).

### FPGA tools and platforms

```yaml
cfg-fpga-tools:
  - name: vivado
    tool: [/opt/Xilinx/Vivado/current/bin/vivado, vivado]
  - name: openxc7
    tool: nextpnr-xilinx

cfg-fpga-platforms:
  - name: zu7ev_board
    part: xczu7ev-ffvc1156-2-e
    board: my-zu7ev-board
    package: ffvc1156
    xdc: [constraints/board.xdc]
```

| Field | Requirement | Meaning |
|---|---|---|
| `cfg-fpga-tools[].name` | Required | Tool entry and backend name, normally `vivado` or `openxc7` |
| `cfg-fpga-tools[].tool` | Required | Executable or candidate list. Relative paths anchor to `root_config.yaml` |
| `cfg-fpga-platforms[].name` | Required | Platform identifier used by `fpga.yaml` |
| `cfg-fpga-platforms[].part` | Required | Complete FPGA device part |
| `cfg-fpga-platforms[].board` | Default empty | Informational board name |
| `cfg-fpga-platforms[].package` | Default empty | Informational package name; it is not appended to `part` |
| `cfg-fpga-platforms[].xdc` | Default empty | Constraint paths relative to `root_config.yaml` |

Platform XDC files are read before a run's XDC files, so run-level constraints can override platform defaults. An unknown platform reference is fatal. See [FPGA Implementation](../concepts/fpga.md).

### Formal and other flow tools

```yaml
cfg-fpv-tools:
  - name: sby
    tool: sby
    opts:
      timeout: 600
      extra-args: ""
      plugin-path: tools/yosys-slang/build/slang.so
      solver-versions: {yices: "2.6.4", z3: "4.13.0"}
```

A `cfg-fpv-tools` entry has `name`, `tool`, and optional `opts.timeout`, `opts.extra-args`, `opts.plugin-path`, and `opts.solver-versions`. Solver pins are exact and a mismatch is fatal. The supported solver names are `yices`, `z3`, `boolector`, `bitwuzla`, `btormc`, and `abc`. See [Formal Property Verification](../concepts/fpv.md).

Other flows use the same `name` plus executable `tool` pattern in their `cfg-*-tools` block. A flow may use its `tool` value directly as a bare executable when its backend supports that fallback.

### Tool-check version pins

```yaml
cfg-tools:
  - name: verilator
    min-version: "5.049"
  - name: verilator
    min-version: "5.050"
    platform: linux
```

`cfg-tools` overrides built-in minimum versions for `rb tool-check`. A platform-qualified entry applies only to that `cfg-platforms[].os` and takes precedence over an unqualified entry. A platform name absent from `cfg-platforms` is fatal. See [Tool dependency check](../concepts/tool-check.md).

### Regression manifest defaults

`cfg-rtl-reg.reg-cfg-path` is the fallback when `regression.yaml` is absent from the current directory. Optional flow fallbacks are `elab-reg-cfg-path`, `synth-reg-cfg-path`, `power-reg-cfg-path`, `fpga-reg-cfg-path`, `cdc-reg-cfg-path`, `fpv-reg-cfg-path`, `lint-reg-cfg-path`, and `hier-reg-cfg-path`. Relative paths resolve from `root_config.yaml`. A root-local manifest takes precedence over its fallback.

`cfg-rtl-reg.shared-build-root` is optional and is not a manifest. It is the persistent directory that shared builds are cached under, replacing the in-tree `artefacts/.shared-builds/` so the cache survives a workspace wipe.

- Relative paths resolve from the project root. `~` and `$VAR` are expanded.
- `--shared-build-root` overrides it. `RTL_BUDDY_SHARED_BUILD_ROOT` sits between the two.
- It applies only with `--share-build`, which `--dispatch` implies.
- Enabling or disabling it recompiles each shared build once.

See [Persistent build cache](../concepts/tests.md#persistent-build-cache).

`cfg-rtl-reg.shared-build-prune` is a boolean, default `false`. With shared builds enabled, `true` removes known Verilator intermediates after a new successful compile and stamp write, while holding the build lock. It applies to both in-tree and persistent shared builds. It does not clean cache hits, unshared builds, other simulators, or verilate-only jobs. The executable and its stamp remain reusable; a subsequent recompile regenerates all removed intermediates. See [Pruning Verilator intermediates](../concepts/tests.md#pruning-verilator-intermediates) for preserved assets, diagnostics and debugging tradeoffs.

### Parallel dispatch

```yaml
cfg-dispatch:
  backend: slurm
  jobs: 4
  resources:
    cpus: 2
    mem: 4G
    time: "01:00:00"
    modes:
      cov: {mem: 32G, time: "02:00:00"}
  compile: {cpus: 8, mem: 16G, time: "02:00:00", parallel: 4, split-verilate: true, verilate: {cpus: 2}, modes: {cov: {mem: 48G}}}
  coverage: {time: "01:00:00", modes: {cov: {mem: 8G}}}
  sbatch-args: [--partition=verif]
  max-jobs-per-array: 200
  max-array-size: 1001
  max-array-tasks: 1000
  poll-interval: 10
  progress-interval: 60
  max-wait: 7200
  orphans: warn
  retry:
    attempts: 2
    backoff-sec: 60
    backoff-max-sec: 600
    jitter: 0.5
    classifiers: [license-queue]
  rightsize:
    report: true
    over-threshold: 0.5
    near-limit: 0.9
    margin: 1.5
```

| Field | Default and validation |
|---|---|
| `backend` | `local`; values are `local`, `local-parallel`, `slurm`. Applies automatically to regression, elaboration regression, and randtest. `rb test` and `rb elab` need an explicit `--dispatch` |
| `jobs` | `min(4, CPU count)`; a positive size for the local-parallel global pool. CLI `--jobs` wins |
| `resources.cpus` | 1; positive integer |
| `resources.mem` | Optional Slurm memory value |
| `resources.time` | `"01:00:00"`; quote it. Accepted Slurm forms are minutes, `MM:SS`, `HH:MM:SS`, and `DD-HH[:MM[:SS]]`. An unquoted value that YAML parses as an integer is fatal |
| `resources.modes` | Unset; `{<builder mode>: {cpus, mem, time}}`. Per-mode reservation; see [Per-mode reservations](#per-mode-reservations) |
| `compile` | Inherits `resources`. Reserves the build, or is folded field by field into workers that compile locally. A suite's top-level `compile:` in `tests.yaml` layers over it field by field. Where verilation is split into its own job, it sizes the C++ build job alone |
| `compile.modes` | Unset; like `resources.modes`, plus a `verilate` sub-block: `compile.modes.<mode>.verilate.{cpus,mem,time}` |
| `compile.parallel` | 1; integer of at least 1. Number of distinct builds the suite's build job compiles concurrently. A suite's own `compile.parallel` overrides it. See below |
| `compile.verilate` | `{cpus, mem, time}` sizing the verilate job of a split Verilator suite. `cpus` defaults to 2, since verilation is single-threaded. `mem` and `time` default to the resolved `compile` values. Ignored where the split does not apply |
| `compile.serialise-checkouts` | `false`; with a shared-build cache root, names a suite's Slurm build and verilate jobs after its cache directory, so checkouts sharing the cache queue behind each other on `singleton` instead of racing. Project-wide only; inert without a cache root or off Slurm. See [dispatch](../concepts/dispatch.md) |
| `compile.split-verilate` | `true`; splits a Verilator suite's build job into a verilate job and a C++ build job chained on `afterok`. A suite's own `compile.split-verilate` overrides it; Slurm only, since `local-parallel` never splits |
| `coverage` | Inherits `resources`. Reserves the coverage tail job (merge, model build, LCOV exports, manifest) that `--dispatch slurm` submits after the simulations. Takes `cpus`, `mem`, `time` and `modes`; `mem`, `time` and `cpus` must be greater than zero. See [Run the coverage tail as a job](../concepts/dispatch.md#run-the-coverage-tail-as-a-job) |
| `sbatch-args` | Empty list. Appended verbatim after the generated flags, so it overrides duplicates. See [`sbatch-args` behavior](#sbatch-args-behavior) |
| `max-jobs-per-array` | Per-array Slurm throttle, not a whole-run cap |
| `max-array-size` | Unset; read from the cluster's `MaxArraySize` via `scontrol show config`. Must be at least 2. Slurm's largest task index is one below it, so `1001` allows 1000 elements per array. See [Array limits](#array-limits) |
| `max-array-tasks` | Unset; read from the cluster's `SchedulerParameters=max_array_tasks`. Must be at least 1, and is an inclusive count of tasks per array, so `1000` allows 1000 elements. See [Array limits](#array-limits) |
| `orphans` | `warn`; values are `warn`, `cancel`, `adopt`. What the next run does about an interrupted run's jobs that are still queued or running. CLI `--orphans` wins. See [Orphaned jobs](#orphaned-jobs) |
| `poll-interval` | Positive seconds between backend polls |
| `progress-interval` | 60; non-negative seconds between console updates. 0 disables console progress |
| `max-wait` | Unset; positive seconds per collection round. Expiry fails the run and cancels outstanding jobs. For `rb pnr --dispatch slurm`, how long each stage job may wait in the queue before it starts |
| `retry.attempts` | 0; extra attempts after the first |
| `retry.backoff-sec` / `backoff-max-sec` | 60 / 600; non-negative, and the maximum must not be below the initial backoff |
| `retry.jitter` | 0.5; in `[0, 1)` |
| `retry.classifiers` | `[license-queue]`; unknown classifiers are fatal |
| `rightsize.report` | true |
| `rightsize.over-threshold` / `near-limit` / `margin` | 0.5 / 0.9 / 1.5. Suggest a reduction below `over-threshold` and an increase above `near-limit` or after a limit-related failure. `margin` scales observed usage for the suggestion |

`parallel` and `split-verilate` are valid only in `cfg-dispatch.compile` and suite-level `compile:`. Per-test/testbench `resources:`, testbench `compile:`, and all mode blocks reject them.

Unknown keys fail loading with exit code 2 in:

- `cfg-dispatch` and its `resources`, `compile`, `compile.verilate`, `coverage`, `retry`, and `rightsize` blocks.
- Suite/testbench `compile` (including `verilate`), test/testbench `resources`, and elaboration-profile `resources`.

ERROR `config.unknown_key_rejected` names each file, block, unknown key, nearest spelling, and valid keys. Correct or remove every reported key; for example, replace `memory:` with `mem:`.

### Per-mode reservations

A `modes:` block resizes a reservation for the run's `--builder-mode`.

- It is available on every reservation block: `cfg-dispatch.resources`, `cfg-dispatch.compile`, `cfg-dispatch.coverage`, a suite's top-level `compile:`, and a testbench's or test's `resources:` and `compile:`.
- The base value resolves first. The mode block then applies over the resolved result, least specific layer first, so any mode block beats every base field: `test.modes[m]` > `testbench.modes[m]` > `cfg-dispatch.modes[m]` > `test` > `testbench` > `cfg-dispatch`.
- `cfg-dispatch.resources.modes` also sizes the compile reservation for that mode, because `resources` is the least specific layer of `compile`. To size only the build, put the mode under `cfg-dispatch.compile.modes`.
- Within a compile block, any `verilate` key beats any `compile` key, and within each, any mode block beats every base field. `compile.modes.<mode>.verilate` is therefore the most specific verilate value.
- Omitted fields and unnamed modes inherit, so a mode that no block names reserves the base value.
- Mode names are free text, normally your `cfg-rtl-builder.builder-opts` keys, but they must be strings. Quote `on`, `no`, and `yes`.
- Fields use the base validators, including the quoted-`time` rule.
- Mode blocks accept only `cpus`, `mem`, and `time`, plus `verilate` under `compile`; a nested `modes:` is invalid.
- `modes:` is also rejected inside `compile.verilate` (write `compile.modes.<mode>.verilate`) and on an elaboration profile's `resources`, which resolves without a builder mode.
- A testbench's `compile.modes` is the most specific layer and is aggregated over the planned builds like the base fields.
- A mode block is not part of the compile fingerprint.

### `sbatch-args` behavior

- The build job and the verilate job of a split suite emit their own `--dependency` after `sbatch-args`, composing your expression with the shared-build dedup. They also emit `--job-name` after it, because the dedup serialises on that name. A `--job-name` or `-J` here therefore does not rename those two jobs. It still renames simulation jobs, replacing any `RTL_BUDDY_JOB_TAG` prefix; see [Tag job names for one caller](../concepts/dispatch.md#tag-job-names-for-one-caller).
- An argument that sets the job's CPU request supersedes the resolved `cpus`. These are `-c` / `--cpus-per-task`, the task and node counts `-n` / `--ntasks`, `--ntasks-per-node`, and `-N` / `--nodes`, and a GPU count (`--gpus` / `-G`, `--gpus-per-node`, `--gpus-per-socket`, or a GPU `--gres`) combined with `--ntasks-per-gpu` and no `--ntasks`. The `SBATCH_NTASKS`, `SBATCH_NTASKS_PER_NODE`, and `SBATCH_NODES` environment variables count the same way, with the command line winning over the environment.
- CPU right-sizing then uses the scheduler's `ReqCPUS` for that run, and its `cpus` advice names `sbatch-args` instead of `resources.cpus` or `compile.cpus`. A direct `--cpus-per-task` also disables the compile `cpus` floor.
- Not overrides: `--threads-per-core`, `-B`, `--ntasks-per-core`, `--ntasks-per-socket`, a lone `--ntasks-per-gpu`, `--exclusive`, `--cpus-per-gpu`, and `SBATCH_CPUS_PER_TASK`.

Use [reservation advice](../concepts/dispatch.md#apply-reservation-advice) to find the flag or field to change.

### Array limits

Slurm refuses an array larger than its limits, so rtl_buddy splits a larger resource group into several arrays. Each limit is read from `scontrol show config` unless set here, and the slice size is the smaller of the known limits.

- `max-array-size` and `max-array-tasks` layer independently, configured value over probed value. Setting one does not suppress the probe for the other.
- Set them where the submit host cannot run `scontrol`, or to split groups more finely. Set `max-array-tasks` where the cluster caps tasks per array below `MaxArraySize`.
- `max-array-tasks` alone still splits a group when `MaxArraySize` cannot be resolved.

### Orphaned jobs

The next run finds an interrupted run's still-live jobs from the `artefacts/.dispatch/run-<pid>-<token>.json` manifest that run's head wrote.

- `warn` names them and submits anyway.
- `cancel` runs `scancel` on them first. The cancel is verified and fatal if the jobs survive it.
- `adopt` collects them instead of submitting. It needs exactly one complete orphan whose test config, backend, tests, plan, resolved reservations, and invocation options all match this run, and is fatal otherwise, including for a record left mid-submission.
- Only scheduler-backed backends consult it. Elsewhere the value is ignored with a warning, and an explicit `--orphans adopt` is fatal.
- A coverage tail job left running is recorded in `artefacts/.dispatch/coverage/`. `cancel` cancels it; `warn` and `adopt` let it finish before this run writes `cov_dir/`.

See [Interrupted runs](../concepts/dispatch.md#interrupted-runs-warn-cancel-adopt).

### Backend differences

`local-parallel` ignores scheduler memory and time reservations and produces no right-sizing advice. An elaboration profile's `cpus` still sizes its pyslang worker, and `compile.parallel` still applies to simulation builds.

Retry applies to simulation jobs with VCS license-queue evidence. Slurm also requires a successful build and a `TIMEOUT`, `NODE_FAIL`, or `PREEMPTED` state. A `--begin` in `sbatch-args` overrides the retry delay. See [retrying license waits](../concepts/dispatch.md#retry-license-queue-timeouts).

### XPLR experiment storage

Every `cfg-xplr` field is optional:

```yaml
cfg-xplr:
  commit-mode: auto
  source-scope: ["."]
  disk-high-watermark-gb: 50
  disk-hard-cap-gb: 80
  eviction-policy: keep-frontier
  worktree-root: artefacts/xplr/worktrees
```

| Field | Default and validation |
|---|---|
| `commit-mode` | `auto`; values are `auto` and `self-managed` |
| `source-scope` | `["."]`; a non-empty list with no blank path |
| `disk-high-watermark-gb` | 50.0; non-negative garbage-collection threshold |
| `disk-hard-cap-gb` | 80.0; non-negative and not below the high watermark |
| `eviction-policy` | `keep-frontier`; values are `keep-frontier`, `oldest-first`, and `manual` |
| `worktree-root` | `artefacts/xplr/worktrees`; non-blank. Relative paths resolve from the project root |

Unknown keys and malformed values are fatal. When `root_config.yaml` or `cfg-xplr` is absent, XPLR uses these defaults. Keep `worktree-root` under a gitignored path so experiment worktrees do not dirty the project. See [Design-space exploration](../concepts/xplr.md).

## regression.yaml

Required keys are `rtl-buddy-filetype: reg_config` and `test-configs`:

```yaml
rtl-buddy-filetype: reg_config
test-configs:
  - design/example_block_a/verif/tests.yaml
  - design/example_block_b/verif/tests.yaml
```

Paths resolve from `regression.yaml`. Each suite keeps its own command root and artefact tree. `rb regression` filters tests with `--start-level` and `--reg-level`.

## models.yaml

Required keys are `rtl-buddy-filetype: model_config` and `models`.

```yaml
rtl-buddy-filetype: model_config
models:
  - name: my_design
    filelist: [-F my_design.f]
    spec: ../../spec/my_design/specs.yaml
    elaborations:
      - name: smoke
        defines: {CHECKS_ENABLED: 1}
        parameters: {DATA_WIDTH: 32}
        resources: {cpus: 2, mem: 2G, time: "00:10:00"}
```

| Field | Requirement | Meaning |
|---|---|---|
| `name` | Required | Model identifier. Unique across every `models.yaml`, regardless of `graph:`. See [Model names](#model-names) |
| `filelist` | Required | Filelist entries resolved from `models.yaml`. See [Filelists](#filelists) |
| `desc` | Optional | Human-readable description |
| `spec` | Optional | `specs.yaml` path for `rb spec`; no simulation effect |
| `axi_bundles` | Optional | `axi-bundles.yaml` path relative to `models.yaml`, written by `rb axi-profile discover` |
| `axi_monitor_out` | Optional | Path relative to `models.yaml` where `rb axi-profile gen-monitor` writes the monitor |
| `cdc` | Optional | `cdc.yaml` path relative to `models.yaml`, optionally with `#analysis_name`. `rb hub` reads it for the clock-domain overlay |
| `synth` | Optional | Synthesis ownership pointer, optionally with `#entry`; no current runtime consumer |
| `tests` | Optional | Test-suite ownership pointer, optionally with `#entry`; no current runtime consumer |
| `graph` | Optional | `false` opts the model out of the `rb graph build` design tier. Default `true` |
| `top` | Optional | Root module of the filelist when it is not named after the model. Default `name`. See [Model top](#model-top) |
| `netlist` | Optional | Makes the model gate-level: `synth` or `pnr` names a run, `config` the `synth.yaml` or `pnr.yaml` that defines it, relative to `models.yaml`, and `power-pins: true` (P&R only) selects `<top>.routed.pwr.v`. The run's netlist and its PDK's `sim-models` come before `filelist`. See [Simulate a gate-level netlist](../concepts/tests.md#simulate-a-gate-level-netlist) |
| `elaborations` | Optional, default empty | Named pyslang profile deltas used by `rb elab --profile` and `rb elab-regression`. The model stays directly elaborable without them |

### Model names

A model name is also a directory name (`artefacts/hier/<name>/`, `artefacts/graph/design/<name>/`, and the per-model directory every flow writes). It is checked at load time: it must start with a letter, digit, or underscore, and contain only letters, digits, underscore, dot, or hyphen. Path separators, absolute paths, `.`, and `..` are refused.

No two models may share a `name`, including models with `graph: false`. Per-model artefact paths and every selector (`--model NAME`, a test's `model:`, a back-pointer) are keyed on the name, so a duplicate silently shadows the other entry. A duplicate within one file is rejected by the loader. `rb graph build` refuses a duplicate across the files it selects before invoking the exporter, naming both models and both `models.yaml` files; rename one entry.

### Model top

`top` is the model's root module in every flow and is binding, not advisory. It roots `rb hier`, `rb hier-query`, `rb axi-profile`, and the `rb graph build` design-tier export, and it is the target of the graph's `model --maps_to--> module:` edge. It is also the default top of a `cdc.yaml`, `synth.yaml`, `lint.yaml`, `fpga.yaml`, `fpv.yaml`, or `mut.yaml` run against the model.

- Only `fpv.yaml` and `mut.yaml` have a `top:` field of their own; where one is set it wins, because a formal checker top lives in the run's own `properties:`.
- Setting `top` changes artefact names that embed it. The FPGA bitstream is `<top>.bit`, and OpenROAD's design name follows the synthesis top.
- `top` is checked at load time: a letter or underscore, then letters, digits, or underscores. It is interpolated unquoted into Tcl and used in artefact names, so a path separator, newline, `$`, shell or Tcl metacharacter, or SystemVerilog escaped identifier is refused rather than escaped per tool. Rename such a module, or wrap it in one with a plain name.

### Graph opt-out and top collisions

Models that `rb graph build` would both export must not share a `top`. `module:<top>` is a global graph id and DUT ids are not suite-qualified, so two such exports merge into one hybrid hierarchy. The build refuses this before invoking the exporter and names both models and both `models.yaml` files. Give the models distinct roots, or set `graph: false` on the one that is not the design of record. Models outside the build's selection are not considered.

Set `graph: false` for a model with no elaborable root, such as an SV `interface` published as a library entry or a filelist of vendored IP with no module named after the model.

- `rb graph build` records the model, and every testbench and non-simulation run rooted at it, in the design tier's `skipped` list. It also removes any `artefacts/graph/design/<model>/` left by an earlier build.
- The config tier still emits the model node, so `spec:` and test cross-references resolve. The node carries `graph: false` and no `maps_to` edge.
- The opt-out affects only the design tier. `rb hier`, `rb hier-query`, and `rb axi-profile` still run against the model and fail if its root does not elaborate.
- Prefer `top:` when the filelist elaborates and only the root module name differs.

```yaml
models:
  - name: apb_intf
    desc: APB interface library
    filelist: [-v apb_intf.sv]
    graph: false
  - name: pp_axi
    desc: Vendored AXI collection
    filelist: [-F pp_axi.f]
    top: axi_xbar
```

### Filelists

Filelists support `-F` recursion, `+incdir+`, `+libext+`, `+define+`, `-v`, `-y`, and source paths. Environment variables in entries are expanded.

- Every path-valued entry, including `+incdir+` and `-y` directories, resolves against the directory of the filelist that declares it. A filelist pulled in with `-F` can therefore carry the include path its own sources need.
- `+define+NAME[=VALUE]` declares a preprocessor macro. Several may share one entry separated by `+`, so a value cannot contain `+`.

Flows differ in which entries they honor:

- Simulation and model elaboration apply `+incdir+` and `+define+`.
- Synthesis (`read_verilog -I` and `read_slang -I`, on both yosys backends), FPGA (openXC7's `read_verilog -I`, Vivado's `synth_design -include_dirs`), and the Vivado CDC tool forward every `+incdir+`, each directory resolved against the filelist that declared it.
- `rb cdc` and the hub's domain-map build pass every `+incdir+` to rtl-buddy-cdc as `--incdir <dir>`, resolved the same way. An rtl-buddy-cdc whose `lint --help` does not list `--incdir` gets none; the run logs `cdc.filelist_incdirs_unsupported` naming the directories, and the analyzer's own `Cannot find include file` error follows if a header resolves only through them. See [Quirks & Known Issues](../known-issues.md#filelist-incdir-needs-rtl-buddy-cdc-07-or-later).
- `rb synth` applies `+define+` entries. The `synth.yaml` entry's `defines:` win on conflict and log `synth.filelist_defines_overridden`.
- `rb fpga` applies `+define+` entries on both backends. The `fpga.yaml` run's `defines:` win on conflict and log `fpga.filelist_defines_overridden`.
- Renderer-only flows drop definitions.

### Elaboration profiles

A profile is a delta on its containing model, not another model reference. Paths in `prepend_sources`, `append_sources`, and `include_dirs` resolve from `models.yaml`. Top precedence is profile `top`, then model `top`, then model `name`. Profile names are unique ignoring case, and every case variant of `base` is reserved so artifact paths stay portable to case-insensitive filesystems.

| Field | Default and validation |
|---|---|
| `name` | Required, unique within the model, and a safe single path segment. `base` is reserved for the bare-model artifact |
| `desc` | Optional description |
| `top` | Model top; optional simple SystemVerilog identifier |
| `reglvl` | 0; non-negative integer used by `elab-regression` |
| `prepend_sources` / `append_sources` | Empty; source or filelist entries placed before or after the model's expanded filelist |
| `include_dirs` | Empty; extra include directories placed before the model filelist |
| `defines` | Empty map of identifier to string, integer, boolean, or null. Booleans render as `1`/`0`; null defines only the name. String values cannot be empty or contain whitespace or `+`. Profile definitions win over same-named definitions in the model filelist |
| `parameters` | Empty map of top-level parameter overrides. String values are SystemVerilog expression text; booleans render as `1`/`0`. Unknown and local parameter names fail elaboration |
| `vcs_compat` | false; enables slang VCS compatibility mode |
| `single_unit` | false; parses primary sources as one compilation unit |
| `libraries_inherit_macros` | false; requires `single_unit: true` and shares primary-unit macros with library sources |
| `timescale` | Unset; command-line timescale such as `1ns/1ps` |
| `max_parse_depth` | Unset, so slang's 1024-level parser nesting limit applies. An integer from 1 to 65536; raise it for generated RTL with a deeply nested single expression, such as a long conditional or concatenation chain |
| `ignored_directives` | Empty; directive names for slang to ignore |
| `warnings` | Empty; warning controls without the `-W` prefix, such as `all`, `none`, `no-unused`, or `error=unused`. They cannot suppress hard compilation errors |
| `resources` | Inherits `cfg-dispatch.resources` field by field. `cpus` must be positive and also sets pyslang worker threads |

`rb elab MODEL -c models.yaml` runs the base model. `rb elab MODEL --profile NAME -c models.yaml` applies one profile. Outputs are `artefacts/elab/<model>/<base-or-profile>/elab.f`, `elab.log`, and `result.json`. See [Model Elaboration](../concepts/elaboration.md).

## elab_regression.yaml

The manifest lists model configuration files and runs every named profile they contain. Bare models are not run as implicit profiles.

```yaml
rtl-buddy-filetype: elab_reg_config
model-configs:
  - design/core/models.yaml
  - design/peripherals/models.yaml
```

- `model-configs` must be non-empty, and its paths resolve from the manifest.
- Duplicate paths, and profiles that would share an artifact directory, are rejected. Path comparison is case-insensitive.
- The selected files must contain at least one profile.
- `rb elab-regression` applies `--reg-level` and records higher-level profiles as `SKIP`.
- Discovery checks `./elab_regression.yaml` before `cfg-rtl-reg.elab-reg-cfg-path`.

## tests.yaml

Required top-level keys are `rtl-buddy-filetype: test_config`, `testbenches`, and `tests`. Optional top-level `builder` selects the suite default, optional top-level `compile-opts` adds compile options for one simulator family, optional top-level `filelist-modes` adds compile inputs for one builder mode, and optional top-level `compile` sizes this suite's dispatched build jobs.

```yaml
rtl-buddy-filetype: test_config

compile:
  mem: 48G
  parallel: 1

testbenches:
  - name: tb_top
    filelist: [tb_top.sv]

tests:
  - name: smoke
    desc: Sanity test
    model: my_design
    model_path: ../src/models.yaml
    testbench: tb_top
    reglvl: 0
```

Top-level fields:

| Field | Requirement | Meaning |
|---|---|---|
| `rtl-buddy-filetype` | Required | Must be `test_config` |
| `testbenches` | Required | Testbench definitions |
| `tests` | Required | Test definitions |
| `builder` | Optional | Suite default builder name |
| `compile-opts` | Optional | Compile options per simulator family, optionally per builder mode, appended after the builder mode's `compile-time`. See below |
| `filelist-modes` | Optional | Filelist entries per builder mode, compiled for every testbench in that mode only. See [Per-mode compile inputs](#per-mode-compile-inputs) |
| `compile` | Optional | This suite's whole-job dispatch compile reservation: `cpus`, `mem`, quoted `time`, `parallel`, `split-verilate`, a `verilate` sub-block, and a [`modes`](#per-mode-reservations) sub-block. See below |
| `preproc-sets-plusdefines` | Default true | Suite default for the test field of the same name |

`compile-opts` maps a simulator family (`verilator`, `vcs`, `icarus`, `xezim`, or a builder's `simulator-family`) to options for every test in the suite:

```yaml
compile-opts:
  verilator: "-MAKEFLAGS OPT_FAST=-O0"
  vcs: [-kdb]
```

A string splits on whitespace as `compile-time` does; a list is taken token by token. Only the family of the builder doing the compile applies, so `--builder vcs` on the suite above passes no Verilator option. The options come after the builder mode's, get the same expansion (see [Simulator builders](#simulator-builders)), and are part of the compile command, so they are part of the shared-build key. Use them for a choice that belongs to one suite, such as a lower optimisation level for a testbench whose generated code is slow to compile and quick to run; keep project-wide options in `cfg-rtl-builder`.

A family's value may instead map builder modes (the `builder-opts` keys `--builder-mode` names) to options, with an optional `default`:

```yaml
compile-opts:
  verilator:
    default: "-MAKEFLAGS OPT_FAST=-O0"
    nightly: ""        # no suite option under -M nightly
```

The compiling mode takes its own entry, else `default`, else no options. An entry present but empty means no options, not `default`. Each entry is a string or a list, as above. Mode names match exactly. The selected options are part of the compile command and so of that mode's shared-build key; a mode that selects no options builds with the same key as a suite without `compile-opts`. A string or list value applies in every mode.

Testbench fields:

| Field | Requirement | Meaning |
|---|---|---|
| `name` | Required | Testbench identifier |
| `filelist` | Required | Sources appended to the model filelist |
| `filelist-modes` | Optional | Filelist entries per builder mode, compiled for this testbench in that mode only. See [Per-mode compile inputs](#per-mode-compile-inputs) |
| `resources` | Optional | Dispatch `cpus`, `mem`, and quoted `time`, plus a [`modes`](#per-mode-reservations) sub-block. Inherited by tests |
| `compile` | Optional | This testbench's per-build dispatch compile reservation. See below |
| `toplevel` | Required for cocotb and SystemC, optional otherwise | Module the compile elaborates from. Not defaulted to `name`. See [Elaboration top](#elaboration-top) |
| `cocotb.module` | Required for cocotb | Python module name or list, passed as `COCOTB_TEST_MODULES` |

### Compile reservations

Reservations inherit field by field from `cfg-dispatch.resources`, then `cfg-dispatch.compile`, then the suite's top-level `compile:`. A testbench can override that value for its own builds using `cpus`, `mem`, quoted `time`, `verilate:`, and [`modes:`](#per-mode-reservations). A simulation job planned to compile its own inputs takes the greater of its simulation and compile values field by field. A fallback compile after a shared build goes missing uses the original simulation reservation.

For a build job, aggregate only the builds for selected tests and apply the suite's reservation as the floor. Each phase of a split build aggregates separately.

- **CPU:** largest per-build request times `compile.parallel`, with the multiplier capped at the planned test count. A direct `--cpus-per-task` override removes the CPU floor.
- **Memory:** sum the largest requests up to `compile.parallel`. If any selected testbench supplies its own memory, treat suite memory as the per-build default. Otherwise suite memory covers the whole job. For example, a 256G build alongside an 8G build needs 264G with two concurrent builds.
- **Time:** queue builds with per-testbench times in plan order on `compile.parallel` workers and reserve enough time for the last of those builds to finish.

A test whose `preproc` may set plusdefines is planned as a distinct build. Use `preproc-sets-plusdefines: false` if the hook only writes stimulus. Changing reservations leaves the build key unchanged. See [setting compile resources](../concepts/dispatch.md#set-compile-resources-per-suite-and-testbench) for when to override the defaults.

### Test fields

| Field | Requirement | Meaning |
|---|---|---|
| `name` | Required | Test identifier and artefact directory name |
| `model` | Required | Model name from `models.yaml` |
| `model_path` | Required | `models.yaml` path relative to `tests.yaml` |
| `testbench` | Required | Entry in `testbenches` |
| `desc` | Required | Human-readable description |
| `reglvl` | Optional | Regression level |
| `builder` | Optional | Per-test builder override |
| `plusargs` | Optional map | `KEY: VALUE` becomes `+KEY=VALUE`; a null value becomes `+KEY` |
| `plusdefines` | Optional map | `KEY: VALUE` becomes `+define+KEY=VALUE` on the compile line; a null value becomes `+define+KEY`. Icarus gets `-DKEY=VALUE` / `-DKEY` instead, because `iverilog` reads `+define+` only inside a command file |
| `sim_timeout` | Default 60 | Seconds per simulation run |
| `sim-rand-seed` | Optional | Fixed runtime seed from 1 through 2147483647. Overrides `--master-seed`, `--rnd-new`, and `--rnd-last`; use it for timing or command-cycle stimulus that must not change |
| `sim-rand-seed-plusarg` | Optional | Plusarg name that receives the fixed, master-derived, or builder-default seed before `preproc` runs. A hook reads it with `test_cfg.get_plusarg(NAME)` or `test_cfg.get_resolved_seed()`. With this field set, `--rnd-new` and `--rnd-last` require a fixed `sim-rand-seed`, because their seed is not available before preprocessing |
| `uvm.max_warns` / `uvm.max_errors` | Optional | Thresholds whose excess fails the test |
| `sweep.path` | Optional | Expansion hook path |
| `preproc.path` | Optional | Precompile hook path |
| `preproc-sets-plusdefines` | Default true; boolean | `false` declares that the `preproc` hook does not change the compile key (plusdefines, builder, model, assertions). The dispatch head then counts the test's build once with identical tests in the build job's reservation, instead of once per test. Overrides the suite value. The build job compares that key before and after the hook; a hook that changes any part of it anyway logs `build_job.preproc_changed_compile_key`, naming the changed fields |
| `postproc.path` | Accepted, not executed | Custom postprocessing is unavailable |
| `covers` | Optional list | Specification coverage IDs; no simulation effect |
| `resources` | Optional | Per-test dispatch reservation layered over testbench and root defaults; quote `time`. A [`modes`](#per-mode-reservations) sub-block is the most specific such layer |
| `assertions` | Default false | Enables Verilator `--assert` and user coverage, and counts failed assertions and `$error` reports into the Assertions column. xezim checks SVA without a flag, so only the count applies there. Other builders warn and ignore it |
| `xfail` / `xfail_strict` | Default false | [Expected-failure handling](../concepts/expected-failures.md#choose-strictness) |
| `xfail_match` | Optional regex | The failure an `xfail`/`xfail_strict` marker expects; a `FAIL` that does not match stays `FAIL`. Requires a marker |
| `xfail_stage` | Optional; only `compile` | The expected failure is the compile: a compile failure whose first error line matches `xfail_match` is `XFAIL`, and a compile that succeeds is `XPASS`. Requires a marker and `xfail_match`. See [Expect a compile failure](../concepts/expected-failures.md#expect-a-compile-failure) |

<a id="selecting-the-simulator-builder"></a>

Builder precedence is CLI `--builder`, test `builder`, suite `builder`, then the active platform default. A `reglvl` map resolves against the effective builder.

Coverage processing uses the platform-selected builder unless `--builder` is supplied. If a suite or test overrides the builder, pass `--builder` on coverage runs so simulation and coverage select the same family.

### Per-mode compile inputs

`filelist-modes` maps a builder mode (the `builder-opts` key `--builder-mode` names), or `default`, to extra filelist entries compiled only in that mode. It is accepted at the suite top level, for every testbench, and on a testbench:

```yaml
filelist-modes:                  # suite level: every testbench
  cov: [cov_waivers.vlt]

testbenches:
  - name: tb_a
    filelist: [tb_a.sv]
    filelist-modes:              # this testbench only
      cov: [a_scope.vlt]         # scopes coverage under -M cov; -M reg never sees it
```

Each level takes the compiling mode's entry, else its `default`, else nothing; an entry present but empty selects nothing. Mode names match exactly. Entries take the same filelist syntax as `filelist` (sources, `.vlt` files, `+incdir+`, `+define+`, `-v`, `-y`, `-F`) and resolve against the suite directory. They follow the testbench `filelist` in `run.f`, suite entries before the testbench's.

The entries are compile inputs of that mode's build only, so they are in that mode's shared-build key and in no other's: adding a `cov` entry leaves the `reg` build and its key unchanged. Entries are not keyed by simulator family, so a mode that more than one builder defines passes them to each; name a Verilator-only file under a mode only Verilator builders use. Options per mode go in [`compile-opts`](#testsyaml) instead. Tools that read a testbench's sources without compiling it, such as the hierarchy view and the waveform source resolver, read only `filelist`.

### Elaboration top

<a id="pinning-the-elaboration-top"></a>

A testbench `toplevel:` roots the compile at that module. It is passed as Verilator `--top-module`, VCS `-top`, or Icarus and xezim `-s`, and to cocotb as `COCOTB_TOPLEVEL`. Other simulator families get no top flag. It is not defaulted to the testbench `name`, which is a config label rather than a module.

- Without `toplevel:`, the simulator elects a top from filelist order. Verilator takes the first ordinary (non-`-v`) entry, so recomposing a model filelist renames the model and every emitted C++ file, and an ordinary input carrying a module nothing instantiates fails the build with `MULTITOP`.
- With `toplevel:`, a testbench missing from the composed filelist fails at compile.
- For a plain SystemVerilog testbench, `toplevel:` names the testbench, not the DUT it instantiates. A `toplevel:` that points at the DUT compiles and runs but reports `NA`; see [Known Issues](../known-issues.md).
- A top pinned in the builder's `compile-time` opts wins, in any spelling the family accepts. Verilator takes `--top-module`, `-top-module`, `--top`, and `-top`, and Icarus and xezim accept the module glued to the flag (`-stb`). A disagreement logs `compile.toplevel_conflict` once per run, naming both tops. SystemC and cocotb follow the same rule.
- The flag is part of the compile fingerprint, so two testbenches over one model with different `toplevel:` values do not share a build.

### cocotb, hooks, and command root

Cocotb supports Verilator, Icarus, xezim, and VCS. `cocotb` must be installed and `cocotb-config` available. An unsupported family or a missing `toplevel` is fatal. rtl_buddy reads `cocotb_results.xml`, so cocotb tests do not need PASS/FAIL console markers.

Hooks receive the paths and variables documented in [Test plugins](../concepts/plugins.md). Generated outputs, logs, and artefacts use the directory containing `tests.yaml` as the command root. The invocation cwd does not change YAML path meaning.

## synth.yaml

Required keys are `rtl-buddy-filetype: synth_config` and `syntheses`.

```yaml
rtl-buddy-filetype: synth_config
syntheses:
  - name: sky130_synth
    desc: Technology-mapped synthesis
    model: my_design
    model_path: ../src/models.yaml
    tool: yosys
    constraints: constraints.sdc
    platform: sky130hd_tt
    reglvl: 0
```

| Field | Requirement | Meaning |
|---|---|---|
| `name` | Required | Run identifier and artefact directory |
| `model` | Required | Model and elaboration top |
| `model_path` | Required | `models.yaml` path relative to `synth.yaml` |
| `tool` | Required | Backend and `cfg-synth-tools` entry |
| `desc` | Required | Human-readable description |
| `constraints` | Optional | SDC path relative to `synth.yaml` |
| `params` | Optional map | Top-level parameter overrides |
| `defines` | Optional map | Verilog preprocessor definitions |
| `platform` | Optional | `cfg-synth-platforms` entry; enables technology mapping |
| `lef-paths` / `lib-paths` | Optional lists | Block-specific LEF and Liberty files, appended after platform data |
| `blocks` | Optional list | Hardened blocks the design instances. Each has `name` (the module), `pnr` (a `harden: true` P&R run), and `pnr-path` (its `pnr.yaml`, relative to `synth.yaml`); all three are required. The abstract's `.lib` and `.lef` are appended to `lib-paths` and `lef-paths`. The model's filelist must still leave the module a blackbox. A block hardened at another corner of the synth platform's technology is a warning on the Yosys backend and an error with an OpenROAD stage. See [Assemble hardened blocks](../concepts/pnr.md#assemble-hardened-blocks) |
| `reglvl` | Optional | Regression level |
| `tool_overrides` | Optional map | Per-tool snake-case overrides: `synth_args`, `abc_args`, `abc_script`, `strategy`, `frontend`, `plugin_path`, `single_unit`, `best_effort_hierarchy`, `static_functions`, `conflicting_drivers`, `unresolved_interfaces`, `clock_gating_min_flops` |
| `effort` | Default `standard` | `cfg-synth-efforts` entry. CLI `--effort` wins |
| `threads` | OpenROAD's | OpenROAD worker threads for the `tool: openroad` timing stage, as in `pnr.yaml`. No effect on Yosys. See [OpenROAD threads](../concepts/pnr.md#openroad-threads) |
| `xfail` / `xfail_strict` | Default false | Expected-failure handling |
| `xfail_match` | Optional regex | The failure an `xfail`/`xfail_strict` marker expects; a `FAIL` that does not match stays `FAIL`. Requires a marker |

`tool: yosys` writes RTLIL without a platform and a mapped netlist with one. `tool: openroad` requires platform LEF data and runs Yosys elaboration before OpenROAD timing analysis. An effort with `openroad.run: false` uses only the Yosys stage. See [Synthesis](../concepts/synthesis.md).

## synth_regression.yaml

Required keys are `rtl-buddy-filetype: synth_reg_config` and `synth-configs`:

```yaml
rtl-buddy-filetype: synth_reg_config
synth-configs: [design/example_block/synth/synth.yaml]
```

Paths resolve from the manifest. Each suite keeps the command root of its `synth.yaml`. `rb synth-regression` filters entries by `--reg-level`.

## pnr.yaml

Required keys are `rtl-buddy-filetype: pnr_config` and `runs`. Paths are relative to `pnr.yaml`. How to use the fields is in [Place-and-Route](../concepts/pnr.md).

An unknown key in a run or any mapping inside it is a config error naming the file, run, position, the nearest valid key and every valid key, for example `pnr run 'top': floorplan.blockages[2]: unknown key 'lifetme', did you mean 'lifetime'?`. All unknown keys are reported at once.

```yaml
rtl-buddy-filetype: pnr_config
runs:
  - name: demo_pnr
    desc: OpenROAD place and route
    synth: demo_synth
    synth-path: ../../synth/demo/synth.yaml
    constraints: ../../synth/demo/constraints.sdc
    platform: nangate45_typ
    floorplan: {utilization: 0.55, aspect: 1.0, core-margin: 2.0}
    lef-paths: [../../pdk/sram/sram.lef]
    gds-paths: [../../pdk/sram/sram.gds]
    reglvl: 1000
```

| Field | Default | Meaning |
|---|---|---|
| `name` | Required | Run name and artefact directory |
| `desc` | Required | Description |
| `synth`, `synth-path` | Required | Upstream synthesis entry and its `synth.yaml`. The run reads `artefacts/<synth>/synth_netlist.v` |
| `constraints` | Required | SDC file, or on a multi-corner platform a map of each corner to its SDC file. A map that misses a corner or names another fails setup. See [Sign off at several corners](../concepts/pnr.md#sign-off-at-several-corners) |
| `platform` | Required | `cfg-pnr-platforms` entry |
| `tool` | `openroad` | Only `openroad` runs; anything else is `SKIP` |
| `lef-paths` | — | Extra macro LEF |
| `lib-paths` | — | Extra macro Liberty. Each entry is a path, timed at every corner, or a map of each platform corner to its Liberty. A map that misses a corner or names another fails setup, as does a file listed both as a plain path and in a map. See [Sign off at several corners](../concepts/pnr.md#sign-off-at-several-corners) |
| `gds-paths` | — | Macro layouts for stream-out |
| `gds-mode` | `preview` | `strict` fails the run when a requested export is incomplete. `--gds-mode` overrides. See [Stream out GDS and PNG](../concepts/pnr.md#stream-out-gds-and-png) |
| `gds-allow-empty` | — | Cell names or case-sensitive globs that have no layout on purpose |
| `seal-ring`, `metal-fill` | `false` | `true` runs the PDK's `seal-ring` or `metal-fill` script on the streamed GDS, seal ring first. A PDK without the entry fails setup. See [Stream out GDS and PNG](../concepts/pnr.md#stream-out-gds-and-png) |
| `pin-constraints` | — | Tcl sourced just before pin placement |
| `hooks` | — | Map of hook point to a Tcl path or list. Points, in flow order: `session`, `after-floorplan`, `macro-placement`, `after-pdn`, `after-pins`, `after-global-placement`, `after-repair-design`, `before-cts`, `before-repair-clock-nets`, `after-cts`, `after-timing-repair`, `after-cts-repair`, `after-global-route`, `after-global-route-repair`, `before-detailed-route`, `after-extraction`, `before-reports`, `after-reports`, and `stage-end` at the end of every stage. See [Run Tcl hooks](../concepts/pnr.md#run-tcl-hooks) |
| `inputs` | — | Files the SDC or hooks `source`, relative to `pnr.yaml`. Fingerprinted for `--resume` and hardened-block staleness. See [Run Tcl hooks](../concepts/pnr.md#run-tcl-hooks) |
| `pdn-config` | PDK's | Tcl that replaces the PDK's `pdn-config` |
| `pdn` | — | Core grid in YAML; see below |
| `placement` | Platform's | Any `placement.*` key, overriding the platform for this run |
| `routing-layers`, `routing-layer-adjustment`, `cts-buffer`, `cts-root-buffer`, `cts-clock-nets`, `cts-latency-balancing`, `cts-repair-clock-nets`, `cts-sink-clustering`, `cts-obstruction-aware`, `cts-dont-use-cells`, `cts-repair-clock-inverters`, `floorplan-setup-repair`, `post-cts-setup-repair`, `setup-repair-calls`, `global-route-hold-repair`, `global-route-antenna-repair`, `detailed-route-antenna-repair`, `port-buffer`, `keep-sizing-vt`, `tapcell-tcl` | Platform's | Override the platform's value for this run. See [P&R keys](#synthesis-and-physical-design-tools) |
| `global-route` | Platform's | Overrides the platform's block field by field. See [P&R keys](#synthesis-and-physical-design-tools) |
| `post-cts-repair`, `global-route-repair`, `post-route-repair` | Platform's | Overrides the platform's block field by field; `null` turns it off, or for `post-cts-repair` clears its margins. See [Repair timing after routing](../concepts/pnr.md#repair-timing-after-routing) |
| `mode` | `closure` | `probe` skips timing repair and the antenna repair after global route, and stops after global route. Not with `harden: true`. See [Probe a floorplan](../concepts/pnr.md#probe-a-floorplan) |
| `signoff` | Platform's | Overrides the platform's block field by field; `null` turns it off. See [Gate signoff](../concepts/pnr.md#gate-signoff) |
| `fail-on-electrical` | `false` | `true` fails a routed run with any max-slew, max-capacitance or max-fanout violator, and post-route repair counts each round's max-slew and max-capacitance violators, so a round that ties on timing and DRCs wins with fewer. It adds `electrical` to `signoff.fail-on` |
| `threads` | OpenROAD's | Positive integer, or `auto` for the CPUs of the current allocation. Unset passes none, and OpenROAD picks its own. See [OpenROAD threads](../concepts/pnr.md#openroad-threads) |
| `detailed-route-verbose` | 1 | `detailed_route -verbose` level; 0 silences the iteration log |
| `report-fanout-nets` | 10 | Positive integer: the signal nets `fanout.rpt` lists, highest fanout first. See [Find the critical path and loaded nets in the RTL](../concepts/pnr.md#find-the-critical-path-and-loaded-nets-in-the-rtl) |
| `dont-touch` | — | One instance name or glob, or a list, named as `floorplan.macros` names instances. The flow marks them dont-touch at the start of the floorplan, before its setup repair, and keeps their supplies connected around the power grid. An entry that matches no instance fails the floorplan with `dont-touch[<i>]: no instance matches`. Fingerprinted for `--resume` and hardened-block staleness. See [Keep instances unchanged](../concepts/pnr.md#keep-instances-unchanged) |
| `cts-root-taps` | — | Clock-net input pins CTS leaves on the root net. Fingerprinted for `--resume` and hardened-block staleness. See [P&R keys](#synthesis-and-physical-design-tools) |
| `clock-latency` | — | Groups of clock sinks whose late clock arrival the final reports print per corner, on the final parasitics. Each has `name`, `sinks` (`input-capture`, `output-launch`, or `<instance>/<pin>` globs, one or a list) and optional `target-ps` and `tolerance-ps`, which needs `target-ps`. The result carries `clock_latency`. A report only: not part of a hardened block's fingerprint. See [Report clock arrival at chosen sinks](../concepts/pnr.md#report-clock-arrival-at-chosen-sinks) |
| `checkpoints` | `false` | `true`, a stage, or a list of `floorplan`, `place`, `cts`, `global_route`, `detailed_route`, `post_route_repair`. `[]` writes only the progress log. See [Keep stage checkpoints](../concepts/pnr.md#keep-stage-checkpoints) |
| `stages` | `false` | `true` runs each stage in its own session. A `checkpoints` list may then leave out only `post_route_repair`. See [Run stages as separate sessions](../concepts/pnr.md#run-stages-as-separate-sessions) |
| `resources` | — | `cpus`, `mem`, quoted `time`, and `stages: {<stage>: {...}}`, for `--dispatch slurm` only. See [Dispatch the stages to Slurm](../concepts/pnr.md#dispatch-the-stages-to-slurm) |
| `harden` | `false` | Publish the routed block as an abstract. Needs a single-corner platform. See [Harden a block](../concepts/pnr.md#harden-a-block) |
| `abstract` | — | Needs `harden`. `bloat`: `occupied` (default) or a number; `feedthrough-layers`: layers written with real shapes; `gds: false`: publish no GDS and skip the forced stream-out; a parent's `strict` stream-out then fails at setup and a `preview` one lacks the block; `forwarded-clocks`: `none` (default) or `arc`, which gives each clock the block forwards from an input port to an output port a combinational arc in `<top>.lib`. See [Forward a clock through a hardened block](../concepts/pnr.md#forward-a-clock-through-a-hardened-block) |
| `buffer-ports` | Value of `harden` | `true` buffers every input and output port after pin placement, `false` none. A mapping chooses: `inputs` and `outputs` (default `true`) add `buffer_ports -inputs` and `-outputs`, and at least one must be on; `skip-clock-outputs: true` leaves each output that carries a clock (on the clock network, or a generated clock's source) unbuffered; `hold-outputs-at-pins: true` fixes each output buffer on the free row site nearest its pin through global placement. Both default `false` and need `outputs`. See [Check and repair slew at output ports](../concepts/pnr.md#check-and-repair-slew-at-output-ports) |
| `blocks` | — | Hardened blocks: `name` (module), `pnr` (a `harden: true` run), `pnr-path` (default this file). Needs a single-corner platform. See [Assemble hardened blocks](../concepts/pnr.md#assemble-hardened-blocks) |
| `floorplan.utilization` | Required without `die-area` | Fraction of the core area the cells fill. `initialize_floorplan` has no default |
| `floorplan.aspect` | 1.0 | Die aspect ratio |
| `floorplan.core-margin` | 1.0 | Core-to-die margin in µm, as ORFS |
| `floorplan.die-area`, `floorplan.core-area` | — | `[x0, y0, x1, y1]` in µm, or an outline `[[x, y], ...]` of at least four vertices with horizontal and vertical edges. Set both, with the core inside the die. Omit the three keys above. [Build a rectilinear block](../concepts/pnr.md#build-a-rectilinear-block) |
| `floorplan.core-cutouts` | — | Rectangles to remove from placement. With explicit `core-area`, each cut-out must lie inside it. No macro may overlap one |
| `floorplan.blockages` | — | Placement blockages; see below |
| `floorplan.macros`, `floorplan.macros-file` | — | Per-macro directives, inline or from a YAML or JSON file; see below |
| `floorplan.macro-snap` | `true` | `false` keeps macro locations off the site and row grid |
| `floorplan.pins`, `floorplan.pins-file` | — | Pin constraints, inline or from a YAML or JSON file; see below |
| `floorplan.pin-snap` | `true` | `false` keeps exact pin centres instead of moving them to the die edge and a track |
| `floorplan.pins-complete` | `false` | `true` fails the run when a signal port has no entry, more than one exact pin, or no exact pin and several side or group rules |
| `floorplan.pad-ring` | — | `south`, `east`, `north`, `west`: each a list of pad instance names along that die edge, in order of increasing x (south, north) or y (east, west), named as the netlist names them without backslashes. Every pad of the netlist must be listed exactly once. Needs rectangular `die-area` and `core-area` and the PDK's `pad-ring`. Excludes `floorplan.pins`, `pins-file`, `pins-complete`, `pin-constraints`, `buffer-ports` and `harden`. [Place a pad ring](../concepts/pnr.md#place-a-pad-ring) |
| `reglvl` | 0 | Regression level: an integer, or a map of tool name to level with an optional `default` |
| `xfail`, `xfail_strict`, `xfail_match` | — | [Expected failures](../concepts/expected-failures.md) |
| `tool_overrides` | — | Accepted, unused |

Each `floorplan.blockages` entry:

- `rect: [x0, y0, x1, y1]` in die µm.
- `type`: `hard` (default; rows cut), `soft` (global placement only) or `partial` with `max-density` between 0 and 1. After macro placement a macro may not overlap a `hard` one (the run fails); `soft` and `partial` ones are not checked.
- `lifetime`: `flow` (default) or `global-placement`, which exists only during global placement.

Blockages need OpenROAD 26Q1.

Each `floorplan.macros` entry has `instance` (the netlist's instance name, such as `g_bank[0].u_ram`, or a glob where `*` crosses `/`; brackets are literal and `*` and `?` the only wildcards, see [Place macros](../concepts/pnr.md#place-macros)) and at least one of:

- `location: [x, y]`: lower-left corner after orientation, die µm. Must match one macro. Inside the core it is snapped to the grid unless `macro-snap: false`; a macro wholly outside the core must be inside the die and is not snapped, and one straddling the core edge is an error.
- `orientation`: `R0`, `R90`, `R180`, `R270`, `MX`, `MY`, `MXR90` or `MYR90`. It needs a `location`, unless a `macro-placement` hook places the macros.
- `halo: [x, y]`: standard-cell keep-out in µm, replacing `placement.macro-cell-halo`.

Only one entry may set each key for a macro.

Each `floorplan.pins` entry has `names` (a name or glob, or a list) and one of:

- `side`: `left`, `right`, `top` or `bottom`, with optional `start` and `end` in die µm along that edge. Requires a rectangular die.
- `group: true`, with optional `order: true`, alone or with a `side`.
- `location: [x, y]`: the centre of one pin in die µm, with optional `layer` and `size: [width, height]`.

A `pins-file` entry is a `floorplan.pins` entry or an exact pin with `name`, `location`, optional `layer` and `size`. File entries apply after the inline ones.

`pdn`:

- `ring` (optional): `layers: [horizontal, vertical]`, `width`, `spacing`, `offset` in µm. It must fit between core and die.
- `stripes`: each has `layer` and `width`, plus `followpins: true` or a `pitch` with optional `offset` and `spacing`.
- `connect` (optional): `[lower, upper]` layer pairs. Default: each stripe layer to the next.

It replaces the core grid of the pdn-config in effect, which must exist.

## power.yaml

Required keys are `rtl-buddy-filetype: power_config` and `runs`.

```yaml
rtl-buddy-filetype: power_config
runs:
  - name: demo_power
    desc: Post-route dynamic power
    tool: openroad
    mode: dynamic
    netlist-source: pnr
    pnr: demo_pnr
    pnr-path: ../../pnr/demo/pnr.yaml
    platform: nangate45_typ
    activity:
      saif: ../../verif/demo/artefacts/smoke/dump.saif
      scope: tb_top/u_dut
```

| Field | Requirement | Meaning |
|---|---|---|
| `name` | Required | Run identifier and artefact directory |
| `desc` | Required | Human-readable description |
| `tool` | Default `openroad` | Backend |
| `mode` | Default `static` | `static` or `dynamic` |
| `netlist-source` | Default `synth` | `synth` or `pnr` |
| `synth`, `synth-path` | Required for synth source | Upstream synthesis entry and YAML path |
| `pnr`, `pnr-path` | Required for P&R source | Upstream P&R entry and YAML path |
| `phys-run` | Optional, synth source only | Synthesis run in `synth-path` whose artefact directory receives this run's `phys-model.json`. A run name, never a path |
| `constraints` | Required for synth source | SDC path. For P&R source it defaults to the routed SDC, the primary corner's on a multi-corner platform |
| `platform` | Required | `cfg-pnr-platforms` entry |
| `lib-paths` | Optional | Extra macro Liberty files relative to `power.yaml`, appended after what the referenced run declares. An entry can map each platform corner to its Liberty, as in `pnr.yaml`, here or inherited from the P&R run. A map must name every corner of the platform; corners the platform lacks are ignored, and on a single-corner platform the entry is that corner's file. A file listed both as a plain entry and in a map fails setup |
| `threads` | OpenROAD's | OpenROAD worker threads, as in `pnr.yaml`. See [OpenROAD threads](../concepts/pnr.md#openroad-threads) |
| `activity.saif` / `.vcd` | Mutually exclusive | Activity trace path |
| `activity.scope` | Only with a trace | OpenROAD trace scope; invalid without SAIF or VCD |
| `activity.instance-map` | Only with `activity.saif` | File of `<trace name> <database name>` instance pairs, relative to `power.yaml`, applied to the SAIF before OpenROAD reads it. See [Map renamed instances](../concepts/power.md#map-renamed-instances) |
| `activity.origin-census` | Default true; read only with a trace | Count the activity origins `report_power` used and check which annotated pins it did not use. `false` keeps only the annotation counts and skips the clock-rate check. See [Check how the trace was used](../concepts/power.md#check-how-the-trace-was-used) |
| `activity.clock-rate-check` | Default `fail-above`; read only with `activity.saif` | What a SAIF-annotated clock pin costed at an SDC clock rate that differs from the SAIF's does. `fail-above` fails the run when the SAIF's rate is higher and warns when it is lower; `fail` fails either way; `warn` never fails; `off` skips the comparison. Unset, a VCD run or one with `origin-census: false` is not checked; written `fail-above` or `fail` there fails setup. See [Check the trace's clock rates](../concepts/power.md#check-the-traces-clock-rates) |
| `activity.clock-rate-tolerance` | Default 0.1 | Relative transition-density difference above which a clock pin disagrees with the SAIF; 0 or more |
| `activity.default-toggle-rate` | Default 0.1 | Synthetic toggle rate for dynamic mode without a trace |
| `activity.default-static-prob` | Default 0.5 | Synthetic static probability |
| `reglvl` | Optional | Regression level |
| `tool_overrides` | Accepted, unused | Reserved per-tool mapping |
| `xfail` / `xfail_strict` | Default false | [Expected-failure handling](../concepts/expected-failures.md#choose-strictness) |
| `xfail_match` | Optional regex | The failure an `xfail`/`xfail_strict` marker expects; a `FAIL` that does not match stays `FAIL`. Requires a marker |

A P&R source reads the routed ODB and uses the extracted SPEF when available, otherwise it estimates parasitics from global routing. A synthesis source reads the generated netlist. Without `phys-run`, the physical model is written into this run's own `artefacts/<name>/`, so it merges with a synthesis run's half only when both write there.

Hard-macro Liberty is inherited from the run this one reads: a `pnr` source takes the P&R entry's `lib-paths`, and a `synth` source takes the synthesis entry's `lib-paths` and `lef-paths`. `lib-paths` here adds to that list. A configured file that is not on disk fails the run before OpenROAD starts. See [Power Analysis](../concepts/power.md), [Pair the model with a synthesis run](../concepts/power.md#pair-the-model-with-a-synthesis-run), and [Give hard macros a library](../concepts/power.md#give-hard-macros-a-library).

## power_regression.yaml

Required keys are `rtl-buddy-filetype: power_reg_config` and `power-configs`:

```yaml
rtl-buddy-filetype: power_reg_config
power-configs: [power/demo/power.yaml]
```

Paths resolve from the manifest. Each suite keeps the command root of its `power.yaml`. `rb power-regression` filters entries by `--reg-level`.

## signoff.yaml

Required keys are `rtl-buddy-filetype: signoff_config` and `runs`.

```yaml
rtl-buddy-filetype: signoff_config
runs:
  - name: chip
    desc: Sign-off of the routed chip
    pnr: chip_pnr
    pnr-path: ../pnr/pnr.yaml
    advisory: [magic-drc]
    klayout:
      drc: {defines: {feol: false}}
    external:
      precheck:
        command: [precheck, --input, "{gds}", --top, "{top}"]
        cwd: /opt/precheck
    resources:
      cpus: 2
      time: "01:00:00"
      checks:
        klayout-drc: {cpus: 16, mem: 32G, time: "06:00:00"}
```

| Field | Requirement | Meaning |
|---|---|---|
| `name` | Required | Run identifier and artefact directory: letters, digits, `_`, `.` and `-` |
| `desc` | Optional | Human-readable description |
| `pnr`, `pnr-path` | Together, or `gds` and `pdk` | The P&R run and its `pnr.yaml`. The run checks `artefacts/<pnr>/<top>.gds` and `<top>.routed.pwr.v` there, with the PDK of the run's platform |
| `gds`, `pdk` | Together, or `pnr` and `pnr-path` | A layout to check, relative to `signoff.yaml`, and the `cfg-pdks` entry it uses |
| `netlist` | Only with `gds` | Powered netlist for `lvs`, relative to `signoff.yaml` |
| `top` | Only with `gds` | Top cell. Default the GDS file name without its extension |
| `checks` | Optional | Checks to run, in order. Unset runs every check the PDK's `signoff-tools:` block configures (`klayout-<deck>`, `magic-drc`, `lvs`) and every `external` check |
| `advisory` | Optional | Checks whose violations do not fail the run |
| `klayout.<deck>.defines` | Optional | Merged over the PDK deck's `defines`, key by key. `<deck>` must be a deck the PDK configures |
| `klayout.<deck>.cpus-define` | Optional | Replaces the PDK deck's `cpus-define` |
| `magic.flatglob` | Optional | Added to the PDK's `gds flatglob` patterns |
| `lvs.extract-unique`, `.abstract-cells`, `.flatten-cells`, `.ignore-cells`, `.short-resistor` | Optional | Replace the PDK's values |
| `external.<name>.command` | Required per external check | Argument list, or one string run by `/bin/sh -c`. Exit 0 passes. `<name>` cannot be `lvs`, `magic-drc` or `dispatch`, or start with `klayout-` or `result.json` |
| `external.<name>.cwd` | Optional | Working directory, relative to `signoff.yaml` after placeholders are filled. Default the check's artefact directory |
| `external.<name>.env` | Optional | Environment variables added to the PDK's `signoff-tools.env` |
| `resources` | Optional | `cpus`, `mem` and `time` for every check's job under `--dispatch slurm`, over `cfg-dispatch.resources` |
| `resources.checks.<check>` | Optional | `cpus`, `mem` and `time` for one check's job, over `resources`. `<check>` must be a check the PDK or the run configures |
| `reglvl` | Optional | Regression level for `--reg-level` |
| `xfail` / `xfail_strict` / `xfail_match` | Optional | Expected-failure handling, as in `pnr.yaml`. Never excuses a check that could not run |

`command`, `cwd` and `env` values may use the placeholders `{gds}`, `{netlist}`, `{top}`, `{check_dir}` and `{cpus}`; an unknown placeholder is a configuration error. In a string `command` each value is shell-quoted, so write the placeholder unquoted. An unknown key anywhere in a run is a configuration error that names it. See [Sign-off](../concepts/signoff.md).

## fpga.yaml

Required keys are `rtl-buddy-filetype: fpga_config` and `runs`.

```yaml
rtl-buddy-filetype: fpga_config
runs:
  - name: demo_fpga
    desc: Counter implementation
    model: fpga_counter
    model_path: ../src/models.yaml
    part: xc7a35tcsg324-1
    xdc: [constraints/clock.xdc]
    reglvl: 1000
```

| Field | Requirement | Meaning |
|---|---|---|
| `name` | Required | Run identifier and artefact directory |
| `desc` | Required | Human-readable description |
| `model` | Required | Model name and implementation top |
| `model_path` | Required | `models.yaml` path relative to `fpga.yaml` |
| `part` | Exactly one of part/platform | Complete device part declared in the run |
| `platform` | Exactly one of part/platform | `cfg-fpga-platforms` entry supplying the part and default XDC |
| `tool` | Default `vivado` | Registered backend: `vivado` or `openxc7`. Unknown values are fatal |
| `xdc` | Default empty | Run-specific constraint paths relative to `fpga.yaml` |
| `reglvl` | Default 0 | Regression level |
| `tool_overrides` | Optional map | Backend-specific overrides keyed by tool name |
| `defines` | Empty map | Preprocessor macros, with the value rules of an elaboration profile's `defines`. A name the model filelist also defines with `+define+` takes this value and logs `fpga.filelist_defines_overridden` |
| `out-of-context` | Default false | Vivado only: synthesise with `-mode out_of_context` and report the synthesised design, with no placement, routing or bitstream |
| `require-timing-met` | Default false | Fails a passing run when the backend explicitly reports timing unmet: routed timing, or post-synthesis timing for an `out-of-context` run. No effect when timing status is unavailable |
| `xfail` / `xfail_strict` | Default false | [Expected-failure handling](../concepts/expected-failures.md#choose-strictness) |
| `xfail_match` | Optional regex | The failure an `xfail`/`xfail_strict` marker expects; a `FAIL` that does not match stays `FAIL`. Requires a marker |

Setting both `part` and `platform`, or neither, is fatal. A platform requires `root_config.yaml`. Its XDC files are read first and the run's files afterward.

For `openxc7`, `tool_overrides.openxc7` accepts `chipdb`, `prjxray_db`, `yosys`, `nextpnr`, `fasm2frames`, and `xc7frames2bit`. The `CHIPDB` and `PRJXRAY_DB_DIR` environment variables provide database fallbacks. The openXC7 backend accepts only Xilinx 7-series parts. See [FPGA Implementation](../concepts/fpga.md) for setup, commands, and result metrics.

## fpga_regression.yaml

Required keys are `rtl-buddy-filetype: fpga_reg_config` and `fpga-configs`:

```yaml
rtl-buddy-filetype: fpga_reg_config
fpga-configs: [fpga/counter/fpga.yaml]
```

Paths resolve from the manifest. Each suite keeps the command root of its `fpga.yaml`. `rb fpga-regression` filters entries by `--reg-level`. Discovery checks `./fpga_regression.yaml` before `cfg-rtl-reg.fpga-reg-cfg-path`.

## cdc.yaml

Required keys are `rtl-buddy-filetype: cdc_config` and `analyses`.

```yaml
rtl-buddy-filetype: cdc_config
analyses:
  - name: demo_cdc
    desc: CDC analysis
    model: demo_top
    model_path: ../../design/demo/models.yaml
    tool: rtl-buddy-cdc
    constraints: demo_top.sdc
    frontend: slang
    single_unit: true
    reglvl: 0
```

| Field | Requirement | Meaning |
|---|---|---|
| `name` | Required | Analysis identifier and artefact directory |
| `model` | Required | Model and elaboration top |
| `model_path` | Required | `models.yaml` relative to `cdc.yaml` |
| `tool` | Required | Analyzer and `cfg-cdc-tools` entry |
| `constraints` | Required | SDC path relative to `cdc.yaml` |
| `desc` | Required | Human-readable description |
| `waivers` | Optional | Waiver path relative to `cdc.yaml` |
| `frontend` | Optional | Analyzer frontend, forwarded as given |
| `single_unit` | Default false | Forwards `--single-unit` for one preprocessor compilation unit |
| `blackbox` | Optional list | Module names forwarded with `--blackbox` |
| `recognized-syncs` | Optional list | Instance regular expressions accepted as synchronizers |
| `reglvl` | Optional | Regression level |
| `tool_overrides` | Optional map | Per-analyzer overrides |
| `xfail` / `xfail_strict` | Default false | [Expected-failure handling](../concepts/expected-failures.md#choose-strictness) |
| `xfail_match` | Optional regex | The failure an `xfail`/`xfail_strict` marker expects; a `FAIL` that does not match stays `FAIL`. Requires a marker |

`rb cdc` produces text and JSON analyzer outputs. See [Clock-domain crossing lint](../concepts/cdc.md) for the workflow and the [CLI reference](cli.md#cdc) for commands and options.

## cdc_regression.yaml

Required keys are `rtl-buddy-filetype: cdc_reg_config` and `cdc-configs`:

```yaml
rtl-buddy-filetype: cdc_reg_config
cdc-configs: [lint/cdc/demo/cdc.yaml]
```

Paths resolve from the manifest. Each suite keeps the command root of its `cdc.yaml`. `rb cdc-regression` filters analyses by `--reg-level`. Discovery checks `./cdc_regression.yaml` before `cfg-rtl-reg.cdc-reg-cfg-path`.

## lint.yaml

Required keys are `rtl-buddy-filetype: lint_config` and `checks`.

```yaml
rtl-buddy-filetype: lint_config
checks:
  - name: demo_style
    desc: Project style policy
    model: demo_top
    model_path: ../../design/demo/models.yaml
    exclude: ["*_csr_pkg.sv"]
    reglvl: 0
```

| Field | Requirement | Meaning |
|---|---|---|
| `name` | Required | Check identifier and artefact directory |
| `model` | Required | Model whose sources are linted |
| `model_path` | Required | `models.yaml` relative to `lint.yaml` |
| `desc` | Required | Human-readable description |
| `exclude` | Optional list | Additional `fnmatch` globs; `*` may cross `/` |
| `extra_args` | Optional list | Appended after `cfg-verible.extra_args.lint`. Later duplicate flags win |
| `reglvl` | Optional | Regression level |
| `xfail` / `xfail_strict` | Default false | [Expected-failure handling](../concepts/expected-failures.md#choose-strictness) |
| `xfail_match` | Optional regex | The failure an `xfail`/`xfail_strict` marker expects; a `FAIL` that does not match stays `FAIL`. Requires a marker |

Lint uses the platform-routed `cfg-verible` entry. Model expansion drops `-v`, `-y`, and `+` directives, then applies root and check exclusions. Outputs are `artefacts/<name>/lint.f` and `lint.log`. See the [CLI reference](cli.md) for commands and options.

## lint_regression.yaml

Required keys are `rtl-buddy-filetype: lint_reg_config` and `lint-configs`:

```yaml
rtl-buddy-filetype: lint_reg_config
lint-configs: [lint/style/lint.yaml]
```

Paths resolve from the manifest. `rb lint-regression` filters checks by `--reg-level`. Discovery checks `./lint_regression.yaml` before `cfg-rtl-reg.lint-reg-cfg-path`.

## hier.yaml

Required keys are `rtl-buddy-filetype: hier_config` and `views`. Each view is one `rb hier` render that `rb hier-regression` runs.

```yaml
rtl-buddy-filetype: hier_config
views:
  - name: demo_tree
    desc: Demo hierarchy
    model: demo_top
    model_path: ../../design/demo/models.yaml
  - name: demo_block_diagram
    desc: Demo block diagram with clock domains
    model: demo_top
    model_path: ../../design/demo/models.yaml
    format: dot
    block_diagram: true
    cdc_annotations: demo_top.domains.json
    reglvl: 2
```

| Field | Requirement | Meaning |
|---|---|---|
| `name` | Required | View identifier and artefact directory; one path component |
| `model` | Required | Model whose hierarchy is rendered |
| `model_path` | Required | `models.yaml` relative to `hier.yaml` |
| `desc` | Required | Human-readable description |
| `format` | Default `tree` | `tree`, `dot`, `mermaid`, or `json` |
| `frontend` | Optional | Parser frontend passed to the renderer |
| `block_diagram`, `prune_flags`, `clock_legend` | Default false | The `rb hier` flags of the same name |
| `params` | Optional | `all` or `none`, as `rb hier --params` |
| `cdc_annotations`, `rdc_annotations`, `clock_colors` | Optional | Input JSON files relative to `hier.yaml` |
| `reglvl` | Optional | Regression level |

Option combinations follow `rb hier`; an invalid one fails that view. See [Hierarchy Rendering](../concepts/hier.md#render-a-set-of-views-in-ci) for outputs and the pass rule.

## hier_regression.yaml

Required keys are `rtl-buddy-filetype: hier_reg_config` and `hier-configs`:

```yaml
rtl-buddy-filetype: hier_reg_config
hier-configs: [design/demo/hier.yaml]
```

Paths resolve from the manifest. `rb hier-regression` filters views by `--reg-level`. Discovery checks `./hier_regression.yaml` before `cfg-rtl-reg.hier-reg-cfg-path`.

## fpv.yaml

Required keys are `rtl-buddy-filetype: fpv_config` and `verifications`.

```yaml
rtl-buddy-filetype: fpv_config
verifications:
  - name: demo_fpv_fifo
    desc: FIFO interface properties
    tool: sby
    model: demo_fifo
    model_path: ../../design/demo_fifo/models.yaml
    top: demo_fifo
    constraints: shared_clock_reset.sv
    properties: [demo_fifo_props.sv]
    mode: bmc
    depth: 32
    engines: [smtbmc yices]
    reglvl: 1000
```

| Field | Requirement | Meaning |
|---|---|---|
| `name` | Required | Verification identifier and artefact directory |
| `desc` | Required | Human-readable description |
| `tool` | Required | Backend and `cfg-fpv-tools` entry; only `sby` is supported |
| `model` | Required | Model name |
| `model_path` | Required | `models.yaml` relative to `fpv.yaml` |
| `top` | Default model | Elaboration top. Wins over the model's `top` and follows the [same rule](#model-top) |
| `properties` | Optional | Property files relative to `fpv.yaml`. May be omitted for in-RTL FORMAL properties |
| `constraints` | Optional | One environment-assumption file, read before properties |
| `mode` | Default `bmc` | `bmc`, `prove`, `cover`, or `live` |
| `depth` | Default 20 | Proof depth |
| `engines` | Default `[smtbmc yices]` | SymbiYosys engine specifications |
| `params` | Optional map | Top-level parameter overrides, applied to proof, vacuity, and COI elaboration |
| `reglvl` | Optional | Regression level |
| `covers` | Optional list | [Specification coverage IDs](../concepts/spec-traceability.md#declare-verification-coverage). Proof behavior is independent of these IDs |
| `tool_overrides` | Optional map | Per-tool `timeout` and `extra_args` |
| `vacuity` | Default true for bmc/prove, false for cover/live | Derives antecedent reachability covers |
| `vacuity_engines` | Default: the `smtbmc` entries of `engines`, else `[smtbmc yices]` | SymbiYosys engines for the vacuity cover pass. Cover mode needs a BMC engine, so `abc pdr` cannot run it |
| `coi` | Default true | Runs cone-of-influence and dead-assume analysis |
| `frontend` | Default `verilog` | `verilog` or `slang`. Slang requires the configured plugin |
| `xfail` / `xfail_strict` | Default false | [Expected-failure handling](../concepts/expected-failures.md#choose-strictness) |
| `xfail_match` | Optional regex | The failure an `xfail`/`xfail_strict` marker expects; a `FAIL` that does not match stays `FAIL`. Requires a marker |

Design sources, constraints, and properties are read in that order.

Parameter names must be identifiers. Values are integers, booleans, or strings of whitespace-free SystemVerilog literal text. A string parameter needs embedded quotes, for example `MODE: '"small"'`. Boolean-like keys such as an unquoted `on`, and invalid values, are rejected. The verilog frontend applies parameters with `chparam`, and slang applies `-G` during elaboration.

An `fpv.yaml` `top` and a `mut.yaml` `top` are checked at load time by the same rule as a model `top`. See [Formal Property Verification](../concepts/fpv.md) for frontend behavior, proof-quality checks, artefacts, and counterexamples.

## fpv_regression.yaml

Required keys are `rtl-buddy-filetype: fpv_reg_config` and `fpv-configs`:

```yaml
rtl-buddy-filetype: fpv_reg_config
fpv-configs: [design/example_block/fpv/fpv.yaml]
```

Paths resolve from the manifest. Each suite keeps the command root of its `fpv.yaml`. `rb fpv-regression` filters entries by `--reg-level`.

## release.yaml

Required keys are `rtl-buddy-filetype: release_config`, `name`, `version`, `design` and `encryption`. Unknown keys are errors, so a misspelt protection setting cannot ship a file unprotected. Paths resolve relative to `release.yaml`. See [Customer releases](../concepts/release.md).

```yaml
rtl-buddy-filetype: release_config
name: acme
version: 1.0.0
metadata: {cut: acme_cut}

design:
  model: acme_top
  model-config: ../../rtl/models.yaml
  top: acme_top
  protect: {obfuscate: true, encrypt: true, strip-comments: true}
  preserve:
    interfaces: [acme_core_wrap]
    identifiers: [ACME_SIM]
  files:
    - {match: "acme_pub_pkg.sv", encrypt: false, reason: "constants the customer programs"}
  externals:
    - {path: "$VENDOR_LIB", ship-as: "$VENDOR_LIB"}
  constraints:
    - {src: ../../rtl/acme_top.sdc, scope: acme_top}

testbench:
  filelist: [ "tb/tb_acme.sv" ]
  extra-files: [ "tb/run.sh" ]
  allow-design-refs: [acme_pub_pkg]

verify:
  command: "bash verif/run.sh"
  pass: "^TEST PASSED"
  compare: "^SIG: .*"

encryption:
  key-file: keys/vendor_keys.txt

csr:
  gate: acme_customer
  windows:
    - {name: main, rdl: ../../rtl/csr/acme_csr.rdl, top: acme_csr, base: 0x40000000}
  registers:
    - {match: "main.ctrl", obfuscate-fields: ["dbg_*"]}
    - {match: "main.chan.*"}

package:
  notes: "notes/{version}.md"
  docs: [ docs/user_guide.md ]
```

| Field | Requirement | Meaning |
|---|---|---|
| `name` | Required | Release name; the tarball is `<name>-<version>.tar.gz` |
| `version` | Required | Release version; names the archived map `maps/<version>.map`. Versions order numerically by part |
| `metadata` | Optional map | Copied into the internal manifest |
| `design.model` / `design.model-config` | Required | The model whose filelist is released, and its `models.yaml` |
| `design.top` | Default model top | Top module; its interface is always preserved |
| `design.protect` | Default all true | `obfuscate`, `encrypt` and `strip-comments` defaults for design files |
| `design.preserve.interfaces` | Optional list | Modules whose name, ports and parameters are kept: hardening boundaries and constraint scopes |
| `design.preserve.identifiers` | Optional list | Further names kept everywhere |
| `design.files` | Optional list | Per-file overrides: `match` (a glob on the base name, or on the project-relative path when it contains `/`), `reason` (required), and any of `obfuscate`, `encrypt`, `strip-comments`, `dir` (the package directory the file ships in). Later rules win; a rule matching nothing is an error |
| `design.externals` | Optional list | `path` (environment variables expanded; relative to `release.yaml` unless absolute) whose files are not shipped, `ship-as`, the prefix written in their place, and optional `dir`, the package directory whose filelist carries the references (default `design`) |
| `design.constraints` | Optional list | `src` SDC file, `scope` (a preserved module), optional `ship-as` file name, and `mode`: `rewrite` (default; evaluate and translate) or `verbatim` (ship unchanged after a port check) |
| `testbench.filelist` | Optional list | Filelist lines, as in `models.yaml`, relative to `release.yaml` |
| `testbench.extra-files` | Optional list | Files copied into `verif/` unchanged, such as run scripts |
| `testbench.protect` / `testbench.files` | Default not protected | As for `design`; testbench obfuscation is not supported |
| `testbench.allow-design-refs` | Optional list | Design units the testbench may name, which therefore ship unobfuscated |
| `verify.command` | Required in `verify` | Shell command run from the root of each stage |
| `verify.pass` | Required in `verify` | Regex the output must match, with exit status 0 |
| `verify.compare` | Optional | Regex whose matching lines must be identical in every stage |
| `verify.stages` | Default `[src, obf, pkg]` | Stages to run |
| `verify.timeout` | Default 3600 | Seconds per stage |
| `encryption.key-file` | Required | IEEE-1735 key file for `vcs -ipprotect` |
| `encryption.vcs` | Default `vcs` | VCS executable |
| `encryption.extra-args` | Optional list | Extra `vcs` arguments |
| `encryption.jobs` | Default 4 | Files encrypted in parallel |
| `obfuscation.verible` | Default `cfg-verible`, then `PATH` | Path to `verible-verilog-obfuscate` |
| `obfuscation.map-dir` | Default `maps` | Where maps and manifests are archived |
| `obfuscation.continue-from` | Default `previous` | `previous`, `none`, or a map file to start from |
| `obfuscation.keep-comments` | Default directive patterns | Regexes; a matching comment survives stripping |
| `obfuscation.token-paste` | Default `refuse` | `refuse` fails on token pasting that forms names; `preserve` keeps every name it can form |
| `csr.windows` | Required in `csr` | Address maps that ship registers: `name` (an identifier, used in `match` and macro names), `rdl` source, `top` address map and absolute `base` |
| `csr.registers` | Required in `csr` | The whitelist: `match`, a glob on `<window>.<path>` (instance names, no array indices) naming registers, regfiles or memories, and optional `obfuscate-fields`, field-name globs shipped as `f<lsb>` |
| `csr.gate` | Optional | User-defined property that makes a register, regfile or memory eligible; without it every register is |
| `csr.name` / `csr.prefix` | Default `<name>_csr` / its upper case | Base name of the `csr/` files, and the SystemVerilog macro prefix |
| `csr.include-dirs` | Optional list | RDL `` `include `` search paths |
| `package.notes` | Default `notes/{version}.md` | Release notes, required for every release; shipped as `RELEASE_NOTES.md` |
| `package.docs` | Optional list | Documents shipped in `docs/` |

## mut.yaml

Required keys are `rtl-buddy-filetype: mut_config`, `model`, `model_path`, `design_file`, `verify`, and at least one entry in `operators` or `mutants`.

```yaml
rtl-buddy-filetype: mut_config
model: demo_top
model_path: ../../design/demo_top/models.yaml
design_file: ../../design/demo_top/rtl/alu.sv
operators: [arith_flip, bit_op_flip, cond_negate]
verify:
  fpv_config: ../../fpv/demo/fpv.yaml
  verification: demo_fpv_alu_safety
budget:
  max_mutants: 100
  schedule: sequential
```

| Field | Requirement | Meaning |
|---|---|---|
| `model` | Required | Model name |
| `model_path` | Required | `models.yaml` relative to `mut.yaml` |
| `design_file` | Required | Baseline mutation file inside the model directory |
| `operators` | Default empty | `arith_flip`, `bit_op_flip`, `cond_negate`, `cond_const`, `assign_drop`, `port_binding_swap` |
| `mutants[].name` | Required per entry | Unique user-mutant name: letters, digits, `_`, `.`, `-`; mutant id `user_<name>` |
| `mutants[].patch` | Required per entry | Unified diff relative to `mut.yaml`; its paths are relative to the model directory |
| `mutants[].strip` | Default 1 | Leading path components removed from the diff's paths, as `git apply -p` |
| `verify.fpv_config` / `.verification` | Pair | FPV oracle config and entry |
| `verify.test_config` | Optional | Simulation oracle suite |
| `verify.tests` | Default all | Selected simulation tests |
| `verify.assertions` | Default true | Enables Verilator assertions for the simulation oracle |
| `name` | Default model | Campaign and artefact name |
| `top` | Default model | Top module the FPV oracle elaborates. Follows the [same rule](#model-top) as a model `top` |
| `budget.max_mutants` | Default 100 | Global campaign cap |
| `budget.per_file_cap` | Default null | Per-scoped-file cap |
| `budget.time_budget_minutes` | Default null | Wall-clock cap |
| `budget.schedule` | Default `sequential` | `sequential` or `round_robin` |
| `scope.include` / `.exclude` | Default empty | Case-sensitive `fnmatch` globs over instance and source paths; `**` is not recursive |

At least one oracle is required, and `fpv_config` requires `verification`. `design_file` and every scoped file must stay within the model directory.

- A user mutant whose diff no longer applies is `ERRORED`. The budget does not limit user mutants, and `scope` requires a non-empty `operators`. See [Add curated mutants](../concepts/mut.md#add-curated-mutants).

- An empty scope mutates `design_file` without the viewer.
- A non-empty scope requires `rtl-buddy-view`, selects hierarchy source files, and fails if none match.
- A campaign's `top` wins over the model's and the oracle verification's. It applies to the baseline proof and every mutant proof, since their verdicts are comparable only when elaborated from the same root.
- Only the FPV oracle elaborates a top. A campaign that configures only the simulation oracle logs `mut_config.top_override_unused` and ignores `top`.

See [Mutation Testing](../concepts/mut.md).

## specs.yaml

Required keys are `rtl-buddy-filetype: spec_config` and `blocks`.

```yaml
rtl-buddy-filetype: spec_config
blocks:
  - name: my_design
    desc: Design requirements
    docs: [README.md]
    links:
      - kind: arch
        title: "Arch: flow control"
        url: https://wiki.example.com/pages/123
    coverage-items:
      - id: MY-COV-01
        desc: Normal operation
        meta: {tier: pr}
```

| Field | Requirement | Meaning |
|---|---|---|
| `blocks[].name` | Required | Block identifier, matched to model name in multi-block specs |
| `blocks[].desc` | Required | Human-readable description |
| `blocks[].docs` | Optional list | Markdown paths relative to `specs.yaml`. An `http://` or `https://` entry is kept as a path and logs a warning to list it under `links` |
| `blocks[].links` | Default empty | External pages, such as wiki pages, that specify the block. Listed by `rb spec links` and held in the design knowledge graph |
| `links[].url` | Required | Absolute `http://` or `https://` URL. Any other value fails the load with an error naming the file, the block and the value |
| `links[].title` | Optional | Display title; defaults to `url` |
| `links[].kind` | Default `doc` | What the page is, as one lowercase token of letters, digits, `-` and `_`, such as `arch`, `mas`, `rtl`, `dv` or `pd`. Any other value fails the load |
| `blocks[].coverage-items` | Default empty | Functional coverage item list |
| `coverage-items[].id` | Required | Identifier used by `covers` in tests and formal verifications |
| `coverage-items[].desc` | Required | Verification requirement |
| `coverage-items[].meta` | Optional mapping | Free-form project metadata, such as the test tier that owns the item. Any keys and values; rtl-buddy does not interpret it. Reported as `meta` per item by `rb --machine spec check-coverage` when set |

A key that is not listed here, at the top level, on a block, on a link or on a coverage item, is ignored. The file still loads and a warning names the file, the location and the key, once per process. A `meta:` left empty or set to `~` means no metadata, and a link's `title:` or `kind:` left empty or set to `~` takes its default. A single-block file matches its linked model unconditionally. These fields affect traceability only. See [Spec Traceability](../concepts/spec-traceability.md).
