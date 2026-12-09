"""Read `.hermes/pipeline.toml` (ADRs 0009 and 0010): strict, so a typo fails loudly.

Pure: text in, a `PipelineConfig` out, no files and no commands. Every key is in
docs/examples/pipeline.toml and the "Config keys" section of proposal 0001.
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field

from hermes.pipeline.model import ConfigError, Stage

SCHEMA = 1
DEFAULT_SHELL = "bash"
DEFAULT_TIMEOUT = 600.0  # seconds

# The default steps (ADR 0009) and the stage each lives in. Only check-identity can be off.
DEFAULT_STEPS = {
    "check-shallow": Stage.PREFLIGHT,
    "check-tree": Stage.PREFLIGHT,
    "check-identity": Stage.PREFLIGHT,
    "plan": Stage.PLAN,
    "tag": Stage.TAG,
}
SWITCHABLE = frozenset({"check-identity"})

_TOP_KEYS = {"schema", "defaults", "step"}
_DEFAULTS_KEYS = {"shell", "timeout"}
_STEP_KEYS = {
    "name", "stage", "run", "uses", "with", "before", "after", "when", "preview",
    "irreversible", "always", "enabled", "timeout",
}
_OVERRIDE_KEYS = {"name", "stage", "enabled"}
# `{name}` or `{steps.<step>.<key>}`: no spaces, and not `${...}`, so shell groups
# (`{ echo; exit 1; }`) and shell variables pass through untouched.
PLACEHOLDER = re.compile(r"(?<!\$)\{([A-Za-z_][\w-]*(?:\.[\w-]+)*)\}")
_VALUES = {"component", "version", "tag", "head"}


@dataclass(frozen=True)
class StepSpec:
    name: str
    stage: Stage
    run: str | None = None  # a shell command, or
    uses: str | None = None  # a built-in `hermes/<name>` or a package step `<owner>/<name>`
    settings: dict = field(default_factory=dict)  # `with`: strings, numbers, true/false
    preview: str | None = None
    before: str | None = None
    after: str | None = None
    when: tuple[str, ...] = ()  # components; empty means every component
    irreversible: bool = False
    always: bool = False
    timeout: float = DEFAULT_TIMEOUT


@dataclass(frozen=True)
class Override:
    """Settings for a default step: only `enabled`, and only check-identity can be off.

    Default steps run inside hermes, so they take no `timeout`.
    """

    enabled: bool = True


@dataclass
class PipelineConfig:
    shell: str = DEFAULT_SHELL
    steps: list[StepSpec] = field(default_factory=list)
    overrides: dict[str, Override] = field(default_factory=dict)


def load_config(text: str) -> PipelineConfig:
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise ConfigError(f"not valid TOML: {error}") from None
    _known(data, _TOP_KEYS, "the top level")
    if data.get("schema") != SCHEMA:
        raise ConfigError(f"`schema = {SCHEMA}` is required (found {data.get('schema')!r})")

    defaults = _table(data.get("defaults", {}), "[defaults]")
    _known(defaults, _DEFAULTS_KEYS, "[defaults]")
    config = PipelineConfig(shell=_text(defaults, "shell", "[defaults]") or DEFAULT_SHELL)
    default_timeout = parse_timeout(defaults["timeout"]) if "timeout" in defaults else DEFAULT_TIMEOUT

    raw_steps = data.get("step", [])
    if not isinstance(raw_steps, list):
        raise ConfigError("`step` must be a list of [[step]] tables")
    seen: set[str] = set()
    for index, raw in enumerate(raw_steps, start=1):
        raw = _table(raw, f"step {index}")
        name = _text(raw, "name", f"step {index}")
        if not name:
            raise ConfigError(f"step {index}: `name` is required")
        where = f"step {name!r}"
        if name in seen:
            raise ConfigError(f"{where}: step names must be unique")
        seen.add(name)
        if name in DEFAULT_STEPS:
            config.overrides[name] = _override(raw, name, where)
            continue
        spec = _step(raw, name, where, default_timeout)
        if raw.get("enabled", True):
            config.steps.append(spec)

    names = {s.name for s in config.steps} | set(DEFAULT_STEPS)
    for spec in config.steps:
        for anchor in (spec.before, spec.after):
            if anchor is not None and anchor not in names:
                raise ConfigError(f"step {spec.name!r}: no step named {anchor!r}")
        texts = [spec.run, spec.preview] + [v for v in spec.settings.values() if isinstance(v, str)]
        for text in texts:
            if text is not None:
                _check_placeholders(text, spec, names)
    return config


def _step(raw: dict, name: str, where: str, default_timeout: float) -> StepSpec:
    _known(raw, _STEP_KEYS, where)
    uses = _text(raw, "uses", where)
    settings: dict = {}
    if uses is not None:
        if "run" in raw:
            raise ConfigError(f"{where}: give `run` or `uses`, not both")
        if "preview" in raw:
            raise ConfigError(f"{where}: `preview` only goes with `run`; a `uses` step previews itself")
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", uses):
            raise ConfigError(f"{where}: `uses` names a step as <owner>/<name>, such as hermes/push-tag")
        settings = _settings(raw.get("with", {}), where)
        run = None
    else:
        if "with" in raw:
            raise ConfigError(f"{where}: `with` only goes with `uses`")
        run = _text(raw, "run", where)
        if not run:
            raise ConfigError(f"{where}: `run` is required (a shell command)")
    stage = _stage(raw, where)
    if stage is None:
        raise ConfigError(f"{where}: `stage` is required")
    if raw.get("before") and raw.get("after"):
        raise ConfigError(f"{where}: give `before` or `after`, not both")
    return StepSpec(
        name=name,
        stage=stage,
        run=run,
        uses=uses,
        settings=settings,
        preview=_text(raw, "preview", where),
        before=_text(raw, "before", where),
        after=_text(raw, "after", where),
        when=_when(raw.get("when"), where),
        irreversible=_flag(raw, "irreversible", where),
        always=_flag(raw, "always", where),
        timeout=parse_timeout(raw["timeout"]) if "timeout" in raw else default_timeout,
    )


def _override(raw: dict, name: str, where: str) -> Override:
    extra = set(raw) - _OVERRIDE_KEYS
    if extra:
        raise ConfigError(
            f"{where} is a default step: only `enabled` can be set "
            f"(found {', '.join(sorted(extra))})"
        )
    stage = _stage(raw, where)
    if stage is not None and stage is not DEFAULT_STEPS[name]:
        raise ConfigError(f"{where} is a default step in stage {DEFAULT_STEPS[name].value}; it can't move")
    enabled = _flag(raw, "enabled", where, default=True)
    if not enabled and name not in SWITCHABLE:
        raise ConfigError(f"{where} can't be switched off: the release rules depend on it")
    return Override(enabled)


def _check_placeholders(command: str, spec: StepSpec, names: set[str]) -> None:
    for found in PLACEHOLDER.findall(command):
        if found in _VALUES:
            continue
        if found == "failed_step":
            if spec.stage is not Stage.ON_FAILURE:
                raise ConfigError(f"step {spec.name!r}: {{failed_step}} only works in on-failure steps")
            continue
        parts = found.split(".")
        if len(parts) == 3 and parts[0] == "steps" and parts[2]:
            if parts[1] not in names:
                raise ConfigError(f"step {spec.name!r}: {{{found}}} names no step {parts[1]!r}")
            continue
        raise ConfigError(
            f"step {spec.name!r}: unknown placeholder {{{found}}} (known: {{component}}, {{version}}, "
            "{tag}, {head}, {steps.<step>.<key>}, {failed_step})"
        )


def _settings(value: object, where: str) -> dict:
    if not isinstance(value, dict):
        raise ConfigError(f"{where}: `with` must be a table, such as {{ remote = \"origin\" }}")
    for key, item in value.items():
        if not isinstance(item, (str, bool, int, float)):
            raise ConfigError(f"{where}: `with.{key}` must be a string, a number or true/false")
    return dict(value)


def parse_timeout(value: object) -> float:
    """`30s`, `10m`, `1h` or a number of seconds; more than zero."""
    match = re.fullmatch(r"(\d+)([smh]?)", str(value).strip())
    seconds = int(match[1]) * {"": 1, "s": 1, "m": 60, "h": 3600}[match[2]] if match else 0
    if seconds <= 0:
        raise ConfigError(f"timeout {value!r}: use a number with s, m or h, such as \"10m\"")
    return float(seconds)


def _known(table: dict, allowed: set[str], where: str) -> None:
    unknown = sorted(set(table) - allowed)
    if unknown:
        raise ConfigError(f"{where}: unknown key {', '.join(repr(k) for k in unknown)}")


def _table(value: object, where: str) -> dict:
    if not isinstance(value, dict):
        raise ConfigError(f"{where} must be a table")
    return value


def _text(raw: dict, key: str, where: str) -> str | None:
    value = raw.get(key)
    if value is not None and not isinstance(value, str):
        raise ConfigError(f"{where}: `{key}` must be a string")
    return value


def _flag(raw: dict, key: str, where: str, default: bool = False) -> bool:
    value = raw.get(key, default)
    if not isinstance(value, bool):
        raise ConfigError(f"{where}: `{key}` must be true or false")
    return value


def _stage(raw: dict, where: str) -> Stage | None:
    if "stage" not in raw:
        return None
    try:
        return Stage(raw["stage"])
    except ValueError:
        known = ", ".join(s.value for s in Stage)
        raise ConfigError(f"{where}: unknown stage {raw['stage']!r} (stages: {known})") from None


def _when(value: object, where: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, dict) or set(value) != {"component"}:
        raise ConfigError(f"{where}: `when` supports only `component = [...]` for now")
    components = value["component"]
    if isinstance(components, str):
        components = [components]
    if not isinstance(components, list) or not all(isinstance(c, str) for c in components):
        raise ConfigError(f"{where}: `when.component` must be a list of component names")
    return tuple(components)
