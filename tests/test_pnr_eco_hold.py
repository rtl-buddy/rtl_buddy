"""The hold repair of an `eco` post-route round (`eco_hold.tcl`, rtl_buddy#1189): after each call the nets whose pins are unchanged go back on the round's SPEF, and the repair is called again while it adds instances and endpoints remain under the hold margin.

`rb::eco::hold` runs under a bare interpreter with odb, OpenSTA and `est` stubbed; the flow is rendered by the OpenROAD backend.
"""

from importlib.resources import files

import pytest
from tcl_eval import _tcl_eval
from test_pnr_repair import _EST_STUBS, _repair_backend, _runs
from test_pnr_setup_repair_calls import _fields, _tcl_list

from rtl_buddy.config.pnr_repair import WireRc
from rtl_buddy.tools import pnr_openroad

# The design is `::nets`, net -> pins (`inst/mterm` or a port name), and `::insts`.
# Each `repair_timing` applies the next step of `::steps`, `{nets insts est spef}`:
# the netlist after the call, and the hold slack (ns) of each endpoint on the
# estimates the call leaves (`est`) and with every unchanged net back on the SPEF
# (`spef`). A `read_spef` switches the endpoints to `spef`; `est::` records.
_STUBS = r"""
set ::calls 0
set ::events {}
set ::reads {}
set ::estimated {}
set ::quiet {}
set ::view est
namespace eval sta {}
namespace eval est {}
namespace eval ord {}
proc name_obj {s} {
    proc ::nm:$s {method} [list return $s]
    return ::nm:$s
}
proc iterm_obj {pin} {
    lassign [split $pin /] inst mterm
    proc ::it:$pin {method} "switch -- \$method [list \
        getInst [list return [name_obj $inst]] getMTerm [list return [name_obj $mterm]]]"
    return ::it:$pin
}
proc net_obj {net} {
    set iterms {}
    set bterms {}
    foreach pin [dict get $::nets $net] {
        if {[string first / $pin] >= 0} {
            lappend iterms [iterm_obj $pin]
        } else {
            lappend bterms [name_obj $pin]
        }
    }
    proc ::net:$net {method} "switch -- \$method [list getName [list return $net] \
        getITerms [list return $iterms] getBTerms [list return $bterms]]"
    return ::net:$net
}
proc ord::get_db_block {} { return blk }
proc blk {method} {
    switch -- $method {
        getNets {
            set out {}
            foreach net [dict keys $::nets] { lappend out [net_obj $net] }
            return $out
        }
        getInsts { return $::insts }
    }
}
proc sta::find_net {name} {
    expr {[dict exists $::nets $name] ? "sta_net:$name" : "NULL"}
}
proc est::estimate_parasitic_net {net} {
    lappend ::estimated [string range $net 8 end]
}
proc sta::time_ui_sta {value} { return [expr {$value * 1e-9}] }
proc sta::endpoints {} {
    set out {}
    for {set i 0} {$i < [llength $::slacks]} {incr i} { lappend out p$i }
    return $out
}
proc get_property {pin property} {
    lindex [dict get $::slacks_by_view $::view] [string range $pin 1 end]
}
# OpenSTA's `read_spef` parses `-name` into `keys(-name)`; `read_spef` reads.
proc sta::read_spef {args} { info exists keys(-name) }
proc read_spef {args} { lappend ::reads $args; set ::view spef }
proc suppress_message {tool id} { lappend ::quiet +$id }
proc unsuppress_message {tool id} { lappend ::quiet -$id }
proc repair_timing {args} {
    set step [lindex $::steps [expr {min($::calls, [llength $::steps] - 1)}]]
    incr ::calls
    lassign $step ::nets ::insts est spef
    set ::slacks $spef
    set ::slacks_by_view [dict create est $est spef $spef]
    set ::view est
}
namespace eval rb::ckpt {}
proc rb::ckpt::json_str {s} { return "j:$s" }
proc rb::ckpt::emit {event fields} { lappend ::events [list $event {*}$fields] }
"""

#: The round's netlist: `a` drives `r1/D` through `u1`; `b` is the output port's net.
_NETS0 = "a {u0/Z u1/A} b {u1/Z r1/D out_o} c {r2/Q r3/D}"
#: After a hold buffer `h1` between `u1` and `r1`: `b` keeps the port, `n1` is new.
_NETS1 = "a {u0/Z u1/A} b {h1/A u1/Z out_o} c {r2/Q r3/D} n1 {h1/Z r1/D}"
_INSTS0 = "u0 u1 r1 r2 r3"
_INSTS1 = "u0 u1 r1 r2 r3 h1"


def _hold(
    steps,
    *,
    slacks="-0.02",
    calls=3,
    margin="0.01",
    corners=("ss", "ff"),
    before="",
) -> tuple[list[str], dict]:
    """Snapshot the round's netlist and run `rb::eco::hold::repair` over `steps`; return its log lines and what it did."""
    reads = " ".join(f"{{{c}}} r0.spef" for c in corners) if corners else "{} r0.spef"
    out = _tcl_eval(
        _STUBS
        + files("rtl_buddy.pnr").joinpath("eco_hold.tcl").read_text()
        + f"set ::nets {{{_NETS0}}}\nset ::insts {{{_INSTS0}}}\n"
        + f"set ::slacks {{{slacks}}}\n"
        + f"set ::steps {{{' '.join('{' + s + '}' for s in steps)}}}\n"
        + before
        + f"rb::eco::hold::snapshot [list {reads}]\n"
        + f"rb::eco::hold::repair {{post_route_repair}} {{1}} {calls} {margin} {{R1: }} "
        + "{repair_timing -hold -hold_margin 0.01}\n"
        + "set result [list $::calls $::events [string map {{ } +} [join $::reads |]]"
        + " [join $::estimated ,] $::quiet]\n"
    )
    printed, answer = out.rstrip("\n").rsplit("\n", 1)
    made, events, reads_done, estimated, quiet = _tcl_list(answer)
    reads_done = [r.split("+") for r in reads_done.split("|")] if reads_done else []
    estimated = estimated.split(",") if estimated else []
    return [" ".join(line.split()) for line in printed.splitlines()], {
        "calls": int(made),
        "events": [_fields(e) for e in events],
        "reads": reads_done,
        "estimated": estimated,
        "quiet": quiet,
    }


def _step(nets, insts, est, spef) -> str:
    return f"{{{nets}}} {{{insts}}} {{{est}}} {{{spef}}}"


def test_a_call_that_meets_the_margin_on_the_spef_is_the_only_call():
    lines, did = _hold([_step(_NETS1, _INSTS1, "0.03", "0.02")])

    assert did["calls"] == 1
    assert lines == [
        ">>> R1: after hold repair call 1 of at most 3: 1 instance(s) added, 2 changed"
        " net(s) estimated and the rest back on the SPEF, 0 endpoint(s) under the hold"
        " margin of 10.000 ps, worst hold slack 20.000 ps"
    ]
    assert did["events"] == [
        {
            "event": "hold_repair",
            "stage": "j:post_route_repair",
            "round": "1",
            "call": "1",
            "calls": "3",
            "margin_ps": "10.000",
            "inserted": "1",
            "restored_nets": "2",
            "endpoints_under_margin": "0",
            "wns_hold_ps": "20.000",
            "stop": "j:margin_met",
        }
    ]


def test_the_restore_reads_each_corner_into_its_parasitics_and_estimates_only_changed_nets():
    """`b` lost `r1/D` to the new net `n1`; `a` and `c` are as the SPEF has them. The SPEF's messages about pins and nets the repair moved are quiet during the reads only."""
    _lines, did = _hold([_step(_NETS1, _INSTS1, "0.03", "0.02")])

    assert did["reads"] == [["-name", "ss", "r0.spef"], ["-name", "ff", "r0.spef"]]
    assert did["estimated"] == ["b", "n1"]
    quieted = [q for q in did["quiet"] if q.startswith("+")]
    assert "+1650" in quieted and "+1652" in quieted
    assert sorted(did["quiet"]) == sorted(quieted + ["-" + q[1:] for q in quieted])


def test_a_session_without_corners_reads_the_spef_as_the_round_did():
    _lines, did = _hold([_step(_NETS1, _INSTS1, "0.03", "0.02")], corners=())

    assert did["reads"] == [["r0.spef"]]


def test_a_changed_net_the_timer_cannot_find_fails_the_restore():
    out = _tcl_eval(
        _STUBS
        + files("rtl_buddy.pnr").joinpath("eco_hold.tcl").read_text()
        + f"set ::nets {{{_NETS0}}}\nset ::insts {{{_INSTS0}}}\n"
        + "rb::eco::hold::snapshot [list {} r0.spef]\n"
        + f"set ::nets {{{_NETS1}}}\n"
        + "proc sta::find_net {name} { expr {$name eq {n1} ? {NULL} : {sta_net:$name}} }\n"
        + "set code [catch {rb::eco::hold::restore} message]\n"
        + "set result [list $code [string map {{ } +} $message]]\n"
    )
    code, message = _tcl_list(out.rstrip("\n").rsplit("\n", 1)[-1])

    assert code == "1"
    assert message.replace("+", " ") == (
        "rb::eco::hold::restore: the timer has no net n1, which the hold repair changed"
    )


def test_a_net_the_repair_removed_is_not_estimated():
    nets = "a {u0/Z r1/D out_o} c {r2/Q r3/D}"
    _lines, did = _hold([_step(nets, "u0 r1 r2 r3", "0.03", "0.02")])

    assert did["estimated"] == ["a"]


def test_an_endpoint_a_rolled_back_buffer_hides_stays_under_the_margin():
    """rtl_buddy#1056: the call adds nothing and its estimate reads the endpoint as met, but on the SPEF it still fails. The repair stops, since another call would see the same design, and the count names the endpoint."""
    lines, did = _hold([_step(_NETS0, _INSTS0, "0.05", "-0.001")])

    assert did["calls"] == 1
    assert did["estimated"] == []
    assert lines[-2:] == [
        ">>> R1: after hold repair call 1 of at most 3: 0 instance(s) added, 0 changed"
        " net(s) estimated and the rest back on the SPEF, 1 endpoint(s) under the hold"
        " margin of 10.000 ps, worst hold slack -1.000 ps",
        ">>> R1: hold repair stops: call 1 added nothing, so another call would see the"
        " same design",
    ]
    assert did["events"][-1]["stop"] == "j:no_insertion"
    assert did["events"][-1]["endpoints_under_margin"] == "1"


def test_the_repair_calls_again_while_it_adds_instances_and_endpoints_remain():
    nets2 = _NETS1 + " n2 {h2/Z r3/D}"
    lines, did = _hold(
        [
            _step(_NETS1, _INSTS1, "0.02", "0.004"),
            _step(nets2, _INSTS1 + " h2", "0.02", "0.012"),
        ]
    )

    assert did["calls"] == 2
    assert [e["call"] for e in did["events"]] == ["1", "2"]
    assert [e.get("stop") for e in did["events"]] == [None, "j:margin_met"]
    assert len(did["reads"]) == 4
    assert lines[1] == (
        ">>> R1: repair_timing -hold -hold_margin 0.01 (hold repair call 2 of at most 3)"
    )


def test_the_repair_stops_after_its_calls_with_endpoints_left():
    steps = [
        _step(_NETS1, _INSTS1, "0.02", "0.0"),
        _step(_NETS1 + " n2 {h2/Z x/A}", _INSTS1 + " h2", "0.02", "0.0"),
        _step(_NETS1 + " n3 {h3/Z x/A}", _INSTS1 + " h2 h3", "0.02", "0.0"),
        _step(_NETS1 + " n4 {h4/Z x/A}", _INSTS1 + " h2 h3 h4", "0.02", "0.0"),
    ]
    lines, did = _hold(steps)

    assert did["calls"] == 3
    assert did["events"][-1]["stop"] == "j:max_calls"
    assert lines[-1] == ">>> R1: hold repair stops: it made 3 calls"


def test_with_no_hold_margin_an_endpoint_at_zero_meets_it():
    """Margin 0: slack 0 is met and a slack within OpenSTA's fuzzy tolerance of it too; a negative slack is under it."""
    _lines, met = _hold([_step(_NETS1, _INSTS1, "0.01", "0.0 1e-12")], margin="0")
    _lines, under = _hold([_step(_NETS0, _INSTS0, "0.01", "-0.0005")], margin="0")

    assert met["calls"] == 1
    assert met["events"][-1]["stop"] == "j:margin_met"
    assert met["events"][-1]["margin_ps"] == "0.000"
    assert under["events"][-1]["endpoints_under_margin"] == "1"


@pytest.mark.parametrize(
    "missing, why",
    [
        ("est::estimate_parasitic_net", "no ::est::estimate_parasitic_net"),
        ("ord::get_db_block", "no ::ord::get_db_block"),
        ("read_spef -name", "read_spef takes no -name"),
    ],
)
def test_without_a_way_back_to_the_spef_the_repair_runs_once_and_says_why(missing, why):
    """An OpenROAD whose `read_spef` cannot read into a scene's parasitics, or without per-net estimates, runs the hold repair once on the estimates it leaves."""
    if missing == "read_spef -name":
        before = "proc sta::read_spef {args} { info exists keys(-corner) }\n"
    else:
        before = f"rename {missing} {{}}\n"
    lines, did = _hold(
        [_step(_NETS1, _INSTS1, "0.03", "-0.02")] * 2, slacks="-0.02", before=before
    )

    assert did["calls"] == 1
    assert did["reads"] == []
    assert did["events"] == []
    assert lines == [f">>> R1: hold repair runs once on the estimates it leaves: {why}"]


def test_a_failing_spef_read_turns_the_spef_messages_back_on():
    out = _tcl_eval(
        _STUBS
        + files("rtl_buddy.pnr").joinpath("eco_hold.tcl").read_text()
        + f"set ::nets {{{_NETS0}}}\nset ::insts {{{_INSTS0}}}\n"
        + "proc read_spef {args} { error {ORD-0001 cannot read r0.spef} }\n"
        + "rb::eco::hold::snapshot [list {} r0.spef]\n"
        + "set code [catch {rb::eco::hold::restore} message]\n"
        + "set result [list $code $message $::quiet]\n"
    )
    code, message, quiet = _tcl_list(out.rstrip("\n").rsplit("\n", 1)[-1])[:3]

    assert code == "1"
    assert quiet and sorted(q[1:] for q in quiet if q[0] == "+") == sorted(
        q[1:] for q in quiet if q[0] == "-"
    )


def test_the_restore_estimates_changed_nets_at_the_timing_wire_rc():
    """In the steps of an `eco` round the hold repair and its restore run at `timing-wire-rc`; the session gets its own RC back after them."""
    steps = pnr_openroad._repair_steps_tcl(
        "T",
        None,
        None,
        0.01,
        1000.0,
        None,
        restore_hold=True,
        timing_wire_rc=WireRc(resistance=0.03, capacitance=0.15),
        stage="post_route_repair",
        round_=1,
    )
    out = _tcl_eval(
        _EST_STUBS
        + _STUBS.replace(
            "lappend ::estimated [string range $net 8 end]",
            "lappend ::estimated [string range $net 8 end] [state]",
        )
        + files("rtl_buddy.pnr").joinpath("wire_rc.tcl").read_text()
        + files("rtl_buddy.pnr").joinpath("eco_hold.tcl").read_text()
        + f"set ::nets {{{_NETS0}}}\nset ::insts {{{_INSTS0}}}\nset ::slacks -0.02\n"
        + f"set ::steps {{{{{_step(_NETS1, _INSTS1, '0.03', '0.02')}}}}}\n"
        + "rb::eco::hold::snapshot [list {} r0.spef]\n"
        + steps
        + "set result [list $::estimated [state]]\n"
    )
    estimated, after = _tcl_list(out.rstrip("\n").rsplit("\n", 1)[-1].replace(",", ""))
    timing = "ss signal h 3e+07 1.5e-10"
    assert estimated[0] == "b" and estimated[2] == "n1"
    assert timing in " ".join(estimated[1]) and timing in " ".join(estimated[3])
    assert timing not in " ".join(after)


@pytest.mark.parametrize("reroute", ["eco", "full"])
def test_only_an_eco_round_restores_the_spef_after_its_hold_repair(
    tmp_path, monkeypatch, reroute
):
    """An `eco` round records each net's pins after it reads the SPEF and before it opens the incremental route, and repairs hold in `rb::eco::hold::repair`; a `full` round estimates from global routes and repairs hold in one call."""
    backend, artefacts = _repair_backend(
        tmp_path,
        monkeypatch,
        post_route={"setup-margin": 0.1, "hold-margin": 0.05, "reroute": reroute},
        env={"RB_STUB_SETUP": "-0.2"},
    )

    assert backend.run().results["result"] == "PASS"
    (run_dir,) = _runs(artefacts)
    r1 = (run_dir / "06_post_route_repair.r1.repair.tcl").read_text()
    hold = "repair_timing -hold -hold_margin 0.05 -setup_margin 0.1"
    procs = files("rtl_buddy.pnr").joinpath("eco_hold.tcl").read_text()
    if reroute == "eco":
        spef = "[file join $RB_RUN_DIR 06_post_route_repair.r0.spef]"
        snapshot = f"\nrb::eco::hold::snapshot [list {{}} {spef}]\n"
        assert r1.index(procs) < r1.index(f"\nread_spef {spef}\n") < r1.index(snapshot)
        assert r1.index(snapshot) < r1.index("\nglobal_route -start_incremental")
        assert (
            "\nrb::eco::hold::repair {post_route_repair} {1} 3 0.05 "
            f"{{Post-route repair round 1: }} {{{hold}}}\n"
        ) in r1
        assert "rb::rc" not in r1
        # The stub has no odb or `est::estimate_parasitic_net`.
        log = (artefacts / "pnr.log").read_text()
        assert "hold repair runs once on the estimates it leaves" in log
    else:
        assert "rb::eco::hold" not in r1
        assert r1.count("repair_timing -hold") == 2  # the log line and the call
        assert f"\n{hold}\n" in r1


def test_each_corner_reads_into_its_own_parasitics_in_the_snapshot(tmp_path):
    """On a multi-corner platform the snapshot names each corner's parasitics, which `read_spef -corner` named after the corner."""
    backend = object.__new__(pnr_openroad.OpenRoadPnr)
    backend._corners = ["ss", "ff"]

    assert backend._eco_hold_snapshot_tcl("[file join $D r0.spef]") == (
        "rb::eco::hold::snapshot [list {ss} [file join $D r0.spef] "
        "{ff} [file join $D r0.spef]]\n"
    )
