# How I used AI

## Tools

| Tool | Used for |
|---|---|
| **Claude Code** (VS Code extension, model Claude Opus 5.5) | analysing the brief and fixture, writing the plan, ADR drafts, tests and code, running tests, git operations |
| **Claude Code subagents** | an independent read-only **reviewer** (instructions in [.claude/agents/reviewer.md](.claude/agents/reviewer.md)) after every slice: 6 review runs (S0–S5), their transcripts exported with the session's |

## Division of work

**I decided; the AI proposed or carried out:**
- **Process.** Before any code existed I wrote the working agreement in [AGENTS.md](AGENTS.md):
  - human gates (✋)
  - test-first vertical slices
  - an independent review per slice
  - hard rules (never weaken a test, zero tests is a failure)
  - when to stop and ask
- **Every ambiguity in the brief.** The AI proposed; I corrected where  applicable; the answers became ADRs
  0001–0007:
  - test runner
  - "most recent" tag
  - whether untracked files make the tree dirty
  - changelog layout
  - `release` with nothing to release
  - the version after a prerelease, including the `0.0.0-rc` edge case the reviewer found
  - the order of `release`'s checks (already released before dirty tree), which the reviewer raised

  After the time box, a code review raised the changelog after a prerelease; it became
  ADR 0008 (count from the last final release). Bug fixes that change an ADR are now recorded
  as a proposal inside that ADR, not as a new one, and every ADR ends with a History section.
- **Approval of the plan** ([docs/plan.md](docs/plan.md)) and of every commit. I told it to
  commit straight to `main` after its default of feature branches got in my way.

**Handed to AI:**
- writing tests and implementation within an approved slice
- running the suite and mutation checks
- reviewing each slice


## Context

- **[AGENTS.md](AGENTS.md)**, with [CLAUDE.md](CLAUDE.md) importing it. It covers:
  - what the repo is and where things live
  - layered architecture (pure `core`, thin `git` and `cli`)
  - domain rules that are easy to get wrong
  - workflow with human gates, hard rules, and "stop and ask when"
  - a **Git pitfalls** section that grew during the work, with each pitfall backed by a test
- **[ASSIGNMENT.md](ASSIGNMENT.md)** as the source of truth. AGENTS.md says to flag conflicts
  with the brief rather than pick one.
- **[docs/adr/](docs/adr/)** for decisions, and the `/adr` skill to record them.
- **Plan mode** for the plan: test-driven, acceptance tests first, with the emphasis on git
  edge cases.
- **Prompts** were short ("commit S2 and start S3"). The context files carried the detail.

## Verification

1. **Acceptance tests first.** Expected outputs were worked out by hand from
   `make-fixture.sh` and written before the code. Every new test was run and seen to fail for
   the right reason first, for example "No module named hermes" or "invalid choice:
   'release'".
2. **Deterministic fixtures, isolated git.** Tests build fresh fixtures in temporary folders
   with my git config shut out. A test proves that an unfriendly global config, home config
   and ignore file can't leak in. Short hashes are therefore stable enough to assert exactly.
3. **Mutation checks.** For each git guard, a scratch copy had the guard removed, and at least
   one test had to fail (the commands are in the session transcript). Guards tested this way:
   - `--full-history`, `--no-merges` and `--merged=HEAD`
   - the annotated-tag filter
   - the shallow-clone check
   - HOME isolation
   - tag message cleanup
   - untracked files counting as dirty
   - the existing-tag check
   - rename parsing

   Survivors exposed weak tests or wrong assumptions (see below).
4. **An independent reviewer** after every slice: a separate agent, read-only, reviewing
   against the brief and AGENTS.md. Across the six runs it reported 42 findings
   (7, 9, 7, 2, 5 and 12; counted from the transcripts). Each was fixed or brought to me as a
   decision, except the gpg-signing error message and the older-git tag-peel path, which are
   noted as open.
5. **Running the tool by hand** on fixtures for every command, and in S5 as an installed
   package (`pip install .`) in a fresh virtual environment (in the session transcript).
6. **CI on GitHub Actions.** The first push ran the whole suite on Linux, macOS and Windows
   (Python 3.14) and on Linux with Python 3.10, and built and smoke-tested the wheel. All
   jobs passed on the first run, including Windows, which until then had only been reasoned
   about.
7. **The UI in a real browser** (ADR 0011). Headless Chrome, driven over the DevTools
   protocol, clicked through preview, dry run, the real-release preview and History on a
   fixture, in light and dark, at 1280 px and in a 320 px iframe, and checked that no tag was
   created. The status colours' contrast was computed (all ≥ 4.5:1 in both themes). The
   Docker image was built and run as staging, and the page loaded from it.

## Where AI was wrong

| What | How it was noticed |
|---|---|
| It created feature branches by default, and later force-checked-out `main` over an unfinished rebase, discarding the conflict state (nothing committed was lost) | I saw it; the AI reported it straight away. Now: commit on `main`, and check `git status` before branch operations |
| Git pitfall 4 claimed `-- components/core` also matches `components/core-utils`. Git matches whole path components, so it doesn't | A mutation (removing the trailing slash) survived; checked by hand, then AGENTS.md was corrected |
| The plan's ADR 0006 example (`1.0.0-rc.1` + breaking → `2.0.0`) contradicted the ADR's own rule | Reviewer |
| ADR 0006 taken literally released `0.0.0` for a `0.0.0-rc` | Reviewer. I decided it should bump normally |
| Pitfall 9 suggested `git tag --points-at`, which also lists lightweight tags | Reviewer |
| The tests' `bash` on Windows could resolve to WSL instead of Git Bash | Reviewer |
| The first isolation test passed by construction (it didn't exercise HOME) | Reviewer; then a mutation proved the new test |
| `str.splitlines()` crashed on a tag name containing U+2028 | Reviewer predicted it; a test reproduced it |
| A missing `git` binary was reported as "not a git repository" with the wrong exit code; a broken HEAD as "no commits yet" | Reviewer; tests reproduced both |
| Porcelain parsing missed renames reported in git's worktree column; a missing committer identity surfaced as git's raw `fatal:` text, and only on `--apply` | Reviewer; reproduced in a scratch repo, then tests |
| It told me a test had *caught* git's tag cleanup stripping `#` headings, but the fix was written in from the start | It corrected itself in the next message |
| The `reviewer` subagent wasn't available because the session ran in the parent folder (on 2026-12-07 again, and the `/adr` skill too) | The tool call failed; a general-purpose agent with the same instructions was used. On 2026-12-07 the checks were first done by hand and the `/adr` skill's steps followed from its file; for ADR 0011 the review again ran as a general-purpose agent given the reviewer's instructions |
| The commit range was `<highest-tag>..HEAD` (in pitfall 5 and in the code), so a hotfix released on a maintenance branch and merged back was released again; no test covered it | A code review after the time box; a test reproduced it first, then the fix (ADR 0002, proposal 1) |
| A commit landed on `docs/release-ui-proposal`: another agent had switched the shared checkout to that branch between two turns, and the branch wasn't checked before committing | The AI noticed right after the commit and asked; `main` was fast-forwarded to it without touching the other agent's checkout. Since then it works on `main` in a separate worktree |
| The first draft of this file overclaimed: it listed the tag cleanup as a bug a test found, said transcripts were "included", and said in my voice that I had checked it | The S5 reviewer |
| The shadcn-ui skill's first draft and ADR 0011 said shadcn/ui is built on Radix; the CLI's current default (`base-nova`) uses Base UI | `shadcn init` wrote Base UI components; the skill was corrected, the ADR's Context still says Radix (reviewer) |
| `shadcn init` added the Geist web font, which ADR 0011 rules out | The AI read the generated CSS and removed it before building |
| The first React build overflowed the page at narrow widths (a card's buttons didn't wrap) | Headless-Chrome screenshots; fixed, then checked inside a 320 px iframe, since headless Chrome's minimum window width had also made a correct layout look clipped |
| ADR 0011 promised `static/**/*` and "JS, CSS and assets", but the server served only JS and CSS; Retry didn't close an open preview; the status didn't refresh when a run started | Reviewer; the ADR was narrowed to JS and CSS, a test now fails on any other file in the build, and the two UI gaps were fixed |

A real bug that a planned test found in code that otherwise looked done: a **shallow clone
silently printed a wrong version** with exit 0.

## Next time
- Read every diff myself, not only the reviewer's report. 
I set up the gates, but in practice I relied on the reviewer agent and the tests. Next time I'd read each slice's diff before approving the commit, so I understand the code as well as the process around it.
- Make the ambiguous decisions myself before the AI drafts them
  The ADRs were drafted by Claude from the brief, and I accepted them. Next time I'd write down my own answer to each open question first (even one line), then compare it with the AI's
  draft. That way the decision is really mine and I can defend it.
- Check what the AI writes about me.
 The first draft of this file overclaimed what I
  did. I'd ask it to mark everything it writes in my voice, and confirm each line.
- Smaller scope, more understanding 
 A lot of the time box went into process (agents, skills, ADRs, release pipeline). It paid off in quality, but I'd trade some of
  it for time to walk through the core logic myself.
- First time with AGENTS.md, skills and subagents.
  What worked: human gates, the "stop and propose an ADR" rule, and the git pitfalls list backed by tests. What I'd change: start with a shorter AGENTS.md and let it grow, as the pitfalls section did.
- Start Claude Code inside the repository, so project agents and skills load.
- Tell it from the start to commit on `main` and never to force-checkout.
- Put a Windows runner in front of the code earlier. Four reviewer findings were about
  Windows (Git Bash vs WSL, `\r` in output, command-line length, transcript paths). They
  were fixed by reasoning alone, and only checked when CI first ran at the very end.
- Ask for mutation checks as part of "done" from the first slice, not from S2.

## Running log

| Commit | Slice |
|---|---|
| `85e4969` | AGENTS.md, CLAUDE.md, reviewer agent, `/adr` skill |
| `b3e75b2` | Setup review: `.gitattributes`, Commands, CI notes |
| `57a61ef` | S0: plan, ADRs 0001–0006, git pitfalls, test harness |
| `0b1058a` | S0 review fixes |
| `f3f6faf` | S1: `next-version` walking skeleton, CI |
| `892594b` | S2: git history edge cases |
| `b7bca68` | ADR 0006: `0.0.0` prerelease |
| `957e499` | S3: `changelog` |
| `8dd5fc3` | S4: `release` |
| `7a6bfaf` | S4 review fixes; ADR 0007 (release check order) |
| `87fc2df` | S5: packaging, README, CI packaging job, this file |
| `793ab1c` | S5 review fixes |
| `8c296ba` | CI ran green on GitHub; README and this file updated |
| `d89147b` | ADRs 0001, 0002, 0004–0006 accepted |
| `c22809a` | `hermes --version`, release-tag check script with tests, README install from GitHub Releases; tagged `v0.1.0` |
| — | **2026-12-04 20:48 CET: the 90-minute time box is over. I stopped the work here myself.** What's not done is listed under "Status and next steps" in the README. |
| `0372c74` | 2026-12-07, review fix: a merged-back hotfix was released again; ADR 0002 proposal 1, accepted |
| `4a90808` | ADR 0008 proposed (changelog after a prerelease); `/adr` skill: bug fixes as proposals inside the ADR, History sections |
| `6ce31bc` | ADR 0008 accepted and implemented |
| — | This file updated; `hermes` released as `v0.1.1` |
| `d4e5118` | After the time box: S6 (part 1) `hermes status [--json]`, proposal 0001 and ADR 0009 (release UI and pipeline) |
| `66c2db6` | S6 (part 2): `--json` on `next-version`, `changelog`, `release`; S6 done |
| `92d432c` | S6b: dev container images on GitHub Packages; staging recorded in ADR 0009 |
| `9b9647a` | ADR 0009 accepted; S7a: pipeline engine (stages, ordering, undo, run records) |
| `396e622` | S7a review fixes; S7b: default steps and `hermes run` |
| `ae2837e` | S7b review fixes |
| `9d68d6e` | ADR 0010 (TOML config, Python 3.11+); S8: command steps from `.hermes/pipeline.toml`; ADR 0009 proposal 1 accepted |
| `81f16b0` | S9: `hermes ui` (dashboard, preview, one-click release, live steps, retry, history); S9b: staging script for Render |
| `b2cd4dd`, `8964e92` | Windows: command steps run Git's bash; CI failures as annotations; staging on a real repository over SSH |
| `e6fcd7c` | S10: built-ins `changelog-file`, `push-tag`, `github-release`; package steps |
| `10e33ef` | Release all (`hermes run --all`, the UI's Release all) |
| `7d8e570`–`7ab44fe` | UI: repository and commit links, the Dry run switch (on by default), `web-ui-design` skill and checklist fixes, a real release takes two clicks |
| `e5f7820` | ADR 0011: the `hermes ui` page becomes a Vite + React + shadcn/ui build (partly supersedes ADR 0009); accepted |
| `831fadc` | The page rebuilt with React and shadcn/ui; `/assets/` served without the token; CI `ui` job checks the committed build |
| `3060aa4` | `shadcn-ui` skill; `web-ui-design`, AGENTS.md and CLAUDE.md updated for ADR 0011 |

## Transcripts

`scripts/export-transcripts.sh` copies the Claude Code session and subagent transcripts into
`ai-transcripts/`. That folder is gitignored, because transcripts must be reviewed by hand before they're shared. Copies are attached to the e-mail.
