"""One automatic retrieval learning run (core/learning.py): label traced prompts, then tune when enough labels exist.

SessionStart starts it detached once a day when retrieval_learning is on; `alm learning run` runs it in the foreground.

    py -3.15 scripts/learn_retrieval.py --root STORE
"""
from __future__ import annotations
import argparse,json,os,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--root',required=True)
    args=parser.parse_args(argv)
    os.environ.setdefault('LIVING_MEMORY_NO_BACKGROUND','1')
    from core import learning,logs
    root=Path(args.root)
    logs.use(root)
    try:result=learning.run(root)
    except Exception as exc:
        logs.swallowed('learn_retrieval.run',exc,root)
        print(json.dumps({'ok':False,'error':str(exc)}))
        return 1
    print(json.dumps(result))
    return 0

if __name__=='__main__':sys.exit(main())
