"""Pages of document folders (CON-9): `doc read --file` and `doc propose --file` for the files of a registered folder outside
the store (document-folders.json, folder_policy). Any file outside dot-folders is a page (stage E): agents read every one and
stage edits to text files (UTF-8, or cp1252, which an accept writes back as cp1252). Binary files, PDF and Word documents (whose
text core/extract.py reads) and Hivemind's rich pages are read only (folder_policy.kind_of).

Agents never write such a page. They stage the whole new text as a proposal under `domains/D/folder-proposals/<folder id>/<id>.json`
(journaled and undoable) and the user settles it in Hivemind or with `proposals accept|reject` in a terminal. An accept writes the page with
safe_put._put, which keeps its bytes (CRLF, BOM) and never overwrites a save made meanwhile; an undo puts the old bytes back
while the page still holds what the accept wrote. Folder proposals are bookkeeping for history: docs.BOOKKEEPING hides them
unless --include-hidden."""
from __future__ import annotations
import base64,hashlib,json,os,uuid
from pathlib import Path
from . import docs
from .folder_policy import READ_ONLY_LABEL,REGISTRY_NAMES,SNIFF_BYTES,Policy,_strictest,key,kind_of,level_of,load,no_dot_parts,normalize_id,real,text_encoding
from .repository import digest,now,store_lock
from .safe_put import _bytes,_put,_safe,_sha

SUFFIXES=('.md','.markdown')   # the pages whose tasks and titles count (docs_index); every file is a page for read and propose
KEEP_BYTES=1024*1024   # a proposal keeps the page it was made against, and an accept the page it replaced, up to this size
_REGISTRY={}   # store root -> (registry stamp, {compare key: entry}): the hook asks on every edit


def registered(root):
    """{compare key of the resolved folder: entry} of the registered document folders that are not removed. Cached until the
    registry files change (document-folders.json and the legacy name). A damaged registry raises ValueError."""
    stamps=[]
    for name in REGISTRY_NAMES:
        try:
            info=os.stat(Path(root)/name)
            stamps.append((info.st_mtime_ns,info.st_size))
        except OSError:stamps.append(None)
    stamp=tuple(stamps)
    held=_REGISTRY.get(str(root))
    if held and held[0]==stamp:return held[1]
    found={} if not any(stamps) else {k:e for k,e in _strictest(load(root)['folders']).items() if not e.get('removed')}
    _REGISTRY[str(root)]=(stamp,found)
    return found


def locate(root,file,cwd=None):
    """(entry, real folder, page path relative to it) of the nearest registered document folder above `file`, or None. The file
    need not exist. Any file outside dot-folders is a page, except the memory store and anything in it (a store inside a
    document folder keeps its own write path and guard). A path under no registered folder, as written or resolved, costs one
    realpath and no read."""
    found=registered(root)
    if not found:return None
    path=Path(os.path.expandvars(str(file))).expanduser()
    path=Path(os.path.abspath(path if path.is_absolute() else Path(cwd or os.getcwd())/path))
    resolved=Path(real(path))
    tops=[k.rstrip(os.sep)+os.sep for k in found]
    if not any(key(p).startswith(top) for p in (path,resolved) for top in tops):return None
    if _in_store(root,path) or _in_store(root,resolved):return None
    def find_in(p):
        for folder in p.parents:
            entry=found.get(key(real(folder)))
            if entry is not None:
                rel=p.relative_to(folder).as_posix()
                if not no_dot_parts(rel):return None
                return entry,Path(real(folder)),rel
        return None
    hit=find_in(path)
    if hit is not None:return hit
    if key(resolved)!=key(path):return find_in(resolved)
    return None


def _in_store(root,path):
    """Whether a path is the memory store or lies in it (links resolved for the store, as given for the path)."""
    store=key(real(root))
    k=key(path)
    return k==store or k.startswith(store.rstrip(os.sep)+os.sep)


def folder_id(folder):
    """The id docs_index and sources give a document folder: df- and 10 hex digits of its compare key (nb- before document folders)."""
    return 'df-'+hashlib.sha256(key(real(folder)).encode()).hexdigest()[:10]


def resolve(root,file,cwd=None,include_private=False):
    """The document folder page `file` names, as a dict (domain, folder, id, rel, full, level). A hidden folder looks like no
    folder at all unless include_private, so its path is not given away."""
    missing=f'not_found: {file} is not a file of a document folder (a file in a registered folder, outside dot-folders)'
    hit=locate(root,file,cwd)
    if hit is None:raise ValueError(missing)
    entry,folder,rel=hit
    level=Policy(root).file(folder/rel)[0]
    if 'hidden' in (level,level_of(entry.get('visibility'),bool(entry.get('private')))) and not include_private:raise ValueError(missing)
    full=_safe(folder,rel)
    if full is None:raise ValueError('Links and junctions are not allowed inside a document folder')
    if not full.exists():
        for part in rel.split('/'):docs._check_part(part)   # a new page's name must be one every system can hold
    return {'domain':entry['domain'],'folder':entry['path'],'id':folder_id(folder),'rel':rel,'full':full,'base':folder}


READ_ONLY_REASON={'pdf':'the text extracted from a PDF, page by page (a form feed between pages); agents can read it but not change this file',
                  'docx':'the text of a Word document as Markdown (headings, list items, tables); agents can read it but not change this file',
                  'binary':'a binary file has no text to show; agents cannot change it',
                  'rich':'a rich page; agents can read its text but not change it',
                  'large':f'too large to change (over {docs.MAX_PAGE_BYTES // (1024 * 1024)} MiB): the text is cut there, and agents cannot change this file'}


def read_only(rel,kind):
    """The refusal for a change to a file agents may only read."""
    return f'read_only: {rel} is a {READ_ONLY_LABEL[kind]} of a document folder; agents can read it with doc read --file but not change it; tell the user'


def read_file(root,file,cwd=None,max_chars=None,include_private=False):
    """A file of a document folder: `format` (text, rich, pdf, docx or binary), `read_only` with a `reason` for every format but
    text, `encoding` and `text` for text and rich files, the extracted `text` of a PDF or Word document (core/extract.py; null,
    with the reason, when PDF text is off or the file is encrypted or damaged), null for a binary file. `revision` is the hash of
    the raw bytes, streamed: memory holds at most docs.MAX_PAGE_BYTES of a text file, SNIFF_BYTES of a binary one and the whole of
    a PDF or Word document (no size cap: its text is extracted from all of it). A text file over MAX_PAGE_BYTES is read only, its
    text cut there (`truncated`)."""
    import codecs
    hit=resolve(root,file,cwd,include_private)
    full=hit['full']
    try:
        stat=full.stat()
        updated=stat.st_mtime
        with open(full,'rb') as f:
            sha=hashlib.sha256()
            head=f.read(SNIFF_BYTES)
            kind=kind_of(hit['rel'],None)[0]   # pdf and docx by extension
            failed=None
            if kind=='pdf':
                from .extract import pdf_available,pdf_off
                if not pdf_available():failed=pdf_off()   # no extraction: the file is hashed as it streams, like a binary one
            if kind in ('pdf','docx') and not failed:
                from .extract import max_bytes,too_large
                limit=max_bytes(root)
                if stat.st_size>limit:failed=too_large(stat.st_size,limit)   # not read into memory: hashed as it streams
            whole=head+f.read() if kind in ('pdf','docx') and not failed else None
            keep=head+f.read(max(0,docs.MAX_PAGE_BYTES-len(head))) if kind not in ('pdf','docx') and b'\0' not in head else None
            held=whole if whole is not None else head if keep is None else keep
            sha.update(held)
            size=len(held)
            large=keep is not None and len(keep)>docs.MAX_PAGE_BYTES
            for chunk in iter(lambda:f.read(1<<20),b''):
                sha.update(chunk);size+=len(chunk);large=True
            if large and keep is not None:keep=keep[:docs.MAX_PAGE_BYTES]
    except FileNotFoundError:raise ValueError(f"not_found: no page {hit['rel']}") from None
    encoding=None
    if failed:text=None
    elif whole is not None:
        from .extract import text as extracted
        try:text=extracted(hit['rel'],whole,limit)
        except ValueError as exc:text,failed=None,str(exc)
    else:
        if keep is None:kind='binary'
        else:kind,encoding=kind_of(hit['rel'],keep,final=not large)
        text=codecs.getincrementaldecoder(encoding)().decode(keep,not large) if encoding else None
    result={'ok':True,'origin':'folder','domain':hit['domain'],'folder_id':hit['id'],'folder':hit['folder'],'path':hit['rel'],'file':full.as_posix(),
            'format':kind,'read_only':kind!='text' or large,'text':text,'revision':sha.hexdigest(),'size':size,'updated':docs._iso(updated)}
    if encoding:result['encoding']=encoding
    if result['read_only']:result['reason']=_unread(failed) if failed else READ_ONLY_REASON['large' if large and encoding else kind]
    if large and encoding:result['truncated']=True
    if max_chars is not None and text is not None and len(text)>max_chars:result.update(text=text[:max_chars],truncated=True)
    return result


def _unread(error):
    """The reason of a PDF or Word document whose text cannot be shown: extract's message, which starts with its code (pdf_off,
    encrypted or damaged)."""
    return f'{error}; agents cannot change this file'


def _target_encoding(rel,data):
    """The encoding a page edit is written in: the file's own (utf-8 or cp1252; a new file is UTF-8). A file agents may only read
    (binary, PDF, Word, a Hivemind rich page, or a new file named like one) is refused."""
    kind,encoding=kind_of(rel,data)
    if kind!='text':raise ValueError(read_only(rel,kind))
    return encoding


def _not_large(rel,path):
    """Refuse a change to a file over docs.MAX_PAGE_BYTES before reading it: doc read shows only its start."""
    try:size=os.stat(path).st_size
    except FileNotFoundError:return
    if size>docs.MAX_PAGE_BYTES:raise ValueError(read_only(rel,'large'))


def _encoded(rel,text,encoding):
    """The bytes of page text in the target's encoding; a character cp1252 cannot hold is refused."""
    if encoding!='cp1252':return text.encode('utf-8')
    try:return text.encode('cp1252')
    except UnicodeEncodeError as exc:
        raise ValueError(f'{rel} is a cp1252 file and the new text holds {exc.object[exc.start]!r} (U+{ord(exc.object[exc.start]):04X}), which cp1252 cannot hold; '
                         'leave it out or ask the user to save the file as UTF-8') from None


def _b64(data):return base64.b64encode(data).decode('ascii') if data is not None and len(data)<=KEEP_BYTES else None


def propose_file(root,file,body,cwd=None,base_revision=None,note=None,session=None,include_private=False):
    """Stage an edit of a document folder page for the user (agents may run it): the base revision must match, a page is at most 4 MiB, and the page as it
    was read is kept with the proposal so Hivemind can merge against it."""
    root=Path(root).resolve()
    warnings=docs._check_body(body)
    if note is not None and (not isinstance(note,str) or len(note)>2000):raise ValueError('A proposal note is at most 2000 characters')
    with store_lock(root):
        hit=resolve(root,file,cwd,include_private)
        _not_large(hit['rel'],hit['full'])
        data=_bytes(hit['full'])
        current=_sha(data)
        encoding=_target_encoding(hit['rel'],data)   # a read-only file is refused before any revision check
        if current is not None and base_revision is None:raise ValueError('--base-revision is required for a page that exists: read it first')
        if base_revision is not None and current!=base_revision:raise ValueError(f"stale_revision: {hit['rel']} changed since revision {base_revision[:12]}; read it again")
        _encoded(hit['rel'],body.decode('utf-8'),encoding)   # refused now, not at the accept
        pid=uuid.uuid4().hex[:12]
        domain,nb=hit['domain'],hit['id']
        value={'schema':2,'kind':'folder','id':pid,'domain':domain,'folder_id':nb,'folder':hit['folder'],'path':hit['rel'],'base_revision':base_revision,
               'base':_b64(data),'body':body.decode('utf-8'),'note':note,'created':now(),'status':'pending',
               'session':hashlib.sha256(session.encode()).hexdigest()[:16] if session else None,**({'encoding':encoding} if encoding!='utf-8' else {})}   # no encoding: UTF-8
        rel=_rel(domain,nb,pid)
        receipt=docs._commit(root,{rel:docs._proposal_text(value)},'doc_propose',_meta(domain,nb),{'domain':domain,'folder_id':nb,'path':hit['rel'],'proposal':pid},{rel:None})
        receipt.update(id=pid,status='proposed',next=f"Only the user settles it: in a client app, or from a terminal with alm proposals accept {pid} or alm proposals reject {pid}")
        if warnings:receipt.setdefault('warnings',[]).extend(warnings)
        return receipt


def _rel(domain,nb,pid):return f'domains/{domain}/folder-proposals/{nb}/{pid}.json'


def _where(value,nb):
    """The folder field a settled record keeps: a schema 1 record its `notebook` (the folder it lies in), a newer one `folder_id`."""
    return {'notebook':nb} if 'notebook' in value and 'folder_id' not in value else {'folder_id':normalize_id(nb)}


def _meta(domain,nb,**more):return {'domain':domain,'folder_id':normalize_id(nb),'document_folder':True,**more}


def _page(value,strict=True):
    """(page path relative to the folder, checked) of a stored proposal: the file is outside the store, so a hand-edited path
    must not climb out of the folder. strict=False checks traversal and dot-segments without rejecting pre-existing names."""
    rel=value.get('path')
    if not isinstance(rel,str) or not rel or '\\' in rel or '\x00' in rel:
        raise ValueError('The proposal does not name a file of the folder')
    parts=rel.split('/')
    if any(part in ('','.','..') or part.startswith('.') for part in parts):
        raise ValueError('The proposal does not name a file of the folder')
    if strict:
        for part in parts:docs._check_part(part)
    return rel


def folder_of(root,value):
    """(real folder, entry) of the registered document folder a proposal is for; (None, None) when it is no longer registered."""
    folder=value.get('folder')
    if not isinstance(folder,str):return None,None
    try:entry=registered(root).get(key(real(folder)))
    except ValueError:entry=None
    return (Path(real(folder)),entry) if entry is not None else (None,None)


def hidden(root,value,include_private=False,policy=None):
    """Whether the folder or page of a proposal is hidden now (a removed hidden folder, hidden subfolder or damaged registry
    counts too): it is then not named or shown."""
    if include_private:return False
    if not isinstance(value,dict) or not isinstance(value.get('folder'),str):return True
    try:
        p=policy or Policy(root)
        if p.broken:return True
        folder=real(value['folder'])
        if p.folder(folder)[0]=='hidden':return True
        rel=value.get('path')
        if isinstance(rel,str) and rel:
            if '\\' in rel or '\x00' in rel or any(part in ('','.','..') for part in rel.split('/')):return True
            if p.file(os.path.join(folder,*rel.split('/')))[0]=='hidden':return True
        return False
    except (OSError,ValueError):return True


def check_visible(root,value,include_private=False):
    if hidden(root,value,include_private):raise ValueError(f"not_found: no proposal {value.get('id')}")


def _old_hash(value):
    return value['previous_revision'] if 'previous_revision' in value else value.get('base_revision')


def _old_state(value):
    """(hash, bytes or None) of the page before an accepted proposal wrote it. The bytes are None for a new page and for a page
    too large to keep."""
    if 'previous_revision' in value:
        return value['previous_revision'],(base64.b64decode(value['previous']) if value.get('previous') else None)
    return value.get('base_revision'),(base64.b64decode(value['base']) if value.get('base') else None)


DIFF_INPUT_LINES=2000   # page_diff compares at most this much of each text: difflib is slow on large inputs
DIFF_INPUT_CHARS=200_000
NO_NEWLINE='\\ No newline at end of file'


def _diff_lines(text):
    """(lines with their LF, cut) of a text for page_diff: line ends as LF, a BOM dropped, at most DIFF_INPUT_CHARS and
    DIFF_INPUT_LINES. The last line keeps having no LF when the text has none; a cut text's last line gets one."""
    import re
    text=text.lstrip('﻿').replace('\r\n','\n').replace('\r','\n')
    cut=len(text)>DIFF_INPUT_CHARS
    lines=re.findall(r'[^\n]*\n|[^\n]+\Z',text[:DIFF_INPUT_CHARS])
    if len(lines)>DIFF_INPUT_LINES:lines,cut=lines[:DIFF_INPUT_LINES],True
    if cut and lines and not lines[-1].endswith('\n'):lines[-1]+='\n'
    return lines,cut


def page_diff(value,max_lines=40,max_chars=3000):
    """{added, removed, text, truncated} of a page proposal: a unified diff, labelled with the page path, from the page as the
    proposal was made against (`base`; an empty base is an empty page, and a new page has none) to its new text (`body`), with
    `\\ No newline at end of file` under a last line that has no line end. Each side is cut to DIFF_INPUT_LINES and
    DIFF_INPUT_CHARS first and the diff to max_lines and max_chars; when either cut is made, `truncated` is true and `note`
    says what was left out, and the counts are those of the compared text. A page over KEEP_BYTES kept no base: `text` and the
    counts are None then, and `reason` says why."""
    import difflib
    base=value.get('base')
    if base is None and value.get('base_revision') is not None:
        return {'added':None,'removed':None,'text':None,'truncated':False,'reason':'the page was over 1 MiB when the edit was proposed, so its old text was not kept'}
    try:old=base64.b64decode(base).decode('cp1252' if value.get('encoding')=='cp1252' else 'utf-8',errors='replace') if base else ''
    except (ValueError,TypeError):
        return {'added':None,'removed':None,'text':None,'truncated':False,'reason':'the kept page text cannot be decoded'}
    (a,cut_a),(b,cut_b)=_diff_lines(old),_diff_lines(str(value.get('body') or ''))
    rel=value.get('path') if isinstance(value.get('path'),str) else 'page'
    raw=list(difflib.unified_diff(a,b,'a/'+rel,'b/'+rel,n=2))
    added=sum(1 for l in raw[2:] if l.startswith('+'))
    removed=sum(1 for l in raw[2:] if l.startswith('-'))
    lines=[]
    for line in raw:
        lines+=[line[:-1]] if line.endswith('\n') else [line,NO_NEWLINE]
    kept,size=[],0
    for line in lines:
        if len(kept)>=max_lines or size+len(line)+1>max_chars:break
        kept.append(line)
        size+=len(line)+1
    result={'added':added,'removed':removed,'text':'\n'.join(kept),'truncated':cut_a or cut_b or len(kept)<len(lines)}
    limit=f'the first {DIFF_INPUT_LINES:,} lines and {DIFF_INPUT_CHARS:,} characters of each side'
    if (cut_a or cut_b) and not raw:result['note']=f'{limit} are the same; the change lies beyond them'
    elif cut_a or cut_b:result['note']=f'only {limit} were compared; more of the change may lie beyond them'+(', and the diff is cut here' if len(kept)<len(lines) else '')
    elif len(kept)<len(lines):result['note']=f'the diff is cut after {len(kept)} of its {len(lines)} lines; the rest of the change lies beyond what is shown'
    return result


def rows(root,domains,nb=None,include_private=False,status='pending',session=None):
    """Listing rows of the folder proposals of these domains, of one folder with `nb` (its df- or nb- id). Orphaned: the folder is not registered any more. Applied: for an
    accepted one, whether the page was written (it is not when the process stopped between the two steps; proposals accept finishes it)."""
    out=[]
    policy=Policy(root)
    wanted=hashlib.sha256(session.encode()).hexdigest()[:16] if session else None
    nb=normalize_id(nb)
    for domain in domains:
        for file in sorted(Path(root).glob(f'domains/{domain}/folder-proposals/*/*.json')):
            if not docs.PROPOSAL_ID.fullmatch(file.stem) or (nb and normalize_id(file.parts[-2])!=nb):continue   # a schema 1 record lies under its nb- folder
            cursor=Path(root)
            if any(docs._is_link(cursor:=cursor/part) for part in ('domains',domain,'folder-proposals',file.parts[-2])) or docs._is_link(file):continue
            value=docs._read_proposal(file)
            if not isinstance(value,dict) or value.get('kind')!='folder' or (status!='all' and value.get('status')!=status):continue
            if (wanted and value.get('session')!=wanted) or hidden(root,value,include_private,policy):continue
            folder,entry=folder_of(root,value)
            safe=None
            if folder is not None:
                try:safe=_safe(folder,_page(value,strict=False))
                except ValueError:safe=None
            row={k:value.get(k) for k in ('id','domain','path','base_revision','note','created','status','reason','settled','edited','folder')}
            row.update(domain=domain,folder_id=normalize_id(file.parts[-2]),size=len(str(value.get('body') or '').encode()),orphaned=entry is None,
                       file=safe.as_posix() if safe is not None else None,applied=False)
            if value.get('status')=='accepted':
                try:current=_sha(_bytes(safe)) if safe is not None else None
                except OSError:current=None
                row['applied']=not (safe is not None and current==_old_hash(value) and current!=value.get('revision'))
            out.append(row)
    return out


def accept(root,pid,file,value,expected=None,include_private=False,body=None):
    """Write a folder proposal's text to its page (docs.accept calls it under the store lock).

    Order: settle the record (journaled, `revision` written), then write the page, then, if the write finds the page changed
    meanwhile, undo the settlement and refuse. Running it again on an accepted record whose page was never written finishes the
    write. With `body` (--edited) the user's merge is written instead, against `expected`; the old bytes are then kept in the record."""
    from .governance import undo
    check_visible(root,value,include_private)
    status=value.get('status')
    if status not in ('pending','accepted'):raise ValueError(f'Proposal {pid} is {status}')
    folder,_=folder_of(root,value)
    if folder is None:raise ValueError(f"not_found: the document folder {value.get('folder')} is no longer registered; reject proposal {pid}")
    rel=_page(value,strict=False)
    path=_safe(folder,rel)
    if path is None:raise ValueError('Links and junctions are not allowed inside a document folder')
    if _in_store(root,path) or _in_store(root,real(path)):raise ValueError(f'{rel} is in the memory store, which is not a document folder; reject proposal {pid}')
    if not path.exists():
        for part in rel.split('/'):docs._check_part(part)
    _not_large(rel,path)
    domain,nb=file.parts[-4],file.parts[-2]  # where _find_proposal found it, not what the record says
    prel=_rel(domain,nb,pid)
    data=_bytes(path)
    current=_sha(data)
    if status=='accepted':
        old,_=_old_state(value)
        if current==value.get('revision'):return {'ok':True,'unchanged':True,'revision':current}
        if value.get('edited'):raise ValueError(f"Proposal {pid} was accepted with an edit and its page was not written; undo the accept and accept it again")
        if current!=old:raise ValueError(f'stale_revision: {rel} changed since the accept; undo the accept or write the merge yourself')
        text=_encoded(rel,str(value.get('body') or ''),value.get('encoding') or 'utf-8')   # as the accept recorded it: a record without encoding was written as UTF-8
        if digest(text)!=value.get('revision'):raise ValueError(f'Proposal {pid} was accepted as revision {str(value.get("revision"))[:12]}, and its text does not give those bytes; undo the accept and accept it again')
        if not _put(folder,rel,text,current):raise ValueError(f'stale_revision: {rel} changed while the proposal was applied; read it again')
        return {'ok':True,'revision':digest(text),'finished':True}
    warnings=docs._check_body(body) if body is not None else []
    edited=body is not None
    if edited:
        if current!=expected:
            raise ValueError(f'stale_revision: {rel} changed since the merge was made; read it again and merge again' if expected else f'stale_revision: {rel} exists now; read it and merge again')
    elif current!=value.get('base_revision'):raise ValueError(f'stale_revision: {rel} changed since the proposal was made; read both and write the merge')
    elif expected is not None and current!=expected:raise ValueError(f'stale_revision: {rel} is not at revision {expected[:12]}')
    encoding=_target_encoding(rel,data)   # the page's own encoding; cp1252 stays cp1252
    text=_encoded(rel,body.decode('utf-8') if edited else str(value.get('body') or ''),encoding)
    settled={k:v for k,v in value.items() if k!='encoding'}
    settled=dict(settled,domain=domain,**_where(value,nb),status='accepted',settled=now(),revision=digest(text),**({'encoding':encoding} if encoding!='utf-8' else {}),
                 **({'edited':True,'previous_revision':current,'previous':_b64(data)} if edited else {}))   # encoding: what the write used, so finishing it writes the same bytes
    receipt=docs._commit(root,{prel:docs._proposal_text(settled)},'doc_accept',_meta(domain,nb,proposal=pid),{'domain':domain,'folder_id':normalize_id(nb),'path':rel,'proposal':pid,**({'edited':True} if edited else {})},
                         {prel:digest(file.read_bytes())})
    try:written=_put(folder,rel,text,current)
    except BaseException:
        undo(root,receipt['operation_id'],True,revert_files=False)
        raise
    if not written:
        undo(root,receipt['operation_id'],True,revert_files=False)
        raise ValueError(f'stale_revision: {rel} changed while the proposal was applied; read it again')
    receipt['revision']=digest(text)
    if warnings:receipt.setdefault('warnings',[]).extend(warnings)
    return receipt


def reject(root,pid,file,value,reason=None,include_private=False):
    check_visible(root,value,include_private)
    if value.get('status')!='pending':raise ValueError(f"Proposal {pid} is {value.get('status')}")
    domain,nb=file.parts[-4],file.parts[-2]  # where _find_proposal found it, not what the record says
    prel=_rel(domain,nb,pid)
    settled=dict(value,domain=domain,**_where(value,nb),status='rejected',settled=now(),reason=(reason or '')[:200] or None)
    return docs._commit(root,{prel:docs._proposal_text(settled)},'doc_reject',_meta(domain,nb),
                        {'domain':domain,'folder_id':normalize_id(nb),'proposal':pid},{prel:digest(file.read_bytes())})


def revert_accept(root,journal,include_private=False):
    """Before governance.undo sets an accepted folder proposal back to pending: put the page back as it was. Returns a function
    that puts the accepted text back again, for when the settlement itself cannot be undone, or None when no write was needed.
    Refused when the page is neither what the accept wrote nor what it replaced."""
    effect=next((e for e in journal.get('effects') or [] if isinstance(e,dict) and docs.FOLDER_PROPOSALS.match(str(e.get('path')))),None)
    if effect is None or effect.get('before') is None or effect.get('after') is None:return None
    new_record=json.loads(base64.b64decode(effect['after']))
    if not isinstance(new_record,dict):return None
    check_visible(root,new_record,include_private)
    folder,_=folder_of(root,new_record)
    if folder is None:raise ValueError(f"not_found: the document folder {new_record.get('folder')} is no longer registered, so its page cannot be put back; restore it from backups or version history")
    rel=_page(new_record,strict=False)
    path=_safe(folder,rel)
    if path is None:raise ValueError('Links and junctions are not allowed inside a document folder')
    if _in_store(root,path) or _in_store(root,real(path)):raise ValueError(f'{rel} is in the memory store, which is not a document folder, so it is not put back')
    old_hash,old_bytes=_old_state(new_record)
    revision=new_record.get('revision')
    current=_sha(_bytes(path))
    if current==old_hash:return None   # the accept never wrote it, or it was put back already
    if current!=revision:raise ValueError(f'{rel} changed since the accept, so it is not put back; restore it from backups or version history')
    if old_hash is not None and old_bytes is None:raise ValueError(f'{rel} was too large to keep, so it cannot be put back here; restore it from backups or version history')
    accepted=_bytes(path)
    if not _put(folder,rel,old_bytes,revision):raise ValueError(f'{rel} changed since the accept, so it is not put back; restore it from backups or version history')
    return lambda:_put(folder,rel,accepted,old_hash)
