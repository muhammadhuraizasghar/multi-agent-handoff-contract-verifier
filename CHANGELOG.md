# Changelog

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
