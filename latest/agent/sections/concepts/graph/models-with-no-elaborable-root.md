## Models with no elaborable root

The design tier starts at the model’s `top:` module, which defaults to the model name. If your library or vendored filelist uses a different name, set `top:` to its root module. If the entry has no root module, such as a standalone SystemVerilog `interface`, set `graph: false` in [`models.yaml`](https://rtl-buddy.github.io/rtl_buddy/latest/reference/yaml/#modelsyaml).

- A `graph: false` model is listed under the design tier's `skipped` entries, not `failures`, and does not change the exit code even with `--strict`. If every model in scope opts out, the whole tier is `skipped`.
- Its cocotb testbenches and synth, CDC and FPGA runs that would elaborate the same root are skipped with it, and a hierarchy exported earlier is deleted.
- The model keeps its config-tier node, so `spec:` and test references resolve, but it has no edge into the design tier. A model outside the `--model` or `-c` selection is treated the same way.
- `rb hier`, `rb hier-query` and `rb axi-profile` ignore `graph: false`.
