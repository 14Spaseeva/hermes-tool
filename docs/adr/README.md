# Architecture decision records

New record: copy `template.md` to `NNNN-short-name.md` using the next number, then add a row here.
Superseded records stay in this folder with the status `superseded by NNNN`.

| # | Decision | Status |
|---|----------|--------|

Open questions from the brief that are likely ADRs (decide when the code reaches them, not before):
- "Most recent" tag: highest reachable semver, or nearest in the history
- Do untracked files count as "uncommitted changes" for `release`?
- Does a breaking `feat` appear under *Features* as well as *Breaking changes*?
- Does `release` do nothing or fail when the next version is `none`?
- The next version after a prerelease (`2.0.0-rc.10` + `fix`): `2.0.0` or `2.0.1`?
