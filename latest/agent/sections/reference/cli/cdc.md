## cdc

```text
Usage: rtl-buddy cdc [OPTIONS] [CDC_NAME]

 run CDC lint

╭─ Arguments ──────────────────────────────────────────────────────────────────────────╮
│   cdc_name      [CDC_NAME]  name of CDC analysis to run                              │
│                             [default: (run all analyses)]                            │
╰──────────────────────────────────────────────────────────────────────────────────────╯
╭─ Options ────────────────────────────────────────────────────────────────────────────╮
│ --cdc-config        -c      TEXT       cdc.yaml to use [default: cdc.yaml]           │
│ --list                                 list analyses in the selected config and exit │
│ --emit-constraints                     generate scoped CDC timing exceptions from    │
│                                        the verified crossing set instead of linting  │
│ --format                    [sdc|xdc]  constraint dialect for --emit-constraints     │
│                                        [default: xdc]                                │
│ --scoped                               --emit-constraints: emit IP-relative          │
│                                        (SCOPED_TO_REF) constraints, omitting         │
│                                        top-level clock defs/groups                   │
│ --output            -o      TEXT       --emit-constraints: write to this file        │
│                                        (default: stdout)                             │
│ --check-xdc                 FILE       audit a Vivado XDC's CDC exceptions against   │
│                                        the verified crossing set instead of linting  │
│ --recognize-sync            REGEX      --check-xdc: instance-path regex for a        │
│                                        synchronizer the analyzer did not recognize   │
│                                        (e.g. a blackboxed xpm_cdc_*); repeatable.    │
│                                        Adds to cdc.yaml's recognized-syncs           │
│ --help                                 Show this message and exit.                   │
╰──────────────────────────────────────────────────────────────────────────────────────╯
```
