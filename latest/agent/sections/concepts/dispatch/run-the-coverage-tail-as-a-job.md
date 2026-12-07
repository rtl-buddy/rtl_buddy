## Run the coverage tail as a job

On Slurm, RTL Buddy submits coverage merging and report generation after the simulations finish. A run with only a manifest to write stays in the submitting process. Without Slurm, run on a host with enough memory for the merge.

Size the Slurm job with `cfg-dispatch.coverage`. Check `cov_dir/` for the reports and `artefacts/.dispatch/coverage/` for the job logs. See [Read a failed merge](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/coverage/#read-a-failed-merge) for which memory or timeout setting to change.
