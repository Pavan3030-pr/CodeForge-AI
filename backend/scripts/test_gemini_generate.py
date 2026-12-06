"""Offline transport tests; no key or network needed."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError, URLError

from codeforge.budget import Budget
from codeforge.provider import ProviderFailure
from codeforge.competition.usage_journal import JournaledProvider
from gemini_generate import GeminiProvider, constructor_context, repair_context, schema, main
from codeforge.competition.indexed_edits import numbered_source
from codeforge.competition.policy import TEST_IMPORTS
from codeforge.contracts import Spec
from gemini_strength import strengthen_candidate


def error(status):
    return HTTPError("https://generativelanguage.googleapis.com/", status, "test", {}, None)


def response():
    res = MagicMock()
    res.__enter__.return_value.read.return_value = json.dumps({
        "usageMetadata": {"totalTokenCount": 120, "promptTokenCount": 100, "candidatesTokenCount": 20},
        "candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": '{"code":"pass"}'}]}}]
    }).encode()
    return res


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.provider = GeminiProvider("gemini-3.5-flash-lite", 5, 5, self.root/"http.json", "synthetic-test-key")
        self.provider.opener = MagicMock()
        self.journal = JournaledProvider(self.provider, self.root, [])
        sleeper = patch("gemini_generate.time.sleep")
        sleeper.start()
        self.addCleanup(sleeper.stop)

    def test_503_then_success(self):
        self.provider.opener.open.side_effect = [error(503), response()]
        budget = Budget(50000, 300)
        self.assertEqual(self.journal.generate("independent test writer", "test", budget), {"code": "pass"})
        self.assertEqual(budget.used_tokens, 120)
        self.assertEqual(len(self.journal.usage), 1)
        self.assertFalse(self.journal.pending)
        ledger = json.loads((self.root/"http.json").read_text())
        self.assertEqual([r["status"] for r in ledger["attempts"]], ["http_error", "response_received"])
        self.assertIsNone(ledger["attempts"][0]["total_tokens"])
        self.assertIsNone(self.journal.usage[0]["cost_usd"])

    def test_503_exhaustion_stops(self):
        self.provider.opener.open.side_effect = [error(503)] * 3
        with self.assertRaises(ProviderFailure):
            self.journal.generate("independent test writer", "test", Budget(50000, 300))
        self.assertTrue(self.journal.pending)
        self.assertEqual(self.provider.opener.open.call_count, 3)

    def test_rate_limit_stops_without_retry(self):
        self.provider.opener.open.side_effect = error(429)
        with self.assertRaises(ProviderFailure):
            self.journal.generate("independent test writer", "test", Budget(50000, 300))
        self.assertEqual(self.provider.opener.open.call_count, 1)
        self.assertFalse(self.journal.pending)

    def test_ambiguous_transport_stops_without_retry(self):
        self.provider.opener.open.side_effect = URLError("unknown")
        with self.assertRaises(ProviderFailure):
            self.journal.generate("independent test writer", "test", Budget(50000, 300))
        self.assertTrue(self.journal.pending)
        self.assertEqual(self.provider.opener.open.call_count, 1)

    def test_physical_cap(self):
        self.provider.opener.open.side_effect = [error(503), response(), error(503), error(503), response()]
        budget = Budget(50000, 300)
        self.journal.generate("independent test writer", "test", budget)
        self.journal.generate("independent test writer", "test", budget)
        with self.assertRaises(Exception) as ctx:
            self.journal.generate("independent test writer", "test", budget)
        self.assertIn("cap", str(ctx.exception))
        self.assertEqual(self.provider.opener.open.call_count, 5)



    def test_test_writer_receives_real_allowlist(self):
        self.provider.opener.open.return_value = response()
        self.journal.generate("independent test writer", "test", Budget(50000, 300))
        req = self.provider.opener.open.call_args.args[0]
        prompt = json.loads(req.data)["contents"][0]["parts"][0]["text"]
        self.assertIn(", ".join(sorted(TEST_IMPORTS)), prompt)
        self.assertIn("Do not import os, sys, pathlib, tempfile, shutil", prompt)


class ContextTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.source = self.root / "src/click"
        self.source.mkdir(parents=True)

    def test_constructor_and_inherited_constructor_retrieved(self):
        path = self.source / "core.py"
        path.write_text("class Parameter:\n    def __init__(self, value=None):\n        self.value = value\n\nclass Argument(Parameter):\n    def __init__(self, **attrs):\n        super().__init__(**attrs)\n\nclass Option(Parameter):\n    def __init__(self, **attrs):\n        super().__init__(**attrs)\n")
        context = "Source\nSpecification: " + json.dumps({
            "title": "Add strict validation to Argument and Option",
            "requirements": ["Argument and Option accept strict_non_empty"]
        })
        expanded = constructor_context(self.root, context)
        inventory, text = numbered_source(self.root, expanded)
        self.assertEqual(len(inventory), 3)
        self.assertIn("def __init__(self, value=None)", text)
        self.assertIn("super().__init__(**attrs)", text)

    def test_missing_or_invalid_spec_is_unchanged(self):
        for text in ("source", "source\nSpecification: not json"):
            self.assertEqual(constructor_context(self.root, text), text)

    def test_exact_review_ids_required(self):
        result = schema("independent novelty and diversity reviewer",
                        'Evidence inventory: {"E1": {"path":"a"}, "E2": {"path":"b"}}')
        ids = result["properties"]["citation_ids"]
        self.assertEqual(ids["minItems"], 1)
        self.assertEqual(ids["items"]["enum"], ["E1", "E2"])

    def test_indexed_ids_constrained(self):
        result = schema("reference developer",
                        "[S2: src/click/core.py]\n[S9: src/click/types.py]\nrange_edits")
        edits = result["properties"]["range_edits"]
        self.assertEqual(edits["minItems"], 1)
        self.assertEqual(edits["items"]["properties"]["source"]["enum"], ["S2", "S9"])

    def test_repair_reads_only_api_errors(self):
        folder = self.root/"output/candidates/1-1/validation-0"
        verifier = folder/"oracle/run/trial/verifier"
        verifier.mkdir(parents=True)
        (folder/"matrix.json").write_text("{}")
        (verifier/"fail_to_pass.log").write_text(
            "test_r1_secret\nassert hidden == 42\n"
            "E TypeError: Choice.__init__() got an unexpected keyword argument 'allow_abbreviation'\n"
            "CODEFORGE_PYTEST {}\n")
        result = repair_context(self.root)
        self.assertIn("Choice.__init__ rejects keyword allow_abbreviation", result)
        self.assertNotIn("hidden", result)
        self.assertNotIn("test_r1_secret", result)
        self.assertEqual(repair_context(None), "")


class StrengthTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.candidate = self.root/"candidate"
        self.old = self.candidate/"validation-1"
        (self.old/"task/solution").mkdir(parents=True)
        (self.old/"task/tests").mkdir(parents=True)
        self.original = "def test_r1_original():\n    assert True\n\ndef test_r2_original():\n    assert True\n"
        self.added = "def test_r1_strength_exact():\n    assert True\n\ndef test_r2_strength_exact():\n    assert True\n"
        (self.old/"task/solution/reference.patch").write_text("reference")
        (self.old/"task/tests/test_feature.py").write_text(self.original)
        self.spec = Spec.model_validate({"title": "New opt-in behavior", "family": "Business rules",
            "difficulty": "easy", "requirements": ["First required behavior", "Second required behavior"]})
        ids = ["test_feature.py::test_r1_original", "test_feature.py::test_r2_original"]
        self.nop = {"reward": 0.0, "regression": {"failed": []}, "feature": {"ids": ids, "failed": ids, "passed": []}}
        self.oracle = {"reward": 1.0, "regression": {"failed": []}, "feature": {"ids": ids, "failed": [], "passed": ids}}
        (self.old/"matrix.json").write_text(json.dumps({"nop": self.nop, "oracle": self.oracle}))
        self.mutants = [{"fingerprint": str(i), "patch": f"mutant{i}", "killed": i!=1,
                         "trial": {"reward": 1.0 if i==1 else .5, "regression": {"failed": []},
                                   "feature": {"invalid": [], "skipped": []}}} for i in (1,2,3)]
        (self.old/"mutation-evidence.json").write_text(json.dumps(self.mutants))

    def test_strength_preserves_reference_tests_and_mutants(self):
        with patch("gemini_strength.factory.independent_tests", return_value=(self.added, [])) as writer, \
             patch("gemini_strength.factory.write_task", return_value={"hash": "test"}) as package, \
             patch("gemini_strength.factory.validate_matrix", return_value=(self.nop, self.oracle)), \
             patch("gemini_strength.factory.validate_strength", return_value=([], self.mutants)) as validate:
            task, record = strengthen_candidate(self.root, self.candidate, object(), Budget(50000, 300),
                                               self.spec, "context", {})
        self.assertTrue((self.candidate/"strength-before/validation-1/task/tests/test_feature.py").is_file())
        self.assertEqual(task, self.candidate/"validation-1/task")
        self.assertEqual(package.call_args.args[3], "reference")
        self.assertIn(self.original.strip(), package.call_args.args[4])
        self.assertIn(self.added.strip(), package.call_args.args[4])
        self.assertEqual(validate.call_args.args[8], ["mutant1","mutant2","mutant3"])
        self.assertNotIn("mutant1", writer.call_args.args[4])
        self.assertFalse(record["first_matrix_passed"])
        self.assertTrue(record["repairs"][-1]["retained_original_mutants"])

    def test_strength_rejects_regression_breaking_mutant(self):
        self.mutants[0]["trial"]["regression"]["failed"] = ["regression"]
        (self.old/"mutation-evidence.json").write_text(json.dumps(self.mutants))
        with patch("gemini_strength.factory.independent_tests") as writer:
            with self.assertRaisesRegex(ValueError, "not a clean"):
                strengthen_candidate(self.root, self.candidate, object(), Budget(50000,300),
                                     self.spec, "context", {})
        writer.assert_not_called()

    def test_strength_refuses_duplicate_test_names(self):
        with patch("gemini_strength.factory.independent_tests", return_value=(self.original, [])):
            with self.assertRaises(ValueError):
                strengthen_candidate(self.root, self.candidate, object(), Budget(50000,300),
                                     self.spec, "context", {})
        self.assertTrue(self.old.is_dir())

    def test_strength_rejects_matrix_failure(self):
        with patch("gemini_strength.factory.independent_tests", return_value=(self.added, [])), \
             patch("gemini_strength.factory.write_task", return_value={}), \
             patch("gemini_strength.factory.validate_matrix", return_value=(self.nop, self.nop)), \
             patch("gemini_strength.factory.validate_strength") as validate:
            with self.assertRaisesRegex(ValueError, "full NOP/Oracle"):
                strengthen_candidate(self.root, self.candidate, object(), Budget(50000,300),
                                     self.spec, "context", {})
        validate.assert_not_called()


    def test_strength_regenerates_policy_rejection_once(self):
        with patch("gemini_strength.factory.independent_tests",
                   side_effect=[ValueError("Feature tests import an unsupported module"),
                                (self.added, [])]) as writer, \
             patch("gemini_strength.factory.write_task", return_value={"hash": "test"}), \
             patch("gemini_strength.factory.validate_matrix", return_value=(self.nop, self.oracle)), \
             patch("gemini_strength.factory.validate_strength", return_value=([], self.mutants)):
            strengthen_candidate(self.root, self.candidate, object(), Budget(50000, 300),
                                 self.spec, "context", {})
        self.assertEqual(writer.call_count, 2)
        feedback = writer.call_args.args[4]
        self.assertIn(", ".join(sorted(TEST_IMPORTS)), feedback)
        self.assertIn("Feature tests import an unsupported module", feedback)

    def test_strength_repeated_policy_rejection_stops(self):
        with patch("gemini_strength.factory.independent_tests",
                   side_effect=ValueError("Feature tests import an unsupported module")) as writer, \
             patch("gemini_strength.factory.write_task") as package:
            with self.assertRaisesRegex(ValueError, "unsupported module"):
                strengthen_candidate(self.root, self.candidate, object(), Budget(50000, 300),
                                     self.spec, "context", {})
        self.assertEqual(writer.call_count, 2)
        package.assert_not_called()
        self.assertTrue(self.old.is_dir())



class FocusedRecoveryTests(unittest.TestCase):
    def test_recover_only_never_starts_fresh_generation(self):
        with TemporaryDirectory() as tmp:
            work = Path(tmp)
            argv = ["gemini_generate.py", "--confirmed-free-tier", "--repair-from",
                    str(work/"previous"), "--recover-only", "--cap", "8"]
            for verified in (0, 1):
                with patch("sys.argv", argv), \
                     patch.dict("os.environ", {"GEMINI_API_KEY": "synthetic-test-key"}), \
                     patch("gemini_generate.os.umask"), \
                     patch("gemini_generate.sqlite3.connect"), \
                     patch("gemini_generate.tempfile.mkdtemp", return_value=tmp), \
                     patch("gemini_generate.GeminiProvider") as provider, \
                     patch("gemini_generate.install_context_retrieval"), \
                     patch("gemini_generate.install_strength_repair"), \
                     patch("gemini_generate.recover_strength_checkpoints", return_value=[]) as recover, \
                     patch("gemini_generate.generate") as generate, \
                     patch("gemini_generate.report", return_value={"verified": verified,
                           "tasks": [], "attempts": [], "fixtureOnly": False,
                           "fivePackageGate": False}):
                    provider.return_value.attempts = []
                    self.assertEqual(main(), 0 if verified else 2)
                    self.assertEqual(recover.call_args.kwargs["max_tasks"], 1)
                    generate.assert_not_called()



if __name__ == "__main__":
    unittest.main()
