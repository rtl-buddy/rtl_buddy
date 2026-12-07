## Simulation jobs reuse the build stamp

If Slurm compiled the design but a simulation gets `compile.build_stamp_rejected`, compare the build inputs on both nodes. A hook that writes different bytes on the simulation node can cause the failure. See [Troubleshoot builds](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/dispatch/#troubleshoot-builds) for the error and recovery steps.
