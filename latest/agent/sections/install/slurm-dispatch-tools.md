## Slurm dispatch tools

To run tests in parallel on one machine, use `--dispatch local-parallel`. To send jobs to a Slurm cluster, use `--dispatch slurm` with `sbatch`, `squeue`, and `scancel` on the machine where you submit jobs. Add these tools if your cluster provides them.

- `sacct` supplies past job usage so RTL Buddy can suggest resource settings.
- `scontrol` tells RTL Buddy the cluster's job array limits. If RTL Buddy cannot read those limits, set `cfg-dispatch.max-array-size` and, if your cluster sets a lower limit on tasks per array, `cfg-dispatch.max-array-tasks`.

Make `scontrol` available to the build on the compute node as well. It lets each set of simulation jobs start when its build is ready. See [Parallel dispatch](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/dispatch/#meet-the-slurm-requirements).
