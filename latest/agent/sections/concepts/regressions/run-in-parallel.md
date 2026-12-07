## Run in parallel

The default `--dispatch local` runs tests sequentially in the current process. For parallel execution:

```bash
rb regression --dispatch local-parallel -j 4
rb regression --dispatch slurm
```

- Parallel dispatch shares compiled builds. See [Parallel Dispatch](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/dispatch/#split-verilation-from-the-c-build) to size Verilator and C++ build jobs separately.
- `local-parallel` uses subprocesses on the current host and needs no scheduler. It cannot enforce `resources:` reservations or collect usage telemetry.
- Slurm needs a Linux submit host, Slurm client commands and a filesystem shared with the compute nodes.

See [Parallel Dispatch](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/dispatch/) for cluster configuration, resources, failure recovery and job accounting.
