# Assessment: a release tool for a monorepo

Thanks for taking the time to do this assessment. It has two parts:

1. **At home (about 90 minutes):** you build a small release tool from the specification below.
2. **Live session (2 hours):** together with one of our engineers, you extend your tool with new requirements.

## How we want you to work

- **Use AI.** We expect it. Use whichever assistants, agents or editors you normally use, as much as you like. Nothing in this assignment is confidential, so you can paste any of it into any tool.
- **Keep to the time box.** 90 minutes is enough for a solid core. We don't expect a finished product, so stop when the time is up. Then tell us what's missing and what you would do next.
- **Choose any language** that runs on Linux and macOS. Windows support is a plus, not a requirement.

## The situation

Our repository contains several components, and each one is released independently. Today someone works out the next version and writes the changelog by hand. That is slow and error-prone. Your tool automates it, based on the git history.

Run `./make-fixture.sh fixture` (it needs bash and git) to create the repository the tool must work on. The script produces the same commits and tags every time it runs.

## Specification

**Components and releases**

1. Every directory under `components/` is a component. Each component is versioned independently with [semantic versioning](https://semver.org).
2. A release is an annotated git tag named `<component>/vX.Y.Z`, for example `core/v1.4.0`.
3. A commit belongs to a component when it changes at least one file inside that component's directory. The scope in the commit message is **not** used for this.
4. A component's current version is its most recent release tag that is reachable from `HEAD`. A component with no release tag starts at `0.0.0`.

**Working out the next version**

Commit messages follow [Conventional Commits](https://www.conventionalcommits.org). For the commits since a component's current version:

5. A breaking change raises the major version. A breaking change is either marked with `!` (`feat(cli)!: ...`) or has a `BREAKING CHANGE:` footer.
6. `feat` raises the minor version, and `fix` raises the patch version. Other types (`docs`, `chore`, `refactor` and so on) don't need a release on their own.
7. The biggest bump wins. Versions below 1.0.0 follow the same rules.
8. Commit messages that don't follow Conventional Commits are ignored, but the tool reports them as a warning.

**Commands**

9. `next-version <component>` prints the next version, or `none` if no release is needed.
10. `changelog <component>` prints a Markdown changelog for the next version. It has the sections *Breaking changes*, *Features* and *Fixes* (empty sections are left out). Each entry is the commit description plus the short commit hash.
11. `release <component>` creates the release tag on `HEAD`:
    - By default it only shows what it would do. `--apply` creates the tag.
    - It refuses to run when the working tree has uncommitted changes.
    - Running it twice is safe: if `HEAD` already has a release tag for that component, it says so and does nothing.

**Engineering**

12. Write automated tests, and include a CI configuration that runs them. Any CI system is fine (GitHub Actions, GitLab CI, a `Jenkinsfile` and so on). It doesn't have to run on a real CI service.
13. Include a README that explains how to install the tool, run it and run its tests.

## What you send us

Send this at least 24 hours before the live session:

1. Your repository, as a link or a zip that includes the `.git` directory, so we can see your commit history.
2. An `AI-USAGE.md` in the repository that answers these questions:
   - **Tools:** which assistants, agents or editors did you use, and for what?
   - **Division of work:** what did you hand to AI, what did you do yourself, and why?
   - **Context:** how did you brief the AI? For example prompts, or context files such as `AGENTS.md` or `CLAUDE.md`.
   - **Verification:** how did you check what the AI produced?
   - **Where AI was wrong:** what did it get wrong, and how did you notice?
   - **Next time:** what would you do differently?

   If your tool can export session transcripts, please include them. They are optional, but they help us a lot.

## The live session

- **0:00** Introductions (5 minutes).
- **0:05** You walk us through your tool, your design choices and your `AI-USAGE.md` (15 minutes).
- **0:20** You extend the tool with new requirements, which we give you one at a time (80 minutes). Work on your own machine, with your own AI tools, the way you normally would, and please think out loud. The engineer will act as a colleague: ask questions, push back, discuss options.
- **1:40** We talk about how you would approach release engineering in our team (15 minutes).
- **1:55** Your questions for us (5 minutes).

Have your repository, the fixture script and your AI tools ready before the session starts.

**What we look at:** whether the tool works and is well built, how you handle changing requirements, how you work with AI and check its output, and how clearly you explain your choices. We are not looking for a perfect or complete tool.
