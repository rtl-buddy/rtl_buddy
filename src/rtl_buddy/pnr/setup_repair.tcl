# Setup repair repeated while it makes progress, as
# docs/concepts/pnr-timing.md#repeat-setup-repair-until-the-margin-is-met describes.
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

# A detail line under the step `prefix` names: indented, so the flow does not
# take it for a step.
proc rb::setup::detail {prefix text} {
    puts ">>>   [string trimleft $prefix]$text"
}

# Log and record one count: `call` 0 is the one before the first call; `stop`
# is "" while the repair goes on. `under` is "" for a count that failed.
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
    if {$under ne ""} {
        detail $prefix "$when: $under endpoint(s) under the setup margin of\
            $margin_ps ps, worst setup slack $wns"
    }
    switch -- $stop {
        no_progress {
            detail $prefix "setup repair stops: call $call lowered neither\
                the count nor the worst setup slack"
        }
        max_calls {
            detail $prefix "setup repair stops: setup-repair-calls is $calls"
        }
    }
    if {$under eq ""} {
        set under null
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
        detail $prefix "setup endpoints not counted ($message); one setup\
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
            detail $prefix "setup endpoints not counted after call $call\
                ($counted); no further call"
            note $stage $round $call $calls $margin $unit "" "" $prefix \
                not_counted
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
