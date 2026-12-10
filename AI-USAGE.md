# How I used AI

## Tools

| Tool | Used for |
|---|---|
| **Claude Code** (VS Code extension, model Claude Opus 5.5) | analysing the brief and fixture, writing the plan, ADR drafts, tests and code, running tests, git operations |
| **Claude Code subagents** | an independent read-only **reviewer** (instructions in [.claude/agents/reviewer.md](.claude/agents/reviewer.md)) after every slice: 6 review runs (S0–S5), 3 more in the 2026-12-10 live session (S6–S7), their transcripts exported with the session's |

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
- **The live-session requirement (2026-12-10).** I added the component-dependencies
  requirement to AGENTS.md. Claude stopped before coding and asked four questions. I chose:
  - `components/<c>/lib.toml` as the manifest
  - Python 3.11+ for stdlib `tomllib`
  - "released" = the exact annotated tag reachable from HEAD
  - a `[y/N]` prompt where "y" releases the dependency first, with `--yes` for CI

  I rejected the first plan once: a dry run should warn too. I chose ADR number 0010 over 0009,
  which issue #2 already uses, and I accepted the ADR. While the S6 review was still running,
  I told Claude to go on with S7.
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

7. **Live session (S6–S7).** The same loop: the plan was approved first, then every new test
   was seen failing for the right reason. The prompt was tested in-process with a fake
   terminal, and shown by hand on a real one (`script`). A mutation check proved the test for
   two required versions of one dependency. Three reviewer runs reported 6, 6 and 5 findings.
   Every finding was fixed except two, which were accepted:
   - the error says "cli is not ready for release", where the plan said "not ready for release"
   - Ctrl-C while tags are being created can leave some tags; this is recorded in ADR 0010

   **Not verified:** CI after the push, including the new oldest-Python job
   (3.11, was 3.10). `gh` isn't installed here, so the run was not checked from the session.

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
| The `reviewer` subagent wasn't available because the session ran in the parent folder (on 2026-12-07 and 2026-12-10 again, and the `/adr` skill too) | The tool call failed; a general-purpose agent with the same instructions was used. On 2026-12-07 the checks were done by hand. On both days the skill's steps were followed from its file |
| The commit range was `<highest-tag>..HEAD` (in pitfall 5 and in the code), so a hotfix released on a maintenance branch and merged back was released again; no test covered it | A code review after the time box; a test reproduced it first, then the fix (ADR 0002, proposal 1) |
| A commit landed on `docs/release-ui-proposal`: another agent had switched the shared checkout to that branch between two turns, and the branch wasn't checked before committing | The AI noticed right after the commit and asked; `main` was fast-forwarded to it without touching the other agent's checkout. Since then it works on `main` in a separate worktree |
| S7's first version checked a dependency's own dependencies only after asking the first question, asked twice about a dependency shared by two others, and could tag one dependency before a "n" to the next question. The tests for "refuse before asking" couldn't tell the difference | Second live-session review; tests with a fake terminal reproduced it, then the graph was collected before any question |
| It numbered the new ADR 0009 by the skill's rule, but README issue #2 already uses "ADR 0009" | It noticed while updating links, right after writing the ADR, and asked me |
| The dry run said "--apply will ask" when the required tag existed on a commit HEAD can't reach; `--apply` then refused after the questions | Second review. At first it was accepted as a known gap, then the third review raised it again and it was fixed |
| The first wording of that fix said "which HEAD can't reach" for a lightweight tag that is on HEAD | Two existing tests failed. Their expected values were kept and the wording was corrected |
| The first draft of this file overclaimed: it listed the tag cleanup as a bug a test found, said transcripts were "included", and said in my voice that I had checked it | The S5 reviewer |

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
| `99ac9af` | 2026-12-10, live session: S6–S7, component dependencies (`lib.toml`, prompt, `--yes`), Python 3.11+, ADR 0010 proposed, after two reviews |
| `d7ededb` | Third review fixes: a required tag that exists but doesn't count as released refuses before any question; the cycle check remembers checked components; more tests; AGENTS.md ranges |
| `be67712` | ADR 0010 accepted; pushed to `origin/main` |

## Transcripts

`scripts/export-transcripts.sh` copies the Claude Code session and subagent transcripts into
`ai-transcripts/`. That folder is gitignored, because transcripts must be reviewed by hand before they're shared. Copies are attached to the e-mail.
