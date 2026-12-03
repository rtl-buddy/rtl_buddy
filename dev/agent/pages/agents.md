---
description: Give a coding agent a hardware design brief and use RTL Buddy's bundled skills, local docs, and machine-readable results to follow the work from RTL to sign-off.
---

# Agent use of rtl-buddy

With a manufacturing target, process design kit (PDK), and tools in place, you can ask your coding agent to take a design brief through RTL, tests, synthesis, place and route, and sign-off checks on the GDS layout. Keep the YAML settings alongside the RTL in version control so you can review and rerun the work.

Use the [bundled skills](#bundled-agent-skills), [docs for the installed version](#local-docs-access), and [machine-readable results](#machine-mode) to guide the work.

## Start from a design brief

If you’re new to RTL Buddy, ask your agent to walk you through creating a project from the template and running its first test. Give it [Quick Start](quickstart.md), or open your new repository in the agent if you’ve already created it.

Tell the agent which target to use, what the design should do, and what you want to see when it finishes. Try this brief after setting up the wafer.space demo in the project template.

> Use the wafer.space `0p5x0p5` slot and `5v` libraries. Make the counter advance by two and keep its existing pad wiring. Update the pad-level test to expect 198 on the 100th enabled clock edge. Run the RTL test, build the GDS, repeat the test on the routed netlist, and run all sign-off checks. Report the GDS path and each check's verdict.

The local sign-off report records the outcome of the configured checks. wafer.space runs its own acceptance check after submission. [Tape Out on wafer.space](wafer-space.md)

## Bundled agent skills

Use `rb skill install` to give Claude Code or Codex workflow guidance that matches your installed version. Run it again after upgrading. Use `rb skill status` to see which skills are installed or `rb skill uninstall` to remove them.

```bash
rb skill install
```

| Scope | Claude Code | Codex |
| --- | --- | --- |
| User (default) | `~/.claude/skills/<member>/SKILL.md` | `~/.codex/skills/<member>/SKILL.md` |
| Project (`--project`) | `<root>/.claude/skills/<member>/SKILL.md` | `<root>/.agents/skills/<member>/SKILL.md` |
| Explicit dir (`--dir PATH`) | `<PATH>/<member>/SKILL.md` | — |

`<member>` is `rtl-buddy`, `rtl-buddy-test`, `rtl-buddy-dispatch`, `rtl-buddy-graph`, `rtl-buddy-fpv`, `rtl-buddy-implementation`, `rtl-buddy-pnr`, or `rtl-buddy-signoff`.

- Use project scope only to override user-level skills in a project pinned to a different major version. The project root is found by walking up for `root_config.yaml`, then `.git/`.
- Use `--dir PATH` for a flat family outside the normal layout. It cannot be combined with `--project` or `--root`.
- Installing refreshes the whole skill family and removes obsolete skill directories at that scope.
- Project installation updates `.gitignore`. Pass `--no-gitignore` to skip that.

## Local docs access

Find commands with `rb --help` and `rb <command> --help`. Use `rb docs list` and `rb docs show` for the guides shipped with the installed version, including offline.

```bash
rb docs list
rb docs show concepts/tests#interpret-results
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

Read-only queries and flow `--list` preserve that log. Debug the flow using the log that produced its artefacts. [Command paths and locking](concepts/execution-context.md#handle-an-artefact-lock)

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

Use the graph to follow links across designs, tests, and specifications. Once you have built it, run the query from the project root to find tests for a requirement. Read the source or YAML directly for questions about one file. [Build and refresh the graph](concepts/graph.md#build-and-refresh-the-graph)

```bash
rb --machine graph query "which tests cover SAND-FUNC-FLAG-C-ADD"
```

Use the graph to locate a source, then cite it with the returned `cite` information or:

```bash
rb hier-query <model> source-snippet <instance-path>
```

Use `--expand` when you need more fields for the connected nodes. [Query options and exit statuses](concepts/graph.md#query-the-graph)

## Use the MCP server

Use `rb mcp` to query the graph, coverage, physical metrics, hierarchy, and live hub from an MCP client. Add the optional SDK to the project and configure the client to launch the server over standard input and output.

```bash
uv add "rtl_buddy[mcp]"
```

```json
{"mcpServers": {"rtl-buddy": {"command": "rb", "args": ["mcp"]}}}
```

Each response wraps the matching `--machine` payload as `{tool, ok, meta, payload}`. If the call returns `ok: false`, read `error` for the command failure. Use the corresponding CLI command if the client cannot reach MCP.

Use `phys_runs` to find the `phys_dir` for a saved synthesis or power run. [Physical metrics tools](concepts/phys.md#use-phys-from-mcp)
