## Read a tagged P&R run

P&R runs made with [`rb pnr --run-tag`](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr-runs/#run-several-pr-calls-at-once) are read by `rb power` under the same tag:

```bash
rb pnr blk_a_pnr -c pnr/pnr.yaml --run-tag a &
rb pnr blk_b_pnr -c pnr/pnr.yaml --run-tag b &
wait
rb power blk_a_power -c power/power.yaml --run-tag a
```

A tagged call writes each power run under `artefacts/.runs/<tag>/<run>/`, with its own lock and `rtl_buddy.log` in `artefacts/.runs/<tag>/`, so tagged power calls run side by side as tagged P&R calls do.

- A `pnr` source reads the P&R result under the same tag, resolving `pnr-path` symlinks to their target directory. For a missing result, setup prints the `rb pnr ... --run-tag <tag>` command to create it. The run uses that result's SPEF timestamps and recorded block abstracts. Its `session` hooks run from the tagged P&R directory. [Read tagged P&R results](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr-runs/#export-and-read-tagged-results)
- With suites in separate directories, `rb power` can wait for the tagged P&R result (`artifact_lock.wait`). When both configs share a directory, wait for P&R to finish before starting power or the power call fails with `artifact_lock.contended`.
- The power suite keeps input copies under `artefacts/.runs/<tag>/.pnr/`. If a changed copy fails validation, remove the directory named in the error. A failed copy withdraws the run's previous outputs. Rebuilding P&R under the same tag can add another copy. Remove the tag's artefact tree when you no longer need it.
- A `synth` source uses the untagged synthesis result. `phys-run` fails setup under a tag because it would publish into that untagged directory.
