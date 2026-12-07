## What is protected, and how

| Step | Applies to | What it does |
|---|---|---|
| Collect | design model + `testbench.filelist` | Collects the filelists and included headers. Entries under `design.externals` point to the customer's copy. |
| Strip comments | `strip-comments: true` (design default) | Removes comments, keeping line numbers and any comment that matches `obfuscation.keep-comments` (synthesis and simulator directives). |
| Obfuscate | `obfuscate: true` (design default) | Renames identifiers with Verible through one name map shared by every file. |
| Encrypt | `encrypt: true` (design default) | Encrypts with VCS and the release's key file. A filelist entry gains a `p` (`.sv` becomes `.svp`) and an included header keeps its name. |

A testbench defaults to neither obfuscated nor encrypted. `design.files` and `testbench.files` override the defaults per file by base-name glob, and every override carries a `reason`. A rule that matches no shipped file is an error, so the list of exceptions cannot drift from the design.

### Which names are kept

Obfuscation renames a spelling everywhere it appears in the source. The name map keeps the names the customer and the readable testbench need to use:

- the top module's name, ports and parameters, and those of every module in `design.preserve.interfaces`;
- module, port and parameter names declared by external files, so instances of vendor cells still bind;
- every `+define+` name in the filelists, the language's `__FILE__` and `__LINE__`, and the macros tools predefine (`SYNTHESIS`, `VERILATOR`, `VCS`...);
- SystemVerilog's built-in method names (`push_back`, `size`, `len`, `min`...), which the obfuscator would otherwise rename at call sites;
- `design.preserve.identifiers`;
- every identifier used by a shipped file that is not obfuscated, testbench included.

Use a preserved interface or a package for the types and constants the testbench needs. Every identifier a readable file uses keeps its spelling throughout the package. A testbench reference to another design unit fails unless it is listed in `testbench.allow-design-refs`. Verification catches hierarchical references into encrypted modules. [Known Issues](https://rtl-buddy.github.io/rtl_buddy/latest/known-issues/#rb-release-keeps-every-name-a-clear-file-uses)

### Stable names across releases

`obfuscation.continue-from: previous` (the default) starts each release from the newest older release's map in `maps/`, so a name keeps its released spelling from one drop to the next and a consumer's constraints and reports stay valid. New names get new spellings. A version whose map already exists is refused unless `--force` is given, because the archived map is the only way to read a release's names later.

Only a verified release from a clean tree archives its map and manifest in `maps/`. Every input must be tracked and unchanged, including files in submodules. An ignored header earlier on the include path can shadow the committed one. With `--trial`, `--allow-dirty`, or `--no-verify`, the map and manifest stay in the artefact directory.
