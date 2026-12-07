## Share C++ objects across checkouts

Verilator writes each source file's name, as it was given, into the C++ it generates: in `$error`, `$stop` and assertion locations, timing constructs, and every `` `__FILE__ ``. RTL Buddy names files by absolute path, so two checkouts at different paths generate different C++, and a compiler cache such as ccache cannot reuse one checkout's objects in the other. Set `relocatable-paths` on the Verilator builder to make them match:

```yaml
cfg-rtl-builder:
  - name: verilator
    builder: verilator
    relocatable-paths: true
```

- RTL Buddy links the project root into the compile directory as `.rb-root` and names every project file through it. The compile reads `run.link.f`, a copy of `run.f` with those names, and the compile line's `-f`, `-F`, `-v`, `-y`, `+incdir+` and HDL or `.vlt` arguments are named the same way. Paths outside the project root, `--Mdir` and C++ flags stay as written.
- `run.f`, the compile key and the source paths in `result.json` stay absolute. A build compiled before the setting changed keeps its absolute names until it next recompiles.
- Messages from the simulation name a file as `.rb-root/<path>`.
- Verilator also writes `--Mdir` into a hierarchy block's glue code, so those few files match only when the build directory has the same path in both checkouts, as in a [persistent build cache](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/tests/#persistent-build-cache).

For ccache, also set `CCACHE_BASEDIR` to the project root, so it rewrites the C++ compiler's own path arguments. RTL Buddy gives each build directory its own `CCACHE_NAMESPACE` unless you set one, which keeps build directories apart. With GCC, set it to the same value, or empty, in every checkout; with Clang, see [Known issues](https://rtl-buddy.github.io/rtl_buddy/latest/known-issues/#ccache-entries-of-a-verilator-build-stay-with-its-build-directory).
