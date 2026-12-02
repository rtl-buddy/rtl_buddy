## Stream out GDS and PNG

`--gds` streams the routed DEF to GDS with KLayout after a successful run; `--png` also renders an image. Cell layouts come from the PDK's `cell-gds` and the run's `gds-paths`, where each macro's GDS goes (its LEF goes in `lef-paths`). A missing input stops the export.

A cell in the DEF with no layout is written as an empty placeholder, and `gds-mode` decides what that means:

- `preview` (default): the layout is kept and the run passes, with `gds_status: incomplete` and `gds_missing_cells` naming the cells. A KLayout failure only warns.
- `strict`: a missing cell, missing KLayout or `klayout-tech`, or export failure fails the run (`fail_stage: export`) and removes the GDS and PNG. The routed outputs stay.

List cells that are empty on purpose, such as ORFS's `fakeram45_*` macros, in `gds-allow-empty`.

KLayout maps the DEF's layers to GDS layers with the technology's LEF/DEF map file. When the `klayout-tech` file names none, KLayout numbers the layers itself and the GDS is useless for DRC and LVS; set the PDK's `klayout-layer-map` to the map file.

A chip's GDS also needs a seal ring and metal fill. A run with `seal-ring: true` or `metal-fill: true` runs the PDK's script of that name on the streamed GDS, seal ring first:

```yaml
    seal-ring:
      script: pnr/gf180mcu/sealring.py
    metal-fill:
      script: pdk/libs.tech/klayout/tech/scripts/fill_all.rb
      defines: {Metal2_ignore_active: true}
```

- rb runs `klayout -b -r <script>` with `-rd` variables `input` and `output` (GDS paths), `die_width` and `die_height` (µm, from the DEF's `DIEAREA`), and the entry's `defines`. The script writes a new GDS, which replaces the streamed one; its log is `klayout.<key>.log`.
- A failed step stops the steps. `preview` keeps the GDS as the step before left it, with `gds_status: incomplete`; `strict` fails the run and removes it.
- A run that asks for a step the PDK does not configure fails setup.
