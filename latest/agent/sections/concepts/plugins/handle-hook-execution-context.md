## Handle hook execution context

Write your hook logic at module scope so RTL Buddy runs it when it loads the script. It uses `exec()` with `__name__` set to `"__rtl_buddy_hook__"`, so an `if __name__ == "__main__":` block is skipped.

Hooks use the working directory of the process that runs them. The main process starts in the directory where you invoke `rb`. When a dispatch worker runs `preproc`, it starts in the suite directory. Build paths from `suite_dir` so the hook finds the same inputs in both cases.

`print()` output is captured as `hook.stdout`, shown on stderr, and written to `rtl_buddy.log`. It cannot corrupt `--machine` JSON on stdout. Use `logger` when a message needs a level.

Child-process output is not captured automatically. Capture it and print it from the hook:

```python
res = subprocess.run(cmd, capture_output=True, text=True, check=True)
print(res.stdout, end="")
```

The captured `sys.stdout` has no usable `fileno()` or `.buffer`. If a third-party generator can only write relative to its working directory, `os.chdir(suite_dir)` for the call and restore the previous directory in `finally`.

See [Execution Context](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/execution-context/) for path ownership.
