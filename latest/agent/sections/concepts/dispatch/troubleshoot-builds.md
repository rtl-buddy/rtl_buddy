## Troubleshoot builds

- **`dispatch.build_job_deduped` or `compile.build_lock_wait`** means another run is building for the same suite or directory. Check the job in `squeue` or `scontrol show job <id>`. If it's running or waiting for resources, let it finish and reuse its build.
- **`build_job.group_input_drift`** means tests sharing a build ended up with different inputs. Check for a hook that generates different bytes per test or host. Give tests that need different inputs their own builds.
- **`compile.build_stamp_rejected`** means the worker couldn't use the shared build it was assigned. Use the logged reason to check for a missing or invalid build record, changed inputs, or a path that differs across hosts.
- **`compile.stamp_write_failed`** means the build could not save its result for the simulations. Check for a full or read-only filesystem and rerun.
- **`build_job.released_build_changed` or `dispatch.binary_mismatch`** can mean another run rebuilt or removed files while simulations were using them. Rerun once the build directory is stable. Preserve compiled files while jobs still use them.
- **`compile.prebuilt_stamp_invalid`** means the simulation job retried compilation with its own reservation. See its `compile.retry.log` for the result. Fix the changed inputs or give that job enough memory and time to compile.

Use [`--rebuild`](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/tests/#sharing-compiled-builds-across-tests) to bypass reuse when an input isn't tracked. For several checkouts sharing one cache, [`compile.serialise-checkouts`](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#parallel-dispatch) makes builds from the same Slurm user wait in the queue instead of racing.
