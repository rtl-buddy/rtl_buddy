## `rb release` keeps every name a clear file uses

A local called `count` in a readable testbench prevents renaming `count` in design files. Use the preserved interfaces and a package for testbench types. References to other design units require `testbench.allow-design-refs`; the manifest reports separately forced-clear units under `forced_clear_units`. [Which names are kept](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/release/#which-names-are-kept)
