"""Record verification decisions in the hash-chained audit log, then prove
the chain is intact and that a hand-edited line is detected.

    PYTHONPATH=src python3 examples/audit-log-walkthrough.py

Uses a temporary directory, so nothing is left behind. In production, point
AuditLog at a durable path (or pass --audit-log to the CLI verify command)
and anchor the head hash somewhere external if the log itself is untrusted.
"""
import copy
import tempfile
from pathlib import Path

from handoff_verifier import AuditLog, Handoff, demo_contract, valid_handoff_dict, verify
from handoff_verifier.benchmark import NOW

contract = demo_contract()
good = Handoff.from_dict(valid_handoff_dict())
broken_data = copy.deepcopy(valid_handoff_dict())
broken_data["context"]["confidence"] = 0.41
broken = Handoff.from_dict(broken_data)

with tempfile.TemporaryDirectory() as tmp:
    path = Path(tmp) / "audit.jsonl"
    log = AuditLog(path)
    for handoff in (good, broken):
        report = verify(contract, handoff, now=NOW)
        entry = log.append(report)
        print(f"{report.decision.value:22} head={entry['hash'][:12]}")

    intact, count = log.verify_chain()
    print(f"chain intact: {intact} ({count} entries)")

    # Simulate someone quietly editing the rejected decision to an accept.
    lines = path.read_text(encoding="utf-8").splitlines()
    lines[1] = lines[1].replace('"decision": "reject"', '"decision": "accept"')
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    intact, count = log.verify_chain()
    print(f"after hand edit: intact={intact} (trusted entries before break: {count})")
