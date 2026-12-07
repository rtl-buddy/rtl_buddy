## An overridden blackbox needs a LEF and Liberty master under OpenROAD

If a port-only blackbox has no physical and timing library views, overriding its parameters can make OpenROAD reject the structural netlist with `STA-0171`. Supply LEF and Liberty, or use the module's default parameters. [Instance a parameterised block](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr/#instance-a-parameterised-block)
