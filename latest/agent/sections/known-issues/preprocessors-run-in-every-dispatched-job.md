## Preprocessors run in every dispatched job

If a dispatched test generates a file twice, make its `preproc` safe to run in both the build and simulation jobs. Write shared generated inputs under `artifact_dir` and files specific to one run under `run_artifact_dir`. See [compile concurrency](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/dispatch/#compile-several-builds-at-once) for safely updating shared inputs.
