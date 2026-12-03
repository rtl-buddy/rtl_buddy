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
