# 0011. The `hermes ui` page is a Vite + React + TypeScript app using shadcn/ui's default theme, built into `hermes/ui/static/`

Status: accepted
Date: 2026-12-07

## Context
ADR 0009 made `hermes ui` "one static page with no build step", and rejected a React frontend
because of new runtime dependencies or a heavy build "for one page". Since then the page has
grown: a component table, a History view, a dry-run switch, live step output, previews with a
point of no return, retries and "Release all". It is hand-written HTML, CSS and JavaScript,
and each new state means more hand-made widgets and ARIA work (tabs, dialogs, live regions).
shadcn/ui gives accessible components (built on Radix) and a ready-made default theme with
light and dark modes. Its components are copied into the repository rather than pulled in as
a runtime package.

The limit from ADR 0009 that still holds: the runtime needs only Python and git
(`dependencies = []`). The server stays the stdlib `http.server`, local-only, with the token
and `Origin` checks.

## Decision
- **Only the page changes.** Everything else in ADR 0009 stays: the pipeline, the JSON API
  shared with `hermes run --json`, server-sent events, the token and `Origin` checks, local
  only, and the staging instance.
- **Source:** a Vite + React + TypeScript project in `hermes/ui/web/`, with Tailwind CSS v4
  and shadcn/ui components added with the shadcn CLI (`components.json`, `src/components/ui/`).
- **Look:** shadcn/ui's default `neutral` theme and `--radius`, unchanged. Only the status
  tokens hermes needs are added (`--success`, `--warning`, `--info`), each with a light and a
  dark value. The source of truth is ui.shadcn.com; shadcn.io (third party) is optional.
- **Build output:** `vite build` writes to `hermes/ui/static/`: `index.html` and, in
  `assets/`, only JS and CSS files. The Python package ships them (`pyproject.toml`
  package-data: `static/*.html` and `static/assets/*`). Installing or running hermes needs no
  Node. No CDN and no web fonts; anything else the page needs (icons, images) is inlined in
  the JS or CSS.
- **Tooling:** npm with a committed `package-lock.json` and pinned versions. Node is needed
  only to change the page.
- **Rules for the page:** `.claude/skills/shadcn-ui/` (how it is built and looks) together
  with `.claude/skills/web-ui-design/` (what it must do; the rules that are specific to this
  page are updated to match this ADR).

## Considered
- **Keep the static page and only copy shadcn's colours and spacing:** no tooling and no
  Node, but no real components; dialogs, tabs and toasts would still be hand-made.
- **React from a CDN without a build:** breaks the "no CDN" rule, needs network access at
  runtime, and shadcn components need a build (TypeScript, Tailwind).
- **Plain React without shadcn/ui:** keeps the build cost but still makes us build every
  component and the theme ourselves.
- **Another framework (Vue, Svelte) with a shadcn port:** smaller bundles, but the official
  shadcn/ui and its CLI target React.

## Consequences
- The repository gains Node tooling, `package.json`, `package-lock.json` and a build step.
  Every frontend dependency needs a reason, like Python ones.
- CI runs `npm ci && npm run build` and fails if the committed `hermes/ui/static/` differs
  from the build, so the shipped page always matches the source.
- `hermes/ui/server.py` serves `index.html` and the built `assets/*.js` and `*.css` with the
  right content types. The assets need no token (`<script>` and `<link>` can't send it, and
  they hold code, not repository data); the page and the API keep the token and `Origin`
  checks. A build that emits any other file type fails a test, so the server and the build
  can't drift apart.
- Untrusted git data is rendered as React text (escaped); `dangerouslySetInnerHTML` is not
  used.
- The `web-ui-design` skill, AGENTS.md and the README change from "no build step" to this setup.
- Tests: server behaviour stays in the Python tests of `server.py` and `pipeline`. A test
  checks that `server.py` serves the built assets. Frontend tests are optional and decided
  when needed.
- Watch: bundle size, frontend dependency updates (Dependabot), and that `hermes ui` still
  works in the offline container.

## History
- 2026-12-07: proposed. Partly supersedes ADR 0009 (its rule that the UI is "one static page
  with no build step").
- 2026-12-07: accepted.
- 2026-12-07: build output and server narrowed to JS and CSS only (review finding).
