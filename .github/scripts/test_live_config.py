"""Exercise the exact live preflight executable without real credentials or HTTP calls."""
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

CHECK = Path(__file__).with_name("check_live_config.py")
KEYS = ("CODEFORGE_AI_KEY", "CODEFORGE_REVIEW_KEY", "CODEFORGE_SOLVER_KEY_A", "CODEFORGE_SOLVER_KEY_B")

def fixture():
    return {
        "GENERATION_TOKENS": "500000", "SOLVER_TOKENS": "30000", "REVIEW_TOKENS": "100000",
        "CODEFORGE_AI_ENDPOINT": "https://openrouter.ai/api/v1/chat/completions",
        "CODEFORGE_REVIEW_ENDPOINT": "https://openrouter.ai/api/v1/chat/completions",
        "CODEFORGE_AI_MODEL": "qwen/qwen3-coder:free", "CODEFORGE_REVIEW_MODEL": "openai/gpt-oss-120b:free",
        "CODEFORGE_SOLVER_MODELS": json.dumps([
            {"id": "a", "endpoint": "https://openrouter.ai/api/v1/chat/completions", "model": "particle-ai/particle-1:free", "key_env": KEYS[2]},
            {"id": "b", "endpoint": "https://openrouter.ai/api/v1/chat/completions", "model": "meta-llama/llama-3.3-70b-instruct:free", "key_env": KEYS[3]},
        ]),
        **{name + "_PRESENT": "true" for name in KEYS},
    }

class ConfigurationTests(unittest.TestCase):
    def check(self, config, expected=None):
        # Do not inherit provider credentials or other workflow configuration.
        env = {"PATH": os.environ.get("PATH", ""), **config}
        result = subprocess.run([sys.executable, str(CHECK)], env=env,
                                capture_output=True, text=True, timeout=5)
        output = result.stdout + result.stderr
        if expected is None:
            self.assertEqual(result.returncode, 0, output)
            self.assertIn("LIVE_CONFIGURATION_VALID", output)
        else:
            self.assertNotEqual(result.returncode, 0, output)
            self.assertIn(expected, output)
            self.assertNotIn("LIVE_CONFIGURATION_VALID", output)
            self.assertNotIn("Traceback", output)
        self.assertNotIn("example.invalid", output)

    def test_valid(self):
        self.check(fixture())

    def test_all_missing_keys(self):
        for name in KEYS:
            with self.subTest(name=name):
                self.check({**fixture(), name + "_PRESENT": "false"}, "Missing secret: " + name)

    def test_invalid_token_caps(self):
        for name in ("GENERATION_TOKENS", "SOLVER_TOKENS", "REVIEW_TOKENS"):
            for value in ("999", "500001", "1.5", "NaN", "", "9"*100):
                with self.subTest(name=name, value=value):
                    self.check({**fixture(), name: value}, "Invalid token cap")

    def test_invalid_endpoints(self):
        for endpoint in ("http://example.invalid", "https://user:secret@example.invalid",
                         "https://example.invalid:99999", "https://example.invalid/?token=secret",
                         "https://example.invalid/#secret", "https://", "https://[broken",
                         " https://example.invalid"):
            for name in ("CODEFORGE_AI_ENDPOINT", "CODEFORGE_REVIEW_ENDPOINT"):
                with self.subTest(name=name, endpoint=endpoint):
                    self.check({**fixture(), name: endpoint}, "Invalid or missing HTTPS endpoint")

    def test_model_identity(self):
        self.check({**fixture(), "CODEFORGE_REVIEW_MODEL": "qwen/qwen3-coder:free"}, "Reviewer model must differ")
        self.check({**fixture(), "CODEFORGE_AI_MODEL": " "}, "Invalid or missing model")
        for value in ("openrouter/auto","qwen/qwen3-coder","openrouter/free"):
            self.check({**fixture(),"CODEFORGE_AI_MODEL":value},"Invalid or missing model")

    def test_bad_solver_json(self):
        for raw in ("{bad", "[]", "{}", "[null,null]", "[{},{}]"):
            with self.subTest(raw=raw):
                self.check({**fixture(), "CODEFORGE_SOLVER_MODELS": raw}, "solver")

    def test_solver_fields(self):
        for field, value, expected in (
            ("id", "b", "duplicate solver ID"),
            ("id", "../bad", "duplicate solver ID"),
            ("key_env", KEYS[3], "dedicated solver key"),
            ("key_env", "UNAUTHORIZED", "dedicated solver key"),
            ("endpoint", "http://example.invalid", "Invalid solver HTTPS endpoint"),
            ("endpoint", 123, "Invalid solver HTTPS endpoint"),
            ("model", "meta-llama/llama-3.3-70b-instruct:free", "identities must differ"),
            ("model", None, "Invalid solver model"),
        ):
            with self.subTest(field=field, value=value):
                config = fixture()
                solvers = json.loads(config["CODEFORGE_SOLVER_MODELS"])
                solvers[0][field] = value
                config["CODEFORGE_SOLVER_MODELS"] = json.dumps(solvers)
                self.check(config, expected)

if __name__ == "__main__":
    unittest.main(verbosity=2)
