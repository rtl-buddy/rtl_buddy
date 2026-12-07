## Apply reservation advice

After a Slurm run with accounting, RTL Buddy suggests CPU, memory, or time changes. Apply the reported `edit_hint` and rerun with representative tests and seeds. Smoke-test usage may underestimate what a full regression needs. The hint names the setting that actually controls the reservation, including a builder mode or an [`sbatch-args` override](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#sbatch-args-behavior).

Fix increases first. If there's no CPU advice for a parallel build, try a representative run with `compile.parallel: 1` to size one build. Review VCS time limits with license waits in mind. An accounting interval longer than the run can also leave too little data for advice.

In machine output, read `payload.reservation_advice`. Each `edit_hint.file` is absolute and `edit_hint.path` is the controlling YAML field. An environment override uses `path: env` without a file. `phase` is `sim`, `compile+sim`, `compile`, or `verilate`. Inapplicable `reg_level`, `allocated`, `suggested_total`, and `aggregate_delta` are omitted. Findings have no `event` field. The log's `rightsize.summary` event counts increases and reductions. Enable `--debug` to log each finding. A CPU suggestion gives the whole-job count, so check the tasks and CPUs per task before applying it.

<details>
<summary>Examples of CPU advice when submit flags override a reservation</summary>

```
sbatch-args `--cpus-per-task=4` sets this job's cpu request, superseding
tests[name=wr_single].resources.cpus; change it there. Suggested value is
the whole-job cpu count.

`--ntasks=4` multiplies this job's cpu request: the generated --cpus-per-task
from tests[name=wr_single].resources.cpus still applies, so the request is 8
per task x 4 tasks. Suggested value is the whole-job cpu count — lower
tests[name=wr_single].resources.cpus, the task count in sbatch-args, or both;
no single one of them takes it.

sbatch-args supersedes tests[name=wr_single].resources.cpus: `--ntasks=4` and
`--cpus-per-task=2` set this job's cpu request together. Suggested value is the
whole-job cpu count — decompose it across them per sbatch's own precedence; no
single one of them takes it.
```

</details>
