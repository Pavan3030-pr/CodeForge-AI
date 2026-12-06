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
from gemini_generate import GeminiProvider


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


if __name__ == "__main__":
    unittest.main()
