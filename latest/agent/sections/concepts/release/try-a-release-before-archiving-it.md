## Try a release before archiving it

Keep each deliverable in its own directory, such as `release/acme_cut/`. Set the design model, testbench, verification command, and package contents in its [`release.yaml`](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#releaseyaml). Commit the configuration and inputs, then build and verify a trial from a clean checkout at the project root:

```bash
rb release -c release/acme_cut/release.yaml --trial
```

Look for a passing result and `<name>-<version>.tar.gz` under `release/acme_cut/artefacts/<name>-<version>/`. The flow checks the testbench on the original sources, the renamed sources and the unpacked package. If verification fails, read the logs in `verify/` beside the package output. [Verification](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/release/#verification)

Run `rb release -c release/acme_cut/release.yaml` from a clean tree when you want to archive a verified release. From the directory containing `release.yaml`, omit `-c` and use these options for specific tasks:

```bash
rb release --allow-dirty --no-verify     # quick look from a work-in-progress tree
rb release --reproduce /path/to/maps/1.0.0.json   # at the release's commit: re-cut it and compare
rb release --csr-only                    # write only the customer register map
```
