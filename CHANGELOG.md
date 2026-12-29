# Changelog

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
