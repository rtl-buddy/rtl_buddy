"""`xfail_stage: compile` against a real Verilator: the #1066 negative control.

An elaboration-time `$fatal` guard rejects a bad parameter, and the test that sets it expects that compile failure by its message.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    shutil.which("verilator") is None, reason="verilator not installed"
)

_TB = """\
module leaf #(parameter byte VARIANT = "A") (input logic a, output logic z);
  if (VARIANT != "A") begin : gen_chk
    $fatal(1, "leaf: VARIANT %s is not listed", VARIANT);
  end
  assign z = a;
endmodule

module tb;
  logic z;
`ifdef BAD
  leaf #(.VARIANT("Z")) u (.a(1'b0), .z(z));
`endif
  initial begin $display("PASS"); $finish; end
endmodule
"""


def _project(root: Path, test_fields: str) -> Path:
    (root / ".git").mkdir(parents=True)
    (root / "root_config.yaml").write_text(
        "rtl-buddy-filetype: project_root_config\n"
        "cfg-platforms:\n"
        '  - os: "host"\n'
        '    unames: ["Darwin", "Linux"]\n'
        '    builder: "vrl"\n'
        '    verible: "stub-verible"\n'
        "cfg-rtl-builder:\n"
        '  - name: "vrl"\n'
        '    builder: "verilator"\n'
        '    builder-simv: "simv"\n'
        "    sim-rand-seed: 1\n"
        '    sim-rand-seed-prefix: "+verilator+seed+"\n'
        "    builder-opts:\n"
        "      debug:\n"
        '        compile-time: "--binary -o simv"\n'
        '        run-time: ""\n'
        "cfg-verible:\n"
        '  - name: "stub-verible"\n'
        '    path: "/usr/bin"\n'
        "    extra_args: {}\n"
        "cfg-rtl-reg:\n"
        '  reg-cfg-path: "regression.yaml"\n'
    )
    suite = root / "verif"
    suite.mkdir()
    (suite / "tb.sv").write_text(_TB)
    (suite / "models.yaml").write_text(
        "rtl-buddy-filetype: model_config\nmodels:\n  - name: m\n    filelist: []\n"
    )
    (suite / "tests.yaml").write_text(
        "rtl-buddy-filetype: test_config\n"
        "testbenches:\n"
        "  - name: tb\n    toplevel: tb\n    filelist: [tb.sv]\n"
        "tests:\n"
        "  - name: leaf_variant_neg\n"
        "    desc: the VARIANT guard rejects Z\n"
        "    model: m\n"
        "    model_path: models.yaml\n"
        "    testbench: tb\n"
        "    plusdefines: { BAD: null }\n"
        f"{test_fields}"
    )
    return suite


def _rb_test(suite: Path) -> tuple[subprocess.CompletedProcess, dict]:
    env = {
        name: value
        for name, value in os.environ.items()
        if name not in {"RTL_BUDDY_SHARED_BUILD_ROOT", "RTL_BUDDY_JOB_TAG"}
    }
    proc = subprocess.run(
        [sys.executable, "-m", "rtl_buddy", "--machine", "test"],
        cwd=suite,
        capture_output=True,
        text=True,
        env=env,
        timeout=300,
    )
    envelope = next(
        (
            json.loads(line)
            for line in reversed(proc.stdout.splitlines())
            if line.startswith('{"command"')
        ),
        None,
    )
    assert envelope is not None, proc.stdout + proc.stderr
    (row,) = envelope["payload"]["results"]
    return proc, row


@pytest.mark.parametrize(
    "xfail_match,expected,returncode",
    [("is not listed", "XFAIL", 0), ("some other guard", "FAIL", 1)],
    ids=["named-guard", "other-guard"],
)
def test_an_elaboration_fatal_is_graded_by_its_message(
    tmp_path, xfail_match, expected, returncode
):
    suite = _project(
        tmp_path / "proj",
        "    xfail_strict: true\n"
        "    xfail_stage: compile\n"
        f"    xfail_match: {xfail_match!r}\n",
    )
    proc, row = _rb_test(suite)

    assert proc.returncode == returncode, proc.stdout + proc.stderr
    assert row["result"] == expected, row
    recorded = json.loads(
        (suite / "artefacts" / "leaf_variant_neg" / "result.json").read_text()
    )["result"]["results"]
    first_error = recorded["first_error"]
    assert first_error.startswith("%Warning-USERFATAL: "), first_error
    assert first_error.endswith("leaf: VARIANT Z is not listed"), first_error
    assert first_error in row["desc"], row


def test_without_xfail_stage_the_compile_failure_still_fails_and_says_why(tmp_path):
    suite = _project(
        tmp_path / "proj",
        "    xfail_strict: true\n    xfail_match: 'is not listed'\n",
    )
    proc, row = _rb_test(suite)

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert row["result"] == "FAIL", row
    assert row["desc"].startswith(
        "xfail not applied (compile failure; set xfail_stage: compile to expect one): "
    ), row
