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

Project-local environment defaults belong in [`.rtl-buddy/.env`](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/root-config/#project-local-env-defaults-rtl-buddyenv).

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
| `relocatable-paths` | Optional, default `false` | Verilator only. Names project files through a link to the project root in the compile directory, so checkouts at different paths generate the same C++. See [Share C++ objects across checkouts](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/tests/#share-c-objects-across-checkouts) |

`--builder-mode` selects a `builder-opts` key. A missing mode, or a missing compile or run stage, is fatal.

`compile-time` tokens get `~` and `$VAR` expansion, like filelist entries, plus `${RTL_BUDDY_PROJECT_ROOT}`, which rtl_buddy sets to the project root. An unset variable is left as written. The compile runs from the test's artefact directory, whose depth changes under `--run-tag`, so name a project file as `${RTL_BUDDY_PROJECT_ROOT}/design/waive.vlt` instead of by a relative path. See [Simulator support](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/simulators/).

### Verible, coverage, and Surfer

| Block | Fields and behavior |
|---|---|
| `cfg-verible` | `name`, `path`; optional `extra_args` keyed by `lint`, `format`, `syntax`, or `preprocessor` (default empty); optional `exclude` globs. Configured args precede CLI args. For the active platform, an invalid configured directory warns and falls back to `PATH` when possible |
| `cfg-coverage` | `name` is the simulator family (`verilator` or `xezim`). `use-lcov: true` enables LCOV info and HTML. `merge-timeout` is the seconds the raw merge may run before it is stopped and reported as failed; unset, the default, is no limit, since a merge of a few hundred databases can take minutes |
| `cfg-coverview` | `name`, `generate-tables`, and inline Coverview `config` |
| `cfg-surfer` | `name`, `path`; optional `wcp-port` (0 asks the OS), `editor-cmd` with `%f`/`%l`, `editor-terminal` (`tmux`, `iterm2`, `terminal`, or empty), `editor-sock`, and `ctrl-sock` |

See [Coverage](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/coverage/), [Waveforms](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/wave/), and the [CLI reference](https://rtl-buddy.github.io/rtl_buddy/dev/reference/cli/) for lint commands.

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
| `cfg-pdks` | `name`, `site`, `corners`; optional `tech-lef`, `macro-lef`, `cell-gds`, `klayout-tech`, `klayout-props`, `tie-hi`, `tie-lo`, `fill-cells`, `pin-layers.horizontal` / `pin-layers.vertical` (both required by `rb pnr` unless the run has a pad ring: `place_pins` has no default layers), `placement.*`, `dont-use-cells`, `match-cell-footprint`, `pdn-config`, `rcx-rules`, `tracks-tcl`, `layer-rc-tcl`, `tapcell-tcl`, `platform-tcl`, `klayout-layer-map`, `pad-ring.*`, `seal-ring.*`, `metal-fill.*`, and `signoff-tools` and `sim-models` (see [PDK sign-off and simulation models](https://rtl-buddy.github.io/rtl_buddy/dev/reference/yaml/#pdk-sign-off-and-simulation-models)). `corners` maps a corner name to its standard-cell Liberty: one path, or a list for cells split across files. `macro-lef` and `cell-gds` each take one path or a list, read in order. Each path resolves on its own from `root_config.yaml` |
| `cfg-synth-platforms` | `name`, `pdk`; optional `corner` (the first declared corner by default), `dont-use-cells`, `abc-driving-cell` (the Liberty cell ABC assumes drives every primary input), `abc-output-load` (femtofarads on every primary output) `clock-gating-cell` (`'<cell> <enable>:<clock>:<gated clock>'`, the ICG `clockgate` uses instead of choosing one from the Liberty) and `latch-map` (a Yosys techmap file for the library's latches, relative to `root_config.yaml`, run before `dfflibmap` on mapped runs). The two `abc-*` keys are written to `abc.constr` and passed as `abc -constr` on mapped runs; see [Synthesis](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/synthesis/#give-abc-a-driving-cell-and-output-load), [clock gating](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/synthesis/#gate-enable-flops-with-clock-gating-cells) and [latch maps](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/synthesis/#map-latches-with-the-platforms-latch-map) |
| `cfg-pnr-platforms` | `name`, `pdk`; optional `corner` or `corners` (a list, first is primary, excludes `corner`), `routing-layers.signal` / `.clock`, `placement.*`, `dont-use-cells`, and the P&R keys below. See [Place-and-Route](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/pnr/#configure-the-physical-platform) |
| `cfg-synth-efforts` | Named `yosys.synth-args`, `yosys.abc-args`, `yosys.abc-script`, `yosys.clock-gating-min-flops`, `yosys.clock-gating-max-flops`, `openroad.run`, `openroad.pre-sta-tcl`, and `openroad.repair` settings. `openroad.repair` (default `false`) runs `repair_design` (`-pre_placement` when no instance is placed) and `repair_timing -setup` before the synthesis STA reports. The built-in default is `standard`. Precedence is per-run override, then effort, then tool config |
| `cfg-pnr-tools` | `name`, `tool` |
| `cfg-power-tools` | `name`, `tool` |

An unknown key in a `cfg-pdks` or `cfg-pnr-platforms` entry, including its `pin-layers`, `routing-layers`, `placement`, `pad-ring`, `seal-ring`, `metal-fill`, `signoff-tools` and `sim-models` blocks, is a config error that names the key, the entry and the valid keys. It stops every command that loads `root_config.yaml`. A `corners` mapping takes any corner name.

`placement.*` stands for every `placement.` key in the table below.

P&R keys, all optional. A key set at more than one level takes its value from the most specific: the PDK, then the platform, then the `pnr.yaml` run. `placement.*` and `routing-layers.*` go field by field. A path resolves from the file that sets it. When to use each is in [Tune placement, clock tree and repair](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/pnr/#tune-placement-clock-tree-and-repair).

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
| `placement.rotated-macro-footprint` | PDK, platform | `block` (default), `diamond-legalizer` or `none`. See [Known Issues](https://rtl-buddy.github.io/rtl_buddy/dev/known-issues/#openroads-legalizer-blocks-a-rotated-macros-unrotated-footprint) |
| `placement.legalizer` | PDK, platform | The engine `detailed_placement` legalizes with: `negotiation`, OpenROAD's default, or `diamond`, passed as `-use_diamond_legalizer`. One value sets every stage; a mapping from `place`, `cts`, `global_route` or `post_route_repair` to one sets those stages. It applies to every `detailed_placement` of `rb pnr` in the stage, `placement.macro-pin-limits` included. Unset, and a stage a mapping leaves out, pass no option. A level's value replaces the one below whole. Needs OpenROAD 26Q4 or newer. See [Choose the legalizer per stage](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/pnr/#choose-the-legalizer-per-stage) |
| `placement.improve-placement` | PDK, platform | `true` (default) runs `improve_placement` after the placement stage's legalization, as ORFS does unless `ENABLE_DPO` is 0. `false` leaves it out |
| `placement.optimize-mirroring` | PDK, platform | `true` (default) runs `optimize_mirroring` after the placement stage's legalization, as ORFS does. `false` leaves it out |
| `placement.macro-pin-limits` | PDK, platform | Mapping; unset (default) turns the step off. `buffers` (required): buffer cell names, weakest first. `margin`: fraction of a pin's max-slew limit kept in hand, from 0 up to but not including 1, default `0.05`. `capacitance-margin`: the same for max-capacitance, default `margin`. A block replaces a lower level's whole. See [Tune placement, clock tree and repair](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/pnr/#tune-placement-clock-tree-and-repair) |
| `placement.repair-design` | PDK, platform | The place stage's `repair_design` options: `slew-margin`, `cap-margin` (percent, 0 to 100) and `max-wire-length` (µm, positive), as `global-route-repair.repair-design` takes them. Each key is passed only when set, so unset runs `repair_design` with OpenROAD's defaults, as ORFS does. Merges field by field; `null` for a key or the block clears the levels below. See [Tune placement, clock tree and repair](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/pnr/#tune-placement-clock-tree-and-repair) |
| `dont-use-cells` | PDK, synth and P&R platforms | Cell names or globs (`*`, `?`), one per entry. Empty by default |
| `match-cell-footprint` | PDK, platform | `true` adds `-match_cell_footprint` to every `repair_design` and `repair_timing` of `rb pnr`, so resizing keeps each cell's footprint, as ORFS does for a platform that sets `MATCH_CELL_FOOTPRINT` (sky130hd, ihp-sg13g2). The platform's value replaces the PDK's. Default `false` |
| `pdn-config` | PDK | Tcl that declares the power grid; the flow calls `pdngen`. Unset means no grid |
| `rcx-rules` | PDK | OpenRCX rules. Enables extraction, `<top>.routed.spef` and `post-route-repair` |
| `layer-rc-tcl` | PDK | `set_layer_rc` / `set_wire_rc` script, sourced after `read_sdc` by `rb pnr`, a `netlist-source: pnr` power run and a synthesis effort with `openroad.repair`. Unset warns `pnr.no_wire_rc`, unless the run's `session` hooks set wire RC in every corner |
| `platform-tcl` | PDK | Sourced before the Liberty reads of `rb pnr` and `rb power` |
| `tracks-tcl` | PDK | `make_tracks` script, replacing the bare `make_tracks` |
| `tapcell-tcl` | PDK, platform, run | Tap and endcap insertion, after macro placement. Unset runs `cut_rows`, which cuts the rows 2 µm around each placed macro, as ORFS does |
| `klayout-layer-map` | PDK | LEF/DEF layer map file for stream-out, passed to KLayout's DEF reader. Unset uses the map the `klayout-tech` file names; without one, KLayout numbers the layers itself. See [Stream out GDS and PNG](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/pnr/#stream-out-gds-and-png) |
| `pad-ring.io-site`, `pad-ring.corner-site`, `pad-ring.corner` | PDK | Required in a `pad-ring` block: the pads' site, the corner site and the corner cell. These names and those in `fake-sites`, `fill-cells` and `bond-terminals` have no whitespace, braces, quotes, `$`, `;` or backslashes. See [Place a pad ring](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/pnr/#place-a-pad-ring) |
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
| `cts-root-taps` | run | One `<instance>/<pin>` or a list: clock-net input pins CTS leaves on the root net instead of putting behind a buffer. The instance part is named as `floorplan.macros` names instances; the pin part is a name or glob, its brackets literal. Each pin is taken off its net just before `clock_tree_synthesis` and put back on the net of that name after `repair_clock_nets`, before the `after-cts` hooks. A pattern that matches no pin, or a pin that is not an input on a clock net, fails the CTS stage. See [Forward a clock with a root tap](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/pnr/#forward-a-clock-with-a-root-tap) |
| `cts-latency-balancing` | platform, run | `false` adds `-no_insertion_delay`: CTS does not pad shallow branches of a clock net with delay buffers to match its deepest. Default `true` |
| `cts-repair-clock-nets` | platform, run | `true` runs `repair_clock_nets` right after CTS and the `before-repair-clock-nets` hooks, before the `after-cts` hooks. A mapping `{max-wire-length: <µm>}`, a positive number, runs it with `-max_wire_length`. A run's value replaces the platform's whole. Default `false` |
| `cts-dont-use-cells` | platform, run | Cell names or globs, one per entry, excluded for CTS and `repair_clock_nets` only: `set_dont_use` just before `clock_tree_synthesis`, then, before the `after-cts` hooks, `unset_dont_use` on the matching cells that were not dont-use before it. Cells that Liberty `dont_use`, `dont-use-cells` or an earlier hook excluded stay excluded. The routed-design check does not read it. A run's list replaces the platform's; `[]` clears it. Empty by default |
| `cts-sink-clustering` | platform, run | `true` passes `-sink_clustering_enable` to CTS; `false` passes no clustering option. A mapping takes `enable` (default `true`), `size` (a positive integer, `-sink_clustering_size`) and `max-diameter` (a positive number of µm, `-sink_clustering_max_diameter`); with `enable` true it adds `-sink_clustering_enable` and the sizes given, and CTS picks those left out. A run's value replaces the platform's whole, sizes included. Default `true` |
| `cts-obstruction-aware` | platform, run | `false` adds `-no_obstruction_aware`, so CTS does not steer its buffers around macro blockages. Unset (default) leaves OpenROAD's behavior: obstruction-aware on every build whose `clock_tree_synthesis` takes `-no_obstruction_aware` (builds since 20 January 2025, so 25Q2 and newer), off before that. `true` adds no flag on such a build and `-obstruction_aware` on an older one. rb asks OpenROAD at setup, and `false` on a build without `-no_obstruction_aware` fails setup naming the key and the version |
| `cts-apply-ndr` | platform | `none`, `root_only`, `half` or `full`. Unset keeps OpenROAD's `half` |
| `port-buffer` | platform, run | Cell `buffer_ports` inserts. Unset lets OpenROAD choose |
| `floorplan-setup-repair` | platform, run | `true` (default) ends the floorplan with ORFS's setup repair before placement, `repair_timing -setup -sequence "unbuffer,sizeup,swap,vt_swap" -skip_last_gasp`: buffer removal and sizing only. `false` leaves it out. Needs wire RC; see [Set wire RC](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/pnr/#set-wire-rc) |
| `cts-repair-clock-inverters` | platform, run | `true` (default) runs `repair_clock_inverters` before CTS, after the `before-cts` hooks, as ORFS does: each inverter in the clock tree is cloned next to its register loads, so CTS does not buffer an inverted clock. `false` leaves it out |
| `post-cts-setup-repair` | platform, run | `true` (default) runs `repair_timing -setup` after CTS, before the hold repair, as ORFS repairs both; `false` repairs hold only. Setup repair needs wire RC: with none, OpenROAD stops with `RSZ-0089`. See [Set wire RC](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/pnr/#set-wire-rc) |
| `post-cts-repair` | platform, run | Margins of the post-CTS repair: `setup-margin` and `hold-margin`, in ns, at least 0. `setup-margin` goes to `repair_timing -setup`; `hold-margin` and a set `setup-margin` go to `repair_timing -hold`. Unset or 0 passes none. With `post-cts-setup-repair: false`, a `setup-margin` still goes to the hold repair. `max-buffer-percent` (0 to 100) goes to `repair_timing -hold` as `-max_buffer_percent`; unset leaves OpenROAD's default. A run overrides it field by field; `null` clears the margins. See [Repair timing after CTS](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/pnr/#repair-timing-after-cts) |
| `setup-repair-calls` | platform, run | Positive integer, default `3`: the most `repair_timing -setup` calls each post-CTS, global-route and post-route setup repair makes. `1` makes one call, as ORFS does. See [Repeat setup repair until the margin is met](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/pnr-timing/#repeat-setup-repair-until-the-margin-is-met) |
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
| `repair-design.wire-rc` | `post-route-repair` only. Signal wire RC for each round's repairs, `repair_design` and `repair_timing` (an `eco` round's first hold call excepted): `{resistance: <kohm/um>, capacitance: <fF/um>}` or `{layer: <name>}`. The session's RC is restored after the round's last repair; changed nets keep this estimate until they are estimated again. Needs OpenSTA scenes (OpenROAD 26Q2 or newer). Unset uses the session's |
| `timing-wire-rc` | `post-route-repair` only. Signal wire RC for each round's `repair_timing` calls and `after-timing-repair` hooks, in either form `repair-design.wire-rc` takes; `repair_design` keeps `repair-design.wire-rc`, else the session's. Needs a margin and OpenSTA scenes (OpenROAD 26Q2 or newer). Unset leaves the timing repairs at `repair-design.wire-rc`, else the session's |
| `repair-design.after-timing` | `post-route-repair` only. `true` runs `repair_design` again after timing repair in each round; needs a margin. Default `false` |
| `setup-margin`, `hold-margin` | `repair_timing -setup` / `-hold` with that margin in ns, at least 0. An `eco` round of `post-route-repair` first repairs hold without the margin and with no signal wire RC; see [Post-route repair rounds](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/pnr/#post-route-repair-rounds) |
| `max-buffer-percent` | `repair_timing -hold -max_buffer_percent`: the hold repair's buffer budget as a percentage of the design's instances, 0 to 100. Unset leaves OpenROAD's default |
| `reroute` | `incremental` (default) or `full` for `global-route-repair`; `eco` (default) or `full` for `post-route-repair` |
| `rounds` | `post-route-repair` only. Positive, default 1; above 1 needs a margin |
| `margin-step` | `post-route-repair` only. ns added to the margins each round after the first. Default 0 |
| `electrical-repair` | `post-route-repair` only. `{slew-margin, cap-margin}` (percent): one more round runs `repair_design`, then setup and hold repair at the block's margins, when the best round has max-slew or max-capacitance violators, and lists those it leaves that are within limits on the placement estimate. Unset runs none |

When neither the platform nor the run sets `global-route-repair` or `global-route-hold-repair`, the repair after global route is `{repair-design: {}, setup-margin: 0, hold-margin: 0}`: `repair_design`, then setup and hold repair with no margin, as ORFS repairs after global route. A block that is written runs only what it sets, and `global-route-repair: null` runs no repair after global route. `post-route-repair` is off unless set. The block a run ends up with must set at least one of `repair-design`, `setup-margin` and `hold-margin`. A run's block overrides the platform's field by field; `null` turns a field or the block off. See [Repair timing after routing](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/pnr/#repair-timing-after-routing).

`signoff` takes:

| Key | Behavior |
|---|---|
| `setup-corners`, `hold-corners` | Non-empty lists of the platform's corners at which setup and hold are signed off. Default every corner. A corner the platform does not analyse is a config error naming it |
| `fail-on` | List of `timing`, `drc` and `electrical`. `timing` fails a routed run whose setup WNS over `setup-corners` or hold WNS over `hold-corners` is negative (`-0.00` is) or not reported, or whose setup is unconstrained at every one of its corners; `drc` one whose detailed route has violations or wrote no DRC report; `electrical` one with a max-slew, max-capacitance or max-fanout violator or a count not reported, and is `fail-on-electrical`. Default none |

A run's block overrides the platform's field by field; `null` sets a key to its default or turns the block off. On a multi-corner platform the post-route repair rounds judge setup at `setup-corners` and hold at `hold-corners` only. See [Gate signoff](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/pnr/#gate-signoff).

`global-route` takes the keys below; a run's block overrides the platform's field by field, and an unset key keeps OpenROAD's default. A full global route is the flow's first, a `reroute: full` global-route repair's and a `reroute: full` post-route round's. See [Tune global routing](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/pnr/#tune-global-routing).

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

For synthesis, `frontend: verilog` is the default. `frontend: slang` requires `plugin-path` or `RTL_BUDDY_SLANG_PLUGIN`; relative plugin paths resolve from the project root. `single-unit` and `best-effort-hierarchy` are slang-only booleans. `best-effort-hierarchy: true` asks yosys-slang to keep module instances as hierarchy instead of inlining them, which a design that relies on `(* keep_hierarchy *)` for mapping needs. See [Synthesis](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/synthesis/#systemverilog-frontend).

`abc-args` is the argument string of the `abc` command an unmapped `tool: yosys` run adds after `synth`; empty adds none. `abc-script` is the ABC script of a Liberty-mapped run's `abc -liberty` command, on both backends; `default` and `delay` name the built-in presets. Empty selects `delay`, which also omits `&dch -f`, when the run's `synth-args` pass `-extra-map +/choices/<map>`, and otherwise `default`, which omits `dc2` and `&fraig -x`. A script is one line of `;`-separated ABC commands without double quotes, and `{D}` in it takes the SDC delay target. A mapped run ignores `abc-args` and warns. See [Synthesis](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/synthesis/#choose-the-mapped-run-abc-script).

`clock-gating-min-flops` (default `0`, off) makes a Liberty-mapped run insert integrated clock-gating cells with Yosys `clockgate` after `synth` and `chformal -remove`, before `dfflibmap`, for each set of at least that many rising-edge flops sharing a clock and enable, and the reset of a flop whose synchronous reset has priority over its enable. An unmapped run warns `synth.clock_gating_ignored` and gates nothing. `clock-gating-max-flops` (default `0`, no limit) splits each set above that many flops across copies of its ICG; it must not be below `clock-gating-min-flops`. See [Synthesis](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/synthesis/#gate-enable-flops-with-clock-gating-cells).

`abc-persistent` (default `true`) lets Yosys reuse one `yosys-abc` process for every ABC call. `false` runs each call as its own `yosys-abc` process, through a link `yosys-tmp/abc-batch` to the same binary, on both backends; the mapping is unchanged. A run without `yosys-abc` next to its Yosys or on `PATH` is fatal. The setting joins the options fingerprint only when `false`. See [Synthesis](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/synthesis/#run-abc-in-batch-mode).

In `synth.yaml` overrides, use snake-case keys such as `plugin_path` and `single_unit`. Unknown keys warn and are ignored; a non-mapping override or a wrongly typed value, such as a quoted `single_unit` or `abc_persistent`, is fatal. The elaboration override key is `yosys` for both Yosys and OpenROAD runs. An OpenROAD run's Yosys stage also reads `tool_overrides.openroad`, with `yosys` winning per key, and takes its tool options from the `yosys` entry of `cfg-synth-tools`, or from the `openroad` entry when there is no `yosys` entry. `strategy` is read only from `openroad`. Keys that no stage reads warn. See [Synthesis](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/synthesis/#systemverilog-frontend).

`static-functions`, `conflicting-drivers`, and `unresolved-interfaces` are correctness gates on the Yosys elaboration stage, which the `yosys` and `openroad` backends both use. Omit an option to take its default. An unrecognized value is fatal.

| Option | Values | Default | Behavior |
|---|---|---|---|
| `static-functions` | `error`, `warn`, `allow` | `error` with `frontend: slang`, `warn` with `frontend: verilog` | Before Yosys starts, scans the filelist sources and the headers they `` `include `` for `function` or `task` declarations with no explicit `automatic` lifetime. `error` fails the run and names each `file:line: function <name>`. `warn` logs one warning per finding and records `static_function_findings` in the result envelope and machine output. `allow` skips the scan |
| `conflicting-drivers` | `error`, `allow` | `error` | After Yosys exits, fails the run if its log contains `multiple conflicting drivers` warnings, reporting the count and the log path. Warnings whose drivers are all tristate buffers and module ports are a working bus and are not counted |
| `unresolved-interfaces` | `error`, `warn`, `allow` | `warn` | After Yosys exits, reports each ``Could not find interface instance for `<inst>' in `<module>'`` warning, de-duplicated across `hierarchy` passes. `read_verilog` cannot bind an interface instance to a child's interface port, which leaves signals such as `clk` or `rst_n` undriven. `warn` logs one `synth.unresolved_interface` per instance and records `unresolved_interfaces` in the result envelope and machine output. `error` fails the run and drops the netlist. `allow` skips the scan. `frontend: slang` binds the instance and never warns |

The `static-functions` scan follows the same macro and include rules Yosys does. See [Synthesis](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/synthesis/#gate-static-lifetime-subroutines).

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
| `sim-models.defines` | `+define+` macros for the models, held to the name and value rules of an [elaboration profile's `defines`](https://rtl-buddy.github.io/rtl_buddy/dev/reference/yaml/#elaboration-profiles); a `null` value defines the name alone |
| `sim-models.power-defines` | Further defines for a netlist with supply pins (`netlist.power-pins: true`) |

See [Sign-off](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/signoff/) and [Simulate a gate-level netlist](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/tests/#simulate-a-gate-level-netlist).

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

Platform XDC files are read before a run's XDC files, so run-level constraints can override platform defaults. An unknown platform reference is fatal. See [FPGA Implementation](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/fpga/).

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

A `cfg-fpv-tools` entry has `name`, `tool`, and optional `opts.timeout`, `opts.extra-args`, `opts.plugin-path`, and `opts.solver-versions`. Solver pins are exact and a mismatch is fatal. The supported solver names are `yices`, `z3`, `boolector`, `bitwuzla`, `btormc`, and `abc`. See [Formal Property Verification](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/fpv/).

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

`cfg-tools` overrides built-in minimum versions for `rb tool-check`. A platform-qualified entry applies only to that `cfg-platforms[].os` and takes precedence over an unqualified entry. A platform name absent from `cfg-platforms` is fatal. See [Tool dependency check](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/tool-check/).

### Regression manifest defaults

`cfg-rtl-reg.reg-cfg-path` is the fallback when `regression.yaml` is absent from the current directory. Optional flow fallbacks are `elab-reg-cfg-path`, `synth-reg-cfg-path`, `power-reg-cfg-path`, `fpga-reg-cfg-path`, `cdc-reg-cfg-path`, `fpv-reg-cfg-path`, `lint-reg-cfg-path`, and `hier-reg-cfg-path`. Relative paths resolve from `root_config.yaml`. A root-local manifest takes precedence over its fallback.

`cfg-rtl-reg.shared-build-root` is optional and is not a manifest. It is the persistent directory that shared builds are cached under, replacing the in-tree `artefacts/.shared-builds/` so the cache survives a workspace wipe.

- Relative paths resolve from the project root. `~` and `$VAR` are expanded.
- `--shared-build-root` overrides it. `RTL_BUDDY_SHARED_BUILD_ROOT` sits between the two.
- It applies only with `--share-build`, which `--dispatch` implies.
- Enabling or disabling it recompiles each shared build once.

See [Persistent build cache](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/tests/#persistent-build-cache).

`cfg-rtl-reg.shared-build-prune` is a boolean, default `false`. With shared builds enabled, `true` removes known Verilator intermediates after a new successful compile and stamp write, while holding the build lock. It applies to both in-tree and persistent shared builds. It does not clean cache hits, unshared builds, other simulators, or verilate-only jobs. The executable and its stamp remain reusable; a subsequent recompile regenerates all removed intermediates. See [Pruning Verilator intermediates](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/tests/#pruning-verilator-intermediates) for preserved assets, diagnostics and debugging tradeoffs.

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
| `resources.modes` | Unset; `{<builder mode>: {cpus, mem, time}}`. Per-mode reservation; see [Per-mode reservations](https://rtl-buddy.github.io/rtl_buddy/dev/reference/yaml/#per-mode-reservations) |
| `compile` | Inherits `resources`. Reserves the build, or is folded field by field into workers that compile locally. A suite's top-level `compile:` in `tests.yaml` layers over it field by field. Where verilation is split into its own job, it sizes the C++ build job alone |
| `compile.modes` | Unset; like `resources.modes`, plus a `verilate` sub-block: `compile.modes.<mode>.verilate.{cpus,mem,time}` |
| `compile.parallel` | 1; integer of at least 1. Number of distinct builds the suite's build job compiles concurrently. A suite's own `compile.parallel` overrides it. See below |
| `compile.verilate` | `{cpus, mem, time}` sizing the verilate job of a split Verilator suite. `cpus` defaults to 2, since verilation is single-threaded. `mem` and `time` default to the resolved `compile` values. Ignored where the split does not apply |
| `compile.serialise-checkouts` | `false`; with a shared-build cache root, names a suite's Slurm build and verilate jobs after its cache directory, so checkouts sharing the cache queue behind each other on `singleton` instead of racing. Project-wide only; inert without a cache root or off Slurm. See [dispatch](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/dispatch/) |
| `compile.split-verilate` | `true`; splits a Verilator suite's build job into a verilate job and a C++ build job chained on `afterok`. A suite's own `compile.split-verilate` overrides it; Slurm only, since `local-parallel` never splits |
| `coverage` | Inherits `resources`. Reserves the coverage tail job (merge, model build, LCOV exports, manifest) that `--dispatch slurm` submits after the simulations. Takes `cpus`, `mem`, `time` and `modes`; `mem`, `time` and `cpus` must be greater than zero. See [Run the coverage tail as a job](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/dispatch/#run-the-coverage-tail-as-a-job) |
| `sbatch-args` | Empty list. Appended verbatim after the generated flags, so it overrides duplicates. See [`sbatch-args` behavior](https://rtl-buddy.github.io/rtl_buddy/dev/reference/yaml/#sbatch-args-behavior) |
| `max-jobs-per-array` | Per-array Slurm throttle, not a whole-run cap |
| `max-array-size` | Unset; read from the cluster's `MaxArraySize` via `scontrol show config`. Must be at least 2. Slurm's largest task index is one below it, so `1001` allows 1000 elements per array. See [Array limits](https://rtl-buddy.github.io/rtl_buddy/dev/reference/yaml/#array-limits) |
| `max-array-tasks` | Unset; read from the cluster's `SchedulerParameters=max_array_tasks`. Must be at least 1, and is an inclusive count of tasks per array, so `1000` allows 1000 elements. See [Array limits](https://rtl-buddy.github.io/rtl_buddy/dev/reference/yaml/#array-limits) |
| `orphans` | `warn`; values are `warn`, `cancel`, `adopt`. What the next run does about an interrupted run's jobs that are still queued or running. CLI `--orphans` wins. See [Orphaned jobs](https://rtl-buddy.github.io/rtl_buddy/dev/reference/yaml/#orphaned-jobs) |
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

- The build job and the verilate job of a split suite emit their own `--dependency` after `sbatch-args`, composing your expression with the shared-build dedup. They also emit `--job-name` after it, because the dedup serialises on that name. A `--job-name` or `-J` here therefore does not rename those two jobs. It still renames simulation jobs, replacing any `RTL_BUDDY_JOB_TAG` prefix; see [Tag job names for one caller](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/dispatch/#tag-job-names-for-one-caller).
- An argument that sets the job's CPU request supersedes the resolved `cpus`. These are `-c` / `--cpus-per-task`, the task and node counts `-n` / `--ntasks`, `--ntasks-per-node`, and `-N` / `--nodes`, and a GPU count (`--gpus` / `-G`, `--gpus-per-node`, `--gpus-per-socket`, or a GPU `--gres`) combined with `--ntasks-per-gpu` and no `--ntasks`. The `SBATCH_NTASKS`, `SBATCH_NTASKS_PER_NODE`, and `SBATCH_NODES` environment variables count the same way, with the command line winning over the environment.
- CPU right-sizing then uses the scheduler's `ReqCPUS` for that run, and its `cpus` advice names `sbatch-args` instead of `resources.cpus` or `compile.cpus`. A direct `--cpus-per-task` also disables the compile `cpus` floor.
- Not overrides: `--threads-per-core`, `-B`, `--ntasks-per-core`, `--ntasks-per-socket`, a lone `--ntasks-per-gpu`, `--exclusive`, `--cpus-per-gpu`, and `SBATCH_CPUS_PER_TASK`.

Use [reservation advice](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/dispatch/#apply-reservation-advice) to find the flag or field to change.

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

See [Interrupted runs](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/dispatch/#interrupted-runs-warn-cancel-adopt).

### Backend differences

`local-parallel` ignores scheduler memory and time reservations and produces no right-sizing advice. An elaboration profile's `cpus` still sizes its pyslang worker, and `compile.parallel` still applies to simulation builds.

Retry applies to simulation jobs with VCS license-queue evidence. Slurm also requires a successful build and a `TIMEOUT`, `NODE_FAIL`, or `PREEMPTED` state. A `--begin` in `sbatch-args` overrides the retry delay. See [retrying license waits](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/dispatch/#retry-license-queue-timeouts).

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

Unknown keys and malformed values are fatal. When `root_config.yaml` or `cfg-xplr` is absent, XPLR uses these defaults. Keep `worktree-root` under a gitignored path so experiment worktrees do not dirty the project. See [Design-space exploration](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/xplr/).
