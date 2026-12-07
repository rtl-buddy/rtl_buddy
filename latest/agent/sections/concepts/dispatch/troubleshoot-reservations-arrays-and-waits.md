## Troubleshoot reservations, arrays, and waits

| Symptom | What to do |
| --- | --- |
| `OUT_OF_MEMORY` on Slurm or a local job exits 137 | On Slurm, raise the compile, translation, or test reservation named in the advice. For `local-parallel`, lower `-j`. |
| Slurm refuses an array | Check the site limit and set [`max-array-size` or `max-array-tasks`](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#array-limits). |
| `dispatch.submit_deferred` | The controller is temporarily refusing submissions. RTL Buddy retries for up to 30 minutes. Rerun after the controller accepts jobs if that window expires. |
| `dispatch.submit_unanswered` | The controller may have queued the job. Use the printed `squeue` command to check. If you find a leftover job, cancel it before rerunning. |
| `dispatch.wait_poll_failed` | Check the submit host and cluster connection. The run still treats those jobs as outstanding. |
| `dispatch.result_missing` | Inspect the job log and Slurm state for a kill, node failure, or failed dependency. A missing result counts as a failure. |
