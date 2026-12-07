## read_verilog drops an interface instance's own port connections

Yosys can exit 0 after warning that it could not find an interface instance for a child module. A clock or reset on the interface can then be undriven. Use `frontend: slang` and give a synthesis top with interface ports a flat-port wrapper. If you stay on `read_verilog`, set `unresolved-interfaces: error` for interfaces with port connections. [Synthesis](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/synthesis/#gate-unbound-interface-instances)
