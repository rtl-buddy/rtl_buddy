## Diagnose view errors

When a schematic fails to load, use the `error.kind` in the JSON from `GET /view.json` to choose a recovery.

| Kind | Meaning | Recovery |
| --- | --- | --- |
| `view_generation_failed` | Filelist, parse or elaboration failed. | Read `log_tail` or `log_path`, fix the model, then request it again. |
| `unknown_model` | No unique matching model exists. | Correct the name or pass `--models-file`. |
| `no_active_model` | No model or prebuilt view is selected. | Request `?model=NAME` or start with `--model`. |
| `no_project_root` | The hub cannot find project configuration. | Start inside the project. |
