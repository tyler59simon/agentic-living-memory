"""Do a digest's `path:line` citations point at what its text says? Deterministic, no model.

A citation holds when a name, a number or a longer word from the text in front of it stands within SLACK lines of the cited
line, or in the line that opens the function or class around it. Text with no name and no number is not checked: `unchecked` is
no verdict. The check is lenient on purpose, so that a `wrong` is worth a warning. Capture and update of a digest warn with it, and
evaluation/eval_specificity.py scores a store with it."""
from __future__ import annotations
import re

SLACK=3
SHOWN=3
# The first group may start with the name of a registered source (`wiki:Retry-Policy.md:42`).
CITE=re.compile(r'(?<![\w/.:-])((?:[a-z0-9][a-z0-9._-]+:)?(?:[\w.-]+/)*[\w-][\w.-]*\.[A-Za-z]\w{0,9}):(\d+(?:-\d+)?(?:,\s*:?\d+(?:-\d+)?)*)(?![\w-])')
_NAME=re.compile(r'[A-Za-z_][\w]*(?:[.-][A-Za-z_]\w*)*')
_NUMBER=re.compile(r'(?<![\w.])\d[\d,_]*(?:\.\d+)?(?![\w])')
_CODE=re.compile(r'`([^`\n]+)`')
_OPENS=re.compile(r'^\s*(?:export\s+|default\s+|pub(?:\([^)]*\))?\s+|async\s+|static\s+)*(?:def|class|function|fn|struct|enum|impl|trait|interface|type|const|let|var)\s+\w')
STEM=5   # letters two words must share from the start: "backs" and "backoff" do not, "retries" and "retrying" do

def _words(text):
    """The first STEM letters of each longer word, names split at underscores and capitals."""
    text=re.sub(r'(?<=[a-z0-9])(?=[A-Z])',' ',text)
    return {w[:STEM].casefold() for w in re.findall(r'[A-Za-z]+',text) if len(w)>=STEM}

def _tokens(text):
    """Names (with an underscore, a capital inside or all capitals, or in a code span) and numbers of two digits or more, or with a decimal point."""
    names={w for w in _NAME.findall(text) if '_' in w.strip('_') or w.startswith('_') or re.search(r'[a-z][A-Z]',w) or (len(w)>2 and w.isupper())}
    for span in _CODE.findall(text):names|={w for w in _NAME.findall(span) if len(w)>2}
    numbers={re.sub(r'[,_]','',n) for n in _NUMBER.findall(text)}
    names|={part for n in names for part in re.split(r'[.-]',n) if len(part)>2}
    return {n.casefold() for n in names}|{n for n in numbers if len(n)>1}

def _blocks(body):
    """The bullets, table rows and paragraphs of a body, fenced code left out."""
    out=[[]];fence=None
    for line in (body or '').split('\n'):
        mark=re.match(r'^ {0,3}(`{3,}|~{3,})',line)
        if fence:
            if mark and mark[1][0]==fence:fence=None
            continue
        if mark:
            fence=mark[1][0]
            continue
        if not line.strip() or line.startswith('#') or re.match(r'^\s*(?:[-*+]\s|\d+\.\s|\|)',line):out.append([])
        if line.strip() and not line.startswith('#'):out[-1].append(line.strip())
    return [' '.join(b) for b in out if b]

def check(body,read):
    """[{path, line, state}] for each cited line. read(path) gives the lines of a cited file, or None when it cannot be told which
    file that is (the citation is then `unchecked`). state: `ok`, `wrong` (nothing named stands there, or the file is shorter) or `unchecked`."""
    out=[]
    for block in _blocks(body):
        start=0
        every=_tokens(CITE.sub(' ',block))
        for cite in CITE.finditer(block):
            text=CITE.sub(' ',block[start:cite.start()])
            near=_tokens(text) or every
            words=_words(text) or _words(CITE.sub(' ',block))
            start=cite.end()
            lines=read(cite[1])
            for part in cite[2].split(','):
                first,_,last=part.strip().lstrip(':').partition('-')
                first,last=int(first),int(last or first)
                row={'path':cite[1],'line':first}
                if lines is None:state='unchecked'
                elif not 1<=first<=last<=len(lines):state='wrong'
                elif not near:state='unchecked'
                else:
                    opened=next((l for l in reversed(lines[:first]) if _OPENS.match(l)),'')
                    raw=opened+'\n'+'\n'.join(lines[max(0,first-1-SLACK):last+SLACK])
                    window=re.sub(r'(?<=\d)[,_](?=\d)','',raw).casefold()
                    state='ok' if words&_words(raw) or any(re.search(r'(?<![\w])'+re.escape(t)+r'(?![\w])',window) for t in near) else 'wrong'
                out.append({**row,'state':state})
    return out

def reader(files):
    """read() for check over {stored path: absolute Path}: a citation names a file by its stored path or any tail of it."""
    cache={}
    def read(path):
        want=path.casefold()
        hits=[p for stored,p in files.items() if stored.casefold()==want or stored.casefold().endswith(('/'+want,':'+want))]
        if len(hits)!=1:return None
        if hits[0] not in cache:
            try:cache[hits[0]]=hits[0].read_text(encoding='utf-8-sig',errors='replace').splitlines()
            except OSError:cache[hits[0]]=None
        return cache[hits[0]]
    return read

def note_check(note,root,bindings=None):
    """check() for a digest against the files it was written from; [] for a note without `sources`. A file in a hidden document folder is
    not read: its citations are `unchecked`."""
    listed=note.get('sources') or []
    if not listed:return []
    from .digests import _closed,locate
    from .folder_policy import Policy
    policy=Policy(root)
    files={}
    for s in listed:
        found,_=locate(root,note['domain'],s['path'],bindings)
        if found and not _closed(root,found,policy):files[s['path']]=found
    return check(note.get('body'),reader(files))

def warning(note,root):
    """One capture warning that names the citations that do not hold, or ''."""
    wrong=[f"{r['path']}:{r['line']}" for r in note_check(note,root) if r['state']=='wrong']
    if not wrong:return ''
    more=f' and {len(wrong)-SHOWN} more' if len(wrong)>SHOWN else ''
    return f"cited lines do not hold what the text names: {', '.join(wrong[:SHOWN])}{more}; check the line numbers"
