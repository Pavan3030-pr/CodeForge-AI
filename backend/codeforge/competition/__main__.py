import argparse
from pathlib import Path
from .baseline import prepare_clone, run_baseline
from .factory import run_live

def main():
    parser=argparse.ArgumentParser(description="CodeForge Innodata Click / Harbor factory")
    parser.add_argument("action",choices=["baseline","generate"])
    parser.add_argument("--source",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--tokens",type=int,default=500000)
    parser.add_argument("--seconds",type=int,default=7200)
    args=parser.parse_args()
    if args.action=="baseline":
        result=run_baseline(prepare_clone(args.source),args.out)
        print(f"Baseline: {len(result['passed'])} passed, {len(result['skipped'])} expected platform skips")
        return 0
    return 0 if run_live(args.source,args.out,args.tokens,args.seconds) else 2

if __name__=="__main__":
    raise SystemExit(main())
