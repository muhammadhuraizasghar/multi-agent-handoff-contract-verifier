"""Command line interface.

    handoff-verifier demo
    handoff-verifier eval
    handoff-verifier verify --contract contract.json --handoff handoff.json
    handoff-verifier serve --port 8000

Exit codes: 0 accepted, 2 rejected, 1 usage or input error. That makes the
verifier usable as a gate in shell pipelines and CI jobs between agents.
"""
from __future__ import annotations

import argparse
import copy
import json
import sys
from datetime import timedelta
from pathlib import Path

from .audit import AuditLog
from .benchmark import NOW, demo_contract, run_benchmark, valid_handoff_dict
from .models import Contract, Handoff
from .verifier import verify


def _print_report(report_dict: dict) -> None:
    print(f"decision: {report_dict['decision']}")
    print(
        f"errors: {report_dict['error_count']}  warnings: {report_dict['warning_count']}"
    )
    for violation in report_dict["violations"]:
        print(
            f"  [{violation['severity']}] {violation['code']} "
            f"at {violation['path']}: {violation['message']}"
        )
    if not report_dict["violations"]:
        print("  no violations")


def cmd_demo(_args: argparse.Namespace) -> int:
    contract = demo_contract()
    data = copy.deepcopy(valid_handoff_dict())
    # Three classic handoff failures in one payload: stale state, an unmet
    # precondition, and a corrupted artifact. Schema-only validation accepts
    # this handoff; the contract verifier rejects it.
    data["context"]["source_snapshot_updated_at"] = (
        NOW - timedelta(hours=5)
    ).isoformat()
    data["context"]["confidence"] = 0.41
    data["artifacts"][0]["content"] = '{"sources": ["tampered"]}'
    report = verify(contract, Handoff.from_dict(data), now=NOW)
    print("Sample handoff: research-agent -> writer-agent")
    print("Fields are present and typed, so schema-only validation accepts it.")
    _print_report(report.to_dict())
    return 0 if report.accepted else 2


def cmd_eval(args: argparse.Namespace) -> int:
    result = run_benchmark()
    if args.json:
        print(json.dumps(result, indent=2))
        return 0
    print(
        f"cases: {result['cases']} "
        f"({result['should_reject']} should reject, "
        f"{result['should_accept']} should accept)"
    )
    for name in ("contract_verifier", "schema_only"):
        scores = result[name]
        print(
            f"{name}: precision {scores['precision']:.3f} "
            f"recall {scores['recall']:.3f} f1 {scores['f1']:.3f} "
            f"accuracy {scores['accuracy']:.3f} "
            f"confusion {scores['confusion']}"
        )
    print(f"median verify latency: {result['latency_ms_median']} ms")
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    try:
        contract = Contract.from_dict(
            json.loads(Path(args.contract).read_text(encoding="utf-8"))
        )
        handoff = Handoff.from_dict(
            json.loads(Path(args.handoff).read_text(encoding="utf-8"))
        )
    except (OSError, ValueError, KeyError) as exc:
        print(f"input error: {exc}", file=sys.stderr)
        return 1
    report = verify(contract, handoff)
    if args.audit_log:
        try:
            AuditLog(args.audit_log).append(report)
        except (OSError, ValueError) as exc:
            # An unwritable or malformed audit log is an input error
            # (exit 1), not a traceback, and it must not look like a
            # rejection (exit 2) to a shell gate.
            print(f"audit log error: {exc}", file=sys.stderr)
            return 1
    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        _print_report(report.to_dict())
    return 0 if report.accepted else 2


def cmd_serve(args: argparse.Namespace) -> int:
    from .server import serve

    serve(host=args.host, port=args.port)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="handoff-verifier",
        description="Verify task handoffs between LLM agents against typed contracts.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("demo", help="run the sample broken handoff")
    eval_parser = sub.add_parser("eval", help="run the labeled benchmark")
    eval_parser.add_argument("--json", action="store_true")
    verify_parser = sub.add_parser("verify", help="verify one handoff JSON file")
    verify_parser.add_argument("--contract", required=True)
    verify_parser.add_argument("--handoff", required=True)
    verify_parser.add_argument("--audit-log")
    verify_parser.add_argument("--json", action="store_true")
    serve_parser = sub.add_parser("serve", help="start the HTTP API")
    serve_parser.add_argument("--host", default="127.0.0.1")
    serve_parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)
    handlers = {
        "demo": cmd_demo,
        "eval": cmd_eval,
        "verify": cmd_verify,
        "serve": cmd_serve,
    }
    return handlers[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
