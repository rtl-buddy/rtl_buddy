## How the SDC is read

Run `rb tool-check` and look under `In-process readers`. The `tcl` reader evaluates variables, expressions, and Tcl bodies in a safe interpreter. The `tokenizer` fallback reads literal commands and leaves periods such as `$p` or `[expr ...]` unevaluated. Install Python with `tkinter` to use the Tcl reader. Set `RTL_BUDDY_CONSTRAINT_READER=tokenizer` to force the fallback or `=tcl` to require the interpreter.

The readers normally work on syntax alone. They leave design collections such as `get_ports` and `get_cells` for the design tool to resolve. The Tcl reader cannot run shell commands. Only the synthesis clock-period reader follows `source` and evaluates Tcl path helpers.

For ABC's delay target, synthesis follows `source` from the calling file's directory, then the working directory. Sourced files share the caller's Tcl variables and procedures. The tokenizer follows literal paths only. Look for `constraints.source_unreadable` if an include is missing.

On a Tcl retry, object queries return names. `get_full_name`, `get_name`, and `get_object_name` return the given name. The `period` property works for clocks created by the SDC that `get_clocks` returns. For a generated clock, name an SDC-defined `-master_clock` and use `-divide_by`, `-multiply_by`, or `-combinational`. The reader cannot resolve periods from `-edges` or arbitrary design properties.

On retry, `constraints.tcl_checks_skipped` counts design checks raised with `error`, `throw`, or `return -code error`. `constraints.tcl_statement_skipped` names other skipped commands. Earlier work in the file is kept. A `source` loop, unclosed statement, or reader limit stops the read with `constraints.tcl_error`.

If ABC has no clock period, start with `synth.sdc_no_clock`. `synth.sdc_period_unevaluated` names a non-numeric period. `synth.sdc_clock_unread` points to a clock command the reader could not reach. Fix the expression or supply a literal period.
