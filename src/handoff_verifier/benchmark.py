"""Labeled benchmark: contract verification vs schema-only validation.

The dataset is generated deterministically from templates so anyone can
reproduce the exact numbers in the README. Each case is a handoff with a
known label: ``should_reject`` when the receiver would start from broken
state, ``should_accept`` when the handoff is sound (warnings allowed).

Honest scope: these are synthetic, template-built cases. They measure
detection coverage over the violation taxonomy, not production traffic.
The interesting result is the gap: schema-only validation accepts most
broken handoffs because the fields are present and typed, while the state
inside them is stale, contradictory, or incomplete.
"""
from __future__ import annotations

import copy
import hashlib
import statistics
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from .models import Contract, Handoff
from .verifier import schema_only_verify, verify

NOW = datetime(2026, 12, 25, 12, 0, 0, tzinfo=timezone.utc)


def demo_contract() -> Contract:
    return Contract.from_dict(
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
                {
                    "name": "source_snapshot",
                    "type": "string",
                    "max_age_seconds": 3600,
                },
                {"name": "reviewer_notes", "type": "string", "required": False},
            ],
            "artifacts": [
                {
                    "name": "evidence-pack",
                    "media_type": "application/json",
                    "require_checksum": True,
                }
            ],
            "preconditions": [
                {
                    "expression": "confidence >= 0.7",
                    "description": "writer only starts from findings the researcher "
                    "is at least 70 percent confident in",
                },
                {
                    "expression": "language in ['en', 'ur']",
                    "description": "writer supports English and Urdu only",
                },
            ],
            "max_handoff_age_seconds": 1800,
            "token_budget": 20000,
            "require_risk_acknowledgement": True,
        }
    )


def _evidence(content: str = '{"sources": ["a", "b"]}') -> dict[str, Any]:
    return {
        "name": "evidence-pack",
        "media_type": "application/json",
        "uri": "artifact://evidence-pack",
        "checksum_sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(),
        "content": content,
    }


def valid_handoff_dict() -> dict[str, Any]:
    return {
        "handoff_id": "h-000",
        "contract_id": "research-to-writer",
        "contract_version": "1.2",
        "sender": "research-agent",
        "receiver": "writer-agent",
        "goal": "Write a sourced summary of the findings",
        "context": {
            "topic": "agent handoff failures",
            "findings": ["missing context", "stale state"],
            "confidence": 0.86,
            "language": "en",
            "source_snapshot": "snapshot-42",
            "source_snapshot_updated_at": (NOW - timedelta(minutes=10)).isoformat(),
        },
        "artifacts": [_evidence()],
        "created_at": (NOW - timedelta(minutes=5)).isoformat(),
        "tokens_used": 8400,
        "risks": ["one source is a preprint"],
        "acknowledged_risks": ["one source is a preprint"],
    }


@dataclass(frozen=True)
class Case:
    name: str
    should_reject: bool
    mutate: Callable[[dict[str, Any]], None]


def _set(path: str, value: Any) -> Callable[[dict[str, Any]], None]:
    def mutate(data: dict[str, Any]) -> None:
        target = data
        parts = path.split(".")
        for part in parts[:-1]:
            target = target[part]
        target[parts[-1]] = value

    return mutate


def _delete(path: str) -> Callable[[dict[str, Any]], None]:
    def mutate(data: dict[str, Any]) -> None:
        target = data
        parts = path.split(".")
        for part in parts[:-1]:
            target = target[part]
        target.pop(parts[-1], None)

    return mutate


def _noop(data: dict[str, Any]) -> None:
    return None


def cases() -> list[Case]:
    stale = (NOW - timedelta(hours=5)).isoformat()
    expired = (NOW - timedelta(hours=3)).isoformat()
    return [
        # Sound handoffs: must be accepted.
        Case("valid", False, _noop),
        Case("valid-urdu", False, _set("context.language", "ur")),
        Case("valid-high-confidence", False, _set("context.confidence", 0.99)),
        Case("valid-no-optional-field", False, _noop),
        Case(
            "valid-extra-context",
            False,
            _set("context.extra_note", "receiver may ignore this"),
        ),
        # Schema-visible failures: both verifiers should reject.
        Case("missing-topic", True, _delete("context.topic")),
        Case("missing-findings", True, _delete("context.findings")),
        Case("confidence-as-string", True, _set("context.confidence", "high")),
        Case("findings-as-string", True, _set("context.findings", "two findings")),
        Case("language-as-int", True, _set("context.language", 7)),
        # Schema-invisible failures: fields present and typed, state broken.
        Case("empty-findings", True, _set("context.findings", [])),
        Case("single-finding", True, _set("context.findings", ["only one"])),
        Case("low-confidence", True, _set("context.confidence", 0.41)),
        Case("confidence-above-one", True, _set("context.confidence", 1.7)),
        Case("unsupported-language", True, _set("context.language", "fr")),
        Case("topic-too-short", True, _set("context.topic", "ai")),
        Case("stale-snapshot", True, _set("context.source_snapshot_updated_at", stale)),
        Case("missing-artifact", True, _set("artifacts", [])),
        Case(
            "wrong-artifact-type",
            True,
            lambda d: d["artifacts"][0].update(media_type="text/plain"),
        ),
        Case(
            "corrupted-artifact",
            True,
            lambda d: d["artifacts"][0].update(content='{"sources": ["tampered"]}'),
        ),
        Case(
            "artifact-without-checksum",
            True,
            lambda d: d["artifacts"][0].update(checksum_sha256=None),
        ),
        Case("expired-handoff", True, _set("created_at", expired)),
        Case(
            "conflicting-duplicate-artifact",
            True,
            lambda d: d["artifacts"].append(
                _evidence('{"sources": ["different"]}')
            ),
        ),
        Case(
            "malformed-checksum",
            True,
            lambda d: d["artifacts"][0].update(
                checksum_sha256="not-a-sha256", content=None
            ),
        ),
        Case("negative-tokens-used", True, _set("tokens_used", -500)),
        Case("wrong-sender", True, _set("sender", "scraper-agent")),
        Case("wrong-receiver", True, _set("receiver", "publisher-agent")),
        Case("old-contract-version", True, _set("contract_version", "1.0")),
        # Warning-level issues: accepted, but flagged.
        Case("goal-drift", False, _set("goal", "Write a marketing post instead")),
        Case("budget-exceeded", False, _set("tokens_used", 26000)),
        Case("unacknowledged-risk", False, _set("acknowledged_risks", [])),
        Case(
            "duplicate-artifact",
            False,
            lambda d: d["artifacts"].append(dict(d["artifacts"][0])),
        ),
        Case(
            "future-handoff-timestamp",
            False,
            _set("created_at", (NOW + timedelta(hours=2)).isoformat()),
        ),
        Case(
            "future-snapshot-timestamp",
            False,
            _set(
                "context.source_snapshot_updated_at",
                (NOW + timedelta(hours=2)).isoformat(),
            ),
        ),
    ]


@dataclass(frozen=True)
class Scores:
    true_positive: int
    false_positive: int
    true_negative: int
    false_negative: int

    @property
    def precision(self) -> float:
        denom = self.true_positive + self.false_positive
        return self.true_positive / denom if denom else 1.0

    @property
    def recall(self) -> float:
        denom = self.true_positive + self.false_negative
        return self.true_positive / denom if denom else 1.0

    @property
    def f1(self) -> float:
        p, r = self.precision, self.recall
        return 2 * p * r / (p + r) if (p + r) else 0.0

    @property
    def accuracy(self) -> float:
        total = (
            self.true_positive
            + self.false_positive
            + self.true_negative
            + self.false_negative
        )
        return (self.true_positive + self.true_negative) / total if total else 0.0


def run_benchmark() -> dict[str, Any]:
    contract = demo_contract()
    contract_counts = [0, 0, 0, 0]  # tp fp tn fn
    schema_counts = [0, 0, 0, 0]
    rows = []
    latencies: list[float] = []
    for index, case in enumerate(cases()):
        data = copy.deepcopy(valid_handoff_dict())
        data["handoff_id"] = f"h-{index:03d}"
        case.mutate(data)
        handoff = Handoff.from_dict(data)
        started = time.perf_counter()
        report = verify(contract, handoff, now=NOW)
        latencies.append((time.perf_counter() - started) * 1000)
        contract_reject = not report.accepted
        schema_reject = not schema_only_verify(contract, handoff)
        for counts, rejected in (
            (contract_counts, contract_reject),
            (schema_counts, schema_reject),
        ):
            if case.should_reject and rejected:
                counts[0] += 1
            elif not case.should_reject and rejected:
                counts[1] += 1
            elif not case.should_reject and not rejected:
                counts[2] += 1
            else:
                counts[3] += 1
        rows.append(
            {
                "case": case.name,
                "should_reject": case.should_reject,
                "contract_decision": report.decision.value,
                "schema_only_reject": schema_reject,
                "violations": [v.code.value for v in report.violations],
            }
        )
    contract_scores = Scores(*contract_counts)
    schema_scores = Scores(*schema_counts)
    return {
        "cases": len(rows),
        "should_reject": sum(1 for c in cases() if c.should_reject),
        "should_accept": sum(1 for c in cases() if not c.should_reject),
        "contract_verifier": {
            "precision": round(contract_scores.precision, 4),
            "recall": round(contract_scores.recall, 4),
            "f1": round(contract_scores.f1, 4),
            "accuracy": round(contract_scores.accuracy, 4),
            "confusion": {
                "tp": contract_scores.true_positive,
                "fp": contract_scores.false_positive,
                "tn": contract_scores.true_negative,
                "fn": contract_scores.false_negative,
            },
        },
        "schema_only": {
            "precision": round(schema_scores.precision, 4),
            "recall": round(schema_scores.recall, 4),
            "f1": round(schema_scores.f1, 4),
            "accuracy": round(schema_scores.accuracy, 4),
            "confusion": {
                "tp": schema_scores.true_positive,
                "fp": schema_scores.false_positive,
                "tn": schema_scores.true_negative,
                "fn": schema_scores.false_negative,
            },
        },
        "latency_ms_median": round(statistics.median(latencies), 3),
        "rows": rows,
    }
