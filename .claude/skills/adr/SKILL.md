---
name: adr
description: Record a design decision as a new ADR in docs/adr/, or a bug fix that changes an existing decision as a proposal inside that ADR. Use when the user says "adr", "record this decision", or when a spec ambiguity has been settled. Not for plans or task lists (those go in docs/plan.md).
disable-model-invocation: true
argument-hint: "[decision in one sentence]"
---

# Write an ADR

1. Read `docs/adr/README.md` and `docs/adr/template.md`.
2. Decide which case this is:
   - **A new decision** (a question no ADR answers yet): go to "New ADR".
   - **A bug fix that changes what an existing ADR says** (its decision turned out wrong or
     incomplete): go to "Proposal to an existing ADR". Never create a new ADR for a bug fix.
3. If the argument doesn't already cover them, ask **one question at a time** for: context
   (for a bug: the failing scenario), decision, alternatives considered, consequences. Never
   make up an answer; write "unknown" if the user doesn't know.

## New ADR

1. The next number is the highest existing `NNNN` plus 1 (start at `0001`).
2. Create `docs/adr/NNNN-short-kebab-name.md` from the template, with status `proposed` and
   today's date. The `## History` section at the end gets one line: `- <today>: proposed.`
3. If it replaces an earlier ADR, set that ADR's status to `superseded by NNNN`, link it, and
   add a line to that ADR's History.
4. Add a row to the index table in `docs/adr/README.md`. Remove the matching line from
   "Open questions" if there is one.

## Proposal to an existing ADR

1. Leave the existing Context, Decision, Considered and Consequences unchanged: they stay the
   accepted text until the human accepts the proposal.
2. Before `## History`, add `## Proposal N (<today>): <change in one line>` with
   `Status: proposed` and three subsections: `### Problem` (the bug and the scenario that
   shows it), `### Change` (exactly which text of the Decision it replaces, and with what),
   `### Consequences` (including the test that reproduces the bug). Number proposals 1, 2, ...
   per ADR.
3. Set the ADR's status line to `accepted; proposal N proposed`.
4. Add `- <today>: proposal N added (bug: <one line>).` to its `## History`. If the ADR has no
   History section yet, add one at the end and start it with the ADR's original date and
   status.
5. Update the status column of its row in `docs/adr/README.md` to match.

## Then

Show the new or changed file and **stop**. Don't commit and don't set any status to accepted;
the human does both. When the human accepts a proposal, they merge its Change into the
Decision, set the proposal's status to `accepted`, and add a History line.
