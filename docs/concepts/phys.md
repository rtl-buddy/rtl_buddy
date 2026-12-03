---
description: Find which modules use the most cells or area and which instances use the most power. Compare saved synthesis and power runs with `rb phys` or the hub.
---

# Physical Metrics

Use `rb phys` to find which modules take up the most area, which instances use the most power, or how two runs compare. It reads the saved results from `rb synth` and `rb power` without running the design tools or writing files. The hub shows the same results in its area and power view.

## Read the model a run produced

After running synthesis or power analysis, open its summary from the project root.

```bash
rb phys summary
```

Look for the design totals and the rankings by cell count and power. If no manifest was found, run `rb synth` or `rb power` on your design, or point `rb phys` at an existing run directory.

These runs write `phys-model.json` and `phys-manifest.json` into the run’s artefact directory or the directory selected by the power run’s `phys-run:`. By default, `rb phys` reads the newest manifest under the project root. Automatic discovery and `rb phys runs` skip `artefacts/.runs/`. To inspect a run made with `rb power --run-tag`, pass `--phys-dir <power-dir>/artefacts/.runs/<tag>/<run>`. [Read a tagged P&R run](power.md#read-a-tagged-pr-run)

Narrow the result to one module, instance, or run, or choose which rankings to print.

```bash
rb phys summary --limit 0 --instances-limit none
rb phys module sub
rb phys instance u_sub
rb phys summary --phys-dir verif/blk/artefacts/nightly
```

- `summary` reports the run header, design totals, the heaviest modules by cell count and the hottest instances by total power. `--limit 0` shows every row. `--modules-limit` and `--instances-limit` override `--limit` for one ranking each and accept `none` to drop a ranking. A mapped design has hundreds of thousands of leaf instances, so `--limit 0 --instances-limit none` gives the full module table without them.
- `module` reports one module's cells and area, then its instances and their power. The name may be an RTL module (synthesis half) or a Liberty cell (power half); see [What the module join can answer](#what-the-module-join-can-answer).
- `instance` reports one instance's power. A path that names a subtree lists the leaves under it, hottest first, and rolls them up. `u_sub.u_leaf` and `u_sub/u_leaf` name the same instance.

`--phys-dir` selects an artefact directory and `--manifest` names the manifest directly. RTL Buddy uses `--manifest` first, then `--phys-dir`, then automatic discovery.

## List the runs a project holds

To choose a run for a particular partition, corner, or activity input, list the saved runs from the project root. The newest appears first. Use `--limit 0` to see all runs.

```bash
rb phys runs
rb phys summary --phys-dir verif/blk/artefacts/nightly
```

Each row shows the run name and top, the backends, the power mode and activity source, a short identifier for the configuration, and when the run wrote its data. Runs under `artefacts/xplr/<exp-id>/` also show the `rb xplr` experiment. The row marked `*` is the one the other commands read by default.

The artefact directory of each run is printed under the table, ready to pass to `--phys-dir`. An unreadable manifest is listed with its error. A project with no physical artefacts lists nothing and exits 0.

## Tell two runs apart

Before comparing numbers, check that the runs used the settings and activity you intended. For models that lack these details, the fields show as not recorded.

- **Power mode and activity.** `rb power` records its mode (`static` or `dynamic`) and its activity source: `default`, `synthetic`, `saif` or `vcd`. For a trace it also records the path, sha256, the test that produced it (derived from the artefact layout) and the scope. For `synthetic` it records the toggle rate and duty. A trace re-captured under the same path has a different sha256 and counts as a different measurement.
- **Config fingerprint.** Both flows record the platform, effort, constraints file and its sha256, and a short digest of the effective tool options, for example `nangate45 · timing-opt · sdc a1b2c3d4 · opts 5655beea1f20`. The digest covers only settings the backend uses, so equivalent spellings match. Power runs also identify the netlist or routed database they measured.

## Read a model with only one half

Synthesis supplies cells and area by module in `modules`. Power analysis supplies power by instance in `instances`. To see both for the same top and netlist in one directory, set `phys-run: <synth run>` in `power.yaml` so power analysis saves its results beside that synthesis. The results can arrive in either order. [Pair the model with a synthesis run](power.md#pair-the-model-with-a-synthesis-run) · [Synthesis artefacts](synthesis.md#inspect-artefacts) · [Power artefacts](power.md#inspect-artefacts)

If you have only one set of results, the commands report what is available and name the command that produces the rest.

- The merge requires both halves to record the same netlist sha256. When it refuses, the power run warns and publishes its half alone; rerun the synthesis in that directory to pair them.
- A power half from a routed database (`netlist-source: pnr`) has no netlist to hash and cannot be paired. Synthesise, then rerun `rb power` on the netlist the synthesis wrote.
- `rb phys instance` needs the power half. Without it the verb exits 2 and points at `rb power`.

## What the module join can answer

To find the power used by one RTL block, query its instance path with `rb phys instance u_cpu`. This adds up the leaf instances under `u_cpu`. To find the power of all instances of a library cell, use `rb phys module DFF_X1`.

The two result sets use `module` differently. In synthesis it is the RTL module name. In power it is the Liberty cell type of a leaf instance, such as `DFF_X1` or `NAND2_X1`. The cell query reports every instance of the selected cell and its combined power.

If the module name exists only in synthesis, the console says so and leaves the power instance list empty. Query the block’s instance path to see its total. [Roll up a hierarchy](#roll-up-a-hierarchy) · [Known Issues](../known-issues.md#rb-phys-module-reports-no-power-for-an-rtl-module)

A name can exist in both namespaces, such as an RTL module called `DFF_X1`. `rb phys module` then lists both in `namespaces`, prints a collision note, and reports the module row and the cell instances without adding them together.

## Roll up a hierarchy

Use `rb phys instance <path>` to find a block’s power. The command adds the saved leaf values under that path when you query it.

- `match` is `exact` for a path that names a row and `prefix` for a subtree.
- A path that is both a row and a prefix of other rows rolls up to the row alone. The rows below it are listed and counted in `child_count` for navigation, and the console says they are not in the total.
- The rollup adds the four power columns only. The model has no per-cell area, so area comes from `rb phys module`.

## Browse the model in the hub

After a synthesis or power run, start the hub from the project root and open `/phy` at the printed URL.

```bash
rb hub start --serve-viewer
```

Pick a run and sort the modules or instances by the number you want to inspect. If the pane is empty, check that `rb phys runs` lists a run with a readable manifest.

- **Run dropdown.** Entries read `run · top · backends · mode (activity) · experiment`. The newest run is the default; choose the newest entry to return to following it. Hover shows the artefact directory and fingerprint.
- **Tables.** The pane ranks modules by cells or area and instances by leakage, dynamic or total power, and filters the instance table to a module when you click it. If the clicked name is an RTL module, nothing matches and the pane says so; if it is in both namespaces, the pane prints the collision note.
- **Large tables.** The instance table shows 500 rows at a time (`show more`, `show all`). Sorting, filtering and totals cover the whole set.
- **Totals.** `dynamic` is internal plus switching power, summed in the browser. The header shows the flow's own scraped total beside the sum of the rows and says when they disagree.

`GET /phy.json` returns the `rb phys summary` payload with every row plus the `rb phys runs` listing. Use `GET /phy.json?dir=<phys dir>` to select a run from a client. [Area and power pane](hub.md#synthpower-pane)

## Focus the pane from another app

With the hub running, send a module or leaf instance to focus it in the pane.

```bash
rb hub send phys-focus module:sub --metric area
rb hub send phys-focus instance:u_sub/_64_
```

- An unprefixed target is an instance path. An instance target must name a leaf row; a subtree path (`match: prefix`) selects nothing, so send one of its children.
- The message names a target and a metric, never a run, so it applies to the run the pane shows. The hub replays the latest focus when the pane opens.
- Clicking a module broadcasts `graph_focus` and clicking an instance broadcasts `selection_changed`, which the schematic follows.

If a selection fails to highlight the schematic, open `/sch` on the synthesis `top:`. Both panes need the same hierarchy, and a testbench around the design changes instance paths. [Known Issues](../known-issues.md#phys-pane-and-schematic-selections-cross-only-within-one-hierarchy)

## Paint the graph with physical heat

To see which parts of the design use the most area or power, open `/gph` and turn on `heat`. Cells and area come from synthesis, matched by module name. Power comes from the leaf values under every instance of that module, matched by instance path. The pane shows how many instances and rows it counted. [Physical Heat on the Graph](graph.md#physical-heat-on-the-graph)

The graph's run dropdown selects the same runs as this pane, and a `phys-focus` turns the overlay on.

## Machine output

`--machine` emits the payload the verb built, each with its own `schema_version`, the project-relative manifest and model paths, the run header and the artefact block.

- **Run identity.** The header carries `power_mode`, `power_activity`, `config` (`synth` and `power` fingerprints with a `summary`), and `xplr` (`{"id", "label"}` or `null`).
- **Halves.** `halves` and `missing_halves` report which halves the model has and which command fills each. `null` means not measured; `0` means measured zero.
- **Module join.** The `module` payload adds `namespaces` (`["rtl"]`, `["liberty"]` or both) and `instance_join`: `null`, or a sentence for the Liberty-cell limit or a name collision.
- **Runs.** `rb --machine phys runs` emits `count`, `limit` and `runs`, newest first. Each entry carries the listing's columns, `phys_dir` (pass it to `--phys-dir`), `manifest`, `newest` and `error`, which is set only for an unreadable manifest.

`--limit` truncates the machine payload as well as the table, and `--limit 0` asks for all rows. On `summary`, the `limits` block reports the limit each ranking used. A ranking set to `none` is an empty list, and `counts` still reports the rows the model holds (`null` means a missing half).

`module` carries `limit` and `instance_count`, and `instance` carries `limit` and `child_count`; these count rows that exist, not rows listed. `module`'s `power` and a prefix `instance`'s `rollup` always cover every row.

## Use phys from MCP

`rb mcp` exposes `phys_runs`, `phys_summary`, `phys_module` and `phys_instance`. They read files directly and need no EDA tool and no running hub. See [The MCP server](graph.md#the-mcp-server).

- `phys_runs` takes `limit` and is where the `phys_dir` for the other tools comes from.
- `phys_dir` and `manifest` are the tool arguments for `--phys-dir` and `--manifest`; a relative path resolves against the project root.
- All four take `limit` with the same default as the CLI flag (the head of the ranking); `0` returns every row. `phys_summary` also takes `modules_limit` and `instances_limit`, an integer or `"none"`.
- A `phys_focus` tool mirroring `rb hub send phys-focus` joins them when a live hub is discovered.

## Troubleshooting

- **`phys: no phys-manifest.json under <root>` or `in <dir>` (exit 2).** No run has published a model there. Run `rb synth` or `rb power`.
- **Unknown module or instance (exit 2).** The error lists close candidates.
- **`phys: cannot read <file>`, or a manifest or model refused by name.** The JSON is unreadable or has the wrong shape. Rerun the producer. A `null` half is valid.
- **`phys-model.json has no per-module breakdown` (synthesis) or `per-instance breakdown` (power).** The stat dump or instance report was missing. Totals are kept, but `rb phys module` or `instance` has nothing for that half. Rerun the flow.
- **`phys-model.json was not written`.** Publishing failed. Files in that directory belong to an earlier run.
- **`the previous run's module rows` or `per-instance rows could not be withdrawn`.** The run stops so stale rows are not left over new results. Fix the write error and rerun.
- **Power run warns that the halves cannot pair.** The netlist hashes differ or are missing. Rerun the synthesis and the power run against the same netlist.
