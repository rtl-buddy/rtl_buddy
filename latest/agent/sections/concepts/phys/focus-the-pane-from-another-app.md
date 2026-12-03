## Focus the pane from another app

With the hub running, send a module or leaf instance to focus it in the pane.

```bash
rb hub send phys-focus module:sub --metric area
rb hub send phys-focus instance:u_sub/_64_
```

- An unprefixed target is an instance path. An instance target must name a leaf row; a subtree path (`match: prefix`) selects nothing, so send one of its children.
- The message names a target and a metric, never a run, so it applies to the run the pane shows. The hub replays the latest focus when the pane opens.
- Clicking a module broadcasts `graph_focus` and clicking an instance broadcasts `selection_changed`, which the schematic follows.

If a selection fails to highlight the schematic, open `/sch` on the synthesis `top:`. Both panes need the same hierarchy, and a testbench around the design changes instance paths. [Known Issues](https://rtl-buddy.github.io/rtl_buddy/latest/known-issues/#phys-pane-and-schematic-selections-cross-only-within-one-hierarchy)
