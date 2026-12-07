## Choose a backend

| Backend | Use it when |
| --- | --- |
| `local` | You want one job at a time in the calling process. This is the default. |
| `local-parallel` | You want several jobs on the current machine, limited by `-j` or `cfg-dispatch.jobs`. |
| `slurm` | You have a cluster and want scheduler reservations and per-array concurrency limits. |

Use `--dispatch` on `rb test` or `rb elab` to opt in. Regressions and randomized tests can take their default from [`cfg-dispatch.backend`](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#parallel-dispatch).

- Dispatch implies [`--share-build`](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/tests/#sharing-compiled-builds-across-tests).
- `rb pnr --dispatch slurm` runs each stage of a P&R run as a chained job, sized by the run's `resources:` over `cfg-dispatch.resources`. See [Dispatch the stages to Slurm](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr/#dispatch-the-stages-to-slurm).
