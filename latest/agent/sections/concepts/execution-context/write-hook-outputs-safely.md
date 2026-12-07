## Write hook outputs safely

Build input paths from `suite_dir` and output paths from `artifact_dir`. Hooks run in the current process's working directory, which can be the suite directory when a worker runs `preproc`. The supplied paths work from either directory.

```python
out = os.path.join(artifact_dir, "gen.sv")
```

A configured `postproc` script is accepted but not executed; built-in post-processing decides results. See [Hook execution context](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/plugins/#handle-hook-execution-context).
