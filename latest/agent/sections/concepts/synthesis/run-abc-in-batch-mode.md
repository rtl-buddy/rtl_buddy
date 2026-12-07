## Run ABC in batch mode

If a run stalls after ABC writes `output.blif`, set `abc-persistent: false` in `cfg-synth-tools.opts` or `tool_overrides.<tool>.abc_persistent` for one run. Both backends then run each ABC script in a separate process using the same `yosys-abc` binary. That binary must be next to Yosys or on `PATH`. [YAML reference](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#synthesis-and-physical-design-tools)
