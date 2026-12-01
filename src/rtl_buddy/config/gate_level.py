"""A model's `netlist:` block: simulate a synthesis or P&R run's netlist with its PDK's cell models.

The block names one run (`synth:` or `pnr:`) and the `synth.yaml` or `pnr.yaml` that defines it (`config:`). The filelist then holds, in order: the PDK's `sim-models.defines` (and `power-defines` for a netlist with supply pins), its `sim-models.files`, the netlist, and the model's own `filelist:`.
"""

import os
from dataclasses import dataclass

from serde import field, serde

from ..errors import FatalRtlBuddyError


@serde
class ModelNetlistFile:
    synth: str | None = None
    pnr: str | None = None
    # The synth.yaml or pnr.yaml that defines the run, relative to models.yaml.
    config: str | None = None
    # P&R only: `<top>.routed.pwr.v`, with supply pins, instead of `<top>.routed.v`.
    power_pins: bool = field(rename="power-pins", default=False)


@dataclass(frozen=True)
class NetlistSource:
    """The resolved netlist of a gate-level model and the PDK models it compiles with."""

    netlist: str
    run: str
    kind: str
    config: str
    files: tuple[str, ...]
    defines: tuple[tuple[str, str | None], ...]


def validate_model_netlist(block, model: str, path: str) -> None:
    where = f"{path}: model {model!r} netlist"
    if not isinstance(block, ModelNetlistFile):
        raise FatalRtlBuddyError(f"{where} must be a block of synth or pnr and config")
    if bool(block.synth) == bool(block.pnr):
        raise FatalRtlBuddyError(
            f"{where} names one run: synth (a synth.yaml entry) or pnr (a "
            "pnr.yaml entry)"
        )
    if not block.config:
        raise FatalRtlBuddyError(
            f"{where}: config names the {'synth' if block.synth else 'pnr'}.yaml "
            "that defines the run"
        )
    if not isinstance(block.power_pins, bool):
        raise FatalRtlBuddyError(f"{where}.power-pins must be true or false")
    if block.power_pins and block.synth:
        raise FatalRtlBuddyError(
            f"{where}.power-pins selects a P&R run's powered netlist; a synthesis "
            "netlist has no supply pins"
        )


_ROOT_CFGS: dict[str, object] = {}


def _root_cfg(start_dir: str):
    from .root import RootConfig, _discover_root_cfg

    path = _discover_root_cfg(start_dir=start_dir)
    key = os.path.abspath(path) if path else start_dir
    cached = _ROOT_CFGS.get(key)
    if cached is None:
        cached = RootConfig(name="gate-level", start_dir=start_dir)
        _ROOT_CFGS[key] = cached
    return cached


def resolve_netlist(
    block: ModelNetlistFile, model: str, models_yaml: str
) -> NetlistSource:
    """Resolve a model's `netlist:` block to the run's netlist file and its PDK's simulation models.

    Raises `FatalRtlBuddyError` when the run, its PDK's `sim-models:` or the netlist file is missing; the last names the command that writes it.
    """
    from .pnr import PnrSuiteConfig
    from .synth import SynthSuiteConfig

    base = os.path.dirname(os.path.abspath(models_yaml))
    config = os.path.normpath(os.path.join(base, block.config))
    where = f"model {model!r} netlist"
    root_cfg = _root_cfg(base)
    if block.pnr:
        run = PnrSuiteConfig(config).get_runs(block.pnr)[0]
        top = run.resolve_synth_cfg().get_top()
        pdk = root_cfg.get_pnr_platform_cfg(run.get_platform()).get_pdk()
        suffix = ".routed.pwr.v" if block.power_pins else ".routed.v"
        netlist = os.path.join(
            os.path.dirname(config), "artefacts", block.pnr, top + suffix
        )
        build = f"rb pnr {block.pnr} -c {config}"
        name, kind = block.pnr, "pnr"
    else:
        run = SynthSuiteConfig(config).get_syntheses(block.synth)[0]
        platform = run.get_platform()
        if not platform:
            raise FatalRtlBuddyError(
                f"{where}: synth run '{block.synth}' names no platform, so no PDK "
                "gives its cell models"
            )
        pdk_name = root_cfg.get_synth_platform_cfg(platform).get_pdk_name()
        pdk = root_cfg.get_pdk_cfg(pdk_name)
        netlist = os.path.join(
            os.path.dirname(config), "artefacts", block.synth, "synth_netlist.v"
        )
        build = f"rb synth {block.synth} -c {config}"
        name, kind = block.synth, "synth"
    models = pdk.get_sim_models()
    if models is None:
        raise FatalRtlBuddyError(
            f"{where}: PDK '{pdk.get_name()}' has no sim-models block naming the "
            "cell models to simulate its netlist with"
        )
    if not os.path.isfile(netlist):
        raise FatalRtlBuddyError(
            f"{where}: {kind} run '{name}' has no netlist at {netlist}; run "
            f"`{build}` first"
        )
    defines = models.defines + (models.power_defines if block.power_pins else ())
    return NetlistSource(
        netlist=netlist,
        run=name,
        kind=kind,
        config=config,
        files=models.files,
        defines=defines,
    )
