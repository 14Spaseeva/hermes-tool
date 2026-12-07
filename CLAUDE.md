@AGENTS.md

## Claude Code specifics

- Write plans in plan mode, then save the approved plan to `docs/plan.md`.
- Independent review: the `reviewer` subagent (`.claude/agents/reviewer.md`).
- New decisions: describe them and ask the human to run `/adr <decision>`. The skill has
  `disable-model-invocation: true`, so Claude can't start it.
- UI work (`hermes/ui/web/`, built into `hermes/ui/static/`): follow the `web-ui-design` and
  `shadcn-ui` skills and report the checklist.
- Run the tests (the command is under "Commands" in AGENTS.md) before you say something is
  done, and include the output.
