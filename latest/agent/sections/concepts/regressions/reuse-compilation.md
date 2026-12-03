## Reuse compilation

Use `--share-build` when multiple tests use the same compile inputs. They can share one build even if they run with different simulator arguments.

```bash
rb regression --share-build
```

The console reports reuse once per build directory. Check a test's `compile.log` to see whether that test reused a build. Use `--rebuild` to force recompilation. Verilator, VCS, Icarus and xezim support sharing. See [Sharing compiled builds](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/tests/#sharing-compiled-builds-across-tests) for what triggers a rebuild.
