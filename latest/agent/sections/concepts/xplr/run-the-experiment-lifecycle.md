## Run the experiment lifecycle

From the project directory, save a [manifest](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/xplr/#declare-an-experiment) that describes the change to try. Register it, run your evaluation, then save the measurements as an [outcome](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/xplr/#attach-an-outcome). Use the ID returned by `register` in place of `exp-0001` below. If your project has no Git root, provide `source.git_sha` in the manifest. To try this without EDA tools, start with the [mock flow](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/xplr/#test-a-policy-with-the-mock-flow).

```bash
rb --machine xplr register --json manifest.json
# Run rb synth, rb fpga, a vendor flow, or another evaluator.
rb --machine xplr attach-outcome exp-0001 --json outcome.json
rb --machine xplr show exp-0001
```

- `register` allocates an `exp-NNNN` ID, pins the source, records the changes and sets `outcome.status: pending`.
- After `attach-outcome`, `show` reports the saved `success` or `failed` status and the measurements you supplied. Replacing an attached outcome needs `--force`.
- Use `failed` only when the flow did not complete. A completed but infeasible point is `success` with `routed: false`, which keeps it off the Pareto frontier and preserves its measurements.
- Records live at `<project root>/artefacts/xplr/<id>/record.json` whatever directory you run from. Ledger writes have their own lock and do not contend with suite artefact locks.
