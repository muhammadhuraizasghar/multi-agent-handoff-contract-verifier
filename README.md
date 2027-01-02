# Multi-Agent Handoff Contract Verifier

Verify task handoffs between LLM agents against typed contracts, catching
missing context, stale state, and unmet preconditions before the next agent
runs.

Most multi-agent failures do not happen inside an agent. They happen between
agents: a research agent hands a writer agent findings it is only 41 percent
confident in, a snapshot from five hours ago, and an evidence pack whose
content no longer matches its checksum. Every field is present and correctly
typed, so schema validation waves it through, and the writer produces a
confident summary of broken state. This verifier sits at that boundary and
rejects the handoff before the next agent spends a single token on it.

## Demo

```bash
PYTHONPATH=src python3 -m handoff_verifier.cli demo
```

```text
Sample handoff: research-agent -> writer-agent
Fields are present and typed, so schema-only validation accepts it.
decision: reject
errors: 3  warnings: 0
  [error] stale_state at context.source_snapshot: field 'source_snapshot' is 18000s old, contract allows at most 3600s
  [error] checksum_mismatch at artifacts.evidence-pack: artifact 'evidence-pack' content does not match its checksum
  [error] precondition_failed at preconditions: writer only starts from findings the researcher is at least 70 percent confident in
```

Exit code is `2` on reject, `0` on accept, `1` on input error, so the
verifier works as a gate in shell pipelines and CI between agent stages.

## What it checks

A contract declares what the receiver needs. The verifier checks all of it,
deterministically, with no model call in the loop:

| Area | Checks |
| --- | --- |
| Context fields | required presence, declared type, non-empty, string/list length bounds, numeric range, allowed values |
| Freshness | per-field maximum age via `<field>_updated_at` timestamps, future-timestamp warnings, whole-handoff expiry |
| Artifacts | required artifacts attached, media type match, SHA-256 checksum well-formed and recomputed against inline content, identical duplicates warned, conflicting duplicates rejected |
| Preconditions | boolean expressions over the context (`confidence >= 0.7`, `language in ['en', 'ur']`) evaluated by a restricted AST walker, never `eval` |
| Identity | contracted sender and receiver, contract id and version match, goal drift warning |
| Budgets and risks | sender token budget headroom, declared risks acknowledged by the receiver |

Every violation carries a code, a severity, the exact path, and expected vs
actual values. The decision is `accept`, `accept_with_warnings`, or `reject`.
Warnings never block a handoff; errors always do.

Decisions can be written to an append-only audit log where each JSON line
carries the SHA-256 hash of the previous line. Editing or deleting an old
decision breaks the chain and is detectable, which matters when a handoff
is later blamed for a bad outcome.

## Measured results

Labeled benchmark of 34 deterministic cases (23 should reject, 11 should
accept, including 6 warning-level handoffs that must still be accepted),
compared against a schema-only baseline that checks required fields and
declared types, which is what most teams actually ship:

| Verifier | Precision | Recall | F1 | Accuracy | Confusion (tp/fp/tn/fn) |
| --- | ---: | ---: | ---: | ---: | --- |
| Contract verifier | 1.000 | 1.000 | 1.000 | 1.000 | 23/0/11/0 |
| Schema-only baseline | 1.000 | 0.217 | 0.357 | 0.471 | 5/0/11/18 |

Schema-only validation misses 18 of the 23 broken handoffs, because the
fields are present and typed while the state inside them is stale,
contradictory, corrupted, or incomplete. Median verification latency is
about 0.05 ms per handoff, so the check costs nothing next to one model call.

Reproduce it:

```bash
PYTHONPATH=src python3 -m handoff_verifier.cli eval
```

Honest scope: the cases are synthetic and template-built. They measure
detection coverage over the violation taxonomy, not production traffic, and
a perfect score means the taxonomy is implemented as labeled, not that real
handoffs cannot fail in ways the contract never declared. A contract only
catches what it states; undeclared requirements stay invisible, which is why
the contract itself is the design artifact worth reviewing.

## Quick start

No dependencies for the core, CLI, or HTTP server. Python 3.10 or newer.

```bash
git clone https://github.com/muhammadhuraizasghar/multi-agent-handoff-contract-verifier
cd multi-agent-handoff-contract-verifier

# Verify one handoff against a contract
PYTHONPATH=src python3 -m handoff_verifier.cli verify \
  --contract examples/contract.json \
  --handoff examples/handoff-valid.json \
  --audit-log audit.jsonl

# HTTP API (zero-dependency server)
PYTHONPATH=src python3 -m handoff_verifier.cli serve --port 8000
curl -s localhost:8000/health
curl -s -X POST localhost:8000/verify \
  -H 'Content-Type: application/json' \
  -d '{"contract": {...}, "handoff": {...}}'
```

`POST /verify` returns `200` with the report on accept and `422` on reject.
`GET /eval` returns the benchmark result as JSON.

CLI exit codes mirror that split for shell pipelines: `0` accepted, `2`
rejected, `1` usage or input error (unreadable file, malformed JSON, a
contract or handoff that is not a JSON object). A gate between agents can
therefore distinguish "the handoff failed the contract" from "the gate
itself was invoked wrong" without parsing output.

Preconditions short-circuit like Python, so a fallback is safe:
`ready or fallback_flag` does not raise when `ready` is true and
`fallback_flag` is absent from the context. It only becomes
`precondition_unevaluable` when the missing name is actually read.

With the optional FastAPI extra:

```bash
pip install '.[api]'
uvicorn handoff_verifier.api:app --port 8000
```

Docker:

```bash
docker build -t handoff-verifier .
docker run --rm handoff-verifier demo
docker run --rm -p 8000:8000 handoff-verifier serve --host 0.0.0.0
```

## Library use

```python
from handoff_verifier import Contract, Handoff, verify

contract = Contract.from_dict({...})   # see examples/contract.json
handoff = Handoff.from_dict({...})     # see examples/handoff-valid.json
report = verify(contract, handoff)
if not report.accepted:
    for violation in report.errors:
        print(violation.code, violation.path, violation.message)
```

## Contract format

```json
{
  "contract_id": "research-to-writer",
  "version": "1.2",
  "sender": "research-agent",
  "receiver": "writer-agent",
  "goal": "Write a sourced summary of the findings",
  "fields": [
    {"name": "topic", "type": "string", "min_length": 3},
    {"name": "findings", "type": "list", "min_length": 2},
    {"name": "confidence", "type": "number", "minimum": 0, "maximum": 1},
    {"name": "language", "type": "string", "allowed": ["en", "ur"]},
    {"name": "source_snapshot", "type": "string", "max_age_seconds": 3600}
  ],
  "artifacts": [
    {"name": "evidence-pack", "media_type": "application/json", "require_checksum": true}
  ],
  "preconditions": [
    {"expression": "confidence >= 0.7", "description": "writer starts only from confident findings"}
  ],
  "max_handoff_age_seconds": 1800,
  "token_budget": 20000,
  "require_risk_acknowledgement": true
}
```

Freshness convention: a field with `max_age_seconds` is checked against the
`<field>_updated_at` timestamp in the context (ISO-8601 or epoch seconds),
or against an explicit `timestamp_field`. A missing timestamp is a warning,
because freshness that cannot be proven should be visible, not silent.

Precondition expressions support comparisons, `and`/`or`/`not`, membership
tests, literals, and context names. Attribute access, subscripts, and
function calls are rejected by the AST walker, so a contract file stays
data and can never execute code in the verifier.

## Project layout

```text
src/handoff_verifier/
  models.py       contract, handoff, violation, and report types
  verifier.py     contract checks plus the schema-only baseline
  expressions.py  restricted precondition expression evaluator
  audit.py        hash-chained append-only audit log
  benchmark.py    labeled cases and precision/recall scoring
  cli.py          demo / eval / verify / serve commands
  server.py       zero-dependency HTTP API
  api.py          optional FastAPI application
tests/            66 tests, standard-library unittest, pytest compatible
examples/         contract and handoff JSON you can run immediately
docs/             project PDF
```

## Tests

```bash
PYTHONPATH=src python3 -m unittest discover -s tests
# or, with the dev extra installed:
pip install '.[dev]' && PYTHONPATH=src pytest
```

## Conflicting duplicates fail closed

Attaching the same artifact twice used to be a warning, and only the last
copy was checked. That meant a clean second copy could hide a corrupted or
different first copy, and the receiver had no way to know which one was
authoritative. Now every copy is checked: identical duplicates still warn,
but copies that disagree on media type, URI, checksum, or content reject
the handoff with `conflicting_artifact`. The same release rejects malformed
SHA-256 checksums even without inline content, negative `tokens_used`, and
non-finite numeric fields such as NaN confidence, and warns when a handoff
claims to have been created in the future.

## Limitations

- The verifier checks declared contracts. It cannot judge whether the
  findings themselves are true, only whether they meet the stated bar.
- Freshness depends on sender-supplied timestamps. A sender that lies about
  `updated_at` defeats the check; sign handoffs if that threat is real.
- Artifact checksums are recomputed only when inline content is supplied.
  URI-only artifacts are checked for checksum presence, not content.
- The audit log is tamper-evident, not tamper-proof. Anchor the head hash
  somewhere external if you need stronger guarantees.

## License

PolyForm Noncommercial License 1.0.0. Free for local, personal, and
non-commercial use. Commercial use requires prior written permission.
See [LICENSE](LICENSE).

Required Notice: Copyright (c) 2026 Muhammad Huraiz Asghar
