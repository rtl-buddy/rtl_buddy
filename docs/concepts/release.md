---
description: Cut an obfuscated and encrypted customer release of a design with rb release, keep released names stable, ship constraints that still match, and verify the package before it leaves.
---

# Customer releases

Use `rb release` to package a design for a customer. The package contains protected source files, a testbench the customer can use to check their setup, and any release notes and user guides you supply. When you ship timing constraints, the flow rewrites the object names to match the protected sources.

## Install the tools

`rb release` needs `verible-verilog-obfuscate` (part of Verible), Synopsys VCS for IEEE-1735 encryption, and the tools your verification command runs. Check with `rb tool-check --required-for release`. If you ship rewritten timing constraints, you also need the `tcl` constraint reader, which uses Python's `tkinter`. Run `rb tool-check` to see which reader is active. [Tool Dependency Check](tool-check.md)

## Try a release before archiving it

Keep each deliverable in its own directory, such as `release/acme_cut/`. Set the design model, testbench, verification command, and package contents in its [`release.yaml`](../reference/yaml.md#releaseyaml). Commit the configuration and inputs, then build and verify a trial from a clean checkout at the project root:

```bash
rb release -c release/acme_cut/release.yaml --trial
```

Look for a passing result and `<name>-<version>.tar.gz` under `release/acme_cut/artefacts/<name>-<version>/`. The flow checks the testbench on the original sources, the renamed sources and the unpacked package. If verification fails, read the logs in `verify/` beside the package output. [Verification](#verification)

Run `rb release -c release/acme_cut/release.yaml` from a clean tree when you want to archive a verified release. From the directory containing `release.yaml`, omit `-c` and use these options for specific tasks:

```bash
rb release --allow-dirty --no-verify     # quick look from a work-in-progress tree
rb release --reproduce /path/to/maps/1.0.0.json   # at the release's commit: re-cut it and compare
rb release --csr-only                    # write only the customer register map
```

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

Use a preserved interface or a package for the types and constants the testbench needs. Every identifier a readable file uses keeps its spelling throughout the package. A testbench reference to another design unit fails unless it is listed in `testbench.allow-design-refs`. Verification catches hierarchical references into encrypted modules. [Known Issues](../known-issues.md#rb-release-keeps-every-name-a-clear-file-uses)

### Stable names across releases

`obfuscation.continue-from: previous` (the default) starts each release from the newest older release's map in `maps/`, so a name keeps its released spelling from one drop to the next and a consumer's constraints and reports stay valid. New names get new spellings. A version whose map already exists is refused unless `--force` is given, because the archived map is the only way to read a release's names later.

Only a verified release from a clean tree archives its map and manifest in `maps/`. Every input must be tracked and unchanged, including files in submodules. An ignored header earlier on the include path can shadow the committed one. With `--trial`, `--allow-dirty`, or `--no-verify`, the map and manifest stay in the artefact directory.

## Reproducing a release

Use the archived manifest and map to verify that a release can be built again from its original commit. The map keeps the published names stable. IEEE-1735 encryption uses a fresh session key on each run, so compare the plaintext digests recorded in the manifest.

Run `rb release --reproduce <manifest>` at the commit recorded in `maps/<version>.json`. It pins names to the archived map, checks each file's plaintext SHA-256, and leaves the archive alone. The manifest also records source hashes and tool versions.

## Constraints

Each `design.constraints` entry names an SDC file and the preserved module it constrains (`scope`). The file is evaluated in the constraint reader's Tcl interpreter, so variables and loops are expanded, and written back out with:

- each `get_ports` pattern checked against the scope module's ports, failing on a pattern that matches none;
- each `get_cells` / `get_pins` / `get_nets` path translated segment by segment through the name map, including `_reg` and bit-select suffixes;
- `get_clocks` and the `all_*` queries passed through.

A wildcard that would have to match renamed names, `-filter`, and `source` cannot be translated faithfully and fail the release; list the objects explicitly. The rewritten files ship under `design/constraints/`.

A constraint script that queries the design while it runs (`get_property`, loops over `all_inputs`) cannot be evaluated without a netlist. Give it `mode: verbatim`: it ships unchanged after a check that it names no internal objects (`get_cells`, `get_pins`, `get_nets`) and that each literal `get_ports` pattern matches a port of its scope. Patterns built from variables are not checked.

## Customer registers

The `csr:` section ships the registers software may use, generated from the design's SystemRDL. It needs the `release-csr` extra (`uv add 'rtl_buddy[release-csr]'`).

Each entry in `csr.windows` is one address map (`rdl`, `top`) at an absolute `base`. Several windows may share one RDL, as alias decoders of the same register block do. A register ships when both hold:

- it is eligible: the `gate` user-defined property is true on it, or on an enclosing regfile or memory. With no `gate`, every register is eligible. An internal register never ships, whatever the whitelist says;
- a `csr.registers` entry matches it, or an enclosing regfile or memory. `match` is a glob on `<window>.<path>`, the instance names joined by `.` without array indices, so `dma.ch.*` takes every register of the `ch` regfile array.

Every register and memory not selected is removed, and so is every signal. User-defined properties never ship, because they are internal annotations. A reference whose target was removed is dropped (the log lists them as `release.csr_refs_dropped`). The shipped RDL gives every instance its explicit offset, so removing a register never moves another. An entry that ships nothing, a window left empty, and an `obfuscate-fields` pattern that matches no field are all errors.

`obfuscate-fields` lists field-name globs to hide in the registers the entry selects. Each such field keeps its bit position, width, access and reset value, so software can still write the register while preserving the field. It ships as `f<lsb>` (`f4` for bits `[7:4]`), with no `name`, `desc` or `encode`.

The map ships clear in `csr/`, under `csr.name` (default `<name>_csr`):

| File | Contents |
|---|---|
| `<csr name>.rdl` | Each window's selected registers, and a top address map `<csr name>` that places every window at its base. The flow compiles this file on its own before generating the others from it |
| `<csr name>.h` | C header from PeakRDL cheader: register structs and per-field `_bm`, `_bp`, `_bw` and `_reset` macros |
| `<csr name>.svh` | `` `define <prefix>_<WINDOW>_<PATH> `` with the absolute address, plus `_RESET` and per-field `_<FIELD>_LSB` and `_<FIELD>_WIDTH`; array elements carry `_<index>` |
| `<csr name>.md` | Register map: address, reset value and fields per register |

The RDL sources and the files they `` `include `` are release inputs, so they must be committed. The internal manifest records the register count per window and the digest of each `csr/` file, and `--reproduce` requires them unchanged. `rb release --csr-only` writes only `artefacts/<name>-<version>/csr/` and needs neither Verible nor VCS. Use it to regenerate anything derived from the map, such as testbench register scripts.

## Verification

`verify.command` runs in a copy of each stage tree (`src`, `obf`) and in the unpacked tarball (`pkg`), from the release root, with `RELEASE_ROOT` and `RELEASE_STAGE` set. A stage passes when the command exits 0 and its output matches `verify.pass`. When `verify.compare` is set, the lines it matches must be identical in every stage, so a rename that changes behaviour cannot ship. Logs are in `artefacts/<name>-<version>/verify/`.

The flow also checks that obfuscated files keep their length and lose the renamed identifiers, and that encrypted files contain only their protected envelope. For macro string quotes and token pasting that joins name pieces, see the [workaround](../known-issues.md#rb-release-cannot-obfuscate-token-pasted-macro-names). Under `obfuscation.token-paste: preserve`, the manifest lists protected spellings in `token_paste_preserved`.

## The package

```text
<name>-<version>/
  RELEASE_NOTES.md        # from package.notes
  MANIFEST                # sha256 and protection level of every file
  sim.f                   # every file of every directory, in compile order
  docs/                   # package.docs
  design/<top>.f          # the design's files, defines and external references
  design/*.svp, *.svh     # protected sources
  design/constraints/     # rewritten SDC
  csr/                    # customer register map: .rdl, .h, .svh, .md (csr:)
  <dir>/<dir>.f, <dir>/...# files a `dir:` rule moved, such as models the consumer replaces
  verif/tb.f, verif/...   # testbench, design files moved to verif/, testbench.extra-files
```

Design files ship in `design/` and testbench files in `verif/`. A `design.files` or `testbench.files` rule with `dir:` ships the matching files in another directory instead: behavioural memories and cells the consumer replaces with their own, or simulation-only support code that does not belong with the synthesisable sources. Each directory gets a filelist of its own files, and `sim.f` lists all of them in the original compile order, so packages still precede their users when files are split across directories. Paths in every filelist are relative to the release root.

The tarball is `artefacts/<name>-<version>/<name>-<version>.tar.gz`. The `stage/` directories beside it are internal: `stage/src` and `stage/obf` hold readable sources and must not be shipped.

See the [`release.yaml` reference](../reference/yaml.md#releaseyaml) for every key.
