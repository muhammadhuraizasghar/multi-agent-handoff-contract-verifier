"""Append-only audit log with a SHA-256 hash chain.

Every verification decision can be recorded as one JSON line. Each line
carries the hash of the previous line, so deleting or editing an old
decision breaks the chain and is detectable with ``verify_chain``. This
matters when a handoff is later blamed for a bad outcome: the log proves
what was checked, when, and what the decision was.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from .models import VerificationReport

GENESIS = "0" * 64


def _line_hash(previous: str, payload: dict[str, Any]) -> str:
    material = previous + json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


class AuditLog:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def _last_hash(self) -> str:
        if not self.path.exists():
            return GENESIS
        last = GENESIS
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
                last = entry["hash"]
            except (ValueError, KeyError, TypeError) as exc:
                # Appending onto a truncated or hand-edited log would chain
                # the new decision to a hash nobody can verify. Refuse with
                # an actionable error instead of crashing, and leave the
                # file untouched so the damage stays inspectable.
                raise ValueError(
                    f"audit log {self.path} is malformed; refusing to append "
                    "until it is repaired or rotated"
                ) from exc
            if not isinstance(last, str):
                raise ValueError(
                    f"audit log {self.path} is malformed; refusing to append "
                    "until it is repaired or rotated"
                )
        return last

    def append(self, report: VerificationReport) -> dict[str, Any]:
        payload = report.to_dict()
        previous = self._last_hash()
        entry = {"previous": previous, "report": payload}
        entry["hash"] = _line_hash(previous, payload)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, sort_keys=True) + "\n")
        return entry

    def verify_chain(self) -> tuple[bool, int]:
        """Return (chain intact, number of entries).

        A malformed line (truncated write, hand edit, wrong file) is a
        broken chain, not an exception: the caller asked whether the log
        can be trusted, and "no, after N good entries" is the answer.
        Raising JSONDecodeError or KeyError here crashed the check that
        exists precisely to inspect untrusted logs.
        """
        if not self.path.exists():
            return True, 0
        previous = GENESIS
        count = 0
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                return False, count
            if not isinstance(entry, dict) or "report" not in entry:
                return False, count
            if entry.get("previous") != previous:
                return False, count
            if entry.get("hash") != _line_hash(previous, entry["report"]):
                return False, count
            previous = entry["hash"]
            count += 1
        return True, count
