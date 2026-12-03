## Discovery and configuration

Apps find `.rtl-buddy/hub.json` by walking up from their working directory. For an app outside the project tree, set `RTL_BUDDY_HUB=<host>:<port>` to the file’s `tcp` address. The file also records the hub’s process ID and HTTP port.

To choose ports, a log file, or signal-name mappings, create `.rtl-buddy/hub.toml` in the project.

```toml
[hub]
listen_port = 0
http_port = 0
log_path = ".rtl-buddy/hub.log"

[mapping]
tb_prefix = "tb.dut."
view_json = ".rtl-buddy/view.json"

[[mapping.signal_aliases]]
wave = "tb.legacy_dut.clk"
view = "tb.dut.clk"
```

Port `0` lets the OS choose a free port. Relative paths resolve from the project root. Signal aliases apply before `tb_prefix` is removed. Use `[hub]` and `[mapping]` as the top-level sections. Unknown sections cause an error, and unknown keys within those sections are ignored. Check edits with `rb hub config validate`.
