## Synthesize hard macros

For each hard macro:

1. Add its physical LEF to `lef-paths`.
2. Add its timing Liberty to `lib-paths`.
3. Provide a port-only `(* blackbox *)` RTL declaration for the frontend.

With both files supplied, the OpenROAD stage keeps the macro's area and timing arcs. Without them rtl_buddy generates a port-only stub, and the reported PPA does not represent the macro.

When the macro lacks a master, inspect the generated Verilog-2001 declaration in `artefacts/<run>/or_<file name>`. It uses elaborated port widths and contains only instantiated blackboxes. A parameterized blackbox gets one declaration. If an instance overrides its parameters, supply both library views or use the defaults. [Known Issues](https://rtl-buddy.github.io/rtl_buddy/latest/known-issues/#an-overridden-blackbox-needs-a-lef-and-liberty-master-under-openroad)
