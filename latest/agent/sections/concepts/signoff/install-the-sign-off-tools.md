## Install the sign-off tools

The PDK checks need KLayout, Magic and Netgen on `PATH`. A run that uses only some checks needs only their tools. Check them with:

```bash
rb tool-check --required-for signoff
```

A check whose tool is missing ends in `ERROR` and names `rb tool-check --explain <tool>`. A PDK's KLayout decks may need a KLayout built with a recent Ruby; `rb tool-check --explain klayout` says what to check.
