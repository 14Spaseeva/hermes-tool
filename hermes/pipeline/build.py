"""The steps of one release: the default steps plus the repository's `.hermes/pipeline.toml`."""

from __future__ import annotations

from importlib.metadata import entry_points
from pathlib import Path

from hermes import app
from hermes.pipeline.builtins import built_in
from hermes.pipeline.commands import CommandStep
from hermes.pipeline.config import StepSpec, load_config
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
        if spec.uses is not None:
            steps.append(_uses(spec, git))
            continue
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


ENTRY_POINTS = "hermes.steps"


def _uses(spec: StepSpec, git: app.GitPort) -> BaseStep:
    try:
        if spec.uses.startswith("hermes/"):
            return built_in(spec, git, git.top)
        return _package_step(spec)
    except ConfigError as error:
        raise ConfigError(f"{CONFIG.as_posix()}: {error}") from None


def _package_step(spec: StepSpec) -> BaseStep:
    """A step from an installed package: entry point `<owner>/<name>` in group `hermes.steps`,
    a callable that takes the StepSpec (name, stage, settings, ...) and returns a BaseStep."""
    found = [ep for ep in entry_points(group=ENTRY_POINTS) if ep.name == spec.uses]
    if not found:
        raise ConfigError(f"step {spec.name!r}: no installed package provides {spec.uses!r} "
                          f"(entry point group {ENTRY_POINTS!r}); install it, or set enabled = false")
    try:
        step = found[0].load()(spec)
    except Exception as error:  # someone else's code: say whose
        raise ConfigError(f"step {spec.name!r}: {spec.uses} ({found[0].value}) failed to load: {error}") from None
    if not isinstance(step, BaseStep) or step.name != spec.name:
        raise ConfigError(f"step {spec.name!r}: {spec.uses} must return a BaseStep named {spec.name!r}")
    if spec.when:  # `when` is hermes's, so the package doesn't have to implement it
        own = step.applies
        step.applies = lambda ctx: ctx.component in spec.when and own(ctx)
    return step
