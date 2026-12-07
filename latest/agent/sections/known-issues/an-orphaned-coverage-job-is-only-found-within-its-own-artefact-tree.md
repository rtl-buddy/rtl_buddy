## An orphaned coverage job is only found within its own artefact tree

If coverage results change after your run finishes, check for a previous Slurm job named `rb:coverage`. A job from a different run tag or an untagged run can still write to the shared `cov_dir/`. Cancel it with `scancel` before rerunning. Local runs and `rb randtest -r` don't look for orphaned jobs. [Interrupted runs](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/dispatch/#interrupted-runs-warn-cancel-adopt)
