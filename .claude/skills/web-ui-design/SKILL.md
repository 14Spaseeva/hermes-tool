---
name: web-ui-design
description: UX/UI best practices for web apps — layout, visual hierarchy, colour and theming, typography, forms, feedback and loading states, destructive actions, accessibility (WCAG 2.2 AA), responsive design and performance. Use before designing, building, changing or reviewing any web page or UI component, including `hermes ui` (source in `hermes/ui/web/`). Not for charts (use the dataviz skill) or CLI output.
---

# Web app UX/UI best practices

Use this as a checklist when you build or review a UI. Part 1 holds for any web app. Part 2
covers the rules specific to `hermes ui`. Where they disagree, Part 2 wins.

## How to work

1. **Start from the user's task, not the widgets.** Write one sentence: who uses this screen,
   what they want to get done, and what can go wrong. Design for the main path first, then
   handle the empty, loading, error, partial and "nothing to do" states.
2. **Reuse what's already there.** Read the existing styles, tokens and components before you
   add new ones. A new colour, spacing value or button style needs a reason.
3. **Build with semantic HTML first**, then CSS, then JavaScript. A page should still make
   sense with styles turned off.
4. **Check the result** against the checklist at the end. Look at it in light and dark mode,
   at 320 px and at desktop width, and using only the keyboard. If you can't render it, say
   so; don't claim it looks right.

## Part 1 — General rules

### Layout and visual hierarchy
- Every screen has **one primary action**, and it looks like one. Secondary actions are
  quieter; destructive actions are set apart from it.
- Group related things and leave space between groups (proximity beats borders). Use a
  spacing scale (for example 4/8/12/16/24/32 px) instead of one-off values.
- Align to a grid. Left-align text and labels; right-align numbers in tables.
- Put things in the order people need them: status and context at the top, details
  further down, rarely used settings behind a disclosure.
- Limit line length to about 60–80 characters for prose. Tables and code can be wider.
- Don't hide important information behind hover only; touch screens can't hover.

### Colour and theming
- Define colours as CSS custom properties (design tokens) with semantic names (`--fg`,
  `--muted`, `--accent`, `--ok`, `--bad`, `--warn`), not as raw hex values in rules.
- Support `prefers-color-scheme: dark` by overriding the tokens, not each rule.
- **Contrast (WCAG 2.2 AA):** body text ≥ 4.5:1, large text (≥ 24 px, or ≥ 18.66 px bold)
  ≥ 3:1, and UI parts that matter (input borders, focus rings, icons) ≥ 3:1 against
  adjacent colours. Check both themes.
- **Never use colour as the only signal.** Pair it with text, an icon or a shape
  ("✓ passed", "✗ failed"), so it works for colour-blind users and in greyscale.
- Keep the meaning of a colour the same everywhere: red is failure or danger, never
  decoration.

### Typography
- Use the system font stack unless the product has a brand font. Use a monospace font
  only for code, hashes, versions, paths and command output.
- Body text 14–16 px with a line height of about 1.5. Use at most 3–4 sizes and 2 weights
  on a screen.
- Headings describe the content below them, and their levels (`h1`→`h2`→`h3`) are not
  skipped. Pick the level by structure, then style it as needed.
- Use sentence case for labels and buttons. Write a button label as a verb that says what
  will happen ("Release core 1.5.0", not "OK" or "Submit").

### Content and microcopy
- Use plain words the user knows; avoid internal jargon and abbreviations.
- Error messages say **what happened, why, and what to do next**. No blame, no stack traces
  in the main message (put details behind a disclosure).
- Empty states explain why it is empty and what the user can do about it.
- Use numbers and timestamps that people can read ("3 minutes ago", with the exact time in
  a `title` or `<time datetime>`).

### Interaction and feedback
- **Every action gets feedback within about 100 ms**: a pressed state, a spinner, or a
  disabled button with a label like "Releasing…". If it takes over a second, show
  progress; if it takes over ten, show what is happening and allow cancelling when possible.
- Prevent double submits: disable the control while the request is running, and enable it
  again on both success and failure.
- Keep state the user can see in sync with the server. After an action, refresh the data it
  changed; after a failure, show the error next to where it happened and keep the user's
  input.
- Put live updates (streams, polling) into `aria-live="polite"` regions, and don't move
  focus or scroll the page while the user is reading.
- Keep the URL meaningful when the app has views or tabs, so Back, reload and sharing a link
  work.

### Destructive and irreversible actions
- Offer a **preview or dry run** before anything that changes data. Show exactly what will
  happen (names, versions, counts).
- Prefer **undo** to confirmation dialogs. When an action really can't be undone (pushing,
  deleting, sending), confirm it, name the object in the dialog and on the button
  ("Push tag core/v1.5.0"), and never make it the default focused button.
- Don't put a destructive button right next to the primary one with the same style.

### Forms
- Every input has a visible `<label>` (placeholders are not labels). Mark optional fields,
  not required ones, if most are required.
- Use the right input `type`, `autocomplete` and `inputmode`.
- Validate on blur or submit, not on every key press. Show the error under the field, link
  it with `aria-describedby`, and move focus to the first invalid field on submit.
- Use sensible defaults. Make the safe option the default (for example, dry run on).

### Accessibility (WCAG 2.2 AA)
- Use native elements: `<button>` for actions, `<a href>` for navigation, `<table>` for
  tabular data with `<th scope>`, `<nav>`, `<main>`, `<header>`, `<section>` with headings.
  Use ARIA only when no native element fits, and then follow the ARIA Authoring Practices
  pattern fully (for example tabs need `role="tablist"`/`tab`/`tabpanel`, `aria-selected`
  and arrow-key navigation — or use plain toggle buttons with `aria-pressed`).
- **Keyboard:** everything works with Tab, Shift+Tab, Enter, Space and Escape; focus order
  follows the visual order; no keyboard traps; dialogs and panels return focus to the
  control that opened them.
- **Visible focus:** never remove outlines without a replacement. Use `:focus-visible` with
  a ring that has ≥ 3:1 contrast in both themes.
- Icon-only buttons get an `aria-label` (and a `title` for mouse users).
- Target size at least 24×24 CSS px (44×44 on touch-first screens).
- Respect `prefers-reduced-motion`: no large or looping animation for those users. Keep
  transitions short (150–250 ms) and never block input on them.
- Set `<html lang>` and a meaningful `<title>` that changes with the view.
- Text can zoom to 200 % and reflow at 320 px wide without horizontal scrolling (except
  for tables and code, which may scroll inside their own box).

### Responsive design
- Design mobile-first or at least check 320 px, ~768 px and ≥ 1200 px widths.
- Use flexible layouts (`grid`, `flex`, `minmax(0, 1fr)`) and relative units (`rem`).
  Use few breakpoints, placed where the content breaks, not at device sizes.
- Wide tables: let them scroll horizontally inside a wrapper, or turn rows into cards on
  narrow screens; never cut off data silently.

### Performance and robustness
- Show something useful fast: render the layout and a loading state before data arrives.
- Avoid layout shift: reserve space for content that loads later.
- Escape all data you insert into the page. Build DOM with `textContent` /
  `createElement`, not `innerHTML` with untrusted strings.
- Handle the network failing: show a clear message, and retry or reconnect where it makes
  sense (with back-off), instead of a page that silently stops updating.

## Part 2 — `hermes ui` specifics

- **Constraints (ADR 0011, replacing ADR 0009's static page):** a Vite + React + TypeScript
  app with shadcn/ui in `hermes/ui/web/`, built into `hermes/ui/static/` and committed, so
  installing hermes needs no Node. **No CDN, no web fonts, no runtime dependency for the
  Python package.** The server stays stdlib `http.server`. How the page is built and styled
  is in the `shadcn-ui` skill; read it too.
- **Tokens:** shadcn's default neutral tokens in `src/index.css` (`background`, `foreground`,
  `muted-foreground`, `border`, `primary`, `destructive`, …) plus hermes's `success`,
  `warning` and `info`. A new token needs both a light and a dark value.
- **Step status** is `StatusBadge` in `src/components/step-status.tsx`: an icon and the
  word, never colour alone.
- **Safety first:** *Dry run* is on by default and stays the default. Releasing is the
  primary action, but steps marked `irreversible` (such as `push-tag`) must be clearly
  marked in the preview before the user starts a real run.
- **Security:** keep the token and `Origin` checks; never put the token in a URL that is
  logged or shown. Git data (commit messages, tag names, author names) is untrusted: render
  it as React text, never with `dangerouslySetInnerHTML`.
- **Live output** comes over server-sent events; on disconnect show it and reconnect, and
  keep finished output on screen.
- **Tests:** UI behaviour that the server decides (status, ordering, results) belongs in
  Python tests of `hermes/ui/server.py` and the `pipeline` layer, not in the page.

## Review checklist

Run through this before you say a UI change is done, and report which items you checked
and how (rendered, read the code, or not checked).

- [ ] Main task is obvious; one primary action per screen; labels are verbs
- [ ] Empty, loading, error and success states all exist and say what to do next
- [ ] Destructive or irreversible actions have a preview and name their object
- [ ] Colour is never the only signal; contrast passes AA in light **and** dark
- [ ] Works with the keyboard alone; focus is visible and returns after panels close
- [ ] Semantic elements; icon-only buttons have `aria-label`; live regions for streamed output
- [ ] Works at 320 px wide and at 200 % zoom
- [ ] Respects `prefers-reduced-motion` and `prefers-color-scheme`
- [ ] Untrusted data rendered as React text; no `dangerouslySetInnerHTML`
- [ ] Reused existing tokens and components; every new npm dependency has a reason
- [ ] `npm run build` passes and the rebuilt `hermes/ui/static/` is part of the change
