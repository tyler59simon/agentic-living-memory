"""`alm replace OLD NEW`: one exact text replaced in the bodies of the active notes of a domain.

plan() finds the matches and writes nothing; its `revision` is a digest of the request, the notes and their revisions.
apply() finds them again under the store lock, refuses when that digest moved (no plan is stored), and writes every note in one
journaled operation, so one `undo` reverses it. Like `rewrite`, it keeps each note's `updated`, `checked` and `review_by`.

Titles never change here, so a match inside the title of a [[link]] is left alone: the link would no longer resolve. Notes whose
own title holds OLD are listed, because `update REF --title` renames a note and its links together."""
from __future__ import annotations
import re
from pathlib import Path

MAX_NOTES=500
SHOWN=5          # matches shown per note
LINE_CHARS=160

def _spans(body):
    """Where the titles of [[links]] are, as (start, end) offsets."""
    from .notes import _TITLE_LINK
    return [(m.start(),m.end(1)) for m in _TITLE_LINK.finditer(body)]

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
    skipped=0
    for note in sorted(inventory(domain,root),key=lambda n:n['id']):
        if not _filter_matches(note,filters):continue
        ref=short_ref(domain,note['id'])
        if pattern.search(note['title']):titles.append({'ref':ref,'title':note['title']})
        body,found,left=_swap(note['body'],pattern,new)
        skipped+=left
        if not found:continue
        if len(rows)>=MAX_NOTES:raise ValueError(f'more than {MAX_NOTES} notes match; narrow it with --type, --tag or --project')
        shown=[_line(note['body'],m.start(),m.end()) for m in found[:SHOWN]]
        rows.append({'ref':ref,'title':note['title'],'revision':note['revision'],'count':len(found),
                     'matches':[{'line':n,'text':t} for n,t in shown]})
        bodies.append({'ref':f"{domain}:{note['id']}",'revision':note['revision'],'body':body})
    key=digest(canonical_json([domain,old,new,bool(word),[[b['ref'],b['revision']] for b in bodies]]).encode())
    result={'ok':True,'domain':domain,'notes':rows,'matches':sum(r['count'] for r in rows),'revision':key}
    if skipped:result['links_kept']=skipped
    if titles:result['titles']=titles
    return result,bodies

def plan(root,domain,old,new,filters=None,word=False):
    result,bodies=_scan(Path(root).resolve(),domain,old,new,filters or {},word)
    result['applied']=False
    result['next']=('Nothing was written. Write it with the same arguments plus: --apply --expected-revision '+result['revision'][:12]) if bodies else 'No match: nothing to replace.'
    if result.get('titles'):result['next']+=' Titles stay as they are; rename one with: update REF --title.'
    return result

def apply(root,domain,old,new,filters=None,word=False,expected_revision=None):
    from .governance import commit
    from .notes import _rewrite_step,check_revision
    from .repository import store_lock
    root=Path(root).resolve()
    if not expected_revision:raise ValueError('revision_required: run replace without --apply first, and pass the revision it prints as --expected-revision')
    with store_lock(root):
        result,bodies=_scan(root,domain,old,new,filters or {},word)
        check_revision(result['revision'],expected_revision,'the set of matching notes')
        if not bodies:raise ValueError('No match: nothing to replace')
        changes={}
        seen=set()
        for item in bodies:
            _,_,_,rel,text,_=_rewrite_step(item,domain,root,changes,seen)
            if text is not None:changes[rel]=text
        if not changes:raise ValueError('The notes read the same after the replacement; nothing was written')
        written=commit(root,changes,'replace',[domain],{'notes':len(changes),'matches':result['matches'],'titles_unchanged':True})
        written.update({k:result[k] for k in ('domain','links_kept','titles') if k in result},applied=True)
        return written
