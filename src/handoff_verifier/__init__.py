"""Verify task handoffs between LLM agents against typed contracts."""

from .audit import AuditLog
from .benchmark import demo_contract, run_benchmark, valid_handoff_dict
from .expressions import ExpressionError, evaluate
from .models import (
    Artifact,
    ArtifactSpec,
    Contract,
    Decision,
    FieldSpec,
    Handoff,
    Precondition,
    Severity,
    VerificationReport,
    Violation,
    ViolationCode,
)
from .verifier import schema_only_verify, verify

__version__ = "0.2.0"

__all__ = [
    "Artifact",
    "ArtifactSpec",
    "AuditLog",
    "Contract",
    "Decision",
    "ExpressionError",
    "FieldSpec",
    "Handoff",
    "Precondition",
    "Severity",
    "VerificationReport",
    "Violation",
    "ViolationCode",
    "demo_contract",
    "evaluate",
    "run_benchmark",
    "schema_only_verify",
    "valid_handoff_dict",
    "verify",
]
