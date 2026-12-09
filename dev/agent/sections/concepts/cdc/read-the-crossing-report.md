## Read the crossing report

Each analysis writes its outputs to `artefacts/<name>/` beside `cdc.yaml`.

| File | Contents |
| --- | --- |
| `cdc.txt` | The report to read first: a design summary, each violation with its rule and message, and the findings suppressed by waivers |
| `cdc.json` | The same results for scripts and agents: `summary`, `crossings`, `violations`, and `suppressed` |
| `cdc.log` | The analyzer command lines and their output. Open this when the analysis fails to run |
| `cdc.f` | The filelist the analyzer read |

Each entry in `crossings` names the source and destination clock, the source and destination flop, and the width. Each violation carries a rule identifier such as `CDC-003`. The [rtl-buddy-cdc rule set](https://github.com/rtl-buddy/rtl-buddy-cdc) explains each rule and how to fix what it finds.
