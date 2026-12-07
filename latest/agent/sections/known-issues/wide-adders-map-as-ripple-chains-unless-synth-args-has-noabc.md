## Wide adders map as ripple chains unless `synth-args` has `-noabc`

Yosys runs an earlier generic ABC pass with `dc2`. Leaving `dc2` out of the mapped-run script cannot undo that pass. Add `-noabc` to the effort's `synth-args` to keep the initial log-depth carry networks. [ABC settings](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/synthesis/#choose-the-mapped-run-abc-script)
