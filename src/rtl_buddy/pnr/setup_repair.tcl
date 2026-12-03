# Setup repair repeated while it makes progress (see `_repair_steps_tcl`).
# One `repair_timing -setup` can end with endpoints still under its setup
# margin, some of them under zero, that a further call repairs
# (rtl-buddy/rtl_buddy#1155). `rb::setup::repair` runs the call, then runs it
# again while endpoints remain under the margin and the call before made
# progress, up to `calls` calls. A call made progress when it left fewer
# endpoints under the margin or raised the worst setup slack by more than
# 1 ps. Each count is a log line and, when progress events are armed, a
# `setup_repair` event.
namespace eval rb::setup {}

# The endpoints whose setup slack is under `margin`, and the worst setup slack,
# both in the user time unit; the worst is "" without a constrained endpoint.
# `slack_max` is the pin's worst setup slack over every scene and path group,
# the slack the resizer judges; an unconstrained pin's is INF. A slack within
# OpenSTA's fuzzy tolerance of the margin meets it, as in the resizer.
proc rb::setup::measure {margin} {
    set under 0
    set worst ""
    foreach pin [sta::endpoints] {
        set slack [get_property $pin slack_max]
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

# Log and record one count: `call` 0 is the one before the first call; `stop`
# is "" while the repair goes on.
proc rb::setup::note {stage round call calls margin unit under worst prefix stop} {
    set margin_ps [format %.3f [expr {$margin * $unit}]]
    if {$worst eq ""} {
        set worst_ps null
        set wns "none"
    } else {
        set worst_ps [format %.3f [expr {$worst * $unit}]]
        set wns "$worst_ps ps"
    }
    if {$call == 0} {
        set when "before setup repair"
    } else {
        set when "after setup repair call $call of at most $calls"
    }
    puts ">>> ${prefix}$when: $under endpoint(s) under the setup margin of\
        $margin_ps ps, worst setup slack $wns"
    switch -- $stop {
        no_progress {
            puts ">>> ${prefix}setup repair stops: call $call lowered neither\
                the count nor the worst setup slack"
        }
        max_calls {
            puts ">>> ${prefix}setup repair stops: setup-repair-calls is $calls"
        }
    }
    if {[llength [info commands ::rb::ckpt::emit]]} {
        set fields [list stage [::rb::ckpt::json_str $stage]]
        if {$round ne ""} {
            lappend fields round $round
        }
        lappend fields call $call calls $calls margin_ps $margin_ps \
            endpoints_under_margin $under wns_setup_ps $worst_ps
        if {$stop ne ""} {
            lappend fields stop [::rb::ckpt::json_str $stop]
        }
        ::rb::ckpt::emit setup_repair $fields
    }
}

# Run `command`, a `repair_timing -setup` whose setup margin is `margin` in the
# user time unit, up to `calls` times as above. `prefix` starts each log line;
# `stage` and `round` ("" for none) go into the events. When the endpoints
# cannot be counted, the call runs once.
proc rb::setup::repair {stage round calls margin prefix command} {
    if {[catch {
        set unit [expr {[sta::time_ui_sta 1.0] * 1e12}]
        lassign [measure $margin] under worst
    } message]} {
        puts ">>> ${prefix}setup endpoints not counted ($message); one setup\
            repair call"
        uplevel #0 $command
        return
    }
    note $stage $round 0 $calls $margin $unit $under $worst $prefix ""
    for {set call 1} {1} {incr call} {
        if {$call > 1} {
            puts ">>> ${prefix}$command (setup repair call $call of at most $calls)"
        }
        uplevel #0 $command
        if {[catch {measure $margin} counted]} {
            puts ">>> ${prefix}setup endpoints not counted after call $call\
                ($counted); no further call"
            return
        }
        lassign $counted left now
        set progress [expr {$left < $under || ($now ne ""
            && ($worst eq "" || $now > $worst + 1.0 / $unit))}]
        if {$left == 0} {
            set stop margin_met
        } elseif {!$progress} {
            set stop no_progress
        } elseif {$call >= $calls} {
            set stop max_calls
        } else {
            set stop ""
        }
        note $stage $round $call $calls $margin $unit $left $now $prefix $stop
        if {$stop ne ""} {
            return
        }
        set under $left
        set worst $now
    }
}
