## Run the checks on Slurm

Full-chip DRC can take hours and many CPUs. `--dispatch slurm` submits one job per check through the project's `cfg-dispatch` and waits for them all:

```bash
rb signoff chip --dispatch slurm
```

Each job's reservation comes from built-in defaults, then `cfg-dispatch.resources`, then the run's `resources:`, then `resources.checks.<check>`, field by field. A `resources.checks` key that names no check the PDK or the run configures is a configuration error. A run without `resources:` warns that its checks get the dispatch defaults.

```yaml
    resources:
      cpus: 2
      mem: 4G
      time: "01:00:00"
      checks:
        klayout-drc: {cpus: 16, mem: 32G, time: "06:00:00"}
        lvs: {mem: 16G}
```

A check sees the CPUs of its job and passes their count to `cpus-define` and `{cpus}`. Scheduler logs go to `artefacts/<run>/dispatch/<check>.slurm.log`, and rtl_buddy's own log for the job to `<check>.rtl_buddy.log`. A job that ends without a `check.json`, for example one killed for time or memory, makes that check `ERROR` with stage `dispatch` and names the log. Interrupting `rb signoff` cancels the jobs it submitted.
