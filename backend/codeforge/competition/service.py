"""Persistent API adapter for the competition factory."""
from pathlib import Path
from .baseline import COMMIT, REPOSITORY, TAG
from .factory import generate, FAMILIES, validate_live_parent
from .artifacts import evidence, report
from ..provider import ChatProvider
from ..budget import RunCancelled
from .process import cancellation_scope

def validate_config(config):
    if config.repository.rstrip("/").removesuffix(".git")!=REPOSITORY or config.ref not in {COMMIT,TAG}:
        raise ValueError("Competition runs require pallets/click at the pinned 8.5.1 commit")
    if config.count!=5 or set(config.families)!=set(FAMILIES):
        raise ValueError("Competition runs require exactly five tasks and the five designated task families")

class CompetitionService:
    def __init__(self,provider=None):
        self.provider=provider or ChatProvider.from_env()
        self.resume_from=None
    def execute(self,config,run_id,stage,checkpoint,root:Path):
        validate_config(config)
        root.mkdir(parents=True,exist_ok=False)
        out=root/"output"
        live=isinstance(self.provider,ChatProvider)
        inherited=[]
        if live and self.resume_from is not None:
            inherited=validate_live_parent(self.resume_from,out,self.provider.model)["provider_usage"]
        with cancellation_scope(checkpoint):
            complete=generate(root/"click",out,self.provider,config.maxTokens,config.maxSeconds,
                              progress=stage,checkpoint=checkpoint,resume_from=self.resume_from,
                              inherited_usage=inherited,durable_usage=live)
        checkpoint()
        if not (out/"manifest.json").is_file():
            raise RuntimeError("No competition evidence produced")
        view=evidence(out,run_id)
        audit=report(out)
        stage("export","passed" if audit["fivePackageGate"] else "failed",
              f'{audit["verified"]}/5 verified packages; final human review remains')
        return bool(complete and audit["fivePackageGate"]),view
