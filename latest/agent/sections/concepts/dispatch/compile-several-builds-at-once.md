## Compile several builds at once

Set `compile.parallel` at the project or suite level to compile several distinct builds in one build job. Start with a size that fits the partition's nodes and, for VCS, the available licenses. With no per-testbench memory overrides, `compile.mem` must cover the whole job. Allow enough `compile.time` for all the batches of builds to finish.

Keep `preproc` hooks from editing another test's compile inputs while it builds. When a hook generates a build input, skip the write if the bytes would stay the same. Write changed inputs to a temporary file, then rename it over the target. If an input changes during compilation, its build may run again.
