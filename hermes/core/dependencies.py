"""Component dependencies declared in `components/<c>/lib.toml` (ADR 0010). Pure: no I/O."""

from __future__ import annotations

import tomllib
from typing import Iterable

from hermes.core.semver import SemVer
from hermes.core.versioning import TagRef, releases


class ManifestError(ValueError):
    """The manifest can't be read as `[dependencies]` of `name = "X.Y.Z"`."""


def parse_manifest(text: str) -> dict[str, SemVer]:
    """Each dependency and the exact version it requires; no section means none."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise ManifestError(f"not valid TOML: {error}") from None
    table = data.get("dependencies", {})
    if not isinstance(table, dict):
        raise ManifestError("[dependencies] must be a table of name = \"X.Y.Z\"")
    required = {}
    for name, value in table.items():
        # An exact version, not a range: the check is "is this release tagged?" (ADR 0010).
        version = SemVer.parse(value) if isinstance(value, str) else None
        if version is None:
            raise ManifestError(f"dependency {name}: expected a version like \"2.0.0\", got {value!r}")
        required[name] = version
    return required


def is_released(component: str, version: SemVer, tags: Iterable[TagRef]) -> bool:
    """Whether `tags` (reachable from HEAD) include the release `<component>/v<version>`."""
    return any(found == version for found, _ in releases(component, tags))
