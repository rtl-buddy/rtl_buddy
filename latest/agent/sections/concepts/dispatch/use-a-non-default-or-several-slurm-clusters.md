## Use a non-default or several Slurm clusters

Select a cluster with `-M name` in `sbatch-args` or with `SBATCH_CLUSTERS`. The submit arguments win. When you pass a list of clusters, their array limits may differ. Set [an array limit](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#array-limits) that works on any cluster Slurm can select.
