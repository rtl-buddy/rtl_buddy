---
description: Route child blocks, publish their physical and timing views, and use them in a parent design.
---

# Harden and Assemble Blocks

Harden a child block when you want to route it once and place it as a fixed macro in a parent layout. Each child run publishes an abstract with the block's geometry, timing, and layout. The parent names the block in its synthesis and P&R settings so both flows use those same views.

## Build the template design from two blocks

Start from the root of a [configured template project](../quickstart.md#set-up-the-project) with `curl`, Yosys, OpenROAD 26Q4 or newer, and KLayout on `PATH`. The setup script downloads the sky130hd process kit and the OpenRAM macro used by the parent. The named runs below build the register block and compute block first, then build the top that uses them.

```bash
./synth/demo_tiny_alu_subsys_hier/download_pdk.sh
pnr_config=pnr/demo_tiny_alu_subsys_hier/pnr.yaml
uv run rb pnr demo_tiny_alu_subsys_sky130_csr_pnr -c "$pnr_config" -l 1000 --synth
uv run rb pnr demo_tiny_alu_subsys_sky130_compute_pnr -c "$pnr_config" -l 1000 --synth
uv run rb pnr demo_tiny_alu_subsys_sky130_asm_pnr -c "$pnr_config" -l 1000 --synth --gds
```

Look for `PASS` on both children before reading the assembly result. Each child's run directory under `pnr/demo_tiny_alu_subsys_hier/artefacts/` has an `abstract/` directory with its LEF, Liberty file, GDS, and `abstract.manifest.json`. The assembly run publishes `demo_tiny_alu_subsys_synth_top.gds` in its own run directory.

If the assembly fails, start with the result description. A missing or stale abstract can stop synthesis before OpenROAD starts, and the description names the child block. For errors from OpenROAD, such as a block power connection error, read the assembly run's `pnr.log`.

## Harden a block

`harden: true` publishes a routed block as a hard macro for a larger design: `abstract/<top>.lef`, `<top>.lib` (timing only), `<top>.gds` and `abstract.manifest.json`, all or nothing (`fail_stage: abstract`).

```yaml
runs:
  - name: alu_block_pnr
    # ...
    platform: sky130hd_tt_block
    harden: true
```

- `<top>.lib` lists supply pins last, the same for staged and one-session runs. `<top>.params.json` records the parameter values; when Yosys cannot elaborate the top it is left out with `pnr.block_params_unrecorded`.
- It forces `--gds` with `gds-mode: strict`, so it needs KLayout and `klayout-tech`. `abstract: {gds: false}` publishes no GDS, records `null` in the manifest and leaves stream-out to `--gds`.
- It needs a single-corner platform.
- It turns on `buffer-ports`, so each port has one buffer and the abstract's pin load does not depend on the internals. Set the platform's `port-buffer`; on sky130hd OpenROAD otherwise picks a delay cell.
- The abstract LEF blocks every layer the block uses over its whole area, following the die outline for a [rectilinear block](#use-a-rectilinear-block-in-a-parent). `abstract: {bloat: 0}` writes real shapes and a number grows them. Use `feedthrough-layers: [met4]` to write real shapes on those layers only, so the parent can route across. Check the parent's DRCs after changing it.
- A parent's `rb power` sees the block as 0 W; run `rb power` on the block.

The parent's top straps cross the block and drop vias onto its supply pins, so the block must leave the top layer free:

- Give the block its own PDK copy whose `pdn-config` straps stop below the parent's. On sky130hd the block uses met1 to met4 with pins on met4, and the parent's straps are on met5.
- Match the block platform's `routing-layers`. The template's `pdn_block.tcl` and `sky130hd_tt_block` show this.
- rb ties each block supply pin to the parent net of the same name, or to the only power or ground net.

A block that must use the top layer, such as one with an OpenRAM sky130 SRAM, exposes its supply pins there, and rb joins each to the parent strap of its net on the same track. For that:

- Build the block's top straps on the parent's width, pitch and net order.
- Place the block a whole number of pitches from the parent's strap offset.
- Define the parent's macro grids with `-cells` or `-instances` instead of `-default`.
- A pin rb cannot join fails the run with `block power: <inst>/<pin> ...`.

## Assemble hardened blocks

A top run names its blocks under `blocks:`, in `pnr.yaml` and in the `synth.yaml` entry it reads. The top's filelist must leave the module a blackbox (a port-only stub).

```yaml
# pnr.yaml
    blocks:
      - {name: alu_block, pnr: alu_block_pnr, pnr-path: ../alu/pnr.yaml}
# synth.yaml (pnr-path required, relative to synth.yaml)
    blocks:
      - {name: alu_block, pnr: alu_block_pnr, pnr-path: ../../pnr/alu/pnr.yaml}
```

- Build blocks first. `rb pnr -c top/pnr.yaml --synth` builds every block, its synthesis and the top in order from a clean tree. `-j N` hardens independent blocks in parallel, each with its own `threads:`.
- A run whose block failed is not attempted (`fail_stage: blocked`, with `blocked_by`).
- The block must use the top's technology LEF and corner. `rb synth` of the top on the Yosys backend also takes a block hardened at another corner of the same technology (a technology LEF of the same content), with a `synth.block_corner_mismatch` warning: Yosys reads the block's Liberty only for its pins and maps the top with the synth platform's cells, so the block's corner reaches neither the netlist nor the reported numbers, and its Liberty `time_unit` is not checked against the cells'. A synthesis with an OpenROAD stage (`openroad.run`) times the block's model and still needs the block's corner, as `rb pnr` does.
- An abstract is refused, naming what changed, when its inputs changed since hardening or a major rb version with different built-in flow steps or defaults hardened it. Re-harden it, or pass `--accept-stale`.
- A top whose blocks cover the core has no rows once rows are cut around them. With no standard cell left to place, rb skips global placement, resize, legalization, CTS and its repairs, the post-CTS and global-route timing repairs, antenna diode insertion and fill, routes the top-level nets, and qualifies the pass with `pnr.no_rows_skip_placement`. Clocks stay propagated, and the `after-timing-repair` hooks of a skipped repair do not run. A top with standard cells, such as port buffers (`buffer-ports`, on by default with `harden`), needs a strip of core rows for them; without one the floorplan stops with `no rows left for N standard cell(s)`.
- A block hardened with `abstract: {gds: false}` has no GDS. A parent's `strict` stream-out (its own `harden` and `rb pnr-export --gds-mode strict` included) fails at setup naming it. A `preview` stream-out, `--png` included, leaves it out of the layout and names it, as in [Stream out GDS and PNG](pnr.md#stream-out-gds-and-png).

## Use a rectilinear block in a parent

When you harden a block with an outline die, the abstract LEF keeps the bounding-box `SIZE` and uses polygons for the outline obstructions. Add an `OVERLAP` layer to the technology LEF so the parent's row cutting, macro placement checks, and blockage checks see the notch. This lets you locate another macro in the notch. RTL Buddy checks other macros by their bounding boxes. [Build a rectilinear block](pnr-floorplan.md#build-a-rectilinear-block)

```text
LAYER OVERLAP
  TYPE OVERLAP ;
END OVERLAP
```

If the layer is missing, the hardening run warns `pnr.abstract_no_overlap_layer` and the parent uses the block's bounding box. Global placement and `macro-cell-halo` use the bounding box even with the layer, so standard cells stay out of the notch. Abut inner-edge pins to their partners or place the pins on outer edges. [Global routing limitation](../known-issues.md#global-route-enters-a-rectilinear-blocks-inner-edge-pins-through-the-block)

## Forward a clock through a hardened block

A block that passes its clock on to an output port, for blocks abutted in a chain, declares it in its SDC as a generated clock of ratio 1:

```tcl
create_generated_clock -name clk_fwd -source [get_ports clk_i] -divide_by 1 [get_ports clk_o]
```

The default timing model can stop the clock at the first block's `clk_i`, leaving downstream blocks unclocked. [Known Issues](../known-issues.md#a-hardened-blocks-timing-model-stops-a-forwarded-clock)

`abstract: {forwarded-clocks: arc}` makes `clk_o` a clock path:

```yaml
    harden: true
    abstract: {forwarded-clocks: arc}
```

- For a generated clock between two ports, use `-divide_by 1`, `-multiply_by 1`, or `-combinational` without a ratio. The abstract replaces that output's timing groups with a combinational arc that carries the block's forwarding delay by output load. Use `-invert` when the output has opposite polarity. An arc with the wrong polarity fails the abstract. Other timing groups are preserved.
- Check `forwarded_clocks` in `abstract.manifest.json` for each arc's `from`, `to`, and `sense`. If a clock on an output is unsupported, `pnr.abstract_forwarded_clock_skipped` warns and the model keeps that output's existing arcs. This also leaves a supported clock on the same output unforwarded. A block without qualifying forwarded clocks warns `pnr.abstract_no_forwarded_clocks`.
- Inside the block, `dont-touch` and `cts-root-taps` keep the forwarding buffer as placed and on the clock's root net, so the arc is that buffer and its wire ([Forward a clock with a root tap](pnr-timing.md#forward-a-clock-with-a-root-tap)).
- The parent needs no SDC for the forwarded clock; a `create_generated_clock` on `u_blk/clk_o` still names it. Sign off with flat timing of the stitched netlist and parasitics: the abstract times the boundary on scalar setup and hold values.

Without the key, restate the forwarded clock on each instance's `clk_o` in the parent's SDC, with the block's forwarding delay as source latency.

## Instance a parameterised block

A hardened block has one parameter set, its synthesis's `params:`. A parent that writes `blk #(.W(16)) u_blk (...)` needs a stub that declares the parameters:

```systemverilog
(* blackbox *)
module blk #(parameter int W = 8) (input logic clk, input logic [W-1:0] d, output logic [W-1:0] q);
endmodule
```

Use `frontend: slang` for such a parent. Before OpenROAD reads it, rb checks each instance against the block and rewrites it to `blk u_blk (...)`:

- every connected port must exist in the abstract with the same width;
- every input must be connected;
- each override must equal the value in `<top>.params.json`.

A mismatch stops the run naming the instance and both values. Re-harden a block that has no record.
