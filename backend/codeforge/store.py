import json
import sqlite3
import threading
from pathlib import Path
from .contracts import STAGES

class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.lock = threading.Lock()
        with self.connect() as db:
            db.execute("CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, state TEXT NOT NULL, evidence TEXT)")
            for row in db.execute("SELECT id,state FROM runs").fetchall():
                state = json.loads(row[1])
                if state["status"] in {"queued", "running"}:
                    state["status"] = "failed"
                    for s in state["stages"]:
                        if s["status"] in {"running", "pending"}:
                            s["status"] = "failed" if s["status"] == "running" else "skipped"
                            s["detail"] = "Worker restarted before completion"
                    db.execute("UPDATE runs SET state=? WHERE id=?", (json.dumps(state), row[0]))

    def connect(self):
        return sqlite3.connect(self.path, timeout=10)

    def create(self, run_id):
        state = {"runId": run_id, "status": "queued",
                 "stages": [{"name": name, "status": "pending", "detail": "Not started"} for name in STAGES]}
        with self.lock, self.connect() as db:
            db.execute("INSERT INTO runs VALUES (?,?,NULL)", (run_id, json.dumps(state)))

    def read(self, run_id):
        with self.connect() as db:
            row = db.execute("SELECT state,evidence FROM runs WHERE id=?", (run_id,)).fetchone()
        return (json.loads(row[0]), json.loads(row[1]) if row[1] else None) if row else None

    def update(self, run_id, *, status=None, stage=None, evidence=None):
        with self.lock, self.connect() as db:
            row = db.execute("SELECT state FROM runs WHERE id=?", (run_id,)).fetchone()
            state = json.loads(row[0])
            if status:
                state["status"] = status
            if stage:
                name, outcome, detail = stage
                for s in state["stages"]:
                    if s["name"] == name:
                        s.update(status=outcome, detail=detail)
            if status == "failed":
                for s in state["stages"]:
                    if s["status"] in {"running", "pending"}:
                        s.update(status="failed" if s["status"] == "running" else "skipped",
                                 detail="Run stopped before stage completed")
            if evidence is None:
                db.execute("UPDATE runs SET state=? WHERE id=?", (json.dumps(state), run_id))
            else:
                db.execute("UPDATE runs SET state=?, evidence=? WHERE id=?",
                           (json.dumps(state), json.dumps(evidence), run_id))
