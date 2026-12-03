## Declare an experiment

List the settings you changed in `knobs`. Save the full set of settings in `config_snapshot` so you can reproduce the result. If you started from another experiment, name it as `parent`. For a first experiment, omit `parent` and start from your design's current settings.

```json
{
  "parent": "exp-0002",
  "hypothesis": "Reducing FIFO depth should improve delay without increasing LUT use.",
  "knobs": [
    {
      "name": "fifo_depth",
      "from": 6,
      "to": 2,
      "layer": "flow",
      "rationale": "The previous unroll change exhausted the source-level delay improvement."
    }
  ],
  "config_snapshot": {
    "fifo_depth": 2,
    "unroll_factor": 1,
    "place.directive": "default"
  },
  "provenance": {
    "tools": [{"name": "vivado", "version": "2022.1"}],
    "agent": "timing-search"
  }
}
```

Write a hypothesis you can check against the measured result. Tie each knob's rationale to an earlier result or observation. Knob values are JSON scalars, and the optional `layer` is `source`, `flow` or `impl`.
