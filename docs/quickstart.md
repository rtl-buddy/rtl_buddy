---
description: Create a repository from the RTL Buddy project template, set up its tools, and run your first simulation test.
---

# Quick Start

Open the [RTL Buddy project template](https://github.com/rtl-buddy/rtl-buddy-project-template) on GitHub. Click **Use this template**, then **Create a new repository**. Choose an owner and a name for your project and create it. The walkthrough below uses the example design and tests that come with your new repository. If you already have an RTL Buddy project, see [Run tests](concepts/tests.md#run-tests).

You can also point a coding agent at this page or the [RTL Buddy repository](https://github.com/rtl-buddy/rtl_buddy) and ask it to walk you through creating a project from the template and running the first test. If you’ve already created your repository, open it in your coding agent and ask it to start with setup.

## Clone your repository

In your new repository, open **Code** and copy the HTTPS clone URL. With Git installed, run the commands below using that URL and your repository name in place of `YOUR-OWNER` and `YOUR-REPO`.

```bash
git clone https://github.com/YOUR-OWNER/YOUR-REPO.git
cd YOUR-REPO
```

## Set up the project

Install [uv](https://docs.astral.sh/uv/getting-started/installation/), Verilator, Clang, and Make. The template uses Verilator 5.054. Run `uv sync` from your repository root to create the Python 3.11 environment and install the template’s pinned version of RTL Buddy. [Template setup and tool notes](https://github.com/rtl-buddy/rtl-buddy-project-template#setup)

```bash
uv sync --locked --python 3.11
```

## Run your first test

The template includes a small arithmetic and logic unit. Its `basic` test checks operations such as addition and shifts. Run the command below from your repository root.

```bash
(cd verif/demo_tiny_alu && uv run rb test basic)
```

Look for `PASS` beside `basic` in the results table. Open `verif/demo_tiny_alu/artefacts/basic/test.log` to see the simulation output.

If the test cannot start, open `verif/demo_tiny_alu/rtl_buddy.log` for the setup or build error. If RTL Buddy cannot find the simulator, try `uv run rb tool-check --explain verilator`. If the build log says `lz4.h` or `zlib.h` is missing, install the corresponding development package so Verilator can build the code that writes waveforms.

## Where to next?

- Run more tests or replay a failing seed. [Tests](concepts/tests.md)
- Run several suites together. [Regressions](concepts/regressions.md)
- Follow this example through verification and layout. [Features Tour](tour.md)
- Set up your own design and tool choices. [Root Config](concepts/root-config.md) · [YAML Formats](reference/yaml.md)
- Give a coding agent a design brief and review the settings it proposes. [Agent Use](agents.md)
