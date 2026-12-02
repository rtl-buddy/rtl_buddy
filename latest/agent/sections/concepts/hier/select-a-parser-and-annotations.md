## Select a parser and annotations

Pass `--frontend slang` for SystemVerilog the default parser cannot elaborate. `--frontend kythe` is the default parser plus the cross-reference index; with `rb hier --format json` it adds an `xref` block to the output. The renderer validates frontend names.

Domain overlays are JSON maps keyed by hierarchical instance path:

```bash
rb hier demo_top --format dot --clock-legend | dot -Tsvg -o clocks.svg
rb hier demo_top --format dot --rdc-annotations resets.json | dot -Tsvg -o resets.svg
```

rtl_buddy resolves annotation paths from the current directory and checks that the files exist before starting the renderer. `--clock-legend` applies only to DOT output.
