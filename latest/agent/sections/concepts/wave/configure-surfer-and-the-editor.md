## Configure Surfer and the editor

Add a named entry under `cfg-surfer` in the project’s `root_config.yaml`. Set `surfer:` on the active platform to choose that entry.

```yaml
cfg-platforms:
  - os: osx
    unames: [Darwin]
    builder: verilator
    surfer: surfer-default

cfg-surfer:
  - name: surfer-default
    path: ../surfer/target/release/surfer
    wcp-port: 0
    editor-cmd: nvim +%l %f
    editor-terminal: tmux
    editor-sock: ~/.local/share/rtl-buddy/wave-nvim.sock
    ctrl-sock: ~/.local/share/rtl-buddy/wave-ctrl.sock
```

- `%f` and `%l` in `editor-cmd` expand to the source file and line.
- `wcp-port: 0` lets the OS pick a free port.
- `editor-sock` lets RTL Buddy reuse Neovim and update signal annotations.
- `ctrl-sock` lets Neovim send commands to Surfer.

With another editor, omit both sockets to get one-way source navigation. See [YAML Formats](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#root_configyaml) for all fields.
