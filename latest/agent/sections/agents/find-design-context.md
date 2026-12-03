## Find design context

Use the graph to follow links across designs, tests, and specifications. For example, start with a requirement ID to find tests that cover it. From the project root, build the graph before querying and refresh the saved test results after each regression. Rebuild when source or configuration changes. [Design Knowledge Graph](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/graph/)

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
