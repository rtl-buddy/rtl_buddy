## Select a builder

A builder names a simulator and its options in `root_config.yaml`. Use `--builder <name>` to select it for one command. Without the flag, RTL Buddy looks for `builder:` on the test, then on the suite, then uses the platform default.

Set `simulator-family` on the `cfg-rtl-builder` entry, or use an executable name RTL Buddy can infer it from. See [Selecting the simulator builder](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#selecting-the-simulator-builder).
