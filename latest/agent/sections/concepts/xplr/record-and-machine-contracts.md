## Record and machine contracts

Use `schema_version` and the bundled `rtl_buddy/xplr/xplr-experiment-1.0.json` schema when reading `record.json` from automation. Breaking changes to the record require a schema-version change.

`rb --machine xplr ...` prints one [machine envelope](https://rtl-buddy.github.io/rtl_buddy/latest/agents/#machine-mode). Exit 0 means success. Exit 2 reports invalid inputs in `payload.error`, including unknown keys and schema errors. Minor releases may add optional payload keys.
