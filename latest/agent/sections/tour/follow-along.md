## Follow along

Install [uv](https://docs.astral.sh/uv/) and clone the [example project](https://github.com/rtl-buddy/rtl-buddy-project-template). You’ll need Verilator, Clang, and Make to run the first test. Each later example names the extra tools or results it uses.

```bash
git clone https://github.com/rtl-buddy/rtl-buddy-project-template
cd rtl-buddy-project-template
uv sync --locked --python 3.11
```

Run each example from the template root. Use `uv run rb tool-check` to see which external tools RTL Buddy can find. For example, `uv run rb tool-check --explain verilator` shows which version it found and gives installation hints. [Tools by workflow](https://rtl-buddy.github.io/rtl_buddy/latest/install/#external-tools-by-feature)
