## Share parts with platforms

Use [`cfg-fpga-platforms`](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#fpga-tools-and-platforms) in `root_config.yaml` to share a part and board constraints. Set `platform:` on each run in `fpga.yaml`. The run's XDC files load after the platform's, so they can override board defaults. Each path resolves from the file that declares it.
