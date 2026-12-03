## List the runs a project holds

To choose a run for a particular partition, corner, or activity input, list the saved runs from the project root. The newest appears first. Use `--limit 0` to see all runs.

```bash
rb phys runs
rb phys summary --phys-dir verif/blk/artefacts/nightly
```

Each row shows the run name and top, the backends, the power mode and activity source, a short identifier for the configuration, and when the run wrote its data. Runs under `artefacts/xplr/<exp-id>/` also show the `rb xplr` experiment. The row marked `*` is the one the other commands read by default.

The artefact directory of each run is printed under the table, ready to pass to `--phys-dir`. An unreadable manifest is listed with its error. A project with no physical artefacts lists nothing and exits 0.
