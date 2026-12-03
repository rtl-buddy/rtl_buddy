# RTL Buddy

RTL Buddy runs the tools you use to test and build Verilog and SystemVerilog designs, from a first simulation through synthesis, place-and-route, and sign-off. Keep your tests and build settings in YAML alongside the RTL so you can review changes together and run the same workflow locally or in continuous integration (CI).

[![PyPI](https://img.shields.io/pypi/v/rtl_buddy)](https://pypi.org/project/rtl_buddy/)
[![Python versions](https://img.shields.io/pypi/pyversions/rtl_buddy)](https://pypi.org/project/rtl_buddy/)
[![Documentation](https://img.shields.io/badge/docs-rtl--buddy.github.io-blue)](https://rtl-buddy.github.io/rtl_buddy/latest/)

## Quick start

On the [project template](https://github.com/rtl-buddy/rtl-buddy-project-template), select **Use this template**, then **Create a new repository**. Choose a name and owner for your project. In your new repository, open **Code** and copy the HTTPS clone URL.

Install Git, `uv`, and Verilator 5.054 with Clang and Make. See the [template setup instructions](https://github.com/rtl-buddy/rtl-buddy-project-template#setup) for the tool requirements. Use your copied URL and repository name in the commands below.

```bash
git clone https://github.com/YOUR-OWNER/YOUR-REPO.git
cd YOUR-REPO
uv sync --locked --python 3.11
(cd verif/demo_tiny_alu && uv run rb test basic)
```

Look for `PASS` beside `basic` in the results table. The simulation log is at `verif/demo_tiny_alu/artefacts/basic/test.log`. See [Quick Start](https://github.com/rtl-buddy/rtl_buddy/blob/main/docs/quickstart.md) to run tests and other workflows in your project.

## Installation

If you already have a project with a `pyproject.toml`, add RTL Buddy with `uv`. The package needs Python 3.11 or newer.

```bash
uv add rtl_buddy
uv run rb --version
```

The [installation guide](https://rtl-buddy.github.io/rtl_buddy/latest/install/) shows how to set up a project and which external tools each workflow needs.

## Work with a coding agent

Give your agent a design brief that states what the circuit should do, your manufacturing target, and what you want to verify. With the design kit and tools for that target in place, the agent can write RTL and tests, run simulation, synthesize and lay out the design, then check the generated GDS layout. Ask it for the check results and the layout path so you can review them alongside the RTL and YAML.

Run `uv run rb skill install` to give Claude Code or Codex workflow guidance that matches the installed version. The agent can discover commands with `rb --help`, read docs offline with `rb docs list` and `rb docs show`, and get results as JSON with `--machine`. See [Agent workflows](https://rtl-buddy.github.io/rtl_buddy/latest/agents/) and the [agent documentation index](https://rtl-buddy.github.io/rtl_buddy/llms.txt).

## Documentation

- See results from tests, regressions, coverage, formal verification, layout, and the wafer.space chip’s sign-off checks. [Features Tour](https://github.com/rtl-buddy/rtl_buddy/blob/main/docs/tour.md)
- Browse waveforms, schematics, coverage, and physical results in [GUI Features](https://github.com/rtl-buddy/rtl_buddy/blob/main/docs/gui-features.md).
- Build a GF180MCU example chip and run the checks for its shuttle in [Tape Out on wafer.space](https://rtl-buddy.github.io/rtl_buddy/latest/wafer-space/).
- Look up commands in the [CLI reference](https://rtl-buddy.github.io/rtl_buddy/latest/reference/cli/) and configuration fields in the [YAML reference](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/).
- Find current limitations and workarounds in [Known issues](https://rtl-buddy.github.io/rtl_buddy/latest/known-issues/).

## Contributing

See [Contributing](https://github.com/rtl-buddy/rtl_buddy/blob/main/docs/CONTRIBUTING.md) for development setup and checks. RTL Buddy is released under the [BSD 3-Clause license](https://github.com/rtl-buddy/rtl_buddy/blob/main/LICENSE).
