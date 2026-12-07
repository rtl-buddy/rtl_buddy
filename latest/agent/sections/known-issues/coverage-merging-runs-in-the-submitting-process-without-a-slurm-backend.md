## Coverage merging runs in the submitting process without a Slurm backend

If local coverage merging fails due to memory, move the run to a host with more memory or use [the Slurm coverage job](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/dispatch/#run-the-coverage-tail-as-a-job). For a merge that stalls, set `cfg-coverage.merge-timeout`. See [Read a failed merge](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/coverage/#read-a-failed-merge) for logs and result codes.
