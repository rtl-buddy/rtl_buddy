## Choose and install a backend

Each `fpga.yaml` run selects one backend:

| Tool | Supports | Required setup |
| --- | --- | --- |
| `vivado` (default) | All parts supported by the installed Vivado | Vivado executable and any required license |
| [`openxc7`](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/fpga/#set-up-openxc7) | Xilinx 7-series parts whose names start with `xc7` | Yosys, nextpnr-xilinx, chip database, and prjxray for bitstreams |

For Vivado, source the vendor settings, or set an absolute executable in `cfg-fpga-tools` in `root_config.yaml`:

```bash
source /opt/Xilinx/Vivado/<version>/settings64.sh
rb tool-check --explain vivado
```

Vivado generally belongs on local or licensed lab runners, not public CI.
