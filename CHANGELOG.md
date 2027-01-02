# Changelog

## Unreleased - 2027-01-01
- Non-numeric contract limits (a string `minimum`, `min_length`,
  `max_age_seconds`, `token_budget`, or `max_handoff_age_seconds`, and
  non-finite values) are input errors at load time instead of crashing
  `verify()` with a `TypeError` on the first comparison.
- Non-string artifact fields (numeric checksum, object content, list
  name) are input errors instead of crashing the digest check.
- The HTTP API caps request bodies at 5 MB and answers 413 from the
  declared `Content-Length` alone, without reading an oversized body.
- HTTP routing ignores the query string, so `/health?probe=1` works.
- Four new tests (66 total, all passing); benchmark unchanged at 34
  cases, precision and recall 1.000.

## Unreleased - 2026-12-31

- Non-string or deeply nested precondition expressions now report
  `precondition_unevaluable` instead of crashing with `TypeError` or
  `RecursionError`.
- Appending to a malformed audit log refuses with an actionable error and
  leaves the file untouched; the CLI maps that to exit code 1.
- A bare-string `allowed` set in a contract is an input error instead of
  silently splitting into single characters.
- The HTTP API answers a malformed or negative `Content-Length` with 400
  instead of dropping the connection.
- Five new tests (62 total, all passing); benchmark unchanged at 34 cases,
  precision and recall 1.000.

## Unreleased - 2026-12-30

- Precondition `and`/`or` now short-circuit: `ready or fallback_flag` no
  longer raises `precondition_unevaluable` when `ready` is true and the
  fallback name is absent from the context.
- `AuditLog.verify_chain` reports a malformed line (truncated write, hand
  edit, wrong file) as a broken chain with the count of trusted entries
  before it, instead of raising `JSONDecodeError` or `KeyError`.
- Out-of-range or non-finite epoch timestamps (`1e20`, infinity, NaN) are
  treated as unusable timestamps instead of crashing `parse_timestamp`
  with `OverflowError`; freshness checks warn as they do for unparseable
  strings.
- Runnable `examples/audit-log-walkthrough.py`; CLI exit codes and
  precondition short-circuiting documented in the README. Five new tests
  (57 total, all passing); benchmark unchanged at 34 cases, precision
  and recall 1.000.

## 0.2.0 - 2026-12-29

- Conflicting duplicate artifacts now reject the handoff: every attached
  copy is checked, so a clean duplicate can no longer hide a corrupted or
  different first copy. Identical duplicates remain a warning.
- Malformed SHA-256 checksums are rejected even when no inline content is
  supplied to recompute against.
- Impossible values are rejected: negative or non-integer `tokens_used`
  and non-finite numeric context fields (NaN, infinity).
- A `created_at` more than 60 seconds in the future warns, matching the
  existing per-field future-timestamp warning.
- Benchmark grows from 30 to 34 labeled cases; 47 tests.

## 0.1.0 - 2026-12-25

- Typed handoff contracts: context fields, freshness limits, artifacts with
  SHA-256 checksums, preconditions, identity, token budget, risk
  acknowledgement.
- Deterministic verifier with a 19-code violation taxonomy, severities, and
  accept / accept-with-warnings / reject decisions.
- Restricted AST precondition evaluator; contract files stay data.
- Hash-chained append-only audit log with tamper detection.
- Labeled 30-case benchmark against a schema-only baseline.
- CLI (demo, eval, verify, serve), zero-dependency HTTP API, optional
  FastAPI application, Docker image, 41 tests.
