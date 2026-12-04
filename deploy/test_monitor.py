"""Credential-free operations tests and real encrypted restore drill."""
from collections import namedtuple
from datetime import datetime, timezone, timedelta
import json
from pathlib import Path
import os
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import monitor
import restore_drill
import secure_backup
import artifact_backup

Disk = namedtuple("Disk", "free")


class MonitorTests(unittest.TestCase):
    def state(self, root):
        db = root / "runs.sqlite3"
        with sqlite3.connect(db) as con:
            con.execute("CREATE TABLE runs(id TEXT PRIMARY KEY,state TEXT,evidence TEXT)")
            con.execute("INSERT INTO runs VALUES(?,?,?)", ("a"*32, json.dumps({
                "status": "running", "updatedAt": datetime.now(timezone.utc).isoformat(),
                "secret": "private-content"}), "private-evidence"))
        db.chmod(0o600)

    def options(self):
        return dict(service=lambda _: True, memory=lambda: 1024**3,
                    disk=lambda _: Disk(20*1024**3))

    def test_history_and_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            self.state(state)
            first = monitor.record_sample(state, **self.options())
            self.assertTrue(first["healthy"])
            bad = {**self.options(), "service": lambda name: name != "nginx.service"}
            self.assertEqual(monitor.record_sample(state, **bad)["transition"], "degraded")
            self.assertEqual(monitor.record_sample(state, **bad)["transition"], "unchanged")
            self.assertEqual(monitor.record_sample(state, **self.options())["transition"], "recovered")
            path = state/"monitor/history.json"
            self.assertEqual(path.stat().st_mode&0o777, 0o600)
            self.assertNotIn("private-content", path.read_text())
            with patch.object(monitor, "HISTORY_LIMIT", 4):
                monitor.record_sample(state, **self.options())
            self.assertEqual(len(json.loads(path.read_text())), 4)
            with sqlite3.connect(state/"runs.sqlite3") as db:
                self.assertEqual(db.execute("SELECT evidence FROM runs").fetchone(), ("private-evidence",))

    def test_staleness_resource_thresholds_and_read_only_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            self.state(state)
            r = monitor.sample(state, **{**self.options(), "now": datetime.now(timezone.utc)+timedelta(hours=4),
                                        "disk": lambda _: Disk(1), "memory": lambda: None})
            self.assertFalse(r["healthy"])
            self.assertEqual(r["staleRecentRuns"], 1)
            self.assertFalse(r["checks"]["diskHeadroom"])
            self.assertFalse(r["checks"]["memoryHeadroom"])
            (state/"runs.sqlite3").unlink()
            self.assertFalse(monitor.sample(state, **self.options())["checks"]["databaseReadable"])

    def test_history_refuses_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            self.state(state)
            monitor.record_sample(state, **self.options())
            path = state/"monitor/history.json"
            path.unlink()
            target = state/"private"
            target.write_text("unchanged")
            path.symlink_to(target)
            with self.assertRaises(ValueError):
                monitor.record_sample(state, **self.options())
            self.assertEqual(target.read_text(), "unchanged")

    @unittest.skipUnless(shutil.which("age") and shutil.which("age-keygen"), "age required")
    def test_encrypted_restore_drill_success_and_mismatched_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            self.state(state)
            identity = state/"identity"
            subprocess.run(["age-keygen","-o",str(identity)],check=True,capture_output=True)
            identity.chmod(0o600)
            recipient = subprocess.check_output(["age-keygen","-y",str(identity)],text=True).strip()
            db = state/"db.age"
            secure_backup.encrypt(state/"runs.sqlite3",db,recipient)
            root = state/"competition-runs"
            root.mkdir(mode=0o700)
            run = root/("a"*32)
            run.mkdir(mode=0o700)
            (run/"manifest.json").write_text("fixture")
            archive = state/"artifacts.age"
            artifact_backup.encrypt(state,archive,recipient)
            result = restore_drill.verify(db,archive,identity,state)
            self.assertTrue(result["restoreVerified"])
            self.assertEqual(result["artifactRunCount"],1)
            self.assertFalse(any(p.name.startswith("codeforge-drill-") for p in state.iterdir()))
            run.rename(root/("b"*32))
            wrong = state/"wrong.age"
            artifact_backup.encrypt(state,wrong,recipient)
            with self.assertRaisesRegex(ValueError,"not present"):
                restore_drill.verify(db,wrong,identity,state)
            self.assertEqual((root/("b"*32)/"manifest.json").read_text(),"fixture")


if __name__ == "__main__":
    unittest.main()
