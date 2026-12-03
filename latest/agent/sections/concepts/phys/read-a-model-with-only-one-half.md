## Read a model with only one half

Synthesis supplies cells and area by module in `modules`. Power analysis supplies power by instance in `instances`. To see both for the same top and netlist in one directory, set `phys-run: <synth run>` in `power.yaml` so power analysis saves its results beside that synthesis. The results can arrive in either order. [Pair the model with a synthesis run](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/power/#pair-the-model-with-a-synthesis-run) · [Synthesis artefacts](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/synthesis/#inspect-artefacts) · [Power artefacts](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/power/#inspect-artefacts)

If you have only one set of results, the commands report what is available and name the command that produces the rest.

- The merge requires both halves to record the same netlist sha256. When it refuses, the power run warns and publishes its half alone; rerun the synthesis in that directory to pair them.
- A power half from a routed database (`netlist-source: pnr`) has no netlist to hash and cannot be paired. Synthesise, then rerun `rb power` on the netlist the synthesis wrote.
- `rb phys instance` needs the power half. Without it the verb exits 2 and points at `rb power`.
