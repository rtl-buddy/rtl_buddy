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
| `filelist-modes` | Optional | Filelist entries per builder mode, compiled for every testbench in that mode only. See [Per-mode compile inputs](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#per-mode-compile-inputs) |
| `compile` | Optional | This suite's whole-job dispatch compile reservation: `cpus`, `mem`, quoted `time`, `parallel`, `split-verilate`, a `verilate` sub-block, and a [`modes`](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#per-mode-reservations) sub-block. See below |
| `preproc-sets-plusdefines` | Default true | Suite default for the test field of the same name |

`compile-opts` maps a simulator family (`verilator`, `vcs`, `icarus`, `xezim`, or a builder's `simulator-family`) to options for every test in the suite:

```yaml
compile-opts:
  verilator: "-MAKEFLAGS OPT_FAST=-O0"
  vcs: [-kdb]
```

A string splits on whitespace as `compile-time` does; a list is taken token by token. Only the family of the builder doing the compile applies, so `--builder vcs` on the suite above passes no Verilator option. The options come after the builder mode's, get the same expansion (see [Simulator builders](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#simulator-builders)), and are part of the compile command, so they are part of the shared-build key. Use them for a choice that belongs to one suite, such as a lower optimisation level for a testbench whose generated code is slow to compile and quick to run; keep project-wide options in `cfg-rtl-builder`.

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
| `filelist-modes` | Optional | Filelist entries per builder mode, compiled for this testbench in that mode only. See [Per-mode compile inputs](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#per-mode-compile-inputs) |
| `resources` | Optional | Dispatch `cpus`, `mem`, and quoted `time`, plus a [`modes`](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#per-mode-reservations) sub-block. Inherited by tests |
| `compile` | Optional | This testbench's per-build dispatch compile reservation. See below |
| `toplevel` | Required for cocotb and SystemC, optional otherwise | Module the compile elaborates from. Not defaulted to `name`. See [Elaboration top](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#elaboration-top) |
| `cocotb.module` | Required for cocotb | Python module name or list, passed as `COCOTB_TEST_MODULES` |

### Compile reservations

Reservations inherit field by field from `cfg-dispatch.resources`, then `cfg-dispatch.compile`, then the suite's top-level `compile:`. A testbench can override that value for its own builds using `cpus`, `mem`, quoted `time`, `verilate:`, and [`modes:`](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#per-mode-reservations). A simulation job planned to compile its own inputs takes the greater of its simulation and compile values field by field. A fallback compile after a shared build goes missing uses the original simulation reservation.

For a build job, aggregate only the builds for selected tests and apply the suite's reservation as the floor. Each phase of a split build aggregates separately.

- **CPU:** largest per-build request times `compile.parallel`, with the multiplier capped at the planned test count. A direct `--cpus-per-task` override removes the CPU floor.
- **Memory:** sum the largest requests up to `compile.parallel`. If any selected testbench supplies its own memory, treat suite memory as the per-build default. Otherwise suite memory covers the whole job. For example, a 256G build alongside an 8G build needs 264G with two concurrent builds.
- **Time:** queue builds with per-testbench times in plan order on `compile.parallel` workers and reserve enough time for the last of those builds to finish.

A test whose `preproc` may set plusdefines is planned as a distinct build. Use `preproc-sets-plusdefines: false` if the hook only writes stimulus. Changing reservations leaves the build key unchanged. See [setting compile resources](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/dispatch/#set-compile-resources-per-suite-and-testbench) for when to override the defaults.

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
| `resources` | Optional | Per-test dispatch reservation layered over testbench and root defaults; quote `time`. A [`modes`](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#per-mode-reservations) sub-block is the most specific such layer |
| `assertions` | Default false | Enables Verilator `--assert` and user coverage, and counts failed assertions and `$error` reports into the Assertions column. xezim checks SVA without a flag, so only the count applies there. Other builders warn and ignore it |
| `xfail` / `xfail_strict` | Default false | [Expected-failure handling](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/expected-failures/#choose-strictness) |
| `xfail_match` | Optional regex | The failure an `xfail`/`xfail_strict` marker expects; a `FAIL` that does not match stays `FAIL`. Requires a marker |
| `xfail_stage` | Optional; only `compile` | The expected failure is the compile: a compile failure whose first error line matches `xfail_match` is `XFAIL`, and a compile that succeeds is `XPASS`. Requires a marker and `xfail_match`. See [Expect a compile failure](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/expected-failures/#expect-a-compile-failure) |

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

The entries are compile inputs of that mode's build only, so they are in that mode's shared-build key and in no other's: adding a `cov` entry leaves the `reg` build and its key unchanged. Entries are not keyed by simulator family, so a mode that more than one builder defines passes them to each; name a Verilator-only file under a mode only Verilator builders use. Options per mode go in [`compile-opts`](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#testsyaml) instead. Tools that read a testbench's sources without compiling it, such as the hierarchy view and the waveform source resolver, read only `filelist`.

### Elaboration top

<a id="pinning-the-elaboration-top"></a>

A testbench `toplevel:` roots the compile at that module. It is passed as Verilator `--top-module`, VCS `-top`, or Icarus and xezim `-s`, and to cocotb as `COCOTB_TOPLEVEL`. Other simulator families get no top flag. It is not defaulted to the testbench `name`, which is a config label rather than a module.

- Without `toplevel:`, the simulator elects a top from filelist order. Verilator takes the first ordinary (non-`-v`) entry, so recomposing a model filelist renames the model and every emitted C++ file, and an ordinary input carrying a module nothing instantiates fails the build with `MULTITOP`.
- With `toplevel:`, a testbench missing from the composed filelist fails at compile.
- For a plain SystemVerilog testbench, `toplevel:` names the testbench, not the DUT it instantiates. A `toplevel:` that points at the DUT compiles and runs but reports `NA`; see [Known Issues](https://rtl-buddy.github.io/rtl_buddy/latest/known-issues/).
- A top pinned in the builder's `compile-time` opts wins, in any spelling the family accepts. Verilator takes `--top-module`, `-top-module`, `--top`, and `-top`, and Icarus and xezim accept the module glued to the flag (`-stb`). A disagreement logs `compile.toplevel_conflict` once per run, naming both tops. SystemC and cocotb follow the same rule.
- The flag is part of the compile fingerprint, so two testbenches over one model with different `toplevel:` values do not share a build.

### cocotb, hooks, and command root

Cocotb supports Verilator, Icarus, xezim, and VCS. `cocotb` must be installed and `cocotb-config` available. An unsupported family or a missing `toplevel` is fatal. rtl_buddy reads `cocotb_results.xml`, so cocotb tests do not need PASS/FAIL console markers.

Hooks receive the paths and variables documented in [Test plugins](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/plugins/). Generated outputs, logs, and artefacts use the directory containing `tests.yaml` as the command root. The invocation cwd does not change YAML path meaning.
