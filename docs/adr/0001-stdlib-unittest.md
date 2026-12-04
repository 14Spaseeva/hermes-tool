# 0001. Tests use the standard library's unittest, with no third-party dependencies

Status: accepted
Date: 2026-12-04

## Context
The brief requires automated tests and a CI configuration. AGENTS.md asks that every new
dependency be justified. CI runs on macOS, Linux and Windows.

## Decision
Use `unittest` from the standard library. Run everything with
`python3 -m unittest discover -s tests -t . -v`.

## Considered
- **pytest:** better fixtures, parametrisation and output, but it adds a dev dependency and a
  `pip install` step on every CI runner. In a 90-minute build the gain is small.

## Consequences
- No install step: a fresh checkout plus Python 3 can run the tests.
- Table-driven tests use `subTest` instead of `pytest.mark.parametrize`. Shared fixtures use
  `setUpClass`.
- Test discovery needs `__init__.py` in every test folder. A missing one silently drops tests,
  so watch the test count.
