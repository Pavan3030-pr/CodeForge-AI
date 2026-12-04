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
import secure_backup
import artifact_backup
import verify_deployment
import zipfile
import subprocess
import shutil
import sqlite3
import fcntl
import os


class ReleaseTests(unittest.TestCase):

    def test_runtime_listener_audit_fails_closed(self):
        valid = "LISTEN 0 128 127.0.0.1:8000 0.0.0.0:*\nLISTEN 0 511 0.0.0.0:443 0.0.0.0:*"
        self.assertEqual(host.listener_checks(valid), {"loopbackApiOnly": True, "noDockerTcpListener": True})
        for address in ("0.0.0.0", "*", "[::]", "[::1]", "10.0.0.1"):
            self.assertFalse(host.listener_checks(valid + "\nLISTEN 0 128 " + address + ":8000 0.0.0.0:*")["loopbackApiOnly"])
        for port in (2375, 2376):
            self.assertFalse(host.listener_checks(valid + f"\nLISTEN 0 128 *:{port} *:*")["noDockerTcpListener"])
        for invalid in (None, "unexpected output", "LISTEN 0 128 *:bad *:*", "LISTEN 0 128 *:99999 *:*"):
            self.assertFalse(any(host.listener_checks(invalid).values()))
        self.assertFalse(host.listener_checks("")["loopbackApiOnly"])

    def test_runtime_unit_audit_and_unprivileged_failure(self):
        valid = "\n".join(f"{k}={v}" for k, v in host.RUNTIME_PROPERTIES.items())
        self.assertTrue(host.unit_checks(valid))
        for invalid in (None, "", valid.replace("strict", "no"), valid + "\nUser=root", valid + "\nExtra=yes"):
            self.assertFalse(host.unit_checks(invalid))
        with patch.object(host.os, "geteuid", return_value=1000), patch.object(host, "audit_output") as command:
            self.assertFalse(host.runtime_security()["runtimeSecurityPassed"])
            command.assert_not_called()

    def test_runtime_credential_file_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "secret"
            path.write_text("must never be read")
            path.chmod(0o600)
            # Tests run on non-root runners: simulate only the ownership fields.
            real = path.lstat()
            from types import SimpleNamespace
            fake = SimpleNamespace(st_mode=real.st_mode, st_uid=0, st_gid=42, st_nlink=1)
            with patch.object(Path, "lstat", return_value=fake):
                self.assertTrue(host.root_file(path, {0o600}))
                self.assertFalse(host.root_file(path, {0o640}))
                self.assertFalse(host.root_file(path, {0o600}, 99))
                fake.st_nlink = 2
                self.assertFalse(host.root_file(path, {0o600}))
                fake.st_nlink = 1
                fake.st_uid = 1000
                self.assertFalse(host.root_file(path, {0o600}))
            link = Path(tmp) / "link"
            link.symlink_to(path)
            self.assertFalse(host.root_file(link, {0o600}))

    def test_runtime_security_aggregates_checks_without_output(self):
        from types import SimpleNamespace
        unit = "\n".join(f"{k}={v}" for k, v in host.RUNTIME_PROPERTIES.items())
        listeners = "LISTEN 0 128 127.0.0.1:8000 0.0.0.0:*"
        with patch.object(host.platform, "system", return_value="Linux"), \
             patch.object(host.os, "geteuid", return_value=0), \
             patch.object(host, "root_directory", return_value=True), \
             patch.object(host, "root_file", return_value=True) as file_check, \
             patch.object(host.grp, "getgrnam", return_value=SimpleNamespace(gr_gid=42)), \
             patch.object(host, "audit_output", side_effect=[listeners, unit]) as output:
            report = host.runtime_security()
            self.assertTrue(report["runtimeSecurityPassed"])
            self.assertEqual(file_check.call_count, 3)
            self.assertEqual(output.call_count, 2)
            self.assertNotIn(listeners, json.dumps(report))
            self.assertNotIn(unit, json.dumps(report))
        with patch.object(host.subprocess, "run", side_effect=subprocess.TimeoutExpired("ss", 5)):
            self.assertIsNone(host.audit_output(["ss", "-H", "-ltn"]))
        with patch.object(host.subprocess, "run", return_value=SimpleNamespace(returncode=1, stdout="secret")):
            self.assertIsNone(host.audit_output(["ss"]))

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

    @unittest.skipUnless(shutil.which("age") and shutil.which("age-keygen"),"age CLI required")
    def test_encrypted_database_backup_and_restore(self):
        from codeforge.store import Store
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            identity=root/"identity"
            subprocess.run(["age-keygen","-o",str(identity)],check=True,capture_output=True)
            identity.chmod(0o600)
            recipient=subprocess.check_output(["age-keygen","-y",str(identity)],text=True).strip()
            source=root/"db"
            store=Store(source)
            store.create("a")
            store.update("a",status="completed",evidence={"private":"secret-fixture"})
            source.chmod(0o600)
            for suffix in ("-wal","-shm"):
                sidecar=source.with_name(source.name+suffix)
                if sidecar.exists(): sidecar.chmod(0o600)
            encrypted=root/"backup.age"
            secure_backup.encrypt(source,encrypted,recipient)
            self.assertEqual(encrypted.stat().st_mode&0o777,0o600)
            self.assertNotIn(b"secret-fixture",encrypted.read_bytes())
            original=encrypted.read_bytes()
            with self.assertRaises(FileExistsError): secure_backup.encrypt(source,encrypted,recipient)
            self.assertEqual(encrypted.read_bytes(),original)
            restored=root/"restored"
            secure_backup.restore(encrypted,restored,identity)
            self.assertEqual(Store(restored).read("a")[1],{"private":"secret-fixture"})
            tampered=root/"tampered.age"
            tampered.write_bytes(original[:-10])
            tampered.chmod(0o600)
            with self.assertRaises(subprocess.CalledProcessError): secure_backup.restore(tampered,root/"bad",identity)
            self.assertFalse((root/"bad").exists())
            identity.chmod(0o644)
            with self.assertRaises(ValueError): secure_backup.restore(encrypted,root/"unsafe",identity)
            with self.assertRaises(ValueError): secure_backup.encrypt(source,root/"bad.age","invalid")

    @unittest.skipUnless(shutil.which("age") and shutil.which("age-keygen"),"age CLI required")
    def test_encrypted_artifact_backup_and_restore(self):
        with tempfile.TemporaryDirectory() as tmp:
            state=Path(tmp)
            root=state/"competition-runs"
            root.mkdir(mode=0o700)
            run=root/("a"*32)
            run.mkdir(mode=0o700)
            (run/"manifest.json").write_text("private-evidence-fixture")
            (run/"solve.sh").write_text("#!/bin/sh\ntrue\n")
            (run/"solve.sh").chmod(0o700)
            identity=state/"identity"
            subprocess.run(["age-keygen","-o",str(identity)],check=True,capture_output=True)
            identity.chmod(0o600)
            recipient=subprocess.check_output(["age-keygen","-y",str(identity)],text=True).strip()
            destination=state/"artifacts.age"
            artifact_backup.encrypt(state,destination,recipient)
            self.assertNotIn(b"private-evidence-fixture",destination.read_bytes())
            restored=state/"restored"
            artifact_backup.restore(destination,restored,identity)
            self.assertEqual((restored/run.name/"manifest.json").read_text(),"private-evidence-fixture")
            self.assertEqual((restored/run.name/"manifest.json").stat().st_mode&0o777,0o600)
            self.assertEqual((restored/run.name/"solve.sh").stat().st_mode&0o777,0o700)
            with self.assertRaises(FileExistsError): artifact_backup.restore(destination,restored,identity)
            with self.assertRaises(FileExistsError): artifact_backup.encrypt(state,destination,recipient)
            corrupt=state/"corrupt.age"
            corrupt.write_bytes(destination.read_bytes()[:-10])
            corrupt.chmod(0o600)
            with self.assertRaises(subprocess.CalledProcessError): artifact_backup.restore(corrupt,state/"bad",identity)
            self.assertFalse((state/"bad").exists())
            (run/"link").symlink_to(identity)
            with self.assertRaises(ValueError): artifact_backup.encrypt(state,state/"unsafe.age",recipient)
            self.assertFalse((state/"unsafe.age").exists())

    def test_artifact_archive_rejects_traversal_duplicate_and_special(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for name in ("../escape","/absolute","a"*32+"/../escape","wrong/data"):
                archive=root/"bad.zip"
                with zipfile.ZipFile(archive,"w") as z:
                    z.writestr(name,"bad")
                target=root/"target"
                target.mkdir(exist_ok=True)
                with self.assertRaises(ValueError): artifact_backup.unpack(archive,target)
                self.assertEqual(list(target.iterdir()),[])
            archive=root/"bad.zip"
            with zipfile.ZipFile(archive,"w") as z:
                info=zipfile.ZipInfo("a"*32+"/link")
                info.create_system=3
                info.external_attr=0o120777<<16
                z.writestr(info,"../outside")
            with self.assertRaises(ValueError): artifact_backup.unpack(archive,target)
            with zipfile.ZipFile(archive,"w") as z:
                z.writestr("a"*32+"/large","12345")
            with patch.object(artifact_backup,"MAX_BYTES",4):
                with self.assertRaises(ValueError): artifact_backup.unpack(archive,target)

    def test_security_preflight_refuses_unsafe_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            self.assertTrue(host.private_state(root))
            db=root/"runs.sqlite3"
            db.touch(mode=0o600)
            db.chmod(0o600)
            self.assertTrue(host.private_state(root))
            db.chmod(0o644)
            self.assertFalse(host.private_state(root))
            db.chmod(0o600)
            os.link(db,root/"linked")
            self.assertFalse(host.private_state(root))
            (root/"linked").unlink()
            (root/"competition-runs").symlink_to(root,target_is_directory=True)
            self.assertFalse(host.private_state(root))
            (root/"competition-runs").unlink()
            root.chmod(0o755)
            self.assertFalse(host.private_state(root))
            root.chmod(0o700)
            with patch.object(host.shutil,"which",return_value="/usr/bin/age"):
                report=host.security_preflight(root)
            self.assertTrue(report["localChecksPassed"])
            self.assertTrue(all(v=="not_verified" for v in report["externalChecks"].values()))

    def test_deployment_origin_validation(self):
        self.assertEqual(verify_deployment.endpoint("https://example.com"),("example.com",443,"https://example.com"))
        for origin in ("http://example.com","https://user:pass@example.com","https://example.com/path","https://example.com?x=1","https://example.com/#secret"):
            with self.assertRaises(ValueError): verify_deployment.endpoint(origin)

    def test_paths(self):
        for name in ("../secret", "/etc/passwd", "frontend/dist/../secret",
                     "frontend/dist/.env", "frontend/dist/a\\b", "backend/.env",
                     "backend/codeforge/private.txt"):
            self.assertFalse(bundle.allowed(name), name)
        self.assertTrue(bundle.allowed("frontend/dist/assets/index.js"))
        self.assertTrue(bundle.allowed("backend/codeforge/provider.py"))
        self.assertTrue(bundle.allowed("backend/scripts/replay_universal.py"))
        self.assertTrue(bundle.allowed("backend/scripts/curate_dataset.py"))
        self.assertFalse(bundle.allowed("backend/scripts/private.json"))
        self.assertTrue(bundle.allowed("backend/sandbox/runner.py"))
        self.assertTrue(bundle.allowed("backend/sandbox/adapters/Dockerfile"))
        self.assertFalse(bundle.allowed("backend/sandbox/private.json"))

    def test_manifest_and_tampering(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "release.zip"
            files = {name: b"fixture" for name in (
                "backend/codeforge/api.py", "backend/requirements-harbor.lock",
                "backend/scripts/replay_universal.py", "backend/scripts/curate_dataset.py", "backend/scripts/benchmark_universal.py",
                "backend/sandbox/Dockerfile", "backend/sandbox/runner.py",
                "backend/sandbox/adapters/Dockerfile", "backend/sandbox/adapters/runner.py",
                "deploy/start_backend.py", "deploy/host_preflight.py", "deploy/purge_run.py", "deploy/secure_backup.py", "deploy/artifact_backup.py", "deploy/verify_deployment.py",
                "deploy/systemd/codeforge.service", "deploy/monitor.py", "deploy/restore_drill.py", "deploy/systemd/codeforge-monitor.service", "deploy/systemd/codeforge-monitor.timer", "deploy/nginx/codeforge.conf.example")}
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
                    releases=Path(tmp)/"tampered-releases"
                    releases.mkdir(mode=0o700)
                    with self.assertRaises(ValueError):
                        bundle.stage(p,releases,m["commit"])
                    self.assertEqual(list(releases.iterdir()),[])
                else:
                    self.assertEqual(bundle.verify(p), m)
                    releases=Path(tmp)/"releases"
                    releases.mkdir(mode=0o700)
                    with self.assertRaisesRegex(ValueError,"Unexpected release commit"):
                        bundle.stage(p,releases,"b"*40)
                    self.assertEqual(list(releases.iterdir()),[])
                    self.assertEqual(bundle.stage(p,releases,m["commit"]),m)
                    staged=releases/m["commit"]
                    self.assertEqual((staged/"frontend/dist/index.html").read_bytes(),files["frontend/dist/index.html"])
                    self.assertEqual(json.loads((staged/bundle.MANIFEST).read_text()),m)
                    self.assertEqual(bundle.verify_staged(staged,m),m)
                    entry=staged/"frontend/dist/index.html"
                    content=entry.read_bytes()
                    entry.write_bytes(b"changed")
                    with self.assertRaisesRegex(ValueError,"checksum"):
                        bundle.verify_staged(staged,m)
                    entry.write_bytes(content)
                    extra=staged/"unexpected"
                    extra.symlink_to(entry)
                    with self.assertRaises(ValueError):
                        bundle.verify_staged(staged,m)
                    extra.unlink()
                    extra.write_bytes(b"extra")
                    with self.assertRaises(ValueError):
                        bundle.verify_staged(staged,m)
                    extra.unlink()
                    entry.unlink()
                    with self.assertRaisesRegex(ValueError,"Missing"):
                        bundle.verify_staged(staged,m)
                    entry.write_bytes(content)
                    self.assertEqual(bundle.verify_staged(staged,m),m)
                    with self.assertRaises(FileExistsError):
                        bundle.stage(p,releases,m["commit"])
                    releases.chmod(0o777)
                    with self.assertRaisesRegex(ValueError,"Release parent"):
                        bundle.stage(p,releases,m["commit"])
                    releases.chmod(0o700)

    def test_preflight_memory_accounts_for_nominal_vm_reservations(self):
        for measured,expected in ((4042772480,True),(host.MIN_USABLE_MEMORY,True),(host.MIN_USABLE_MEMORY-1,False)):
            with patch.object(host,"command",return_value=True), \
                 patch.object(host,"memory_bytes",return_value=measured):
                report=host.inspect(Path("/nonexistent"))
            self.assertEqual(report["checks"]["memoryAtLeast3584MiB"],expected)
            self.assertEqual(report["usableMemoryBytes"],measured)
            self.assertEqual(report["minimumUsableMemoryBytes"],host.MIN_USABLE_MEMORY)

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
