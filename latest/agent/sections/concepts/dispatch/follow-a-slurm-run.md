## Follow a Slurm run

```bash
rb regression --dispatch slurm
rb randtest my_test 500 --dispatch slurm
rb test smoke reset_error --dispatch slurm
```

The terminal prints job IDs. Each suite builds once per distinct set of compile inputs. Slurm groups simulations with matching reservations into arrays, which are groups of jobs the scheduler manages together. A compile failure marks the tests that need that build as failed and leaves unrelated builds running. A compile failure and a scheduler failure both report `FAIL`. Check `fail_stage` in the result for `compile` or `dispatch` and read the corresponding log.

Start with the final results table, just as you would for a local run. If a job has no result or stalls in the queue, see [Monitor and stop a run](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/dispatch/#monitor-and-stop-a-run).
