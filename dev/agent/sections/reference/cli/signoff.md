## signoff

```text
Usage: rtl-buddy signoff [OPTIONS] [SIGNOFF_NAME]

 run sign-off checks (DRC, LVS, acceptance) on a layout

╭─ Arguments ──────────────────────────────────────────────────────────────────────────╮
│   signoff_name      [SIGNOFF_NAME]  name of sign-off run                             │
│                                     [default: (run all entries in the suite)]        │
╰──────────────────────────────────────────────────────────────────────────────────────╯
╭─ Options ────────────────────────────────────────────────────────────────────────────╮
│ --signoff-config  -c      TEXT     signoff.yaml to use [default: signoff.yaml]       │
│ --list                             list sign-off runs in the selected config and     │
│                                    exit                                              │
│ --reg-level       -l      INTEGER  run only entries with reglvl at or below this     │
│                                    value                                             │
│                                    [default: 0]                                      │
│ --check                   CHECK    run only CHECK of each selected run               │
│                                    (klayout-<deck>, magic-drc, lvs or an external    │
│                                    check's name); repeatable. Without a run name, a  │
│                                    run with none of them is skipped. The result is   │
│                                    marked partial                                    │
│                                    [default: (every check the run configures)]       │
│ --dispatch                BACKEND  slurm: run each check as its own job, sized by    │
│                                    the run's resources: block                        │
│                                    (resources.checks.<check> over the run's own and  │
│                                    cfg-dispatch.resources), and wait for all of      │
│                                    them; Ctrl-C cancels the jobs. local runs the     │
│                                    checks here, one after another                    │
│                                    [default: (local)]                                │
│ --help                             Show this message and exit.                       │
╰──────────────────────────────────────────────────────────────────────────────────────╯
```
