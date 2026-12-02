---
description: Configure and run Yosys synthesis with optional OpenROAD timing analysis, PDK mapping, the slang frontend, correctness gates, and effort levels.
---

# Synthesis

`rb synth` runs one or more synthesis runs from `synth.yaml`. Each run resolves RTL through a model file, then writes a netlist and reports under the config directory.

## Choose a backend

| `tool:` | Flow | Clock handling | Results |
| --- | --- | --- | --- |
| `yosys` | Yosys and ABC | Uses the shortest SDC clock period | Gates, area, WNS |
| `openroad` | Yosys mapping, then OpenROAD STA | Reads the full multi-clock SDC | Gates, area, WNS, TNS |

Use `yosys` for technology-independent synthesis or a quick mapped result. Use `openroad` when timing must respect multiple clocks: a Yosys run passes only the shortest `create_clock` period to ABC and warns when there are several.

## Install the tools

rtl_buddy is validated against the `rtl-buddy-0.71` branch of the [RTL Buddy Yosys fork](https://github.com/rtl-buddy/yosys): Yosys 0.71 plus SystemVerilog frontend fixes that stock Yosys lacks. [rtl-buddy-tools](https://github.com/rtl-buddy/rtl-buddy-tools) builds it together with a matching yosys-slang plugin and the formal solvers, at one pinned set for macOS and Linux.

To build Yosys on its own, you need a C++20 compiler, CMake 3.28 or newer, bison 3.6 or newer, and flex 2.6 or newer. Yosys's optional Tcl, readline and libffi support is found only through `pkg-config`: without `pkg-config`, the build succeeds but leaves all three out.

Build and install it to `~/.local`, then put that on `PATH`:

```bash
git clone --recursive -b rtl-buddy-0.71 https://github.com/rtl-buddy/yosys.git
cd yosys
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$HOME/.local"
cmake --build build -j 8
cmake --install build
export PATH="$HOME/.local/bin:$PATH"
yosys -V
```

`yosys -V` reports `Yosys 0.71+`. Add the `export` line to your shell profile to keep `yosys` on `PATH`.

`tool: openroad` also needs `openroad` on `PATH` (`openroad -version`). On macOS, follow `tools/openroad/SETUP_OSX.md` in the project template. `rb tool-check --explain yosys` reports what is missing.

## Define synthesis runs

A `synth.yaml` can hold an unmapped and a technology-mapped run:

```yaml
rtl-buddy-filetype: synth_config

syntheses:
  - name: sandbox_rtl
    desc: Technology-independent synthesis
    model: test_module
    model_path: ../../design/sandbox/models.yaml
    tool: yosys
    reglvl: 0

  - name: sandbox_openroad
    desc: SKY130 mapping and timing
    model: test_module
    model_path: ../../design/sandbox/models.yaml
    tool: openroad
    platform: sky130hd_tt
    constraints: constraints.sdc
    params:
      WIDTH: 8
    defines:
      TARGET_SYNTH: 1
    reglvl: 0
```

Paths resolve from `synth.yaml`. The synthesis top is the model's root module: its `top:` in `models.yaml`, defaulting to the model name. `platform` enables Liberty mapping. Use `lef-paths` and `lib-paths` for block-specific hard macros, and `tool_overrides` for backend options with no portable equivalent. All fields are in [YAML Formats: synth.yaml](../reference/yaml.md#synthyaml).

## Configure tools and the PDK

`root_config.yaml` holds backend defaults and maps a named synthesis platform to a PDK corner:

```yaml
cfg-synth-tools:
  - name: yosys
    tool: yosys
    opts:
      synth-args: ""
      abc-args: ""
      frontend: verilog

  - name: openroad
    tool: openroad
    opts:
      strategy: AREA
      frontend: verilog

cfg-pdks:
  - name: sky130hd
    site: unithd
    corners:
      tt: pdk/sky130hd/lib/sky130_fd_sc_hd__tt_025C_1v80.lib
    tech-lef: pdk/sky130hd/lef/sky130_fd_sc_hd.tlef
    macro-lef: pdk/sky130hd/lef/sky130_fd_sc_hd_merged.lef

cfg-synth-platforms:
  - name: sky130hd_tt
    pdk: sky130hd
    corner: tt
```

Paths resolve from `root_config.yaml`. The Yosys backend needs Liberty. The OpenROAD backend needs Liberty plus technology and macro LEF. `macro-lef` takes one path or a list, such as one cell LEF per threshold-voltage flavour, and OpenROAD reads them in order. Keep large PDK files untracked and provide a fetch script.

OpenROAD `strategy` is `AREA`, `TIMING`, `TIMING_ANNEAL`, or `TIMING_GENETIC`. `AREA` reports the initial mapping; the timing strategies request OpenROAD resynthesis.

Synthesis reads only a PDK's Liberty corner, LEFs and `dont-use-cells`:

- **Nangate45**: one Liberty file. The template's `synth/demo_tiny_alu_subsys/download_pdk.sh` fetches it.
- **sky130hd**: one Liberty per corner, plus a `dont-use-cells` list for the probe and `lpflow` cells. See the template's `sky130hd` entry.
- **ASAP7**: not validated. List each corner's split Liberty files (AO, INVBUF, OA, SIMPLE, SEQ) under that corner.

A corner takes one Liberty path or a list. Every file of the corner is read and goes to `dfflibmap`, `abc` and `stat`; `lib-paths` macros are only read. Without a `platform`, the `lib-paths` are the cell libraries.

Liberty files may be gzipped. SDC values are in the Liberty `time_unit`, which rb reads from each file's `library` group (1 ns when unset) and uses to convert the ABC delay target and every reported time to picoseconds. All Liberty files a run reads must share one `time_unit`; otherwise the run fails at setup.

`dont-use-cells` patterns exclude cells from mapping. A synth platform's own list is appended to the PDK's. [Place-and-Route](pnr.md#configure-the-physical-platform) reads the PDK's list too, so two runs that exclude different cells count as two experiments. P&R-side PDK notes are in [Place-and-Route: PDK setup notes](pnr.md#pdk-setup-notes).

## How the SDC is read

`rb` reads SDC and XDC text with one of two readers. `rb tool-check` names the active one under `In-process readers`.

- **`tcl`**: a safe Tcl interpreter, so line continuations, braces, nested collections, `$variables` and `[expr ...]` read as they do in Vivado and OpenSTA. It has no `exec`, `open`, `file`, `socket`, `cd`, `glob` or `source`; `source` includes are not followed, so name the included file directly. The synthesis clock-period read is the exception below.
- **`tokenizer`**: the fallback when no Tcl interpreter can start, typically a Python without `_tkinter`, or when the interpreter refuses a file. It splits words but evaluates nothing, so `-period $p` or `-period [expr ...]` is reported as unevaluated, and a command inside a `foreach`, `if` or `proc` body is not read. Install tkinter to restore the `tcl` reader: `uv python install --managed-python`, `brew install python-tk@<X.Y>`, or `dnf install python3-tkinter`.

Either reader returns syntax only. `get_ports`, `get_cells` and `-filter` collections stay opaque names, because OpenROAD or Vivado resolves them against a netlist.

When `rb synth` reads the SDC for ABC's delay target, it also:

- follows `source`, relative to the sourcing file's directory and then the working directory. As in Tcl, the sourced file runs in the caller's scope: it reads the sourcing file's variables, arrays and procs, and what it sets stays visible to the caller. A platform SDC can therefore set per-clock periods and source a shared SDC that creates the clocks. `[info script]` names the file being read, and `file dirname`, `join`, `normalize`, `tail` and the other path subcommands answer as Tcl's do, so `source [file join [file dirname [file normalize [info script]]] clocks.sdc]` works. The `tokenizer` follows only a literal path. An include it cannot read warns `constraints.source_unreadable`.
- re-reads a file the interpreter refused with `get_ports`, `get_pins`, `get_cells`, `get_nets`, `get_clocks` and `all_*` returning their name arguments as a list, so a `proc` or `foreach` over `[get_ports {a b}]` runs. `get_full_name`, `get_name` and `get_object_name` return the name they are given. `get_property` or `get_attribute` of the `period` of an object `get_clocks` returned gives the `-period` of the clock the SDC created by that name, so a helper such as `expr {[get_property [get_clocks clk] period] - 100}` evaluates. A `create_generated_clock` has a period when it names its `-master_clock`, a clock the SDC created, and one `-divide_by`, `-multiply_by` or `-combinational`; with `-edges` or without `-master_clock` it has none. Any other property, a clock the SDC did not create, or an object another query returned, such as `[get_ports clk]` for the clock's source port, is not answered. The reader has no design, so a check such as `[get_property $p direction] ne "input"` cannot be answered: in the re-read, a check raised with `error`, `throw` or `return -code error` is skipped and the file carries on after it. Each skipped check is logged at DEBUG as `constraints.tcl_check_skipped`, and each file with skipped checks warns once with their count as `constraints.tcl_checks_skipped`.
- in the re-read, skips a top-level command of the SDC or of a sourced file that raises any other Tcl error, such as an unset variable or `expr` on a property the reader cannot answer, or a `break` outside a loop. Commands separated by `;` are skipped one at a time, so `set p $missing; create_clock ...` still creates the clock. The commands a skipped command ran before the error, such as the iterations of a `foreach` before the failing one, are kept, the file carries on after it, and `constraints.tcl_statement_skipped` warns with its file, line and error. A `source` loop, a statement that never closes, or the reader's time or command limit still fails the read, and the `constraints.tcl_error` warning gives the file, line and error that stopped it.

When the SDC yields no clock period, `synth.sdc_no_clock` warns. If the SDC has `create_clock` commands whose period could not be resolved, the warning says how many, and each one has its own warning with its file and line: `synth.sdc_period_unevaluated` for a period that is not a number, `synth.sdc_clock_unread` for a `create_clock` inside a body the `tokenizer` does not evaluate, or in a command the `tcl` reader skipped before that `create_clock` ran. Otherwise the warning says the SDC has no `create_clock` period.

Set `RTL_BUDDY_CONSTRAINT_READER=tokenizer` to force the fallback, or `=tcl` to require the interpreter and fail if none can start.

## SystemVerilog frontend

Use yosys-slang when the built-in `read_verilog -sv` frontend cannot parse the design:

```yaml
cfg-synth-tools:
  - name: yosys
    tool: yosys
    opts:
      frontend: slang
      plugin-path: ../yosys-slang/build/slang.so
      single-unit: false
      best-effort-hierarchy: false
```

Build the plugin against the same Yosys installation. `plugin-path` resolves from the project root. If omitted, `RTL_BUDDY_SLANG_PLUGIN` is used; it must be an absolute path, though `~` is expanded. An unknown `frontend` or a missing plugin is a configuration error (exit 2) reported before synthesis starts, not a synthesis `FAIL`.

- `single-unit: true` shares preprocessor definitions across source files. Set it only when the sources rely on that.
- `best-effort-hierarchy: true` keeps module instances as hierarchy and honours `(* keep_hierarchy *)`. Without it yosys-slang inlines every instance. Set it when mapping needs the hierarchy, for example when a flattened cone of `keep_hierarchy` multipliers stalls ABC.

Both apply only to slang; the Verilog frontend ignores them with a warning. A non-Boolean value is fatal.

To change the elaboration stage for one run, use `tool_overrides`:

```yaml
tool_overrides:
  yosys:
    frontend: slang
    plugin_path: ../yosys-slang/build/slang.so
```

`cfg-synth-tools.opts` uses kebab case (`plugin-path`); `tool_overrides.yosys` uses snake case (`plugin_path`). Unknown override keys are warned about and ignored.

The override key stays `yosys` when the backend is `openroad`. The Yosys stage of a `tool: openroad` run reads:

- **Tool options**: the `yosys` entry of `cfg-synth-tools` when there is one, otherwise the `openroad` entry. With a `yosys` entry, Yosys options set only on the `openroad` entry are ignored with a warning.
- **Overrides**: `tool_overrides.yosys`, over `tool_overrides.openroad` key by key. Older configs that set Yosys options under `openroad` keep working.
- **`strategy`**: read only from the `openroad` entry and `tool_overrides.openroad`. `tool_overrides.yosys.strategy` warns and is ignored.

A `tool_overrides` key other than the run's `tool:` and `yosys` warns and is ignored.

## Correctness gates

Three gates check the Yosys elaboration stage of both backends for netlists that are wrong without any error. Set them in `cfg-synth-tools.opts`:

```yaml
opts:
  static-functions: error        # error | warn | allow
  conflicting-drivers: error     # error | allow
  unresolved-interfaces: warn    # error | warn | allow
```

An unrecognized value is fatal.

## Gate static-lifetime subroutines

A `function` or `task` declared at module, interface, package, program or compilation-unit scope without `automatic` has static lifetime: each formal argument is one shared storage location. Simulation is unaffected, but yosys-slang lowers it literally, so two calls in one combinational process alias their arguments and the netlist is wrong with no error.

Before Yosys starts, rtl_buddy scans the filelist's sources and their `` `include `` headers and reports each declaration as `file:line: function <name>`.

- `error` fails the run before Yosys starts. It is the default with `frontend: slang`.
- `warn` logs one warning per finding and records `static_function_findings` in `--machine` output. It is the default with `frontend: verilog`, which inlines per call site, so the result is correct but not portable.
- `allow` skips the scan.

The scan reports declarations, not actual aliases, so a subroutine with a single call site also fails. Fix by adding the keyword; set `static-functions: warn` while migrating:

```systemverilog
function automatic ptr_t inc(input ptr_t p);
  return p + 1;
endfunction
```

Class methods, `extern` and `pure virtual` prototypes, DPI imports and exports, and anything declared `automatic` are exempt. For testbench and non-synthesisable sources, Verible's `explicit-function-lifetime` rule runs through `rb lint` and `cfg-verible`.

The scan is a tokenizer, not an elaborator. It follows `` `include `` and evaluates `` `ifdef `` on definedness only. It misses declarations produced by macros, under `-y` library directories, or in unresolvable headers. Scope nesting is tracked by keyword pairing, so unusual but legal code can change which declarations count as exempt.

## Preprocessor definitions

The scan and the frontend see the filelist's `+define+` entries, then the run's `defines:`, then the frontend's own macros. `read_verilog` predefines `SYNTHESIS` and `YOSYS`; `read_slang` predefines `SYNTHESIS` but not `YOSYS`. An `` `ifndef YOSYS `` helper is therefore reported only under `frontend: slang`.

- Write `+define+X=1` when a value is meant. A bare `+define+X` gets the value the frontend gives a valueless `-D`, which differs between tools.
- When `defines:` overrides a filelist entry with a different value, or overrides a bare entry, the run warns with `synth.filelist_defines_overridden`. Simulation then uses the filelist value and synthesis the `synth.yaml` one. Drop one of the two to make them agree.
- A filelist `+define+` value containing whitespace is fatal.

## Gate conflicting drivers

When one net is driven from both a combinational and a clocked process, for example through aliased static-function arguments, it folds to `x` and takes its register and everything downstream with it. Yosys reports only a `multiple conflicting drivers` warning and exits 0.

`conflicting-drivers: error` (default) fails the run and names the count and the log path. Set `allow` only when the warnings are understood.

Tristate-bus warnings (all drivers are tristate cells and ports) are not counted; any other driver, such as a flop, fails the run.

## Gate unbound interface instances

`read_verilog` cannot bind an interface instance to a child module's interface port. It warns ``Could not find interface instance for `<instance>' in `<module>'`` and exits 0. The instance's own port connections are dropped, so an interface that carries a clock or reset leaves it undriven:

```systemverilog
bus_if b (.clk(clk));          // .clk is dropped
producer u_p (.b(b), ...);     // flops in both children
consumer u_c (.b(b), ...);     // lose their clock
```

`frontend: slang` binds the instance correctly. Otherwise `unresolved-interfaces` decides:

- `warn` (default) logs one `synth.unresolved_interface` per instance, records `unresolved_interfaces` in `--machine` output, and passes. The result is correct for interfaces with no ports of their own.
- `error` fails the run and removes the netlist, so `rb pnr` and `rb power` cannot consume it. Use it in projects whose interfaces have ports.
- `allow` silences the warning.

## Select an effort

Define reusable effort levels in `root_config.yaml`:

```yaml
cfg-synth-efforts:
  - name: quick
    yosys:
      synth-args: -flatten
      abc-script: "strash; dretime; map {D}"
    openroad:
      run: false

  - name: accurate
    openroad:
      run: true
      repair: true
      pre-sta-tcl: |
        set_wire_load_mode top
        set_wire_load_model -name Small
```

Select one with `effort: quick` in the run, or on the command line:

```bash
rb synth sandbox_openroad --effort quick
rb synth-regression --effort accurate
```

Precedence is the run's `tool_overrides`, then the selected effort, then `cfg-synth-tools`. With no effort, the built-in `standard` applies.

`openroad.run: false` skips OpenROAD and returns the Yosys result. `pre-sta-tcl` is raw Tcl run before STA; syntax errors appear only at runtime. The OpenROAD stage uses OpenROAD's own thread count unless the entry sets `threads:`; see [OpenROAD threads](pnr.md#openroad-threads).

`openroad.repair: true` repairs the netlist before the area and timing reports. OpenROAD sources the PDK's `layer-rc-tcl`, when it has one, right after `read_sdc`, so a `set_wire_rc` in `pre-sta-tcl` overrides it. After `pre-sta-tcl` and any `strategy` resynthesis it runs `repair_design` and, with an SDC, `repair_timing -setup`. The default is `false`. Repair changes only the reported area, WNS and TNS: `synth_netlist.v` is still Yosys' netlist, and `rb pnr` repairs it again after placement. The design is unplaced, so the repair sees pin loads but no wire lengths.

- On an unplaced netlist, plain `repair_design` only resizes; `-pre_placement` also builds buffer trees on high-fanout nets.
- The run passes `-pre_placement` when no instance is placed at that point. When `pre-sta-tcl` placed any instance, or the OpenROAD's `repair_design` has no `-pre_placement` (before 25Q2), it runs plain `repair_design`.
- The OpenROAD log names the form that ran and why, for example `rb: repair_design -pre_placement (no instance is placed)`.

## Choose the mapped-run ABC script

A Liberty-mapped run, which is every `tool: openroad` run and a `tool: yosys` run with a `platform` or `lib-paths`, maps logic to cells with one `abc -liberty` command. `abc-script` sets the ABC commands it runs, or names a preset: `default` or `delay`. The `default` preset is Yosys' default Liberty script without `dc2` and `&fraig -x`, a workaround listed in [Known Issues](../known-issues.md#the-mapped-run-abc-script-leaves-out-two-steps-of-yosys-default):

```text
strash; scorr; dretime; strash; &get -n; &dch -f; &nf {D}; &put
```

- `dc2` rebuilds the log-depth carry networks that `techmap` produces for adders, negates and incrementers as ripple chains, so it is left out.
- `&fraig -x` is a SAT sweep that allows up to a million solver conflicts per node. On deep arithmetic, such as a chain of wide multipliers, it ran for hours without finishing, so it is left out too. `scorr` still merges equivalent registers.

Set another script in an effort, or for one run in `tool_overrides.yosys.abc_script`:

```yaml
cfg-synth-efforts:
  - name: large
    yosys:
      synth-args: -noabc
      abc-script: "strash; dretime; map {D}"
```

- rtl_buddy keeps `-liberty` and `-dont_use`. With an SDC clock it also passes `-D <period_ps>`, the shortest SDC period in picoseconds, on both backends; `tool: yosys` also appends `stime -p`, whose report gives the run's WNS. Write `{D}` where a mapping command should take the delay target. An SDC that yields no period warns `synth.sdc_no_clock`, and says so when the script uses `{D}`, which is then empty and ABC maps with no delay target. Without an SDC, `{D}` is empty and nothing is logged. To map with no delay target, as Yosys does without `-D` and OpenROAD-flow-scripts does, write a script without `{D}`.
- Write the script on one line, with commands separated by `;` and no double quotes. A multi-line value or a double quote is a configuration error. Yosys replaces commas with spaces.
- `strash; dretime; map {D}` is the script of `abc -fast`. It maps a large flat design much faster than the default, at some cost in quality.
- `abc-args` applies only to unmapped `tool: yosys` runs, as `abc <abc-args>`. A mapped run ignores it and warns `synth.abc_args_ignored`.
- `synth` runs Yosys' generic `abc`, whose script includes `dc2`, before the mapped-run ABC step. Add `-noabc` to `synth-args` to keep log-depth carry networks.

### Give ABC a driving cell and output load

Without one, ABC treats every primary input of the logic it maps, including every flop output, as an ideal driver. `buffer -p` then leaves a flop driving thousands of pins, and OpenROAD's synthesis-stage `repair_design` does not split the net before placement. Set a driving cell and output load on the synth platform:

```yaml
cfg-synth-platforms:
  - name: asap7_rvt_ff
    pdk: asap7
    abc-driving-cell: BUFx2_ASAP7_75t_R
    abc-output-load: 1.0      # femtofarads on each primary output
```

- rtl_buddy writes them to `abc.constr` in the artefact directory and passes `abc -constr abc.constr` on both backends. Yosys reads the file before `abc-script`, so it applies to any script.
- They matter to ABC's buffering, sizing and timing commands. Add them to the script, for example `...; &nf {D}; &put; buffer -p; upsize {D}; dnsize {D}`.
- Either key works alone. Both are off by default because no cell name suits every PDK. Pick a small buffer from the corner's Liberty.
- A driving cell ABC cannot find in the mapped library is only an ABC log line; rtl_buddy warns `synth.abc_driving_cell_missing`.
- Both values join the run's options fingerprint only when set.

### Keep prefix adders log-depth with the `delay` preset

`synth-args: -noabc -extra-map +/choices/kogge-stone.v` asks Yosys for a Kogge-Stone carry network; `sklansky.v` and `han-carlson.v` are the other `+/choices/` maps. The `default` preset can undo it:

- ABC maps the whole flattened module as one network, with one required time: the deepest arrival anywhere in the module. A `-D` target does not change this.
- `&dch -f` adds structural choices, and `&nf` area recovery uses them to rebuild every adder with slack in that view as a low-area ripple chain. An adder off the module's critical path loses its log depth because of unrelated logic beside it.

The `delay` preset is the `default` preset without `&dch -f`:

```text
strash; scorr; dretime; strash; &get -n; &nf {D}; &put
```

When `abc-script` is unset and the `synth-args` of the run pass `-extra-map +/choices/<map>`, the run uses `delay` instead of `default` and logs `synth.abc_delay_preset` at INFO. Set `abc-script: default`, or a script, to keep choices.

`delay` keeps such adders log-depth for more area, and it can lengthen the module's critical path, which no longer gets the choices. On sky130hd tt, a registered 32-bit Kogge-Stone adder beside two serial 32-bit multiply-adds:

| Preset | adder path | module critical path | area |
| --- | ---: | ---: | ---: |
| `default` | 3.99 ns | 9.91 ns | 42952 |
| `delay` | 1.89 ns | 10.79 ns | 46590 |

Compare timing under both presets before keeping one. `delay` suits datapaths with many adders on separate register-to-register paths.

## Gate enable flops with clock-gating cells

By default every flop with a load enable maps to an enable flop that recirculates its output through a mux and is clocked every cycle. Production flows replace those with clock-gating cells, so an open-PDK run overstates their area and clock power. `clock-gating-min-flops` inserts integrated clock-gating cells (ICGs) with Yosys `clockgate`:

```yaml
cfg-synth-efforts:
  - name: gated
    yosys:
      clock-gating-min-flops: 8
```

- Set it in an effort, in `cfg-synth-tools` `opts`, or for one run in `tool_overrides.<tool>.clock_gating_min_flops`. Precedence is run override, then effort, then tool config. `0`, the default, is off; a run override of `0` turns off an effort's gating.
- Each set of at least that many rising-edge flops sharing a clock and enable gets one ICG, and its flops become plain flops. Falling-edge flops are left alone.
- A flop whose synchronous reset has priority over its enable, as `if (rst) q <= 0; else if (en) q <= d;` infers, is gated on its enable or its reset, so its gated clock also ticks while the reset is asserted and the reset still takes effect. Flops that share an enable but not a reset therefore get separate ICGs.
- The lines run after `synth` and `chformal -remove` and before `dfflibmap`, on both backends. `dfflegalize -cell $_SDFFCE_????_ 01 t:$_SDFFE_*` gives each reset-over-enable flop the enable `en | rst` and makes it an enable-over-reset flop, `opt_merge` and `opt_clean` merge the new enables, then `clockgate -liberty <cell libs> -dont_use <dont-use-cells> -min_net_size <n>` gates. `-liberty` picks the ICG from the corner's Liberty.
- When the Liberty's choice is wrong, name the cell and its enable, clock and gated-clock pins on the synth platform, for example `clock-gating-cell: 'sky130_fd_sc_hd__dlclkp_1 GATE:CLK:GCLK'`. The run then writes `clockgate -pos <cell> <pins> -min_net_size <n>`.
- It needs a Liberty: an unmapped `tool: yosys` run warns `synth.clock_gating_ignored` and gates nothing.
- The setting joins the run's options fingerprint only when on.

`clock-gating-max-flops` bounds the other side, as commercial flows do (8 to 16 flops is typical). It is set where `clock-gating-min-flops` is, `0` (the default) is no limit, and it must not be below `clock-gating-min-flops`:

- A set of n flops above the limit gets ceil(n/max) ICGs: the one `clockgate` inserted and copies of it on the same clock, enable and tie inputs. The flops are dealt in cell-name order in near-equal shares.
- After `clockgate`, the Yosys script writes the design to `yosys-tmp/clockgate.il` with `write_rtlil`, rtl_buddy's `icg_split` helper rewrites it to `yosys-tmp/clockgate_split.il` and removes the input, and `read_rtlil` loads the result in place of the old design. The helper changes only the lines of a split, so every other cell, including its parameters, comes back unchanged. `synth.log` has one `icg_split:` line per split ICG; mapping, `stat` and the netlist include the copies.
- An ICG whose cell has more than one output bit cannot be split. When it drives more flops than the limit, the run warns `synth.icg_not_split`.
- It applies only to ICGs `clockgate` inserted, not to clock-gating cells instantiated in the RTL.
- Without `clock-gating-min-flops`, nothing is gated, so the limit is ignored and the run warns `synth.clock_gating_max_ignored`.

## Map latches with the platform's latch map

A level-sensitive latch, such as the enable latch of a clock gate written in RTL, is a Yosys `$_DLATCH_P_` or `$_DLATCH_N_` cell after `synth`. From Yosys 0.69, `dfflibmap` maps it to a latch cell of the Liberty, and stops with `D latches are not supported` when the Liberty has none it can use. Before 0.69, `dfflibmap` maps flops only: `write_verilog` prints the latch as an `always @*` block, and OpenROAD's `read_verilog` rejects the netlist with `STA-0171 ... syntax error`. Name a Yosys techmap file for the library's latches on the synth platform:

```yaml
cfg-synth-platforms:
  - name: asap7_rvt_tt
    pdk: asap7
    latch-map: pdk/asap7/yoSys/cells_latch_R.v
```

- The map runs before `dfflibmap`, so it also chooses the latch cell where `dfflibmap` would pick one, as in ORFS.
- A relative path resolves against `root_config.yaml`. ORFS platforms ship the file and name it `LATCH_MAP_FILE` in their `config.mk`; rtl_buddy does not read `config.mk`, so name it here.
- Mapped runs on both backends write `techmap -map <file>` after `synth`, `chformal -remove` and any clock gating, and before `dfflibmap`, as ORFS's synth script does.
- A `latch-map` that does not exist stops the run before Yosys starts.
- The file's sha256 joins the run's options fingerprint only when set, so editing the map re-runs synthesis.

## Run ABC in batch mode

Yosys 0.64 on Linux keeps one `yosys-abc` process alive and sends it each ABC script over a pipe. It waits for `yosys-abc` to echo the `source <TMPDIR>/.../abc.script` line after its prompt. With `TERM` unset, readline assumes an 80-column screen and echoes a long line scrolled sideways, so the prompt never arrives and both processes block. Since rtl_buddy 6.81.0, every Yosys launch gets `COLUMNS=100000`, which keeps the echo on one line.

If a run still stops after ABC with `output.blif` written, set `abc-persistent: false`:

```yaml
cfg-synth-tools:
  - name: yosys
    tool: yosys
    opts:
      abc-persistent: false
```

- Set it in `cfg-synth-tools` `opts`, or for one run in `tool_overrides.<tool>.abc_persistent`. The run override wins.
- The run links `yosys-tmp/abc-batch` to the `yosys-abc` beside its Yosys binary, or on `PATH`, and starts `synth.ys` with `scratchpad -set abc.exe <link>`. Yosys reuses the process only for its own `yosys-abc` path, so every ABC call, including `synth`'s own, runs as `yosys-abc -s -f <script>`. The binary and the mapping are unchanged; each call pays process start-up.
- It applies to `tool: yosys` and to the Yosys stage of `tool: openroad`. A run with no `yosys-abc` to link is fatal.
- The setting joins the run's options fingerprint only when `false`.

## Synthesize hard macros

For each hard macro:

1. Add its physical LEF to `lef-paths`.
2. Add its timing Liberty to `lib-paths`.
3. Provide a port-only `(* blackbox *)` RTL declaration for the frontend.

With both files supplied, the OpenROAD stage keeps the macro's area and timing arcs. Without them rtl_buddy generates a port-only stub, and the reported PPA does not represent the macro.

The declaration can share a SystemVerilog file with other modules and use SystemVerilog in its ports. OpenROAD's `read_verilog` accepts only structural Verilog-2001, so the Yosys stage writes each source file's `(* blackbox *)` modules, and nothing else from the file, as port-only Verilog-2001 modules to `artefacts/<run>/or_<file name>`, and the OpenROAD stage reads that file. A macro with a LEF or Liberty master gets no stub. A blackbox the design does not instance gets none either; Yosys logs `Selection "=<module>" did not match any module`. Widths come from the module as elaborated. A parameterised blackbox has one stub, and an instance that overrides its parameters fails OpenROAD's `read_verilog` unless the module has a LEF and Liberty master; see [Known issues](../known-issues.md#an-overridden-blackbox-needs-a-lef-and-liberty-master-under-openroad).

## Run synthesis

```bash
rb synth --list -c synth/block/synth.yaml
rb synth block_openroad -c synth/block/synth.yaml
rb synth-regression -c synth_regression.yaml --reg-level 1000
```

A regression manifest lists config files relative to itself:

```yaml
rtl-buddy-filetype: synth_reg_config
synth-configs:
  - synth/block_a/synth.yaml
  - synth/block_b/synth.yaml
```

## Interpret results

Mapped runs report gates and area. A constrained Yosys run reports WNS as clock period minus critical-path delay. OpenROAD reports actual WNS and TNS: negative values are violations, and TNS 0 means no endpoint has negative slack.

Without the effort's `openroad.repair`, OpenROAD times Yosys' netlist as mapped, with no buffering or resizing. One unbuffered high-fanout net, such as a pipeline enable, can then dominate WNS. A constrained OpenROAD run records `timing_repaired` in `--machine` output and labels its description `(pre-repair timing)` or `(repaired timing)`. Turn on `repair` before reading WNS as a measure of logic depth.

A Yosys run passes when the process exits 0, the log has no `ERROR:` line, and no correctness gate fires. An OpenROAD run also needs the OpenROAD stage to exit 0 with no `[ERROR ...]` line. Any failed stage reports `FAIL`; read that stage's log first.

The description says why: the tool's exit code (`Yosys exited with code 17`), the signal that killed it (`Yosys was killed by SIGKILL`), the count of `ERROR` lines, or the gate's finding. The `--machine` event `synth.failed` carries the stage's `log`, the tool's `returncode`, and `signal` when one killed it:

| `returncode` | Meaning |
| --- | --- |
| positive | The tool exited with that code. |
| negative | A signal killed the tool; `signal` names it, such as `SIGKILL` for `-9`. |
| `0` | OpenROAD backend, Yosys stage only: Yosys exited cleanly, then an `ERROR:` line, an unreadable log or a correctness gate failed the run. |
| absent | OpenROAD backend, Yosys stage only: a check failed the run before Yosys started. |

## Inspect artefacts

Outputs land under `<synth-dir>/artefacts/<run>/`.

| File | Backend | Purpose |
| --- | --- | --- |
| `synth.f`, `synth.ys` | Both | Resolved sources and generated Yosys script |
| `synth.rtlil` | Unmapped Yosys | Technology-independent netlist |
| `synth_netlist.v` | Mapped runs | Gate-level Verilog |
| `synth.log` | Yosys-only | Yosys output |
| `synth_yosys.log` | OpenROAD | First-stage Yosys output |
| `synth.tcl`, `synth.log` | OpenROAD | STA script and OpenROAD output |
| `abc.constr` | Mapped runs | ABC driving cell and output load, when the platform sets them |
| `yosys-tmp/` | Both | Yosys `TMPDIR`: temp files and the merged Liberty SCL cache that `abc` builds from several cell libraries. It replaces any inherited `TMPDIR`. Every Yosys launch also gets `COLUMNS=100000`, so `yosys-abc` does not hang on a long temp path when `TERM` is unset. With `abc-persistent: false` it also holds the `abc-batch` link. |
| `synth_stat.json` | Both | Yosys `stat -json`: per-module cell count and area |
| `phys-model.json`, `phys-manifest.json` | Both | Physical model and its manifest; query with `rb phys` ([Physical Metrics](phys.md)) |

A failed run leaves no netlist. Netlists are deleted at the start of every run, so `rb pnr` and `rb power` never consume a previous run's design and report that `rb synth` must run first. Copy out a netlist before rerunning if you want to keep it.

A power run for the same top in the same artefact directory fills the model's per-instance half; see [Pair the model with a synthesis run](power.md#pair-the-model-with-a-synthesis-run). A re-synthesis keeps those rows only when its netlist is byte-identical to the one the power run read, so after an RTL edit rerun `rb power`.

## Troubleshooting

Each entry is a console message and the action it calls for.

- **`static-functions` finding, run fails:** add `automatic` to the listed declarations, or set `static-functions: warn|allow`.
- **`multiple conflicting drivers` warning(s), run fails:** fix the design so each net has one driver style, or set `conflicting-drivers: allow`.
- **Interface instance could not be bound:** use `frontend: slang`, or accept the fallback with `unresolved-interfaces: warn|allow`.
- **Yosys or OpenROAD was killed by SIGKILL, log ends without an error:** the out-of-memory killer or the batch scheduler's memory or time limit usually stopped it. Check the scheduler's record of the job, then raise its memory or run on a larger host.
- **Yosys stops after ABC, `output.blif` written, no netlist:** set `abc-persistent: false`; see [Run ABC in batch mode](#run-abc-in-batch-mode).
- **multi-clock SDC, abc constraint set to minimum:** use `tool: openroad` for multi-clock timing, or split into one run per clock domain.
- **no `create_clock` found, `create_clock -period` did not evaluate, or `create_clock` is inside a body the tokenizer does not evaluate:** ABC runs unconstrained or skips that clock. Add a literal clock or restore the `tcl` reader.
- **no Tcl interpreter is reachable, or Tcl refused a line:** the tokenizer reader is in use, so `$variables`, `[expr]`, loops and procs stay unevaluated. Install tkinter, or fix the Tcl error the warning names.
- **`single_unit` or `best_effort_hierarchy` has no effect:** the frontend is not `slang`. Set `frontend: slang` or remove the option.
- **`abc-args` has no effect on a Liberty-mapped run:** set `abc-script` to change the mapping script; keep `abc-args` for unmapped runs.
- **`tool_overrides.yosys` unknown key ignored:** override keys are snake case; the message lists the accepted ones.
- **`cfg-synth-tools` openroad opts ignored:** a `yosys` entry exists, so the Yosys stage reads its opts. Move the named options to the `yosys` entry.
- **`tool_overrides` key ignored, or `tool_overrides.yosys.strategy` ignored:** a run reads only its own `tool:` key and `yosys`; set `strategy` under `tool_overrides.openroad`.
- **OpenROAD `read_verilog` fails with `STA-0171 ... syntax error`, or `dfflibmap` stops with `D latches are not supported`, on a design with latches:** Yosys could not map a latch to a library cell. Set `latch-map` on the synth platform; see [Map latches with the platform's latch map](#map-latches-with-the-platforms-latch-map).
- **OpenROAD synthesis requires LEF files:** set `tech-lef` and `macro-lef` on the `cfg-pdks` entry, or `lef-paths` on the run.
- **OpenROAD synthesis requires a mapped library:** set `platform:` on the run and define the matching `cfg-synth-platforms` entry.
- **`phys-model.json` has no per-module breakdown:** Yosys wrote no readable `stat -json`. The run still passes, but `rb phys module` has no rows for it.
- **Previous run's module rows could not be withdrawn:** the run stops rather than leave stale rows over cleared reports. Fix the error the message names (for example a locked or unwritable artefact directory) and rerun.
