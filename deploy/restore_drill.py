"""Offline encrypted restore drill. Never restore into active service state."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import secure_backup
import artifact_backup


def verify(database, artifacts, identity, scratch):
    secure_backup.private_directory(scratch)
    # Both restores must succeed in a disposable private directory.
    with tempfile.TemporaryDirectory(prefix="codeforge-drill-", dir=scratch) as tmp:
        root = Path(tmp)
        db_path = secure_backup.restore(database, root / "runs.sqlite3", identity)
        restored = artifact_backup.restore(artifacts, root / "competition-runs", identity)
        with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
            if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise ValueError("Database integrity failed")
            ids = {row[0] for row in db.execute("SELECT id FROM runs")}
        artifact_ids = {p.name for p in restored.iterdir()}
        if not artifact_ids <= ids:
            raise ValueError("Artifact run not present in database backup")
        return {"restoreVerified": True, "databaseRunCount": len(ids),
                "artifactRunCount": len(artifact_ids), "modelCalls": 0,
                "scope": "Encrypted files restored and artifact run IDs matched; does not prove a consistent snapshot time, complete artifact inventory or off-host retention."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--artifacts", type=Path, required=True)
    parser.add_argument("--identity", type=Path, required=True)
    parser.add_argument("--scratch", type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        print(json.dumps(verify(args.database.absolute(), args.artifacts.absolute(),
                                args.identity.absolute(), args.scratch.absolute())))
        return 0
    except Exception:
        print("RESTORE_DRILL_FAILED")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
