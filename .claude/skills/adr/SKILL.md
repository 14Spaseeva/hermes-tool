---
name: adr
description: Record a design decision as a new ADR in docs/adr/. Use when the user says "adr", "record this decision", or when a spec ambiguity has been settled. Not for plans or task lists (those go in docs/plan.md).
disable-model-invocation: true
argument-hint: "[decision in one sentence]"
---

# Write an ADR

1. Read `docs/adr/README.md` and `docs/adr/template.md`. The next number is the highest
   existing `NNNN` plus 1 (start at `0001`).
2. If the argument doesn't already cover them, ask **one question at a time** for: context,
   decision, alternatives considered, consequences. Never make up an answer; write
   "unknown" if the user doesn't know.
3. Create `docs/adr/NNNN-short-kebab-name.md` from the template, with status `proposed` and
   today's date.
4. If it replaces an earlier ADR, set that ADR's status to `superseded by NNNN` and link it.
5. Add a row to the index table in `docs/adr/README.md`. Remove the matching line from
   "Open questions" if there is one.
6. Show the new file and **stop**. Don't commit and don't set the status to accepted; the
   human does both.
