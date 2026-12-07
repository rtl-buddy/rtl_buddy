## Optional binaries

A tool may list `Optional binaries (not required; not detected as this tool)` and describe what each adds to the workflow. These binaries leave the tool’s status unchanged. For example, a host with only `scontrol` still reports Slurm as `missing`.

Slurm's `scontrol` is the main case:

- Without it, dispatch cannot read the cluster's array limits. Set `cfg-dispatch.max-array-size` and, if the cluster caps tasks per array lower, `cfg-dispatch.max-array-tasks`.
- Without `scontrol update`, simulation jobs wait for the whole build job instead of starting as soon as their build finishes. The call runs on the compute node, so a passing check on the submit host does not prove it works there.
