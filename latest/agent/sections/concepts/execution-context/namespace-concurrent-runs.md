## Namespace concurrent runs

To run the same suite twice at once, give each run a different `--run-tag`. The tag puts its outputs under `artefacts/.runs/<tag>/`. The example runs one regression with each simulator. You can also give each P&R variant its own tag. [Concurrent P&R runs](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr/#run-several-pr-calls-at-once)

```bash
rb -B verilator regression --run-tag verilator &
rb -B icarus regression --run-tag icarus &
wait
rb graph results --run-tag verilator
rb graph results --run-tag icarus
```

See the [CLI reference](https://rtl-buddy.github.io/rtl_buddy/latest/reference/cli/) for commands that accept `--run-tag`. [Run-tag caveats](https://rtl-buddy.github.io/rtl_buddy/latest/known-issues/#--run-tag-covers-the-test-and-pr-flows-not-every-reader) apply when reading outputs from a tagged run.

| Path | Without `--run-tag` | With `--run-tag sim-a` |
| --- | --- | --- |
| Per-test artefacts | `<suite>/artefacts/<test>[/run-NNNN]` | `<suite>/artefacts/.runs/sim-a/<test>[/run-NNNN]` |
| Result envelope | `<suite>/artefacts/<test>/result.json` | `<suite>/artefacts/.runs/sim-a/<test>/result.json` |
| Tree lock | `<suite>/artefacts/.rtl-buddy.lock` | `<suite>/artefacts/.runs/sim-a/.rtl-buddy.lock` |
| Command log | `<command_root>/rtl_buddy.log` | `<suite>/artefacts/.runs/sim-a/rtl_buddy.log` |
| Dispatch head outputs | `<suite>/artefacts/.dispatch/` | `<suite>/artefacts/.runs/sim-a/.dispatch/` |
| Results overlay | `<root>/artefacts/graph/results-overlay.json` | `<root>/artefacts/.runs/sim-a/graph/results-overlay.json` |
| Shared builds | `<suite>/artefacts/.shared-builds/` | unchanged, shared across tags |
| `graph.json` | `<root>/artefacts/graph/graph.json` | unchanged, not per-run |

- A tag is one path segment of letters, digits, `.`, `_` and `-`, at most 64 characters. `.`, `..` and anything containing a path separator are rejected before any directory is created.
- Shared builds stay shared. The build key includes the toolchain executable, so two simulators get separate `obj_dir`s, and two tags compiling the same thing reuse one build.
- Under a tag the compile runs one directory deeper, so a relative path in a builder mode's `compile-time` opts names a different file. Write project files as `${RTL_BUDDY_PROJECT_ROOT}/design/waive.vlt`; see [Simulator builders](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#simulator-builders).
