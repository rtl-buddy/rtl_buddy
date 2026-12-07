## Sharing compiled builds across tests

Use `--share-build` to avoid recompiling when several tests use the same sources and build settings. For example, tests that differ only in runtime plusargs can use the same executable.

```bash
rb test --share-build
rb regression --share-build
```

`--dispatch` implies it. Verilator, VCS, Icarus and xezim support it; with another builder, or an absolute `builder-simv`, the test uses its own build directory and logs why sharing was declined.

- Builds live in `artefacts/.shared-builds/obj_dir_<hash>/`. Plusargs, seeds and simulation timeouts do not affect the build; compile options, plusdefines, the simulator and the resolved filelist do.
- The simulator is identified by its executable's name and real path. Two spellings of one install, such as a bare name and the path `PATH` finds or a symlink from another tool tree, share a build. Another install gets its own build directory, and an upgrade in place rebuilds in the same one.
- Reuse requires that no tracked input under the project root changed by content. Regenerating a file byte-for-byte reuses the build; any real edit rebuilds it.
- Verilator reports the files it read, so headers, `-y` library files and the Verilator binary itself invalidate the build.
- VCS, Icarus and xezim report none, so every file under each `+incdir+` directory (recursively) and `-y` directory (flat) is tracked. Editing, adding or removing any of them rebuilds.
- After a change rtl_buddy cannot see, such as a toolchain change or an include reached through a path no `+incdir+` names, force a compile with `--rebuild`.

### See whether a build was reused

Reuse is announced once per build directory:

```bash
rb test smoke --share-build
# smoke: reused shared build obj_dir_b21cded073f27c1c (built 2m14s ago, Verilator 5.026 2024-11-05 rev v5.026); nothing compiled

rb test smoke --share-build --rebuild
```

The test's `compile.log` records the same message with the command a rebuild would run. A compile that ran leaves its transcript there. `--rebuild` forces one rebuild per build directory per invocation, and dropping `--share-build` under `--dispatch` does not stop reuse.

### Changed Verilator toolchain

Changing the Verilator installation or passing `--rebuild` clears stale C++ build products before compiling, including in hierarchical builds. An ordinary source edit stays incremental unless [intermediate pruning](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/tests/#pruning-verilator-intermediates) is enabled.

```text
basic: dropped 12 stale object/dependency files from … (built by …, now …); the C++ build starts clean
```

### Failed or killed C++ build

Retry after correcting the disk, quota, or compiler error. RTL Buddy clears incomplete C++ output from failed and interrupted builds in shared and per-test directories. After an interrupted build, the next build reports `dropped … (an earlier make there did not finish)`. Errors in Verilator before make starts leave C++ build products available for incremental reuse.

### Changing only C++ compile or link flags

Verilator passes `-CFLAGS` and `-LDFLAGS` only to the C++ compile and link of the model. A Verilator build that differs from another only in those options reuses that build's verilation and reruns just the C++ build:

```text
basic: reusing the verilation in obj_dir_c6d5c70100b51c6d; only the C++ build runs, since the compile line differs from it only in -CFLAGS/-LDFLAGS
```

Only `-CFLAGS` and `-LDFLAGS` allow this reuse. Each flag set gets its own build directory, objects, and executable. If a model is too large for the compiler's default code model, you can add `-CFLAGS -mcmodel=large` and reuse the generated sources. Give each flag its own option in YAML, for example `-CFLAGS -O2 -CFLAGS -g`.

Expect a full compile with `--rebuild`, `--hierarchical`, or a Verilator without `--no-verilate`. RTL Buddy also runs a full compile if a `-f` file, library, or object precedes the C++ options, or if the existing verilation belongs to another checkout in a [persistent cache](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/tests/#persistent-build-cache).
