"""Shared parts of the synthetic measurement stores (bank_store.py, tech_store.py).

Name helpers, the code renderer (one neutral Unit rendered as Java, Kotlin, Go, Python or TypeScript), fact splicing, the
corpus manifest, the folder guard, the build (corpus, knowledge base, notes) and the fact and fixture checks. Each store
module supplies its own model, generator, note specs and data folder. Nothing here reads or writes the user's store.
"""
from __future__ import annotations
import hashlib,json,os,random,re,shutil,sys,time
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))

# ---- names --------------------------------------------------------------------------------------------------------------
def split_camel(name):return re.findall(r'[A-Z]+(?=[A-Z][a-z]|$)|[A-Z]?[a-z]+|\d+',name)
def words(name):return ' '.join(w.lower() if not w.isupper() or len(w)<2 else w for w in split_camel(name))
def snake(name):return '_'.join(w.lower() for w in split_camel(name))
def kebab(name):return '-'.join(w.lower() for w in split_camel(name))
def pascal(text):return ''.join(w[:1].upper()+w[1:] for w in re.split(r'[\s_-]+',text) if w)
def camel(text):p=pascal(text);return p[:1].lower()+p[1:]
def upper(text):return re.sub(r'[\s-]+','_',text).upper()

def _rng(*parts):return random.Random(':'.join(str(p) for p in parts))

# ---- code rendering -------------------------------------------------------------------------------------------------------
TYPES={'java':{'decimal':'BigDecimal','string':'String','status':'String','timestamp':'Instant','date':'LocalDate','id':'String','int':'int'},
       'kotlin':{'decimal':'BigDecimal','string':'String','status':'String','timestamp':'Instant','date':'LocalDate','id':'String','int':'Int'},
       'go':{'decimal':'decimal.Decimal','string':'string','status':'Status','timestamp':'time.Time','date':'civil.Date','id':'string','int':'int'},
       'python':{'decimal':'Decimal','string':'str','status':'Status','timestamp':'datetime','date':'date','id':'str','int':'int'},
       'typescript':{'decimal':'number','string':'string','status':'Status','timestamp':'string','date':'string','id':'string','int':'number'}}

class Unit:
    """One class or module, in a neutral form each language renders: doc lines, constants, fields and methods.
    A method body is a list of ('do', expr) / ('if', cond, [stmts]) / ('ret', expr) / ('note', comment) statements; expressions
    use `self.` for the receiver and are otherwise written the same in every language."""
    def __init__(self,name,doc,consts=(),fields=(),methods=(),kind='class',base=None):
        self.name=name;self.doc=doc;self.consts=list(consts);self.fields=list(fields);self.methods=list(methods);self.kind=kind;self.base=base

def _expr(x,lang):
    x=x.replace('self.',{'java':'this.','kotlin':'this.','go':'s.','python':'self.','typescript':'this.'}[lang])
    if lang=='go':x=x.replace('null','nil')
    if lang=='python':x=x.replace('null','None').replace('!','not ').replace('&&',' and ').replace('||',' or ')
    if lang=='kotlin':x=x.replace('new ','')
    if lang=='typescript':x=x.replace('null','undefined')
    return x

def _body(stmts,lang,ind):
    out=[];pad=' '*ind;semi=';' if lang in ('java','typescript') else ''
    for st in stmts:
        k=st[0]
        if k=='note':out.append(pad+('# ' if lang=='python' else '// ')+st[1])
        elif k=='do':out.append(pad+_expr(st[1],lang)+semi)
        elif k=='ret':out.append(pad+'return '+_expr(st[1],lang)+semi)
        elif k=='if':
            cond=_expr(st[1],lang)
            if lang=='python':out.append(f'{pad}if {cond}:');out+=_body(st[2],lang,ind+4)
            elif lang=='go':out.append(f'{pad}if {cond} {{');out+=_body(st[2],lang,ind+4);out.append(pad+'}')
            else:out.append(f'{pad}if ({cond}) {{');out+=_body(st[2],lang,ind+4);out.append(pad+'}')
    return out

def render(u,lang,package):
    """Source text for a Unit in java, kotlin, go, python or typescript."""
    T=TYPES[lang];L=[]
    if lang=='java':
        L+=[f'package {package};','','import java.math.BigDecimal;','import java.time.Instant;','import java.time.LocalDate;','import java.util.List;','import java.util.Optional;','','/**']+[f' * {d}' for d in u.doc]+[' */']
        L.append(f"public {'interface' if u.kind=='interface' else 'class'} {u.name}{' extends '+u.base if u.base else ''} {{")
        for n,v,c in u.consts:L+=[f'    /** {c} */',f'    public static final String {n} = "{v}";']
        if u.consts:L.append('')
        for n,t in u.fields:L.append(f'    private {T.get(t,t)} {n};')
        if u.fields:L.append('')
        for m in u.methods:
            L+=['    /**']+[f'     * {d}' for d in m['doc']]+['     */']
            args=', '.join(f'{T.get(t,t)} {n}' for n,t in m['args'])
            L.append(f"    public {T.get(m['ret'],m['ret'])} {m['name']}({args}) {{");L+=_body(m['body'],lang,8);L+=['    }','']
        for n,t in u.fields:
            P=n[:1].upper()+n[1:];L+=[f'    public {T.get(t,t)} get{P}() {{ return {n}; }}',f'    public void set{P}({T.get(t,t)} value) {{ this.{n} = value; }}']
        L.append('}')
    elif lang=='kotlin':
        L+=[f'package {package}','','import java.math.BigDecimal','import java.time.Instant','import java.time.LocalDate','','/**']+[f' * {d}' for d in u.doc]+[' */']
        if u.fields and not u.methods:
            L.append(f'data class {u.name}(');L+=[f'    val {n}: {T.get(t,t)}? = null,' for n,t in u.fields];L.append(')')
        else:
            L.append(f"{'interface' if u.kind=='interface' else 'class'} {u.name}{' : '+u.base+'()' if u.base else ''} {{")
            if u.consts:L.append('    companion object {');L+=[f'        /** {c} */\n        const val {n} = "{v}"' for n,v,c in u.consts];L.append('    }') if u.consts else None
            for n,t in u.fields:L.append(f'    var {n}: {T.get(t,t)}? = null')
            for m in u.methods:
                L+=['','    /**']+[f'     * {d}' for d in m['doc']]+['     */']
                args=', '.join(f'{n}: {T.get(t,t)}' for n,t in m['args'])
                L.append(f"    fun {m['name']}({args}): {T.get(m['ret'],m['ret']).replace('void','Unit')} {{");L+=_body(m['body'],lang,8);L.append('    }')
            L.append('}')
    elif lang=='go':
        L+=[f'// Package {package} {u.doc[0][:1].lower()+u.doc[0][1:]}']+[f'// {d}' for d in u.doc[1:]]+[f'package {package}','','import (','\t"context"','\t"time"',')','']
        for n,v,c in u.consts:L+=[f'// {pascal(n.lower())} {c[:1].lower()+c[1:]}',f'const {pascal(n.lower())} = "{v}"']
        if u.consts:L.append('')
        L.append(f'// {u.name} {u.doc[0][:1].lower()+u.doc[0][1:]}');L.append(f'type {u.name} struct {{')
        for n,t in u.fields:L.append(f'\t{n[:1].upper()+n[1:]} {T.get(t,t)} `json:"{snake(n)}"`')
        L+=['}','']
        for m in u.methods:
            L+=[f"// {m['name']} {m['doc'][0][:1].lower()+m['doc'][0][1:]}"]+[f'// {d}' for d in m['doc'][1:]]
            args=', '.join(['ctx context.Context']+[f'{n} {T.get(t,t)}' for n,t in m['args']]);ret=T.get(m['ret'],m['ret'])
            L.append(f"func (s *{u.name}) {m['name']}({args}) {'error' if ret=='void' else '('+ret+', error)'} {{")
            L+=[l.replace('    ','\t') for l in _body(m['body'],lang,4)];L+=['}','']
    elif lang=='python':
        L+=['"""'+u.doc[0]]+u.doc[1:]+['"""','from __future__ import annotations','from dataclasses import dataclass, field','from datetime import date, datetime','from decimal import Decimal','']
        for n,v,c in u.consts:L+=[f'# {c}',f'{n} = "{v}"']
        if u.consts:L.append('')
        if u.fields and not u.methods:L.append('@dataclass')
        L.append(f'class {u.name}{"(Exception)" if u.base else ""}:');L.append(f'    """{u.doc[0]}"""')
        for n,t in u.fields:L.append(f'    {snake(n)}: {T.get(t,t)} | None = None')
        for m in u.methods:
            args=', '.join(['self']+[f'{snake(n)}: {T.get(t,t)}' for n,t in m['args']])
            L+=['',f"    def {snake(m['name'])}({args}) -> {T.get(m['ret'],m['ret']).replace('void','None')}:",'        """'+m['doc'][0]]+['        '+d for d in m['doc'][1:]]+['        """']
            L+=_body(m['body'],lang,8) or ['        pass']
    else:
        L+=['/**']+[f' * {d}' for d in u.doc]+[' */']
        for n,v,c in u.consts:L+=[f'/** {c} */',f'export const {n} = "{v}";']
        if u.consts:L.append('')
        if u.fields and not u.methods:
            L.append(f'export interface {u.name} {{');L+=[f'  {n}?: {T.get(t,t)};' for n,t in u.fields];L.append('}')
        else:
            L.append(f'export class {u.name}{" extends Error" if u.base else ""} {{')
            for m in u.methods:
                L+=['  /**']+[f'   * {d}' for d in m['doc']]+['   */']
                args=', '.join(f'{n}: {T.get(t,t)}' for n,t in m['args']);ret=T.get(m['ret'],m['ret'])
                L.append(f"  async {m['name']}({args}): Promise<{ret}> {{");L+=_body(m['body'],lang,4);L+=['  }','']
            L.append('}')
    return '\n'.join(x for x in L if x is not None)+'\n'

def method(name,doc,body,args=(),ret='void'):return {'name':name,'doc':doc,'body':body,'args':list(args),'ret':ret}

EXT={'java':'.java','kotlin':'.kt','go':'.go','python':'.py','typescript':'.ts'}

# ---- facts and corpus -------------------------------------------------------------------------------------------------------
COMMENT={'.java':'//','.kt':'//','.go':'//','.ts':'//','.tsx':'//','.proto':'//','.tf':'#','.graphql':'#','.py':'#','.sql':'--','.yaml':'#','.yml':'#','.sh':'#','.cbl':'      *','.cpy':'      *'}

def read_jsonl(path):
    if not path.is_file():return []
    return [json.loads(l) for l in path.read_text(encoding='utf-8').splitlines() if l.strip()]

def splice(text,path,fact):
    """The file text with a fact's passage inserted at a fixed place: a new section before a Markdown file's second heading
    (or at its end), or a comment block (plus an optional code line) before the first definition of a code file."""
    ext=Path(path).suffix
    if ext=='.md':
        block=f'## {fact["heading"]}\n\n{fact["passage"].strip()}\n'+(f'\n`{fact["code"]}`\n' if fact.get('code') else '')+'\n'
        heads=[m.start() for m in re.finditer(r'^## ',text,re.M)]
        at=heads[1] if len(heads)>1 else len(text)
        return text[:at]+('' if text[:at].endswith('\n\n') else '\n')+block+text[at:]
    c=COMMENT[ext];width=64 if ext in ('.cbl','.cpy') else 100   # COBOL: the text ends by column 72, after the 8-column comment prefix
    lines=[];line='';anchor=fact.get('anchor') or ''
    passage=fact['passage'].strip().replace(anchor,anchor.replace(' ','\0')) if anchor else fact['passage']   # the anchor is never split across lines
    for w in passage.split():
        if line and len(line)+len(w)+1>width:lines.append(line);line=w
        else:line=(line+' '+w).strip()
    lines.append(line);lines=[l.replace('\0',' ') for l in lines]
    pad={'.java':'    ','.kt':'    ','.ts':'  ','.py':'    '}.get(ext,'')
    rows=text.split('\n')
    anchor={'.java':r'^public (class|interface)','.kt':r'^(data )?(class|interface)','.ts':r'^export (class|interface)','.py':r'^class ','.go':r'^type ','.sql':r'^CREATE ','.cbl':r'^       PROCEDURE DIVISION','.cpy':r'^       01 ','.yaml':None,'.yml':None,'.sh':r'^set ',
            '.tsx':r'^export (function|const|default)','.proto':r'^message ','.tf':r'^(resource|module|variable|output) ','.graphql':r'^(query|mutation|type|fragment) '}.get(ext)
    idx=next((i for i,l in enumerate(rows) if anchor and re.match(anchor,l)),len(rows)-1)
    # Kotlin const val and TypeScript export const are top-level declarations, so with a code line the block goes above the class
    inside=ext in ('.java','.kt','.ts','.py') and idx<len(rows)-1 and not (fact.get('code') and ext in ('.kt','.ts'))
    block=[f'{pad if inside else ""}{c} {l}'.rstrip() for l in lines]+([f'{pad if inside else ""}{fact["code"]}'] if fact.get('code') else [])
    at=idx+1 if inside or (ext=='.cpy' and fact.get('code')) else idx   # a copybook's level-05 item goes under its 01 record
    return '\n'.join(rows[:at]+block+rows[at:])

def manifest(files):
    h=hashlib.sha256()
    for k in sorted(files):h.update(k.encode()+b'\0'+hashlib.sha256(files[k].encode()).digest())
    return h.hexdigest()

def write_corpus(out,files,**extra):
    """Write {relative path: text} to OUT/corpus (each top folder gets a bare .git folder so the knowledge base discovers it)
    and OUT/generate.json; returns what generate.json records. OUT must already be guarded."""
    target=out/'corpus'
    if target.exists():shutil.rmtree(target)
    for k,v in files.items():
        p=target/k;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(v.encode('utf-8'))
    for repo in {k.split('/',1)[0] for k in files}:(target/repo/'.git').mkdir(exist_ok=True)
    value={'files':len(files),'repos':len({k.split('/',1)[0] for k in files}),'bytes':sum(len(v.encode()) for v in files.values()),'manifest':manifest(files),**extra}
    (out/'generate.json').write_text(json.dumps(value,indent=1),encoding='utf-8');return value

# ---- build -------------------------------------------------------------------------------------------------------------------
def _protected():
    """Folders the generator and build must never write into or delete: every store Living Memory could be using (the
    environment overrides, the shared configuration's store and the legacy locations), the configuration folder and this
    repository (the installer ships evaluation/ whole)."""
    from core import storage
    found=[HERE.parent,storage.config_path().parent]
    for name in ('LIVING_MEMORY_ROOT','LIVING_MEMORY_HOME'):
        if os.environ.get(name):found.append(Path(os.environ[name]).expanduser())
    try:
        configured=storage._configured()
        if configured:found.append(configured)
    except ValueError:pass
    found+=storage.legacy_roots()
    return [p.resolve() for p in found]

def _guard(out):
    """OUT resolved, or SystemExit when it overlaps a protected folder (either one inside the other)."""
    out=Path(out).expanduser().resolve()
    for p in _protected():
        if out==p or p in out.parents or out in p.parents:raise SystemExit(f'refusing to write to {out}: it overlaps {p}')
    return out

NOTE_TAGS={'subject/project','concern/knowledge','concern/decision','concern/workflow','concern/architecture','concern/constraint','concern/bug'}
NOTE_TYPE_TAG={'knowledge':'concern/knowledge','decision':'concern/decision','runbook':'concern/workflow','bug':'concern/bug','plan':'concern/workflow','risk':'concern/constraint','status':'concern/knowledge','research':'concern/knowledge','context':'concern/knowledge'}

def build(out,domain,generate,notes,model_from=None,skip_generate=False,tags=NOTE_TAGS):
    """Make OUT/store (DOMAIN, bound to OUT/corpus): generate(OUT) writes the corpus unless skip_generate, the semantic model
    folder is copied from MODEL_FROM (read only), the corpus is indexed with no embedding cap and notes(STORE) writes the
    notes. Inputs are checked before anything is removed. Timings go to OUT/build.json."""
    out=_guard(out);store=out/'store'
    models=[]
    if model_from:   # checked before anything is removed
        src=Path(model_from).expanduser()/'.models'
        models=[d for d in src.iterdir() if d.is_dir()] if src.is_dir() else []
        if not models:raise SystemExit(f'no model folder in {src}')
    if skip_generate and not ((out/'generate.json').is_file() and (out/'corpus').is_dir()):raise SystemExit(f'--skip-generate: no generated corpus in {out}')
    saved={k:os.environ.get(k) for k in ('LIVING_MEMORY_NO_BACKGROUND','LIVING_MEMORY_ROOT')}
    os.environ['LIVING_MEMORY_NO_BACKGROUND']='1';os.environ['LIVING_MEMORY_ROOT']=str(store)
    try:return _build(out,store,models,domain,generate,notes,skip_generate,tags)
    finally:
        for k,v in saved.items():
            if v is None:os.environ.pop(k,None)
            else:os.environ[k]=v

def _build(out,store,models,domain,generate,notes,skip_generate,tags):
    timings={}
    if not skip_generate:started=time.perf_counter();timings['generate']=generate(out);timings['generate_s']=round(time.perf_counter()-started,1)
    if store.exists():shutil.rmtree(store)
    from core.init_domain import init_domain
    from core.migration import migrate_schema
    from core.repository import atomic_write,canonical_json
    from core import sources
    init_domain(domain,[str(out/'corpus')],store);migrate_schema(store)
    from core.migration import DEFAULT_TAGS
    atomic_write(store/'tag_taxonomy.json',canonical_json({'tags':sorted(set(DEFAULT_TAGS)|set(tags))}))
    for model in models:   # the model only: no store-specific files such as learned weights
        shutil.copytree(model,store/'.models'/model.name,ignore=shutil.ignore_patterns('tokenizer.marshal'))
    sources.EMBED_MAX=10**9;sources.EMBED_SECONDS=10**9
    started=time.perf_counter();synced=sources.sync(store,domain);timings['sync_s']=round(time.perf_counter()-started,1)
    timings['sync']={k:v for k,v in synced.items() if k in ('files','chunks','embedded','pending')} if isinstance(synced,dict) else synced
    if not (isinstance(synced,dict) and synced.get('files')):raise SystemExit(f'the sync indexed no files from {out/"corpus"}: {synced}')
    started=time.perf_counter();timings['notes']=notes(store);timings['notes_s']=round(time.perf_counter()-started,1)
    db=sources.db_path(store,domain);timings['sources_db_mb']=round(db.stat().st_size/2**20,1) if db.exists() else None
    (out/'build.json').write_text(json.dumps(timings,indent=1),encoding='utf-8');return timings

def write_notes(store,domain,specs,namespace,type_tag=NOTE_TYPE_TAG):
    """Notes from SPECS ({type, title, body, status?, supersedes?, tags?}), written as files and indexed once (capture one by
    one is quadratic at this size). Resolved and replaced notes are written with that status straight into the archive, as a
    resolve or supersede leaves them, so the build makes no per-note write. Ids derive from NAMESPACE and the title, so
    rebuilds give the same ids. A note whose title another note supersedes is archived as superseded."""
    import uuid
    from core.notes import build_note,retirement_record
    from core.repository import reconcile,serialize
    ids={n['title']:str(uuid.uuid5(uuid.NAMESPACE_URL,namespace+n['title'])) for n in specs}
    replaced={n['supersedes']:ids[n['title']] for n in specs if n.get('supersedes') in ids}
    counts={'resolved':0,'superseded':0}
    for n in specs:
        tags=['subject/project',type_tag.get(n['type'],'concern/knowledge')]+list(n.get('tags',()))
        old=[ids[n['supersedes']]] if n.get('supersedes') in ids else ()
        path,note,text=build_note(n['title'],n['body'],tags,domain,store,note_type=n['type'],note_id=ids[n['title']],supersedes=old)
        status='superseded' if n['title'] in replaced else n.get('status')
        if status:
            note['status']=status
            if status=='superseded':note['superseded_by']=replaced[n['title']]
            note['last_retirement']=retirement_record('supersede' if status=='superseded' else 'resolve','agent',f"{domain}:{replaced[n['title']]}" if status=='superseded' else None)
            path=path.parent.parent/'archive'/path.name;text=serialize(note);counts[status]+=1
        path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(text.encode('utf-8'))
    reconcile(domain,store,sync_overlay=False,full=True)
    return {'notes':len(specs),'templated':sum(1 for n in specs if not n.get('model')),**counts}

# ---- check -------------------------------------------------------------------------------------------------------------------
STOP=set('a an and are as at be by can do does for from has have how i if in is it its of on or our should that the their them then this to was what when where which who why will with we you'.split())

def content_words(text):return {w for w in re.findall(r'[a-z0-9]+',text.lower()) if w not in STOP and len(w)>2}

def check(files,facts,data,ask_name,retrieval_name,service_name):
    """Problems with the facts and fixtures, as a list of strings (empty when all pass). FILES is the corpus, FACTS {id: fact}
    for the facts in it, ASK_NAME and RETRIEVAL_NAME the fixture files in DATA, SERVICE_NAME(service) the name whose words a
    paraphrase may share with its passage."""
    problems=[]
    from core.repository import find_secrets
    for k,v in files.items():
        if find_secrets(v):problems.append(f'{k}: the credential scanner would redact part of it')
    for fid,f in facts.items():
        n=sum(v.count(f['anchor']) for v in files.values())
        if n!=1:problems.append(f'fact {fid}: anchor {f["anchor"]!r} occurs {n} times in the corpus')
        elif f['anchor'] not in files[f['path']]:problems.append(f'fact {fid}: anchor is not in {f["path"]}')
    ask=data/ask_name
    if ask.is_file():
        fixture=json.loads(ask.read_text(encoding='utf-8'));splits={}
        for c in fixture['cases']:
            for e in c['expect']:
                k=f"{e['source']}/{e['path']}"
                if k not in files:problems.append(f'question {c["question"]!r}: {k} is not a generated file')
                elif e['anchor'] not in files[k]:problems.append(f'question {c["question"]!r}: anchor {e["anchor"]!r} not in {k}')
                elif c.get('fact') in facts and (e['anchor']!=facts[c['fact']]['anchor'] or k!=facts[c['fact']]['path']):problems.append(f'question {c["question"]!r}: expects {k} {e["anchor"]!r}, not the anchor of its fact')
                elif '\n' in e['anchor']:problems.append(f'question {c["question"]!r}: its anchor spans lines')
            if c.get('fact'):splits.setdefault(c['fact'],set()).add(c.get('split'))
            if c.get('kind')=='paraphrase' and c.get('fact') in facts:
                f=facts[c['fact']];qw=content_words(c['question'])-content_words(service_name(f['service']))
                shared=qw&content_words(f['passage']+' '+f.get('code',''))
                if qw and len(shared)/len(qw)>0.34:problems.append(f'paraphrase {c["question"]!r} shares {sorted(shared)} with its passage')
            if c.get('kind')=='negative':
                for term in c.get('absent',[]):
                    if any(term.lower() in v.lower() for v in files.values()):problems.append(f'negative {c["question"]!r}: {term!r} appears in the corpus')
        problems+=[f'fact {k}: questions in both splits' for k,v in splits.items() if len(v)>1]
        retrieval=data/retrieval_name
        if retrieval.is_file():   # a source question, or a note stating a fact's rule, has that fact's split
            fixture=json.loads(retrieval.read_text(encoding='utf-8'));notes={n['key']:n for n in read_jsonl(data/'notes.jsonl')}
            pairs=[(c['question'],c.get('fact'),c.get('split')) for c in fixture.get('sources',[])]
            pairs+=[(c['prompt'],notes[c['note']].get('fact'),c.get('split')) for c in fixture.get('retrieval',[]) if c.get('note') in notes]
            for text,fact,split in pairs:
                if fact in splits and splits[fact]!={split}:problems.append(f'{text!r}: split {split}, but the questions about fact {fact} are {sorted(splits[fact])}')
    return problems
