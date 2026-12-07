## Tag job names for one caller

When CI shares a Slurm account with developers, use a job tag to find the pipeline's Slurm jobs:

```bash
RTL_BUDDY_JOB_TAG=ci-1234-1 rb regression --dispatch slurm
squeue --me --noheader --format='%i %j' | grep ' ci-1234-1:'
```

Use 1 to 64 letters, digits, dots, underscores, or hyphens. A [run tag](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/execution-context/#namespace-concurrent-runs) changes artefact paths. A job tag changes names in the scheduler. A custom `--job-name` replaces the tag on simulation jobs.
