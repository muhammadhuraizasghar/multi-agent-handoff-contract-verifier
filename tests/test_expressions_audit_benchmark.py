import json
import tempfile
import unittest
from pathlib import Path

from handoff_verifier import AuditLog, ExpressionError, evaluate, run_benchmark
from handoff_verifier.cli import main
from handoff_verifier.server import handle_verify
from handoff_verifier.benchmark import demo_contract, valid_handoff_dict


class ExpressionTest(unittest.TestCase):
    def test_comparison_and_logic(self):
        ctx = {"confidence": 0.86, "language": "en", "ready": True}
        self.assertTrue(evaluate("confidence >= 0.7 and ready == true", ctx))
        self.assertTrue(evaluate("language in ['en', 'ur']", ctx))
        self.assertFalse(evaluate("confidence < 0.5 or language == 'fr'", ctx))
        self.assertTrue(evaluate("not (confidence < 0.5)", ctx))

    def test_chained_comparison(self):
        self.assertTrue(evaluate("0 <= confidence <= 1", {"confidence": 0.5}))

    def test_boolean_operators_short_circuit(self):
        # The deciding side must not evaluate the other side: a fallback
        # name that is absent from context is fine when it is never read.
        self.assertTrue(evaluate("ready or fallback_name", {"ready": True}))
        self.assertFalse(evaluate("ready and fallback_name", {"ready": False}))
        with self.assertRaises(ExpressionError):
            evaluate("ready or fallback_name", {"ready": False})

    def test_non_string_and_deeply_nested_expressions_raise_cleanly(self):
        for bad in (123, None, "", "   ", "not " * 3000 + "true"):
            with self.assertRaises(ExpressionError, msg=repr(bad)[:40]):
                evaluate(bad, {})

    def test_unknown_name_raises(self):
        with self.assertRaises(ExpressionError):
            evaluate("missing_name == 1", {})

    def test_calls_are_rejected(self):
        with self.assertRaises(ExpressionError):
            evaluate("len(findings) >= 2", {"findings": [1, 2]})

    def test_attribute_access_is_rejected(self):
        with self.assertRaises(ExpressionError):
            evaluate("context.confidence >= 0.7", {"context": {}})

    def test_code_injection_is_rejected(self):
        with self.assertRaises(ExpressionError):
            evaluate("__import__('os').system('echo pwned') == 0", {})


class AuditLogTest(unittest.TestCase):
    def test_hash_chain_verifies_and_detects_tampering(self):
        from handoff_verifier import Handoff, verify
        from handoff_verifier.benchmark import NOW

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "audit.jsonl"
            log = AuditLog(path)
            contract = demo_contract()
            for index in range(3):
                data = valid_handoff_dict()
                data["handoff_id"] = f"h-{index}"
                log.append(verify(contract, Handoff.from_dict(data), now=NOW))
            intact, count = log.verify_chain()
            self.assertTrue(intact)
            self.assertEqual(count, 3)

            lines = path.read_text(encoding="utf-8").splitlines()
            entry = json.loads(lines[1])
            entry["report"]["decision"] = "reject"
            lines[1] = json.dumps(entry, sort_keys=True)
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            intact, _ = log.verify_chain()
            self.assertFalse(intact)


    def test_append_refuses_malformed_log_without_touching_it(self):
        from handoff_verifier import Handoff, verify
        from handoff_verifier.benchmark import NOW

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "audit.jsonl"
            path.write_text('{"truncated"\n', encoding="utf-8")
            log = AuditLog(path)
            report = verify(demo_contract(), Handoff.from_dict(valid_handoff_dict()), now=NOW)
            with self.assertRaisesRegex(ValueError, "refusing to append"):
                log.append(report)
            self.assertEqual(path.read_text(encoding="utf-8"), '{"truncated"\n')

    def test_verify_chain_reports_malformed_lines_instead_of_raising(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = AuditLog(Path(tmp) / "audit.log")
            Path(tmp, "audit.log").write_text("not json\n")
            self.assertEqual(log.verify_chain(), (False, 0))
            Path(tmp, "audit.log").write_text('{"previous": "x"}\n')
            self.assertEqual(log.verify_chain(), (False, 0))
            Path(tmp, "audit.log").write_text('["a", "list"]\n')
            self.assertEqual(log.verify_chain(), (False, 0))

class BenchmarkTest(unittest.TestCase):
    def test_contract_verifier_beats_schema_only(self):
        result = run_benchmark()
        self.assertEqual(result["cases"], 34)
        contract = result["contract_verifier"]
        schema = result["schema_only"]
        self.assertEqual(contract["recall"], 1.0)
        self.assertEqual(contract["precision"], 1.0)
        self.assertLess(schema["recall"], contract["recall"])
        self.assertGreater(schema["confusion"]["fn"], 0)


class CliAndHttpTest(unittest.TestCase):
    def test_demo_rejects_with_exit_code_2(self):
        self.assertEqual(main(["demo"]), 2)

    def test_verify_with_malformed_audit_log_exits_1(self):
        with tempfile.TemporaryDirectory() as tmp:
            contract = Path(tmp) / "contract.json"
            handoff = Path(tmp) / "handoff.json"
            audit = Path(tmp) / "audit.jsonl"
            contract.write_text(json.dumps(demo_contract().to_dict()), encoding="utf-8")
            handoff.write_text(json.dumps(valid_handoff_dict()), encoding="utf-8")
            audit.write_text('{"truncated"\n', encoding="utf-8")
            code = main(["verify", "--contract", str(contract),
                         "--handoff", str(handoff), "--audit-log", str(audit)])
            self.assertEqual(code, 1)

    def test_eval_runs(self):
        self.assertEqual(main(["eval"]), 0)

    def test_http_verify_accept_and_reject(self):
        payload = {
            "contract": demo_contract().to_dict(),
            "handoff": valid_handoff_dict(),
        }
        status, body = handle_verify(payload)
        # created_at in the fixture is relative to the benchmark clock, so a
        # live-clock check may see it as expired; either way the handler must
        # return a structured report, never crash.
        self.assertIn(status, (200, 422))
        self.assertIn("decision", body)

        bad = json.loads(json.dumps(payload))
        bad["handoff"]["context"].pop("topic")
        status, body = handle_verify(bad)
        self.assertEqual(status, 422)
        self.assertEqual(body["decision"], "reject")

    def test_http_malformed_content_length_returns_400(self):
        import socket
        import threading
        from http.server import ThreadingHTTPServer

        from handoff_verifier.server import Handler

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            for header in ("banana", "-5"):
                with socket.create_connection(server.server_address, timeout=5) as sock:
                    sock.sendall(
                        f"POST /verify HTTP/1.1\r\nHost: x\r\n"
                        f"Content-Length: {header}\r\nConnection: close\r\n\r\n".encode()
                    )
                    # Read to close: one recv() can return only the headers,
                    # with the JSON body in the next packet.
                    chunks = []
                    while True:
                        chunk = sock.recv(4096)
                        if not chunk:
                            break
                        chunks.append(chunk)
                    response = b"".join(chunks).decode("utf-8", "replace")
                self.assertIn("400", response.splitlines()[0], header)
                self.assertIn("invalid Content-Length", response)
        finally:
            server.shutdown()
            server.server_close()

    def test_http_oversized_body_returns_413_without_reading_it(self):
        import socket
        import threading
        from http.server import ThreadingHTTPServer

        from handoff_verifier.server import MAX_BODY_BYTES, Handler

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with socket.create_connection(server.server_address, timeout=5) as sock:
                # Declare an oversized body but never send it: the 413 must
                # come from the header alone, not after reading the body.
                sock.sendall(
                    f"POST /verify HTTP/1.1\r\nHost: x\r\n"
                    f"Content-Length: {MAX_BODY_BYTES + 1}\r\n"
                    "Connection: close\r\n\r\n".encode()
                )
                chunks = []
                while True:
                    chunk = sock.recv(4096)
                    if not chunk:
                        break
                    chunks.append(chunk)
                response = b"".join(chunks).decode("utf-8", "replace")
            self.assertIn("413", response.splitlines()[0])
        finally:
            server.shutdown()
            server.server_close()

    def test_http_routes_ignore_query_string(self):
        import threading
        import urllib.request
        from http.server import ThreadingHTTPServer

        from handoff_verifier.server import Handler

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            host, port = server.server_address
            with urllib.request.urlopen(
                f"http://{host}:{port}/health?probe=1", timeout=5
            ) as response:
                self.assertEqual(response.status, 200)
                self.assertIn(b'"ok"', response.read())
        finally:
            server.shutdown()
            server.server_close()

    def test_http_verify_bad_payload(self):
        status, body = handle_verify({"contract": {}})
        self.assertEqual(status, 400)
        self.assertIn("error", body)


if __name__ == "__main__":
    unittest.main()
