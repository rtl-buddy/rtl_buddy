## Start with a model or testbench

From the project root, choose which model to see as soon as you open the schematic. Replace the example name and path with the model and file you use.

```bash
rb hub start --serve-viewer --model ip_demo_tiny_npu
rb hub start --serve-viewer --model ip_demo_tiny_npu \
  --models-file design/npu/models.yaml
```

Use `--model` with `--serve-viewer`. Without `--models-file`, the hub searches for a unique model across the project. If it finds zero or several matches, it reports the candidates. Pass `--models-file` when names overlap.

Use the browser’s model or test picker to switch designs while the hub runs. To switch or list views from a client, use these endpoints.

- `GET /models` lists models and their view status.
- `GET /view.json?model=NAME` builds or reuses the model's view and activates it.
- `GET /tests` lists runnable testbench views.
- `GET /view.json?test=NAME` builds and activates a view rooted at the test's testbench.

The hub caches views. Restart it after changing RTL. If a build fails, the hub reports the failure and leaves the requested view unavailable.
