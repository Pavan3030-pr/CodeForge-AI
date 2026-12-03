import json
import sqlite3
import threading
from pathlib import Path
from datetime import datetime, timezone
from .contracts import STAGES
from .recovery import is_checkpoint

TERMINAL={"completed","failed","cancelled"}
def now():
    return datetime.now(timezone.utc).isoformat()

class Store:
    def __init__(self,path:Path):
        path.parent.mkdir(parents=True,exist_ok=True)
        self.path=path
        self.lock=threading.Lock()
        with self.connect() as db:
            db.execute("CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, state TEXT NOT NULL, evidence TEXT)")
            db.execute("PRAGMA journal_mode=WAL")
            for ident,raw in db.execute("SELECT id,state FROM runs").fetchall():
                state=json.loads(raw)
                if state["status"] in {"queued","running"}:
                    state["status"]="cancelled" if state.get("cancelRequested") else "failed"
                    state["reason"]="Worker restarted before completion; retry creates a new run"
                    self.close_stages(state)
                    state["updatedAt"]=now()
                    db.execute("UPDATE runs SET state=? WHERE id=?",(json.dumps(state),ident))
    def connect(self):
        return sqlite3.connect(self.path,timeout=10)
    @staticmethod
    def close_stages(state):
        for s in state["stages"]:
            if s["status"] in {"running","pending"}:
                s.update(status="failed" if s["status"]=="running" and state["status"]=="failed" else "skipped",
                         detail=state.get("reason","Run stopped before stage completed"))
    def create(self,run_id,config=None,mode="development",retry_of=None):
        state={"runId":run_id,"status":"queued","mode":mode,"config":config,"retryOf":retry_of,
               "cancelRequested":False,"createdAt":now(),"updatedAt":now(),"events":[],
               "stages":[{"name":n,"status":"pending","detail":"Not started"} for n in STAGES]}
        with self.lock,self.connect() as db:
            db.execute("INSERT INTO runs VALUES (?,?,NULL)",(run_id,json.dumps(state)))
    def read(self,run_id):
        with self.connect() as db:
            row=db.execute("SELECT state,evidence FROM runs WHERE id=?",(run_id,)).fetchone()
        return (json.loads(row[0]),json.loads(row[1]) if row[1] else None) if row else None
    def list(self,limit=50):
        with self.connect() as db:
            return [json.loads(r[0]) for r in db.execute("SELECT state FROM runs ORDER BY rowid DESC LIMIT ?",(limit,))]
    def cancel(self,run_id):
        with self.lock,self.connect() as db:
            row=db.execute("SELECT state FROM runs WHERE id=?",(run_id,)).fetchone()
            if not row:
                return None
            state=json.loads(row[0])
            if state["status"] in TERMINAL:
                return state
            state["cancelRequested"]=True
            if state["status"]=="queued":
                state.update(status="cancelled",reason="Cancelled before execution")
                self.close_stages(state)
            state["updatedAt"]=now()
            db.execute("UPDATE runs SET state=? WHERE id=?",(json.dumps(state),run_id))
            return state
    def update(self,run_id,*,status=None,stage=None,evidence=None,reason=None):
        with self.lock,self.connect() as db:
            row=db.execute("SELECT state FROM runs WHERE id=?",(run_id,)).fetchone()
            state=json.loads(row[0])
            if state["status"] in TERMINAL:
                return state
            if status:
                if status in TERMINAL and state.get("cancelRequested"):
                    status="cancelled"
                    reason="Cancellation acknowledged at a safe boundary"
                state["status"]=status
            if reason:
                state["reason"]=reason
            if stage:
                name,outcome,detail=stage
                for s in state["stages"]:
                    if s["name"]==name:
                        s.update(status=outcome,detail=detail)
                events=state.setdefault("events",[])
                events.append({"at":now(),"stage":name,"status":outcome,"detail":detail})
                state["events"]=events[-200:]
            if state["status"] in {"failed","cancelled"}:
                self.close_stages(state)
            state["updatedAt"]=now()
            if evidence is None:
                db.execute("UPDATE runs SET state=? WHERE id=?",(json.dumps(state),run_id))
            else:
                state.pop("recoverableCandidates",None)
                if is_checkpoint(evidence):
                    state["recoverableCandidates"]=len(evidence["payload"]["tasks"])
                db.execute("UPDATE runs SET state=?,evidence=? WHERE id=?",(json.dumps(state),json.dumps(evidence),run_id))
            return state
