## Monitor and stop a run

Watch the console for submitted job IDs, progress, and cancellation or timeout messages. Use the printed `squeue` command if a run reaches `max-wait`. On timeout or Ctrl-C, RTL Buddy attempts to cancel outstanding jobs. If jobs survive, the log names them. A process killed before it can cancel jobs can leave them running.

| What to inspect | Where to look |
| --- | --- |
| Submission and collection | Suite `rtl_buddy.log` |
| Simulation worker and scheduler output | `artefacts/<test>/dispatch/rtl_buddy-<tag>.log` plus `slurm-<tag>.log` or `local-parallel-<tag>.log` |
| Build or translation worker | `artefacts/.dispatch/build-rtl_buddy-*.log` or `verilate-rtl_buddy-*.log` |

In the simulation paths, `<tag>` is the run ID or `single`. With [`--run-tag`](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/execution-context/#namespace-concurrent-runs), look under `artefacts/.runs/<name>/`. Runs with several test configs in one directory can also have suite-specific subdirectories in `.dispatch/`.
