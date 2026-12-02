# Pad ring for the `rb pnr` OpenROAD flow (`floorplan.pad-ring` and the PDK
# entry's `pad-ring`), substituted into pnr.tcl only when the run has a pad ring.
#
# `rb::pad_ring::place` runs after the floorplan, before the tie cells and
# macro placement: it checks the lists against the netlist's pads, places the
# pads with OpenROAD's pad placer, then the corners and the pad fill, and
# removes the IO rows. `rb::pad_ring::terminals` runs after the power grid's
# global connections and before `pdngen`, or where `place_pins` would without a
# grid: it connects the ring by abutment and makes each pad's bond pin the
# terminal of its net.
#
# `offsets` and `check_lists` are plain list handling and arithmetic, so
# tests/test_pnr_pad_ring.py runs them under a bare Tcl interpreter.

namespace eval rb::pad_ring {}

proc rb::pad_ring::round_nm {value} {
    return [expr {double(round($value * 1000)) / 1000}]
}

# Where the pads of one side start, in microns from the start of the side's
# pad row, for pads `widths` wide on a row `length` long. The pads are spread
# evenly: the gap between two pads is the even share of the free length, one
# gap more than pads, rounded down to a multiple of `step`; the two ends take
# what is left, which must be a multiple of the IO site width `site`. An error
# names `where`.
proc rb::pad_ring::offsets {where length widths step site} {
    set count [llength $widths]
    if {$count == 0} {
        return {}
    }
    set total 0.0
    foreach width $widths {
        set total [expr {$total + $width}]
    }
    if {$total > $length + 1e-9} {
        error [format "%s: the pads are %g um wide in all, more than the %g um the side holds (floorplan.pad-ring)" \
            $where [round_nm $total] [round_nm $length]]
    }
    set free [expr {$length - $total}]
    set gap [round_nm [expr {floor($free / ($count + 1) / $step + 1e-9) * $step}]]
    set margin [round_nm [expr {($free - $gap * ($count - 1)) / 2.0}]]
    set sites [expr {$margin / $site}]
    if {abs($sites - round($sites)) > 1e-6} {
        error [format "%s: the %g um left at each end of the side is not a whole number of %g um IO sites; change the die size or the pads (floorplan.pad-ring)" \
            $where $margin $site]
    }
    set positions {}
    set at $margin
    foreach width $widths {
        lappend positions [round_nm $at]
        set at [expr {$at + $width + $gap}]
    }
    return $positions
}

# The problems with the side lists `listed` (a list of names) against the pad
# instances `pads` of the netlist: a name listed twice, a listed name that is
# no pad instance, a pad instance that is not listed. Names compare as the
# netlist spells them. Returns a list of messages, empty when every pad is
# listed exactly once.
proc rb::pad_ring::check_lists {listed pads} {
    set problems {}
    set seen [dict create]
    foreach name $listed {
        dict incr seen $name
    }
    dict for {name count} $seen {
        if {$count > 1} {
            lappend problems "$name is listed $count times"
        }
    }
    set known [dict create]
    foreach name $pads {
        dict set known $name 1
    }
    foreach name [dict keys $seen] {
        if {![dict exists $known $name]} {
            lappend problems "$name is not a pad instance of the netlist"
        }
    }
    foreach name $pads {
        if {![dict exists $seen $name]} {
            lappend problems "pad $name is not listed"
        }
    }
    return $problems
}

# `name` with the backslashes OpenROAD puts before brackets removed: a
# netlist's `bidir[0].pad` is `bidir\[0\].pad` in the database.
proc rb::pad_ring::unescaped {name} {
    return [string map {"\\[" "[" "\\]" "]"} $name]
}

proc rb::pad_ring::is_pad {master} {
    return [string match PAD* [$master getType]]
}

# The pad instances of the netlist, as the netlist spells them, name -> inst.
proc rb::pad_ring::netlist_pads {block} {
    set pads [dict create]
    foreach inst [$block getInsts] {
        if {[is_pad [$inst getMaster]]} {
            dict set pads [unescaped [$inst getName]] $inst
        }
    }
    return $pads
}

proc rb::pad_ring::um {dbu} {
    return [expr {double($dbu) / [[ord::get_db_block] getDbUnitsPerMicron]}]
}

# Place the pad ring. `sides` maps south, east, north and west to the pad
# instance names along that side, in order of increasing x (south, north) or
# y (east, west). `config` is a dict with io_site, corner_site, corner, fill
# (list of masters), edge (um) and step (um, empty for the IO site width).
# Each placed pad is reported on a `RB-FLOORPLAN-PAD: x y orientation name`
# line in DBU, which rb compares with the routed DEF.
proc rb::pad_ring::place {sides config} {
    set block [ord::get_db_block]
    set pads [netlist_pads $block]
    set listed {}
    foreach side {south east north west} {
        lappend listed {*}[dict get $sides $side]
    }
    set problems [check_lists $listed [dict keys $pads]]
    if {[llength $problems] > 0} {
        set more [expr {[llength $problems] > 3 ? " (+[expr {[llength $problems] - 3}] more)" : ""}]
        error "floorplan.pad-ring: [join [lrange $problems 0 2] {; }]$more"
    }
    set io_site [pad::find_site [dict get $config io_site]]
    set corner_site [pad::find_site [dict get $config corner_site]]
    set edge [dict get $config edge]
    make_io_sites \
        -horizontal_site [dict get $config io_site] \
        -vertical_site [dict get $config io_site] \
        -corner_site [dict get $config corner_site] \
        -offset $edge
    set die [$block getDieArea]
    set die_w [um [$die dx]]
    set die_h [um [$die dy]]
    set corner_w [um [$corner_site getWidth]]
    set corner_h [um [$corner_site getHeight]]
    set site_w [um [$io_site getWidth]]
    set rows {south IO_SOUTH east IO_EAST north IO_NORTH west IO_WEST}
    puts "RB-FLOORPLAN-DBU: [$block getDbUnitsPerMicron]"
    foreach side {south east north west} {
        set names [dict get $sides $side]
        if {$side in {south north}} {
            set length [expr {$die_w - 2 * $edge - 2 * $corner_w}]
            set start [expr {$edge + $corner_w}]
        } else {
            set length [expr {$die_h - 2 * $edge - 2 * $corner_h}]
            set start [expr {$edge + $corner_h}]
        }
        set widths {}
        foreach name $names {
            lappend widths [um [[[dict get $pads $name] getMaster] getWidth]]
        }
        set step [dict get $config step]
        if {$step eq ""} {
            set step $site_w
        }
        set offsets [offsets "floorplan.pad-ring.$side" $length $widths $step $site_w]
        foreach name $names offset $offsets {
            set inst [dict get $pads $name]
            place_pad -row [dict get $rows $side] \
                -location [round_nm [expr {$start + $offset}]] \
                -master [[$inst getMaster] getName] [$inst getName]
            $inst setPlacementStatus LOCKED
            lassign [$inst getLocation] x y
            puts ">>>   $side: $name at ([format %.3f [um $x]], [format %.3f [um $y]]) um [$inst getOrient]"
            puts "RB-FLOORPLAN-PAD: $x $y [$inst getOrient] [$inst getName]"
        }
    }
    place_corners [dict get $config corner]
    foreach row {IO_SOUTH IO_EAST IO_NORTH IO_WEST} {
        place_io_fill -row $row {*}[dict get $config fill]
    }
    remove_io_rows
    set corner [dict get $config corner]
    foreach inst [$block getInsts] {
        set master [$inst getMaster]
        if {[is_pad $master] || [$master getName] eq $corner} {
            $inst setPlacementStatus LOCKED
        }
    }
    puts ">>>   [llength $listed] pad(s), corners and pad fill placed"
}

# Connect the ring by abutment and place each listed pad's bond terminal:
# for a pad whose master is in `terminals` (master -> pin), that pin's shape
# becomes a pin of the top-level port on its net. A net without a port, such
# as a supply net the global connections made, gets a supply port of its own
# name.
proc rb::pad_ring::terminals {sides terminals} {
    set block [ord::get_db_block]
    connect_by_abutment
    set pads [netlist_pads $block]
    set placed 0
    foreach side {south east north west} {
        foreach name [dict get $sides $side] {
            set inst [dict get $pads $name]
            set master [[$inst getMaster] getName]
            if {![dict exists $terminals $master]} {
                continue
            }
            set pin [dict get $terminals $master]
            set iterm [$inst findITerm $pin]
            if {$iterm eq "NULL" || $iterm eq ""} {
                error "floorplan.pad-ring: $master has no pin $pin (pad-ring.bond-terminals)"
            }
            if {[$iterm getNet] eq "NULL"} {
                error "floorplan.pad-ring: $name/$pin is on no net; connect it in the netlist or the power grid's global connections"
            }
            pad::place_terminals [list $iterm] 0
            incr placed
        }
    }
    # The pad placer makes a supply net's terminal an input port; setting the
    # IO type makes it a supply port in the timing network too, so the
    # netlists treat it as one.
    foreach bterm [$block getBTerms] {
        set type [[$bterm getNet] getSigType]
        if {$type in {POWER GROUND} && ([$bterm getSigType] ne $type || [$bterm getIoType] ne "INOUT")} {
            $bterm setSigType $type
            $bterm setIoType INOUT
        }
    }
    puts ">>>   $placed bond terminal(s) placed"
}
