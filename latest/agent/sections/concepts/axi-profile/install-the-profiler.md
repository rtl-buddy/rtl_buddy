## Install the profiler

Install the profiler to find AXI interfaces, generate a simulation monitor, and read a trace.

```bash
uv tool install rtl-buddy-axi-profiler
```

Choose `parquet` to save individual transactions, `notebook` to open an existing Parquet file, or both to do the whole workflow on this machine.

```bash
uv tool install 'rtl-buddy-axi-profiler[parquet]'
uv tool install 'rtl-buddy-axi-profiler[notebook]'
uv tool install 'rtl-buddy-axi-profiler[parquet,notebook]'
```

Add `--force` to replace an existing tool environment. To check which installation RTL Buddy can find, run `rb tool-check --explain rtl-buddy-axi-profiler`. Pass `--tool /path/to/axi-profiler` to use a specific executable. [Installation](https://rtl-buddy.github.io/rtl_buddy/latest/install/#external-tools-by-feature)
