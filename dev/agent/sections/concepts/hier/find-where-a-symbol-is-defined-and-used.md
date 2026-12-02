## Find where a symbol is defined and used

Three `rb hier-query` verbs answer source-level questions the hierarchy cannot: where a signal is driven and read, where a parameter or typedef is used, and who calls a function.

```bash
rb hier-query demo_top find-definition demo_fifo.wr_ptr
rb hier-query demo_top find-references demo_fifo.wr_ptr
rb hier-query demo_top callers-of demo_pkg.next_ptr
```

They need `verible-verilog-kythe-extractor` (it ships in the Verible release; check with `rb tool-check --explain verible-kythe-extractor`) and `rtl-buddy-sch >= 0.16.0`. An older renderer fails with an upgrade message.

- A name is a declaration-scope chain joined with `.`: `demo_pkg.WIDTH`, `demo_fifo.wr_ptr`. These are module and package names, not instance paths. A shorter name matches every symbol whose qualified name ends with it, so `wr_ptr` alone returns each `wr_ptr` in the model.
- The answer is one JSON object. `results` lists each site with `name`, `qualified_name`, `kind`, `scope` and a `location` (`file`, start and end line and column). A reference also carries the `definition` it resolves to, and its `kind` is `ref`, `call` or `import`.
- Read `complete` before trusting an empty or short answer. It is `false` when the indexer skipped a file or reported a problem; `unindexed_files` and `diagnostics` say which.
- A name that matches nothing exits 1. A symbol with no references or callers is a valid empty answer and exits 0.

Names resolve in filelist order, so a package must precede the files that use it. The indexer does not follow an `import` in a module header (`module m import p::*;`), and it produces no references for macro uses or for hierarchical names through a generate block (`g[0].w`).
