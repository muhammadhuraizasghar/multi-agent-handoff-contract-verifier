# Contributing

Issues and pull requests are welcome. The core verifier is deliberately
dependency-free (Python 3.10+, standard library only); please keep it that
way. The optional FastAPI app lives behind the `api` extra and must not leak
into the core import path.

## Run the checks

```bash
PYTHONPATH=src python3 -m unittest discover -s tests
PYTHONPATH=src python3 -m handoff_verifier.cli eval
PYTHONPATH=src python3 -m handoff_verifier.cli demo   # must exit 2 (reject)
```

All three should pass before a pull request: the unit suite, the labeled
benchmark at precision and recall 1.000, and the demo still rejecting its
seeded broken handoff.

## Adding a violation code

Every new violation code needs three things in the same change:

1. The check itself in `verifier.py`, with a message that names the field,
   the observed value, and the contract limit, so a sender can fix the
   handoff without reading source.
2. A labeled benchmark case in `benchmark.py` that should reject (or accept,
   for a warning-only rule), so `eval` proves the rule fires.
3. A unit test for the boundary: the value just inside the limit and the
   value just outside it.

## Malformed input is an input error, not a crash

Contract and handoff JSON come from other agents, so assume hostile shapes:
wrong types, nulls where objects belong, strings where arrays belong.
Parsing code raises `ValueError` naming the offending field; the CLI and HTTP
API turn that into a clean input-error response. A `TypeError` traceback from
`from_dict` is a bug, and a fix for one should add the malformed shape to the
tests.

## Security-sensitive areas

The precondition evaluator is a restricted AST walker. Do not add function
calls, attribute access, or new operators to it without explaining the threat
model in the pull request. Vulnerability reports go through GitHub Security
Advisories, not public issues; see `SECURITY.md`.

## Pull requests

Keep each pull request to one logical change, describe the handoff failure it
prevents or the behaviour it adds, and update `CHANGELOG.md` under an
Unreleased heading when the change is user-visible.
