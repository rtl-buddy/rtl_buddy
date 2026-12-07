## Set compile resources per suite and testbench

Set top-level `compile:` in `tests.yaml` when a suite needs more time or memory than the project default. Set `testbenches[].compile:` when one testbench needs an exception. A simulator that builds inside its simulation job reserves enough for both phases.

The suite reservation is the floor for its build jobs. When several builds run at once, allow for their combined memory and total elapsed time. Follow the [compile reservation reference](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#compile-reservations) if you set both suite and per-testbench limits.
