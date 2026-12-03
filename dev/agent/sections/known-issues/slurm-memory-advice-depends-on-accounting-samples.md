## Slurm memory advice depends on accounting samples

If a short run produces no memory advice, check whether it finished within one task accounting interval. RTL Buddy requests one-second samples unless you set `--acctg-freq` in `sbatch-args`. Use representative runs that last long enough to measure their peak.
