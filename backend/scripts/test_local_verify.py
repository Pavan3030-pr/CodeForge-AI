"""Test the local orchestration contract without accessing Docker or AI APIs."""
import json
import os
import subprocess
import unittest
from unittest.mock import patch

import local_verify as verify


class LocalVerificationTests(unittest.TestCase):
    def test_context_and_credentials_are_scoped(self):
        with patch.dict(os.environ, {"CODEFORGE_AI_KEY": "private", "OPENROUTER_API_KEY": "private",
                                    "DOCKER_HOST": "tcp://untrusted.invalid:2375",
                                    "DOCKER_CONTEXT": "old"}, clear=False):
            env = verify.isolated_env("orbstack")
        self.assertEqual(env["DOCKER_CONTEXT"], "orbstack")
        self.assertNotIn("DOCKER_HOST", env)
        self.assertNotIn("CODEFORGE_AI_KEY", env)
        self.assertNotIn("OPENROUTER_API_KEY", env)
        with self.assertRaises(verify.VerificationError):
            verify.isolated_env("../bad")

    def test_context_is_not_inherited_when_unspecified(self):
        with patch.dict(os.environ, {"DOCKER_CONTEXT": "old"}):
            self.assertNotIn("DOCKER_CONTEXT", verify.isolated_env(None))

    def checked(self, args, env, timeout, label):
        self.calls.append(args)
        if args[1:3] == ["context", "show"]:
            return "orbstack"
        if args[1] == "info":
            return json.dumps({"OSType": "linux", "NCPU": 10, "MemTotal": self.memory,
                               "Architecture": "aarch64"})
        if args[1:3] == ["ps", "-q"]:
            return self.active
        if verify.HARBOR_PROBE in args:
            if not self.capable:
                raise verify.VerificationError("kernel unavailable")
            return ""
        if "DOCKER_OFFLINE_NAMESPACE_VERIFIED" in " ".join(args):
            return "DOCKER_OFFLINE_NAMESPACE_VERIFIED"
        return ""

    def setUp(self):
        self.calls = []
        self.active = ""
        self.capable = True
        self.memory = 8 * 1024**3

    def test_incompatible_kernel_stops_before_offline_container(self):
        self.capable = False
        with patch.object(verify, "version", return_value="0.25.0"), \
             patch.object(verify, "checked", side_effect=self.checked):
            with self.assertRaisesRegex(verify.VerificationError, "no-network capability"):
                verify.preflight("orbstack", {}, require_empty=True)
        self.assertFalse(any("--network" in args for args in self.calls))

    def test_existing_projects_are_not_stopped_or_removed(self):
        self.active = "unrelated"
        with patch.object(verify, "version", return_value="0.25.0"), \
             patch.object(verify, "checked", side_effect=self.checked):
            with self.assertRaisesRegex(verify.VerificationError, "running containers"):
                verify.preflight("orbstack", {}, require_empty=True)
        self.assertFalse(any(verify.HARBOR_PROBE in args for args in self.calls))
        self.assertFalse(any("stop" in args or "prune" in args for args in self.calls))

    def test_compatible_runtime_probes_pinned_image_without_network(self):
        with patch.object(verify, "version", return_value="0.25.0"), \
             patch.object(verify, "checked", side_effect=self.checked):
            verify.preflight("orbstack", {}, require_empty=True)
        args = self.calls[-1]
        self.assertEqual(args[args.index("--network")+1], "none")
        self.assertIn(verify.IMAGE, args)
        self.assertIn("ALL", args)
        self.assertIn("no-new-privileges", args)

    def test_nominal_four_gib_vm_with_reserved_memory_still_requires_real_probes(self):
        self.memory = 4042772480
        with patch.object(verify, "version", return_value="0.25.0"), \
             patch.object(verify, "checked", side_effect=self.checked):
            verify.preflight("orbstack", {}, require_empty=True)
        self.assertTrue(any(verify.HARBOR_PROBE in args for args in self.calls))
        self.assertIn("--network", self.calls[-1])

    def test_memory_below_usable_floor_is_rejected(self):
        self.memory = verify.MIN_USABLE_MEMORY - 1
        with patch.object(verify, "version", return_value="0.25.0"), \
             patch.object(verify, "checked", side_effect=self.checked):
            with self.assertRaisesRegex(verify.VerificationError, "3584 MiB"):
                verify.preflight("orbstack", {}, require_empty=True)
        self.assertFalse(any(verify.HARBOR_PROBE in args for args in self.calls))

    def test_wrong_harbor_version_never_invokes_docker(self):
        with patch.object(verify, "version", return_value="0.24.0"), \
             patch.object(verify, "checked") as checked:
            with self.assertRaisesRegex(verify.VerificationError, "0.25.0"):
                verify.preflight("orbstack", {}, require_empty=True)
            checked.assert_not_called()

    def test_command_failure_is_explicit(self):
        with patch.object(verify.subprocess, "run",
                          return_value=subprocess.CompletedProcess(["docker"], 1, "", "failed")):
            with self.assertRaisesRegex(verify.VerificationError, "probe failed"):
                verify.checked(["docker"], {}, 1, "probe")


if __name__ == "__main__":
    unittest.main()
