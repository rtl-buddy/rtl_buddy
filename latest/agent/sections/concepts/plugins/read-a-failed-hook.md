## Read a failed hook

If a test reports a hook setup failure, start with the exception and script line in its result. The line is the deepest one in the hook's part of the traceback.

```text
Setup failed in preproc: KeyError: 'width' at my_preproc.py:12
Setup failed in sweep: AssertionError at example_sweep.py:7
```

Open `rtl_buddy.log` or the dispatched job's log for the full traceback, starting at the hook's first frame. Add `-v` to show it on the console. In JSON Lines logs, read the `error` field of the ERROR `preproc.failed` or `sweep.failed` event and the INFO `hook.traceback` event. See [Monitor and stop a run](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/dispatch/#monitor-and-stop-a-run) for the job log location.
