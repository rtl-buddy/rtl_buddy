## Query the graph

After building the graph, run these commands from the project root. The examples use the ALU from the [project template](https://rtl-buddy.github.io/rtl_buddy/latest/tour/#follow-along).

```bash
rb graph query "which tests cover SAND-FUNC-FLAG-C-ADD"
rb graph path cocotb_random module:demo_tiny_alu
rb graph explain test:verif/demo_tiny_alu#flags
```

In the template, the first query connects `SAND-FUNC-FLAG-C-ADD` to tests such as `flags` and `cocotb_flags`. Use the IDs returned by the query to inspect one of those test nodes.

- Use `query` to find matching terms and nearby nodes. Narrow the search with `--type`, `--tier`, `--depth`, or `--limit`.
- Use `path` to see the shortest connections between two nodes. It follows links in either direction by default so you can trace a relationship from either end. Pass `--directed` to follow the stored direction.
- Use `explain` to read one node’s attributes, connections, test result, and coverage entry. An instance node also gives you a command to cite its source.

A bare name works only when it identifies one node; otherwise the command fails with the candidate ids. `query` exits 1 when nothing matches, and an invalid or ambiguous node reference exits 2. The verbs can run during a regression. Pass `--no-results` for a structural-only answer.

With `--machine`, each verb emits the standard JSON result. Check the truncation fields for nearby nodes left out at the current limits. Raise the limit or use `explain` on the node that interests you. [Machine mode](https://rtl-buddy.github.io/rtl_buddy/latest/agents/#machine-mode)
