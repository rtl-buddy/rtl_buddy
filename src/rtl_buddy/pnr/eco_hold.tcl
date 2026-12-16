# The hold repair of an `eco` post-route round (`restore_hold` of
# `_repair_steps_tcl`). The repairs time the nets they leave alone on the
# round's SPEF and the nets they change on Steiner estimates. When
# `repair_timing -hold` tries a buffer and rolls it back, OpenROAD estimates
# that net again although its pins are unchanged, so an estimate slower than
# the extraction reads its endpoint as met (rtl_buddy#1056). After each call
# `rb::eco::hold::restore` puts every net whose pins are as they were when the
# round read its SPEF back on that SPEF and estimates the others again, and the
# hold repair is called again while it inserted something and endpoints remain
# under the margin, as docs/concepts/pnr-timing.md#post-route-repair-rounds describes.
namespace eval rb::eco::hold {
    # {name path ...}: the SPEF name and file of each read, "" for a session
    # without scenes.
    variable reads {}
    # net name -> sorted pins, when the round read its SPEF.
    variable pins {}
    # Why the nets cannot be put back on the SPEF; "" when they can.
    variable why "no rb::eco::hold::snapshot in this round"
}

proc rb::eco::hold::net_pins {} {
    set out [dict create]
    foreach net [[ord::get_db_block] getNets] {
        set each {}
        foreach iterm [$net getITerms] {
            lappend each "[[$iterm getInst] getName]/[[$iterm getMTerm] getName]"
        }
        foreach bterm [$net getBTerms] {
            lappend each [$bterm getName]
        }
        dict set out [$net getName] [lsort $each]
    }
    return $out
}

# Record the round's SPEF reads and every net's pins, right after the reads.
proc rb::eco::hold::snapshot {spefs} {
    variable reads
    variable pins
    variable why
    set reads $spefs
    set why ""
    foreach command {::ord::get_db_block ::est::estimate_parasitic_net ::sta::find_net} {
        if {![llength [info commands $command]]} {
            set why "no $command"
            return
        }
    }
    # `read_spef -corner` replaces a scene's parasitics; `-name` (OpenSTA with
    # scenes) reads into them and replaces only the nets in the file.
    if {[lindex $reads 0] ne ""} {
        set body ""
        catch {set body [info body ::sta::read_spef]}
        if {![string match {*keys(-name)*} $body]} {
            set why "read_spef takes no -name"
            return
        }
    }
    set pins [net_pins]
}

# Read the round's SPEF again over every net, then estimate each net whose
# pins changed since the snapshot at the signal wire RC now set. A SPEF read
# replaces only the nets it holds, and invalidates every delay, so the
# estimates after it are timed too. Returns the count of nets estimated.
proc rb::eco::hold::restore {} {
    variable reads
    variable pins
    set changed {}
    dict for {net each} [net_pins] {
        if {![dict exists $pins $net] || [dict get $pins $net] ne $each} {
            lappend changed $net
        }
    }
    # The SPEF names pins, instances and nets the repairs moved or removed.
    set quiet {}
    foreach id {1647 1648 1649 1650 1651 1652 1653 1655 1656 1657} {
        if {![catch {suppress_message STA $id}]} { lappend quiet $id }
    }
    try {
        foreach {name path} $reads {
            if {$name eq ""} {
                read_spef $path
            } else {
                read_spef -name $name $path
            }
        }
    } finally {
        foreach id $quiet { unsuppress_message STA $id }
    }
    foreach name $changed {
        set net [sta::find_net $name]
        if {$net eq "" || $net eq "NULL"} {
            error "rb::eco::hold::restore: the timer has no net $name, which the\
                hold repair changed"
        }
        est::estimate_parasitic_net $net
    }
    return [llength $changed]
}

# The endpoints whose hold slack is under `margin`, and the worst hold slack,
# both in the user time unit; the worst is "" without a constrained endpoint.
# `slack_min` is the pin's worst hold slack over every scene and path group.
proc rb::eco::hold::measure {margin} {
    set under 0
    set worst ""
    foreach pin [sta::endpoints] {
        set slack [get_property $pin slack_min]
        if {![string is double -strict $slack] || !(abs($slack) < 1e20)} {
            continue
        }
        if {$worst eq "" || $slack < $worst} {
            set worst $slack
        }
        if {$slack < $margin
                && abs($slack - $margin) >= 1e-6 * max(abs($slack), abs($margin))} {
            incr under
        }
    }
    return [list $under $worst]
}

proc rb::eco::hold::instances {} {
    return [llength [[ord::get_db_block] getInsts]]
}

proc rb::eco::hold::detail {prefix text} {
    puts ">>>   [string trimleft $prefix]$text"
}

# Log and record the count after call `call`; `stop` is "" while the repair
# goes on.
proc rb::eco::hold::note {stage round call calls margin unit restored inserted under worst prefix stop} {
    set margin_ps [format %.3f [expr {$margin * $unit}]]
    if {$worst eq ""} {
        set worst_ps null
        set wns "none"
    } else {
        set worst_ps [format %.3f [expr {$worst * $unit}]]
        set wns "$worst_ps ps"
    }
    detail $prefix "after hold repair call $call of at most $calls: $inserted\
        instance(s) added, $restored changed net(s) estimated and the rest back\
        on the SPEF, $under endpoint(s) under the hold margin of $margin_ps ps,\
        worst hold slack $wns"
    switch -- $stop {
        no_insertion {
            detail $prefix "hold repair stops: call $call added nothing, so another\
                call would see the same design"
        }
        max_calls {
            detail $prefix "hold repair stops: it made $calls calls"
        }
    }
    if {[llength [info commands ::rb::ckpt::emit]]} {
        set fields [list stage [::rb::ckpt::json_str $stage]]
        if {$round ne ""} {
            lappend fields round $round
        }
        lappend fields call $call calls $calls margin_ps $margin_ps \
            inserted $inserted restored_nets $restored \
            endpoints_under_margin $under wns_hold_ps $worst_ps
        if {$stop ne ""} {
            lappend fields stop [::rb::ckpt::json_str $stop]
        }
        ::rb::ckpt::emit hold_repair $fields
    }
}

# Run `command`, a `repair_timing -hold` whose hold margin is `margin` in the
# user time unit (0 for none), up to `calls` times. After each call the nets
# go back on the SPEF; the repair stops when no endpoint is under the margin,
# when the call added no instance, or after `calls` calls. Without a snapshot
# the call runs once and the log says why.
proc rb::eco::hold::repair {stage round calls margin prefix command} {
    variable why
    if {$why ne ""} {
        detail $prefix "hold repair runs once on the estimates it leaves: $why"
        uplevel #0 $command
        return
    }
    set unit [expr {[sta::time_ui_sta 1.0] * 1e12}]
    for {set call 1} {1} {incr call} {
        if {$call > 1} {
            puts ">>> ${prefix}$command (hold repair call $call of at most $calls)"
        }
        set before [instances]
        uplevel #0 $command
        set inserted [expr {[instances] - $before}]
        set restored [restore]
        lassign [measure $margin] under worst
        if {$under == 0} {
            set stop margin_met
        } elseif {$inserted == 0} {
            set stop no_insertion
        } elseif {$call >= $calls} {
            set stop max_calls
        } else {
            set stop ""
        }
        note $stage $round $call $calls $margin $unit $restored $inserted $under \
            $worst $prefix $stop
        if {$stop ne ""} {
            return
        }
    }
}
