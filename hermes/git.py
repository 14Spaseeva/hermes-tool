"""The git adapter: runs the git CLI and turns its machine-readable output into core values.

Every command follows "Git pitfalls" in AGENTS.md; the item numbers are referenced inline.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from hermes.core.commits import RawCommit
from hermes.core.versioning import TagRef

# User config can add signatures or colour to output we parse, and change its encoding.
_SAFE_CONFIG = (
    "-c", "log.showSignature=false",
    # log.follow=true would turn on --follow for our single directory pathspec.
    "-c", "log.follow=false",
    "-c", "color.ui=false",
    "-c", "i18n.logOutputEncoding=UTF-8",
)
_RECORD = "\x1e"
_FIELD = "\x1f"


class GitError(Exception):
    """A git command failed."""


class NotARepository(GitError):
    """Usage error: there is no repository to work on."""


class EmptyRepository(GitError):
    """Usage error: the repository has no commits yet."""


class GitNotFound(GitError):
    """git itself is missing: a failure of the environment, not of the user's input."""


class MissingIdentity(GitError):
    """git can't tell who is tagging (pitfall 12)."""


class ShallowRepository(GitError):
    """Refused: shallow history would silently look like "never released" (pitfall 10)."""


def _run(cwd: Path, *args: str, stdin: str | None = None) -> str:
    try:
        result = subprocess.run(
            ["git", "-C", str(cwd), *_SAFE_CONFIG, *args],
            input=stdin.encode("utf-8") if stdin is not None else None,
            capture_output=True,
        )
    except FileNotFoundError:
        raise GitNotFound("git not found on PATH") from None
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
        except GitNotFound:
            raise
        except GitError as error:
            # Keep git's reason: "dubious ownership" needs a different fix than a wrong folder.
            raise NotARepository(f"not a git repository: {cwd} ({error})") from None
        repo = cls(Path(top))
        try:
            repo._git("rev-parse", "--verify", "--quiet", "HEAD^{commit}")
        except GitError:
            repo._raise_for_unresolvable_head()
        if repo._git("rev-parse", "--is-shallow-repository").strip() == "true":
            raise ShallowRepository(
                "shallow clone: versions would be wrong without the full history; "
                "run `git fetch --unshallow --tags` (in CI: fetch-depth: 0)"
            )
        return repo

    def _raise_for_unresolvable_head(self) -> None:
        """Tell "no commits yet" (a usage error) apart from a broken HEAD (a git failure)."""
        branch = self._git("symbolic-ref", "--quiet", "HEAD").strip()
        try:
            self._git("show-ref", "--verify", "--quiet", branch)
        except GitError:
            # HEAD names a branch that doesn't exist yet: a new repo or an orphan branch.
            raise EmptyRepository(f"no commits yet on {branch}: {self.top}") from None
        raise GitError(f"HEAD ({branch}) does not point at a commit; the repository may be damaged")

    def _git(self, *args: str, stdin: str | None = None) -> str:
        return _run(self.top, *args, stdin=stdin)

    def components(self) -> list[str]:
        # Pitfall 7: HEAD's tree, not the folder on disk.
        out = self._git("ls-tree", "-d", "-z", "--name-only", "HEAD", "components/")
        return [path.split("/", 1)[1] for path in out.split("\0") if path]

    def annotated_tags(self, component: str) -> list[TagRef]:
        """Annotated tags of the component reachable from HEAD (pitfalls 1 and 2)."""
        return self._annotated_tags(component, "--merged=HEAD")

    def annotated_tags_at_head(self, component: str) -> list[TagRef]:
        """Annotated tags of the component on HEAD itself (pitfall 9)."""
        return self._annotated_tags(component, "--points-at=HEAD")

    def _annotated_tags(self, component: str, selector: str) -> list[TagRef]:
        # The ref pattern matches refs/tags/<component>/... but not <component>-other/...
        # (pitfall 4); names are parsed strictly in core (pitfall 3).
        out = self._git(
            "for-each-ref",
            selector,
            "--format=%(objecttype)%00%(refname:strip=2)%00%(*objecttype)%00%(*objectname)",
            f"refs/tags/{component}",
        )
        tags = []
        # split("\n"), not splitlines(): ref names may contain U+2028 and friends.
        for line in out.split("\n"):
            if not line:
                continue
            object_type, name, target_type, target = line.split("\0")
            if object_type != "tag":
                continue
            if target_type != "commit":
                # A tag of a tag. git 2.50 peels %(*...) all the way to the commit; older
                # versions peel one level only, so resolve it. Callers need the commit.
                # A tag that ends at a tree or blob isn't a release: skip it (pitfall 3).
                try:
                    target = self._git("rev-parse", f"refs/tags/{name}^{{commit}}").strip()
                except GitError:
                    continue
            tags.append(TagRef(name, target))
        return tags

    def unreleased_commits(self, component: str, released: list[str]) -> list[RawCommit]:
        """Commits touching the component in HEAD but in none of `released`, newest first."""
        # `HEAD ^a ^b ...` on stdin: a repo with many releases would overflow the Windows
        # command line.
        revisions = "".join(["HEAD\n", *(f"^{commit}\n" for commit in released)])
        out = self._git(
            "log",
            # Pitfall 5: keep side-branch commits; merge commits only add noise.
            "--full-history",
            "--no-merges",
            f"--format=%h{_FIELD}%B{_RECORD}",
            "--stdin",
            "--",
            # Pitfall 4: git matches whole path components, so core-utils stays out.
            f"components/{component}/",
            stdin=revisions,
        )
        commits = []
        for record in out.split(_RECORD):
            record = record.lstrip("\n")
            if record:
                short_hash, message = record.split(_FIELD, 1)
                commits.append(RawCommit(short_hash, message.strip()))
        return commits

    def head(self) -> str:
        return self._git("rev-parse", "HEAD").strip()

    def short(self, commit: str) -> str:
        return self._git("rev-parse", "--short", commit).strip()

    def dirty_paths(self) -> list[str]:
        """Tracked files with staged or unstaged changes (ADR 0003, pitfall 8)."""
        out = self._git("status", "--porcelain=v1", "-z", "--untracked-files=no")
        entries = out.split("\0")
        paths = []
        i = 0
        while i < len(entries):
            entry = entries[i]
            i += 1
            if not entry:
                continue
            # "XY path"; a rename or copy, in either column, is followed by an extra entry
            # with the old path (Y is R for intent-to-add files, `git add -N`).
            paths.append(entry[3:])
            if entry[0] in "RC" or entry[1] in "RC":
                i += 1
        return paths

    def tag_commit(self, name: str) -> str | None:
        """What an existing tag of any kind points at (its commit when there is one), or None."""
        ref = f"refs/tags/{name}"
        try:
            self._git("show-ref", "--verify", "--quiet", ref)
        except GitError:
            return None
        try:
            return self._git("rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}").strip()
        except GitError:
            return self._git("rev-parse", ref).strip()

    def check_identity(self) -> None:
        """Fail early, in our words, if `git tag` won't know who is tagging (pitfall 12)."""
        try:
            self._git("var", "GIT_COMMITTER_IDENT")
        except GitError:
            raise MissingIdentity(
                "git has no committer identity to sign the tag with; set it with "
                "`git config user.name \"Your Name\"` and `git config user.email you@example.com`"
            ) from None

    def git_dir(self) -> Path:
        """The repository's own git dir, shared by all its worktrees (run records live there)."""
        found = Path(self._git("rev-parse", "--git-common-dir").strip())
        return found if found.is_absolute() else self.top / found

    def bash(self) -> str:
        """The bash for command steps. On Windows, the one that comes with Git: a bare "bash"
        would start WSL's bash.exe in System32 (searched before PATH), which can't read C:/
        paths. Git for Windows keeps it above `git --exec-path` (<git>/bin/bash.exe)."""
        if os.name != "nt":
            return "bash"
        exec_path = Path(_run(self.top, "--exec-path").strip())
        for root in exec_path.parents:
            candidate = root / "bin" / "bash.exe"
            if candidate.is_file():
                return str(candidate)
        return shutil.which("bash") or "bash"

    def delete_tag(self, name: str) -> None:
        # Fully qualified, so a branch with the same name can never be hit.
        self._git("update-ref", "-d", f"refs/tags/{name}")

    def has_identity(self) -> bool:
        try:
            self.check_identity()
        except MissingIdentity:
            return False
        return True

    def create_tag(self, name: str, message: str, commit: str) -> None:
        # verbatim: the default "strip" cleanup deletes lines starting with '#', which are
        # exactly the changelog's Markdown headings. The message goes on stdin, not argv:
        # Windows limits a command line to about 32K characters.
        # `commit` is the hash that was checked, not "HEAD", which could have moved since.
        self._git("tag", "--annotate", "--cleanup=verbatim", "--file=-", name, commit, stdin=message)

    # For the optional built-in steps (S10): commit a file, undo that commit, push.

    def commit_paths(self, paths: list[str], message: str) -> str:
        """Commit exactly `paths` (new or changed) with `message`; returns the new HEAD."""
        self._git("add", "--", *paths)
        # The message on stdin, kept verbatim like the tag's (Markdown headings start with '#').
        self._git("commit", "--quiet", "--cleanup=verbatim", "--file=-", "--", *paths, stdin=message)
        return self.head()

    def reset_keep(self, commit: str) -> None:
        """Move HEAD (and the branch) back to `commit`; refuses rather than lose local changes."""
        self._git("reset", "--quiet", "--keep", commit)

    def parent(self, commit: str) -> str:
        return self._git("rev-parse", f"{commit}^").strip()

    def remote_url(self, remote: str) -> str | None:
        try:
            return self._git("remote", "get-url", remote).strip()
        except GitError:
            return None

    def current_branch(self) -> str | None:
        """The branch HEAD is on, or None when detached (normal in CI; pitfall 11)."""
        try:
            return self._git("symbolic-ref", "--quiet", "--short", "HEAD").strip() or None
        except GitError:
            return None

    def push(self, remote: str, refspecs: list[str]) -> None:
        # --atomic: the tag and the branch arrive together or not at all.
        self._git("push", "--quiet", "--atomic", remote, *refspecs)
