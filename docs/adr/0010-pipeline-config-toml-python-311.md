# 0010. The pipeline config is TOML, read with the stdlib's `tomllib`, so hermes needs Python 3.11+

Status: accepted
Date: 2026-12-07

## Context
ADR 0009 lets a repository add release steps in `.hermes/pipeline.toml`. hermes has no
runtime dependencies (`dependencies = []`), so the file has to be read with the standard
library. `tomllib` is in the standard library from Python 3.11. hermes promised Python 3.10+,
and CI tests 3.10. Python 3.10 reached end of life in October 2026.

## Decision
- The pipeline config is TOML: `.hermes/pipeline.toml`, read with `tomllib`.
- hermes needs Python 3.11 or newer: `requires-python = ">=3.11"`. CI tests the oldest
  supported version, now 3.11, next to 3.14.

## Considered
- **JSON config, keep 3.10:** no new floor, but JSON has no comments and is harder to write
  by hand; a release config needs comments (the example explains every step).
- **A TOML library (`tomli`) on 3.10:** a runtime dependency, against `dependencies = []`.
- **Read TOML only on 3.11+, JSON on 3.10:** two formats to document and test, for a Python
  version that no longer gets security fixes.

## Consequences
- Users on Python 3.10 can't install newer hermes; `v0.1.0` still works for them.
- One config format, with comments, and still no runtime dependencies.

## History
- 2026-12-07: decided by the human (raise to 3.11) and recorded as accepted.
