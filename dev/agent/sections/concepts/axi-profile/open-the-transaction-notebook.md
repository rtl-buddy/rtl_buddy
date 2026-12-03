## Open the transaction notebook

To inspect individual transfers in marimo, first create the per-test Parquet file with `run --emit-txns-parquet` and install the notebook extra. From the suite directory, open the notebook for that test.

```bash
rb axi-profile notebook my_test
rb axi-profile notebook my_test --port 2718
rb axi-profile notebook my_test --headless
```

The command needs a `marimo` executable. If the input or executable is missing, it tells you which command or extra provides it.

The command runs the packaged notebook in the foreground, including when you pass `--daemon`. `--headless` disables the marimo token so the loopback-only hub can open the URL. Use a hub-launched notebook when the caller must return immediately.
