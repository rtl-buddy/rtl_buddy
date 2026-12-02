"""The floorplan configurations, platforms and rendered `pnr.tcl` the `rb pnr` floorplan tests share."""

from pathlib import Path
from unittest.mock import MagicMock

from rtl_buddy.config.pdk import PdkConfig, PdkConfigFile, PdkPinLayersFile
from rtl_buddy.config.pnr import (
    PnrConfig,
    PnrConfigFile,
    PnrFloorplan,
    PnrFloorplanFile,
)
from rtl_buddy.config.pnr_platform import PnrPlatformConfig, PnrPlatformConfigFile


def _sized(floorplan: dict) -> dict:
    """`floorplan` with a utilization when it sets no size."""
    if floorplan.keys() & {"utilization", "die_area", "core_area"}:
        return floorplan
    return {"utilization": 0.55, **floorplan}


def _load(tmp_path, hooks=None, **floorplan) -> PnrConfig:
    return PnrConfigFile(
        name="fp",
        desc="fp",
        synth="demo",
        synth_path="synth.yaml",
        platform="p",
        floorplan=PnrFloorplanFile(**_sized(floorplan)),
        hooks=hooks,
    ).initialise(str(tmp_path))


def _render(tmp_path, floorplan: PnrFloorplan | None = None, **overrides) -> str:
    from rtl_buddy.tools.pnr_openroad import OpenRoadPnr

    pdk = PdkConfig(
        PdkConfigFile(
            pin_layers=PdkPinLayersFile(horizontal="metal3", vertical="metal2"),
            name="nangate45",
            site="FreePDK45_38x28_10R_NP_162NW_34O",
            corners={"typ": "pdk/lib/typ.lib"},
            tech_lef="pdk/lef/tech.lef",
            macro_lef="pdk/lef/cells.lef",
            tie_hi="LOGIC1_X1/Z",
            tie_lo="LOGIC0_X1/Z",
            fill_cells=["FILLCELL_X1"],
        ),
        str(tmp_path / "root_config.yaml"),
    )
    platform = PnrPlatformConfig(
        PnrPlatformConfigFile(name="nangate45_typ", pdk="nangate45"), lambda _: pdk
    )
    pnr_cfg = PnrConfig(
        name="demo_pnr",
        desc="demo",
        tool="openroad",
        synth_name="demo_synth",
        synth_suite_path=str(tmp_path / "synth.yaml"),
        constraints=str(tmp_path / "constraints.sdc"),
        platform="nangate45_typ",
        floorplan=floorplan
        or PnrFloorplan(utilization=0.55, aspect=1.0, core_margin=2.0),
        _reglvl=1000,
        tool_overrides=None,
        **overrides,
    )
    synth = MagicMock()
    synth.get_top.return_value = "demo_top"
    pnr_cfg.resolve_synth_cfg = MagicMock(return_value=synth)
    backend = OpenRoadPnr(
        name="demo/openroad",
        pnr_cfg=pnr_cfg,
        suite_dir=str(tmp_path),
        root_cfg=MagicMock(),
    )
    return Path(backend._write_script(platform, pnr_cfg.get_floorplan())).read_text()


def _floorplan(**fields) -> PnrFloorplan:
    return PnrFloorplan(utilization=0.55, aspect=1.0, core_margin=2.0, **fields)


def _platform(tmp_path):
    pdk = PdkConfig(
        PdkConfigFile(
            pin_layers=PdkPinLayersFile(horizontal="metal3", vertical="metal2"),
            name="p",
            site="core",
            corners={"typ": "pdk/typ.lib"},
            tech_lef="pdk/tech.lef",
            macro_lef="pdk/cells.lef",
        ),
        str(tmp_path / "root_config.yaml"),
    )
    return PnrPlatformConfig(
        PnrPlatformConfigFile(name="p", pdk="p", cts_buffer="B"), lambda _n: pdk
    )
