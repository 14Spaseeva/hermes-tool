# Next roadmap

Work left after the 90-minute time box (stopped 2026-12-04 20:48 CET). The first item was
asked for after `v0.1.0` shipped; the rest were already listed under "Status and next steps"
in the README, or left open after a review.

## Todo

- [ ] **Publish hermes to GitHub Packages as a container image.** *Dev images are done* (S6b
  of proposal 0001): every green push to `main` or `rr/**` publishes
  `ghcr.io/14spaseeva/hermes-tool:<next minor>-dev.<build>` and `:dev`, smoke-tested in CI.
  Still to do: `:X.Y.Z` and `:latest` on a release tag, the README link test for the image.
  - **Why:** `v0.1.0` is published as a wheel on GitHub Releases, but the repo's *Packages*
    section is empty. GitHub Packages has no Python registry, so a container image on
    `ghcr.io` is the way to appear there.
  - **What:**
    - a `Dockerfile`: small Python base, plus `git`, plus the release wheel
    - entrypoint `hermes`, working directory `/repo`
  - **CI:** in the package job, on a `vX.Y.Z` tag, after `scripts/check-release-tag.sh`:
    - log in to `ghcr.io` with `GITHUB_TOKEN`
    - build and push `ghcr.io/14spaseeva/hermes-tool:X.Y.Z` and `:latest`
    - the job needs `packages: write`
  - **Usage:** `docker run --rm -v "$PWD:/repo" ghcr.io/14spaseeva/hermes-tool next-version core`
  - **Watch out for:**
    - git refuses a repository owned by another user ("dubious ownership"), so set
      `safe.directory` in the image
    - `release --apply` needs a committer identity inside the container: pass
      `GIT_COMMITTER_NAME` and `GIT_COMMITTER_EMAIL`
  - **Tests:** a CI step that runs the image on a `make-fixture.sh` repo and checks
    `next-version core` = `2.0.0`. Add the image to the README's Install section, and extend
    the README link test.
- [ ] **Don't let a missing runner block a release.**
  - **Problem:** twice so far (runs #3 and #6) the macOS job got no runner for 15 minutes and
    was cancelled. That skipped the package job, and `v0.1.0` needed a manual re-run.
  - **Options:**
    - `timeout-minutes` and a retry
    - make the release depend only on the Linux jobs
  - **Decision needed:** both change what has to pass before publishing, so this needs an ADR.
- [ ] **Clear error when tag signing fails.** With `tag.gpgSign=true` and no working gpg,
  `release --apply` still passes git's raw error through (S4 review).
- [ ] **Test the nested-tag fallback on an older git.** git 2.50 peels tags of tags fully, so
  the fallback in `hermes/git.py` never runs here or in CI (S2 review).
- [ ] **Linter in CI**, for example ruff. Record the new dev dependency in an ADR.
- [ ] **`release --push`:** push the new tag. Today `release` only creates it locally.
- [ ] **Create prereleases**, for example `release --pre rc`. Needs an ADR next to ADR 0006,
  which today only covers finalising a prerelease.
- [x] **`--json` output** for pipelines, on every command (S6).
- [x] **`hermes status`:** list every component with its current and next version
  (`--json` too). Slice S6 of [proposal 0001](docs/proposals/0001-release-ui.md).
