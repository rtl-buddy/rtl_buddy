## Install the formal toolchain

Install SymbiYosys (`sby`) and at least one solver. The [OSS CAD Suite](https://github.com/YosysHQ/oss-cad-suite-build/releases) includes Yosys, SymbiYosys, and solvers. For pinned builds on macOS and Linux, see [rtl-buddy-tools](https://github.com/rtl-buddy/rtl-buddy-tools).

If you install the tools separately, put `sby` and a solver such as Yices, Z3, Boolector, or ABC on `PATH`. Use `rb tool-check --explain sby` to check SymbiYosys and check the solver your run uses, for example `rb tool-check --explain yices`. To use a copy of SymbiYosys outside `PATH`, set its absolute path in `cfg-fpv-tools`.
