## Check the environment

Before checking a model with `rb elab`, run this from the project to check its Python frontend.

```bash
rb tool-check --required-for elab
```

Exit 0 means the required tools for `elab` are ready. If the check exits 2, look for the missing or incompatible tools under **Subcommand readiness**. Run `rb tool-check --explain pyslang` for the frontend’s detected location, version, and installation hints.

Run `rb tool-check` for the full report. Under **Tools**, look for the detected path, version, minimum version, and status. A status of `missing` means the tool wasn’t found. `outdated` and `unsupported` mean the version falls outside the supported range, as with pyslang 12 and later. An optional tool can still block the commands that need it. For example, `rb elab` and `rb elab-regression` need pyslang.

Optional tools appear by default. Pass `--no-include-optional` to hide them. `--explain <tool>` also lists the commands that use the tool and accepts aliases such as `rtl-buddy-sch` for `rtl-buddy-view`. An unknown name exits 1.

Use `--no-probe-versions` for a faster presence-only check. Versions show as unknown.
