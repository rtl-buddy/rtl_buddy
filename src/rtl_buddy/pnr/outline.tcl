# Rectilinear outlines and macro footprints for the `rb pnr` OpenROAD flow.
#
# Substituted into pnr.tcl after `initialize_floorplan` when the floorplan is
# an outline (`floorplan.die-area` or `core-area` as vertices) or the run has
# macro directives or hard blockages. An outline is a flat list
# {x0 y0 x1 y1 ...} of its vertices and a box is {x0 y0 x1 y1}, both in DBU.
#
# A macro's footprint is the boxes of its master's OVERLAP-layer obstructions,
# moved to where the instance sits, else its bounding box. A hardened block
# with an outline die carries that outline on the OVERLAP layer when the
# technology LEF has one, so another macro may sit in its notch.
#
# Everything but `die`, `to_dbu` and `footprint` is plain arithmetic, so
# tests/test_pnr_outline.py runs it under a bare Tcl interpreter.

namespace eval rb::outline {}

# Whether (x, y), which must not lie on the outline, is inside it.
proc rb::outline::contains {outline x y} {
    set inside 0
    set n [llength $outline]
    for {set i 0} {$i < $n} {incr i 2} {
        set x0 [lindex $outline $i]
        set y0 [lindex $outline [expr {$i + 1}]]
        set x1 [lindex $outline [expr {($i + 2) % $n}]]
        set y1 [lindex $outline [expr {($i + 3) % $n}]]
        if {$x0 == $x1 && $x0 > $x
                && min($y0, $y1) <= $y && $y < max($y0, $y1)} {
            set inside [expr {!$inside}]
        }
    }
    return $inside
}

# Whether `box` lies within the outline; touching its edges counts as inside.
# No outline edge may pass through the box's interior, and then the box's
# centre decides.
proc rb::outline::holds {outline box} {
    lassign $box bx0 by0 bx1 by1
    set n [llength $outline]
    for {set i 0} {$i < $n} {incr i 2} {
        set x0 [lindex $outline $i]
        set y0 [lindex $outline [expr {$i + 1}]]
        set x1 [lindex $outline [expr {($i + 2) % $n}]]
        set y1 [lindex $outline [expr {($i + 3) % $n}]]
        if {$x0 == $x1} {
            if {$bx0 < $x0 && $x0 < $bx1 && min($y0, $y1) < $by1 && $by0 < max($y0, $y1)} {
                return 0
            }
        } elseif {$by0 < $y0 && $y0 < $by1 && min($x0, $x1) < $bx1 && $bx0 < max($x0, $x1)} {
            return 0
        }
    }
    return [contains $outline [expr {($bx0 + $bx1) / 2.0}] [expr {($by0 + $by1) / 2.0}]]
}

# Whether boxes {x0 y0 x1 y1} overlap; touching edges do not.
proc rb::outline::overlaps {a b} {
    lassign $a ax0 ay0 ax1 ay1
    lassign $b bx0 by0 bx1 by1
    return [expr {$ax0 < $bx1 && $bx0 < $ax1 && $ay0 < $by1 && $by0 < $ay1}]
}

# Whether any box of `a` overlaps any box of `b`.
proc rb::outline::any_overlap {a b} {
    foreach box_a $a {
        foreach box_b $b {
            if {[overlaps $box_a $box_b]} {
                return 1
            }
        }
    }
    return 0
}

# The enclosed area, in square units of the outline.
proc rb::outline::area {outline} {
    set twice 0.0
    set n [llength $outline]
    for {set i 0} {$i < $n} {incr i 2} {
        set x0 [lindex $outline $i]
        set y0 [lindex $outline [expr {$i + 1}]]
        set x1 [lindex $outline [expr {($i + 2) % $n}]]
        set y1 [lindex $outline [expr {($i + 3) % $n}]]
        set twice [expr {$twice + double($x0) * $y1 - double($x1) * $y0}]
    }
    return [expr {abs($twice) / 2.0}]
}

# The outline edge nearest (x, y), as {orientation coordinate lo hi inward}:
# `vertical` at x = coordinate or `horizontal` at y = coordinate, spanning lo
# to hi, with `inward` +1 or -1, the direction across the edge into the
# outline. With `orientation` set, only edges of that orientation count.
proc rb::outline::nearest_edge {outline x y {orientation ""}} {
    set best {}
    set best_distance {}
    set n [llength $outline]
    for {set i 0} {$i < $n} {incr i 2} {
        set x0 [lindex $outline $i]
        set y0 [lindex $outline [expr {$i + 1}]]
        set x1 [lindex $outline [expr {($i + 2) % $n}]]
        set y1 [lindex $outline [expr {($i + 3) % $n}]]
        if {$x0 == $x1} {
            set kind vertical
            set c $x0
            set lo [expr {min($y0, $y1)}]
            set hi [expr {max($y0, $y1)}]
            set across [expr {abs($x - $c)}]
            set along [expr {max(0, $lo - $y, $y - $hi)}]
            set mid [expr {($lo + $hi) / 2.0}]
            set inward [expr {[contains $outline [expr {$c + 0.5}] $mid] ? 1 : -1}]
        } else {
            set kind horizontal
            set c $y0
            set lo [expr {min($x0, $x1)}]
            set hi [expr {max($x0, $x1)}]
            set across [expr {abs($y - $c)}]
            set along [expr {max(0, $lo - $x, $x - $hi)}]
            set mid [expr {($lo + $hi) / 2.0}]
            set inward [expr {[contains $outline $mid [expr {$c + 0.5}]] ? 1 : -1}]
        }
        if {$orientation ne "" && $kind ne $orientation} {
            continue
        }
        set distance [expr {hypot($across, $along)}]
        if {$best_distance eq "" || $distance < $best_distance} {
            set best [list $kind $c $lo $hi $inward]
            set best_distance $distance
        }
    }
    return $best
}

# `box` of a `width` x `height` master, in master coordinates, placed with
# `orient` so that the oriented master's lower-left corner is at (x, y).
proc rb::outline::place_box {box orient width height x y} {
    set corners {}
    lassign $box bx0 by0 bx1 by1
    foreach {px py} [list $bx0 $by0 $bx1 $by1 0 0 $width $height] {
        switch -- $orient {
            R0 { set p [list $px $py] }
            R90 { set p [list [expr {-$py}] $px] }
            R180 { set p [list [expr {-$px}] [expr {-$py}]] }
            R270 { set p [list $py [expr {-$px}]] }
            MY { set p [list [expr {-$px}] $py] }
            MYR90 { set p [list [expr {-$py}] [expr {-$px}]] }
            MX { set p [list $px [expr {-$py}]] }
            MXR90 { set p [list $py $px] }
            default { error "unknown orientation $orient" }
        }
        lappend corners $p
    }
    lassign $corners a b c d
    set ox [expr {$x - min([lindex $c 0], [lindex $d 0])}]
    set oy [expr {$y - min([lindex $c 1], [lindex $d 1])}]
    return [list \
        [expr {min([lindex $a 0], [lindex $b 0]) + $ox}] \
        [expr {min([lindex $a 1], [lindex $b 1]) + $oy}] \
        [expr {max([lindex $a 0], [lindex $b 0]) + $ox}] \
        [expr {max([lindex $a 1], [lindex $b 1]) + $oy}]]
}

# The die outline of `block`, from the database.
proc rb::outline::die {block} {
    set points [[$block getDieAreaPolygon] getPoints]
    set outline {}
    for {set i 0} {$i < [$points size]} {incr i} {
        set point [$points get $i]
        lappend outline [$point x] [$point y]
    }
    if {[llength $outline] > 2 && [lrange $outline 0 1] eq [lrange $outline end-1 end]} {
        set outline [lrange $outline 0 end-2]
    }
    return $outline
}

# An outline in microns as DBU on the manufacturing grid, as
# `initialize_floorplan` snaps it.
proc rb::outline::to_dbu {microns block} {
    set tech [$block getTech]
    set grid 1
    if {[$tech hasManufacturingGrid]} {
        set grid [expr {max(1, [$tech getManufacturingGrid])}]
    }
    set dbu {}
    foreach v $microns {
        set value [expr {round([ord::microns_to_dbu $v])}]
        lappend dbu [expr {int(round(double($value) / $grid)) * $grid}]
    }
    return $dbu
}

# The footprint of `inst` as boxes in DBU, placed with its lower-left corner at
# (x, y), or where it sits when x is "".
proc rb::outline::footprint {inst {x ""} {y ""}} {
    set bbox [$inst getBBox]
    if {$x eq ""} {
        set x [$bbox xMin]
        set y [$bbox yMin]
    }
    set master [$inst getMaster]
    set boxes {}
    foreach obs [$master getObstructions] {
        set layer [$obs getTechLayer]
        if {$layer eq "NULL" || $layer eq "" || [$layer getType] ne "OVERLAP"} {
            continue
        }
        lappend boxes [place_box \
            [list [$obs xMin] [$obs yMin] [$obs xMax] [$obs yMax]] \
            [$inst getOrient] [$master getWidth] [$master getHeight] $x $y]
    }
    if {[llength $boxes] == 0} {
        return [list [list $x $y [expr {$x + [$bbox getDX]}] [expr {$y + [$bbox getDY]}]]]
    }
    return $boxes
}

# Fail the run when a macro in `macros` reaches outside the core outline
# `core` (DBU): macro placement does not see the outline's notch.
proc rb::outline::check_macros {macros core dbu_per_micron} {
    foreach inst $macros {
        foreach box [footprint $inst] {
            if {![holds $core $box]} {
                set um [lmap v $box {format %g [expr {double($v) / $dbu_per_micron}]}]
                error [format "macro %s reaches outside the core outline: its footprint box (%s, %s)-(%s, %s) um is not inside floorplan.core-area; fix the macro with a floorplan.macros location or reshape the core" \
                    [$inst getName] {*}$um]
            }
        }
    }
}
