import argparse
import json
import sys
from pathlib import Path
from .baseline import prepare_clone, run_baseline
from .factory import run_live
from .evaluation import benchmark, models_from_env, compare_generation, write_json, compare_policies

def execute():
    parser=argparse.ArgumentParser(description="CodeForge Innodata Click / Harbor factory")
    parser.add_argument("action",choices=["baseline","generate","benchmark","compare","experiment","audit","status"])
    parser.add_argument("--source",type=Path)
    parser.add_argument("--run",type=Path,help="Completed competition run directory")
    parser.add_argument("--repetitions",type=int,default=3)
    parser.add_argument("--out",type=Path)
    parser.add_argument("--tokens",type=int,default=500000)
    parser.add_argument("--seconds",type=int,default=7200)
    parser.add_argument("--resume",action="store_true",help="Continue a benchmark from committed attempt checkpoints")
    parser.add_argument("--resume-from",type=Path,help="Verified previous generation directory; write to a NEW --out directory")
    parser.add_argument("--one-task",action="store_true",help="Private fresh diagnostic: attempt only the first required family, retain full validation evidence")
    args=parser.parse_args()
    if args.one_task and (args.action!="generate" or args.resume_from is not None):
        parser.error("--one-task requires fresh generation")
    if args.resume_from is not None and args.action!="generate":
        parser.error("--resume-from is only supported for generate")
    if args.resume and args.action!="benchmark":
        parser.error("--resume is only supported for benchmark")
    if args.action=="status":
        if not args.run:
            parser.error("--run required")
        from .usage_journal import generation_status
        print(json.dumps(generation_status(args.run),indent=2))
        return 0
    if not args.out:
        parser.error("--out required")
    if args.action=="compare":
        if not args.run:
            parser.error("--run required")
        args.out.mkdir(parents=True,exist_ok=False)
        write_json(args.out/"comparison.json",compare_generation(args.run))
        return 0
    if not args.source:
        parser.error("--source required")
    if args.action=="audit":
        if not args.run:
            parser.error("--run required")
        from .release_review import audit_release
        from ..provider import ChatProvider
        result=audit_release(args.source,args.run,args.out,ChatProvider.from_env(),args.tokens,args.seconds)
        return 0 if result["independent_screen_passed"] else 2
    if args.action=="experiment":
        if not args.run:
            parser.error("--run required")
        from ..provider import ChatProvider
        rows=compare_policies(args.source,args.run,args.out,ChatProvider.from_env(),args.tokens,args.seconds)
        return 0 if all(r["outcome"]!="error" for r in rows) else 2
    if args.action=="benchmark":
        if not args.run:
            parser.error("--run required")
        rows=benchmark(args.source,args.run,args.out,models_from_env(),args.tokens,args.seconds,args.repetitions,False,args.resume)
        return 0 if all(r["outcome"]!="error" for r in rows) else 2
    if args.action=="baseline":
        result=run_baseline(prepare_clone(args.source),args.out)
        print(f"Baseline: {len(result['passed'])} passed, {len(result['skipped'])} expected platform skips")
        return 0
    if args.one_task:
        return 0 if run_live(args.source,args.out,args.tokens,args.seconds,one_task=True) else 2
    return 0 if run_live(args.source,args.out,args.tokens,args.seconds,args.resume_from) else 2

def main():
    from .artifacts import ArtifactError
    from ..budget import BudgetExceeded, RunCancelled
    from ..provider import ProviderFailure
    try:
        return execute()
    except ArtifactError as exc:
        print(f"CHECKPOINT_BLOCKED: {exc}",file=sys.stderr)
        return 2
    except (BudgetExceeded, RunCancelled, ProviderFailure) as exc:
        print(f"EXECUTION_STOPPED: {type(exc).__name__}",file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("EXECUTION_INTERRUPTED: preserve output and inspect status before resuming",file=sys.stderr)
        return 130
    except (ValueError, RuntimeError, OSError) as exc:
        # Do not print arbitrary exception details containing paths, credentials or provider bodies.
        print(f"EXECUTION_FAILED: {type(exc).__name__}; check backend configuration, output path and host prerequisites",file=sys.stderr)
        return 2

if __name__=="__main__":
    raise SystemExit(main())
