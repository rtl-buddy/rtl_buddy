## Run on one host

From a project with a regression configured, run:

```bash
rb regression --dispatch local-parallel -j 4
```

Read the usual regression results when the run finishes. If a build fails, open the test's `compile.log`. Tests that share a build compile once. A simulation waits for its suite's build job to finish if the suite has one.

`-j` limits concurrent jobs across all suites. Choose a number whose heaviest jobs fit in your machine's memory. The local pool doesn't enforce Slurm reservations. Press Ctrl-C to stop the run and its children.
