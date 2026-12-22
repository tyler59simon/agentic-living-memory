"""`alm replace OLD NEW`: one exact text replaced in the bodies of the active notes of a domain.

plan() finds the matches and writes nothing; its `revision` is a digest of the request, the notes and their revisions.
apply() finds them again under the store lock, refuses when that digest moved (no plan is stored), and writes every note in one
journaled operation, so one `undo` reverses it. Like `rewrite`, it keeps each note's `updated`, `checked` and `review_by`.

Titles never change here, so a match inside the title or the brackets of a [[link]] is left alone: the link would no longer resolve.
A note that `read` withholds (made from a file now in a hidden document folder) is counted, never shown or changed. Notes whose own title holds OLD are listed, because `update REF --title` renames a note and its links together."""
from __future__ import annotations
import re
from pathlib import Path

MAX_NOTES=500
_FILE_LINK=re.compile(r'\]\(([^)\n]*-[0-9a-f]{8}\.md[^)\n]*)\)',re.I)   # a Markdown link to a note's file
LINE_CHARS=160

def _spans(body):
    """Where the titles and the syntax of [[links]] are, as (start, end) offsets; the alias or heading text between them can change."""
    from .notes import _TITLE_LINK
    return [s for m in _TITLE_LINK.finditer(body) for s in ((m.start(),m.end(1)+bool(m[2])),(m.end()-2,m.end()))]+[m.span(1) for m in _FILE_LINK.finditer(body)]

def _line(body,start,end):
    """(1-based line number, the text around a match on one line, cut to LINE_CHARS)."""
    begin=body.rfind('\n',0,start)+1
    stop=body.find('\n',end)
    text=body[begin:len(body) if stop<0 else stop]
    if len(text)>LINE_CHARS:
        at=max(0,min(start-begin-LINE_CHARS//3,len(text)-LINE_CHARS))
        text=('...' if at else '')+text[at:at+LINE_CHARS]+('...' if at+LINE_CHARS<len(text) else '')
    return body.count('\n',0,start)+1,text.replace('\n',' / ')

def _swap(body,pattern,new):
    """(new body, the matches replaced, the number left alone inside link titles)."""
    links=_spans(body)
    found=[]
    out=[]
    at=skipped=0
    for m in pattern.finditer(body):
        if any(m.start()<end and start<m.end() for start,end in links):
            skipped+=1
            continue
        found.append(m)
        out+=[body[at:m.start()],new]
        at=m.end()
    return ''.join(out)+body[at:],found,skipped

def _scan(root,domain,old,new,filters,word):
    from .digests import stale_note,CLOSED
    from .folder_policy import Policy
    from .notes import short_ref
    from .repository import inventory,digest,canonical_json
    from .search import _filter_matches
    old,new=(str(t).replace('\r\n','\n') for t in (old,new))
    if not old.strip():raise ValueError('replace needs the text to find')
    if old==new:raise ValueError('The two texts are the same')
    pattern=re.compile((r'(?<!\w)' if word else '')+re.escape(old)+(r'(?!\w)' if word else ''))
    rows=[]
    bodies=[]
    titles=[]
    skipped=withheld=0
    policy=None
    for note in sorted(inventory(domain,root),key=lambda n:n['id']):
        if not _filter_matches(note,filters):continue
        if note.get('sources') or note.get('file_hashes'):
            policy=policy or Policy(root)
            if stale_note(dict(note,domain=domain),root,policy=policy,flush=False)==CLOSED:
                withheld+=1
                continue
        ref=short_ref(domain,note['id'])
        if pattern.search(note['title']):titles.append({'ref':ref,'title':note['title']})
        body,found,left=_swap(note['body'],pattern,new)
        skipped+=left
        if not found:continue
        if len(rows)>=MAX_NOTES:raise ValueError(f'more than {MAX_NOTES} notes match; narrow it with --type, --tag, --project or --folder')
        shown=[_line(note['body'],m.start(),m.end()) for m in found]
        rows.append({'ref':ref,'title':note['title'],'revision':note['revision'],'count':len(found),
                     'matches':[{'line':n,'text':t} for n,t in shown]})
        bodies.append({'ref':f"{domain}:{note['id']}",'revision':note['revision'],'body':body,'note':note,'path':Path(note['path']).relative_to(root).as_posix()})
    key=digest(canonical_json([domain,old,new,bool(word),[[b['ref'],b['revision']] for b in bodies]]).encode())
    result={'ok':True,'domain':domain,'notes':rows,'matches':sum(r['count'] for r in rows),'revision':key}
    if skipped:result['links_kept']=skipped
    if titles:result['titles']=titles
    if withheld:result['withheld']=withheld
    return result,bodies

def plan(root,domain,old,new,filters=None,word=False):
    result,bodies=_scan(Path(root).resolve(),domain,old,new,filters or {},word)
    result['applied']=False
    result['next']=('Nothing was written. Write it with the same arguments plus: --apply --expected-revision '+result['revision'][:12]) if bodies else 'No match: nothing to replace.'
    if result.get('titles'):result['next']+=' Titles stay as they are; rename one with: update REF --title.'
    return result

def apply(root,domain,old,new,filters=None,word=False,expected_revision=None,check=None):
    """check: called with {'body': new body} of each note before anything is written; it refuses by raising."""
    from .governance import commit
    from .note_format import format_body
    from .note_types import normalize
    from .notes import check_revision
    from .repository import store_lock,validate,serialize
    root=Path(root).resolve()
    if not expected_revision:raise ValueError('revision_required: run replace without --apply first, and pass the revision it prints as --expected-revision')
    with store_lock(root):
        result,bodies=_scan(root,domain,old,new,filters or {},word)
        check_revision(result['revision'],expected_revision,'the set of matching notes')
        if not bodies:raise ValueError('No match: nothing to replace')
        changes={}
        for item in bodies:
            if check:check({'body':item['body']})
            note=normalize(item['note'])   # only the body changes: `updated`, `checked` and `review_by` stay
            note['body']=format_body(item['body'])
            try:validate(note,domain,root)
            except ValueError as exc:raise ValueError(f"{item['ref']}: {exc}") from None
            changes[item['path']]=serialize(note)
        written=commit(root,changes,'replace',[domain],{'notes':len(changes),'matches':result['matches'],'titles_unchanged':True},
                       guards={'read_set':{b['path']:b['revision'] for b in bodies}})
        written.update({k:result[k] for k in ('domain','links_kept','titles','withheld') if k in result},applied=True)
        return written
