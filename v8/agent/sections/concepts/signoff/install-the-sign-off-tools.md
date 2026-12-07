## Install the sign-off tools

The checks supplied by a process design kit (PDK) use KLayout, Magic and Netgen. Put the tools for your chosen checks on `PATH`. To check the tools for sign-off, run:

```bash
rb tool-check --required-for signoff
```

A check whose tool is missing ends in `ERROR` and names `rb tool-check --explain <tool>`. A PDK's KLayout decks may need a KLayout built with a recent Ruby; `rb tool-check --explain klayout` says what to check.
