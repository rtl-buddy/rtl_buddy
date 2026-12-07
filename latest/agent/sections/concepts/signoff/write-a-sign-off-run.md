## Write a sign-off run

Start with a completed `rb pnr <run> -c <pnr.yaml> --gds` run. Make sure its process design kit already defines the [checks to run](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/signoff/#configure-the-pdk). Save this example as `signoff/signoff.yaml` for a run named `chip_pnr` in `pnr/pnr.yaml`:

```yaml
rtl-buddy-filetype: signoff_config
runs:
  - name: chip
    desc: Sign-off of the routed chip
    pnr: chip_pnr
    pnr-path: ../pnr/pnr.yaml
```

From the project root, run:

```bash
rb signoff chip -c signoff/signoff.yaml
```

Look for `PASS` and the per-check verdicts in `signoff/artefacts/chip/result.json`. If a check reports `FAIL` or `ERROR`, read its report and log under `signoff/artefacts/chip/<check>/`. For a walkthrough with a complete template layout and shuttle checks, see [Tape Out on wafer.space](https://rtl-buddy.github.io/rtl_buddy/latest/wafer-space/#check-the-gds-and-submit-it).

The layout is `<pnr dir>/artefacts/<run>/<top>.gds`, the netlist `<top>.routed.pwr.v`, and the PDK the one the P&R run's platform uses. To check a layout produced by another flow, set `gds` and `pdk`. Set `netlist` for LVS and set `top` if the top cell has a different name from the file.
