## Read the model a run produced

After running synthesis or power analysis, open its summary from the project root.

```bash
rb phys summary
```

Look for the design totals and the rankings by cell count and power. If no manifest was found, run `rb synth` or `rb power` on your design, or point `rb phys` at an existing run directory.

These runs write `phys-model.json` and `phys-manifest.json` into the run’s artefact directory or the directory selected by the power run’s `phys-run:`. By default, `rb phys` reads the newest manifest under the project root. Automatic discovery and `rb phys runs` skip `artefacts/.runs/`. To inspect a run made with `rb power --run-tag`, pass `--phys-dir <power-dir>/artefacts/.runs/<tag>/<run>`. [Read a tagged P&R run](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/power/#read-a-tagged-pr-run)

Narrow the result to one module, instance, or run, or choose which rankings to print.

```bash
rb phys summary --limit 0 --instances-limit none
rb phys module sub
rb phys instance u_sub
rb phys summary --phys-dir verif/blk/artefacts/nightly
```

- `summary` reports the run header, design totals, the heaviest modules by cell count and the hottest instances by total power. `--limit 0` shows every row. `--modules-limit` and `--instances-limit` override `--limit` for one ranking each and accept `none` to drop a ranking. A mapped design has hundreds of thousands of leaf instances, so `--limit 0 --instances-limit none` gives the full module table without them.
- `module` reports one module's cells and area, then its instances and their power. The name may be an RTL module (synthesis half) or a Liberty cell (power half); see [What the module join can answer](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/phys/#what-the-module-join-can-answer).
- `instance` reports one instance's power. A path that names a subtree lists the leaves under it, hottest first, and rolls them up. `u_sub.u_leaf` and `u_sub/u_leaf` name the same instance.

`--phys-dir` selects an artefact directory and `--manifest` names the manifest directly. RTL Buddy uses `--manifest` first, then `--phys-dir`, then automatic discovery.
