## Use the results elsewhere

- Generate timing exceptions for the analyzed crossings, or audit an existing XDC against them. [Generate or audit CDC constraints](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/fpga/#generate-or-audit-cdc-constraints)
- Colour the schematic by clock domain in the hub. Point the model’s `cdc` field in [`models.yaml`](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#modelsyaml) at the analysis.
- Check version requirements for XPM macros and filelist include directories. [Known issues](https://rtl-buddy.github.io/rtl_buddy/latest/known-issues/#xpm-cdc-macros-require-rtl-buddy-cdc-04-or-later)

For every option, see `cdc` and `cdc-regression` in the [CLI reference](https://rtl-buddy.github.io/rtl_buddy/latest/reference/cli/#cdc).
