## Configure model outputs

In `models.yaml`, set where to keep the bundle manifest and where to write the generated monitor.

```yaml
models:
  - name: soc_top
    filelist: [-F soc_top.f]
    axi_bundles: axi-bundles.yaml
    axi_monitor_out: ../verif/soc_top/gen/axi_perf_mon.sv
```

Paths are relative to `models.yaml`. `discover` writes the manifest for `gen-monitor` and `run`. `gen-monitor` writes the monitor at `axi_monitor_out`. If a command needs a missing field, its error names the step that supplies it.
