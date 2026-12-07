## FPGA bitstream generation relaxes two I/O DRCs

Vivado downgrades NSTD-1 and UCIO-1 for bitstream generation. `drc.rpt` retains their original severity. Add the missing `IOSTANDARD` and `LOC` constraints before programming hardware.
