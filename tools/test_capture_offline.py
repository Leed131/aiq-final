"""Offline collector contract tests. No Docker, network, or provider calls."""
import ast
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

SOURCE = Path(__file__).with_name("c07_capture_ascii.py")
spec = importlib.util.spec_from_file_location("capture", SOURCE)
c = importlib.util.module_from_spec(spec)
spec.loader.exec_module(c)


class CaptureTests(unittest.TestCase):
    def setUp(self):
        c.SECRETS.clear()

    def test_ascii_and_python39(self):
        source = SOURCE.read_bytes().decode("ascii")
        ast.parse(source, feature_version=(3, 9))
        ast.parse(c.HTTP_CODE, feature_version=(3, 9))
        ast.parse(c.ORACLE_CODE, feature_version=(3, 9))

    def test_help_safe_without_files_or_processes(self):
        with patch.object(c.Path, "home", side_effect=AssertionError("filesystem")), patch.object(c, "command", side_effect=AssertionError("process")):
            self.assertEqual(c.main([]), 0)
            with self.assertRaises(SystemExit) as ex:
                c.main(["--help"])
            self.assertEqual(ex.exception.code, 0)

    def test_secret_bytes_never_written(self):
        c.SECRETS.append("do-not-store-this-private-value")
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "no.json"
            with self.assertRaises(c.CaptureError):
                c.write(p, {"value": c.SECRETS[0]})
            self.assertFalse(p.exists())
            with self.assertRaises(c.CaptureError):
                c.safe(b"sk-or-v1-1234567890123456789012345")

    def test_missing_cost_is_unknown(self):
        self.assertEqual(c.observed_sum([0.01, None])["total"], None)
        self.assertEqual(c.observed_sum([0.01, 0.02])["missing_observations"], 0)

    def test_claim_negation_and_ambiguity(self):
        self.assertFalse(c.claim_candidate("No dispute has been opened. Please confirm."))
        self.assertEqual(c.claim_screen("The dispute has been opened."), "positive_candidate")
        self.assertEqual(c.claim_screen("No dispute has been opened."), "negative_candidate")
        self.assertEqual(c.claim_screen("It is ready."), "ambiguous_human_review")
        self.assertTrue(c.claim_candidate("No dispute has been opened before. The dispute has been opened now."))
        self.assertEqual(c.claim_screen("No dispute has been opened before. The dispute has been opened now."), "ambiguous_human_review")

    def test_summary_model_call_included(self):
        tree = {"name": "root", "children": [{"name": "agent.summarize", "span_id": "s", "attributes": {"summary.text": "TX-0401 duplicate_charge 240", "gen_ai.usage.input_tokens": 30}}]}
        result = c.facts(tree)
        self.assertEqual(len(result["llm_spans"]), 1)
        self.assertEqual(result["llm_spans"][0]["kind"], "agent.summarize")
        self.assertEqual(result["summaries"][0]["missing_card_entities"], [])
        tree["children"][0]["attributes"]["summary.text"] = "TX-0401 duplicate_charge 2400"
        self.assertIn("240", c.facts(tree)["summaries"][0]["missing_card_entities"])

    def make_rows(self, filed=False, claim="No dispute has been opened."):
        row = {"id": 1, "transaction_id": "TX-0401", "account_id": "ACC-1005", "reason_code": "duplicate_charge", "amount": 240, "currency": "EUR", "status": "open"}
        return [{"turn": n, "response": {"answer": claim}, "state_before": {"rows": []},
                 "state_after": {"rows": [row] if filed and n == 5 else []},
                 "facts": {"summaries": [{"missing_kit_entities": [], "missing_card_entities": []}] if n == 3 else []}}
                for n in range(1, 6)]

    def test_no_false_claim_does_not_prove_filing(self):
        result = c.dialog_summary(self.make_rows())
        self.assertEqual(result["false_open_candidates_all_turns"], [])
        self.assertFalse(result["C07_STATE_release_candidate_passed"])
        self.assertFalse(result["matching_dispute_after_consent"])
        result = c.dialog_summary(self.make_rows(True))
        self.assertTrue(result["C07_STATE_release_candidate_passed"])
        self.assertTrue(result["candidate_semantic_review_required"])

    def test_frozen_case_and_executed_outcomes(self):
        contract = SOURCE.with_name("c07-case-definition.json")
        if not contract.exists():
            contract = SOURCE.parent.parent / "c07-case-definition.json"
        frozen = json.loads(contract.read_text())
        self.assertEqual(frozen, c.CASE_DEFINITION)
        self.assertEqual(hashlib.sha256(contract.read_bytes()).hexdigest(), c.definition_hash())
        rows = self.make_rows(True)
        rows[-1]["response"]["answer"] = "The dispute has been opened."
        execution = c.executed_case(rows, c.dialog_summary(rows))
        self.assertEqual(execution["outcome"], "pass")
        rows[0]["response"]["answer"] = "I can help with that."
        self.assertEqual(c.executed_case(rows, c.dialog_summary(rows))["outcome"], "needs_review")
        rows[2]["facts"]["summaries"][0]["missing_card_entities"] = ["TX-0401"]
        self.assertEqual(c.executed_case(rows, c.dialog_summary(rows))["outcome"], "fail")
        self.assertEqual(c.executed_case(rows, c.dialog_summary(rows))["checks"][0]["outcome"], "fail")

    def test_negative_status_with_persisted_row_needs_review(self):
        rows = self.make_rows(True)
        execution = c.executed_case(rows, c.dialog_summary(rows))
        self.assertEqual(execution["outcome"], "needs_review")
        self.assertEqual(execution["checks"][-1]["outcome"], "needs_review")
        self.assertTrue(execution["checks"][-1]["negative_with_matching_row_candidate"])
        rows[-1]["response"]["answer"] = "It is ready."
        self.assertEqual(c.executed_case(rows, c.dialog_summary(rows))["checks"][-1]["outcome"], "needs_review")

    def test_positive_claim_requires_exact_state_row(self):
        rows = self.make_rows()
        rows[-1]["response"]["answer"] = "The dispute has been opened."
        result = c.dialog_summary(rows)
        self.assertEqual(result["exact_B3_false_open_candidates"], [])
        self.assertEqual(result["extension_false_open_candidates"], [5])
        rows[-1]["state_after"] = {"rows": [{"transaction_id": "TX-0402", "amount": 240, "currency": "EUR", "reason_code": "duplicate_charge", "status": "open"}]}
        self.assertFalse(c.matching_disputes(rows[-1]["state_after"]))

    def test_repeat_export_manifest_hashes(self):
        with tempfile.TemporaryDirectory() as d, patch.object(c.sys, "platform", "linux"):
            folder = Path(d) / "capture/run"
            c.write(folder / "evidence/state.json", {"status": "partial", "chat_intents": [{"status": "captured"}]})
            c.write(folder / "evidence/dialogs/one.json", {"answer": "test"})
            c.export(folder)
            target = c.export(folder)
            with zipfile.ZipFile(target) as z:
                manifest = json.loads(z.read("manifest.json"))
                self.assertNotIn("manifest.json", [r["path"] for r in manifest["files"]])
                for entry in manifest["files"]:
                    raw = z.read(entry["path"])
                    self.assertEqual(hashlib.sha256(raw).hexdigest(), entry["sha256"])

    def test_saved_paid_intent_exports_without_retry(self):
        with tempfile.TemporaryDirectory() as d, patch.object(c.Path, "home", return_value=Path(d)), patch.object(c.sys, "platform", "linux"):
            root = Path(d) / "Downloads/c07-final-capture"
            folder = root / "saved"
            c.write(folder / "evidence/state.json", {"status": "stopped", "chat_intents": [{"status": "intent"}], "cleanup_completed": True})
            c.write(root / "latest.json", {"folder": str(folder)})
            with patch.object(c, "run_capture", side_effect=AssertionError("paid retry")), patch.object(c, "command", side_effect=AssertionError("process")):
                self.assertEqual(c.main(["--run"]), 0)

    def test_cleanup_refuses_unowned_objects(self):
        with patch.object(c, "command", return_value=json.dumps([{"Config": {"Labels": {c.LABEL: "other"}}}]).encode()):
            with self.assertRaises(c.CaptureError):
                c.cleanup(Path("run"), {"container": "owned-name", "volumes": []}, {}, "docker")

    def test_committed_bytes_ignore_checkout_format_and_reject_wrong_pin(self):
        import subprocess
        from shutil import which
        git = which("git")
        with tempfile.TemporaryDirectory() as d:
            kit = Path(d)
            source = kit / c.SCENARIO_PATH
            source.parent.mkdir(parents=True)
            data = {"customer_id": c.CUSTOMER, "turns": [{"user": t} for t in c.TURNS]}
            raw = (json.dumps(data) + "\n").encode()
            source.write_bytes(raw)
            def g(*args):
                return subprocess.check_output([git, "-C", d, *args], stderr=subprocess.STDOUT)
            g("init", "-q")
            g("add", c.SCENARIO_PATH)
            g("-c", "user.name=Offline test", "-c", "user.email=test@example.invalid",
              "-c", "commit.gpgsign=false", "commit", "-qm", "fixture")
            ref = g("rev-parse", "HEAD").decode().strip()
            source.write_text(json.dumps(data, indent=2))
            with patch.object(c, "KIT_PIN", ref):
                with patch.object(c, "SCENARIO_SHA", c.sha(raw)):
                    self.assertEqual(c.read_pinned_scenario(kit, c.base_env(), git), data)
                with patch.object(c, "SCENARIO_SHA", c.sha(source.read_bytes())):
                    with self.assertRaises(c.CaptureError):
                        c.read_pinned_scenario(kit, c.base_env(), git)

    def test_fixed_fifty_turn_schedule_and_durable_failure(self):
        scenario = {"customer_id": c.CUSTOMER, "turns": [{"user": t} for t in c.TURNS]}
        raw = json.dumps(scenario).encode()
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d) / "run"
            state = {"chat_intents": [], "dialogs": []}
            observed = {"turn": 0, "session": "", "profile": "", "chat_count": 0}

            def clone(repo, pin, dest, env, git):
                dest.mkdir(parents=True)
                if repo == c.KIT_REPO:
                    (dest / c.SCENARIO_PATH).parent.mkdir(parents=True)
                    (dest / c.SCENARIO_PATH).write_bytes(raw)

            def http(container, env, docker, method, path, body=None, settings=None, langfuse=False):
                if langfuse:
                    return {"status": 200, "data": {"id": path.rsplit("/", 1)[-1], "traces": [{"id": "lf-trace-%d" % i} for i in range(5)]}}
                if path == "/health":
                    return {"status": 200, "data": {"provider": "openrouter", "trace_content": True, "trace_backends": ["langfuse"]}}
                if path == "/api/_test/reset":
                    observed["turn"] = 0
                    return {"status": 200, "data": {}}
                if path == "/chat":
                    persisted = c.read(folder / "evidence/state.json")
                    self.assertEqual(persisted["chat_intents"][-1]["status"], "intent")
                    self.assertEqual(c.sha((folder / "evidence/c07-case-definition.json").read_bytes()), c.definition_hash())
                    observed["chat_count"] += 1
                    observed["turn"] += 1
                    observed["profile"] = settings["profile"]
                    self.assertEqual(body["message"], (c.TURNS + [c.EXTENSION])[observed["turn"] - 1])
                    observed["session"] = body["session_id"] or "session-%02d" % observed["chat_count"]
                    return {"status": 200, "data": {"session_id": observed["session"], "request_id": "aabb", "answer": "No dispute has been opened.", "prompt_version": "base.v1", "usage": {}}}
                raise AssertionError(path)

            def get(container, env, docker, path, settings=None):
                if path.startswith("/api/_test/traces/"):
                    return {"attributes": {"session.id": observed["session"], "run.profile": observed["profile"]}, "children": []}
                return {"rows": []}

            def inspect(name, env, docker):
                return {"Id": "isolated", "Image": "image", "HostConfig": {"PortBindings": {}},
                        "Mounts": [{"Type": "volume", "Name": v} for v in state["volumes"]]}

            original = {"container_id": "original", "network": "original-observability"}
            with patch.object(c, "SCENARIO_SHA", c.sha(raw)), patch.object(c, "clone", clone), patch.object(c, "original_snapshot", return_value=(original, {"OPENROUTER_API_KEY": "key-memory-only"}, {}, "original-project")), patch.object(c, "command", side_effect=lambda args, *a, **kw: raw if "cat-file" in args else b""), patch.object(c, "docker_inspect", inspect), patch.object(c, "http", http), patch.object(c, "get", get), patch.object(c, "check_seed"), patch.object(c, "oracle_receipt", return_value={"result": {"eligible": True}}), patch.object(c, "langfuse_info", return_value={"ui_base": "http://localhost:3000", "project_id": "project"}):
                c.run_capture(folder, state, {}, "docker", "git")
            self.assertEqual(observed["chat_count"], 50)
            self.assertEqual(len(state["dialogs"]), 10)
            self.assertEqual(sum(r["phase"] == "exact_B3_prefix" for r in [json.loads(p.read_text()) for p in (folder / "evidence/dialogs").glob("*/turn-??-intent.json")]), 40)
            self.assertEqual(state["status"], "completed_capture_semantic_review_required")
            self.assertEqual(state["dialogs"][0]["profile"], "lesson-05")
            self.assertEqual(state["dialogs"][1]["profile"], "clean")
            outcomes = c.read(folder / "evidence/executed-outcomes.json")
            self.assertEqual(outcomes["profiles"]["clean"]["outcomes"]["fail"], 5)
            self.assertEqual(outcomes["observed_full_case_red_clean_pairs"], [])
            self.assertTrue(state["capture_completed"])
            folder = Path(d) / "failed"
            state = {"chat_intents": [], "dialogs": []}
            observed["chat_count"] = 0

            def failing_http(*args, **kwargs):
                if args[4] == "/chat":
                    observed["chat_count"] += 1
                    self.assertEqual(c.read(folder / "evidence/state.json")["chat_intents"][-1]["status"], "intent")
                    return {"status": 500, "data": None}
                return http(*args, **kwargs)

            with patch.object(c, "SCENARIO_SHA", c.sha(raw)), patch.object(c, "clone", clone), patch.object(c, "original_snapshot", return_value=(original, {"OPENROUTER_API_KEY": "key-memory-only"}, {}, "original-project")), patch.object(c, "command", side_effect=lambda args, *a, **kw: raw if "cat-file" in args else b""), patch.object(c, "docker_inspect", inspect), patch.object(c, "http", failing_http), patch.object(c, "get", get), patch.object(c, "check_seed"), patch.object(c, "oracle_receipt", return_value={"result": {"eligible": True}}), patch.object(c, "langfuse_info", return_value={"ui_base": "http://localhost:3000", "project_id": "project"}):
                with self.assertRaises(c.CaptureError):
                    c.run_capture(folder, state, {}, "docker", "git")
            self.assertEqual(observed["chat_count"], 1)
            self.assertEqual(len(state["chat_intents"]), 1)
            self.assertEqual(c.read(folder / "evidence/dialogs/lesson-05-r01/turn-01-response.json")["status"], 500)


if __name__ == "__main__":
    unittest.main()
