## Drive the hub from the CLI

Send an action to a running hub from a terminal or script. Use `state` to inspect the current selection before you change it.

```bash
rb hub send state
rb hub send capture --out schematic.png --format png
```

All verbs and arguments are in the [CLI reference](https://rtl-buddy.github.io/rtl_buddy/latest/reference/cli/#hub-send).

The hub remembers the latest selection and the latest graph, coverage, and physical focus. A focus sent before its app opens is delivered when the app connects. If an action exits non-zero, check the hub error for an unknown ID, a disconnected target, or a Surfer rejection.
