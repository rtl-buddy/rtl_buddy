## Find design context

Use the graph to follow links across designs, tests, and specifications. Once you have built it, run the query from the project root to find tests for a requirement. Read the source or YAML directly for questions about one file. [Build and refresh the graph](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/graph/#build-and-refresh-the-graph)

```bash
rb --machine graph query "which tests cover SAND-FUNC-FLAG-C-ADD"
```

Use the graph to locate a source, then cite it with the returned `cite` information or:

```bash
rb hier-query <model> source-snippet <instance-path>
```

Use `--expand` when you need more fields for the connected nodes. [Query options and exit statuses](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/graph/#query-the-graph)
