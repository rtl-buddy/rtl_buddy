## Troubleshooting

Each entry is a console message and the action it calls for.

- **`static-functions` finding, run fails:** add `automatic` to the listed declarations, or set `static-functions: warn|allow`.
- **`multiple conflicting drivers` warning(s), run fails:** fix the design so each net has one driver style, or set `conflicting-drivers: allow`.
- **Interface instance could not be bound:** use `frontend: slang`, or accept the fallback with `unresolved-interfaces: warn|allow`.
- **Yosys or OpenROAD was killed by SIGKILL, log ends without an error:** the out-of-memory killer or the batch scheduler's memory or time limit usually stopped it. Check the scheduler's record of the job, then raise its memory or run on a larger host.
- **Yosys stops after ABC, `output.blif` written, no netlist:** set `abc-persistent: false`; see [Run ABC in batch mode](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/synthesis/#run-abc-in-batch-mode).
- **multi-clock SDC, abc constraint set to minimum:** use `tool: openroad` for multi-clock timing, or split into one run per clock domain.
- **no `create_clock` found, `create_clock -period` did not evaluate, or `create_clock` is inside a body the tokenizer does not evaluate:** ABC runs unconstrained or skips that clock. Add a literal clock or restore the `tcl` reader.
- **no Tcl interpreter is reachable, or Tcl refused a line:** the tokenizer reader is in use, so `$variables`, `[expr]`, loops and procs stay unevaluated. Install tkinter, or fix the Tcl error the warning names.
- **`single_unit` or `best_effort_hierarchy` has no effect:** the frontend is not `slang`. Set `frontend: slang` or remove the option.
- **`abc-args` has no effect on a Liberty-mapped run:** set `abc-script` to change the mapping script; keep `abc-args` for unmapped runs.
- **`tool_overrides.yosys` unknown key ignored:** override keys are snake case; the message lists the accepted ones.
- **`cfg-synth-tools` openroad opts ignored:** a `yosys` entry exists, so the Yosys stage reads its opts. Move the named options to the `yosys` entry.
- **`tool_overrides` key ignored, or `tool_overrides.yosys.strategy` ignored:** a run reads only its own `tool:` key and `yosys`; set `strategy` under `tool_overrides.openroad`.
- **OpenROAD `read_verilog` fails with `STA-0171 ... syntax error`, or `dfflibmap` stops with `D latches are not supported`, on a design with latches:** Yosys could not map a latch to a library cell. Set `latch-map` on the synth platform; see [Map latches with the platform's latch map](https://rtl-buddy.github.io/rtl_buddy/dev/concepts/synthesis/#map-latches-with-the-platforms-latch-map).
- **OpenROAD synthesis requires LEF files:** set `tech-lef` and `macro-lef` on the `cfg-pdks` entry, or `lef-paths` on the run.
- **OpenROAD synthesis requires a mapped library:** set `platform:` on the run and define the matching `cfg-synth-platforms` entry.
- **`phys-model.json` has no per-module breakdown:** Yosys wrote no readable `stat -json`. The run still passes, but `rb phys module` has no rows for it.
- **Previous run's module rows could not be withdrawn:** the run stops rather than leave stale rows over cleared reports. Fix the error the message names (for example a locked or unwritable artefact directory) and rerun.
