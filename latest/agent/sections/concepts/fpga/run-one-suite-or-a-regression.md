## Run one suite or a regression

From the project root, run the example:

```bash
rb fpga demo_fpga -c fpga/demo/fpga.yaml -l 1000
```

Look for `PASS` beside `demo_fpga` in the summary. The `WNS` column shows the worst setup slack. Read the description first if the run fails, then check `fpga/demo/artefacts/demo_fpga/vivado.log` if Vivado started. If Vivado is unavailable, run `rb tool-check --explain vivado`.

Use `rb fpga --list -c fpga/demo/fpga.yaml` to see the suite's runs. Add `--bitstream` to generate a programming file. By default the flow ends with reports and `bitstream: null`. Before programming hardware, check `NSTD-1` and `UCIO-1` in `drc.rpt`. [Known Issues](https://rtl-buddy.github.io/rtl_buddy/latest/known-issues/#fpga-bitstream-generation-relaxes-two-io-drcs)

To run several suites, create a [regression manifest](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#fpga_regressionyaml) such as `ci/fpga_regression.yaml`:

```bash
rb fpga-regression -c ci/fpga_regression.yaml -l 1000
```

Runs above `-l/--reg-level` are SKIP. Machine-mode regression results include the originating suite. Selection and output options are in the [CLI reference](https://rtl-buddy.github.io/rtl_buddy/latest/reference/cli/).

Both backends use the [filelist's include directories and macros](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#filelists). Run-level `defines:` override conflicting filelist values and log `fpga.filelist_defines_overridden`. With openXC7, whitespace or `;` in a macro value is a configuration error (exit 2).
