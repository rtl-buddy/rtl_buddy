---
description: Create a repository from the RTL Buddy project template, set up its tools, and run your first simulation test.
---

# Quick Start

Open the [RTL Buddy project template](https://github.com/rtl-buddy/rtl-buddy-project-template) on GitHub. Click **Use this template**, then **Create a new repository**. Choose an owner and a name for your project and create it. The walkthrough below uses the example design and tests that come with your new repository. If you already have an RTL Buddy project, you can skip to [Run tests](#run-tests).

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

## Run tests

In your own project, you need RTL Buddy and the simulator your project uses. See [Installation](install.md).

Change to a directory containing `tests.yaml`. This file lists the tests in one suite. Use `--list` to see their names.

```bash
uv run rb test --list
```

Pick a name from that list. For example, if the suite has a test named `basic`, run `uv run rb test basic`. To run every test in the suite, use `uv run rb test`.

From another directory, use `--test-config` to point to the suite file. Replace `path/to/tests.yaml` with the path from your current directory.

```bash
uv run rb test basic --test-config path/to/tests.yaml
```

The suite log is `rtl_buddy.log` next to `tests.yaml`. Each test has its own results directory, such as `artefacts/basic/`, in the same place. See [Execution Context](concepts/execution-context.md) for how RTL Buddy finds inputs and places outputs.

## Run a regression

A regression runs tests from several suites and combines their results into one table. Run it from the project directory.

```bash
uv run rb regression
```

RTL Buddy reads `regression.yaml` in the current directory if it exists. Otherwise it uses the regression file set in `root_config.yaml`. To choose the file yourself, use `uv run rb regression --reg-config path/to/regression.yaml`. See [Regressions](concepts/regressions.md) for choosing tests and running them in parallel.

## Run randomized tests

From the suite directory, run the same test with a different random seed or run a batch with separate seeds. The replay command below reruns the third iteration of the batch with its saved seed.

```bash
uv run rb test basic --rnd-new
uv run rb randtest basic 5
uv run rb randtest basic 5 --rnd-rpt 3
```

Look for each iteration's log and seed in its own directory, such as `artefacts/basic/run-0003/`.

## Run synthesis

Synthesis turns your design into a network of gates. With a synthesis tool and a `synth.yaml` configured for your project, list the available runs and choose one. Replace the path with your project's configuration and `smoke_synth` with a run name from the list.

```bash
uv run rb synth --list --synth-config path/to/synth.yaml
uv run rb synth smoke_synth --synth-config path/to/synth.yaml
```

See [Synthesis](concepts/synthesis.md) for tool setup and how to read the reported results.

## Inspect results

The results table shows whether each test passed or failed. If a test fails, read its `test.log` for simulator output and `test.err` for errors. See [Interpret results](concepts/tests.md#interpret-results) for all result codes.

To give a script or coding agent a result it can read as JSON, put `--machine` before the command name.

```bash
uv run rb --machine test basic
```

See [Agent Use](agents.md#machine-mode) for the JSON format.

## Configure a project

- Set tool paths and other project-wide defaults. [Root Config](concepts/root-config.md)
- Choose what to run and how to test it. [Tests](concepts/tests.md)
- Look up configuration fields. [YAML Formats](reference/yaml.md)
