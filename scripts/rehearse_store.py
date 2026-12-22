"""Rehearse schema migration on an isolated copy, never modify the source store."""
import argparse,hashlib,json,shutil,sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core import semantic
from core.common import memory_root
from core.migration import migrate_schema
from core.validate import validate_domain
from core.repository import inventory

def canonical(root):
    """{path: sha256} of every note file, those in note folders too."""
    return {str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in (root/'domains').rglob('*.md') if p.relative_to(root/'domains').parts[1] in {'notes','archive'}}

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--root',type=Path);args=parser.parse_args()
    args.root=args.root or memory_root()   # resolved only when --root is absent, so a machine without a store can rehearse a copy
    with tempfile.TemporaryDirectory(prefix='living-memory-rehearsal-') as folder:
      try:
        root=Path(folder)/'store';shutil.copytree(args.root,root)
        before=canonical(root)
        # The copy carries sync-state.json with the real vault's path; never sync it from the rehearsal.
        receipt=migrate_schema(root,sync_overlay=False)
        domains=sorted(p.name for p in (root/'domains').iterdir() if p.is_dir())
        after=canonical(root)
        issues={d:validate_domain(d,root) for d in domains}
        result={'ok':before==after and not any(issues.values()),'canonical_files_preserved':before==after,'note_count':sum(len(inventory(d,root,True)) for d in domains),'domains':domains,'issues':issues,'migration':receipt['summary'],'state':receipt['state']}
        print(json.dumps(result));return 0 if result['ok'] else 1
      finally:semantic._unload()   # Windows cannot delete a mapped model file
if __name__=='__main__':raise SystemExit(main())
