## Interrupted runs: warn, cancel, adopt

If the submitting process dies, Slurm jobs may keep running. Use the same artefact tree and add one of these options to the next Slurm command.

| Policy | What it does |
| --- | --- |
| `--orphans warn` (default) | Lists live jobs and submits a fresh run. |
| `--orphans cancel` | Cancels the previous jobs before submitting. If cancellation fails, cancel the reported IDs before rerunning. |
| `--orphans adopt` | Collects the results from one matching interrupted run without submitting more jobs. |

Adoption needs the same tests, seeds, build settings and reservations. A fresh random-seed run can't adopt its previous jobs. A compile-only run can be adopted by another compile-only run.

An orphaned coverage job can still write to `cov_dir/`. If only the coverage job survived, choose `warn` to wait for it or `cancel` to stop it. Adoption requires an interrupted test run. Check other run tags and local reruns yourself, because they can share that output directory. See [Orphaned jobs](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#orphaned-jobs).
