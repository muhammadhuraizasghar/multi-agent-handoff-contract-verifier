import copy
import hashlib
import math
import unittest
from datetime import timedelta

from handoff_verifier import (
    Contract,
    Decision,
    Handoff,
    ViolationCode,
    demo_contract,
    schema_only_verify,
    valid_handoff_dict,
    verify,
)
from handoff_verifier.benchmark import NOW
from handoff_verifier.models import parse_timestamp


def report_for(mutate=None):
    data = copy.deepcopy(valid_handoff_dict())
    if mutate:
        mutate(data)
    return verify(demo_contract(), Handoff.from_dict(data), now=NOW)


def codes(report):
    return {v.code for v in report.violations}


class ValidHandoffTest(unittest.TestCase):
    def test_valid_handoff_accepted_clean(self):
        report = report_for()
        self.assertEqual(report.decision, Decision.ACCEPT)
        self.assertEqual(report.violations, ())

    def test_report_serializes(self):
        body = report_for().to_dict()
        self.assertTrue(body["accepted"])
        self.assertEqual(body["error_count"], 0)


class FieldChecksTest(unittest.TestCase):
    def test_missing_required_field_rejected(self):
        report = report_for(lambda d: d["context"].pop("topic"))
        self.assertIn(ViolationCode.MISSING_FIELD, codes(report))
        self.assertEqual(report.decision, Decision.REJECT)

    def test_type_mismatch_rejected(self):
        report = report_for(lambda d: d["context"].update(confidence="high"))
        self.assertIn(ViolationCode.TYPE_MISMATCH, codes(report))

    def test_boolean_is_not_a_number(self):
        report = report_for(lambda d: d["context"].update(confidence=True))
        self.assertIn(ViolationCode.TYPE_MISMATCH, codes(report))

    def test_empty_list_rejected(self):
        report = report_for(lambda d: d["context"].update(findings=[]))
        self.assertTrue(
            codes(report)
            & {ViolationCode.EMPTY_VALUE, ViolationCode.CONSTRAINT_VIOLATION}
        )
        self.assertEqual(report.decision, Decision.REJECT)

    def test_min_length_enforced(self):
        report = report_for(lambda d: d["context"].update(findings=["one"]))
        self.assertIn(ViolationCode.CONSTRAINT_VIOLATION, codes(report))

    def test_allowed_values_enforced(self):
        report = report_for(lambda d: d["context"].update(language="fr"))
        self.assertIn(ViolationCode.CONSTRAINT_VIOLATION, codes(report))

    def test_numeric_range_enforced(self):
        report = report_for(lambda d: d["context"].update(confidence=1.7))
        self.assertIn(ViolationCode.CONSTRAINT_VIOLATION, codes(report))

    def test_optional_field_may_be_absent(self):
        self.assertEqual(report_for().decision, Decision.ACCEPT)


class FreshnessTest(unittest.TestCase):
    def test_stale_state_rejected(self):
        stale = (NOW - timedelta(hours=5)).isoformat()
        report = report_for(
            lambda d: d["context"].update(source_snapshot_updated_at=stale)
        )
        self.assertIn(ViolationCode.STALE_STATE, codes(report))
        self.assertEqual(report.decision, Decision.REJECT)

    def test_missing_timestamp_warns(self):
        report = report_for(lambda d: d["context"].pop("source_snapshot_updated_at"))
        self.assertIn(ViolationCode.STALE_STATE, codes(report))
        self.assertEqual(report.decision, Decision.ACCEPT_WITH_WARNINGS)

    def test_future_timestamp_warns(self):
        future = (NOW + timedelta(hours=2)).isoformat()
        report = report_for(
            lambda d: d["context"].update(source_snapshot_updated_at=future)
        )
        self.assertIn(ViolationCode.FUTURE_TIMESTAMP, codes(report))

    def test_expired_handoff_rejected(self):
        old = (NOW - timedelta(hours=3)).isoformat()
        report = report_for(lambda d: d.update(created_at=old))
        self.assertIn(ViolationCode.EXPIRED_HANDOFF, codes(report))


class ArtifactChecksTest(unittest.TestCase):
    def test_missing_artifact_rejected(self):
        report = report_for(lambda d: d.update(artifacts=[]))
        self.assertIn(ViolationCode.MISSING_ARTIFACT, codes(report))

    def test_wrong_media_type_rejected(self):
        report = report_for(
            lambda d: d["artifacts"][0].update(media_type="text/plain")
        )
        self.assertIn(ViolationCode.ARTIFACT_TYPE_MISMATCH, codes(report))

    def test_corrupted_content_rejected(self):
        report = report_for(
            lambda d: d["artifacts"][0].update(content='{"sources": ["x"]}')
        )
        self.assertIn(ViolationCode.CHECKSUM_MISMATCH, codes(report))

    def test_matching_checksum_accepted(self):
        content = '{"sources": ["c"]}'
        digest = hashlib.sha256(content.encode()).hexdigest()

        def mutate(d):
            d["artifacts"][0].update(content=content, checksum_sha256=digest)

        self.assertEqual(report_for(mutate).decision, Decision.ACCEPT)

    def test_duplicate_artifact_warns(self):
        report = report_for(
            lambda d: d["artifacts"].append(dict(d["artifacts"][0]))
        )
        self.assertIn(ViolationCode.DUPLICATE_ARTIFACT, codes(report))
        self.assertTrue(report.accepted)

    def test_conflicting_duplicate_artifact_rejected(self):
        content = '{"sources": ["different"]}'
        other = {
            "name": "evidence-pack",
            "media_type": "application/json",
            "uri": "artifact://evidence-pack",
            "checksum_sha256": hashlib.sha256(content.encode()).hexdigest(),
            "content": content,
        }
        report = report_for(lambda d: d["artifacts"].append(other))
        self.assertIn(ViolationCode.CONFLICTING_ARTIFACT, codes(report))
        self.assertEqual(report.decision, Decision.REJECT)

    def test_clean_duplicate_cannot_hide_corrupted_first_copy(self):
        def mutate(d):
            clean = dict(d["artifacts"][0])
            d["artifacts"][0].update(content='{"sources": ["tampered"]}')
            d["artifacts"].append(clean)

        report = report_for(mutate)
        self.assertIn(ViolationCode.CHECKSUM_MISMATCH, codes(report))
        self.assertIn(ViolationCode.CONFLICTING_ARTIFACT, codes(report))
        self.assertEqual(report.decision, Decision.REJECT)

    def test_malformed_checksum_rejected_without_content(self):
        def mutate(d):
            d["artifacts"][0].update(checksum_sha256="abc123", content=None)

        report = report_for(mutate)
        self.assertIn(ViolationCode.CHECKSUM_MISMATCH, codes(report))
        self.assertEqual(report.decision, Decision.REJECT)


class IdentityAndPreconditionTest(unittest.TestCase):
    def test_wrong_sender_rejected(self):
        report = report_for(lambda d: d.update(sender="scraper-agent"))
        self.assertIn(ViolationCode.UNKNOWN_SENDER, codes(report))

    def test_wrong_receiver_rejected(self):
        report = report_for(lambda d: d.update(receiver="publisher-agent"))
        self.assertIn(ViolationCode.UNKNOWN_RECEIVER, codes(report))

    def test_old_contract_version_rejected(self):
        report = report_for(lambda d: d.update(contract_version="1.0"))
        self.assertIn(ViolationCode.CONTRACT_VERSION_MISMATCH, codes(report))

    def test_unmet_precondition_rejected(self):
        report = report_for(lambda d: d["context"].update(confidence=0.41))
        self.assertIn(ViolationCode.PRECONDITION_FAILED, codes(report))
        self.assertEqual(report.decision, Decision.REJECT)

    def test_goal_drift_warns_but_accepts(self):
        report = report_for(lambda d: d.update(goal="Write a marketing post"))
        self.assertIn(ViolationCode.GOAL_MISMATCH, codes(report))
        self.assertEqual(report.decision, Decision.ACCEPT_WITH_WARNINGS)

    def test_negative_tokens_used_rejected(self):
        report = report_for(lambda d: d.update(tokens_used=-500))
        self.assertIn(ViolationCode.CONSTRAINT_VIOLATION, codes(report))
        self.assertEqual(report.decision, Decision.REJECT)

    def test_future_handoff_warns_but_accepts(self):
        report = report_for(
            lambda d: d.update(
                created_at=(NOW + timedelta(hours=2)).isoformat()
            )
        )
        self.assertIn(ViolationCode.FUTURE_TIMESTAMP, codes(report))
        self.assertEqual(report.decision, Decision.ACCEPT_WITH_WARNINGS)

    def test_non_finite_confidence_rejected(self):
        report = report_for(
            lambda d: d["context"].update(confidence=math.nan)
        )
        self.assertIn(ViolationCode.CONSTRAINT_VIOLATION, codes(report))
        self.assertEqual(report.decision, Decision.REJECT)

    def test_budget_exceeded_warns(self):
        report = report_for(lambda d: d.update(tokens_used=26000))
        self.assertIn(ViolationCode.BUDGET_EXCEEDED, codes(report))
        self.assertTrue(report.accepted)

    def test_unacknowledged_risk_warns(self):
        report = report_for(lambda d: d.update(acknowledged_risks=[]))
        self.assertIn(ViolationCode.UNACKNOWLEDGED_RISK, codes(report))


class SchemaBaselineTest(unittest.TestCase):
    def test_schema_only_accepts_stale_low_confidence_handoff(self):
        data = copy.deepcopy(valid_handoff_dict())
        data["context"]["confidence"] = 0.41
        data["context"]["source_snapshot_updated_at"] = (
            NOW - timedelta(hours=5)
        ).isoformat()
        handoff = Handoff.from_dict(data)
        self.assertTrue(schema_only_verify(demo_contract(), handoff))
        self.assertFalse(verify(demo_contract(), handoff, now=NOW).accepted)

    def test_schema_only_rejects_missing_field(self):
        data = copy.deepcopy(valid_handoff_dict())
        data["context"].pop("topic")
        self.assertFalse(
            schema_only_verify(demo_contract(), Handoff.from_dict(data))
        )


class ContractRoundTripTest(unittest.TestCase):
    def test_contract_dict_round_trip(self):
        contract = demo_contract()
        rebuilt = Contract.from_dict(contract.to_dict())
        self.assertEqual(rebuilt.contract_id, contract.contract_id)
        self.assertEqual(len(rebuilt.fields), len(contract.fields))
        self.assertEqual(len(rebuilt.preconditions), len(contract.preconditions))


class MalformedInputTest(unittest.TestCase):
    """Malformed JSON shapes are input errors, not verifier crashes.

    A sender that emits artifacts as a list of strings, a null context, or
    risks as a bare string used to crash from_dict with TypeError (or, for
    risks, silently split the string into characters and accept). The CLI
    and HTTP API only turn ValueError into a clean input-error response.
    """

    def test_non_object_top_level_rejected(self):
        with self.assertRaises(ValueError):
            Handoff.from_dict([])
        with self.assertRaises(ValueError):
            Contract.from_dict("contract")

    def test_non_object_artifact_entry_rejected(self):
        data = copy.deepcopy(valid_handoff_dict())
        data["artifacts"] = ["evidence-pack"]
        with self.assertRaises(ValueError):
            Handoff.from_dict(data)

    def test_null_context_rejected(self):
        data = copy.deepcopy(valid_handoff_dict())
        data["context"] = None
        with self.assertRaises(ValueError):
            Handoff.from_dict(data)

    def test_risks_as_bare_string_rejected(self):
        data = copy.deepcopy(valid_handoff_dict())
        data["risks"] = "one source is a preprint"
        data["acknowledged_risks"] = "one source is a preprint"
        with self.assertRaises(ValueError):
            Handoff.from_dict(data)

    def test_allowed_as_bare_string_rejected(self):
        contract = demo_contract().to_dict()
        contract["fields"][0]["allowed"] = "fast"
        with self.assertRaises(ValueError):
            Contract.from_dict(contract)

    def test_contract_fields_as_object_rejected(self):
        contract = demo_contract().to_dict()
        contract["fields"] = {"topic": {"type": "string"}}
        with self.assertRaises(ValueError):
            Contract.from_dict(contract)


if __name__ == "__main__":
    unittest.main()

class ParseTimestampTest(unittest.TestCase):
    def test_accepted_forms(self):
        self.assertEqual(parse_timestamp("2026-12-29T10:00:00Z").hour, 10)
        self.assertEqual(parse_timestamp("2026-12-29T10:00:00+05:00").utcoffset(),
                         timedelta(hours=5))
        # Naive strings are read as UTC, epoch seconds as UTC.
        self.assertIsNotNone(parse_timestamp("2026-12-29 10:00:00").tzinfo)
        self.assertEqual(parse_timestamp(0).year, 1970)

    def test_unusable_values_return_none_instead_of_raising(self):
        for value in (None, True, "not a date", {}, 10**20,
                      float("inf"), float("nan")):
            self.assertIsNone(parse_timestamp(value), repr(value))

    def test_handoff_with_out_of_range_created_at_does_not_crash(self):
        data = valid_handoff_dict()
        data["created_at"] = 10**20
        handoff = Handoff.from_dict(data)
        self.assertIsNone(handoff.created_at)


class ContractNumericLimitTest(unittest.TestCase):
    def test_non_numeric_contract_limits_are_input_errors(self):
        base = {"contract_id": "c", "version": "1", "sender": "a", "receiver": "b"}
        for mutate in (
            {"fields": [{"name": "x", "type": "number", "minimum": "high"}]},
            {"fields": [{"name": "x", "type": "string", "min_length": "3"}]},
            {"fields": [{"name": "x", "max_age_seconds": float("inf")}]},
            {"token_budget": "1000"},
            {"max_handoff_age_seconds": True},
        ):
            with self.assertRaises(ValueError, msg=str(mutate)):
                Contract.from_dict({**base, **mutate})


class ArtifactFieldTypeTest(unittest.TestCase):
    def test_non_string_artifact_fields_are_input_errors(self):
        base = {"handoff_id": "h", "contract_id": "c", "contract_version": "1",
                "sender": "a", "receiver": "b"}
        for artifact in (
            {"name": ["f"]},
            {"name": "f", "checksum_sha256": 123},
            {"name": "f", "content": {"x": 1}},
            {"name": "f", "media_type": 7},
        ):
            with self.assertRaises(ValueError, msg=str(artifact)):
                Handoff.from_dict({**base, "artifacts": [artifact]})
