---
description: Configure and run SymbiYosys formal verification, choose a SystemVerilog frontend, check proof quality, and debug failures.
---

# Formal property verification

Use `rb fpv` to check a rule about your design, such as whether a full FIFO can accept another write. You supply the design, SystemVerilog properties, and any constraints on its inputs or starting state. SymbiYosys checks the modeled behavior and reports a verdict. If it finds a trace that violates the property, you can inspect that counterexample as a waveform.

## Install the formal toolchain

Install SymbiYosys (`sby`) and at least one solver. The [OSS CAD Suite](https://github.com/YosysHQ/oss-cad-suite-build/releases) includes Yosys, SymbiYosys, and solvers. For pinned builds on macOS and Linux, see [rtl-buddy-tools](https://github.com/rtl-buddy/rtl-buddy-tools).

If you install the tools separately, put `sby` and a solver such as Yices, Z3, Boolector, or ABC on `PATH`. Use `rb tool-check --explain sby` to check SymbiYosys and check the solver your run uses, for example `rb tool-check --explain yices`. To use a copy of SymbiYosys outside `PATH`, set its absolute path in `cfg-fpv-tools`.

## Configure `fpv.yaml`

Put one entry in `fpv.yaml` for each check you want to run. The example uses bounded model checking (`bmc`) to check the FIFO properties up to a depth of 32.

```yaml
rtl-buddy-filetype: fpv_config

verifications:
  - name: demo_fpv_fifo
    desc: FIFO safety properties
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

- Paths are relative to `fpv.yaml`.
- Choose `bmc` to check assertions up to `depth`, `prove` to try to establish that they hold without that bound, `cover` to look for a trace that reaches a condition, or `live` to check that an event eventually occurs.
- `top` defaults to the model's root module, `depth` to 20 and `engines` to `smtbmc yices`.
- `properties` may be omitted when assertions live in RTL under `` `ifdef FORMAL ``. Both frontends define `FORMAL`.

Other fields: `params` (parameter overrides), `tool_overrides` (`timeout`, `extra_args`), `frontend`, `coi` and `vacuity` toggles, `vacuity_engines`, `covers` for [spec traceability](spec-traceability.md), and `xfail` / `xfail_strict` for [expected failures](expected-failures.md). See [YAML formats](../reference/yaml.md) for the schema.

Project-wide tool settings go in `root_config.yaml`:

```yaml
cfg-fpv-tools:
  - name: sby
    tool: sby
    opts:
      timeout: 600
      extra-args: ""
      solver-versions:
        yices: "2.6.4"
        z3: "4.13.0"
```

`solver-versions` pins exact versions for `yices`, `z3`, `boolector`, `bitwuzla`, `btormc` and `abc`. A run fails before starting if any pin does not match, and lists every mismatch.

## Choose the SystemVerilog frontend

Use the simplest frontend that elaborates your properties.

| Frontend | Use when | Requirements and limits |
|---|---|---|
| `verilog` | Immediate assertions and simple concurrent assertions | Built into Yosys. Does not correctly support implications, sequence operators or compilation-unit `bind` |
| `slang` | `bind`, `\|->`, `\|=>`, sequences, or richer SystemVerilog | Needs the `yosys-slang` plugin, set by `cfg-fpv-tools[].opts.plugin-path` or `RTL_BUDDY_SLANG_PLUGIN` |

- For concurrent SVA under slang, use a build that lowers the constructs you need. The [rtl-buddy yosys-slang branch](https://github.com/rtl-buddy/yosys-slang/tree/rtl-buddy-sv-elab) supports the property flow: sequences (`##N`, `##[m:n]`, sequence `and`/`or`), `|->`, `|=>` and `disable iff`. Build it against the [rtl-buddy Yosys](synthesis.md#install-the-tools) you run. Loaded as a plugin, it replaces the slang frontend built into Yosys 0.71, which rejects several of these constructs.
- With slang, includes and macros inside `synthesis translate_off` regions must still resolve, because slang preprocesses those regions.
- Accepted constructs vary by build, and one rejected construct aborts the whole read. Probe your build one construct at a time before writing a large property set:

```systemverilog
module probe(input logic clk, a, b);
  a1: assert property (@(posedge clk) a |-> b);
  a2: assert property (@(posedge clk) $past(a) |-> b);
  a3: cover property (@(posedge clk) a && b);
endmodule
```

## Run formal verification

From the directory containing `fpv.yaml`, run `rb fpv`. From the project directory, pass `-c` to select the file, then name or list the checks. The last command runs a list of suites from a regression file.

```bash
rb fpv
rb fpv demo_fpv_fifo -c fpv/demo_fifo/fpv.yaml
rb fpv -c fpv/demo_fifo/fpv.yaml --list
rb fpv-regression -c fpv_regression.yaml -l 1000
```

Look for `PASS` in the summary. The table also shows the mode, depth, engines, per-engine results, runtime, and counterexample path. SymbiYosys reports verdict details per engine.

A `FAIL`, `UNKNOWN`, `ERROR`, or nonzero exit from SymbiYosys fails the run. In a regression, an entry above the selected level is `SKIP`.

In `mode: prove`, an `UNKNOWN` whose engine passed the base case and failed the induction step is graded as the proof's verdict, `induction failed: ...`: no counterexample within `depth`, but the property is not k-inductive. Any other `UNKNOWN`, a timeout or an `ERROR` is a tool failure.

## Check proof quality

After a run passes, check that the result covers the behavior you intended to verify. For example, a rule that says what must happen after a request can pass if the constraints prevent every request. Keep the default analyses on and check that the properties catch a deliberate mistake.

- The cone of influence (COI) tells you which design cells can affect an assertion. With `coi: true` (the default), the summary reports the fraction of those cells and counts assumptions that are disconnected from every assertion. A disconnected assumption has no effect on the checks, and a connected one may still be unnecessary. Missing Yosys or a failed analysis warns and leaves COI unavailable. The proof verdict stays the same.
- The vacuity check asks whether a rule's starting condition, its antecedent, can occur. RTL Buddy runs a cover for each single-line `|->` or `|=>` antecedent. An antecedent the cover does not reach is reported as vacuous. Missing results are unknown. This check is on by default for `bmc` and `prove`, and off for `cover` and `live`. Set `vacuity: false` to turn it off for a run.
- The vacuity covers run as a separate sby `cover` task. Set `vacuity_engines:` to choose its engines. The default is the `smtbmc` entries in `engines:` or, if there are none, `smtbmc yices`. This lets a run that uses `abc pdr` to prove properties run the covers with a different engine.
- **Negative check.** Mutate the RTL, or strengthen a property beyond the design guarantee, and confirm the expected assertion fails. [Mutation testing](mut.md) automates this across a suite.

## Debug `UNKNOWN` from `prove`

`bmc` checks behavior only to `depth`. `prove` uses k-induction, whose step may start from unreachable states. An `UNKNOWN` trace is either a real bug or a counterexample to induction.

1. Open the induction trace and decide whether its initial state is reachable.
2. Add invariants that exclude impossible predecessor states or relate pipeline stages.
3. Check environment assumptions: under-constrained ones create false failures, over-constrained ones hide bugs.
4. Raise `depth` only when the design needs more steps to become inductive. Depth-dependent proofs can break under design changes.

All assertions strengthen the induction hypothesis together, so a companion invariant can close another property.

## Constrain reset and keep covers reachable

For a stateful design without initialized registers, constrain reset at the initial cycle in `constraints`:

```systemverilog
module fpv_reset_pin(input logic clk, rst_n);
  logic f_init = 1'b1;
  always_ff @(posedge clk) f_init <= 1'b0;
  assume property (@(posedge clk) f_init |-> !rst_n);
endmodule

bind dut fpv_reset_pin u_reset_pin(.clk(clk), .rst_n(rst_n));
```

This uses `bind`, so it needs `frontend: slang`. If the constraint makes a cover's target states unreachable, put covers in a separate verification without it:

```yaml
- name: fifo_assertions
  constraints: reset_pin.sv
  properties: [fifo_asserts.sv]
- name: fifo_covers
  properties: [fifo_covers.sv]
```

Match `disable iff` polarity to the design reset; for an active-low reset use `disable iff (!rst_n)`.

## Avoid frontend-specific property failures

- Use packed checker storage for a variable index. A variable index into an unpacked array fails because the array elaborates as a memory.
- Check that `(* anyconst *)` produces an `$anyconst` cell in your frontend; some builds drop it. See [Known Issues](../known-issues.md#verify-that-anyconst-elaborates).
- Replace unsupported `$past` or `$stable` uses with explicit history registers.
- A slang `bind` can connect checker ports to DUT ports, interface members, internal nets and parameters. Pass checker parameters from the target scope instead of hard-coding them.

## Prove reduced configurations

When the full state space is impractical, use `params` to shrink a width or depth:

```yaml
verifications:
  - name: my_block_proof_k8
    desc: my_block proof at K=8
    tool: sby
    model: my_block
    top: my_block
    params:
      K: 8
    mode: bmc
    depth: 24
```

- Names must be identifiers. Values are integers, booleans, or strings holding verbatim SystemVerilog text, so a string parameter needs embedded quotes: `MODE: '"small"'`.
- Whitespace in values is rejected, as are YAML 1.1 boolean-like keys such as unquoted `on` or `off`.

A reduced proof covers only that configuration. Keep a full-size run at a feasible depth if the shipping configuration also needs it.

## Inspect artefacts and counterexamples

Start with `fpv.log` for a failing run. If the summary names a counterexample, open its trace to see which inputs and states reached the failure. Find both under `<fpv.yaml dir>/artefacts/<run>/`. See [Execution Context](execution-context.md) for how paths resolve.

| File | Contents |
|---|---|
| `fpv.log` | Full sby output |
| `fpv.sby` | Generated SymbiYosys configuration |
| `sby_workdir/status` | Overall verdict |
| `sby_workdir/engine_<N>/logfile.txt` | Engine log |
| `sby_workdir/engine_<N>/trace.vcd` | Counterexample, when produced |
| `vacuity.log`, `coi.log` | Vacuity and COI analyses |

Open the first counterexample in the configured Surfer:

```bash
rb wave-fpv demo_fpv_fifo
```

`-c` selects another `fpv.yaml` and `--surfer <name>` overrides platform routing. For sby modes and engines, see the [SymbiYosys reference](https://symbiyosys.readthedocs.io/en/latest/reference.html).

## Troubleshooting

| Symptom | Action |
|---|---|
| Run fails before starting and lists solver versions | Install the pinned versions or change `solver-versions` |
| `sby` not found | Put it on `PATH` or set its path in `cfg-fpv-tools` |
| `frontend: verilog` fails with no assert, assume or cover cells | The properties did not elaborate; switch to `frontend: slang` or simplify them |
| Warning that a user `+define+FORMAL` was dropped | Remove it. `FORMAL` is always defined |
| Warning that a define was dropped for whitespace | Remove whitespace from the define value |
| Warning that COI is unavailable | Install Yosys or read the error; the verdict is unaffected |
| The whole property read aborts | One construct is unsupported by the frontend build; probe constructs one at a time |
| `wave-fpv` errors | The verification has not run or produced no trace |
