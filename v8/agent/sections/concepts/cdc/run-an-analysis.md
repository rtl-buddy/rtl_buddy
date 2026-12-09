## Run an analysis

From the template root, run one analysis by name. Omit the name to run every analysis in the file, or pass `--list` to see their names.

```bash
uv run rb cdc demo_tiny_alu_subsys_lint -c lint/cdc/cdc.yaml
```

Look for `PASS` beside the analysis. The row also counts violations, suppressed findings, and crossings. The template’s example reports eleven crossings, zero violations, and two suppressed findings. `FAIL` means at least one rule violation, or that the analyzer could not run. In the second case the description names the analyzer’s exit code and the log to open.
