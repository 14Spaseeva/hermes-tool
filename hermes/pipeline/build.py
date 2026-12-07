"""The steps of one release: the default steps plus the repository's `.hermes/pipeline.toml`."""

from __future__ import annotations

from pathlib import Path

from hermes import app
from hermes.pipeline.commands import CommandStep
from hermes.pipeline.config import load_config
from hermes.pipeline.defaults import default_steps
from hermes.pipeline.model import BaseStep, ConfigError

CONFIG = Path(".hermes") / "pipeline.toml"

# Re-exported so the `ui` layer, which uses `pipeline` only, can tell it apart.
UnknownComponent = app.UnknownComponent


def pipeline_steps(git: app.GitPort, component: str) -> list[BaseStep]:
    """Raises UnknownComponent, and ConfigError (prefixed with the config's path) for a config
    that can't be used."""
    app.require_component(git, component)
    steps = default_steps(git, component)
    path = git.top / CONFIG
    if not path.is_file():
        return steps  # no config: exactly today's `release` (ADR 0009)
    try:
        config = load_config(path.read_text(encoding="utf-8"))
    except ConfigError as error:
        raise ConfigError(f"{CONFIG.as_posix()}: {error}") from None
    except (OSError, UnicodeDecodeError) as error:
        raise ConfigError(f"{CONFIG.as_posix()}: can't read it: {error}") from None
    steps = [s for s in steps if config.overrides.get(s.name) is None or config.overrides[s.name].enabled]
    for spec in config.steps:
        steps.append(
            CommandStep(
                name=spec.name,
                stage=spec.stage,
                before=spec.before,
                after=spec.after,
                irreversible=spec.irreversible,
                always=spec.always,
                command=spec.run,
                preview_command=spec.preview,
                when=spec.when,
                shell=config.shell,
                timeout=spec.timeout,
                top=git.top,
                git=git,
            )
        )
    return steps
