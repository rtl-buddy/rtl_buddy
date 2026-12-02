"""Configuration schema for hierarchy-render regressions.

Each ``hier.yaml`` lists views: a model plus the ``rb hier`` render options to apply to it.
``hier_regression.yaml`` lists the ``hier.yaml`` suites that ``rb hier-regression`` runs.
"""

import logging
import os
import pprint
from dataclasses import dataclass

from serde import field, serde
from typing import Literal

from .model import ModelConfig, ModelConfigLoader
from .yaml_loader import config_from_yaml
from ..errors import FatalRtlBuddyError
from ..logging_utils import log_event

logger = logging.getLogger(__name__)

#: Render formats and the extension of the file each view writes.
HIER_FORMAT_EXTENSIONS: dict[str, str] = {
    "tree": "txt",
    "dot": "dot",
    "mermaid": "mmd",
    "json": "json",
}


# ---- per-view config -------------------------------------------------------


@serde
class HierViewConfigFile:
    name: str
    desc: str
    model: str
    model_path: str = field(rename="model_path")
    format: str = "tree"
    frontend: str | None = None
    block_diagram: bool = False
    params: str | None = None
    prune_flags: bool = False
    clock_legend: bool = False
    # Input files, relative to the hier.yaml directory.
    cdc_annotations: str | None = None
    rdc_annotations: str | None = None
    clock_colors: str | None = None
    reglvl: int | None = None

    def initialise(self, config_dir: str) -> "HierViewConfig":
        if self.format not in HIER_FORMAT_EXTENSIONS:
            raise FatalRtlBuddyError(
                f"hier view {self.name!r}: format must be one of "
                f"{', '.join(HIER_FORMAT_EXTENSIONS)}, got {self.format!r}"
            )
        model = ModelConfigLoader(os.path.join(config_dir, self.model_path)).get_model(
            self.model
        )

        def _input(path: str | None) -> str | None:
            return os.path.normpath(os.path.join(config_dir, path)) if path else None

        return HierViewConfig(
            name=self.name,
            desc=self.desc,
            model=model,
            format=self.format,
            frontend=self.frontend,
            block_diagram=self.block_diagram,
            params=self.params,
            prune_flags=self.prune_flags,
            clock_legend=self.clock_legend,
            cdc_annotations=_input(self.cdc_annotations),
            rdc_annotations=_input(self.rdc_annotations),
            clock_colors=_input(self.clock_colors),
            _reglvl=self.reglvl,
        )


@dataclass
class HierViewConfig:
    name: str
    desc: str
    model: ModelConfig
    format: str = "tree"
    frontend: str | None = None
    block_diagram: bool = False
    params: str | None = None
    prune_flags: bool = False
    clock_legend: bool = False
    # Absolute paths, or None.
    cdc_annotations: str | None = None
    rdc_annotations: str | None = None
    clock_colors: str | None = None
    _reglvl: int | None = None

    def get_name(self) -> str:
        return self.name

    def get_desc(self) -> str:
        return self.desc

    def get_model(self) -> ModelConfig:
        return self.model

    def get_top(self) -> str:
        """The module this view is rooted at (see :meth:`ModelConfig.get_top`)."""
        return self.model.get_top()

    def get_output_filename(self) -> str:
        """The render's file name inside the view's artefact directory."""
        return f"hier.{HIER_FORMAT_EXTENSIONS[self.format]}"

    def get_reglvl(self) -> int:
        return self._reglvl if self._reglvl is not None else 0

    def __str__(self):
        return pprint.pformat(self)


# ---- suite (a single hier.yaml) --------------------------------------------


@serde
class HierSuiteConfigFile:
    filetype: Literal["hier_config"] = field(rename="rtl-buddy-filetype")
    views: list[HierViewConfigFile]


class HierSuiteConfig:
    def __init__(self, path: str):
        self.path = path
        self.views: dict[str, HierViewConfig] = {}
        try:
            with open(path, "r") as f:
                data = config_from_yaml(HierSuiteConfigFile, f.read(), path)
        except Exception as e:
            log_event(
                logger,
                logging.ERROR,
                "hier_suite_config.load_failed",
                path=path,
                error=e,
            )
            raise FatalRtlBuddyError(f'failed to load "{path}"') from e

        # The dict build below would silently drop the first of two same-named views.
        seen: set[str] = set()
        for view in data.views:
            if view.name in seen:
                log_event(
                    logger,
                    logging.ERROR,
                    "hier_suite_config.duplicate_view",
                    path=path,
                    name=view.name,
                )
                raise FatalRtlBuddyError(f"{path}: duplicate view name {view.name!r}")
            # The name is the artefact directory, so it must stay one path component.
            if (
                not view.name
                or view.name in (".", "..")
                or "/" in view.name
                or os.sep in view.name
            ):
                raise FatalRtlBuddyError(
                    f"{path}: view name {view.name!r} must be a single path component"
                )
            seen.add(view.name)

        config_dir = os.path.dirname(os.path.abspath(path))
        try:
            self.views = {v.name: v.initialise(config_dir) for v in data.views}
        except FatalRtlBuddyError:
            raise
        except Exception as e:
            log_event(
                logger,
                logging.ERROR,
                "hier_suite_config.views_malformed",
                path=path,
                error=e,
            )
            raise FatalRtlBuddyError(f"{path}: views section malformed") from e

    def get_views(self) -> list[HierViewConfig]:
        return list(self.views.values())

    def get_view_names(self) -> list[str]:
        return list(self.views.keys())

    def get_path(self) -> str:
        return self.path

    def __str__(self):
        return pprint.pformat(self)


# ---- regression (a list of hier.yaml suites) -------------------------------


@serde
class HierRegConfigFile:
    filetype: Literal["hier_reg_config"] = field(rename="rtl-buddy-filetype")
    hier_configs: list[str] = field(rename="hier-configs", default_factory=list)


class HierRegConfig:
    def __init__(self, name: str, path: str):
        self.name = name
        self.path = path
        self.suite_configs: list[HierSuiteConfig] = []
        try:
            with open(path, "r") as f:
                data = config_from_yaml(HierRegConfigFile, f.read(), path)
            self.suite_configs = [
                HierSuiteConfig(os.path.join(os.path.dirname(path), p))
                for p in data.hier_configs
            ]
        except FatalRtlBuddyError:
            raise
        except Exception as e:
            log_event(
                logger,
                logging.ERROR,
                "hier_reg_config.load_failed",
                name=name,
                path=path,
                error=e,
            )
            raise FatalRtlBuddyError(f'{name}: failed to load "{path}"') from e

    def get_name(self) -> str:
        return self.name

    def get_path(self) -> str:
        return self.path

    def get_suite_configs(self) -> list[HierSuiteConfig]:
        return self.suite_configs

    def __str__(self):
        return pprint.pformat(self)
