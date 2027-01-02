"""Typed data model for multi-agent handoff contracts.

A handoff is the moment one agent passes work to another. Most failures in
multi-agent systems do not happen inside an agent; they happen between
agents, when the receiving agent starts from missing context, stale state,
or an unmet precondition and nobody notices until the final output is wrong.

This module defines the contract the sender and receiver agree on, and the
handoff payload that is checked against it. Everything is plain dataclasses
so the core has zero third-party dependencies.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any

def _require_dict(value: Any, what: str) -> dict[str, Any]:
    # Malformed shapes must fail as input errors (ValueError), never as a
    # TypeError crash: the CLI and HTTP API turn ValueError into a clean
    # "input error" response, while a crash looks like a verifier bug and
    # gives the sender nothing actionable.
    if not isinstance(value, dict):
        raise ValueError(f"{what} must be a JSON object, got {type(value).__name__}")
    return value


def _require_list(value: Any, what: str) -> list[Any]:
    # A bare string is iterable, so list("oops") would silently become
    # ['o', 'o', 'p', 's'] and could even satisfy risk acknowledgement.
    if not isinstance(value, list):
        raise ValueError(f"{what} must be a JSON array, got {type(value).__name__}")
    return value


def _optional_number(value: Any, what: str) -> float | None:
    # Numeric contract limits arrive as JSON data. A string limit such as
    # minimum: "high" used to be stored as-is and then crash verify() with
    # a TypeError on the first comparison, instead of failing as the input
    # error it is. Booleans and non-finite values are not usable limits.
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{what} must be a finite number, got {value!r}")
    return value


def _optional_count(value: Any, what: str) -> int | None:
    # Length and budget limits must be non-negative integers; a float or
    # string here breaks the same comparisons _optional_number guards.
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{what} must be a non-negative integer, got {value!r}")
    return value


def _optional_string(value: Any, what: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{what} must be a string, got {type(value).__name__}")
    return value


class Severity(str, Enum):
    ERROR = "error"
    WARNING = "warning"


class Decision(str, Enum):
    ACCEPT = "accept"
    ACCEPT_WITH_WARNINGS = "accept_with_warnings"
    REJECT = "reject"


class ViolationCode(str, Enum):
    MISSING_FIELD = "missing_field"
    TYPE_MISMATCH = "type_mismatch"
    EMPTY_VALUE = "empty_value"
    CONSTRAINT_VIOLATION = "constraint_violation"
    STALE_STATE = "stale_state"
    FUTURE_TIMESTAMP = "future_timestamp"
    MISSING_ARTIFACT = "missing_artifact"
    ARTIFACT_TYPE_MISMATCH = "artifact_type_mismatch"
    CHECKSUM_MISMATCH = "checksum_mismatch"
    DUPLICATE_ARTIFACT = "duplicate_artifact"
    CONFLICTING_ARTIFACT = "conflicting_artifact"
    PRECONDITION_FAILED = "precondition_failed"
    PRECONDITION_UNEVALUABLE = "precondition_unevaluable"
    UNKNOWN_SENDER = "unknown_sender"
    UNKNOWN_RECEIVER = "unknown_receiver"
    CONTRACT_VERSION_MISMATCH = "contract_version_mismatch"
    GOAL_MISMATCH = "goal_mismatch"
    BUDGET_EXCEEDED = "budget_exceeded"
    UNACKNOWLEDGED_RISK = "unacknowledged_risk"
    EXPIRED_HANDOFF = "expired_handoff"


@dataclass(frozen=True)
class Violation:
    code: ViolationCode
    severity: Severity
    path: str
    message: str
    expected: Any = None
    actual: Any = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code.value,
            "severity": self.severity.value,
            "path": self.path,
            "message": self.message,
            "expected": self.expected,
            "actual": self.actual,
        }


@dataclass(frozen=True)
class FieldSpec:
    """One context field the receiver requires.

    ``type_name`` is one of: string, integer, number, boolean, list, dict, any.
    ``min_length``/``max_length`` apply to strings and lists.
    ``minimum``/``maximum`` apply to numbers.
    ``allowed`` restricts a scalar to an explicit set of values.
    ``max_age_seconds`` makes a field freshness-checked against the
    ``<name>_updated_at`` timestamp convention described in the README, or
    against ``timestamp_field`` when given.
    """

    name: str
    type_name: str = "any"
    required: bool = True
    allow_empty: bool = False
    min_length: int | None = None
    max_length: int | None = None
    minimum: float | None = None
    maximum: float | None = None
    allowed: tuple[Any, ...] | None = None
    max_age_seconds: float | None = None
    timestamp_field: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "FieldSpec":
        data = _require_dict(data, "fieldspec entry")
        allowed = data.get("allowed")
        if allowed is not None:
            # tuple("fast") is ('f', 'a', 's', 't'): a bare string would
            # silently turn into single-character allowed values and then
            # reject every real handoff for a contract authoring mistake.
            allowed = tuple(_require_list(allowed, "fieldspec.allowed"))
        return cls(
            name=data["name"],
            type_name=data.get("type", data.get("type_name", "any")),
            required=bool(data.get("required", True)),
            allow_empty=bool(data.get("allow_empty", False)),
            min_length=_optional_count(data.get("min_length"), "fieldspec.min_length"),
            max_length=_optional_count(data.get("max_length"), "fieldspec.max_length"),
            minimum=_optional_number(data.get("minimum"), "fieldspec.minimum"),
            maximum=_optional_number(data.get("maximum"), "fieldspec.maximum"),
            allowed=allowed,
            max_age_seconds=_optional_number(data.get("max_age_seconds"), "fieldspec.max_age_seconds"),
            timestamp_field=data.get("timestamp_field"),
        )


@dataclass(frozen=True)
class ArtifactSpec:
    """An artifact (file, document, dataset, report) the receiver needs."""

    name: str
    media_type: str | None = None
    required: bool = True
    require_checksum: bool = False

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ArtifactSpec":
        data = _require_dict(data, "artifactspec entry")
        return cls(
            name=data["name"],
            media_type=data.get("media_type"),
            required=bool(data.get("required", True)),
            require_checksum=bool(data.get("require_checksum", False)),
        )


@dataclass(frozen=True)
class Precondition:
    """A boolean expression over the handoff context, e.g.
    ``tests_passing == true and coverage >= 0.8``.

    Expressions are evaluated with a restricted AST walker; arbitrary code,
    attribute access, and function calls are rejected, never executed.
    """

    expression: str
    description: str = ""
    severity: Severity = Severity.ERROR

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Precondition":
        data = _require_dict(data, "precondition entry")
        return cls(
            expression=data["expression"],
            description=data.get("description", ""),
            severity=Severity(data.get("severity", "error")),
        )


@dataclass(frozen=True)
class Contract:
    contract_id: str
    version: str
    sender: str
    receiver: str
    goal: str = ""
    fields: tuple[FieldSpec, ...] = ()
    artifacts: tuple[ArtifactSpec, ...] = ()
    preconditions: tuple[Precondition, ...] = ()
    max_handoff_age_seconds: float | None = None
    token_budget: int | None = None
    require_risk_acknowledgement: bool = False

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Contract":
        data = _require_dict(data, "contract")
        return cls(
            contract_id=data["contract_id"],
            version=str(data["version"]),
            sender=data["sender"],
            receiver=data["receiver"],
            goal=data.get("goal", ""),
            fields=tuple(FieldSpec.from_dict(f) for f in _require_list(data.get("fields", []), "contract.fields")),
            artifacts=tuple(ArtifactSpec.from_dict(a) for a in _require_list(data.get("artifacts", []), "contract.artifacts")),
            preconditions=tuple(
                Precondition.from_dict(p) for p in _require_list(data.get("preconditions", []), "contract.preconditions")
            ),
            max_handoff_age_seconds=_optional_number(data.get("max_handoff_age_seconds"), "contract.max_handoff_age_seconds"),
            token_budget=_optional_count(data.get("token_budget"), "contract.token_budget"),
            require_risk_acknowledgement=bool(
                data.get("require_risk_acknowledgement", False)
            ),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "contract_id": self.contract_id,
            "version": self.version,
            "sender": self.sender,
            "receiver": self.receiver,
            "goal": self.goal,
            "fields": [
                {
                    "name": f.name,
                    "type": f.type_name,
                    "required": f.required,
                    "allow_empty": f.allow_empty,
                    "min_length": f.min_length,
                    "max_length": f.max_length,
                    "minimum": f.minimum,
                    "maximum": f.maximum,
                    "allowed": list(f.allowed) if f.allowed is not None else None,
                    "max_age_seconds": f.max_age_seconds,
                    "timestamp_field": f.timestamp_field,
                }
                for f in self.fields
            ],
            "artifacts": [
                {
                    "name": a.name,
                    "media_type": a.media_type,
                    "required": a.required,
                    "require_checksum": a.require_checksum,
                }
                for a in self.artifacts
            ],
            "preconditions": [
                {
                    "expression": p.expression,
                    "description": p.description,
                    "severity": p.severity.value,
                }
                for p in self.preconditions
            ],
            "max_handoff_age_seconds": self.max_handoff_age_seconds,
            "token_budget": self.token_budget,
            "require_risk_acknowledgement": self.require_risk_acknowledgement,
        }


@dataclass(frozen=True)
class Artifact:
    name: str
    media_type: str | None = None
    uri: str | None = None
    checksum_sha256: str | None = None
    # Optional inline content; when present its SHA-256 is recomputed and
    # compared with checksum_sha256 so a corrupted artifact is caught.
    content: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Artifact":
        data = _require_dict(data, "artifact entry")
        # Artifact fields are compared, hashed, and used as dict keys in
        # verify(). A numeric checksum crashed the digest regex, object
        # content crashed .encode(), and a list name is unhashable; all
        # three are sender input errors, not verifier crashes.
        name = data["name"]
        if not isinstance(name, str) or not name:
            raise ValueError("artifact.name must be a non-empty string")
        return cls(
            name=name,
            media_type=_optional_string(data.get("media_type"), "artifact.media_type"),
            uri=_optional_string(data.get("uri"), "artifact.uri"),
            checksum_sha256=_optional_string(
                data.get("checksum_sha256"), "artifact.checksum_sha256"
            ),
            content=_optional_string(data.get("content"), "artifact.content"),
        )


@dataclass
class Handoff:
    handoff_id: str
    contract_id: str
    contract_version: str
    sender: str
    receiver: str
    goal: str = ""
    context: dict[str, Any] = field(default_factory=dict)
    artifacts: list[Artifact] = field(default_factory=list)
    created_at: datetime | None = None
    tokens_used: int | None = None
    risks: list[str] = field(default_factory=list)
    acknowledged_risks: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Handoff":
        data = _require_dict(data, "handoff")
        created = data.get("created_at")
        return cls(
            handoff_id=data["handoff_id"],
            contract_id=data["contract_id"],
            contract_version=str(data["contract_version"]),
            sender=data["sender"],
            receiver=data["receiver"],
            goal=data.get("goal", ""),
            context=dict(_require_dict(data.get("context", {}), "handoff.context")),
            artifacts=[Artifact.from_dict(a) for a in _require_list(data.get("artifacts", []), "handoff.artifacts")],
            created_at=parse_timestamp(created) if created else None,
            tokens_used=data.get("tokens_used"),
            risks=list(_require_list(data.get("risks", []), "handoff.risks")),
            acknowledged_risks=list(_require_list(data.get("acknowledged_risks", []), "handoff.acknowledged_risks")),
        )


@dataclass(frozen=True)
class VerificationReport:
    handoff_id: str
    contract_id: str
    decision: Decision
    violations: tuple[Violation, ...]
    checked_at: datetime
    duration_ms: float

    @property
    def errors(self) -> tuple[Violation, ...]:
        return tuple(v for v in self.violations if v.severity is Severity.ERROR)

    @property
    def warnings(self) -> tuple[Violation, ...]:
        return tuple(v for v in self.violations if v.severity is Severity.WARNING)

    @property
    def accepted(self) -> bool:
        return self.decision is not Decision.REJECT

    def to_dict(self) -> dict[str, Any]:
        return {
            "handoff_id": self.handoff_id,
            "contract_id": self.contract_id,
            "decision": self.decision.value,
            "accepted": self.accepted,
            "error_count": len(self.errors),
            "warning_count": len(self.warnings),
            "violations": [v.to_dict() for v in self.violations],
            "checked_at": self.checked_at.isoformat(),
            "duration_ms": round(self.duration_ms, 3),
        }


def parse_timestamp(value: Any) -> datetime | None:
    """Parse an ISO-8601 string or epoch seconds into an aware datetime."""
    if value is None:
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            return datetime.fromtimestamp(float(value), tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            # Out-of-range or non-finite epoch (1e20, inf, NaN) is an
            # unusable timestamp, like an unparseable string: return None
            # so freshness checks warn instead of crashing the verifier
            # on hostile or buggy sender input.
            return None
    if isinstance(value, str):
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed
    return None
