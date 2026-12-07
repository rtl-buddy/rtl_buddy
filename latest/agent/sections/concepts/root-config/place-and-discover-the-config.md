## Place and discover the config

Put `root_config.yaml` at the project root. When you run a test, RTL Buddy looks in the directory containing `tests.yaml`, then in its parent directories, and uses the first root config it finds. Other flows start from their own primary config. Commands without one start from your shell directory.

The search checks its starting directory and up to eight parents. If the config you passed is outside the project tree, move it under the project or give that tree its own `root_config.yaml`. The error reports the first and last directories searched.

Paths inside `root_config.yaml` resolve from its directory. See [Execution Context](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/execution-context/) for command-root behavior.
