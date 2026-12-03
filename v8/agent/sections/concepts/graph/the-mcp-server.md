## The MCP Server

To query the graph from an MCP client, add the optional SDK to your project and list the available tools. Configure the client to launch the server over standard input and output.

```bash
uv add 'rtl_buddy[mcp]'
rb mcp --list-tools
```

```json
{
  "mcpServers": {
    "rtl-buddy": {"command": "rb", "args": ["mcp"]}
  }
}
```

The graph, test-status, coverage, physical-metrics, and hierarchy tools return the same payloads as `rb --machine`. Each call reads the artefact files again, so updates appear without a restart. Connect a running hub to add tools for hub state, selection, source opening, diagnostics, and coverage and physical focus.
