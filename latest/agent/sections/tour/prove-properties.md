## Prove properties

Use formal verification to check rules such as whether a counter clears on reset. Install [the formal tools](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/fpv/#install-the-formal-toolchain) and the template’s [Yosys slang plugin](https://github.com/rtl-buddy/rtl-buddy-project-template/tree/main/tools/yosys-slang) for these assertions. Set `RTL_BUDDY_SLANG_PLUGIN` to the built `slang.so`; without it `rb fpv` stops with a `frontend=slang requires` error.

```bash
(cd fpv/demo_abv/demo_abv_features && uv run rb fpv)
```

Both example runs report `PASS` in bounded model checking, which checks behavior up to the configured depth. One property is marked *vacuous* because the run never reached the condition that would trigger it. Review the assumptions and check whether you can reach that condition before relying on the result. When a run produces a counterexample, `rb wave-fpv` opens the trace. [Formal property verification](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/fpv/#check-proof-quality)
