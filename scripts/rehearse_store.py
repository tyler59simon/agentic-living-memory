"""Rehearse schema migration on an isolated copy, never modify the source store. With --document-folders, migrate_document_folders
runs after it on the same copy and is checked too: no registered folder's policy loosens (hidden, then searchable, then
injectable; visibility private and the private flag count as hidden), the registry is version 3, the proposal rows stay the
same (folder ids compared in their df- form), and doctor's document folder warnings are gone."""
import argparse,hashlib,json,shutil,sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core import semantic
from core.common import memory_root
from core.migration import migrate_schema
from core.validate import validate_domain
from core.repository import inventory

def document_folders(root,domains):
    from core import folder_docs
    from core.folder_policy import Policy,STRICT,old_shape
    from core.migration import migrate_document_folders,legacy_document_folders
    def rows():
        # rows give df- ids for both forms, so an nb- record and the identical df- copy the migration keeps alone give one row twice;
        # only such exact duplicates collapse, rows that differ in anything stay apart
        unique={json.dumps(r,sort_keys=True):r for r in folder_docs.rows(root,domains,include_private=True,status='all')}
        return sorted(unique.values(),key=lambda r:(r['domain'],r['id'],json.dumps(r,sort_keys=True)))
    levels=lambda:{k:level for k,(level,_) in Policy(root).entries.items()}
    before,listed=levels(),rows()
    receipt=migrate_document_folders(root,resync=False)   # a copy: no background sync of the real folders' indexes
    after=levels()
    loosened=sorted(k for k,level in before.items() if STRICT[after.get(k)]<STRICT[level])
    warnings=legacy_document_folders(root)   # what doctor reports; records the migration had to leave are listed, not a failure
    left=[w for w in warnings if 'run `alm migrate --document-folders`' in w]
    same=rows()==listed
    current=not old_shape(root)
    return {'ok':not loosened and same and not left and current,'status':receipt['status'],'summary':receipt['summary'],
            'loosened':loosened,'registry_current':current,'proposal_rows_preserved':same,'proposal_rows':len(listed),'doctor_warnings':warnings,'warnings':receipt.get('warnings',[])}

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--root',type=Path)
    parser.add_argument('--document-folders',action='store_true',help='Rehearse migrate --document-folders after the schema migration');args=parser.parse_args()
    args.root=args.root or memory_root()   # resolved only when --root is absent, so a machine without a store can rehearse a copy
    with tempfile.TemporaryDirectory(prefix='living-memory-rehearsal-') as folder:
      try:
        root=Path(folder)/'store';shutil.copytree(args.root,root)
        before={str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in (root/'domains').rglob('*.md') if p.parent.name in {'notes','archive'}}
        # The copy carries sync-state.json with the real vault's path; never sync it from the rehearsal.
        receipt=migrate_schema(root,sync_overlay=False)
        domains=sorted(p.name for p in (root/'domains').iterdir() if p.is_dir())
        folders=document_folders(root,domains) if args.document_folders else None
        after={str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in (root/'domains').rglob('*.md') if p.parent.name in {'notes','archive'}}
        issues={d:validate_domain(d,root) for d in domains}
        result={'ok':before==after and not any(issues.values()) and (folders is None or folders['ok']),'canonical_files_preserved':before==after,'note_count':sum(len(inventory(d,root,True)) for d in domains),'domains':domains,'issues':issues,'migration':receipt['summary'],'state':receipt['state']}
        if folders is not None:result['document_folders']=folders
        print(json.dumps(result));return 0 if result['ok'] else 1
      finally:semantic._unload()   # Windows cannot delete a mapped model file
if __name__=='__main__':raise SystemExit(main())
