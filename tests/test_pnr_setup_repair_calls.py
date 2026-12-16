"""`setup-repair-calls`: setup repair called again while endpoints remain under its margin and the call before made progress (rtl_buddy#1155).

`rb::setup::repair` runs under a bare interpreter with OpenSTA's endpoint queries stubbed; the flow is rendered by the OpenROAD backend.
"""

from importlib.resources import files

import pytest
from tcl_eval import _tcl_eval
from pnr_repair_support import _real_platform, _render

from rtl_buddy.config.pnr_repair import (
    DEFAULT_SETUP_REPAIR_CALLS,
    PnrMode,
    PostRouteRepair,
    RepairDesign,
)
from rtl_buddy.errors import FatalRtlBuddyError
from rtl_buddy.tools.pnr_openroad import (
    _global_route_repair_tcl,
    _incomplete_desc,
    _legalize_tcl,
    _post_cts_repair_tcl,
    _repair_steps_tcl,
)

# One endpoint per slack (`get_property <pin> slack_max`) in the current state; each `repair_timing -setup` moves to
# the next state in `::states`, and stays on the last. Slacks are in ns, the user
# time unit here.
_STUBS = """
set ::calls 0
set ::events {}
namespace eval sta {}
proc sta::time_ui_sta {value} { return [expr {$value * 1e-9}] }
proc sta::endpoints {} {
    set state [lindex $::states [expr {min($::calls, [llength $::states] - 1)}]]
    set pins {}
    for {set i 0} {$i < [llength $state]} {incr i} { lappend pins p$i }
    return $pins
}
proc get_property {pin property} {
    set state [lindex $::states [expr {min($::calls, [llength $::states] - 1)}]]
    return [lindex $state [string range $pin 1 end]]
}
proc repair_timing {args} { incr ::calls }
namespace eval rb::ckpt {}
proc rb::ckpt::json_str {s} { return "j:$s" }
proc rb::ckpt::emit {event fields} { lappend ::events [list $event {*}$fields] }
"""


def _repair(states, calls=3, margin="0.04", round_="") -> tuple[list[str], int, list]:
    """Run `rb::setup::repair` over `states`; return its log lines, the calls it made and its events."""
    out = _tcl_eval(
        _STUBS
        + files("rtl_buddy.pnr").joinpath("setup_repair.tcl").read_text()
        + f"set ::states {{{' '.join('{' + ' '.join(map(str, s)) + '}' for s in states)}}}\n"
        + f"rb::setup::repair {{global_route}} {{{round_}}} {calls} {margin} {{T: }} "
        + "{repair_timing -setup -setup_margin 0.04}\n"
        + "set result [list $::calls $::events]\n"
    )
    printed, answer = out.rstrip("\n").rsplit("\n", 1)
    made, events = _tcl_list(answer)
    return printed.splitlines(), int(made), events


def _tcl_list(text: str):
    """Parse the nested Tcl list the script leaves, of words without spaces or braces inside."""
    stack: list[list] = [[]]
    word = ""
    for ch in text + " ":
        if ch == "{":
            stack.append([])
        elif ch in "} ":
            if word:
                stack[-1].append(word)
                word = ""
            if ch == "}":
                done = stack.pop()
                stack[-1].append(done)
        else:
            word += ch
    return stack[0]


def _fields(event: list) -> dict:
    name, *pairs = event
    return {"event": name, **dict(zip(pairs[::2], pairs[1::2]))}


# -- the rule ------------------------------------------------------------------------


def test_a_call_that_meets_the_margin_is_the_only_call():
    lines, made, events = _repair([[-0.1, 0.01, 0.5], [0.04, 0.05, 0.5]])

    assert made == 1
    assert lines == [
        ">>>   T: before setup repair: 2 endpoint(s) under the setup margin of 40.000 ps,"
        " worst setup slack -100.000 ps",
        ">>>   T: after setup repair call 1 of at most 3: 0 endpoint(s) under the setup"
        " margin of 40.000 ps, worst setup slack 40.000 ps",
    ]
    assert [_fields(e) for e in events] == [
        {
            "event": "setup_repair",
            "stage": "j:global_route",
            "call": "0",
            "calls": "3",
            "margin_ps": "40.000",
            "endpoints_under_margin": "2",
            "wns_setup_ps": "-100.000",
        },
        {
            "event": "setup_repair",
            "stage": "j:global_route",
            "call": "1",
            "calls": "3",
            "margin_ps": "40.000",
            "endpoints_under_margin": "0",
            "wns_setup_ps": "40.000",
            "stop": "j:margin_met",
        },
    ]


def test_calls_repeat_while_they_make_progress_until_the_margin_is_met():
    """The issue's case: the first call leaves negative endpoints, the second stops at zero, the third finishes."""
    lines, made, events = _repair(
        [[-0.2, -0.1, 0.0, 0.5], [-0.05, 0.01, 0.02, 0.5], [0.0, 0.03, 0.04, 0.5]]
        + [[0.04, 0.04, 0.05, 0.5]]
    )

    assert made == 3
    assert [_fields(e)["endpoints_under_margin"] for e in events] == [
        "3",
        "3",
        "2",
        "0",
    ]
    assert _fields(events[-1])["stop"] == "j:margin_met"
    assert lines[2] == (
        ">>> T: repair_timing -setup -setup_margin 0.04 (setup repair call 2 of at"
        " most 3)"
    )


def test_a_call_that_raises_only_the_worst_slack_made_progress():
    _lines, made, _events = _repair([[-0.2, 0.0], [-0.1, 0.0], [0.04, 0.04]])

    assert made == 2


@pytest.mark.parametrize(
    "after",
    [[-0.1, 0.0], [-0.0995, 0.0], [-0.12, 0.03]],
    ids=["unchanged", "worst-up-half-a-ps", "worst-down"],
)
def test_a_call_without_progress_ends_the_repeat(after):
    lines, made, events = _repair([[-0.1, 0.0], after, [0.04, 0.04]])

    assert made == 1
    assert lines[-1] == (
        ">>>   T: setup repair stops: call 1 lowered neither the count nor the worst"
        " setup slack"
    )
    assert _fields(events[-1])["stop"] == "j:no_progress"


def test_the_repeat_stops_at_the_cap_with_endpoints_left():
    lines, made, events = _repair(
        [[-0.3, 0.0], [-0.2, 0.0], [-0.1, 0.0], [0.04, 0.04]], calls=2
    )

    assert made == 2
    assert lines[-1] == ">>>   T: setup repair stops: setup-repair-calls is 2"
    assert _fields(events[-1]) == {
        "event": "setup_repair",
        "stage": "j:global_route",
        "call": "2",
        "calls": "2",
        "margin_ps": "40.000",
        "endpoints_under_margin": "2",
        "wns_setup_ps": "-100.000",
        "stop": "j:max_calls",
    }


def test_with_margin_zero_only_negative_endpoints_count():
    lines, made, events = _repair([[-0.1, 0.01], [-0.05, 0.01], [0.0, 0.01]], margin=0)

    assert made == 2
    assert [_fields(e)["endpoints_under_margin"] for e in events] == ["1", "1", "0"]
    assert "under the setup margin of 0.000 ps" in lines[0]


def test_unconstrained_endpoints_and_a_slack_at_the_margin_do_not_count():
    _lines, made, events = _repair(
        [["INF", 0.04 * (1 - 1e-8), -0.1], ["INF", 0.04, 0.04]]
    )

    assert made == 1
    assert [_fields(e)["endpoints_under_margin"] for e in events] == ["1", "0"]
    assert _fields(events[0])["wns_setup_ps"] == "-100.000"


def test_without_constrained_endpoints_there_is_one_call():
    lines, made, events = _repair([[]])

    assert made == 1
    assert "worst setup slack none" in lines[0]
    assert _fields(events[0])["wns_setup_ps"] == "null"


def test_a_post_route_round_names_its_round():
    _lines, _made, events = _repair([[0.05]], round_="2")

    assert _fields(events[0])["round"] == "2"


def test_a_failed_count_runs_the_call_once():
    out = _tcl_eval(
        "set ::calls 0\n"
        "proc repair_timing {args} { incr ::calls }\n"
        + files("rtl_buddy.pnr").joinpath("setup_repair.tcl").read_text()
        + "rb::setup::repair {cts} {} 3 0 {  } {repair_timing -setup}\n"
        + "set result $::calls\n"
    )
    printed, answer = out.rstrip("\n").rsplit("\n", 1)

    assert answer == "1"
    assert printed.startswith(">>>   setup endpoints not counted (")
    assert printed.endswith("); one setup repair call")


def test_a_count_that_fails_after_a_call_ends_the_repeat_and_is_recorded():
    out = _tcl_eval(
        _STUBS
        + files("rtl_buddy.pnr").joinpath("setup_repair.tcl").read_text()
        + "set ::states {{-0.1} {-0.05}}\n"
        + "proc repair_timing {args} {\n"
        + "    incr ::calls\n"
        + "    proc sta::endpoints {} { error {no timing graph} }\n"
        + "}\n"
        + "rb::setup::repair {post_route_repair} {2} 3 0 {T: } {repair_timing -setup}\n"
        + "set result [list $::calls $::events]\n"
    )
    printed, answer = out.rstrip("\n").rsplit("\n", 1)
    made, events = _tcl_list(answer)

    assert made == "1"
    assert printed.splitlines()[-1] == (
        ">>>   T: setup endpoints not counted after call 1 (no timing graph); no "
        "further call"
    )
    assert _fields(events[-1]) == {
        "event": "setup_repair",
        "stage": "j:post_route_repair",
        "round": "2",
        "call": "1",
        "calls": "3",
        "margin_ps": "0.000",
        "endpoints_under_margin": "null",
        "wns_setup_ps": "null",
        "stop": "j:not_counted",
    }


@pytest.mark.parametrize(
    ("crash", "step"),
    [
        (1, "Global-route repair: repair_timing -setup (setup margin 0 ns)"),
        (
            2,
            "Global-route repair: repair_timing -setup (setup repair call 2 of at most 3)",
        ),
    ],
)
def test_a_crash_in_a_call_is_reported_against_that_call(crash, step):
    """The count and stop lines are not steps, so a session that ends inside a call names the call."""
    log = _tcl_eval(
        _STUBS
        + files("rtl_buddy.pnr").joinpath("setup_repair.tcl").read_text()
        + "set ::states {{-0.2} {-0.1} {0.1}}\n"
        + "proc repair_timing {args} {\n"
        + f"    if {{[incr ::calls] == {crash}}} {{ error crashed }}\n"
        + "}\n"
        + 'puts ">>> Global-route repair (reroute incremental)"\n'
        + 'puts ">>> Global-route repair: repair_timing -setup (setup margin 0 ns)"\n'
        + "catch {rb::setup::repair {global_route} {} 3 0 {Global-route repair: } "
        + "{repair_timing -setup}}\n"
        + "set result {}\n"
    )

    desc = _incomplete_desc(None, "the end of global route", ">>> DONE", log)

    assert desc.endswith(f"the last step in the log is '{step}'")


# -- configuration -------------------------------------------------------------------


def test_the_default_is_three_calls(tmp_path):
    assert DEFAULT_SETUP_REPAIR_CALLS == 3
    assert _real_platform(tmp_path).get_setup_repair_calls() == 3
    assert _real_platform(tmp_path, setup_repair_calls=1).get_setup_repair_calls() == 1


@pytest.mark.parametrize("value", [0, -1, 2.5, True, "3"])
def test_a_bad_platform_value_is_refused_naming_the_platform(tmp_path, value):
    with pytest.raises(FatalRtlBuddyError) as exc:
        _real_platform(tmp_path, setup_repair_calls=value)

    assert str(exc.value) == (
        "pnr platform 'pl': setup-repair-calls must be a positive integer, "
        f"got {value!r}"
    )


# -- the flow ------------------------------------------------------------------------


def _procs() -> str:
    return files("rtl_buddy.pnr").joinpath("setup_repair.tcl").read_text()


def test_one_call_renders_each_setup_repair_as_a_single_call(tmp_path):
    text = _render(tmp_path, _real_platform(tmp_path, setup_repair_calls=1))

    assert "rb::setup::" not in text
    assert (
        'puts ">>> Post-CTS timing repair"\n'
        "estimate_parasitics -placement\n"
        "repair_timing -setup\n"
        "repair_timing -hold\n"
    ) in text
    assert (
        'puts ">>> Global-route repair: repair_timing -setup (setup margin 0 ns)"\n'
        "repair_timing -setup\n"
    ) in text


def test_by_default_each_setup_repair_repeats_and_hold_repair_follows_once(tmp_path):
    text = _render(tmp_path, _real_platform(tmp_path))

    post_cts = text.index(">>> Post-CTS timing repair")
    global_route = text.index(">>> Global-route repair (reroute incremental)")
    # The procedures come before each block that uses them.
    assert text.count(_procs()) == 2
    assert text.index(_procs()) < post_cts < text.rindex(_procs()) < global_route
    assert (
        'puts ">>> Post-CTS timing repair"\n'
        "estimate_parasitics -placement\n"
        "rb::setup::repair {cts} {} 3 0 {  } {repair_timing -setup}\n"
        "repair_timing -hold\n"
    ) in text
    assert (
        'puts ">>> Global-route repair: repair_timing -setup (setup margin 0 ns)"\n'
        "rb::setup::repair {global_route} {} 3 0 {Global-route repair: } "
        "{repair_timing -setup}\n"
        'puts ">>> Global-route repair: repair_timing -hold ('
    ) in text


def test_the_setup_margin_goes_to_the_repeat_in_the_liberty_unit(tmp_path):
    platform = _real_platform(
        tmp_path,
        setup_repair_calls=2,
        post_cts_repair={"setup-margin": 0.04, "hold-margin": 0.01},
        global_route_repair={"setup-margin": 0.05},
    )

    text = _render(tmp_path, platform)

    assert (
        "rb::setup::repair {cts} {} 2 40 {  } {repair_timing -setup -setup_margin 40}\n"
        'puts ">>>   repair_timing -hold -hold_margin 10 -setup_margin 40'
    ) in text
    assert (
        "rb::setup::repair {global_route} {} 2 50 {Global-route repair: } "
        "{repair_timing -setup -setup_margin 50}\n"
    ) in text


def test_post_cts_hold_only_repair_makes_no_setup_call(tmp_path):
    platform = _real_platform(
        tmp_path, post_cts_setup_repair=False, global_route_repair=None
    )

    text = _render(tmp_path, platform)

    assert "rb::setup::" not in text


def test_a_post_route_round_repeats_its_setup_repair_and_then_repairs_hold():
    repair = PostRouteRepair(setup_margin=0.04, hold_margin=0.01)

    steps = _repair_steps_tcl(
        "Post-route repair round 2",
        None,
        *repair.margins(2),
        1.0,
        None,
        restore_hold=True,
        setup_calls=3,
        stage="post_route_repair",
        round_=2,
    )

    lines = steps.splitlines()
    assert lines[1] == (
        "rb::setup::repair {post_route_repair} {2} 3 40 {Post-route repair round 2: } "
        "{repair_timing -setup -setup_margin 40}"
    )
    assert lines[2:] == [
        'puts ">>> Post-route repair round 2: repair_timing -hold -hold_margin 10 '
        "-setup_margin 40 (hold margin 0.01 ns, setup margin 0.04 ns in Liberty time "
        'unit 1ps)"',
        "rb::eco::hold::repair {post_route_repair} {2} 3 10 {Post-route repair round 2: } "
        "{repair_timing -hold -hold_margin 10 -setup_margin 40}",
    ]


_POST_ROUTE_SETUP = (
    'puts ">>> Post-route repair round 2: repair_timing -setup -setup_margin 40 '
    '(setup margin 0.04 ns in Liberty time unit 1ps)"\n'
    "repair_timing -setup -setup_margin 40\n"
)
#: Each repair with margins as one setup repair call renders it, which is the text the flow rendered before `setup-repair-calls`.
_ONE_CALL = {
    "post-cts": (
        "\n"
        'puts ">>> Post-CTS timing repair"\n'
        "estimate_parasitics -placement\n"
        'puts ">>>   repair_timing -setup -setup_margin 40 (setup margin 0.04 ns in '
        'Liberty time unit 1ps)"\n'
        "repair_timing -setup -setup_margin 40\n"
        'puts ">>>   repair_timing -hold -hold_margin 10 -setup_margin 40 (hold margin '
        '0.01 ns, setup margin 0.04 ns in Liberty time unit 1ps)"\n'
        "repair_timing -hold -hold_margin 10 -setup_margin 40\n"
    ),
    "global-route": (
        'puts ">>> Global-route repair (reroute incremental)"\n'
        "estimate_parasitics -global_routing\n"
        'puts ">>> Global-route repair: repair_timing -setup -setup_margin 50 (setup '
        'margin 0.05 ns in Liberty time unit 1ps)"\n'
        "repair_timing -setup -setup_margin 50\n"
        "global_route -start_incremental\n"
        "detailed_placement\n"
        "global_route -end_incremental -congestion_report_file $CONGESTION_RPT -verbose\n"
        "check_placement -verbose\n"
    ),
    "post-route-eco": (
        _POST_ROUTE_SETUP
        + 'puts ">>> Post-route repair round 2: repair_timing -hold -hold_margin 10 '
        "-setup_margin 40 (hold margin 0.01 ns, setup margin 0.04 ns in Liberty time "
        'unit 1ps)"\n'
        "rb::eco::hold::repair {post_route_repair} {2} 3 10 {Post-route repair round 2: } "
        "{repair_timing -hold -hold_margin 10 -setup_margin 40}\n"
    ),
    "post-route-full": (
        _POST_ROUTE_SETUP
        + 'puts ">>> Post-route repair round 2: repair_timing -hold -hold_margin 10 '
        "-setup_margin 40 (hold margin 0.01 ns, setup margin 0.04 ns in Liberty time "
        'unit 1ps)"\n'
        "repair_timing -hold -hold_margin 10 -setup_margin 40\n"
    ),
    "post-route-electrical": (
        'puts ">>> Post-route repair round 2 (electrical): repair_design -slew_margin '
        '10 -cap_margin 5"\n'
        "repair_design -slew_margin 10 -cap_margin 5\n"
        'puts ">>> Post-route repair round 2 (electrical): legalize after '
        'repair_design"\n'
        "global_route -start_incremental\n"
        "detailed_placement\n"
        "global_route -end_incremental -congestion_report_file $CONGESTION_RPT -verbose\n"
        "check_placement -verbose\n"
        'puts ">>> Post-route repair round 2 (electrical): repair_timing -setup '
        '-setup_margin 100 (setup margin 0.1 ns in Liberty time unit 1ps)"\n'
        "repair_timing -setup -setup_margin 100\n"
        'puts ">>> Post-route repair round 2 (electrical): repair_design -slew_margin '
        '10 -cap_margin 5 after timing repair"\n'
        "repair_design -slew_margin 10 -cap_margin 5\n"
    ),
}


def _one_call(case: str, tmp_path) -> str:
    """`case`'s repair rendered with `setup-repair-calls: 1` (a post-route round in round 2, Liberty unit 1 ps)."""
    if case == "post-cts":
        platform = _real_platform(
            tmp_path,
            setup_repair_calls=1,
            post_cts_repair={"setup-margin": 0.04, "hold-margin": 0.01},
        )
        return _post_cts_repair_tcl(platform, PnrMode.CLOSURE, 1.0)
    if case == "global-route":
        platform = _real_platform(
            tmp_path, setup_repair_calls=1, global_route_repair={"setup-margin": 0.05}
        )
        return _global_route_repair_tcl(
            platform.get_global_route_repair(), PnrMode.CLOSURE, 1.0, platform=platform
        )
    title = "Post-route repair round 2"
    design, setup, hold = None, 0.04, 0.01
    if case == "post-route-electrical":
        title += " (electrical)"
        design = RepairDesign(slew_margin=10, cap_margin=5, after_timing=True)
        setup, hold = 0.1, None
    eco = case == "post-route-eco"
    return _repair_steps_tcl(
        title,
        design,
        setup,
        hold,
        1.0,
        None if eco else _legalize_tcl(""),
        None,
        restore_hold=eco,
        setup_calls=1,
        stage="post_route_repair",
        round_=2,
    )


@pytest.mark.parametrize("case", list(_ONE_CALL))
def test_one_call_renders_each_repair_as_it_was(case, tmp_path):
    assert _one_call(case, tmp_path) == _ONE_CALL[case]


def test_a_run_logs_and_records_each_count(tmp_path, monkeypatch):
    """Under the stub harness: the floorplan's setup repair moves the one endpoint to -0.1 ns, post-CTS repair needs two calls to reach margin 0, and global-route repair meets it in one."""
    from test_pnr_checkpoints import _backend, _events, _runs

    backend, artefacts = _backend(
        tmp_path,
        monkeypatch,
        env={"RB_STUB_ENDPOINT_SLACKS": "-0.2 -0.1 -0.05 0.05"},
    )

    res = backend.run()

    assert res.results["result"] == "PASS", res.results
    (run_dir,) = _runs(artefacts)
    counts = [
        (e["stage"], e["call"], e["endpoints_under_margin"], e["wns_setup_ps"])
        + ((e["stop"],) if "stop" in e else ())
        for e in _events(run_dir)
        if e["event"] == "setup_repair"
    ]
    assert counts == [
        ("cts", 0, 1, -100.0),
        ("cts", 1, 1, -50.0),
        ("cts", 2, 0, 50.0, "margin_met"),
        ("global_route", 0, 0, 50.0),
        ("global_route", 1, 0, 50.0, "margin_met"),
    ]
    log = (artefacts / "pnr.log").read_text()
    assert (
        ">>>   repair_timing -setup (setup repair call 2 of at most 3)\n"
        ">>>   after setup repair call 2 of at most 3: 0 endpoint(s) under the setup"
        " margin of 0.000 ps, worst setup slack 50.000 ps\n"
    ) in log
