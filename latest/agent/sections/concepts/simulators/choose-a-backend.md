## Choose a backend

| Capability | Verilator | Icarus 12 | xezim |
| --- | --- | --- | --- |
| SystemVerilog procedural code | Yes | Yes | Yes |
| Concurrent SVA and `cover property` | Yes | No | Yes |
| `interface class` frameworks | Yes | No | Yes |
| RTL Buddy line/toggle coverage | Yes | No | Yes (statement-level) |
| cocotb through VPI | Yes | Yes | Yes (VCS-flavour VPI library) |
| Default waveform | FST | VCD | FST, with `--fst` |

xezim checks syntax and elaboration during compilation. During simulation, RTL Buddy uses `--error-exit` so `$error` and assertion failures give a nonzero exit status, even if the test printed a verdict marker.

xezim reports a failed assertion or `$error` as `** Error: <message>` followed by a `Time: … Scope: …` line. For an assertion without an action block, the message is `Assertion error.`. For `else $error(...)` or a standalone `$error`, it uses the message you supply. Set `assertions: true` to count these reports in the test result. See [Interpret assertion results](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/abv-simulation/#interpret-assertion-results).

- `$dumpfile`/`$dumpvars` do nothing without `--wave`. Put `--wave`, or `--fst dump.fst`, in the builder's `compile-time` options for the modes that need waves.
- xezim stops at `--max-time`, 100 ms of simulated time by default. Raise it in `compile-time` for longer tests.
- xezim is built from source: `cargo build --release` in a [xezim](https://github.com/aionhw/xezim) checkout (Rust 1.92+). `rb tool-check` lists it as optional.

If a suite must run on Icarus, gate unsupported constructs. Use [expected failures](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/expected-failures/) only when the failure mode is understood.
