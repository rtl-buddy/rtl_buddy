## Name the clocks in the SDC

The analyzer learns the clock domains from the SDC file in `constraints`. Create each clock and say which clocks are asynchronous to each other.

```tcl
create_clock -name apb_clk -period 10.0 [get_ports apb_clk]
create_clock -name cclk    -period 6.0  [get_ports cclk]
set_clock_groups -asynchronous -group {apb_clk} -group {cclk}
```

Give a synchronously sampled reset an input delay on its clock, as you would a data input. Without it the analyzer cannot place the reset in a domain and reports the omission.
