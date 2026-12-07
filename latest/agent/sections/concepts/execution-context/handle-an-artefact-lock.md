## Handle an artefact lock

Artefact writers lock their whole output tree with `<artifact_root>/.rtl-buddy.lock`. A second writer on the same host reports the holder and stops before touching the log. Wait for the holder or give each run its own [run tag](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/execution-context/#namespace-concurrent-runs). Use your own coordination when launching from several hosts that share the same filesystem.

The lock releases when the process exits. The next run can reclaim a record for a dead process on the same host. For a record from another host, confirm that the writer has exited there before clearing it. The metadata file can stay between normal runs.

Read-only commands don't take the lock. `rb filelist`, `rb saif`, and `rb verible filelist -o` take it if you write their output inside the artefact tree. Tagged P&R runs may briefly lock a second tree while reading its inputs or running synthesis. [Concurrent P&R runs](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr/#run-several-pr-calls-at-once)
