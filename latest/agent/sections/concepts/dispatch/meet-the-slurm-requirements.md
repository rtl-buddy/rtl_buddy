## Meet the Slurm requirements

Run `rb tool-check --explain slurm` from the submit host. Make `sbatch`, `squeue`, and `scancel` available there. Use `sacct` for accounting and reservation advice. Put `scontrol` on the submit host to read array limits and on the build nodes to let simulations start as their builds finish.

Use shared storage. The project, tools, Python environment, and artefacts must be accessible at the same absolute paths on the submit and compute hosts. Workers use the Python interpreter that started the run.
