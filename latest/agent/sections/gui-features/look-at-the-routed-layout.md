## Look at the routed layout

Install KLayout and [place and route the example](https://rtl-buddy.github.io/rtl_buddy/latest/tour/#place-and-route). Run the command below from the template root to export the layout and a picture of it.

```bash
uv run rb pnr-export demo_tiny_alu_subsys_pnr_nangate45 -c pnr/demo_tiny_alu_subsys/pnr.yaml -l 1000 --png
```

Open the PNG in `pnr/demo_tiny_alu_subsys/artefacts/demo_tiny_alu_subsys_pnr_nangate45/`. [GDS and PNG output](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr/#stream-out-gds-and-png)

![KLayout view of the routed ALU subsystem on Nangate45](../static/img/tour/subsys-nangate45-routed.png)
