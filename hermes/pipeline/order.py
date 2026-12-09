"""Put steps in run order: by stage, then as listed, then `before`/`after` (ADR 0009)."""

from __future__ import annotations

from collections.abc import Sequence

from hermes.pipeline.model import MAIN_STAGES, BaseStep, ConfigError, Stage

_ALL_STAGES = (*MAIN_STAGES, Stage.ON_FAILURE, Stage.FINALLY)


def order_steps(steps: Sequence[BaseStep]) -> list[BaseStep]:
    names = [step.name for step in steps]
    duplicates = sorted({name for name in names if names.count(name) > 1})
    if duplicates:
        raise ConfigError(f"step names must be unique: {', '.join(duplicates)}")
    by_name = {step.name: step for step in steps}
    for step in steps:
        if step.before and step.after:
            raise ConfigError(f"step {step.name}: give `before` or `after`, not both")
        anchor = step.before or step.after
        if anchor is None:
            continue
        if anchor not in by_name:
            raise ConfigError(f"step {step.name}: no step named {anchor!r}")
        if by_name[anchor].stage is not step.stage:
            raise ConfigError(
                f"step {step.name}: {anchor!r} is in stage {by_name[anchor].stage.value}, "
                f"not {step.stage.value}"
            )

    ordered: list[BaseStep] = []
    for stage in _ALL_STAGES:
        ordered.extend(_order_stage([s for s in steps if s.stage is stage]))
    return ordered


def _order_stage(steps: list[BaseStep]) -> list[BaseStep]:
    placed = [s for s in steps if not (s.before or s.after)]
    pending = [s for s in steps if s.before or s.after]
    # Steps anchored to the same step keep their listed order: each goes after the ones
    # already placed there. An anchor that is itself anchored is placed in a later round.
    while pending:
        progress = False
        for step in list(pending):
            anchor = step.before or step.after
            index = next((i for i, s in enumerate(placed) if s.name == anchor), None)
            if index is None:
                continue
            if step.after:
                index += 1
                while index < len(placed) and placed[index].after == anchor:
                    index += 1
            # `before`: right in front of the anchor, so after earlier steps placed before it.
            placed.insert(index, step)
            pending.remove(step)
            progress = True
        if not progress:
            cycle = ", ".join(s.name for s in pending)
            raise ConfigError(f"`before`/`after` form a cycle: {cycle}")
    return placed
