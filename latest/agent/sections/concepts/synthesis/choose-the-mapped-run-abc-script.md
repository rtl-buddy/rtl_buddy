## Choose the mapped-run ABC script

Use `abc-script` to change ABC's commands when mapping to a Liberty library. `default` and `delay` select built-in presets. The default omits two Yosys steps that can turn adders into ripple chains or stall on deep arithmetic. [Known Issues](https://rtl-buddy.github.io/rtl_buddy/latest/known-issues/#the-mapped-run-abc-script-leaves-out-two-steps-of-yosys-default)

Set another script in an effort, or for one run in `tool_overrides.yosys.abc_script`:

```yaml
cfg-synth-efforts:
  - name: large
    yosys:
      synth-args: -noabc
      abc-script: "strash; dretime; map {D}"
```

- rtl_buddy keeps `-liberty` and `-dont_use`. With an SDC clock it also passes `-D <period_ps>`, the shortest SDC period in picoseconds, on both backends; `tool: yosys` also appends `stime -p`, whose report gives the run's WNS. Write `{D}` where a mapping command should take the delay target. An SDC that yields no period warns `synth.sdc_no_clock`, and says so when the script uses `{D}`, which is then empty and ABC maps with no delay target. Without an SDC, `{D}` is empty and nothing is logged. To map with no delay target, as Yosys does without `-D` and OpenROAD-flow-scripts does, write a script without `{D}`.
- Write the script on one line, with commands separated by `;` and no double quotes. A multi-line value or a double quote is a configuration error. Yosys replaces commas with spaces.
- `strash; dretime; map {D}` is the script of `abc -fast`. It maps a large flat design much faster than the default, at some cost in quality.
- `abc-args` applies only to unmapped `tool: yosys` runs, as `abc <abc-args>`. A mapped run ignores it and warns `synth.abc_args_ignored`.
- `synth` runs Yosys' generic `abc`, whose script includes `dc2`, before the mapped-run ABC step. Add `-noabc` to `synth-args` to keep log-depth carry networks.

### Give ABC a driving cell and output load

Without one, ABC treats every primary input of the logic it maps, including every flop output, as an ideal driver. `buffer -p` then leaves a flop driving thousands of pins, and OpenROAD's synthesis-stage `repair_design` does not split the net before placement. Set a driving cell and output load on the synth platform:

```yaml
cfg-synth-platforms:
  - name: asap7_rvt_ff
    pdk: asap7
    abc-driving-cell: BUFx2_ASAP7_75t_R
    abc-output-load: 1.0      # femtofarads on each primary output
```

- rtl_buddy writes them to `abc.constr` in the artefact directory and passes `abc -constr abc.constr` on both backends. Yosys reads the file before `abc-script`, so it applies to any script.
- They matter to ABC's buffering, sizing and timing commands. Add them to the script, for example `...; &nf {D}; &put; buffer -p; upsize {D}; dnsize {D}`.
- Either key works alone. Both are off by default because no cell name suits every PDK. Pick a small buffer from the corner's Liberty.
- A driving cell ABC cannot find in the mapped library is only an ABC log line; rtl_buddy warns `synth.abc_driving_cell_missing`.
- Both values join the run's options fingerprint only when set.

### Keep prefix adders log-depth with the `delay` preset

`synth-args: -noabc -extra-map +/choices/kogge-stone.v` asks Yosys for a Kogge-Stone carry network; `sklansky.v` and `han-carlson.v` are the other `+/choices/` maps. The `default` preset can undo it:

- ABC maps the whole flattened module as one network, with one required time: the deepest arrival anywhere in the module. A `-D` target does not change this.
- `&dch -f` adds structural choices, and `&nf` area recovery uses them to rebuild every adder with slack in that view as a low-area ripple chain. An adder off the module's critical path loses its log depth because of unrelated logic beside it.

The `delay` preset omits `&dch -f` to keep those networks.

When `abc-script` is unset and the `synth-args` of the run pass `-extra-map +/choices/<map>`, the run uses `delay` instead of `default` and logs `synth.abc_delay_preset` at INFO. Set `abc-script: default`, or a script, to keep choices.

`delay` can shorten the adder's path at the cost of area or a longer critical path elsewhere in the module. Compare both presets on your design.
