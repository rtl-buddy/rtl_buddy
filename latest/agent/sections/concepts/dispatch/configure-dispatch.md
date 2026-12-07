## Configure dispatch

For example, set the partition and default simulation and compile reservations in `root_config.yaml`:

```yaml
cfg-dispatch:
  backend: slurm
  sbatch-args: [--partition=verif, --account=chip]
  resources: {cpus: 2, mem: 4G, time: "01:00:00"}
  compile: {cpus: 8, mem: 16G, time: "02:00:00"}
  max-jobs-per-array: 200
```

Quote every `time` value. The array throttle applies separately to each array, including when Slurm's [array-size limits](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#array-limits) split one group. See the [YAML reference](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#parallel-dispatch) for defaults and valid fields.
