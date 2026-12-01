"""How `rb power` reports what OpenSTA did with a trace's activity (`tools/power_activity.py`)."""

import shutil
from contextlib import nullcontext
from pathlib import Path
from textwrap import dedent
from unittest.mock import MagicMock

import pytest
from power_support import _FakePdk, _FakePlatform

from rtl_buddy.config.power import PowerActivity, PowerConfig, PowerSuiteConfig
from rtl_buddy.logging_utils import _human_message
from rtl_buddy.runner.power_results import PowerPassResults
from rtl_buddy.tools import power_activity, power_openroad
from rtl_buddy.tools.power_openroad import OpenRoadPower

OPENROAD = shutil.which("openroad")

_TOTAL_RPT = (
    "Group                  Internal  Switching    Leakage      Total\n"
    "Total                  1.00e-06   2.00e-06   3.00e-07   3.30e-06 100.0%\n"
)

# `report_activity_annotation -report_annotated` as OpenSTA prints it, sorted by pin name.
_ANNOTATED_RPT = dedent("""\
    saif           16
    unannotated     2
    Annotated pins:
     saif clk
     saif m
     saif ub/A
     saif uf/CK
     saif um/CK
     saif um/Q
     saif uo/A
     saif uo/Y
    """)

_CENSUS = dedent(f"""\
    {power_activity.CENSUS_HEADER}
    pin clock 2.00000e+08 0.500 clk
    pin unknown 0.00000e+00 0.000 m
    pin clock 2.00000e+08 0.500 uf/CK
    pin clock 2.00000e+08 0.500 um/CK
    pin unknown 0.00000e+00 0.000 um/Q
    pin unknown 0.00000e+00 0.000 uo/A
    pin unknown 0.00000e+00 0.000 uo/Y
    pin unknown 0.00000e+00 0.000 spare/A
    pin input 1.00000e+07 0.500 d2
    origin unknown 5
    origin clock 3
    origin saif 9
    origin input 1
    """)


def _write(tmp_path, name, text):
    path = tmp_path / name
    path.write_text(text)
    return str(path)


# --- parsing and the join ---------------------------------------------------------------


def test_annotation_counts_stop_at_the_listing():
    """A pin named like a count row must not be read as one."""
    text = _ANNOTATED_RPT + " saif 99\n"
    assert power_activity.parse_annotation_counts(text) == {
        "saif": 16,
        "unannotated": 2,
    }


def test_annotation_counts_need_the_unannotated_row():
    assert power_activity.parse_annotation_counts("saif 3\n") is None


def test_the_audit_splits_annotated_fallbacks_into_clock_and_unused(tmp_path):
    """An annotated pin that takes the SDC clock's rate is `clock`, one with no activity is
    unused; an unannotated pin with no activity (`spare/A`) and a primary input at the
    default rate (`d2`) are in neither.
    """
    fields = power_activity.audit_activity(
        _write(tmp_path, "ann.rpt", _ANNOTATED_RPT),
        _write(tmp_path, "census.rpt", _CENSUS),
        "saif",
    )
    assert fields == {
        "activity_annotation": {"saif": 16, "unannotated": 2},
        "activity_origins": {"clock": 3, "input": 1, "saif": 9, "unknown": 5},
        "activity_unused": {
            "count": 4,
            "annotated": 16,
            "by_origin": {"unknown": 4},
            "examples": ["m", "um/Q", "uo/A", "uo/Y"],
        },
        "activity_annotated_clock": {
            "count": 3,
            "examples": ["clk", "uf/CK", "um/CK"],
        },
    }


def test_an_unannotated_listing_gives_the_same_join(tmp_path):
    """With fewer unannotated pins than annotated, the script lists those instead; the
    annotated census pins are then the ones the listing does not name.
    """
    unannotated = dedent("""\
        saif           16
        unannotated     2
        Unannotated pins:
         d2
         spare/A
        """)
    fields = power_activity.audit_activity(
        _write(tmp_path, "ann.rpt", unannotated),
        _write(tmp_path, "census.rpt", _CENSUS),
        "saif",
    )
    assert fields["activity_unused"]["examples"] == ["m", "um/Q", "uo/A", "uo/Y"]
    assert fields["activity_unused"]["count"] == 4
    assert fields["activity_annotated_clock"]["count"] == 3


def test_an_empty_unannotated_listing_means_every_pin_was_annotated(tmp_path):
    fields = power_activity.audit_activity(
        _write(tmp_path, "ann.rpt", "saif 9\nunannotated 0\nUnannotated pins:\n"),
        _write(tmp_path, "census.rpt", _CENSUS),
        "saif",
    )
    # `spare/A` and `d2` included: with nothing unannotated, every census pin was annotated.
    assert fields["activity_unused"]["count"] == 6
    assert fields["activity_unused"]["by_origin"] == {"input": 1, "unknown": 5}


def test_another_sources_annotations_are_not_taken_from_an_unannotated_listing(
    tmp_path,
):
    """The unannotated listing's complement includes pins the SDC annotated; with another
    source in the counts, the join is skipped rather than miscounted.
    """
    fields = power_activity.audit_activity(
        _write(
            tmp_path, "ann.rpt", "saif 15\ninput 1\nunannotated 0\nUnannotated pins:\n"
        ),
        _write(tmp_path, "census.rpt", _CENSUS),
        "saif",
    )
    assert set(fields) == {"activity_annotation", "activity_origins"}


def test_the_unannotated_listing_needs_every_annotation_to_be_the_traces():
    tcl = "\n".join(
        power_activity.annotation_tcl(
            "a.rpt", "a.tmp", list_pins=True, trace_origin="vcd"
        )
    )
    assert 'if {$rb_k eq "vcd"} {set rb_trace $rb_n}' in tcl
    assert "$rb_trace == $rb_ann" in tcl


def test_examples_are_capped_and_counts_are_not(tmp_path):
    census = power_activity.CENSUS_HEADER + "\n"
    census += "".join(f"pin unknown 0 0 u{i:02d}/Y\n" for i in range(12))
    census += "origin unknown 12\n"
    fields = power_activity.audit_activity(
        _write(tmp_path, "ann.rpt", "vcd 12\nunannotated 0\nUnannotated pins:\n"),
        _write(tmp_path, "census.rpt", census),
        "vcd",
        examples=3,
    )
    assert fields["activity_unused"]["count"] == 12
    assert fields["activity_unused"]["examples"] == ["u00/Y", "u01/Y", "u02/Y"]


def test_a_pin_annotated_by_another_source_is_not_the_traces(tmp_path):
    """In an annotated listing only the trace's own origin counts."""
    fields = power_activity.audit_activity(
        _write(
            tmp_path,
            "ann.rpt",
            "saif 1\ninput 1\nunannotated 0\nAnnotated pins:\n input m\n saif uo/A\n",
        ),
        _write(tmp_path, "census.rpt", _CENSUS),
        "saif",
    )
    assert fields["activity_unused"]["examples"] == ["uo/A"]


@pytest.mark.parametrize(
    "census",
    [
        pytest.param(None, id="opted-out"),
        pytest.param("not a census\norigin saif 3\n", id="foreign-header"),
        pytest.param(
            power_activity.CENSUS_HEADER + "\norigin  9\n", id="no-origin-field"
        ),
        pytest.param(
            power_activity.CENSUS_HEADER + "\npin unknown x y a/B\norigin unknown 1\n",
            id="bad-number",
        ),
    ],
)
def test_without_a_usable_census_only_the_counts_are_reported(tmp_path, census):
    """An OpenSTA whose `activity` property has no origin field cannot be audited."""
    census_path = _write(tmp_path, "census.rpt", census) if census else None
    fields = power_activity.audit_activity(
        _write(tmp_path, "ann.rpt", _ANNOTATED_RPT), census_path, "saif"
    )
    assert fields == {"activity_annotation": {"saif": 16, "unannotated": 2}}


def test_counts_without_a_listing_give_origins_but_no_join(tmp_path):
    fields = power_activity.audit_activity(
        _write(tmp_path, "ann.rpt", "saif 16\nunannotated 2\n"),
        _write(tmp_path, "census.rpt", _CENSUS),
        "saif",
    )
    assert set(fields) == {"activity_annotation", "activity_origins"}


def test_no_annotation_report_gives_no_fields(tmp_path):
    assert (
        power_activity.audit_activity(str(tmp_path / "missing.rpt"), None, "saif") == {}
    )


def test_the_warning_names_count_origins_and_examples():
    text = _human_message(
        "power.trace_activity_unused",
        {
            "power": "p",
            "trace": "saif",
            "count": 7,
            "annotated": 16,
            "by_origin": {"unknown": 7},
            "examples": ["um/Q", "uo/A"],
            "report": "activity_census.rpt",
        },
    )
    assert "7 of the 16 pins the SAIF annotated" in text
    assert "(unknown: 7)" in text
    assert "um/Q, uo/A, +5 more" in text


# --- clock rates: the SAIF against the SDC clock --------------------------------------------


def _saif_text(body, *, timescale="1 ns", duration="(DURATION 100)"):
    return (
        '(SAIFILE (SAIFVERSION "2.0") (DIRECTION "backward") (DESIGN "top")\n'
        f"(DIVIDER /) (TIMESCALE {timescale}) {duration}\n{body})\n"
    )


def _rec(name, tc, t1=50):
    return f"({name} (T0 {100 - t1}) (T1 {t1}) (TX 0) (TC {tc}))"


# A testbench around the design, as `rb saif` writes it from a waveform: the scope is two
# levels down, one instance name holds `.` and an escaped bus index, and a port is a bus bit.
_CV1 = _rec("cv\\[1\\]", 40)
_TB_SAIF = _saif_text(
    f"""(INSTANCE tb
 (NET {_rec("clk", 99)})
 (INSTANCE u_dut
  (NET {_rec("clk", 20)} {_CV1})
  /* a comment (with parentheses) */
  (PORT {_rec("d", 77)})
  (INSTANCE "BUF" u_a.ck\\[3\\] (NET {_rec("A", 0, 0)} {_rec("Y", 0, 0)}))
  (INSTANCE u_sub (NET {_rec("c", 0, 0)}) (INSTANCE ub (NET {_rec("A", 10)})))))
(INSTANCE other (NET {_rec("clk", 55)}))
"""
)


def test_the_saif_is_read_as_read_saif_scopes_and_names_it(tmp_path):
    """Pins are named from the instance path below the scope, escapes removed; a `PORT`
    record, a comment and the testbench's own nets are not the design's.
    """
    got = power_activity.read_saif_activity(
        _write(tmp_path, "a.saif", _TB_SAIF),
        "tb/u_dut",
        {"clk", "cv[1]", "d", "u_a.ck[3]/A", "u_a.ck[3]/Y", "u_sub/ub/A", "u_sub/c"},
    )
    assert got == {
        "clk": (2e8, 0.5),
        "cv[1]": (4e8, 0.5),
        "u_a.ck[3]/A": (0.0, 0.0),
        "u_a.ck[3]/Y": (0.0, 0.0),
        "u_sub/ub/A": (1e8, 0.5),
        "u_sub/c": (0.0, 0.0),
    }


def test_a_record_straddling_the_read_size_is_read_whole(tmp_path, monkeypatch):
    path = _write(tmp_path, "a.saif", _TB_SAIF)
    wanted = {"clk", "cv[1]", "u_a.ck[3]/Y", "u_sub/ub/A"}
    whole = power_activity.read_saif_activity(path, "tb/u_dut", wanted)
    monkeypatch.setattr(power_activity, "_SAIF_CHUNK", 7)
    monkeypatch.setattr(power_activity, "_SAIF_MARGIN", 64)
    assert power_activity.read_saif_activity(path, "tb/u_dut", wanted) == whole
    assert len(whole) == 4


def test_a_gzip_saif_and_its_timescale(tmp_path):
    """`10 ps` makes a 100-unit trace 1 ns long: 20 transitions are 2e10 a second."""
    import gzip

    path = tmp_path / "a.saif.gz"
    path.write_bytes(
        gzip.compress(
            _saif_text(
                f"(INSTANCE top (NET {_rec('clk', 20)}))\n", timescale="10 ps"
            ).encode()
        )
    )
    assert power_activity.read_saif_activity(str(path), "top", {"clk"}) == {
        "clk": (pytest.approx(2e10), 0.5)
    }


@pytest.mark.parametrize("compress", [False, True], ids=["plain", "gzip"])
def test_a_saif_that_changed_since_openroad_read_it_is_refused(tmp_path, compress):
    """The hash is of the file's bytes, compressed or not, as `_hash_trace` takes it."""
    import gzip
    import hashlib

    text = _saif_text(f"(INSTANCE top (NET {_rec('clk', 20)}))\n").encode()
    data = gzip.compress(text) if compress else text
    path = tmp_path / "a.saif"
    path.write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    assert power_activity.read_saif_activity(
        str(path), "top", {"clk"}, sha256=digest
    ) == {"clk": (2e8, 0.5)}
    with pytest.raises(ValueError, match="changed after OpenROAD read it"):
        power_activity.read_saif_activity(
            str(path), "top", {"clk"}, sha256=hashlib.sha256(b"x").hexdigest()
        )


def test_two_records_for_one_pin_that_disagree_name_neither(tmp_path):
    body = (
        f"(INSTANCE top (NET {_rec('clk', 20)} {_rec('d', 4)})\n"
        f" (NET {_rec('clk', 0)} {_rec('d', 4)}))\n"
    )
    got = power_activity.read_saif_activity(
        _write(tmp_path, "a.saif", _saif_text(body)), "top", {"clk", "d"}
    )
    assert got == {"d": (4e7, 0.5)}


@pytest.mark.parametrize(
    "text, match",
    [
        pytest.param(_saif_text("", duration=""), "DURATION", id="no-duration"),
        pytest.param(_saif_text("", timescale="1 s"), "TIMESCALE", id="bad-unit"),
        pytest.param(_saif_text("", timescale="3 ns"), "TIMESCALE", id="bad-multiple"),
        pytest.param(_saif_text("/* open"), "unterminated", id="open-comment"),
    ],
)
def test_a_saif_read_saif_refuses_is_refused(tmp_path, text, match):
    with pytest.raises(ValueError, match=match):
        power_activity.read_saif_activity(
            _write(tmp_path, "a.saif", text), "top", {"clk"}
        )


def test_the_census_keeps_the_clock_pins_rates_and_the_clocks(tmp_path):
    census = (
        _CENSUS + "clock 1e-08 clk\nclock x bad\nclock 0 zero\nclock 5e-09 gen clk\n"
    )
    parsed = power_activity.parse_census(_write(tmp_path, "c.rpt", census))
    assert parsed.clock_activity == {
        "clk": (2e8, 0.5),
        "uf/CK": (2e8, 0.5),
        "um/CK": (2e8, 0.5),
    }
    assert parsed.clocks == [("clk", 1e-08), ("gen clk", 5e-09)]


def _clock_census(pins, clocks=(("clk", 1e-8), ("out", 1e-8), ("fast", 2.5e-9))):
    census = power_activity.Census()
    for pin, density in pins.items():
        census.pins[pin] = "clock"
        census.clock_activity[pin] = (density, 0.5)
    census.clocks = list(clocks)
    return census


def _audit(tmp_path, pins, body, *, tolerance=0.1, saif=None, examples=5):
    path = saif or _write(tmp_path, "a.saif", _saif_text(body))
    return power_activity.clock_rate_audit(
        _clock_census(pins),
        set(pins),
        power_activity.ClockCheck(saif=path, scope="top", tolerance=tolerance),
        examples=examples,
    )


def test_a_stopped_clock_is_one_finding_naming_its_clocks(tmp_path):
    """The issue's case: every pin of a 10 ns clock is annotated with TC 0. The two SDC
    clocks of that period are named; the other clock's agreeing pin is its own group.
    """
    pins = {"clk": 2e8, "uclk/A": 2e8, "uclk/Y": 2e8, "uf/CK": 8e8}
    body = (
        f"(INSTANCE top (NET {_rec('clk', 0, 0)})\n"
        f" (INSTANCE uclk (NET {_rec('A', 0, 0)} {_rec('Y', 0, 0)}))\n"
        f" (INSTANCE uf (NET {_rec('CK', 80)})))\n"
    )
    result = _audit(tmp_path, pins, body, examples=2)
    assert result == {
        "tolerance": 0.1,
        "compared": 4,
        "mismatched": 3,
        "mismatched_above": 0,
        "mismatched_below": 3,
        "unmatched": 0,
        "groups": [
            {
                "clocks": ["clk", "out"],
                "used_density": 2e8,
                "used_duty": 0.5,
                "compared": 3,
                "mismatched": 3,
                "mismatched_above": 0,
                "mismatched_below": 3,
                "trace_density_min": 0.0,
                "trace_density_max": 0.0,
                "examples": [
                    {"pin": "clk", "density": 0.0, "duty": 0.0, "direction": "below"},
                    {
                        "pin": "uclk/A",
                        "density": 0.0,
                        "duty": 0.0,
                        "direction": "below",
                    },
                ],
            },
            {
                "clocks": ["fast"],
                "used_density": 8e8,
                "used_duty": 0.5,
                "compared": 1,
                "mismatched": 0,
                "mismatched_above": 0,
                "mismatched_below": 0,
                "trace_density_min": 8e8,
                "trace_density_max": 8e8,
                "examples": [],
            },
        ],
    }
    assert power_activity.clock_rate_failing(result, "fail-above") == []
    assert power_activity.clock_rate_failing(result, "fail") == ["below"]
    assert power_activity.clock_rate_qualifier(result) == (
        "; 3 SAIF-annotated clock pin(s) switch slower in the SAIF than the SDC clock "
        "rate report_power used, so the watts overstate the workload "
        "(clk, out: SAIF 0/s, used 2e+08/s)"
    )


def test_both_directions_in_one_clock_are_counted_and_described_apart(tmp_path):
    """`fail-above` fails on the faster pin only; the description names its own rate."""
    pins = {"clk": 2e8, "u0/CK": 2e8, "u1/CK": 2e8}
    body = (
        f"(INSTANCE top (NET {_rec('clk', 20)})\n"
        f" (INSTANCE u0 (NET {_rec('CK', 60)}))\n"
        f" (INSTANCE u1 (NET {_rec('CK', 0, 0)})))\n"
    )
    result = _audit(tmp_path, pins, body)
    assert (result["mismatched_above"], result["mismatched_below"]) == (1, 1)
    [group] = result["groups"]
    assert [(e["pin"], e["direction"]) for e in group["examples"]] == [
        ("u0/CK", "above"),
        ("u1/CK", "below"),
    ]
    assert power_activity.clock_rate_failing(result, "fail-above") == ["above"]
    assert power_activity.clock_rate_failing(result, "warn") == []
    assert power_activity.clock_rate_fail_desc(result, "fail-above") == (
        "the SAIF's clock rate exceeds the SDC rate report_power used by more than "
        "10% on 1 SAIF-annotated clock pin(s), so the watts understate the workload "
        "(clk, out: SAIF up to 6e+08/s, used 2e+08/s); "
        "activity.clock-rate-check: fail-above"
    )
    assert power_activity.clock_rate_fail_desc(result, "fail") == (
        "the SAIF's clock rate differs from the SDC rate report_power used by more "
        "than 10% on 2 SAIF-annotated clock pin(s) (clk, out: SAIF up to 6e+08/s, "
        "used 2e+08/s; clk, out: SAIF as little as 0/s, used 2e+08/s); "
        "activity.clock-rate-check: fail"
    )
    qualifier = power_activity.clock_rate_qualifier(result)
    assert "1 SAIF-annotated clock pin(s) switch faster" in qualifier
    assert "1 SAIF-annotated clock pin(s) switch slower" in qualifier


@pytest.mark.parametrize(
    "tc, tolerance, above, below",
    [
        pytest.param(20, 0.1, 0, 0, id="same-rate"),
        pytest.param(18, 0.1, 0, 0, id="at-tolerance-below"),
        pytest.param(22, 0.1, 0, 0, id="at-tolerance-above"),
        pytest.param(17, 0.1, 0, 1, id="past-tolerance-below"),
        pytest.param(23, 0.1, 1, 0, id="past-tolerance-above"),
        pytest.param(10, 0.1, 0, 1, id="half-rate"),
        pytest.param(40, 0.1, 1, 0, id="double-rate"),
        pytest.param(10, 1.0, 0, 0, id="wide-tolerance"),
        pytest.param(19, 0.0, 0, 1, id="zero-tolerance"),
    ],
)
def test_a_pin_disagrees_past_the_relative_tolerance(
    tmp_path, tc, tolerance, above, below
):
    body = f"(INSTANCE top (NET {_rec('clk', tc)}))\n"
    result = _audit(tmp_path, {"clk": 2e8}, body, tolerance=tolerance)
    assert (
        result["compared"],
        result["mismatched_above"],
        result["mismatched_below"],
        result["mismatched"],
    ) == (1, above, below, above + below)


def test_a_pin_without_a_single_record_is_unmatched_not_agreeing(tmp_path):
    """`gone/CK` has no record; `a.b/Y` and `a\\.b/Y` are one name to the SAIF."""
    pins = {"clk": 2e8, "gone/CK": 2e8, "a.b/Y": 2e8, "a\\.b/Y": 2e8}
    body = (
        f"(INSTANCE top (NET {_rec('clk', 20)}) (INSTANCE a.b (NET {_rec('Y', 20)})))\n"
    )
    result = _audit(tmp_path, pins, body)
    assert (result["compared"], result["mismatched"], result["unmatched"]) == (1, 0, 3)
    assert result["unmatched_examples"] == ["a.b/Y", "a\\.b/Y", "gone/CK"]


def test_an_unreadable_saif_leaves_every_pin_unmatched(tmp_path):
    result = _audit(tmp_path, {"clk": 2e8}, None, saif=str(tmp_path / "missing.saif"))
    assert (result["compared"], result["unmatched"]) == (0, 1)
    assert "missing.saif" in result["error"]


def test_no_annotated_clock_pin_reads_no_saif(tmp_path):
    result = _audit(tmp_path, {}, None, saif=str(tmp_path / "missing.saif"))
    assert result == {
        "tolerance": 0.1,
        "compared": 0,
        "mismatched": 0,
        "mismatched_above": 0,
        "mismatched_below": 0,
        "unmatched": 0,
        "groups": [],
    }


def test_the_clock_check_joins_the_audit_only_when_asked(tmp_path):
    ann = _write(tmp_path, "ann.rpt", _ANNOTATED_RPT)
    census = _write(tmp_path, "census.rpt", _CENSUS + "clock 1e-08 clk\n")
    without = power_activity.audit_activity(ann, census, "saif")
    assert "activity_clock_rate" not in without
    fields = power_activity.audit_activity(
        ann,
        census,
        "saif",
        clock_check=power_activity.ClockCheck(
            saif=_write(tmp_path, "a.saif", _SAIF), scope="top"
        ),
    )
    clock_rate = fields["activity_clock_rate"]
    assert (clock_rate["compared"], clock_rate["mismatched"]) == (3, 0)
    assert clock_rate["groups"][0]["clocks"] == ["clk"]


def _mismatch_fields(direction, action, check, low, high):
    count = "mismatched_" + direction
    return {
        "power": "p",
        "direction": direction,
        "action": action,
        "check": check,
        "mismatched": 7,
        "compared": 9,
        "tolerance": 0.1,
        "groups": [
            {
                "clocks": ["clk"],
                "used_density": 2e8,
                "trace_density_min": low,
                "trace_density_max": high,
                count: 7,
                "examples": [{"pin": "clk"}, {"pin": "u/A"}],
            }
        ],
        "report": "activity_census.rpt",
    }


@pytest.mark.parametrize(
    "fields, expected",
    [
        pytest.param(
            _mismatch_fields("above", "fail", "fail-above", 4e8, 4e8),
            [
                "the SAIF switches faster than the SDC clock rate",
                "clk at 2e+08/s where the SAIF has 4e+08/s (clk, u/A, +5 more)",
                "the watts understate the workload, and the run fails "
                "(activity.clock-rate-check: fail-above)",
            ],
            id="above-fail",
        ),
        pytest.param(
            _mismatch_fields("below", "warn", "fail-above", 0.0, 0.0),
            [
                "the SAIF switches slower than the SDC clock rate",
                "clk at 2e+08/s where the SAIF has 0/s (clk, u/A, +5 more)",
                "the watts overstate the workload, and the run passes with this "
                "warning (activity.clock-rate-check: fail-above)",
            ],
            id="below-warn",
        ),
        pytest.param(
            _mismatch_fields("above", "warn", "warn", 2e8, 6e8),
            ["where the SAIF has up to 6e+08/s", "passes with this warning"],
            id="above-warn-range",
        ),
        pytest.param(
            _mismatch_fields("below", "fail", "fail", 0.0, 2e8),
            ["where the SAIF has as little as 0/s", "the run fails"],
            id="below-fail-range",
        ),
    ],
)
def test_the_clock_rate_message_reads_for_each_direction_and_action(fields, expected):
    text = _human_message("power.trace_clock_rate_mismatch", fields)
    assert "on 7 of the 9 SAIF-annotated clock pins" in text
    assert "by more than 10%" in text
    for part in expected:
        assert part in text


def test_the_unchecked_message_names_the_pins_and_the_reason():
    text = _human_message(
        "power.trace_clock_rate_unchecked",
        {"power": "p", "count": 3, "compared": 0, "examples": ["a"], "error": "boom"},
    )
    assert "3 SAIF-annotated clock pin(s)" in text
    assert "(boom)" in text
    assert "a, +2 more" in text


# --- the generated script ---------------------------------------------------------------


def _backend(
    tmp_path,
    *,
    mode="dynamic",
    saif=True,
    vcd=False,
    origin_census=True,
    clock_rate_check=power_activity.CLOCK_RATE_CHECK_DEFAULT,
    clock_rate_tolerance=power_activity.CLOCK_RATE_TOLERANCE,
):
    netlist = tmp_path / "synth_netlist.v"
    netlist.write_text("module top(); endmodule\n")
    sdc = tmp_path / "constraints.sdc"
    sdc.write_text("create_clock -period 10 [get_ports clk]\n")
    trace = tmp_path / ("dump.saif" if saif else "dump.vcd")
    # The design below, its clock running at the SDC's 10 ns, as `_CENSUS` has it.
    trace.write_text(_SAIF)
    cfg = PowerConfig(
        name="demo_power",
        desc="demo",
        tool="openroad",
        mode=mode,
        netlist_source="synth",
        synth_name="demo_synth",
        synth_suite_path=str(tmp_path / "synth.yaml"),
        pnr_name=None,
        pnr_suite_path=None,
        constraints=str(sdc),
        platform="typ",
        activity=PowerActivity(
            saif=str(trace) if saif else None,
            vcd=str(trace) if vcd else None,
            scope="top",
            default_toggle_rate=0.1,
            default_static_prob=0.5,
            origin_census=origin_census,
            clock_rate_check=clock_rate_check,
            clock_rate_tolerance=clock_rate_tolerance,
        ),
        _reglvl=None,
        tool_overrides=None,
    )
    backend = OpenRoadPower(
        name="demo/openroad",
        power_cfg=cfg,
        suite_dir=str(tmp_path),
        root_cfg=MagicMock(),
    )
    backend._resolve_inputs = lambda: {
        "netlist": str(netlist),
        "odb": None,
        "sdc": str(sdc),
        "top": "top",
    }
    backend._resolve_platform = lambda: _FakePlatform()
    return backend


def _script(backend) -> str:
    return Path(backend._write_script()).read_text()


@pytest.mark.parametrize(
    "kwargs, origin",
    [
        pytest.param({"saif": True}, "saif", id="saif"),
        pytest.param({"saif": False, "vcd": True}, "vcd", id="vcd"),
    ],
)
def test_a_trace_run_audits_after_the_by_product_marker(tmp_path, kwargs, origin):
    """Both blocks follow `_DETAIL_MARKER`, so an error in them cannot fail the run, and
    publish by rename from staging names.
    """
    backend = _backend(tmp_path, **kwargs)
    script = _script(backend)
    marker = script.index(OpenRoadPower._DETAIL_MARKER)
    annotation = backend._activity_annotation_path()
    census = backend._activity_census_path()
    assert script.index("report_activity_annotation") > marker
    assert script.index("get_property $rb_pin activity") > marker
    assert f'$rb_org ne "{origin}"' in script
    assert f"file rename -force {{{annotation}.tmp}} {{{annotation}}}" in script
    assert f"file rename -force {{{census}.tmp}} {{{census}}}" in script
    assert script.index("get_property $rb_pin activity") < script.index("\nexit")


def test_the_annotation_block_lists_the_shorter_side(tmp_path):
    script = _script(_backend(tmp_path))
    assert "report_activity_annotation -report_unannotated" in script
    assert "report_activity_annotation -report_annotated" in script
    assert "$rb_unann < $rb_ann" in script


def test_origin_census_off_keeps_only_the_counts(tmp_path):
    script = _script(_backend(tmp_path, origin_census=False))
    assert "report_activity_annotation >" in script
    assert "-report_annotated" not in script
    assert "-report_unannotated" not in script
    assert "get_property $rb_pin activity" not in script


@pytest.mark.parametrize(
    "mode, saif",
    [
        pytest.param("static", True, id="static"),
        pytest.param("dynamic", False, id="synthetic"),
    ],
)
def test_a_run_without_a_trace_has_nothing_to_audit(tmp_path, mode, saif):
    script = _script(_backend(tmp_path, mode=mode, saif=saif))
    assert "report_activity_annotation" not in script
    assert "rb_origin" not in script


def test_origin_census_loads_from_power_yaml(tmp_path):
    (tmp_path / "power.yaml").write_text(
        dedent("""\
            rtl-buddy-filetype: power_config
            runs:
              - name: census_on
                desc: d
                mode: dynamic
                synth: s
                synth-path: synth.yaml
                constraints: c.sdc
                platform: typ
                activity: {saif: dump.saif}
              - name: census_off
                desc: d
                mode: dynamic
                synth: s
                synth-path: synth.yaml
                constraints: c.sdc
                platform: typ
                activity: {saif: dump.saif, origin-census: false}
            """)
    )
    suite = PowerSuiteConfig(str(tmp_path / "power.yaml"))
    [on] = suite.get_runs("census_on")
    [off] = suite.get_runs("census_off")
    assert on.get_activity().origin_census is True
    assert off.get_activity().origin_census is False


def _power_yaml(tmp_path, activity):
    (tmp_path / "power.yaml").write_text(
        dedent(f"""\
            rtl-buddy-filetype: power_config
            runs:
              - name: r
                desc: d
                mode: dynamic
                synth: s
                synth-path: synth.yaml
                constraints: c.sdc
                platform: typ
                activity: {{{activity}}}
            """)
    )
    return str(tmp_path / "power.yaml")


@pytest.mark.parametrize(
    "activity, check, tolerance",
    [
        pytest.param("saif: dump.saif", "fail-above", 0.1, id="defaults"),
        pytest.param(
            "saif: dump.saif, clock-rate-check: fail-above",
            "fail-above",
            0.1,
            id="fail-above-written",
        ),
        pytest.param("saif: dump.saif, clock-rate-check: warn", "warn", 0.1, id="warn"),
        pytest.param(
            "saif: dump.saif, clock-rate-check: fail, clock-rate-tolerance: 0.25",
            "fail",
            0.25,
            id="fail",
        ),
        pytest.param(
            "saif: dump.saif, clock-rate-check: 'off', clock-rate-tolerance: 0",
            "off",
            0.0,
            id="off-int-tolerance",
        ),
        # Unset, the default skips a run it cannot check: existing VCD and census-off
        # configs load as before. `warn` cannot gate, so it needs neither either.
        pytest.param("vcd: d.vcd", "fail-above", 0.1, id="vcd-default"),
        pytest.param(
            "saif: dump.saif, origin-census: false",
            "fail-above",
            0.1,
            id="census-off-default",
        ),
        pytest.param(
            "vcd: d.vcd, origin-census: false, clock-rate-check: warn",
            "warn",
            0.1,
            id="vcd-warn",
        ),
    ],
)
def test_the_clock_rate_check_loads_from_power_yaml(
    tmp_path, activity, check, tolerance
):
    [run] = PowerSuiteConfig(_power_yaml(tmp_path, activity)).get_runs("r")
    assert run.get_activity().clock_rate_check == check
    assert run.get_activity().clock_rate_tolerance == tolerance


@pytest.mark.parametrize(
    "activity, match",
    [
        pytest.param(
            "saif: dump.saif, clock-rate-tolerance: -0.1",
            "clock-rate-tolerance must be a number of 0 or more",
            id="negative-tolerance",
        ),
        pytest.param(
            "saif: dump.saif, clock-rate-tolerance: .nan",
            "clock-rate-tolerance must be a number of 0 or more",
            id="nan-tolerance",
        ),
        pytest.param(
            "vcd: d.vcd, clock-rate-check: fail",
            "clock-rate-check: fail compares .* no activity.saif was provided",
            id="fail-with-vcd",
        ),
        pytest.param(
            "vcd: d.vcd, clock-rate-check: fail-above",
            "clock-rate-check: fail-above compares .* no activity.saif was provided",
            id="fail-above-written-with-vcd",
        ),
        pytest.param(
            "saif: dump.saif, clock-rate-check: fail-above, origin-census: false",
            "activity.origin-census: false turns off",
            id="fail-above-written-without-census",
        ),
        pytest.param(
            "saif: dump.saif, clock-rate-check: fail, origin-census: false",
            "activity.origin-census: false turns off",
            id="fail-without-census",
        ),
        pytest.param(
            "saif: dump.saif, clock-rate-check: maybe",
            "failed to load",
            id="unknown-check",
        ),
    ],
)
def test_a_clock_rate_check_that_cannot_run_as_asked_fails_setup(
    tmp_path, activity, match
):
    from rtl_buddy.errors import FatalRtlBuddyError

    with pytest.raises(FatalRtlBuddyError, match=match):
        PowerSuiteConfig(_power_yaml(tmp_path, activity)).get_runs("r")


def test_the_clock_check_reads_the_saif_openroad_read(tmp_path):
    """The instance-mapped copy when there is a map; nothing for a VCD or with the check off."""
    backend = _backend(tmp_path)
    assert backend._clock_check() == power_activity.ClockCheck(
        saif=backend.power_cfg.activity.saif, scope="top", tolerance=0.1
    )
    backend._trace_sha256 = "abc"
    assert backend._clock_check().sha256 == "abc"
    # The mapped copy is the run's own file; the hash is the source SAIF's.
    backend._instance_map = object()
    assert backend._clock_check().saif == backend._mapped_saif_path()
    assert backend._clock_check().sha256 is None
    assert _backend(tmp_path, saif=False, vcd=True)._clock_check() is None
    assert _backend(tmp_path, clock_rate_check="off")._clock_check() is None
    assert _backend(tmp_path, origin_census=False)._clock_check() is None
    # Built in code without the option: the default mode.
    assert backend.power_cfg.activity.clock_rate_check == "fail-above"


# --- the run ----------------------------------------------------------------------------


def _run(tmp_path, monkeypatch, *, annotation=None, census=None, trace=None, **kwargs):
    """Run a backend whose fake OpenROAD writes the given audit files; ``trace`` replaces the SAIF or VCD."""
    backend = _backend(tmp_path, **kwargs)
    if trace is not None:
        activity = backend.power_cfg.activity
        Path(activity.saif or activity.vcd).write_text(trace)
    events = []
    real = power_openroad.log_event

    def _record(logger, level, event, /, **fields):
        events.append((level, event, fields))
        return real(logger, level, event, **fields)

    monkeypatch.setattr(power_openroad, "log_event", _record)
    monkeypatch.setattr(power_openroad.shutil, "which", lambda _n: "/usr/bin/openroad")
    monkeypatch.setattr(power_openroad, "task_status", lambda *a, **k: nullcontext())

    def _fake_run(cmd, **_kwargs):
        Path(cmd[cmd.index("-log") + 1]).write_text("")
        Path(backend._report_path()).write_text(_TOTAL_RPT)
        if annotation is not None:
            Path(backend._activity_annotation_path()).write_text(annotation)
        if census is not None:
            Path(backend._activity_census_path()).write_text(census)
        return MagicMock(returncode=0)

    monkeypatch.setattr(power_openroad.subprocess, "run", _fake_run)
    return backend, backend.run(), events


def _named(events, name):
    return [(level, fields) for level, event, fields in events if event == name]


def test_unused_annotation_warns_and_lands_in_the_results(tmp_path, monkeypatch):
    import logging

    _backend_, result, events = _run(
        tmp_path, monkeypatch, annotation=_ANNOTATED_RPT, census=_CENSUS
    )
    assert isinstance(result, PowerPassResults)
    assert result.results["activity_unused"]["count"] == 4
    assert result.results["activity_annotated_clock"]["count"] == 3
    assert result.results["activity_annotation"] == {"saif": 16, "unannotated": 2}
    [(level, fields)] = _named(events, "power.trace_activity_unused")
    assert level == logging.WARNING
    assert fields["count"] == 4
    assert fields["annotated"] == 16
    assert fields["examples"] == ["m", "um/Q", "uo/A", "uo/Y"]
    assert _named(events, "power.activity_annotation")
    # `--machine` carries all four fields.
    from rtl_buddy.rtl_buddy import RtlBuddy

    row = RtlBuddy._power_result_row(
        None, {"power_name": "demo_power", "results": result}
    )
    for key in (
        "activity_annotation",
        "activity_origins",
        "activity_unused",
        "activity_annotated_clock",
    ):
        assert row[key] == result.results[key]


def test_a_fully_used_trace_does_not_warn(tmp_path, monkeypatch):
    census = power_activity.CENSUS_HEADER + "\norigin saif 16\n"
    _b, result, events = _run(
        tmp_path,
        monkeypatch,
        annotation="saif 16\nunannotated 0\nUnannotated pins:\n",
        census=census,
    )
    assert result.results["activity_unused"]["count"] == 0
    assert result.results["activity_origins"] == {"saif": 16}
    assert not _named(events, "power.trace_activity_unused")


def test_a_missing_audit_costs_only_the_fields(tmp_path, monkeypatch):
    """An OpenSTA without `report_activity_annotation` writes neither file; the run passes."""
    _b, result, events = _run(tmp_path, monkeypatch)
    assert isinstance(result, PowerPassResults)
    assert not any(k.startswith("activity_a") for k in result.results)
    assert "activity_unused" not in result.results
    assert not _named(events, "power.trace_activity_unused")


def test_a_previous_runs_audit_does_not_survive_the_clear(tmp_path):
    backend = _backend(tmp_path)
    paths = [
        backend._activity_annotation_path(),
        backend._activity_census_path(),
        backend._staging_path(backend._activity_annotation_path()),
        backend._staging_path(backend._activity_census_path()),
    ]
    for path in paths:
        Path(path).write_text("stale\n")
    assert backend._clear_stale_report() is None
    assert [p for p in paths if Path(p).exists()] == []


_CLOCKED_CENSUS = _CENSUS + "clock 1e-08 clk\n"


def _clock_trace(clk=20, uf=20, um=20):
    """`_SAIF` with the clock port's and the two CK pins' TC over 100 ns; 20 is the SDC's 2e8."""
    trace = (
        _SAIF.replace(f"(clk {_R} (TC 20))", f"(clk {_R} (TC {clk}))")
        .replace(
            f"(INSTANCE uf (NET (CK {_R} (TC 20))",
            f"(INSTANCE uf (NET (CK {_R} (TC {uf}))",
        )
        .replace(
            f"(INSTANCE um (NET (CK {_R} (TC 20))",
            f"(INSTANCE um (NET (CK {_R} (TC {um}))",
        )
    )
    assert (clk, uf, um) == (20, 20, 20) or trace != _SAIF
    return trace


def _run_clock(tmp_path, monkeypatch, *, tc=None, trace=None, **kwargs):
    """A run whose census says `report_power` costed `clk`, `uf/CK` and `um/CK` at 2e8."""
    return _run(
        tmp_path,
        monkeypatch,
        annotation=_ANNOTATED_RPT,
        census=_CLOCKED_CENSUS,
        trace=trace or _clock_trace(tc, tc, tc),
        **kwargs,
    )


def _row(result):
    from rtl_buddy.rtl_buddy import RtlBuddy

    return RtlBuddy._power_result_row(
        None, {"power_name": "demo_power", "results": result}
    )


def test_a_stopped_clock_passes_with_a_warning_by_default(tmp_path, monkeypatch):
    """Slower in the SAIF: the watts overstate the workload, which the default warns about."""
    import logging

    _b, result, events = _run_clock(tmp_path, monkeypatch, tc=0)
    assert isinstance(result, PowerPassResults)
    clock_rate = result.results["activity_clock_rate"]
    assert (
        clock_rate["compared"],
        clock_rate["mismatched_above"],
        clock_rate["mismatched_below"],
    ) == (3, 0, 3)
    assert clock_rate["groups"][0]["clocks"] == ["clk"]
    assert result.results["desc"] == (
        "Power analysis passed; 3 SAIF-annotated clock pin(s) switch slower in the "
        "SAIF than the SDC clock rate report_power used, so the watts overstate the "
        "workload (clk: SAIF 0/s, used 2e+08/s)"
    )
    [(level, fields)] = _named(events, "power.trace_clock_rate_mismatch")
    assert level == logging.WARNING
    assert (fields["direction"], fields["action"], fields["check"]) == (
        "below",
        "warn",
        "fail-above",
    )
    assert fields["groups"] == clock_rate["groups"]
    assert not _named(events, "power.trace_clock_rate_unchecked")
    # The macro outputs' warning is a separate finding and still fires.
    assert _named(events, "power.trace_activity_unused")
    assert _row(result)["activity_clock_rate"] == clock_rate


def _assert_clock_rate_failed(backend, result, events):
    import logging

    assert result.results["result"] == "FAIL"
    assert "fail_stage" not in result.results
    assert "total_w" not in result.results
    assert not _named(events, "power.passed")
    assert not Path(backend._report_path()).exists()
    assert Path(backend._activity_census_path()).exists()
    assert Path(backend._activity_annotation_path()).exists()
    assert _row(result)["activity_clock_rate"] == result.results["activity_clock_rate"]
    return [
        (fields["direction"], fields["action"])
        for level, fields in _named(events, "power.trace_clock_rate_mismatch")
        if level == (logging.ERROR if fields["action"] == "fail" else logging.WARNING)
    ]


def test_a_faster_clock_fails_the_run_by_default(tmp_path, monkeypatch):
    """Faster in the SAIF: the watts understate the workload. The audit reports that
    explain the failure stay; the watts and model do not.
    """
    backend, result, events = _run_clock(tmp_path, monkeypatch, tc=40)
    assert _assert_clock_rate_failed(backend, result, events) == [("above", "fail")]
    assert result.results["desc"] == (
        "the SAIF's clock rate exceeds the SDC rate report_power used by more than "
        "10% on 3 SAIF-annotated clock pin(s), so the watts understate the workload "
        "(clk: SAIF 4e+08/s, used 2e+08/s); activity.clock-rate-check: fail-above"
    )
    assert result.results["activity_clock_rate"]["mismatched_above"] == 3


def test_a_faster_clock_passes_with_a_warning_under_warn(tmp_path, monkeypatch):
    _b, result, events = _run_clock(
        tmp_path, monkeypatch, tc=40, clock_rate_check="warn"
    )
    assert isinstance(result, PowerPassResults)
    assert "switch faster in the SAIF" in result.results["desc"]
    [(_level, fields)] = _named(events, "power.trace_clock_rate_mismatch")
    assert (fields["direction"], fields["action"]) == ("above", "warn")


def test_a_stopped_clock_fails_the_run_under_fail(tmp_path, monkeypatch):
    backend, result, events = _run_clock(
        tmp_path, monkeypatch, tc=0, clock_rate_check="fail"
    )
    assert _assert_clock_rate_failed(backend, result, events) == [("below", "fail")]
    assert result.results["desc"] == (
        "the SAIF's clock rate is below the SDC rate report_power used by more than "
        "10% on 3 SAIF-annotated clock pin(s), so the watts overstate the workload "
        "(clk: SAIF 0/s, used 2e+08/s); activity.clock-rate-check: fail"
    )


def test_both_directions_fail_on_the_faster_pins_and_warn_on_the_slower(
    tmp_path, monkeypatch
):
    """By default one run can fail on one pin and warn on another: one event each."""
    backend, result, events = _run_clock(
        tmp_path, monkeypatch, trace=_clock_trace(clk=20, uf=60, um=0)
    )
    assert _assert_clock_rate_failed(backend, result, events) == [
        ("above", "fail"),
        ("below", "warn"),
    ]
    clock_rate = result.results["activity_clock_rate"]
    assert (clock_rate["mismatched_above"], clock_rate["mismatched_below"]) == (1, 1)
    assert result.results["desc"] == (
        "the SAIF's clock rate exceeds the SDC rate report_power used by more than "
        "10% on 1 SAIF-annotated clock pin(s), so the watts understate the workload "
        "(clk: SAIF up to 6e+08/s, used 2e+08/s); activity.clock-rate-check: fail-above"
    )
    above, below = (f for _l, f in _named(events, "power.trace_clock_rate_mismatch"))
    assert [e["pin"] for e in above["groups"][0]["examples"]] == ["uf/CK"]
    assert [e["pin"] for e in below["groups"][0]["examples"]] == ["um/CK"]


@pytest.mark.parametrize(
    "kwargs",
    [
        pytest.param({"clock_rate_check": "off"}, id="off"),
        pytest.param({"saif": False, "vcd": True}, id="vcd"),
    ],
)
def test_no_clock_rate_check_without_a_saif_or_with_it_off(
    tmp_path, monkeypatch, kwargs
):
    """A faster clock that would fail a SAIF run: a VCD run under the default, or a run
    with the check off, passes unchecked as before the check existed.
    """
    _b, result, events = _run_clock(tmp_path, monkeypatch, tc=40, **kwargs)
    assert isinstance(result, PowerPassResults)
    # The rest of the audit ran.
    assert "activity_origins" in result.results
    assert "activity_clock_rate" not in result.results
    assert result.results["desc"] == "Power analysis passed"
    assert not _named(events, "power.trace_clock_rate_mismatch")


def test_a_running_clock_is_compared_and_passes_quietly(tmp_path, monkeypatch):
    _b, result, events = _run(
        tmp_path, monkeypatch, annotation=_ANNOTATED_RPT, census=_CLOCKED_CENSUS
    )
    clock_rate = result.results["activity_clock_rate"]
    assert (clock_rate["compared"], clock_rate["mismatched"]) == (3, 0)
    assert result.results["desc"] == "Power analysis passed"
    assert not _named(events, "power.trace_clock_rate_mismatch")
    assert not _named(events, "power.trace_clock_rate_unchecked")


@pytest.mark.parametrize("check", ["fail-above", "fail"])
def test_clock_pins_the_saif_cannot_name_warn_as_unchecked(
    tmp_path, monkeypatch, check
):
    """A pin rb cannot compare is an inability to check, not a finding: a failing mode
    passes when nothing it could compare disagrees, and warns about what it could not.
    """
    import logging

    trace = "\n".join(ln for ln in _SAIF.splitlines() if "INSTANCE um" not in ln)
    assert trace.count("INSTANCE") == _SAIF.count("INSTANCE") - 1
    _b, result, events = _run(
        tmp_path,
        monkeypatch,
        annotation=_ANNOTATED_RPT,
        census=_CLOCKED_CENSUS,
        trace=trace,
        clock_rate_check=check,
    )
    assert isinstance(result, PowerPassResults)
    clock_rate = result.results["activity_clock_rate"]
    assert (clock_rate["compared"], clock_rate["unmatched"]) == (2, 1)
    [(level, fields)] = _named(events, "power.trace_clock_rate_unchecked")
    assert level == logging.WARNING
    assert fields["examples"] == ["um/CK"]


# --- real OpenROAD ----------------------------------------------------------------------

# A buffer, a flop with an `ff` group, and a macro with a clock-to-output arc and a `memory`
# group but no `ff`: the macro's output and the pins downstream of it are what OpenSTA's
# activity search never reaches.
_LIB = dedent("""\
    library (rb_activity_test) {
      delay_model : table_lookup ;
      time_unit : "1ns" ; voltage_unit : "1V" ; current_unit : "1mA" ;
      pulling_resistance_unit : "1kohm" ; capacitive_load_unit (1, pf) ;
      leakage_power_unit : "1nW" ; nom_voltage : 1.0 ;
      nom_process : 1 ; nom_temperature : 25 ;
      operating_conditions (tt) { process : 1 ; temperature : 25 ; voltage : 1 ; }
      default_operating_conditions : tt ;
      cell (BUF) {
        area : 1 ;
        pin (A) { direction : input ; capacitance : 0.01 ; }
        pin (Y) { direction : output ; function : "A" ;
          timing () { related_pin : "A" ; timing_sense : positive_unate ;
            cell_rise (scalar) { values ("0.1") ; } cell_fall (scalar) { values ("0.1") ; }
            rise_transition (scalar) { values ("0.1") ; }
            fall_transition (scalar) { values ("0.1") ; } } }
      }
      cell (DFF) {
        area : 2 ;
        ff (IQ, IQN) { clocked_on : "CK" ; next_state : "D" ; }
        pin (D) { direction : input ; capacitance : 0.01 ;
          timing () { related_pin : "CK" ; timing_type : setup_rising ;
            rise_constraint (scalar) { values ("0.05") ; }
            fall_constraint (scalar) { values ("0.05") ; } } }
        pin (CK) { direction : input ; capacitance : 0.01 ; clock : true ; }
        pin (Q) { direction : output ; function : "IQ" ;
          timing () { related_pin : "CK" ; timing_type : rising_edge ;
            cell_rise (scalar) { values ("0.1") ; } cell_fall (scalar) { values ("0.1") ; }
            rise_transition (scalar) { values ("0.1") ; }
            fall_transition (scalar) { values ("0.1") ; } } }
      }
      cell (MEM) {
        area : 10 ;
        memory () { type : ram ; address_width : 1 ; word_width : 1 ; }
        pin (CK) { direction : input ; capacitance : 0.01 ; clock : true ; }
        pin (D) { direction : input ; capacitance : 0.01 ;
          timing () { related_pin : "CK" ; timing_type : setup_rising ;
            rise_constraint (scalar) { values ("0.05") ; }
            fall_constraint (scalar) { values ("0.05") ; } } }
        pin (Q) { direction : output ;
          timing () { related_pin : "CK" ; timing_type : rising_edge ;
            cell_rise (scalar) { values ("0.1") ; } cell_fall (scalar) { values ("0.1") ; }
            rise_transition (scalar) { values ("0.1") ; }
            fall_transition (scalar) { values ("0.1") ; } } }
      }
    }
    """)

_LEF_PIN = "PIN {n} DIRECTION {d} ; PORT LAYER M1 ; RECT {x} 0 {x2} 0.1 ; END END {n}\n"


def _lef_macro(name, cls, pins):
    body = "".join(
        _LEF_PIN.format(n=n, d=d, x=i * 0.2, x2=i * 0.2 + 0.1)
        for i, (n, d) in enumerate(pins)
    )
    return (
        f"MACRO {name} CLASS {cls} ; SIZE 1 BY 1 ; SYMMETRY X Y ;\n{body}END {name}\n"
    )


_LEF = (
    "VERSION 5.8 ;\nUNITS DATABASE MICRONS 1000 ; END UNITS\n"
    "LAYER M1 TYPE ROUTING ; DIRECTION HORIZONTAL ; PITCH 0.2 ; WIDTH 0.1 ; END M1\n"
    + _lef_macro("BUF", "CORE", [("A", "INPUT"), ("Y", "OUTPUT")])
    + _lef_macro("DFF", "CORE", [("D", "INPUT"), ("CK", "INPUT"), ("Q", "OUTPUT")])
    + _lef_macro("MEM", "BLOCK", [("D", "INPUT"), ("CK", "INPUT"), ("Q", "OUTPUT")])
    + "END LIBRARY\n"
)

_NETLIST = dedent("""\
    module top (input clk, input d, output q, output m);
      wire n1, n2, n3;
      BUF ub (.A(d), .Y(n1));
      DFF uf (.CK(clk), .D(n1), .Q(n2));
      MEM um (.CK(clk), .D(n2), .Q(n3));
      BUF uo (.A(n3), .Y(m));
      BUF uq (.A(n2), .Y(q));
    endmodule
    """)

_R = "(T0 50) (T1 50) (TX 0)"
# Every one of the 16 pins annotated: four ports and twelve cell pins.
_SAIF = dedent(f"""\
    (SAIFILE (SAIFVERSION "2.0") (DIRECTION "backward") (DESIGN "top") (DIVIDER /)
    (TIMESCALE 1 ns) (DURATION 100)
    (INSTANCE top
     (NET (clk {_R} (TC 20)) (d {_R} (TC 4)) (q {_R} (TC 2)) (m {_R} (TC 6)))
     (INSTANCE ub (NET (A {_R} (TC 4)) (Y {_R} (TC 4))))
     (INSTANCE uf (NET (CK {_R} (TC 20)) (D {_R} (TC 4)) (Q {_R} (TC 2))))
     (INSTANCE um (NET (CK {_R} (TC 20)) (D {_R} (TC 2)) (Q {_R} (TC 6))))
     (INSTANCE uo (NET (A {_R} (TC 6)) (Y {_R} (TC 6))))
     (INSTANCE uq (NET (A {_R} (TC 2)) (Y {_R} (TC 2))))
    ))
    """)


_SDC = (
    "create_clock -name clk -period 10 [get_ports clk]\n"
    "set_input_delay 0 -clock clk [get_ports d]\n"
    "set_load 1 [all_outputs]\n"
)


def _real_run(
    tmp_path, *, saif=_SAIF, sdc=_SDC, corners=None, netlist_text=_NETLIST, **kwargs
):
    """Run the backend on real OpenROAD over the three-cell library above.

    ``corners`` maps corner -> Liberty text, primary first, for a multi-corner platform.
    ``kwargs`` go to `_backend`.
    """
    (tmp_path / "cells.lib").write_text(_LIB)
    (tmp_path / "cells.lef").write_text(_LEF)
    backend = _backend(tmp_path, **kwargs)
    Path(backend.power_cfg.activity.saif).write_text(saif)
    netlist = tmp_path / "top.v"
    netlist.write_text(netlist_text)
    sdc_path = tmp_path / "top.sdc"
    sdc_path.write_text(sdc)
    backend._resolve_inputs = lambda: {
        "netlist": str(netlist),
        "odb": None,
        "sdc": str(sdc_path),
        "top": "top",
    }
    corner_paths = None
    if corners:
        corner_paths = {}
        for name, text in corners.items():
            path = tmp_path / f"cells_{name}.lib"
            path.write_text(text)
            corner_paths[name] = str(path)
    backend._resolve_platform = lambda: _FakePlatform(
        liberty=str(tmp_path / "cells.lib"),
        pdk=_FakePdk(str(tmp_path / "cells.lef")),
        corners=corner_paths,
    )
    return backend, backend.run()


_EXPECTED_ORIGINS = {"clock": 3, "saif": 9, "unknown": 4}
_EXPECTED_UNUSED = {
    "count": 4,
    "annotated": 16,
    "by_origin": {"unknown": 4},
    "examples": ["m", "um/Q", "uo/A", "uo/Y"],
}
_EXPECTED_CLOCK = {"count": 3, "examples": ["clk", "uf/CK", "um/CK"]}


@pytest.mark.skipif(OPENROAD is None, reason="openroad not installed")
def test_real_openroad_reports_the_macro_outputs_the_saif_did_not_drive(tmp_path):
    """The SAIF annotates all 16 pins, and `report_power` uses 9 of them: the three clock
    pins take the SDC clock, the macro output and the three pins downstream keep activity 0.
    """
    _backend_, result = _real_run(tmp_path)

    assert isinstance(result, PowerPassResults), result.results
    assert result.results["activity_annotation"] == {"saif": 16, "unannotated": 0}
    assert result.results["activity_origins"] == _EXPECTED_ORIGINS
    assert result.results["activity_unused"] == _EXPECTED_UNUSED
    assert result.results["activity_annotated_clock"] == _EXPECTED_CLOCK


@pytest.mark.skipif(OPENROAD is None, reason="openroad not installed")
def test_real_openroad_does_not_count_an_sdc_annotation_as_the_traces(tmp_path):
    """The SAIF leaves out the macro output and the SDC sets its activity instead. With
    nothing unannotated the script would list the (empty) unannotated pins, whose complement
    includes the SDC's pin; it lists the annotated pins by source instead, so only the
    SAIF's own unused pins are reported.
    """
    saif = _SAIF.replace(" (Q {_R} (TC 6))".format(_R=_R), "")
    assert saif != _SAIF
    sdc = _SDC + "set_power_activity -pins [get_pins um/Q] -activity 0.1 -duty 0.5\n"
    backend, result = _real_run(tmp_path, saif=saif, sdc=sdc)

    assert isinstance(result, PowerPassResults), result.results
    assert result.results["activity_annotation"] == {
        "saif": 15,
        "input": 1,
        "unannotated": 0,
    }
    assert "Annotated pins:" in Path(backend._activity_annotation_path()).read_text()
    assert result.results["activity_unused"] == {
        "count": 3,
        "annotated": 15,
        "by_origin": {"unknown": 3},
        "examples": ["m", "uo/A", "uo/Y"],
    }


@pytest.mark.skipif(OPENROAD is None, reason="openroad not installed")
def test_real_openroad_audits_the_worst_corner_of_a_multi_corner_run(tmp_path):
    """The second corner's higher supply makes it the worst; the census selects it as the
    command corner and finds the same activities, since the corners share one SDC mode.
    """
    hot = _LIB.replace("nom_voltage : 1.0", "nom_voltage : 1.5").replace(
        "voltage : 1 ;", "voltage : 1.5 ;"
    )
    assert hot != _LIB
    backend, result = _real_run(tmp_path, corners={"cool": _LIB, "hot": hot})

    assert isinstance(result, PowerPassResults), result.results
    assert result.results["worst_corner"] == "hot"
    script = Path(backend._script_path()).read_text()
    assert "sta::set_cmd_scene $rb_scene" in script
    assert script.index("rb_power_corner") < script.index("set_cmd_scene")
    assert result.results["activity_origins"] == _EXPECTED_ORIGINS
    assert result.results["activity_unused"] == _EXPECTED_UNUSED
    assert result.results["activity_annotated_clock"] == _EXPECTED_CLOCK


# The rtl-buddy/rtl_buddy#1048 reproducer: a clock buffer whose input is the clock port and
# whose output is a divide-by-one generated clock, beside a data buffer, every pin annotated.
_CLOCK_NETLIST = dedent("""\
    module top (input clk, input d, output clkout, output q);
      BUF uclk (.A(clk), .Y(clkout));
      BUF udata (.A(d), .Y(q));
    endmodule
    """)
_CLOCK_SDC = (
    "create_clock -name clk -period 10 [get_ports clk]\n"
    "create_generated_clock -name out -master_clock clk -source [get_ports clk] "
    "-divide_by 1 [get_ports clkout]\n"
    "set_load 1 [get_ports {clkout q}]\n"
    "set_input_transition .2 [all_inputs]\n"
    "set_propagated_clock [all_clocks]\n"
)


def _clock_saif(tc):
    """The clock net and both clock-buffer pins toggle ``tc`` times in 100 ns; data is idle."""
    clk = _rec("{}", tc, 50 if tc else 0)
    idle = _rec("{}", 0, 0)
    return _saif_text(
        f"(INSTANCE top (NET {clk.format('clk')} {idle.format('d')} "
        f"{clk.format('clkout')} {idle.format('q')})\n"
        f" (INSTANCE uclk (NET {clk.format('A')} {clk.format('Y')}))\n"
        f" (INSTANCE udata (NET {idle.format('A')} {idle.format('Y')})))\n"
    )


@pytest.mark.skipif(OPENROAD is None, reason="openroad not installed")
@pytest.mark.parametrize(
    "tc, check, verdict, direction",
    [
        pytest.param(0, None, "PASS", "below", id="stopped"),
        pytest.param(0, "fail", "FAIL", "below", id="stopped-fail"),
        pytest.param(20, None, "PASS", None, id="running"),
        pytest.param(10, None, "PASS", "below", id="half-rate"),
        pytest.param(40, None, "FAIL", "above", id="faster"),
        pytest.param(40, "warn", "PASS", "above", id="faster-warn"),
    ],
)
def test_real_openroad_costs_an_annotated_clock_at_the_sdc_rate(
    tmp_path, tc, check, verdict, direction
):
    """OpenSTA reports every pin annotated and still costs the clock network at the SDC's
    2e8 transitions a second; the audit compares the four clock pins with the SAIF. By
    default a faster SAIF clock fails and a slower or stopped one warns.
    """
    backend, result = _real_run(
        tmp_path,
        saif=_clock_saif(tc),
        sdc=_CLOCK_SDC,
        netlist_text=_CLOCK_NETLIST,
        **({"clock_rate_check": check} if check else {}),
    )
    assert result.results["result"] == verdict, result.results
    assert result.results["activity_annotation"] == {"saif": 8, "unannotated": 0}
    assert result.results["activity_annotated_clock"]["count"] == 4
    clock_rate = result.results["activity_clock_rate"]
    [group] = clock_rate["groups"]
    assert group["clocks"] == ["clk", "out"]
    assert group["used_density"] == pytest.approx(2e8)
    assert (clock_rate["compared"], clock_rate["unmatched"]) == (4, 0)
    if direction is None:
        assert clock_rate["mismatched"] == 0
        assert result.results["desc"] == "Power analysis passed"
    else:
        assert clock_rate[f"mismatched_{direction}"] == clock_rate["mismatched"] == 4
        assert group["trace_density_min"] == group["trace_density_max"] == tc * 1e7
        assert [e["pin"] for e in group["examples"]] == [
            "clk",
            "clkout",
            "uclk/A",
            "uclk/Y",
        ]
    if verdict == "PASS":
        # 0.5 * 1 pF * 1 V^2 * 2e8 whatever the trace says.
        assert result.results["switching_w"] == pytest.approx(1e-4, rel=1e-3)
    else:
        assert ("exceeds" if direction == "above" else "is below") in result.results[
            "desc"
        ]
