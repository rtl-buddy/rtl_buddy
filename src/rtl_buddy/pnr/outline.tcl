# Rectilinear outlines and macro footprints for the `rb pnr` OpenROAD flow.
#
# Substituted into pnr.tcl after `initialize_floorplan` when the floorplan is
# an outline (`floorplan.die-area` or `core-area` as vertices) or the run has
# macro directives or hard blockages. An outline is a flat list
# {x0 y0 x1 y1 ...} of its vertices and a box is {x0 y0 x1 y1}, both in DBU.
#
# A macro's footprint is its bounding box, except for a master named in
# `RB_OUTLINE_MASTERS`: a `blocks:` entry hardened on an outline die, whose
# abstract carries that outline on the OVERLAP layer when the technology LEF
# has one. Its footprint is the boxes of those obstructions, moved to where the
# instance sits, so another macro may sit in its notch.
#
# tests/test_pnr_outline.py runs these procedures under a bare Tcl
# interpreter, with stub database objects for those that read the database.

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
# outline. Of edges equally near, a vertical one wins, then the lower
# coordinate, then the lower span, so the answer does not depend on the order
# of the vertices.
proc rb::outline::nearest_edge {outline x y} {
    set best {}
    set best_key {}
    set n [llength $outline]
    for {set i 0} {$i < $n} {incr i 2} {
        set x0 [lindex $outline $i]
        set y0 [lindex $outline [expr {$i + 1}]]
        set x1 [lindex $outline [expr {($i + 2) % $n}]]
        set y1 [lindex $outline [expr {($i + 3) % $n}]]
        if {$x0 == $x1} {
            set kind vertical
            set rank 0
            set c $x0
            set lo [expr {min($y0, $y1)}]
            set hi [expr {max($y0, $y1)}]
            set across [expr {abs($x - $c)}]
            set along [expr {max(0, $lo - $y, $y - $hi)}]
            set mid [expr {($lo + $hi) / 2.0}]
            set inward [expr {[contains $outline [expr {$c + 0.5}] $mid] ? 1 : -1}]
        } else {
            set kind horizontal
            set rank 1
            set c $y0
            set lo [expr {min($x0, $x1)}]
            set hi [expr {max($x0, $x1)}]
            set across [expr {abs($y - $c)}]
            set along [expr {max(0, $lo - $x, $x - $hi)}]
            set mid [expr {($lo + $hi) / 2.0}]
            set inward [expr {[contains $outline $mid [expr {$c + 0.5}]] ? 1 : -1}]
        }
        set key [list [expr {hypot($across, $along)}] $rank $c $lo]
        if {$best_key eq "" || [before $key $best_key]} {
            set best [list $kind $c $lo $hi $inward]
            set best_key $key
        }
    }
    return $best
}

# Whether the number list `a` sorts before `b`, element by element.
proc rb::outline::before {a b} {
    foreach u $a v $b {
        if {$u < $v} {
            return 1
        }
        if {$u > $v} {
            return 0
        }
    }
    return 0
}

# The widest band `inner` can grow by on every side and stay inside `outer`,
# which holds it: the least distance between their edges, measured as the
# larger of the x and y gaps.
proc rb::outline::margin {inner outer} {
    set best {}
    foreach a [edges $inner] {
        lassign $a ax0 ay0 ax1 ay1
        foreach b [edges $outer] {
            lassign $b bx0 by0 bx1 by1
            set gap [expr {max(0, $bx0 - $ax1, $ax0 - $bx1, $by0 - $ay1, $ay0 - $by1)}]
            if {$best eq "" || $gap < $best} {
                set best $gap
            }
        }
    }
    return $best
}

# The edges of `outline` as boxes {x0 y0 x1 y1}, low corner first.
proc rb::outline::edges {outline} {
    set boxes {}
    set n [llength $outline]
    for {set i 0} {$i < $n} {incr i 2} {
        set x0 [lindex $outline $i]
        set y0 [lindex $outline [expr {$i + 1}]]
        set x1 [lindex $outline [expr {($i + 2) % $n}]]
        set y1 [lindex $outline [expr {($i + 3) % $n}]]
        lappend boxes [list [expr {min($x0, $x1)}] [expr {min($y0, $y1)}] \
            [expr {max($x0, $x1)}] [expr {max($y0, $y1)}]]
    }
    return $boxes
}

# Fail the run when the core OpenROAD built leaves less than `extent` DBU
# between `core` and `die` for the `pdn.ring`: it fits the rows to the site and
# row grid, which can move a core edge toward the die.
proc rb::outline::check_ring {core die extent dbu_per_micron} {
    set gap [margin $core $die]
    if {$gap < $extent} {
        error [format "pdn.ring: the ring needs %g um outside the core (offset + 2 x width + spacing), but the core OpenROAD built from floorplan.core-area leaves %g um between core and die; widen the gap or put core-area on the site and row grid" \
            [expr {double($extent) / $dbu_per_micron}] [expr {double($gap) / $dbu_per_micron}]]
    }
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

# The vertices of the database polygon `polygon` as an outline, without the
# repeated closing vertex or vertices in the middle of a straight edge.
proc rb::outline::points {polygon} {
    set points [$polygon getPoints]
    set flat {}
    for {set i 0} {$i < [$points size]} {incr i} {
        set point [$points get $i]
        lappend flat [$point x] [$point y]
    }
    if {[llength $flat] > 2 && [lrange $flat 0 1] eq [lrange $flat end-1 end]} {
        set flat [lrange $flat 0 end-2]
    }
    set outline {}
    set n [llength $flat]
    for {set i 0} {$i < $n} {incr i 2} {
        lassign [lrange $flat [expr {($i - 2) % $n}] [expr {($i - 2) % $n + 1}]] px py
        lassign [lrange $flat $i [expr {$i + 1}]] x y
        lassign [lrange $flat [expr {($i + 2) % $n}] [expr {($i + 2) % $n + 1}]] nx ny
        if {($px == $x && $x == $nx) || ($py == $y && $y == $ny)} {
            continue
        }
        lappend outline $x $y
    }
    return $outline
}

# The die outline of `block`.
proc rb::outline::die {block} {
    return [points [$block getDieAreaPolygon]]
}

# The core outline of `block`: the outline of its rows, which
# `initialize_floorplan` builds inside `floorplan.core-area` on the site grid.
# Read before any row is cut.
proc rb::outline::core {block} {
    return [points [$block getCoreAreaPolygon]]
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
    if {![info exists ::RB_OUTLINE_MASTERS] || [$master getName] ni $::RB_OUTLINE_MASTERS} {
        return [list [list $x $y [expr {$x + [$bbox getDX]}] [expr {$y + [$bbox getDY]}]]]
    }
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
