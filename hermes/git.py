"""The git adapter: runs the git CLI and turns its machine-readable output into core values.

Every command follows "Git pitfalls" in AGENTS.md; the item numbers are referenced inline.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from hermes.core.commits import RawCommit
from hermes.core.versioning import TagRef

# User config can add signatures or colour to output we parse, and change its encoding.
_SAFE_CONFIG = (
    "-c", "log.showSignature=false",
    "-c", "color.ui=false",
    "-c", "i18n.logOutputEncoding=UTF-8",
)
_RECORD = "\x1e"
_FIELD = "\x1f"


class GitError(Exception):
    """A git command failed."""


class NotARepository(GitError):
    pass


def _run(cwd: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(cwd), *_SAFE_CONFIG, *args],
        capture_output=True,
    )
    if result.returncode != 0:
        message = result.stderr.decode("utf-8", errors="replace").strip()
        raise GitError(f"git {args[0]} failed: {message}")
    # Pitfall 6: decode ourselves rather than trusting the locale.
    return result.stdout.decode("utf-8", errors="replace")


class SubprocessGit:
    """GitPort implementation. All commands run from the repository top (pitfall 4)."""

    def __init__(self, top: Path):
        self.top = top

    @classmethod
    def discover(cls, cwd: Path) -> SubprocessGit:
        try:
            top = _run(cwd, "rev-parse", "--show-toplevel").strip()
        except GitError:
            raise NotARepository(f"not a git repository: {cwd}") from None
        return cls(Path(top))

    def _git(self, *args: str) -> str:
        return _run(self.top, *args)

    def components(self) -> list[str]:
        # Pitfall 7: HEAD's tree, not the folder on disk.
        out = self._git("ls-tree", "-d", "-z", "--name-only", "HEAD", "components/")
        return [path.split("/", 1)[1] for path in out.split("\0") if path]

    def annotated_tags(self, component: str) -> list[TagRef]:
        # Pitfalls 1 and 2: annotated only, reachable from HEAD only. The ref pattern matches
        # refs/tags/<component>/... but not <component>-other/...; names are parsed in core.
        out = self._git(
            "for-each-ref",
            "--merged=HEAD",
            "--format=%(objecttype)%00%(refname:strip=2)%00%(*objectname)",
            f"refs/tags/{component}",
        )
        tags = []
        for line in out.splitlines():
            object_type, name, commit = line.split("\0")
            if object_type == "tag":
                tags.append(TagRef(name, commit))
        return tags

    def commits_since(self, component: str, since_commit: str | None) -> list[RawCommit]:
        """Commits touching the component after `since_commit`, newest first."""
        revision = f"{since_commit}..HEAD" if since_commit else "HEAD"
        out = self._git(
            "log",
            # Pitfall 5: keep side-branch commits; merge commits only add noise.
            "--full-history",
            "--no-merges",
            f"--format=%h{_FIELD}%B{_RECORD}",
            revision,
            "--",
            # Pitfall 4: the trailing slash keeps core-utils out of core.
            f"components/{component}/",
        )
        commits = []
        for record in out.split(_RECORD):
            record = record.lstrip("\n")
            if record:
                short_hash, message = record.split(_FIELD, 1)
                commits.append(RawCommit(short_hash, message.strip()))
        return commits
