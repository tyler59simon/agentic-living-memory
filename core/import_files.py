"""Import of notes other tools wrote: a folder of Markdown files, or a text file that lists one memory per line.

Each file or list item becomes one new note, created as `ingest` creates its notes (core/ingest.add): the SHA-256 of the text is the
capture key, so a second run adds nothing; credentials and near-duplicate titles are skipped with the reason; one `undo` reverses it."""
from __future__ import annotations
import hashlib,os,re
from pathlib import Path

MAX_ITEMS=2000
KINDS=('markdown','list')
TITLE_CHARS=80
_BULLET=re.compile(r'(?:[-*+\u2022]|\d{1,4}[.)])\s+(.*)')
_DATE=re.compile(r'\[?\d{4}-\d{2}-\d{2}\]?\s*(?:[-:\u2013\u2014]\s*)?')

def _folder(parts):
    """The note folder for a file's folders: characters a folder name cannot hold become spaces, and the deepest levels are dropped at the limits."""
    from .note_folders import clean,MAX_DEPTH
    kept=[]
    for part in parts:
        level=re.sub(r'\s+',' ',re.sub(r'[^\w .-]',' ',part)).strip(' .-')
        if not level or len(kept)==MAX_DEPTH:continue
        try:clean('/'.join(kept+[level]))
        except ValueError:break
        kept.append(level)
    return '/'.join(kept)

def _meta(text):
    """(frontmatter, body) of a Markdown file; without a readable frontmatter block, ({}, the text)."""
    from .repository import parse_text
    text=text.lstrip('\ufeff').replace('\r\n','\n')
    block=re.match(r'\A---[ \t]*\n(.*?)\n---[ \t]*(?:\n|\Z)',text,re.S)
    if not block:return {},text
    body=text[block.end():]
    # The parser wants a title; one of its own keeps a file without one readable.
    lines=[l for l in block[1].split('\n') if not l.startswith(('schema_version:','prefix:'))]
    titled=any(l.startswith('title:') for l in lines)
    note=parse_text('\n'.join(['---',*([] if titled else ['title: x']),*lines,'---',''])+'\n') or {}
    return {k:v for k,v in note.items() if k!='title' or titled},body

def _markdown(root,source,note_type):
    from .note_types import definition
    from .paths import is_link_or_junction,is_os_junk
    for folder,names,files in os.walk(source):
        names[:]=sorted(n for n in names if not n.startswith('.') and not is_link_or_junction(os.path.join(folder,n)))
        for name in sorted(files):
            path=Path(folder)/name
            if path.suffix.lower()!='.md' or name.startswith('.') or is_os_junk(name):continue
            rel=path.relative_to(source)
            raw,skip=read(path)
            if skip:
                yield {'file':rel.as_posix(),'skip':skip}
                continue
            meta,body=_meta(raw)
            heading=re.search(r'(?m)\A\s*#[ \t]+(.+?)[ \t#]*$',body)
            title=str(meta.get('title') or '').strip() or (heading[1].strip() if heading else '') or path.stem
            if heading:body=body[heading.end():]
            body=body.strip()
            about=meta.get('description') or meta.get('summary')
            if isinstance(about,str) and about.strip() and about.strip() not in body:body=about.strip()+'\n\n'+body
            if not body or body.startswith('#'):body=title+'.\n\n'+body   # a note needs a summary before its first heading
            kind=meta.get('type')
            tags=meta.get('tags') or []
            yield {'file':rel.as_posix(),'text':raw,'title':title[:200],'body':body,'folder':_folder(rel.parts[:-1]),
                   'type':kind if isinstance(kind,str) and (definition(kind,root) or {}).get('status')=='active' else note_type,
                   'tags':[str(t).lstrip('#').strip() for t in (tags if isinstance(tags,list) else re.split(r'[,\s]+',str(tags))) if str(t).strip()]}

def items(text):
    """[(line number, item text)] of a list: each top-level bullet with its indented lines, or each plain line. Headings are left out."""
    found=[]
    bullet=False   # the last item is a bullet, so indented lines belong to it
    for number,line in enumerate(text.lstrip('\ufeff').split('\n'),1):
        line=line.rstrip()
        if not line.strip():continue
        if re.match(r'#{1,6}\s|(?:---+|\*\*\*+|```.*)$',line):
            bullet=False
            continue
        indented=line[:1] in (' ','\t')
        if indented and bullet:
            found[-1][1]+='\n'+line.strip()
            continue
        match=_BULLET.fullmatch(line.strip())
        bullet=bool(match)
        found.append([number,(match[1] if match else line).strip()])
    return [(n,t) for n,t in found if t]

def _title(text):
    """The first sentence of an item, without a leading date, cut at a word."""
    line=_DATE.sub('',text.split('\n')[0],count=1).strip() or text.split('\n')[0]
    first=re.split(r'(?<=[.!?])\s',re.sub(r'[*_`]','',line),maxsplit=1)[0].rstrip('.')
    if len(first)>TITLE_CHARS:first=first[:TITLE_CHARS].rsplit(' ',1)[0].rstrip(',;:')
    return first[:1].upper()+first[1:]

def _list(source,note_type):
    raw,skip=read(source)
    if skip:raise ValueError(f'{source.name}: {skip}')
    for number,text in items(raw):
        yield {'file':f'{source.name}:{number}','text':text,'title':_title(text),'body':text,'type':note_type,'tags':[],'folder':''}

def read(path):
    """(text, None), or (None, why the file is skipped): links, large files and files that are not UTF-8 text are never read as notes."""
    from .ingest import MAX_BYTES
    if path.is_symlink():return None,'symbolic link'
    if path.stat().st_size>MAX_BYTES:return None,f'larger than {MAX_BYTES//1024} KB'
    try:return path.read_bytes().decode('utf-8').replace('\r\n','\n'),None
    except UnicodeDecodeError:return None,'not UTF-8 text'

def import_files(root,domain,source,kind,note_type='knowledge',redact=False,allow_similar=False,add_missing=False,dry_run=False):
    from .common import global_domains,load_bindings
    from .ingest import add
    from .repository import store_lock,FACETS
    from .notes import taxonomy
    root=Path(root).resolve()
    source=Path(source).expanduser()
    if kind=='markdown' and not source.is_dir():raise ValueError(f'No folder at {source}; --from markdown takes a folder of .md files')
    if kind=='list' and not source.is_file():raise ValueError(f'No file at {source}; --from list takes one text file')
    if domain not in load_bindings(root).get('domains',{}) and domain not in global_domains(root):raise ValueError(f"Domain '{domain}' is not bound here; bind it or pass --domain")
    with store_lock(root):
        known=taxonomy(root)
        entries=[]
        wanted=set()
        for entry in _markdown(root,source,note_type) if kind=='markdown' else _list(source,note_type):
            if len(entries)>=MAX_ITEMS:raise ValueError(f'more than {MAX_ITEMS} items; import one folder at a time')
            if 'skip' not in entry:
                # Of tags this store does not have, only plain facet tags can be added; project and system tags need their registry entry.
                new=[t for t in entry['tags'] if t not in known]
                fit=[t for t in new if add_missing and re.fullmatch(r'[a-z]+/[a-z0-9][a-z0-9._-]*',t) and t.split('/')[0] in FACETS and not t.startswith(('project/','system/'))]
                wanted|=set(fit)
                entry['tags']=[t for t in entry['tags'] if t in known or t in fit]
                entry['dropped_tags']=[t for t in new if t not in fit]
                entry['key']=f"import:{kind}:"+hashlib.sha256(entry.pop('text').encode()).hexdigest()
            entries.append(entry)
        return add(root,domain,source,entries,'import',redact,allow_similar,origin=f'import:{kind}',new_tags=sorted(wanted),dry_run=dry_run)
