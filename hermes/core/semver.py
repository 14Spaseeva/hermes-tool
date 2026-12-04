"""Semantic versions: strict parsing, precedence and bumping. Pure: no I/O."""

from __future__ import annotations

import enum
import functools
import re
from dataclasses import dataclass

# semver.org's grammar without build metadata: release tags are `<component>/vX.Y.Z[-pre]`
# (spec rule 2), so a "+build" suffix is treated as not-a-release-tag rather than guessed at.
_NUM = r"0|[1-9]\d*"
_PRE_ID = r"(?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*)"
_SEMVER = re.compile(
    rf"(?P<major>{_NUM})\.(?P<minor>{_NUM})\.(?P<patch>{_NUM})"
    rf"(?:-(?P<pre>{_PRE_ID}(?:\.{_PRE_ID})*))?",
    re.ASCII,  # \d would otherwise accept non-ASCII digits such as "١"
)


class Bump(enum.IntEnum):
    """Ordered so that max() gives the biggest bump (spec rule 7)."""

    NONE = 0
    PATCH = 1
    MINOR = 2
    MAJOR = 3


@functools.total_ordering
@dataclass(frozen=True)
class SemVer:
    major: int
    minor: int
    patch: int
    prerelease: tuple[int | str, ...] = ()

    @classmethod
    def parse(cls, text: str) -> SemVer | None:
        match = _SEMVER.fullmatch(text)
        if match is None:
            return None
        pre = match["pre"]
        identifiers = tuple(int(p) if p.isdigit() else p for p in pre.split(".")) if pre else ()
        return cls(int(match["major"]), int(match["minor"]), int(match["patch"]), identifiers)

    def __str__(self) -> str:
        core = f"{self.major}.{self.minor}.{self.patch}"
        if not self.prerelease:
            return core
        return core + "-" + ".".join(str(p) for p in self.prerelease)

    def _key(self):
        # A release sorts above its prereleases. Within a prerelease, numeric identifiers sort
        # numerically and below alphanumeric ones; a shorter list sorts first when it's a prefix
        # (tuple comparison does exactly that).
        pre = tuple((0, p, "") if isinstance(p, int) else (1, 0, p) for p in self.prerelease)
        return (self.major, self.minor, self.patch, not self.prerelease, pre)

    def __lt__(self, other: SemVer) -> bool:
        if not isinstance(other, SemVer):
            return NotImplemented
        return self._key() < other._key()

    def bump(self, level: Bump) -> SemVer:
        if level is Bump.NONE:
            raise ValueError("Bump.NONE means no release; there is no next version")
        if self.prerelease and self._prerelease_target_covers(level):
            # ADR 0006: the prerelease was already heading for this release; finalise it.
            return SemVer(self.major, self.minor, self.patch)
        if level is Bump.MAJOR:
            return SemVer(self.major + 1, 0, 0)
        if level is Bump.MINOR:
            return SemVer(self.major, self.minor + 1, 0)
        return SemVer(self.major, self.minor, self.patch + 1)

    def _prerelease_target_covers(self, level: Bump) -> bool:
        if (self.major, self.minor, self.patch) == (0, 0, 0):
            # 0.0.0 is "never released" (spec rule 4); finalising to it would release nothing.
            return False
        if level is Bump.MAJOR:
            return self.minor == 0 and self.patch == 0
        if level is Bump.MINOR:
            return self.patch == 0
        return True
