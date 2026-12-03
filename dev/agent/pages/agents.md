---
description: Give a coding agent a hardware design brief and use RTL Buddy's bundled skills, local docs, and machine-readable results to follow the work from RTL to sign-off.
---

# Agent use of rtl-buddy

Use RTL Buddy to give your coding agent a repeatable path from a design brief to a chip layout. Once the project has a manufacturing target, a process design kit (PDK), and the required tools, an agent can write the RTL and tests, run simulations, synthesize the design, place and route it, and run sign-off checks on the resulting GDS layout.

The agent can discover commands with `rb --help` and `rb <command> --help`, then read the [docs for the installed version](#local-docs-access). The [bundled skills](#bundled-agent-skills) guide it through each workflow, and [machine mode](#machine-mode) gives it structured results such as test verdicts and report paths. The project's YAML files describe the designs, tests, and flow settings. Keep them in version control alongside the RTL so you can review changes and rerun the same checks.

## Start from a design brief

If you’re new to RTL Buddy, ask your agent to walk you through creating a project from the template and running its first test. Give it [Quick Start](quickstart.md), or open your new repository in the agent if you’ve already created it.

Tell the agent which target to use, what the design should do, and what you want to see when it finishes. Try this brief after setting up the wafer.space demo in the project template.

> Use the wafer.space `0p5x0p5` slot and `5v` libraries. Make the counter advance by two and keep its existing pad wiring. Update the pad-level test to expect 198 on the 100th enabled clock edge. Run the RTL test, build the GDS, repeat the test on the routed netlist, and run all sign-off checks. Report the GDS path and each check's verdict.

The local sign-off report records the outcome of the configured checks. wafer.space runs its own acceptance check after submission. [Tape Out on wafer.space](wafer-space.md)

## Bundled agent skills

Use `rb skill install` to give Claude Code or Codex workflow guidance that matches your installed version of RTL Buddy. The main `rtl-buddy` skill helps the agent choose which commands to run. The companion skills cover testing, dispatch, design queries, formal verification, physical implementation, place-and-route, and sign-off.

```bash
rb skill install
rb skill status
rb skill uninstall
```

| Scope | Claude Code | Codex |
| --- | --- | --- |
| User (default) | `~/.claude/skills/<member>/SKILL.md` | `~/.codex/skills/<member>/SKILL.md` |
| Project (`--project`) | `<root>/.claude/skills/<member>/SKILL.md` | `<root>/.agents/skills/<member>/SKILL.md` |
| Explicit dir (`--dir PATH`) | `<PATH>/<member>/SKILL.md` | — |

`<member>` is `rtl-buddy`, `rtl-buddy-test`, `rtl-buddy-dispatch`, `rtl-buddy-graph`, `rtl-buddy-fpv`, `rtl-buddy-implementation`, `rtl-buddy-pnr`, or `rtl-buddy-signoff`.

- Use project scope only to override user-level skills in a project pinned to a different major version. The project root is found by walking up for `root_config.yaml`, then `.git/`.
- Use `--dir PATH` for a flat family outside the normal layout. It cannot be combined with `--project` or `--root`.
- Installing refreshes every member and removes obsolete skill directories at that scope. Install or uninstall once per scope you use. Re-run it after upgrading.
- Project installation updates `.gitignore`. Pass `--no-gitignore` to skip that.

## Local docs access

`rb docs list` and `rb docs show` work offline and read the documentation shipped with the installed version of RTL Buddy.

```bash
rb docs list
rb docs show agents
rb docs show concepts/tests#interpret-results
rb --machine docs list
rb --machine docs show reference/yaml
```

`docs list` returns each page's slug, title, and frontmatter description. `docs show` takes a slug and an optional section anchor. In machine mode `docs list` uses the standard command envelope, while `docs show` prints the page payload as a bare JSON object.

Each published documentation version also has a static network mirror under `dev/` or `v<major>/`:

- `llms.txt` for discovery.
- `agent/catalog.json` for page and section metadata.
- `agent/pages/<slug>.md` for a raw page.
- `agent/sections/<slug>/<anchor>.md` for one section, with relative links rebased to version-pinned pages.

## Machine mode

To read results in a script or agent, pass `--machine` before the subcommand. Run `test` from the suite containing `tests.yaml` and `regression` from the project root for these examples.

```bash
rb --machine test basic
rb --machine regression -c regression.yaml
```

For commands that support machine mode, read one JSON result from stdout and progress messages from plain stderr. File logs use JSON Lines, with one event on each line. Python hook stdout becomes `hook.stdout` events. Redirect stdout from child processes started by a hook to keep the command result parseable. [Hook execution context](concepts/plugins.md#handle-hook-execution-context)

Stderr summaries omit `PASS`, `SKIP`, and `XFAIL` rows but tally every verdict. Stdout results and the log's `summary` event retain all rows and counts. Human mode shows all rows unless `--print-failures-only` is set.

Per-phase status lines require `--verbose` or `--debug`. Dispatch progress, job announcements, hooks, warnings, and errors remain visible.

## Know which commands write a log

Flow commands (`test`, `regression`, `synth`, `power`, and so on) write `<command_root>/rtl_buddy.log`, replacing the previous run's log.

Read commands (`rb phys`, `rb cov`, `rb graph query|path|explain`, `rb xplr`, `rb filelist`, `rb saif`, `rb verible`, and flow `--list`) preserve that log and take no artefact-tree lock; `rb filelist`, `rb saif` and `rb verible filelist -o` writing into `artefacts/` lock it like a flow command. They send events to stderr and JSON results to stdout. Debug the flow using the log that produced its artefacts.

## Parse command results

Structured commands print this top-level shape:

```json
{
  "command": "test",
  "exit_code": 0,
  "meta": {
    "rtl_buddy_version": "6.40.0",
    "argv": ["rb", "--machine", "test", "basic"],
    "cwd": "/path/to/suite",
    "git": {"branch": "main", "commit": "abc1234", "modified": 0, "staged": 0}
  },
  "payload": {
    "results": [{"name": "basic", "result": "PASS", "desc": "basic completed"}]
  }
}
```

`meta.cwd` is the invocation directory and `meta.git` describes the project root, so they differ when `rb` runs from outside the checkout.

Parse the whole stdout with `json.loads()`. `command`, `exit_code`, `meta`, and the command-specific `payload` are stable. A command stopped by a fatal error exits 2 with only `payload.error`, so check `exit_code` before reading `payload.results`. Optional fields may be added under `meta` or `payload`; an incompatible change needs a major version.

Payload conventions:

- Listing commands use `payload.names`.
- Regression results use `payload.results` and include `suite`.
- Elaboration results include top, source and diagnostic counts, elapsed time, peak memory, and `result_json`.
- `docs list` uses `payload.pages`.
- Coverage and formal results carry structured metrics and artefact paths.

See [Coverage](concepts/coverage.md) and [Formal Property Verification](concepts/fpv.md) for their payloads, and [Tests](concepts/tests.md#interpret-results) for statuses and exit codes.

## Read event logs

Each line of a machine-mode `rtl_buddy.log` is one JSON event:

```json
{"event":"sim.completed","test":"smoke","duration_sec":4.2,"message":"smoke: simulation completed in 4.20s"}
{"event":"postproc.completed","test":"smoke","result":"PASS","desc":"smoke completed","message":"smoke: post-processing completed with result PASS"}
```

Switch on `event` and read its fields; do not parse `message`. For a test, `postproc.completed.result` and `.desc` are the verdict. A multi-suite run also writes a log in each suite directory.

## Find design context

Use the graph to follow links across designs, tests, and specifications. For example, start with a requirement ID to find tests that cover it. From the project root, build the graph before querying and refresh the saved test results after each regression. Rebuild when source or configuration changes. [Design Knowledge Graph](concepts/graph.md)

```bash
rb --machine graph build
rb --machine graph results
rb --machine graph query "which tests cover SAND-FUNC-FLAG-C-ADD"
rb --machine graph explain test:verif/demo_tiny_alu#flags
rb --machine graph path cocotb_random module:demo_tiny_alu
```

Use the graph to locate a source, then cite it with the returned `cite` information or:

```bash
rb hier-query <model> source-snippet <instance-path>
```

- If a query exits 1, check the search terms or try a known node ID. If it reports no graph and exits 2, run `rb graph build` first.
- Use `--expand` when you need more fields for the connected nodes. The default summaries are smaller.
- For a single-file question, or when the relevant config is smaller than a graph response, read the file directly.

## Use the MCP server

Use `rb mcp` to query the graph, coverage, physical metrics, hierarchy, and live hub from an MCP client. Add the optional SDK to the project and configure the client to launch the server over standard input and output.

```bash
uv add "rtl_buddy[mcp]"
```

```json
{"mcpServers": {"rtl-buddy": {"command": "rb", "args": ["mcp"]}}}
```

Each response wraps the matching `--machine` payload as `{tool, ok, meta, payload}`. If the call returns `ok: false`, read `error` for the command failure. Use the corresponding CLI command if the client cannot reach MCP.

The physical-metrics tools read the `phys-model.json` and `phys-manifest.json` that `rb synth` and `rb power` write. They run no EDA tool and need no hub.

- `phys_runs` lists every run under the project, except `--run-tag` runs, with its power mode, activity, and configuration fingerprint. It supplies the `phys_dir` the other three tools take.
- `phys_summary` limits both rankings to `limit`. `modules_limit` and `instances_limit` override it per ranking, and `"none"` omits a ranking.
- `phys_module` and `phys_instance` return one module or instance. The model's `module` column holds RTL module names on the synthesis side and Liberty cell names on the power side; see [Physical Metrics](concepts/phys.md#what-the-module-join-can-answer) before attributing power to an RTL block.
- `phys_focus` is available when a live hub is discovered.
