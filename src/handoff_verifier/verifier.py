"""Contract verification and the schema-only baseline.

``verify`` runs every check the contract declares. ``schema_only_verify``
is the honest baseline most teams actually ship: required fields present
and types roughly right. The benchmark measures how many real handoff
failures that baseline misses, which is the whole point of this project.
"""
from __future__ import annotations

import hashlib
import math
import re
import time
from datetime import datetime, timezone
from typing import Any

from .expressions import ExpressionError, evaluate
from .models import (
    Contract,
    Decision,
    FieldSpec,
    Handoff,
    Severity,
    VerificationReport,
    Violation,
    ViolationCode,
    parse_timestamp,
)

_TYPE_CHECKS = {
    "string": lambda v: isinstance(v, str),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
    "list": lambda v: isinstance(v, list),
    "dict": lambda v: isinstance(v, dict),
    "any": lambda v: True,
}


def _is_empty(value: Any) -> bool:
    return value is None or (isinstance(value, (str, list, dict)) and len(value) == 0)


def _check_field(
    spec: FieldSpec, handoff: Handoff, now: datetime, out: list[Violation]
) -> None:
    path = f"context.{spec.name}"
    if spec.name not in handoff.context:
        if spec.required:
            out.append(
                Violation(
                    ViolationCode.MISSING_FIELD,
                    Severity.ERROR,
                    path,
                    f"required context field '{spec.name}' is missing",
                    expected=spec.type_name,
                )
            )
        return
    value = handoff.context[spec.name]
    check = _TYPE_CHECKS.get(spec.type_name)
    if check is None:
        out.append(
            Violation(
                ViolationCode.TYPE_MISMATCH,
                Severity.ERROR,
                path,
                f"contract declares unknown type '{spec.type_name}'",
            )
        )
        return
    if not check(value):
        out.append(
            Violation(
                ViolationCode.TYPE_MISMATCH,
                Severity.ERROR,
                path,
                f"field '{spec.name}' must be {spec.type_name}, got {type(value).__name__}",
                expected=spec.type_name,
                actual=type(value).__name__,
            )
        )
        return
    if _is_empty(value) and not spec.allow_empty:
        out.append(
            Violation(
                ViolationCode.EMPTY_VALUE,
                Severity.ERROR,
                path,
                f"field '{spec.name}' is present but empty",
            )
        )
        return
    if isinstance(value, (str, list)):
        if spec.min_length is not None and len(value) < spec.min_length:
            out.append(
                Violation(
                    ViolationCode.CONSTRAINT_VIOLATION,
                    Severity.ERROR,
                    path,
                    f"field '{spec.name}' length {len(value)} is below minimum {spec.min_length}",
                    expected=spec.min_length,
                    actual=len(value),
                )
            )
        if spec.max_length is not None and len(value) > spec.max_length:
            out.append(
                Violation(
                    ViolationCode.CONSTRAINT_VIOLATION,
                    Severity.WARNING,
                    path,
                    f"field '{spec.name}' length {len(value)} exceeds maximum {spec.max_length}",
                    expected=spec.max_length,
                    actual=len(value),
                )
            )
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if isinstance(value, float) and not math.isfinite(value):
            out.append(
                Violation(
                    ViolationCode.CONSTRAINT_VIOLATION,
                    Severity.ERROR,
                    path,
                    f"field '{spec.name}' must be a finite number, got {value}",
                    actual=str(value),
                )
            )
            return
        if spec.minimum is not None and value < spec.minimum:
            out.append(
                Violation(
                    ViolationCode.CONSTRAINT_VIOLATION,
                    Severity.ERROR,
                    path,
                    f"field '{spec.name}' value {value} is below minimum {spec.minimum}",
                    expected=spec.minimum,
                    actual=value,
                )
            )
        if spec.maximum is not None and value > spec.maximum:
            out.append(
                Violation(
                    ViolationCode.CONSTRAINT_VIOLATION,
                    Severity.ERROR,
                    path,
                    f"field '{spec.name}' value {value} exceeds maximum {spec.maximum}",
                    expected=spec.maximum,
                    actual=value,
                )
            )
    if spec.allowed is not None and value not in spec.allowed:
        out.append(
            Violation(
                ViolationCode.CONSTRAINT_VIOLATION,
                Severity.ERROR,
                path,
                f"field '{spec.name}' value {value!r} is not in the allowed set",
                expected=list(spec.allowed),
                actual=value,
            )
        )
    if spec.max_age_seconds is not None:
        stamp_field = spec.timestamp_field or f"{spec.name}_updated_at"
        stamp = parse_timestamp(handoff.context.get(stamp_field))
        if stamp is None:
            out.append(
                Violation(
                    ViolationCode.STALE_STATE,
                    Severity.WARNING,
                    path,
                    f"field '{spec.name}' has no usable '{stamp_field}' timestamp, "
                    "freshness cannot be proven",
                )
            )
        else:
            age = (now - stamp).total_seconds()
            if age < -60:
                out.append(
                    Violation(
                        ViolationCode.FUTURE_TIMESTAMP,
                        Severity.WARNING,
                        f"context.{stamp_field}",
                        f"timestamp '{stamp_field}' is {-age:.0f}s in the future",
                        actual=stamp.isoformat(),
                    )
                )
            elif age > spec.max_age_seconds:
                out.append(
                    Violation(
                        ViolationCode.STALE_STATE,
                        Severity.ERROR,
                        path,
                        f"field '{spec.name}' is {age:.0f}s old, contract allows "
                        f"at most {spec.max_age_seconds:.0f}s",
                        expected=spec.max_age_seconds,
                        actual=round(age, 1),
                    )
                )


def verify(
    contract: Contract, handoff: Handoff, now: datetime | None = None
) -> VerificationReport:
    """Verify one handoff against its contract. Deterministic, no I/O."""
    started = time.perf_counter()
    now = now or datetime.now(timezone.utc)
    violations: list[Violation] = []

    if handoff.contract_id != contract.contract_id or (
        handoff.contract_version != contract.version
    ):
        violations.append(
            Violation(
                ViolationCode.CONTRACT_VERSION_MISMATCH,
                Severity.ERROR,
                "contract_version",
                f"handoff targets {handoff.contract_id}@{handoff.contract_version}, "
                f"contract is {contract.contract_id}@{contract.version}",
                expected=f"{contract.contract_id}@{contract.version}",
                actual=f"{handoff.contract_id}@{handoff.contract_version}",
            )
        )
    if handoff.sender != contract.sender:
        violations.append(
            Violation(
                ViolationCode.UNKNOWN_SENDER,
                Severity.ERROR,
                "sender",
                f"sender '{handoff.sender}' is not the contracted sender",
                expected=contract.sender,
                actual=handoff.sender,
            )
        )
    if handoff.receiver != contract.receiver:
        violations.append(
            Violation(
                ViolationCode.UNKNOWN_RECEIVER,
                Severity.ERROR,
                "receiver",
                f"receiver '{handoff.receiver}' is not the contracted receiver",
                expected=contract.receiver,
                actual=handoff.receiver,
            )
        )
    if contract.goal and handoff.goal and handoff.goal != contract.goal:
        violations.append(
            Violation(
                ViolationCode.GOAL_MISMATCH,
                Severity.WARNING,
                "goal",
                "handoff goal differs from the contract goal; the receiver may "
                "be solving a different problem than the sender thinks",
                expected=contract.goal,
                actual=handoff.goal,
            )
        )

    for spec in contract.fields:
        _check_field(spec, handoff, now, violations)

    # Every attached copy is checked, not only the last one with a given
    # name. Checking only the last copy would let a clean duplicate hide a
    # corrupted or different first copy, and the receiver cannot know which
    # copy it is supposed to read. Identical duplicates stay a warning;
    # duplicates that disagree on media type, URI, checksum, or content are
    # a conflict and reject the handoff.
    by_name: dict[str, list] = {}
    for artifact in handoff.artifacts:
        by_name.setdefault(artifact.name, []).append(artifact)
    for name, copies in by_name.items():
        if len(copies) < 2:
            continue
        signatures = {
            (c.media_type, c.uri, (c.checksum_sha256 or "").lower() or None, c.content)
            for c in copies
        }
        if len(signatures) > 1:
            violations.append(
                Violation(
                    ViolationCode.CONFLICTING_ARTIFACT,
                    Severity.ERROR,
                    f"artifacts.{name}",
                    f"artifact '{name}' is attached {len(copies)} times with "
                    "different media type, URI, checksum, or content; the "
                    "receiver cannot tell which copy is authoritative",
                    actual=len(copies),
                )
            )
        else:
            violations.append(
                Violation(
                    ViolationCode.DUPLICATE_ARTIFACT,
                    Severity.WARNING,
                    f"artifacts.{name}",
                    f"artifact '{name}' is attached more than once",
                )
            )
    for spec in contract.artifacts:
        copies = by_name.get(spec.name, [])
        if not copies:
            if spec.required:
                violations.append(
                    Violation(
                        ViolationCode.MISSING_ARTIFACT,
                        Severity.ERROR,
                        f"artifacts.{spec.name}",
                        f"required artifact '{spec.name}' was not attached",
                        expected=spec.media_type,
                    )
                )
            continue
        for artifact in copies:
            if spec.media_type and artifact.media_type != spec.media_type:
                violations.append(
                    Violation(
                        ViolationCode.ARTIFACT_TYPE_MISMATCH,
                        Severity.ERROR,
                        f"artifacts.{spec.name}",
                        f"artifact '{spec.name}' media type is {artifact.media_type!r}, "
                        f"contract requires {spec.media_type!r}",
                        expected=spec.media_type,
                        actual=artifact.media_type,
                    )
                )
            if spec.require_checksum and not artifact.checksum_sha256:
                violations.append(
                    Violation(
                        ViolationCode.CHECKSUM_MISMATCH,
                        Severity.ERROR,
                        f"artifacts.{spec.name}",
                        f"artifact '{spec.name}' has no SHA-256 checksum",
                    )
                )
            elif artifact.checksum_sha256 and not re.fullmatch(
                r"[0-9a-fA-F]{64}", artifact.checksum_sha256
            ):
                violations.append(
                    Violation(
                        ViolationCode.CHECKSUM_MISMATCH,
                        Severity.ERROR,
                        f"artifacts.{spec.name}",
                        f"artifact '{spec.name}' checksum is not a 64-character "
                        "hex SHA-256 digest",
                        actual=artifact.checksum_sha256,
                    )
                )
            if artifact.content is not None and artifact.checksum_sha256:
                digest = hashlib.sha256(artifact.content.encode("utf-8")).hexdigest()
                if digest != artifact.checksum_sha256.lower():
                    violations.append(
                        Violation(
                            ViolationCode.CHECKSUM_MISMATCH,
                            Severity.ERROR,
                            f"artifacts.{spec.name}",
                            f"artifact '{spec.name}' content does not match its checksum",
                            expected=artifact.checksum_sha256,
                            actual=digest,
                        )
                    )

    for precondition in contract.preconditions:
        try:
            satisfied = evaluate(precondition.expression, handoff.context)
        except ExpressionError as exc:
            violations.append(
                Violation(
                    ViolationCode.PRECONDITION_UNEVALUABLE,
                    Severity.ERROR,
                    "preconditions",
                    f"precondition '{precondition.expression}' could not be "
                    f"evaluated: {exc}",
                )
            )
            continue
        if not satisfied:
            violations.append(
                Violation(
                    ViolationCode.PRECONDITION_FAILED,
                    precondition.severity,
                    "preconditions",
                    precondition.description
                    or f"precondition failed: {precondition.expression}",
                    expected=precondition.expression,
                )
            )

    if handoff.created_at is not None:
        age = (now - handoff.created_at).total_seconds()
        if age < -60:
            violations.append(
                Violation(
                    ViolationCode.FUTURE_TIMESTAMP,
                    Severity.WARNING,
                    "created_at",
                    f"handoff created_at is {-age:.0f}s in the future; check "
                    "clock skew or a replayed handoff before trusting its age",
                    actual=handoff.created_at.isoformat(),
                )
            )
        elif (
            contract.max_handoff_age_seconds is not None
            and age > contract.max_handoff_age_seconds
        ):
            violations.append(
                Violation(
                    ViolationCode.EXPIRED_HANDOFF,
                    Severity.ERROR,
                    "created_at",
                    f"handoff is {age:.0f}s old, contract allows at most "
                    f"{contract.max_handoff_age_seconds:.0f}s before the receiver starts",
                    expected=contract.max_handoff_age_seconds,
                    actual=round(age, 1),
                )
            )

    if handoff.tokens_used is not None and (
        isinstance(handoff.tokens_used, bool)
        or not isinstance(handoff.tokens_used, int)
        or handoff.tokens_used < 0
    ):
        violations.append(
            Violation(
                ViolationCode.CONSTRAINT_VIOLATION,
                Severity.ERROR,
                "tokens_used",
                f"tokens_used must be a non-negative integer, got "
                f"{handoff.tokens_used!r}",
                actual=handoff.tokens_used,
            )
        )
    elif contract.token_budget is not None and handoff.tokens_used is not None:
        if handoff.tokens_used > contract.token_budget:
            violations.append(
                Violation(
                    ViolationCode.BUDGET_EXCEEDED,
                    Severity.WARNING,
                    "tokens_used",
                    f"sender already used {handoff.tokens_used} tokens, budget is "
                    f"{contract.token_budget}; receiver starts with no headroom",
                    expected=contract.token_budget,
                    actual=handoff.tokens_used,
                )
            )

    if contract.require_risk_acknowledgement:
        unacknowledged = [r for r in handoff.risks if r not in handoff.acknowledged_risks]
        for risk in unacknowledged:
            violations.append(
                Violation(
                    ViolationCode.UNACKNOWLEDGED_RISK,
                    Severity.WARNING,
                    "risks",
                    f"risk '{risk}' was declared but not acknowledged by the receiver",
                    actual=risk,
                )
            )

    errors = [v for v in violations if v.severity is Severity.ERROR]
    warnings = [v for v in violations if v.severity is Severity.WARNING]
    if errors:
        decision = Decision.REJECT
    elif warnings:
        decision = Decision.ACCEPT_WITH_WARNINGS
    else:
        decision = Decision.ACCEPT
    duration_ms = (time.perf_counter() - started) * 1000
    return VerificationReport(
        handoff_id=handoff.handoff_id,
        contract_id=contract.contract_id,
        decision=decision,
        violations=tuple(violations),
        checked_at=now,
        duration_ms=duration_ms,
    )


def schema_only_verify(contract: Contract, handoff: Handoff) -> bool:
    """Baseline: required fields present, declared types match. Nothing else.

    This is what a JSON-Schema-style check catches. It cannot see stale
    state, unmet preconditions, corrupted artifacts, expired handoffs, or
    unacknowledged risks, which is exactly the gap the benchmark quantifies.
    """
    for spec in contract.fields:
        if spec.name not in handoff.context:
            if spec.required:
                return False
            continue
        check = _TYPE_CHECKS.get(spec.type_name, _TYPE_CHECKS["any"])
        if not check(handoff.context[spec.name]):
            return False
    return True
