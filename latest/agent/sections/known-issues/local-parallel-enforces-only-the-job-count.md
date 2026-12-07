## local-parallel enforces only the job count

If the submitting process was killed with `SIGKILL`, its `rb _test-job` children can keep running. Find and stop them before rerunning. If concurrent tests use too much memory, [lower the local job count](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/dispatch/#run-on-one-host).
