## Static-lifetime functions corrupt the netlist under the slang frontend

Calls to a module-level `function` or `task` without `automatic` can share argument storage under yosys-slang. The resulting netlist can have conflicting drivers or lose logic even when simulation passes. With the slang frontend, synthesis fails on declarations by default. Add `automatic`, or use `static-functions: warn` while correcting declarations. [Synthesis checks and scan limits](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/synthesis/#gate-static-lifetime-subroutines)
