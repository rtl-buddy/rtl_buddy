## Use the MCP server

Use `rb mcp` to query the graph, coverage, physical metrics, hierarchy, and live hub from an MCP client. Add the optional SDK to the project and configure the client to launch the server over standard input and output.

```bash
uv add "rtl_buddy[mcp]"
```

```json
{"mcpServers": {"rtl-buddy": {"command": "rb", "args": ["mcp"]}}}
```

Each response wraps the matching `--machine` payload as `{tool, ok, meta, payload}`. If the call returns `ok: false`, read `error` for the command failure. Use the corresponding CLI command if the client cannot reach MCP.

Use `phys_runs` to find the `phys_dir` for a saved synthesis or power run. [Physical metrics tools](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/phys/#use-phys-from-mcp)
