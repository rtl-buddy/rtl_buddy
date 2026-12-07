## Attach an outcome

The outcome gives terminal status, metrics, their directions and units, and artefact paths:

```json
{
  "status": "success",
  "metrics": {
    "routed": true,
    "wns_ns": -0.21,
    "lut_pct": 71.4,
    "wall_clock_s": 900
  },
  "metric_meta": {
    "wns_ns": {"direction": "max", "unit": "ns"},
    "lut_pct": {"direction": "min", "unit": "%"}
  },
  "artifacts": ["post_route.dcp", "timing_summary.rpt"]
}
```

Metrics are numbers or booleans. Give each number you want to optimize a direction in `metric_meta`. In the example, higher slack is better, so `wns_ns` uses `max`. Lower LUT utilization is better, so `lut_pct` uses `min`. The frontier compares only numeric metrics with a direction. Other metrics remain in the record for reporting and comparison.
