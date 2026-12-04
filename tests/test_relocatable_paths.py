"""Tests for a builder's `relocatable-paths`.

A Verilator compile then names project files through a link to the project root in its
compile work dir, so the C++ it generates, which carries those names, is the same in
every checkout. They cover the link, the portable filelist, the rewritten compile line,
the dependency stamp, the compile key and the cover-point file names.
"""

import os

import pytest

from rtl_buddy.errors import FilelistError
from rtl_buddy.tools import vlog_sim as vlog_sim_module
from rtl_buddy.tools.artifact_paths import (
    PROJECT_LINK_NAME,
    delinked_path,
    link_relative_path,
)
from rtl_buddy.tools.vlog_cov import VlogCov


class _Builder:
    def __init__(self, *, family, exe, compile_opts, relocatable):
        self.family = family
        self.exe = exe
        self.compile_opts = list(compile_opts)
        self.relocatable = relocatable

    def get_simulator_family(self):
        return self.family

    def get_exe(self):
        return self.exe

    def get_compile_time_opts(self, _mode):
        return list(self.compile_opts)

    def get_run_time_opts(self, _mode, seed=None):
        return []

    def get_name(self):
        return self.family

    def get_seed(self):
        return 0

    def get_simv(self):
        return "simv"

    def get_relocatable_paths(self):
        return self.relocatable


class _Root:
    def __init__(self, builder, project_root):
        self._builder = builder
        self._project_root = str(project_root)

    def get_rtl_builder_cfg(self):
        return self._builder

    def resolve_rtl_builder_cfg(self, _test_builder_name=None):
        return self._builder

    def get_use_lcov(self, _family):
        return False

    def get_project_rootdir(self):
        return self._project_root


class _Model:
    def __init__(self, model_path, filelist):
        self.model_path = str(model_path)
        self.filelist = list(filelist)

    def get_filelist(self):
        return list(self.filelist)

    def get_model_path(self):
        return self.model_path


class _Tb:
    toplevel = None

    def get_filelist(self):
        return []


class _TestCfg:
    def __init__(self, model):
        self.name = "t"
        self.assertions = False
        self.model = model
        self.tb = _Tb()
        self.pd = None
        self.uvm = None

    def get_name(self):
        return self.name

    def get_builder_name(self):
        return None

    def get_model(self):
        return self.model

    def get_testbench(self):
        return self.tb

    def get_plusargs(self):
        return None

    def get_plusdefines(self):
        return {}

    def get_timeout(self):
        return 60, False

    def get_preproc_path(self):
        return None


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "proj"
    (root / "src").mkdir(parents=True)
    (root / "inc").mkdir()
    (root / "src" / "top.sv").write_text("module top; endmodule\n")
    (root / "hb.f").write_text("src/top.sv\n")
    (root / "waive.vlt").write_text("`verilator_config\n")
    outside = tmp_path / "ip"
    outside.mkdir()
    (outside / "ip.sv").write_text("module ip; endmodule\n")
    return root.resolve(), outside.resolve()


def _make_sim(project, *, relocatable=True, family="verilator", exe="verilator"):
    root, outside = project
    builder = _Builder(
        family=family,
        exe=exe,
        compile_opts=[
            "-F",
            f"{root}/hb.f",
            f"+incdir+{root}/inc",
            f"{root}/waive.vlt",
            "-v",
            f"{outside}/ip.sv",
            "-CFLAGS",
            f"-I{root}/inc",
        ],
        relocatable=relocatable,
    )
    model = _Model(root / "models.yaml", ["src/top.sv", "+incdir+inc"])
    return vlog_sim_module.VlogSim(
        name="rtl_buddy/vlog_sim",
        root_cfg=_Root(builder, root),
        test_cfg=_TestCfg(model),
        rtl_builder_mode="sim",
        sim_mode={"sim_to_stdout": True},
        suite_dir=str(root),
    )


def _link(plan):
    return os.path.join(plan.compile_work_dir, PROJECT_LINK_NAME)


def _portable(plan):
    return os.path.join(plan.compile_work_dir, vlog_sim_module.PORTABLE_FILELIST_NAME)


def test_the_compile_line_names_project_files_through_the_link(project):
    root, outside = project
    sim = _make_sim(project)
    plan = sim._build_compile_plan()

    argv = sim._compile_argv(plan, quiet=True)

    assert os.readlink(_link(plan)) == str(root)
    assert argv[argv.index("-F") + 1] == f"{PROJECT_LINK_NAME}/hb.f"
    assert f"+incdir+{PROJECT_LINK_NAME}/inc" in argv
    assert f"{PROJECT_LINK_NAME}/waive.vlt" in argv
    assert argv[argv.index("-f") + 1] == _portable(plan)
    # Outside the project, output options and C++ flags stay as written.
    assert argv[argv.index("-v") + 1] == f"{outside}/ip.sv"
    assert argv[argv.index("--Mdir") + 1] == plan.build_dir
    assert argv[argv.index("-CFLAGS") + 1] == f"-I{root}/inc"


def test_the_portable_filelist_names_entries_through_the_link(project):
    root, _outside = project
    sim = _make_sim(project)
    plan = sim._build_compile_plan()

    with open(plan.filelist_path) as fp:
        absolute = fp.read().splitlines()
    with open(_portable(plan)) as fp:
        portable = fp.read().splitlines()

    assert f"{root}/src/top.sv" in absolute
    assert f"+incdir+{root}/inc" in absolute
    assert f"{PROJECT_LINK_NAME}/src/top.sv" in portable
    assert f"+incdir+{PROJECT_LINK_NAME}/inc" in portable
    assert len(portable) == len(absolute)
    # Each portable entry names the same file through the link.
    cwd = plan.compile_work_dir
    entry = f"{PROJECT_LINK_NAME}/src/top.sv"
    assert os.path.samefile(os.path.join(cwd, entry), root / "src" / "top.sv")


def test_without_the_option_the_compile_line_is_unchanged(project):
    root, _outside = project
    sim = _make_sim(project, relocatable=False)
    plan = sim._build_compile_plan()

    argv = sim._compile_argv(plan, quiet=True)

    assert not plan.relocatable
    assert not os.path.lexists(_link(plan))
    assert not os.path.exists(_portable(plan))
    assert argv[argv.index("-F") + 1] == f"{root}/hb.f"
    assert argv[argv.index("-f") + 1] == plan.filelist_path


def test_another_family_ignores_the_option(project):
    sim = _make_sim(project, family="icarus", exe="iverilog")
    plan = sim._build_compile_plan()

    assert not plan.relocatable
    assert not os.path.lexists(_link(plan))


def test_a_link_to_another_root_is_replaced(project, tmp_path):
    root, _outside = project
    sim = _make_sim(project)
    plan = sim._build_compile_plan()
    os.remove(_link(plan))
    os.symlink(tmp_path, _link(plan))

    sim._build_compile_plan()

    assert os.readlink(_link(plan)) == str(root)


def test_a_file_at_the_link_name_fails_the_compile(project):
    sim = _make_sim(project)
    plan = sim._build_compile_plan()
    os.remove(_link(plan))
    with open(_link(plan), "w") as fp:
        fp.write("not a link\n")

    with pytest.raises(FilelistError, match="not a link to the project root"):
        sim._build_compile_plan()


def test_dependencies_read_through_the_link_are_stamped_as_project_paths(project):
    root, _outside = project
    sim = _make_sim(project)
    plan = sim._build_compile_plan()
    build_dir = os.path.join(plan.compile_work_dir, plan.build_dir)
    os.makedirs(build_dir)
    with open(os.path.join(build_dir, "Vtop__ver.d"), "w") as fp:
        fp.write(
            f"Vtop.cpp : {PROJECT_LINK_NAME}/src/top.sv {PROJECT_LINK_NAME}/inc "
            f"{_portable(plan)} {plan.filelist_path}\n"
        )

    deps = sim._collect_build_deps(plan.build_dir, plan.compile_work_dir)

    assert [entry[0] for entry in deps] == [f"{root}/inc", f"{root}/src/top.sv"]


def test_the_option_leaves_the_compile_key_unchanged(project):
    keys = []
    for relocatable in (False, True):
        sim = _make_sim(project, relocatable=relocatable)
        sim.share_build = True
        plan = sim._build_compile_plan()
        keys.append(vlog_sim_module.VlogSim._compile_config_key(plan.fingerprint))
    assert keys[0] == keys[1]


def test_link_relative_path_matches_any_root_spelling(tmp_path):
    real = tmp_path / "real"
    (real / "src").mkdir(parents=True)
    alias = tmp_path / "alias"
    alias.symlink_to(real)

    assert link_relative_path(f"{alias}/src/a.sv", [str(real)]) == (
        f"{PROJECT_LINK_NAME}/src/a.sv"
    )
    assert link_relative_path(str(real), [str(real)]) == PROJECT_LINK_NAME
    assert link_relative_path(f"{tmp_path}/other.sv", [str(real)]) is None
    assert link_relative_path("src/a.sv", [str(real)]) is None


def test_delinked_path_replaces_only_a_leading_link(tmp_path):
    root = str(tmp_path)
    assert delinked_path(f"{PROJECT_LINK_NAME}/a/../b.sv", root) == f"{root}/b.sv"
    assert delinked_path(PROJECT_LINK_NAME, root) == root
    assert delinked_path(f"{PROJECT_LINK_NAME}x/b.sv", root) == (
        f"{PROJECT_LINK_NAME}x/b.sv"
    )
    assert delinked_path("../../b.sv", root) == "../../b.sv"


def test_cover_points_name_the_project_file(tmp_path):
    keys = [
        ("f", f"{PROJECT_LINK_NAME}/tb/tb_top.sv"),
        ("l", "89"),
        ("n", "17"),
        ("t", "user"),
        ("page", "v_user/tb_top"),
        ("o", "WRITE"),
        ("h", "tb_top.WRITE"),
    ]
    blob = "".join(f"\x01{k}\x02{v}" for k, v in keys)
    raw = tmp_path / "coverage.dat"
    raw.write_text(f"# SystemC::Coverage-3\nC '{blob}' 3\n", encoding="utf-8")
    cov = VlogCov(simulator_name="verilator", use_lcov=True)
    cov.root_cfg = _Root(None, tmp_path)

    records = cov.parse_user_cover_records(str(raw))

    assert [r["file"] for r in records] == [f"{tmp_path.resolve()}/tb/tb_top.sv"]
