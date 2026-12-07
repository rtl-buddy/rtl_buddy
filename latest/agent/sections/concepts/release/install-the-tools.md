## Install the tools

`rb release` needs `verible-verilog-obfuscate` (part of Verible), Synopsys VCS for IEEE-1735 encryption, and the tools your verification command runs. Check with `rb tool-check --required-for release`. If you ship rewritten timing constraints, you also need the `tcl` constraint reader, which uses Python's `tkinter`. Run `rb tool-check` to see which reader is active. [Tool Dependency Check](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/tool-check/)
