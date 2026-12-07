## Split verilation from the C++ build

Verilator first translates RTL to C++, then builds the executable. Slurm gives these phases separate jobs by default. Tune `compile.verilate.mem` when translation runs out of memory. Use `compile` for the C++ build and set `compile.cpus` to match the threads each build uses, before the `parallel` multiplier.

Set `compile.split-verilate: false` if you want one build job. If the log says `compile.build_phase_fallback`, that build ran both phases in its build job.

With `scontrol` available on the build node, a completed build can release its simulations while the remaining builds continue. If you need your own Slurm dependency to hold simulations, set it in `sbatch-args`. See [`sbatch-args` behavior](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#sbatch-args-behavior).
