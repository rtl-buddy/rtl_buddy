## Run tests

In your own project, you need RTL Buddy and the simulator your project uses. See [Installation](https://rtl-buddy.github.io/rtl_buddy/latest/install/).

Change to a directory containing `tests.yaml`. This file lists the tests in one suite. Use `--list` to see their names.

```bash
uv run rb test --list
```

Pick a name from that list. For example, if the suite has a test named `basic`, run `uv run rb test basic`. To run every test in the suite, use `uv run rb test`.

From another directory, use `--test-config` to point to the suite file. Replace `path/to/tests.yaml` with the path from your current directory.

```bash
uv run rb test basic --test-config path/to/tests.yaml
```

The suite log is `rtl_buddy.log` next to `tests.yaml`. Each test has its own results directory, such as `artefacts/basic/`, in the same place. See [Execution Context](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/execution-context/) for how RTL Buddy finds inputs and places outputs.
