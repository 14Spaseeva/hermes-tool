"""Conventional Commit parsing. Pure: no I/O."""

from __future__ import annotations

import re
from dataclasses import dataclass

from hermes.core.semver import Bump

# type(scope)!: description. Scope may not be empty or contain parentheses or whitespace;
# exactly one ": " separates the header from a non-empty description.
_HEADER = re.compile(
    r"(?P<type>[A-Za-z]+)(?:\((?P<scope>[^()\s]+)\))?(?P<bang>!)?: (?P<description>\S.*)"
)
# Footer tokens are case-sensitive in the spec, and both spellings mean the same.
_BREAKING_FOOTER = re.compile(r"^BREAKING[ -]CHANGE: ", re.MULTILINE)

_BUMP_BY_TYPE = {"feat": Bump.MINOR, "fix": Bump.PATCH}


@dataclass(frozen=True)
class RawCommit:
    """A commit as the git layer hands it over."""

    short_hash: str
    message: str

    @property
    def subject(self) -> str:
        return self.message.replace("\r\n", "\n").split("\n", 1)[0].strip()


@dataclass(frozen=True)
class ConventionalCommit:
    short_hash: str
    type: str
    scope: str | None
    description: str
    breaking: bool

    @property
    def bump(self) -> Bump:
        if self.breaking:
            return Bump.MAJOR
        return _BUMP_BY_TYPE.get(self.type, Bump.NONE)


def parse_commit(raw: RawCommit) -> ConventionalCommit | None:
    """The parsed commit, or None if the message is not a Conventional Commit."""
    message = raw.message.replace("\r\n", "\n")
    header, _, body = message.partition("\n")
    match = _HEADER.fullmatch(header.rstrip())
    if match is None:
        return None
    return ConventionalCommit(
        short_hash=raw.short_hash,
        type=match["type"].lower(),
        scope=match["scope"],
        description=match["description"].strip(),
        breaking=bool(match["bang"]) or bool(_BREAKING_FOOTER.search(body)),
    )
