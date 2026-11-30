"""Resume at accepted-task boundaries; never resume an interrupted container."""
import shutil
from pathlib import Path
from .artifacts import load_manifest, verify_task, verify_baseline, safe_child, ArtifactError
from .quality import requirement_overlap

def copy_evidence(source,target,checkpoint):
    # The caller verifies specific authoritative evidence files before copying.
    # Copy only ordinary files, never follow symlinks or special files.
    total=0
    target.mkdir(parents=True,exist_ok=False)
    for p in sorted(source.rglob("*")):
        checkpoint()
        relative=p.relative_to(source)
        if p.is_symlink():
            continue
        dest=target/relative
        if p.is_dir():
            dest.mkdir(parents=True,exist_ok=True)
        elif p.is_file():
            total+=p.stat().st_size
            if total>128*1024*1024:
                raise ArtifactError("Recovery evidence exceeds limit")
            dest.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(p,dest)
        else:
            raise ArtifactError("Recovery evidence contains a special file")

def restore_verified(previous,out,baseline,upstream_sha,checkpoint):
    """Copy validated task checkpoints only when source and upstream review still match."""
    from .factory import FAMILIES
    manifest=load_manifest(previous)
    if manifest.get("upstream_commit")!=upstream_sha:
        raise ArtifactError("Upstream changed since novelty review; use a fresh retry")
    if verify_baseline(previous)!=(set(baseline["passed"]),set(baseline["skipped"])):
        raise ArtifactError("Baseline inventory changed; use a fresh retry")
    records=[]
    for record in manifest["accepted"]:
        checkpoint()
        if record["family"] not in FAMILIES or any(
            x["family"]==record["family"] or requirement_overlap(x["requirements"],record["requirements"])>=.8
            for x in records):
            raise ArtifactError("Invalid checkpoint diversity")
        package=verify_task(previous,record)
        candidate=safe_child(previous,record["candidate"])
        # Reuse the exact accepted package and evidence; preserve original task IDs.
        copy_evidence(package,out/"tasks"/record["task"],checkpoint)
        copy_evidence(candidate,out/record["candidate"],checkpoint)
        verify_task(out,record)
        records.append(record)
    return records,{"parentModel":manifest.get("model"),"parentTokensReported":manifest.get("tokens_reported"),
                    "reusedTasks":[r["task"] for r in records],
                    "parentManifestSha256":__import__("hashlib").sha256((previous/"manifest.json").read_bytes()).hexdigest()}
