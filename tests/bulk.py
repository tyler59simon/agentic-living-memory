"""Filler notes for tests that need many notes but do not test capture."""
from core.notes import _commit,build_note

def seed_notes(root,domain,specs):
    """Create plain notes in one journaled transaction, for tests that need many notes but do not test capture itself
    (capture re-reads the domain each time, so N captures cost O(N^2)). Each spec is a dict with title, body and tags,
    and optionally type, files or allow_similar (ignored: nothing here checks similar titles). Returns [{id, path}]."""
    changes,made={},[]
    for spec in specs:
        path,note,text=build_note(spec['title'],spec['body'],spec['tags'],domain,root,spec.get('type','knowledge'),files=spec.get('files'))
        changes[path.relative_to(root).as_posix()]=text
        made.append({'id':note['id'],'path':str(path),'domain':domain})
    _commit(domain,changes,'capture',root)
    return made

