"""Offline tests for staged multi-repair and checkpoint continuation."""
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

from codeforge.budget import Budget
from codeforge.contracts import Spec
from gemini_generate import verified_checkpoint
from gemini_matrix import build_candidate, normalize_tests, reference_with_truncation_retry
from codeforge.provider import ProviderFailure

MODEL = "gemini-3.5-flash-lite"


class MatrixTests(unittest.TestCase):
    def test_test_then_reference_repair_preserves_prior_matrix(self):
        spec = Spec.model_validate({"title": "New opt-in behavior", "family": "Business rules",
                                    "difficulty": "easy", "requirements": ["First required behavior", "Second required behavior"]})
        test_source = "def test_r1_first():\n    assert True\n\ndef test_r2_second():\n    assert True\n"
        ids = ["test_feature.py::test_r1_first", "test_feature.py::test_r2_second"]
        trace = [{"requirement": i, "text": spec.requirements[i-1], "tests": [name]} for i,name in enumerate(ids,1)]
        def trial(reward, passed, failed):
            return {"reward": reward, "feature": {"ids": ids, "passed": passed, "failed": failed},
                    "regression": {"failed": []}}
        nop = trial(0.0, [], ids)
        oracle = trial(1.0, ids, [])
        half = trial(.5, ids[:1], ids[1:])
        provider = MagicMock()
        provider.generate.return_value = {"variants": [{}, {}, {}]}
        with TemporaryDirectory() as tmp, \
             patch("gemini_matrix.factory.reference", side_effect=["initial patch", "repaired patch"]) as reference, \
             patch("gemini_matrix.factory.validate_patch"), \
             patch("gemini_matrix.factory.independent_tests", return_value=(test_source, trace)) as tests, \
             patch("gemini_matrix.factory.write_task", return_value={"hash": "fixture"}), \
             patch("gemini_matrix.factory.validate_matrix", side_effect=[(half,oracle),(nop,half),(nop,oracle)]) as matrix, \
             patch("gemini_matrix.factory.numbered_source", return_value=({}, "")), \
             patch("gemini_matrix.factory.mutation_patches", return_value=["a","b","c"]), \
             patch("gemini_matrix.factory.validate_strength", return_value=([], [])):
            root = Path(tmp)
            candidate = root/"candidate"
            candidate.mkdir()
            _, record = build_candidate(root,candidate,provider,Budget(100000,300),spec,"context",{})
            self.assertEqual([r["target"] for r in record["repairs"]], ["tests", "reference"])
            self.assertEqual(record["validation_dir"], "validation-1")
            self.assertTrue((candidate/"validation-0/matrix.json").is_file())
            self.assertTrue((candidate/"matrix-before-2/matrix.json").is_file())
            self.assertEqual(json.loads((candidate/"validation-1/mutation-proposals.json").read_text()),["a","b","c"])
            self.assertEqual(matrix.call_count,3)
            self.assertEqual(tests.call_count,2)
            self.assertEqual(reference.call_count,2)
            self.assertNotIn("repaired patch", tests.call_args.args[4])

    def test_truncation_retries_only_one_logical_reference_request(self):
        provider = MagicMock()
        provider.pending = False
        provider.usage = [{"response_status":"MAX_TOKENS"}]
        with patch("gemini_matrix.factory.reference", side_effect=[
                ProviderFailure("provider_invalid_response"), "complete patch"]) as ref:
            self.assertEqual(reference_with_truncation_retry(provider,Budget(10000,30),
                "context","",Path("/unused")), "complete patch")
            self.assertEqual(ref.call_count,2)
            self.assertIn("truncated",ref.call_args.args[3])
        provider.pending = True
        with patch("gemini_matrix.factory.reference",side_effect=ProviderFailure("provider_invalid_response")) as ref:
            with self.assertRaises(ProviderFailure):
                reference_with_truncation_retry(provider,Budget(10000,30),"context","",Path("/unused"))
            self.assertEqual(ref.call_count,1)

    def test_normalization_preserves_source_and_trace(self):
        source = ("import click\n\ndef test_r1_convert():\n"
                  "    result = click.Path().convert('a.txt', None, None)\n"
                  "    assert result == 'a.txt'\n\ndef test_r2_other():\n    assert True\n")
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            code, trace, record = normalize_tests(root,source,[],["First behavior","Second behavior"],"initial")
            self.assertIn("except click.BadParameter",code)
            self.assertEqual((root/record["original_source"]).read_text(),source)
            self.assertEqual(len(trace),2)
            self.assertTrue((root/"test-normalization-initial.json").is_file())


class CheckpointTests(unittest.TestCase):
    def test_verified_checkpoint_retains_unpriced_free_tier_usage(self):
        usage = [{"model": MODEL, "total_tokens": 100, "cost_usd": None,
                  "cost_basis": "operator_confirmed_free_tier"}]
        with patch("gemini_generate.load_manifest", return_value={"model":MODEL,"accepted":[{}]}), \
             patch("gemini_generate.report", return_value={"verified":1}), \
             patch("gemini_generate.recover_usage", return_value=usage):
            self.assertEqual(verified_checkpoint(Path("/unused"),MODEL),usage)
            usage[0]["cost_usd"] = .01
            with self.assertRaises(ValueError):
                verified_checkpoint(Path("/unused"),MODEL)

    def test_unverified_checkpoint_is_rejected_before_usage(self):
        with patch("gemini_generate.load_manifest", return_value={"model":MODEL,"accepted":[{}]}), \
             patch("gemini_generate.report", return_value={"verified":0}), \
             patch("gemini_generate.recover_usage") as usage:
            with self.assertRaisesRegex(ValueError,"must verify"):
                verified_checkpoint(Path("/unused"),MODEL)
            usage.assert_not_called()


if __name__ == "__main__":
    unittest.main()
