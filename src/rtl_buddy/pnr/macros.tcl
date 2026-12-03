# Per-macro placement directives for the `rb pnr` OpenROAD flow
# (`floorplan.macros` and `floorplan.macros-file`).
#
# Substituted into pnr.tcl at the start of the macro placement stage, only when
# the run has macro directives. `rb::macros::apply` orients the macros,
# records their cell halos, and fixes the ones with a location before RTL-MP
# or a `macro-placement` hook runs. RTL-MP leaves a fixed macro where it is.
#
# `snap` is plain arithmetic, so tests/test_pnr_floorplan_macros.py runs it
# under a bare Tcl interpreter. The fit and overlap checks compare footprints
# (`rb::outline::footprint`), so a macro may sit in another macro's notch.

namespace eval rb::macros {}

# Snap `value` to the nearest multiple of `grid` counted from `origin`. A value
# whose box (`value` to `value + size`) lay inside `lo`..`hi` stays inside:
# rounding that would push it past an edge goes one step the other way.
proc rb::macros::snap {value grid origin lo hi size} {
    if {$grid <= 1} {
        return $value
    }
    set snapped [expr {$origin + int(round(double($value - $origin) / $grid)) * $grid}]
    if {$value + $size <= $hi && $snapped + $size > $hi} {
        set snapped [expr {$snapped - $grid}]
    }
    if {$value >= $lo && $snapped < $lo} {
        set snapped [expr {$snapped + $grid}]
    }
    return $snapped
}

proc rb::macros::um {dbu dbu_per_micron} {
    return [format %.3f [expr {double($dbu) / $dbu_per_micron}]]
}

# `name` with the backslashes OpenROAD puts before brackets removed: a
# netlist's `g_bank[0].u_ram` is `g_bank\[0\].u_ram` in the database.
proc rb::macros::unescaped {name} {
    return [string map {"\\[" "[" "\\]" "]"} $name]
}

# The macro instances `pattern` names, as the RTL and netlist spell instance
# names (`g_bank[0].u_ram`): the instance of that name, else every instance
# whose name matches it with `*` and `?` the only wildcards and brackets
# literal. The database's escaped spelling (`g_bank\[0\].u_ram`) names the same
# instances. A pattern that matches nothing that way is tried as the Tcl glob
# earlier releases took, on the database's name, so a plan written for them
# still works. An error names `where` when nothing matches or a standard cell
# does.
proc rb::macros::match {block where pattern} {
    set plain [unescaped $pattern]
    set insts {}
    foreach name [list $pattern [string map {"[" "\\[" "]" "\\]"} $plain]] {
        set inst [$block findInst $name]
        if {$inst ne "NULL" && $inst ne ""} {
            set insts [list $inst]
            break
        }
    }
    if {[llength $insts] == 0} {
        set glob [string map {"\\" "\\\\" "[" "\\[" "]" "\\]"} $plain]
        foreach inst [$block getInsts] {
            if {[string match $glob [unescaped [$inst getName]]]} {
                lappend insts $inst
            }
        }
    }
    if {[llength $insts] == 0} {
        foreach inst [$block getInsts] {
            if {[string match $pattern [$inst getName]]} {
                lappend insts $inst
            }
        }
    }
    if {[llength $insts] == 0} {
        error "$where: no instance matches '$pattern' (floorplan.macros)"
    }
    foreach inst $insts {
        set master [$inst getMaster]
        if {![$master isBlock]} {
            error "$where: '$pattern' matches standard cell [$inst getName] ([$master getName]); floorplan.macros applies to hard macros only"
        }
    }
    return $insts
}

# Apply `entries`, each {where pattern location orientation halo} with "" for
# an unset key; `location` and `halo` are {x y} in microns. Returns the macros
# in `macros` still to be placed, those without a location.
#
# A macro matched by several entries takes each key from the one entry that
# sets it; two entries setting the same key on one macro is an error. Every
# orientation is applied before any location, so `location` is the lower-left
# corner of the oriented macro whichever entry orients it. A located macro
# inside the core is snapped to the site grid from the core's lower-left corner
# (`grid` is {site_width row_height} in DBU) unless `snap` is 0, and must lie
# inside the core outline `RB_CORE_OUTLINE` when `floorplan.core-area` is one.
# One wholly outside the core, such as a marker cell beside a pad ring, stays
# where it is put and must lie inside the die; one that straddles the core edge
# is an error. Each must be clear of every other fixed macro, and is LOCKED.
# Its cell halo goes into
# the global MACRO_CELL_HALOS. Each fixed macro is reported on a
# `RB-FLOORPLAN-MACRO: x y orientation name` line in DBU, which rb compares
# with the routed DEF.
proc rb::macros::apply {block macros entries grid dbu_per_micron {snap 1}} {
    upvar #0 MACRO_CELL_HALOS cell_halos
    set core [$block getCoreArea]
    set core_box [list [$core xMin] [$core yMin] [$core xMax] [$core yMax]]
    lassign $core_box cx0 cy0 cx1 cy1
    set core_outline {}
    if {[info exists ::RB_CORE_OUTLINE]} {
        set core_outline $::RB_CORE_OUTLINE
    }
    set die [$block getDieArea]
    lassign [list [$die xMin] [$die yMin] [$die xMax] [$die yMax]] dx0 dy0 dx1 dy1
    lassign $grid grid_x grid_y
    if {!$snap} {
        set grid_x 1
        set grid_y 1
    }
    set owner [dict create]
    set located {}
    foreach entry $entries {
        lassign $entry where pattern location orientation halo
        set insts [match $block $where $pattern]
        if {$location ne "" && [llength $insts] != 1} {
            error "$where: '$pattern' matches [llength $insts] macros; a location places exactly one (floorplan.macros)"
        }
        foreach inst $insts {
            set name [$inst getName]
            foreach key {location orientation halo} {
                if {[set $key] eq ""} {
                    continue
                }
                if {[dict exists $owner $name,$key]} {
                    error "$where: macro $name already has a $key from [dict get $owner $name,$key] (floorplan.macros)"
                }
                dict set owner $name,$key $where
            }
            if {$orientation ne ""} {
                $inst setOrient $orientation
            }
            if {$halo ne ""} {
                dict set cell_halos $name $halo
            }
        }
        if {$location ne ""} {
            lappend located [list $where [lindex $insts 0] $location]
        }
    }
    if {[llength $located] > 0} {
        puts "RB-FLOORPLAN-DBU: $dbu_per_micron"
    }
    set fixed {}
    foreach entry $located {
        lassign $entry where inst location
        set name [$inst getName]
        lassign $location x_um y_um
        set bbox [$inst getBBox]
        set width [$bbox getDX]
        set height [$bbox getDY]
        set x [expr {int(round([ord::microns_to_dbu $x_um]))}]
        set y [expr {int(round([ord::microns_to_dbu $y_um]))}]
        set inside [expr {$x >= $cx0 && $y >= $cy0 && $x + $width <= $cx1 && $y + $height <= $cy1}]
        if {$inside} {
            set x [snap $x $grid_x $cx0 $cx0 $cx1 $width]
            set y [snap $y $grid_y $cy0 $cy0 $cy1 $height]
        }
        set boxes [rb::outline::footprint $inst $x $y]
        if {$inside} {
            if {$core_outline ne ""} {
                foreach box $boxes {
                    if {![rb::outline::holds $core_outline $box]} {
                        error [format "%s: macro %s at (%s, %s) um, %s x %s um, does not fit inside the core outline floorplan.core-area (floorplan.macros)" \
                            $where $name $x_um $y_um \
                            [um $width $dbu_per_micron] [um $height $dbu_per_micron]]
                    }
                }
            }
        } elseif {[rb::outline::overlaps [list $x $y [expr {$x + $width}] [expr {$y + $height}]] $core_box]} {
            error [format "%s: macro %s at (%s, %s) um, %s x %s um, does not fit inside the core (%s, %s)-(%s, %s) um (floorplan.macros)" \
                $where $name $x_um $y_um \
                [um $width $dbu_per_micron] [um $height $dbu_per_micron] \
                [um $cx0 $dbu_per_micron] [um $cy0 $dbu_per_micron] \
                [um $cx1 $dbu_per_micron] [um $cy1 $dbu_per_micron]]
        } elseif {$x < $dx0 || $y < $dy0 || $x + $width > $dx1 || $y + $height > $dy1} {
            error [format "%s: macro %s at (%s, %s) um, %s x %s um, does not fit inside the die (%s, %s)-(%s, %s) um (floorplan.macros)" \
                $where $name $x_um $y_um \
                [um $width $dbu_per_micron] [um $height $dbu_per_micron] \
                [um $dx0 $dbu_per_micron] [um $dy0 $dbu_per_micron] \
                [um $dx1 $dbu_per_micron] [um $dy1 $dbu_per_micron]]
        } elseif {[info exists ::RB_DIE_OUTLINE]} {
            foreach box $boxes {
                if {![rb::outline::holds $::RB_DIE_OUTLINE $box]} {
                    error [format "%s: macro %s at (%s, %s) um, %s x %s um, does not fit inside the die outline floorplan.die-area (floorplan.macros)" \
                        $where $name $x_um $y_um \
                        [um $width $dbu_per_micron] [um $height $dbu_per_micron]]
                }
            }
        }
        foreach other $fixed {
            lassign $other other_name other_boxes
            if {[rb::outline::any_overlap $boxes $other_boxes]} {
                error "$where: macro $name at ($x_um, $y_um) um overlaps fixed macro $other_name (floorplan.macros)"
            }
        }
        $inst setLocation $x $y
        $inst setPlacementStatus LOCKED
        lappend fixed [list $name $boxes]
        set placed [$inst getBBox]
        puts [format ">>>   %s: fixed %s at (%s, %s) um %s (requested (%s, %s))" \
            $where $name [um [$placed xMin] $dbu_per_micron] [um [$placed yMin] $dbu_per_micron] \
            [$inst getOrient] $x_um $y_um]
        puts "RB-FLOORPLAN-MACRO: [$placed xMin] [$placed yMin] [$inst getOrient] $name"
    }
    set movable {}
    foreach inst $macros {
        if {![$inst isFixed]} {
            lappend movable $inst
        }
    }
    return $movable
}
