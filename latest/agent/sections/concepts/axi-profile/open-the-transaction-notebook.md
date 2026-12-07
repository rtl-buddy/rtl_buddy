## Open the transaction notebook

Install the `parquet` extra to save transactions and the `notebook` extra to open them in marimo. If the profiler is already installed, add `--force` to replace its tool environment.

```bash
uv tool install 'rtl-buddy-axi-profiler[parquet,notebook]'
```

From the suite directory, save `artefacts/axi/<test>/axi-txns.parquet` and open the notebook for that test.

```bash
rb axi-profile run my_test --emit-txns-parquet
rb axi-profile notebook my_test
```

`--emit-txns-parquet-path` writes to an explicit path and also enables export. Keep the default path to open it with `rb axi-profile notebook`. The command runs in the foreground even with `--daemon`. Use a hub-launched notebook when the caller needs to return immediately. `--headless` disables the marimo token for the loopback-only hub.
