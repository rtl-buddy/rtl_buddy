## Place a pad ring

A chip's IO goes through pads around the die edge. `floorplan.pad-ring` lists the pad instances along each edge, and the PDK's `pad-ring` entry says how to place them:

```yaml
    floorplan:
      die-area: [0, 0, 1936, 2531]
      core-area: [442, 442, 1494, 2089]
      pad-ring:
        south: [clk_pad, rst_n_pad, "dvss_pads[0].pad", "bidir[0].pad"]
        east: ["bidir[1].pad", "bidir[2].pad"]
        north: ["analog[0].pad", "dvdd_pads[0].pad"]
        west: ["inputs[0].pad"]
```

- Each edge lists its pads in order of increasing x (south, north) or y (east, west), named as the netlist names them, without backslashes. A pad is an instance whose LEF class is `PAD`.
- Every pad of the netlist is listed exactly once. A name listed twice fails at load; a pad left out, or a name that is no pad, fails the floorplan.
- The pads of an edge are spread evenly between the corners. The gap between two pads is the free length's even share, one gap more than pads, rounded down to the PDK's `spacing-step`; the two ends take what is left, which must be a whole number of IO sites.
- After the pads, the PDK's corner cell fills each corner and its pad fill cells close the gaps.
- The pads' bond pins become the top-level ports, so the run places no IO pins and buffers no ports. `floorplan.pins`, `pins-file`, `pins-complete`, `pin-constraints`, `buffer-ports` and `harden` are errors with a pad ring, and the run needs `die-area` and `core-area`, both rectangles.
- After routing, each pad is compared with the routed DEF like a located macro.

The PDK entry:

```yaml
    pad-ring:
      io-site: GF_IO_Site
      corner-site: GF_COR_Site
      fake-sites:                        # sites the pad LEFs name and the tech LEF lacks
        GF_IO_Site: [0.1, 355]
        GF_COR_Site: [355, 355]
      corner: gf180mcu_fd_io__cor
      fill-cells: [gf180mcu_fd_io__fill10, gf180mcu_fd_io__fill5, gf180mcu_fd_io__fill1]
      bond-terminals: [gf180mcu_fd_io__bi_24t/PAD, gf180mcu_fd_io__dvdd/DVDD]
      edge-spacing: 26                   # µm from the die edge to the pads
      spacing-step: 1                    # µm; unset means the IO site width
```

The flow places the pads after the floorplan, with OpenROAD's ICeWall (`make_io_sites`, `place_pad`, `place_corners`, `place_io_fill`). After reading the power grid's rules and before building the grid, it applies the grid's global connections, connects the ring by abutment, and makes each `bond-terminals` pin the terminal of its net; a supply net's terminal becomes a supply port. Without a `pdn-config` this step runs where `place_pins` would.

The pads' supply pins must be on nets before then. The `pdn-config`'s `add_global_connection` rules cover pad, corner and fill cells like any other, so name the pads' supply pins there. A pad supply that is a net of its own, such as an IO supply kept apart from the core's, gets its rule with `-power` or `-ground`, stays out of `set_voltage_domain`, and so stays out of the core grid. Its supply pad's bond pin gives it a port, which `<top>.routed.pwr.v` declares with the core supplies. A core ring with `-connect_to_pads` reaches the core supply pins of the pads.
