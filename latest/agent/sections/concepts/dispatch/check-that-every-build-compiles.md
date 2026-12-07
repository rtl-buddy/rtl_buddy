## Check that every build compiles

```bash
rb -E comp regression --dispatch slurm
rb -E comp regression --dispatch local-parallel -j 4
```

This runs the builds and skips simulation. A successful compile reports `NA` with `early_stop: true` in its `result.json`. An unexpected compile failure reports `FAIL` and the command exits 1. A configured [expected compile failure](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/expected-failures/#expect-a-compile-failure) can report `XFAIL`. A later full run can reuse the builds for unchanged inputs. Use `--dispatch local` for the other early stops.
