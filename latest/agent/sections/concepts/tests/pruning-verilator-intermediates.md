## Pruning Verilator intermediates

Enable intermediate pruning when shared Verilator builds consume too much disk space and you only need their executable for later simulations:

```yaml
cfg-rtl-reg:
  reg-cfg-path: regression.yaml
  shared-build-prune: true
```

Pruning applies to new, successful shared Verilator builds. To prune an existing cache entry, rebuild it with `--rebuild`. See [regression manifest defaults](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#regression-manifest-defaults) for when the setting applies.

Pruning removes generated C++ and its build intermediates, including hierarchical sub-model build directories. It leaves unrelated subdirectories and symlink targets intact. The executable and its runtime assets remain usable for simulation, waveforms, and coverage. Disable pruning and use `--rebuild` to debug the generated C++.

Check `compile.shared_build_pruned` in the run log for `removed_files` and `removed_bytes`. A cleanup error warns and leaves the simulation usable.
