# Routing kept through parasitic extraction in the `rb pnr` OpenROAD flow.
#
# Substituted into pnr.tcl around `extract_parasitics` when the PDK declares
# `rcx-rules`. OpenRCX rewrites each net's wire in path order and drops the
# detailed router's patches, the metal it adds where a shape is below the
# layer's minimum area, so the DEF, database and GDS written afterwards lack
# them. `keep` copies each routed wire into the net's global wire, which is
# unused after detailed routing; `restore` puts the copy back once the SPEF is
# written, and the reports read that SPEF.

namespace eval rb::rcx_wires {
    variable kept {}
}

proc rb::rcx_wires::keep {} {
    variable kept
    set kept {}
    foreach net [[ord::get_db_block] getNets] {
        set wire [$net getWire]
        if {$wire eq "NULL" || [$net getGlobalWire] ne "NULL"} {
            continue
        }
        [odb::dbWire_create $net 1] append $wire
        lappend kept $net
    }
}

proc rb::rcx_wires::restore {} {
    variable kept
    foreach net $kept {
        set copy [$net getGlobalWire]
        set wire [$net getWire]
        if {$wire ne "NULL"} {
            odb::dbWire_destroy $wire
        }
        [odb::dbWire_create $net 0] append $copy
        odb::dbWire_destroy $copy
    }
    set kept {}
}
