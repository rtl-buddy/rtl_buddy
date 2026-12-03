## Discover AXI bundles

Run from the directory containing `models.yaml` or select it with `-c`.

```bash
rb axi-profile discover soc_top
rb axi-profile discover soc_top -c design/soc_top/models.yaml
rb axi-profile discover soc_top -o /tmp/axi-bundles.yaml
```

The profiler scans the model's filelist after RTL Buddy strips tool options and removes duplicates. Use `-o` to choose where to save the manifest. The default is the model's `axi_bundles` path when set, or `artefacts/axi/<model>/axi-bundles.yaml`.

Commit the manifest so you can review changes to the RTL interfaces. Review the diff after rediscovery. The command rewrites the whole file, including with `--amend`.
