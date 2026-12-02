"""Credential-free release artifact and host-preflight regression checks."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import host_preflight as host
import release_bundle as bundle
import purge_run
import sqlite3
import fcntl
import os


class ReleaseTests(unittest.TestCase):
    def test_offline_purge_is_explicit_and_scoped(self):
        with tempfile.TemporaryDirectory() as tmp:
            state=Path(tmp)
            ident="a"*32
            other="b"*32
            db=state/"runs.sqlite3"
            with sqlite3.connect(db) as con:
                con.execute("CREATE TABLE runs(id TEXT PRIMARY KEY,state TEXT,evidence TEXT)")
                con.executemany("INSERT INTO runs VALUES (?,?,NULL)",[(ident,json.dumps({"status":"failed"})),(other,json.dumps({"status":"running"}))])
            db.chmod(0o600)
            root=state/"competition-runs"
            root.mkdir(mode=0o700)
            for key in (ident,other):
                (root/key).mkdir(parents=True)
                (root/key/"data").write_text("fixture")
            self.assertFalse(purge_run.purge(state,ident)["applied"])
            outside=state/"private-outside"
            outside.write_text("keep me")
            sidecar=state/"runs.sqlite3-wal"
            sidecar.symlink_to(outside)
            with self.assertRaises(ValueError): purge_run.purge(state,ident,True)
            sidecar.unlink()
            (root/ident/"external").symlink_to(outside)
            db.chmod(0o644)
            with self.assertRaises(ValueError): purge_run.purge(state,ident,True)
            db.chmod(0o600)
            self.assertTrue(outside.exists())
            self.assertTrue((root/ident/"data").exists())
            with self.assertRaises(ValueError): purge_run.purge(state,other,True)
            fd=os.open(state/".codeforge-worker.lock",os.O_RDWR)
            try:
                fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
                with self.assertRaises(BlockingIOError): purge_run.purge(state,ident,True)
            finally:
                os.close(fd)
            self.assertTrue(purge_run.purge(state,ident,True)["applied"])
            self.assertFalse((root/ident).exists())
            self.assertEqual(outside.read_text(),"keep me")
            self.assertTrue((root/other/"data").exists())
            with sqlite3.connect(db) as con:
                self.assertEqual(con.execute("SELECT id FROM runs").fetchall(),[(other,)])
            with self.assertRaises(ValueError): purge_run.purge(state,"../secret",True)

    def test_paths(self):
        for name in ("../secret", "/etc/passwd", "frontend/dist/../secret",
                     "frontend/dist/.env", "frontend/dist/a\\b", "backend/.env",
                     "backend/codeforge/private.txt"):
            self.assertFalse(bundle.allowed(name), name)
        self.assertTrue(bundle.allowed("frontend/dist/assets/index.js"))
        self.assertTrue(bundle.allowed("backend/codeforge/provider.py"))

    def test_manifest_and_tampering(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "release.zip"
            files = {name: b"fixture" for name in (
                "backend/codeforge/api.py", "backend/requirements-harbor.lock",
                "deploy/start_backend.py", "deploy/host_preflight.py", "deploy/purge_run.py",
                "deploy/systemd/codeforge.service", "deploy/nginx/codeforge.conf.example")}
            files["frontend/dist/index.html"] = b'<div data-prerendered="landing"></div>'
            m = {"schema": 1, "commit": "a"*40,
                 "files": {n: hashlib.sha256(v).hexdigest() for n, v in files.items()}}
            for corrupt in (False, True):
                with ZipFile(p, "w") as z:
                    for name, data in files.items():
                        z.writestr(name, b"changed" if corrupt and name.endswith("api.py") else data)
                    z.writestr(bundle.MANIFEST, json.dumps(m))
                if corrupt:
                    with self.assertRaisesRegex(ValueError, "checksum"):
                        bundle.verify(p)
                else:
                    self.assertEqual(bundle.verify(p), m)

    def test_preflight_missing_prerequisites_and_provider(self):
        with patch.object(host, "command", return_value=False), \
             patch.object(host, "package_version", return_value=""), \
             patch.object(host, "memory_bytes", return_value=0), \
             patch.object(host, "storage", return_value=False), \
             patch.dict(host.os.environ, {"CODEFORGE_AI_KEY": ""}):
            report = host.inspect(Path("/nonexistent"))
        self.assertFalse(report["hostReady"])
        self.assertFalse(report["providerConfigured"])
        self.assertEqual(report["providerConnectivity"], "not_checked")
        self.assertFalse(report["checks"]["dockerDaemon"])
        self.assertFalse(report["checks"]["stateWritableAnd20GiBFree"])


if __name__ == "__main__":
    unittest.main()
