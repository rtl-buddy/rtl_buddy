## Read the model a run produced

After running synthesis or power analysis, open its summary from the project root.

```bash
rb phys summary
```

The summary shows design totals, modules ranked by cell count, and instances ranked by power. If it finds no manifest, run `rb synth` or `rb power`, or select an existing result with `--phys-dir`.

These runs write `phys-model.json` and `phys-manifest.json` into the run’s artefact directory or the directory selected by the power run’s `phys-run:`. By default, `rb phys` reads the newest manifest under the project root. Automatic discovery and `rb phys runs` skip `artefacts/.runs/`. To inspect a run made with `rb power --run-tag`, pass `--phys-dir <power-dir>/artefacts/.runs/<tag>/<run>`. [Read a tagged P&R run](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/power/#read-a-tagged-pr-run)

`--limit 0` shows every row. Use `--modules-limit` and `--instances-limit` to set a separate limit for each ranking. For a full module table without a long instance listing, pass `--limit 0 --instances-limit none`.

`--phys-dir` selects an artefact directory and `--manifest` names the manifest directly. RTL Buddy uses `--manifest` first, then `--phys-dir`, then automatic discovery.
