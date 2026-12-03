---
description: Configure sweep and preprocessing hooks in tests.yaml, including their inputs, paths, output ownership, and failure behavior.
---

# Test plugins

<a id="hooks"></a>

A hook is a Python script that customizes a test. Add `sweep` to a test in `tests.yaml` to run several variants. Add `preproc` to prepare a test's inputs before compilation. The script reads the variables RTL Buddy supplies when it runs.

## Expand tests with `sweep`

To run the same test with several inputs, add a `sweep` entry in `tests.yaml`. In the script, copy the original test, set the fields for each variant, and assign the list to `out_test_cfgs`. The example replaces `sweep_case` with four tests, `sweep_case_0` through `sweep_case_3`.

```yaml
- name: sweep_case
  sweep:
    path: example_sweep.py
  model: my_design
  model_path: ../src/models.yaml
  testbench: tb_top
  reglvl: 2000
```

```python
out_test_cfgs = []
for i in range(4):
    cfg = test_cfg.copy()
    cfg.name = f"{test_cfg.name}_{i}"
    cfg.plusargs["SCENARIO"] = str(i)
    out_test_cfgs.append(cfg)
```

| Variable | Value |
|---|---|
| `test_cfg` | The original, immutable `TestConfig`. A copy may change any field except `reglvl`. |
| `root_cfg` | The project `RootConfig`, read-only. Reads and method calls work; setting or deleting an attribute raises `AttributeError`, which fails the hook. |
| `suite_dir` | Absolute directory containing `tests.yaml`. |
| `artifact_dir` | Artefact root for the incoming test name. |
| `out_test_cfgs` | Output list the script must assign. |
| `logger` | The rtl_buddy logger. |
| `__file__` | Absolute path of the hook. |

If the script raises, the source test is a setup failure and the remaining tests continue.

## Modify a test with `preproc`

A `preproc` script runs before compilation, after any sweep has created its variants. Modify `test_cfg` in place to pass values or generated inputs to the simulator. This example passes a build ID and the path to a stimulus file.

```yaml
- name: basic
  preproc:
    path: my_preproc.py
  model: my_design
  model_path: ../src/models.yaml
  testbench: tb_top
```

```python
import os
from pathlib import Path

test_cfg.plusargs["BUILD_ID"] = os.environ.get("CI_BUILD_ID", "local")
test_cfg.plusargs["stimulus"] = str(
    Path(suite_dir) / "vectors" / "streaming_contract.txt"
)
```

A `preproc` script receives the sweep variables except `out_test_cfgs`, plus:

| Variable | Value |
|---|---|
| `run_id` | Run index for a dispatched element or a single test. `None` when one invocation serves several local `randtest` runs. |
| `run_artifact_dir` | `artifact_dir/run-NNNN` when `run_id` is set, otherwise `artifact_dir`. Also the simulation working directory. |

Both directories exist before the hook runs. If the script raises, the test is a setup failure and the remaining tests continue.

## Write generated files safely

Choose the output directory based on which tests or runs need to see the generated file.

- Test-invariant output goes in `artifact_dir`. Concurrent dispatched runs share it, so write to a temporary file and publish it with `os.replace()`.
- Run- or seed-specific output goes in `run_artifact_dir`. It is unique only when `run_id` is set. Local `randtest` calls `preproc` once for all seeds, so use dispatch or `sweep` when generated data must differ per seed.

```python
import os
from pathlib import Path

if run_id is not None:
    (Path(run_artifact_dir) / "stimulus.hex").write_text(generate(run_id))
else:
    out = Path(artifact_dir) / "stimulus.hex"
    tmp = out.with_name(f"{out.name}.{os.getpid()}.tmp")
    tmp.write_text(generate())
    os.replace(tmp, out)
```

Build input paths from `suite_dir` so that the script can find its inputs from any invocation directory. Plusargs are passed through verbatim, so include the full path to suite-local files. Simulation runs in `run_artifact_dir`, where any relative paths it writes will land.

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

See [Execution Context](execution-context.md) for path ownership.

## Read a failed hook

If a test reports a hook setup failure, start with the exception and script line in its result. The line is the deepest one in the hook's part of the traceback.

```text
Setup failed in preproc: KeyError: 'width' at my_preproc.py:12
Setup failed in sweep: AssertionError at example_sweep.py:7
```

Open `rtl_buddy.log` or the dispatched job's log for the full traceback, starting at the hook's first frame. Add `-v` to show it on the console. In JSON Lines logs, read the `error` field of the ERROR `preproc.failed` or `sweep.failed` event and the INFO `hook.traceback` event. See [Monitor and stop a run](dispatch.md#monitor-and-stop-a-run) for the job log location.

## Post-processing

The config loader accepts `postproc`, but custom post-processing hooks do not run. Results come from the built-in post-processing flow.
