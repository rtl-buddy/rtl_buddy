## Query saved coverage with `rb cov`

Start with the files with the lowest coverage in `rb cov summary`. Use `rb cov module` to see the missed points in one module. For the template example, run `uv run rb cov module demo_tiny_alu --all` from `verif/demo_tiny_alu` to include the points the tests hit.

`rb cov` reads the saved artefacts without changing them. Set `--cov-dir` to select a run. Otherwise it uses the newest `cov_dir/manifest.json` under the project root. Replace `blk` and `verif/blk/cov_dir` in the examples with your module name and coverage directory.

```bash
rb cov summary
rb cov summary --limit 0
rb cov summary --by-source
rb cov summary --cov-dir verif/blk/cov_dir
rb cov module blk
rb cov module blk --all
```

- `summary` reports run and test totals and the coldest files. `--limit 0` shows all files. `--by-source` shows the same files with source-point figures.
- `module` reports the points of exactly the named module, and `--all` includes hit points as well as misses. Module figures are per elaboration.

An unknown module exits 2 and lists close candidates. With `--machine`, both totals blocks are always present. `rb mcp` exposes the same data as `cov_summary` and `cov_module`, with no hub needed; see [The MCP server](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/graph/#the-mcp-server).
