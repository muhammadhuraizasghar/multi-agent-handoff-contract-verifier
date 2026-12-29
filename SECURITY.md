# Security Policy

This verifier is a gate between agents: it reads contract and handoff JSON
from systems you may not fully trust and decides whether the next agent may
start work. Treat both files as untrusted input.

## Safe use

- Contract preconditions are evaluated with a restricted AST evaluator, never
  `eval`, so a contract file stays data. Do not replace that evaluator with a
  general expression engine, and do not add functions or attribute access to
  it without a security review.
- Artifact checksums prove the inline content matches the recorded SHA-256;
  they do not prove who produced the artifact. If provenance matters, sign
  handoffs in your transport layer and verify the signature before calling
  this verifier.
- The HTTP API (`serve`) binds to `127.0.0.1` by default and has no
  authentication. Keep it on loopback or behind your own authenticated proxy;
  do not expose it directly to a network.
- Audit logs record handoff and contract identifiers and violation details.
  Review a log before sharing it: context values in violation messages can
  contain prompt content or internal paths.
- Keep real credentials out of handoff context. A contract field that carries
  a token will end up in reports, logs, and examples.

## Reporting a vulnerability

Report flaws privately through GitHub Security Advisories for this repository
(Security tab, then "Report a vulnerability") instead of opening a public
issue. Relevant examples: a precondition expression escaping the restricted
evaluator, a malformed handoff crashing the verifier instead of being
rejected, checksum verification being bypassed, or audit-log tampering going
undetected.

Include the smallest contract and handoff JSON pair that reproduces the
problem, with real credentials and private context removed, plus the version
and the exact command or API call you used.

## Supported versions

Only the latest release on the `main` branch receives security fixes. Fixes
land with a regression test using a synthetic malicious payload.
