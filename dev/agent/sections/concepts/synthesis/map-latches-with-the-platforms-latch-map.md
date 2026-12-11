## Map latches with the platform's latch map

A level-sensitive latch, such as the enable latch of a clock gate written in RTL, is a Yosys `$_DLATCH_P_` or `$_DLATCH_N_` cell after `synth`. From Yosys 0.69, `dfflibmap` maps it to a latch cell of the Liberty, and stops with `D latches are not supported` when the Liberty has none it can use. Before 0.69, `dfflibmap` maps flops only: `write_verilog` prints the latch as an `always @*` block, and OpenROAD's `read_verilog` rejects the netlist with `STA-0171 ... syntax error`. Name a Yosys techmap file for the library's latches on the synth platform:

```yaml
cfg-synth-platforms:
  - name: asap7_rvt_tt
    pdk: asap7
    latch-map: pdk/asap7/yoSys/cells_latch_R.v
```

- The map runs before `dfflibmap`, so it also chooses the latch cell where `dfflibmap` would pick one, as in ORFS.
- A relative path resolves against `root_config.yaml`. ORFS platforms ship the file and name it `LATCH_MAP_FILE` in their `config.mk`; rtl_buddy does not read `config.mk`, so name it here.
- Mapped runs on both backends write `techmap -map <file>` after `synth`, `chformal -remove` and any clock gating, and before `dfflibmap`, as ORFS's synth script does.
- A `latch-map` that does not exist stops the run before Yosys starts.
- The file's sha256 joins the run's options fingerprint only when set, so editing the map re-runs synthesis.
