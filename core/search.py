"""Scoped canonical retrieval; SQLite is a disposable derived view."""
from __future__ import annotations
import hashlib,json,math,re,sqlite3,struct,tempfile,os
from collections import Counter
from functools import lru_cache
from pathlib import Path
from .common import memory_root,canonical_domain,load_bindings,ro_uri
from .repository import inventory,store_lock,digest

# Function words plus conversational filler, so "how is the webcam issue going" searches for "webcam".
STOP=set('''a an the please explain how our works what why when where who which is are was were be been being am do does did done
can could would should will shall may might must you we i me my your it its this that these those they them their there here
to of for and or but in on at by from with about into over under tell show give let lets
going go goes issue issues problem problems still need needs look looking make sure any ideas idea work working fix fixed check
run now just get got know think want like help some thing things also then has have had ok okay yes no thanks thank right
current currently state latest again more much very really'''.split())
MAX_TERMS=32
# Resolved bugs and risks the prompt hook and file hints still offer (their fix is the point), at this share of their fused score.
RESOLVED_TYPES=('bug','risk')  # a strong match is demoted by rank places instead (search_domains)
RESOLVED_FACTOR=0.5
RESOLVED_DEMOTION=1
# A relevance-gate verdict is strong (search.strong) when the title matched, or coverage / similarity clears these bars; tuned on evaluation/fixtures/eval_cross.json.
STRONG_COVERAGE=0.75
STRONG_MARGIN=0.1
# Body coverage also needs a meaning score no lower than the model's threshold minus this (EVAL-1, tuned on the real-store
# fixture 2026-11-15: wrongly kept hits scored 0.17 to 0.35, every expected note 0.44 or more).
COVERAGE_FLOOR_MARGIN=0.05
# With a model, a title that shares exactly two of the prompt's words (and under half its own) vouches for a note only when the note's
# meaning scores at least this (TITLE-PAIR-1, measured 2026-12-05 on the synthetic bank store: two-word title keeps below 0.40 were
# never an expected note, and carried every off-topic injection; three shared words still vouch alone, as expected notes matched that
# way score as low as 0.36). 0 turns it off. A note the model never scored keeps the old test.
TITLE_PAIR_SIMILARITY=0.40
# With no model, a body-coverage hit with no title or alias match also needs this idf_coverage (LEX-1, measured 2026-12-04 on a
# copy of the real store with the model off, 0 against 0.7: false injection 0.625 to 0.438 at the same hit@3 0.476, and no
# gated change on evaluation/fixtures/eval_hard.json configs A, L, D and E).
LEXICAL_IDF_COVERAGE=0.7
# With no model, a kept hit's fused score is multiplied by 1 + this x the share of the prompt's informative words in its title
# (RANK-TITLE-1), so a short note named for the prompt outranks a long note whose body repeats every word. Measured 2026-12-04
# on a copy of the real store with the model off, 0 against 1: hit@3 0.476 to 0.81 at the same false injection 0.438 (every
# value from 0.25 to 4 scored the same), and no change on evaluation/fixtures/eval_hard.json configs A and L.
LEXICAL_TITLE_RANK=1.0
# With no model, a note whose body is longer than this many words is judged on its best block (one top-level bullet or
# paragraph, with the title) instead of its whole body (BIG-NOTE-1): a 40,000-word backlog holds almost every prompt word
# somewhere, so whole-body coverage kept it for unrelated prompts. 0 turns it off.
LEXICAL_BLOCK_WORDS=3000
SNIPPET=450
# A word found in this share of a domain's notes says nothing about which note is meant ("project", "status").
COMMON_SHARE=0.4
COMMON_MIN_NOTES=8

def fold(text):
    """casefold() that keeps the German sharp s: FTS5 stores it as it is, and casefold() makes it 'ss', which then never matches."""
    return '\u00df'.join(part.casefold() for part in text.replace('\u1e9e','\u00df').split('\u00df'))

def terms(text):
    return [t for t in re.findall(r'[^\W_]+',fold(text),re.UNICODE) if t not in STOP and len(t)>1]

@lru_cache(maxsize=1<<16)
def stem(token):
    """Light English suffix folding, close enough to FTS5's porter stemmer for overlap checks."""
    for suffix,keep in (('ies','y'),('sses','ss'),('ing',''),('ed',''),('es',''),('s','')):
        if token.endswith(suffix) and len(token)-len(suffix)>=3:
            return token[:-len(suffix)]+keep
    return token

def stems(text):return {stem(t) for t in set(re.findall(r'[^\W_]+',fold(text),re.UNICODE)) if t not in STOP and len(t)>1}   # terms() without its order, stemming each word once

def df_of(vocab,token):
    """How many notes carry this word. The light stemmer and FTS5's porter differ on a final e ("rotates"/"rotate"), so both spellings count."""
    s=stem(token)
    return max(vocab.get(s,0),vocab.get(s[:-1] if s.endswith('e') else s+'e',0))

def _weighted(text,vocab):
    """[(log(N/df), position, term)] for the distinct terms some note carries, leaving out words most notes carry."""
    total,df=vocab
    ranked=[]
    for position,t in enumerate(dict.fromkeys(terms(text))):
        n=df_of(df,t)
        if n and not (total>=COMMON_MIN_NOTES and n>COMMON_SHARE*total):ranked.append((math.log(total/n),position,t))
    return ranked

def idf_terms(text,vocab,limit=MAX_TERMS//2):
    """The prompt's most informative terms, in prompt order: words no note carries (df=0) cannot match and words most
    notes carry say nothing, so both go; the rest rank by log(N/df), ties to later terms (the task usually comes last).
    vocab is (N, {stem: df}) from `vocabulary`."""
    best=sorted(_weighted(text,vocab),reverse=True)[:limit]
    return [t for _,_,t in sorted(best,key=lambda r:r[1])]

def idf_sum(text,vocab):
    """How much the text says about this domain's notes: the summed log(N/df) of its terms."""
    return sum(w for w,_,_ in _weighted(text,vocab))

def query_terms(text,vocab=None):
    """Distinct search terms. A very long prompt keeps its most informative terms when the notes' vocabulary is known
    (see idf_terms), else its start and end (the question is usually last)."""
    unique=list(dict.fromkeys(terms(text)))
    if len(unique)>MAX_TERMS:
        if vocab and vocab[0]:unique=idf_terms(text,vocab)
        else:unique=unique[:MAX_TERMS//2]+unique[-MAX_TERMS//2:]
    return unique

def domain_dir(domain,root=None):return Path(root or memory_root())/'domains'/canonical_domain(domain,Path(root or memory_root()))
# Bump when the index schema changes, so an index built by older code counts as stale and is rebuilt.
INDEX_VERSION=8
# bm25 weight of the aliases column (learned aliases, core/aliases.py): below the title's 5.0, above the body's 1.0.
ALIAS_WEIGHT=2.0
BM25=f'bm25(notes_fts,5.0,3.0,1.0,{ALIAS_WEIGHT})'
# What stored vectors were made from: the model and how a note becomes embedding text. Separate from INDEX_VERSION,
# so a schema change rebuilds the index without re-embedding every note.
EMBED_VERSION=2
# An installed model's vector identity (EMBED_VERSION, name and pinned revision) is part of the fingerprint, so
# installing, removing or re-pinning it, or changing how notes become embedding text, makes the index stale.
# Without one the fingerprint is unchanged, so lexical indexes built by earlier releases stay fresh.
def _fingerprint(notes,model=None,aliases=None):
    key=[INDEX_VERSION,[(n.get('id'),n['revision']) for n in notes]]
    if model:key.insert(1,model)
    if aliases:key.append(sorted(aliases.items()))   # learned aliases are indexed, so a change makes the index stale
    return hashlib.sha256(json.dumps(key,sort_keys=True).encode()).hexdigest()
# Notes the model ranks this high join the lexical list in reciprocal rank fusion.
SEMANTIC_TOP=20
RRF_K=60

def normalize_file(value):
    """A path as the `files` property stores it: forward slashes, no ./ or trailing slash."""
    text=str(value).strip().replace('\\','/')
    while text.startswith('./'):text=text[2:]
    return text.rstrip('/') if len(text)>1 else text

def file_matches(files,wanted):
    """True when a note's files include this path, or anything under it when it names a folder."""
    wanted=normalize_file(wanted).casefold()
    if not wanted:return bool(files)   # '' is a folder holding everything (runtime.child_path)
    return any(f.casefold()==wanted or f.casefold().startswith(wanted+'/') for f in map(normalize_file,files or []))

def mentions_file(body,path):
    """A body names this path as a whole path token (backslashes count as slashes)."""
    path=normalize_file(path)
    if '/' not in path and '.' not in path:return False   # a bare word is not a file reference
    pattern=r'(?<![\w./-])'+re.escape(path)+r'(?![\w/-])'
    return bool(re.search(pattern,body.replace('\\','/'),re.I))

def _unchanged(note_path,revision):
    """The canonical file still has the exact bytes the index row was built from."""
    try:return digest(Path(note_path).read_bytes())==revision
    except OSError:return False

def active_notes(refs,root=None):
    """{'domain:id': (title, type)} for the active notes among these refs, from the derived index (a hook never
    parses the whole store for a title). A missing index or a retired note is simply absent."""
    root=Path(root or memory_root()).resolve()
    found={}
    for domain in dict.fromkeys(r.split(':',1)[0] for r in refs):
        ids=[r.split(':',1)[1] for r in refs if r.startswith(domain+':')]
        try:
            db_path=domain_dir(domain,root)/'search.sqlite3'
            if not db_path.exists():continue
            db=sqlite3.connect(ro_uri(db_path),uri=True)
            try:rows=db.execute(f"SELECT id,title,type FROM notes WHERE status='active' AND id IN ({','.join('?'*len(ids))})",ids).fetchall()
            finally:db.close()
        except (ValueError,sqlite3.Error):continue
        found.update({f'{domain}:{i}':(title,kind or 'knowledge') for i,title,kind in rows})
    return found

def file_notes(path,domains,root=None,limit=2,ensure_fresh=True):
    """Active notes about a file: those listing it in `files` first, then those naming it in the body;
    newest first within each group. Hooks pass ensure_fresh=False: a missing index gives nothing, and a
    matched row whose canonical file changed since the index was built is skipped rather than trusted."""
    return _file_hits([path],domains,root,limit,ensure_fresh)[path]

def files_notes(paths,domains,root=None,per_file=2,resolved=False):
    """{path: file_notes(path)} for many files in one scan of each domain's index rows (a hook, so never rebuilt): Stop looks up
    every file a shell command or a long edit list touched, which one file_notes call per path would read the index for each time."""
    return _file_hits(list(dict.fromkeys(paths)),domains,root,per_file,False,resolved)

def _file_hits(paths,domains,root,limit,ensure_fresh,resolved=False):
    from .notes import is_interim
    root=Path(root or memory_root()).resolve()
    ranked={p:[] for p in paths}
    for domain in dict.fromkeys(domains):
        try:folder=domain_dir(domain,root)
        except ValueError:continue
        if not (folder/'notes').is_dir():continue   # never create a domain folder just to look in it
        db_path=folder/'search.sqlite3'
        if ensure_fresh:
            with store_lock(root):
                if not _fresh(domain,root,inventory(domain,root,retired=True)):rebuild_index(domain,root)
        if not db_path.exists():continue
        try:
            db=sqlite3.connect(ro_uri(db_path),uri=True)
            try:
                live="status='active'"+(" OR (status='resolved' AND type IN ('bug','risk'))" if resolved else '')
                try:rows=db.execute(f"SELECT id,title,type,updated,files,body,path,revision,sources,file_hashes,status FROM notes WHERE {live}").fetchall()
                except sqlite3.OperationalError:
                    try:rows=[r[:9]+('',r[9]) for r in db.execute(f"SELECT id,title,type,updated,files,body,path,revision,sources,status FROM notes WHERE {live}")]   # an index from before file hashes
                    except sqlite3.OperationalError:rows=[r[:8]+('','',r[8]) for r in db.execute(f"SELECT id,title,type,updated,files,body,path,revision,status FROM notes WHERE {live}")]   # an index from before digests
            finally:db.close()
        except sqlite3.Error:continue
        norm_paths=[(path,normalize_file(path).casefold()) for path in paths]
        for note_id,title,kind,updated,files,body,note_path,revision,digested,hashed,state in rows:
            try:
                listed=json.loads(files) if files and files!='[]' else []
                digest_sources=json.loads(digested) if digested and digested!='[]' else []
                file_hashes=json.loads(hashed) if hashed and hashed!='[]' else []
            except ValueError:
                listed=[]
                digest_sources=[]
                file_hashes=[]
            entries=[normalize_file(f).casefold() for f in listed+[s['path'] for s in digest_sources+file_hashes]]
            plain=None
            intact=None
            for path,wanted_cf in norm_paths:
                if (not wanted_cf and bool(entries)) or (wanted_cf and any(e==wanted_cf or e.startswith(wanted_cf+'/') for e in entries)):group=0
                else:
                    plain=body.replace('\\','/').casefold() if plain is None else plain
                    group=1 if wanted_cf in plain and mentions_file(body,path) else None
                if group is None:continue
                if not ensure_fresh:
                    intact=_unchanged(note_path,revision) if intact is None else intact
                    if not intact:break
                hit={'id':note_id,'domain':domain,'title':title,'type':kind or 'knowledge','updated':str(updated or '')[:10],'revision':revision,
                     'match':'files' if group==0 else 'body','snippet':snippet(body,terms(path))}
                if digest_sources:hit['sources']=digest_sources
                if file_hashes:hit['file_hashes']=file_hashes
                if state=='resolved':hit['status']='resolved'
                if is_interim({'type':kind,'title':title,'body':body}):hit['interim']=True
                ranked[path].append((group,str(updated or ''),hit))
    out={}
    for path,found in ranked.items():
        found.sort(key=lambda r:r[1],reverse=True)  # a resolved note follows the active ones in its group
        found.sort(key=lambda r:(r[0],r[2].get('status')=='resolved'))
        out[path]=[hit for _,_,hit in found[:max(1,limit)]]
    return out
def _embedding_text(note):
    """Title plus summary: what the note is about, without the detail that dilutes a mean vector."""
    from .note_format import sections,plain
    return note['title']+'\n'+plain(sections(note['body']).get('summary',''))

def _vector_identity(root,weighted=True):
    """What stored vectors depend on besides each note's own text: the model (its name and pinned revision), how a note
    becomes embedding text (EMBED_VERSION) and, with semantic_weighting on, the weight snapshot's digest (weighted=False: the
    knowledge base, which embeds unweighted). None without a model."""
    from . import semantic
    name=semantic.installed(root)
    if not name:return None
    found=semantic.weights(root) if weighted else None
    return f"{EMBED_VERSION}:{name}@{semantic.MODELS.get(name,{}).get('revision','')}"+(f"+w{found['digest']}" if found else '')

def _stored_vectors(path,identity):
    """{(note id, revision): vector blob} from the index about to be replaced, when the same model made them.
    Embedding is the slow part of a rebuild and a write changes one note, so the rest are carried over."""
    if not identity or not path.exists():return {}
    try:
        db=sqlite3.connect(ro_uri(path),uri=True)
        try:
            if db.execute('SELECT vectors FROM metadata').fetchone()[0]!=identity:return {}
            return {(note_id,revision):blob for note_id,revision,blob in db.execute('SELECT n.id,n.revision,v.vec FROM vectors v JOIN notes n ON n.rowid=v.rowid')}
        finally:db.close()
    except (sqlite3.Error,TypeError,IndexError):return {}   # an index from before vectors were tracked, or a damaged one

def note_commands(note):
    """The shell commands a note records, for the `commands` column: its `commands` property plus those found in its text (core/commands.py)."""
    explicit=[c for c in (note.get('commands') or []) if isinstance(c,str)]
    try:
        from .commands import extract
        from .note_types import effective_type
        try:kind=effective_type(note)   # a legacy progress note is a status note
        except ValueError:kind=note.get('type')
        return extract(note['title'],note['body'],explicit,kind)
    except Exception as exc:   # a derived hint must never stop an index rebuild
        from .logs import swallowed
        swallowed('search.note_commands',exc,None)
        return explicit

def _index_note(db,domain,n,model,kept,reuse,fresh,aliases=None):
    """Insert one note into a new search index (row, full-text row, lookup tables and vector); return its stems for the vocabulary."""
    from . import semantic
    cmds=note_commands(n)
    values=(domain,n['id'],n.get('prefix','NOTE'),n['title'],n.get('type','knowledge'),n.get('status','active'),n.get('created'),n.get('updated'),n.get('review_by'),n.get('context',''),json.dumps(n.get('tags',[])),n['body'],n['path'],n['digest'],n['revision'],n.get('schema_version',1),json.dumps(n.get('files') or []),json.dumps(cmds),n.get('repo') or '',json.dumps(n.get('sources') or []),json.dumps(n.get('file_hashes') or []),n.get('checked') or '',json.dumps(n['branch']) if n.get('branch') else '')
    cursor=db.execute('INSERT INTO notes VALUES('+','.join('?'*23)+')',values)
    alias=(aliases or {}).get(n['id'],'') if n.get('status','active')=='active' else ''
    words=stems(n['title']+' '+n['body']+' '+alias) if n.get('status','active')=='active' else []
    db.execute('INSERT INTO notes_fts(rowid,title,tags,body,aliases) VALUES(?,?,?,?,?)',(cursor.lastrowid,n['title'],' '.join(n.get('tags',[])),n['body'],alias))
    # Secondary lookup tables for O(log N) file and command matching (REL-P2).
    fpaths=set()
    for raw in list(n.get('files') or [])+[s['path'] for s in (n.get('sources') or [])+(n.get('file_hashes') or []) if isinstance(s,dict) and s.get('path')]:
        nf=normalize_file(raw).casefold()
        if nf:fpaths.add(nf)
    if fpaths:db.executemany('INSERT INTO note_files(path_cf,note_id) VALUES(?,?)',[(p,n['id']) for p in sorted(fpaths)])
    if cmds:
        from .commands import signature
        progs=sorted({sig.program for c in cmds for sig in signature(c) if sig.program})
        if progs:db.executemany('INSERT INTO note_commands(program,note_id) VALUES(?,?)',[(p,n['id']) for p in progs])
    if not model:return words
    blob=kept.get((n['id'],n['revision']))
    if blob is None:
        text=_embedding_text(n)  # same text, same model: the overview unit's embedding
        vector=reuse(text)
        if vector is None:
            vector=model.embed(text)
            if vector:fresh[hashlib.sha256(text.encode('utf-8')).hexdigest()]=vector   # the unit index reuses it below
        blob=semantic.to_blob(vector) if vector else None
    if blob:db.execute('INSERT INTO vectors VALUES(?,?)',(cursor.lastrowid,blob))
    return words

def _unlink_wal(path):
    for suffix in ('-wal','-shm'):
        side=Path(str(path)+suffix)
        try:
            if side.exists():side.unlink()
        except OSError:pass

def rebuild_index(domain,root=None,skipped=None):
    """Rebuild the domain's search index; returns how many notes it holds. A note it cannot hold is left out and,
    when skipped is a list, appended to it as (path, error)."""
    from . import semantic
    root=Path(root or memory_root()).resolve()
    directory=domain_dir(domain,root)
    directory.mkdir(parents=True,exist_ok=True)
    with store_lock(root):
        notes=inventory(domain,root,retired=True)
        model=semantic.load(root)
        identity=_vector_identity(root) if model else None
        kept=_stored_vectors(directory/'search.sqlite3',identity)
        from . import vectors
        reuse=vectors.reuse(domain,root,identity)
        fresh={}
        from . import aliases as learned
        alias_text=learned.indexed(root,domain)
        fd,name=tempfile.mkstemp(prefix='.search-',suffix='.sqlite3',dir=directory)
        os.close(fd)
        db=sqlite3.connect(name)
        try:
            db.execute('PRAGMA journal_mode=WAL')
            db.execute('PRAGMA synchronous=NORMAL')
            db.execute('CREATE TABLE notes(domain TEXT,id TEXT PRIMARY KEY,prefix TEXT,title TEXT,type TEXT,status TEXT,created TEXT,updated TEXT,review_by TEXT,context TEXT,tags TEXT,body TEXT,path TEXT,sha256 TEXT,revision TEXT,schema_version INTEGER,files TEXT,commands TEXT,repo TEXT,sources TEXT,file_hashes TEXT,checked TEXT,branch TEXT)')
            db.execute('CREATE INDEX notes_status_type ON notes(status,type)')
            db.execute('CREATE TABLE note_files(path_cf TEXT NOT NULL,note_id TEXT NOT NULL)')
            db.execute('CREATE INDEX note_files_path ON note_files(path_cf)')
            db.execute('CREATE INDEX note_files_note ON note_files(note_id)')
            db.execute('CREATE TABLE note_commands(program TEXT NOT NULL,note_id TEXT NOT NULL)')
            db.execute('CREATE INDEX note_commands_prog ON note_commands(program)')
            db.execute('CREATE INDEX note_commands_note ON note_commands(note_id)')
            db.execute('CREATE TABLE vocab(stem TEXT PRIMARY KEY,df INTEGER NOT NULL)')
            db.execute("CREATE VIRTUAL TABLE notes_fts USING fts5(title,tags,body,aliases,tokenize='porter unicode61')")
            db.execute('CREATE TABLE metadata(fingerprint TEXT,vectors TEXT)')
            if model:db.execute('CREATE TABLE vectors(rowid INTEGER PRIMARY KEY,vec BLOB NOT NULL)')
            indexed=[]  # one transaction: each note's savepoint below must not commit on its own
            df=Counter()
            db.execute('BEGIN')
            for n in notes:
                # A note whose metadata the index cannot hold (tags: null, status: [1], ...) is left out, not fatal:
                # validate lists it, and rebuilding search for every other note matters more (GOV-3).
                db.execute('SAVEPOINT note')
                try:
                    words=_index_note(db,domain,n,model,kept,reuse,fresh,alias_text)
                except (TypeError,AttributeError,ValueError,sqlite3.Error) as exc:
                    db.execute('ROLLBACK TO note')
                    db.execute('RELEASE note')
                    if skipped is not None:skipped.append((n.get('path'),f'{type(exc).__name__}: {exc}'))
                    from .logs import swallowed
                    swallowed('search.rebuild_index',exc,root)
                    continue
                db.execute('RELEASE note')
                df.update(words)
                indexed.append(n)
            db.executemany('INSERT INTO vocab VALUES(?,?)',df.items())
            db.execute(f'PRAGMA user_version={INDEX_VERSION}')   # update_index changes only an index this code built
            fingerprint=_fingerprint(notes,_vector_identity(root),alias_text)
            db.execute('INSERT INTO metadata VALUES(?,?)',(fingerprint,identity))
            db.commit()
            db.close()
            target=directory/'search.sqlite3'
            from .common import retry_sharing
            _unlink_wal(target)
            retry_sharing(lambda:os.replace(name,target))
        finally:
            db.close()  # before the unit index update, which may replace that file
            reuse.close()
            if os.path.exists(name):os.unlink(name)
            _unlink_wal(name)
        # The unit index follows the note index; a failure costs section-level matches, never the write.
        try:
            from . import vectors
            vectors.update(domain,root,indexed,model,identity,fingerprint,fresh)   # only notes with a row: search maps hits to rows
        except Exception as exc:
            from .logs import swallowed
            swallowed('search.unit_index',exc,root)
    return len(indexed)

def update_index(domain,root=None,skipped=None):
    """Bring the domain's search index in line with the notes by re-indexing only the notes whose file, revision or path
    changed, and dropping rows for notes that are gone. Updates in place inside a WAL transaction under store_lock without
    copying the whole database or loading bodies of unchanged rows (REL-P2). An index built by other code (user_version),
    with another model, or unreadable is rebuilt in full instead. Returns how many notes it holds."""
    from . import semantic
    root=Path(root or memory_root()).resolve()
    directory=domain_dir(domain,root)
    path=directory/'search.sqlite3'
    with store_lock(root):
        if not path.exists():return rebuild_index(domain,root,skipped)
        notes=inventory(domain,root,retired=True)
        from . import aliases as learned
        alias_text=learned.indexed(root,domain)
        fingerprint=_fingerprint(notes,_vector_identity(root),alias_text)
        try:
            db=sqlite3.connect(ro_uri(path),uri=True)
            try:
                version=db.execute('PRAGMA user_version').fetchone()[0]
                stored,stored_identity=db.execute('SELECT fingerprint,vectors FROM metadata').fetchone()
                rows={r[0]:r[1:] for r in db.execute('SELECT id,rowid,sha256,revision,path,status FROM notes')}
                had=dict(db.execute("SELECT n.id,f.aliases FROM notes_fts f JOIN notes n ON n.rowid=f.rowid WHERE f.aliases<>''").fetchall()) if version==INDEX_VERSION else {}
                tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            finally:db.close()
        except (sqlite3.Error,TypeError,ValueError):return rebuild_index(domain,root,skipped)
        # A damaged index (a table missing) is rebuilt, as every write did before update_index, rather than failing each write.
        if version!=INDEX_VERSION or not {'notes','notes_fts','vocab','metadata','note_files','note_commands'}<=tables or ('vectors' in tables)!=bool(stored_identity):
            return rebuild_index(domain,root,skipped)
        current={n['id']:n for n in notes}
        changed=[n for n in notes if n['id'] not in rows or rows[n['id']][1:4]!=(n['digest'],n['revision'],n['path'])
                 or had.get(n['id'],'')!=(alias_text.get(n['id'],'') if n.get('status','active')=='active' else '')]
        moved={n['id'] for n in changed}
        gone=[i for i in rows if i not in current or i in moved]
        if stored==fingerprint and not changed and not gone:return len(rows)
        model=semantic.load(root)
        identity=_vector_identity(root) if model else None
        if identity!=stored_identity:return rebuild_index(domain,root,skipped)   # another model (or none): every stored vector is stale
        from . import vectors
        reuse=vectors.reuse(domain,root,identity)
        fresh={}
        kept={}
        db=None
        listed=len(skipped) if skipped is not None else 0
        try:
            db=sqlite3.connect(path,timeout=5)
            db.execute('PRAGMA journal_mode=WAL')
            db.execute('PRAGMA synchronous=NORMAL')
            df=Counter()
            db.execute('BEGIN')
            if gone:
                # Fetch title and body ONLY for notes being removed or replaced, never for unchanged notes.
                gone_rowids=[rows[nid][0] for nid in gone]
                gone_text={}
                for i in range(0,len(gone_rowids),500):
                    chunk=gone_rowids[i:i+500]
                    for rid,t,b,a in db.execute(f"SELECT n.rowid,n.title,n.body,f.aliases FROM notes n JOIN notes_fts f ON f.rowid=n.rowid WHERE n.rowid IN ({','.join('?'*len(chunk))})",chunk):
                        gone_text[rid]=(t,b+' '+(a or ''))
                for note_id in gone:
                    rowid,_,revision,_,status=rows[note_id]
                    if model:
                        blob=db.execute('SELECT vec FROM vectors WHERE rowid=?',(rowid,)).fetchone()
                        if blob:kept[(note_id,revision)]=blob[0]   # a moved note keeps its vector
                        db.execute('DELETE FROM vectors WHERE rowid=?',(rowid,))
                    db.execute('DELETE FROM note_files WHERE note_id=?',(note_id,))
                    db.execute('DELETE FROM note_commands WHERE note_id=?',(note_id,))
                    db.execute('DELETE FROM notes_fts WHERE rowid=?',(rowid,))
                    db.execute('DELETE FROM notes WHERE rowid=?',(rowid,))
                    if status=='active' and rowid in gone_text:
                        t,b=gone_text[rowid]
                        df.subtract(stems(t+' '+b))
            for n in changed:
                db.execute('SAVEPOINT note')
                try:words=_index_note(db,domain,n,model,kept,reuse,fresh,alias_text)
                except (TypeError,AttributeError,ValueError,sqlite3.Error) as exc:
                    db.execute('ROLLBACK TO note')
                    db.execute('RELEASE note')
                    if skipped is not None:skipped.append((n.get('path'),f'{type(exc).__name__}: {exc}'))
                    from .logs import swallowed
                    swallowed('search.update_index',exc,root)
                    continue
                db.execute('RELEASE note')
                df.update(words)
            for stem_,delta in df.items():
                if delta:db.execute('INSERT INTO vocab VALUES(?,?) ON CONFLICT(stem) DO UPDATE SET df=df+excluded.df',(stem_,delta))
            db.execute('DELETE FROM vocab WHERE df<=0')
            db.execute('UPDATE metadata SET fingerprint=?',(fingerprint,))
            held={r[0] for r in db.execute('SELECT id FROM notes')}
            db.commit()
            db.close()
            db=None
        except sqlite3.DatabaseError as exc:
            # Damage the checks above cannot see: roll back and rebuild from the notes.
            from .logs import swallowed
            swallowed('search.update_index',exc,root)
            if skipped is not None:del skipped[listed:]
            if db is not None:
                try:db.rollback()
                except sqlite3.Error:pass
                db.close()
                db=None
            reuse.close()
            reuse=None
            return rebuild_index(domain,root,skipped)
        finally:
            if db is not None:db.close()
            if reuse is not None:reuse.close()   # before the unit index update, which may replace that file
        indexed=[n for n in notes if n['id'] in held]
        try:vectors.update(domain,root,indexed,model,identity,fingerprint,fresh)   # the unit index already changes only what changed
        except Exception as exc:
            from .logs import swallowed
            swallowed('search.unit_index',exc,root)
    return len(indexed)
def _fresh(domain,root,notes):
    path=domain_dir(domain,root)/'search.sqlite3'
    if not path.exists():return False
    try:
        db=sqlite3.connect(ro_uri(path),uri=True)
        from . import aliases as learned
        try:return db.execute('SELECT fingerprint FROM metadata').fetchone()[0]==_fingerprint(notes,_vector_identity(root),learned.indexed(root,domain))
        finally:db.close()
    except (sqlite3.Error,IndexError,TypeError):return False

# SessionStart rebuilds a stale index of up to this many notes. A larger one is only brought up to date note by note
# (update_index); when it needs a full rebuild, it waits for the next write or `rebuild`.
REFRESH_MAX=1000
def refresh_stale(domain,root=None):
    """Rebuild this domain's index when it is stale (built by older code, or the notes changed outside the scripts).
    Hooks read indexes without checking them, so a stale one means no file hints, no vocabulary and canonical-scan
    search. Stored vectors are reused, so only changed notes are embedded. True when rebuilt."""
    root=Path(root or memory_root()).resolve()
    if not (domain_dir(domain,root)/'notes').is_dir():return False
    with store_lock(root):
        notes=inventory(domain,root,retired=True)
        if _fresh(domain,root,notes):return False
        if len(notes)<=REFRESH_MAX:rebuild_index(domain,root)
        elif _updates_in_place(domain,root):update_index(domain,root)
        else:return False
        return True

def _updates_in_place(domain,root):
    """Whether update_index can bring the index up to date without a full rebuild: this release built it, with this model."""
    try:
        db=sqlite3.connect(ro_uri(domain_dir(domain,root)/'search.sqlite3'),uri=True)
        try:return db.execute('PRAGMA user_version').fetchone()[0]==INDEX_VERSION and (db.execute('SELECT vectors FROM metadata').fetchone()[0] or None)==(_vector_identity(root) or None)
        finally:db.close()
    except (sqlite3.Error,TypeError):return False

def refresh_outdated(domain,root=None):
    """refresh_stale for a domain the session reads but does not write to (scope domains, _global): only when its index
    is missing or another release built it, so a current one costs one PRAGMA, not an inventory. A domain over
    REFRESH_MAX files is left before the inventory, which it would otherwise parse at every SessionStart. True when rebuilt."""
    from .repository import _note_files
    root=Path(root or memory_root()).resolve()
    folder=domain_dir(domain,root)
    path=folder/'search.sqlite3'
    if path.exists():
        try:
            db=sqlite3.connect(ro_uri(path),uri=True)
            try:
                if db.execute('PRAGMA user_version').fetchone()[0]==INDEX_VERSION:return False
            finally:db.close()
        except sqlite3.Error:pass
    if sum(len(_note_files(root,folder/d)) for d in ('notes','archive') if (folder/d).is_dir())>REFRESH_MAX:return False
    return refresh_stale(domain,root)

def _fallback(tokens,notes):
    if not tokens:return []
    wanted={stem(t) for t in tokens}
    counts=[Counter([stem(t) for t in terms(n['title'])]*5+[stem(t) for t in terms(' '.join(n.get('tags',[])))]*3+[stem(t) for t in terms(n['body'])]) for n in notes]
    average=sum(sum(c.values()) for c in counts)/max(1,len(counts))
    result=[]
    frequency_of={t:sum(bool(c[t]) for c in counts) for t in wanted}
    for note,count in zip(notes,counts):
        score=0.0
        for t in wanted:
            frequency=count[t]
            if not frequency:continue
            df=frequency_of[t]
            idf=math.log(1+(len(notes)-df+0.5)/(df+0.5))
            score+=idf*frequency*2.2/(frequency+1.2*(0.25+0.75*sum(count.values())/max(1,average)))
        if score:result.append((note,score))
    return sorted(result,key=lambda item:item[1],reverse=True)

def idf_coverage(matched,informative,df,total):
    """LEX-1: the share of the query's informative words a note holds, each word weighted by how few notes hold it
    (log((N+1)/(df+1))+1, as TitleScorer weighs titles), so a routine word matched while a rarer one is not stays low.
    Words no note in the domain holds (typos, names from outside the store) are left out: no note could match them, and
    counting them cost correct hits on eval_hard.json (rule R1 in the 2026-12-04 measurement)."""
    weight=lambda t:math.log((total+1)/(df.get(t,0)+1))+1
    seen=[t for t in informative if df.get(t,0)] or list(informative)
    whole=sum(weight(t) for t in seen)
    return sum(weight(t) for t in seen if t in matched)/whole if whole else 0.0

_BLOCK_HEADING=re.compile(r'^ {0,3}#{2,4}\s+(.*?)\s*#*\s*$')
_BLOCK_ITEM=re.compile(r'^(?:[-*+]|\d+[.)])\s')

def _blocks(body):
    """BIG-NOTE-1: [(heading, text)], the body cut where a ## to #### heading, a top-level list item or a blank line starts
    something new. Nested list items and indented lines stay with their parent item, also after a blank line (a loose list);
    fenced code stays whole in its block. heading is the nearest heading above the block (None before the first)."""
    from .note_format import _FENCE,lift_summary
    out=[];rows=[];heading=None;fence=None;gap=False
    def close():
        if any(r.strip() for r in rows):out.append((heading,'\n'.join(rows)))
        rows.clear()
    for line in lift_summary(body).split('\n'):
        mark=_FENCE.match(line)
        if fence:
            rows.append(line)
            if mark and mark[1][0]==fence[0] and len(mark[1])>=len(fence) and not line.strip().strip(fence[0]):fence=None
            continue
        if not line.strip():
            gap=True;continue
        if gap:
            gap=False
            if not (rows and _BLOCK_ITEM.match(rows[0]) and line[:1] in (' ','\t')):close()
        if mark:
            fence=mark[1];rows.append(line);continue
        found=_BLOCK_HEADING.match(line)
        if found and found[1]:
            close();heading=found[1];continue
        if _BLOCK_ITEM.match(line):close()
        rows.append(line)
    close()
    return out

def block_coverage(body,title,words,df,total,fts=True):
    """BIG-NOTE-1: (coverage, idf_coverage, snippet) of a long note judged on its best block (_blocks): the share of the
    query's informative words, plain and weighted as idf_coverage weighs them, that one block holds with the title's words
    counted for every block. Ties go to the earlier block. fts matches the words as the index does (porter unicode61, so
    "stopped" finds "stop"); fts=False matches light stems, for the search path with no index (words are then stems).
    None when the body has no block."""
    blocks=_blocks(body)
    if not blocks or not words:return None
    rows={}   # word -> block positions holding it; position -1 is the title
    as_stem=stem if fts else (lambda w:w)   # fts=False passes stems already: stemming twice turns "crossing" into "cross"
    if fts:
        try:
            db=sqlite3.connect(':memory:')
            try:
                db.execute("CREATE VIRTUAL TABLE b USING fts5(body,tokenize='porter unicode61',detail=none)")   # rows only: no positions to store
                db.executemany('INSERT INTO b(rowid,body) VALUES(?,?)',[(0,title)]+[(i+1,f'{heading or ""}\n{text}') for i,(heading,text) in enumerate(blocks)])
                for w in words:rows[w]={r-1 for (r,) in db.execute('SELECT rowid FROM b WHERE b MATCH ?',('"'+w+'"',))}
            finally:db.close()
        except sqlite3.OperationalError:
            fts=False
    if not fts:
        bags=[stems(title)]+[stems(f'{heading or ""} {text}') for heading,text in blocks]
        rows={w:{i-1 for i,bag in enumerate(bags) if as_stem(w) in bag} for w in words}
    best=None
    for i in range(len(blocks)):
        held={w for w in words if i in rows[w] or -1 in rows[w]}
        score=(idf_coverage(held,words,df,total),len(held))
        if best is None or score>best[0]:best=(score,i)
    (rare,count),i=best
    heading,text=blocks[i]
    # The heading label leads even a short block, which snippet() returns unlabeled: a bullet under "Alternatives considered"
    # must not read as what the note decided.
    lead=_label(heading) if heading else ''
    return count/len(words),rare,lead+snippet(text,list(words),SNIPPET-len(lead))

def _judge_by_block(hit,body,words,df,total,root,fts=True):
    """BIG-NOTE-1: with no model, a hit whose body is longer than LEXICAL_BLOCK_WORDS carries its best block's coverage,
    idf_coverage and snippet instead of the whole body's, marked coverageScope 'block'. relevance_gate and strong() read
    those fields, so the note is judged on the block everywhere."""
    from .tuning import value as tuned
    limit=tuned(root,'LEXICAL_BLOCK_WORDS',LEXICAL_BLOCK_WORDS)
    # A block never holds more than the whole note, so a note under the lowest body floor (0.5) cannot pass on its body:
    # skip the work (about 50 ms on a 45,000-word note) unless its title matched and the block's excerpt is still worth showing.
    if not limit or not words or (hit.get('coverage',0)<0.5 and not hit.get('titleOverlap')) or len(body.split())<=limit:return
    from .semantic import threshold
    if threshold(root) is not None:return   # with a model, the meaning check already drops a chance match
    judged=block_coverage(body,hit.get('title',''),list(words),df,total,fts)
    if judged is None:return
    coverage,rare,text=judged
    hit.update(coverage=coverage,relevance=round(coverage,2),idfCoverage=rare,snippet=text,coverageScope='block')

def _coverage_fts(db,tokens,candidate_rowids=None):
    """(rowid -> informative query terms found in title or body, informative terms, common terms, rowid -> idf_coverage,
    informative term -> notes holding it, notes indexed). The last two are empty and 0 when no candidate holds a term.

    Porter-stemmed like the index; tags are excluded because every note carries generic ones.
    When candidate_rowids is given and the vocab table exists, filters common terms via one batched
    vocab query and runs FTS checks only for informative terms over shortlisted candidates (REL-P2)."""
    if candidate_rowids is not None:
        cands=sorted(set(candidate_rowids))
        try:
            total=db.execute("SELECT count(*) FROM notes WHERE status='active'").fetchone()[0]
            ask=sorted({v for t in tokens for v in (stem(t),stem(t)[:-1] if stem(t).endswith('e') else stem(t)+'e')})
            vdf=dict(db.execute(f"SELECT stem,df FROM vocab WHERE stem IN ({','.join('?'*len(ask))})",ask).fetchall()) if ask else {}
            common={t for t in tokens if total>=COMMON_MIN_NOTES and df_of(vdf,t)>COMMON_SHARE*total}
            informative=[t for t in tokens if t not in common]
            found=Counter();held={}
            if cands and informative:
                shortlist=set(cands)
                for t in informative:   # filtered here: with `rowid IN (...)` SQLite runs the match once per candidate (seconds at 2,000 notes)
                    for (rowid,) in db.execute('SELECT rowid FROM notes_fts WHERE notes_fts MATCH ?',('{title body} : "'+t+'"',)):
                        if rowid not in shortlist:continue
                        found[rowid]+=1;held.setdefault(rowid,set()).add(t)
            # Note counts for idf_coverage from the same FTS match that found the words: the vocab table's light stems
            # miss forms Porter folds ("stopped" for "stop"), which would leave a matchable word out of the weights.
            indexed=db.execute('SELECT count(*) FROM notes_fts').fetchone()[0] if held else 0
            df={t:db.execute('SELECT count(*) FROM notes_fts WHERE notes_fts MATCH ?',('{title body} : "'+t+'"',)).fetchone()[0] for t in informative} if held else {}
            return found,informative,common,{rowid:idf_coverage(words,informative,df,indexed) for rowid,words in held.items()},df,indexed
        except sqlite3.OperationalError:
            pass   # older index without vocab table: fall back to full FTS scan
    total=db.execute('SELECT count(*) FROM notes_fts').fetchone()[0]
    matches={t:{rowid for (rowid,) in db.execute('SELECT rowid FROM notes_fts WHERE notes_fts MATCH ?',('{title body} : "'+t+'"',))} for t in tokens}
    common={t for t,rows in matches.items() if total>=COMMON_MIN_NOTES and len(rows)>COMMON_SHARE*total}
    found=Counter();held={}
    for t,rows in matches.items():
        if t in common:continue
        for rowid in rows:found[rowid]+=1;held.setdefault(rowid,set()).add(t)
    informative=[t for t in tokens if t not in common]
    df={t:len(matches[t]) for t in informative}
    return found,informative,common,{rowid:idf_coverage(words,informative,df,total) for rowid,words in held.items()},df,total

def _common_fallback(tokens,notes):
    if len(notes)<COMMON_MIN_NOTES:return set()
    bags=[stems(n['title'])|stems(n['body']) for n in notes]
    return {t for t in tokens if sum(stem(t) in bag for bag in bags)>COMMON_SHARE*len(notes)}

SENTENCE_END=re.compile(r'[.!?]\s')
HEADING_MAX=60   # characters of a section heading in a snippet label

def _sections(body):
    """(text, [(offset, heading)]): the body as one line of plain text, with where each ## section starts in it (heading None
    before the first heading). A ## line inside a fenced code block is text, as note_format.split treats it. The text equals
    plain(body) with whitespace collapsed."""
    from .note_format import _FENCE,_H2,plain,lift_summary
    parts=[[None,[]]];fence=None
    for line in lift_summary(body).split('\n'):
        mark=_FENCE.match(line)
        if fence:
            parts[-1][1].append(line)
            if mark and mark[1][0]==fence[0] and len(mark[1])>=len(fence) and not line.strip().strip(fence[0]):fence=None
            continue
        if mark:fence=mark[1]
        found=None if mark else _H2.match(line.strip())
        if found:parts.append([found[1],[]])
        else:parts[-1][1].append(line)
    text='';marks=[]
    for heading,lines in parts:
        flat=' '.join(plain('\n'.join(lines)).split())
        if not flat:continue
        if text:text+=' '
        marks.append((len(text),heading));text+=flat
    return text,marks

def _label(heading):
    heading=' '.join(str(heading).split())
    return '§ '+(heading if len(heading)<=HEADING_MAX else heading[:HEADING_MAX-1].rstrip()+'…')+': '

def snippet(body,tokens,width=SNIPPET):
    """The window that holds the most different query words (then the tightest, then the most matches), whitespace collapsed
    and cut at words. It starts where the sentence or section holding its first match starts, when that is near and every word
    that won still fits, and each ## section in it is marked "§ Heading: ", so a rejected option or a negation is not read as
    what the note decided (Phase 5, 2026-12-04). Counting different words first keeps a word repeated in filler from winning.
    Labels count toward width."""
    text,marks=_sections(body)
    if len(text)<=width:return text
    wanted={stem(t) for t in tokens}
    hits=[(m.start(),m.end(),w) for m in re.finditer(r'[^\W_]+',text) if (w:=stem(fold(m[0]))) in wanted]
    room=width-len(_label('x'*HEADING_MAX))   # what the excerpt keeps when a full-length label leads it
    start=0
    if hits:
        import bisect
        at=[h for h,_,_ in hits]
        def window(i):return hits[i:bisect.bisect_left(at,at[i]+width)]   # only the hits a window holds are scored
        def score(i):
            first={}
            for h,e,w in window(i):first.setdefault(w,(h,e))
            return len(first),-(max(h for h,_ in first.values())-at[i]),len(window(i))
        i=max(range(len(hits)),key=score)   # ties keep the earliest
        best=at[i];first={}
        for h,e,w in window(i):first.setdefault(w,(h,e))
        reach=max(e for _,e in first.values())   # the end of the last word that won: it must stay in the excerpt
        opening=max([o for o,_ in marks if o<=best]+[m.end() for m in SENTENCE_END.finditer(text,0,best)])
        if best-opening<=width//2 and reach-opening<=room:start=opening
        else:
            start=max(0,min(best-width//5,reach-room))
            if start and text[start-1]!=' ':
                space=text.find(' ',start,best)
                start=space+1 if space>=0 else start
    head=next((h for o,h in reversed(marks) if o<=start),None)
    lead=_label(head) if head else ''
    inline=lambda a,b:[(o,_label(h)) for o,h in marks if a<o<b and h]
    budget=width-len(lead)-sum(len(l) for _,l in inline(start,start+width))
    end=min(len(text),start+max(budget,width//3))
    if end<len(text):
        space=text.rfind(' ',start,end)
        if space>start:end=space
    out='';pos=start
    for o,l in inline(start,end):out+=text[pos:o]+l;pos=o
    return ('… ' if start else '')+lead+out+text[pos:end]+(' …' if end<len(text) else '')

def vocabulary(domains,root=None,wanted=None):
    """(N, {stem: df}) over the active notes of these domains, from their indexes (read-only: a hook never rebuilds).
    An index built before the vocabulary table existed adds nothing. wanted, when given, limits the stems read."""
    root=Path(root or memory_root()).resolve()
    total=0
    df=Counter()
    ask=sorted({v for w in (wanted or ()) for v in (stem(w),stem(w)[:-1] if stem(w).endswith('e') else stem(w)+'e')})
    for domain in dict.fromkeys(domains):
        try:
            db_path=domain_dir(domain,root)/'search.sqlite3'
            if not db_path.exists():continue
            db=sqlite3.connect(ro_uri(db_path),uri=True)
            try:
                count=db.execute("SELECT count(*) FROM notes WHERE status='active'").fetchone()[0]
                if wanted is None:rows=db.execute('SELECT stem,df FROM vocab').fetchall()
                else:rows=[r for i in range(0,len(ask),500) for r in db.execute(f"SELECT stem,df FROM vocab WHERE stem IN ({','.join('?'*len(ask[i:i+500]))})",ask[i:i+500])]
            finally:db.close()
        except (ValueError,sqlite3.Error):continue
        total+=count
        df.update(dict(rows))
    return total,dict(df)

def _row_to_note(domain,row):
    rowid,nid,title,kind,status,updated,tags,note_path,revision,digested,hashed,files=row
    try:tag_list=json.loads(tags) if tags and tags!='[]' else []
    except ValueError:tag_list=[]
    note={'id':nid,'domain':domain,'title':title,'type':kind or 'knowledge','status':status or 'active','updated':updated,'tags':tag_list,'path':note_path,'revision':revision,'_rowid':rowid}
    if digested and digested!='[]':
        try:note['sources']=json.loads(digested)
        except ValueError:pass
    if hashed and hashed!='[]':
        try:note['file_hashes']=json.loads(hashed)
        except ValueError:pass
    if files and files!='[]':
        try:note['files']=json.loads(files)
        except ValueError:pass
    return note

def _filter_matches(note,filters):
    for k,v in filters.items():
        if k=='tag':
            tags=note.get('tags',[])
            wanted=v if isinstance(v,(list,tuple,set)) else [v]
            if not all(t in tags for t in wanted):return False
        elif k=='type':
            wanted=v if isinstance(v,(list,tuple,set)) else [v]
            if note.get('type') not in wanted:return False
        elif k=='file':
            if not file_matches(note.get('files'),v):return False
        elif k=='status':
            if v!='any' and note.get('status','active')!=v:return False
        elif k=='folder':   # a note folder and everything under it
            from .note_folders import folder_of,inside
            if not inside(folder_of(note.get('path') or ''),v):return False
        elif k=='id':   # a set of note ids (pdf: the notes of one project)
            if note.get('id') not in v:return False
        elif note.get(k)!=v:return False
    return True

def _match(joiner,tokens,root):
    """The FTS5 query for these terms. With learned_aliases off, the aliases column is left out: an index built while it was on
    still holds alias text until its next refresh."""
    from .aliases import enabled
    match=joiner.join('"'+t+'"' for t in tokens)
    return match if enabled(load_bindings(root)) else '{title tags body} : ('+match+')'

def _search_index_readonly(query,tokens,domain,limit,root,filters,resolved,keep=None):
    """Lock-free, parse-free search over search.sqlite3 for hooks (ensure_fresh=False, REL-P2).
    Verifies only shortlisted hits against their canonical files via _unchanged(). keep filters the hits before their
    snippets are made: the relevance gate drops most of them, and a snippet is the slowest part of a hit."""
    from .notes import is_interim
    try:db_path=domain_dir(domain,root)/'search.sqlite3'
    except ValueError:return []
    if not db_path.exists():return []
    try:
        db=sqlite3.connect(ro_uri(db_path),uri=True)
    except sqlite3.Error:return []
    try:
        where="1=1" if (filters and 'status' in filters) else ("status='active' OR (status='resolved' AND type IN ('bug','risk'))" if resolved else "status='active'")
        try:raw_rows=db.execute(f"SELECT rowid,id,title,type,status,updated,tags,path,revision,sources,file_hashes,files FROM notes WHERE {where}").fetchall()
        except sqlite3.OperationalError:
            try:raw_rows=[r[:9]+('','',r[9]) for r in db.execute(f"SELECT rowid,id,title,type,status,updated,tags,path,revision,files FROM notes WHERE {where}")]
            except sqlite3.OperationalError:raw_rows=[r+('','','[]') for r in db.execute(f"SELECT rowid,id,title,type,status,updated,tags,path,revision FROM notes WHERE {where}")]
        active=[_row_to_note(domain,r) for r in raw_rows]
        if filters:
            active=[n for n in active if _filter_matches(n,filters)]
        if not active:
            LAST_SEMANTIC[domain]={'backend':'lexical'}
            return []
        ids={n['id']:n for n in active}
        found=[]
        listed=set()
        for joiner in (' AND ',' OR '):
            match=_match(joiner,tokens,root)
            batch=db.execute(f'SELECT n.id,{BM25},n.rowid FROM notes_fts JOIN notes n ON n.rowid=notes_fts.rowid WHERE notes_fts MATCH ? ORDER BY {BM25}',(match,)).fetchall()
            found+=[row for row in batch if row[0] in ids and row[0] not in listed]
            listed|={row[0] for row in batch}
            if sum(ids[r[0]].get('status','active')=='active' for r in found)>=limit or len(tokens)==1:break
        ranked=[(ids[note_id],-score) for note_id,score,_ in found]
        similarity,units,semantic_info=_semantic(db,query,ids,root,domain,[note_id for note_id,_,_ in found])
        engine='fts5'
        if similarity is not None:
            engine='fts5+semantic'
            ranked=_fuse(ranked,similarity,ids)
        room=max(1,min(100,limit))
        if resolved:
            spent={'active':0,'resolved':0}
            kept=[]
            for note,score in ranked:
                kind='resolved' if note.get('status','active')=='resolved' else 'active'
                if spent[kind]<room+5:  # small slack in case a row fails _unchanged
                    spent[kind]+=1
                    kept.append((note,score))
            shortlist=kept
            max_out=2*room
        else:
            shortlist=ranked[:room+5]
            max_out=room
        cand_rowids=[note['_rowid'] for note,_ in shortlist]
        per_row,informative,common,weighted,df,total=_coverage_fts(db,tokens,cand_rowids)
        coverage={note['id']:per_row.get(note['_rowid'],0)/max(1,len(informative)) if informative else 0.0 for note,_ in shortlist}
        rarity={note['id']:weighted.get(note['_rowid'],0.0) for note,_ in shortlist}
        bodies={}
        if cand_rowids:
            marks=','.join('?'*len(cand_rowids))
            bodies=dict(db.execute(f'SELECT rowid,body FROM notes WHERE rowid IN ({marks})',cand_rowids).fetchall())
    except sqlite3.Error:
        return []
    finally:
        db.close()
    wanted={stem(t) for t in tokens if t not in common}
    from . import aliases as learned
    named=learned.matched(root,domain,{stem(t) for t in tokens})
    output=[]
    spent={'active':0,'resolved':0}
    for note,score in shortlist:
        if not _unchanged(note['path'],note['revision']):continue
        kind='resolved' if note.get('status','active')=='resolved' else 'active'
        if resolved and spent[kind]>=room:continue
        if len(output)>=max_out:break
        spent[kind]+=1
        body=bodies.get(note['_rowid'],'')
        title=stems(note['title'])
        field='title' if wanted&title else 'tags' if wanted&stems(' '.join(note.get('tags',[]))) else 'body'
        output.append({'id':note['id'],'domain':domain,'path':note['path'],'title':note['title'],'type':note.get('type','knowledge'),'updated':str(note.get('updated') or '')[:10],
                       'tags':note.get('tags',[]),'status':note.get('status','active'),'snippet':None,'score':score,'rank':len(output)+1,'engine':engine,
                       'revision':note['revision'],'sourceField':field,'sourceScope':'active','coverage':coverage[note['id']],
                       'titleOverlap':len(wanted&title),'titleTerms':len(title),'aliasOverlap':len(named.get(note['id'],())) if note.get('status','active')=='active' else 0,'queryTerms':len(wanted),'relevance':round(coverage[note['id']],2),'idfCoverage':rarity[note['id']]})
        _judge_by_block(output[-1],body,informative,df,total,root)
        if note.get('sources'):output[-1]['sources']=note['sources']
        if note.get('file_hashes'):output[-1]['file_hashes']=note['file_hashes']
        if is_interim({'type':note.get('type'),'title':note['title'],'body':body}):output[-1]['interim']=True
        if similarity is not None:output[-1].update(similarity=round(similarity.get(note['id'],0.0),4),similarityScored=note['id'] in similarity)
        output[-1]['backend']=semantic_info['backend']
        if semantic_info.get('reason'):output[-1]['backendReason']=semantic_info['reason']
        if note['id'] in units and 'coverageScope' not in output[-1]:output[-1]['units']=units[note['id']]   # a block-judged hit is delivered as its block (snippet)
    LAST_SEMANTIC[domain]=semantic_info
    if keep:output=keep(output)
    for hit in output:
        if hit['snippet'] is None:hit['snippet']=snippet(bodies.get(ids[hit['id']]['_rowid'],''),tokens)
    return output

def search_domain(query,domain,limit=3,root=None,filters=None,rebuild=False,resolved=False,ensure_fresh=True,keep=None):
    """keep filters the hits of a lock-free search (ensure_fresh=False); any other search leaves the filter to its caller."""
    from .notes import is_interim
    root=Path(root or memory_root()).resolve()
    tokens=query_terms(query)
    domain=canonical_domain(domain,root)
    if not tokens:return []
    if not ensure_fresh and not rebuild:
        return _search_index_readonly(query,tokens,domain,limit,root,filters,resolved,keep)
    with store_lock(root):
        notes=inventory(domain,root,retired=True)
        fresh=_fresh(domain,root,notes)
        if not fresh and rebuild:
            rebuild_index(domain,root)
            fresh=True
        if filters and not fresh:raise ValueError('stale_filtered_index: rebuild required before filtered search')
        # resolved: a resolved bug or risk stays a candidate (the prompt hook's lookup); everything else retired stays out
        active=[n for n in notes if n.get('status','active')=='active' or (resolved and n.get('status')=='resolved' and n.get('type') in RESOLVED_TYPES)]
        if filters:
            # Filters narrow the active notes; retired ones need an explicit status filter.
            active=[n for n in (notes if 'status' in filters else active) if _filter_matches(n,filters)]
        ranked=[]
        engine='canonical_bm25'
        coverage={}
        rarity={}
        df={}
        common=set()
        similarity=None
        units={}
        semantic_info={'backend':'lexical'}
        if fresh:
            engine='fts5'
            db=sqlite3.connect(ro_uri(domain_dir(domain,root)/'search.sqlite3'),uri=True)
            try:
                ids={n['id']:n for n in active}
                found=[]
                listed=set()
                # Notes with every term first; when they do not fill the limit, notes with some terms follow, so one
                # weak all-terms match cannot hide a note whose title carries most of the query.
                for joiner in (' AND ',' OR '):
                    match=_match(joiner,tokens,root)
                    batch=db.execute(f'SELECT n.id,{BM25},n.rowid FROM notes_fts JOIN notes n ON n.rowid=notes_fts.rowid WHERE notes_fts MATCH ? ORDER BY {BM25}',(match,)).fetchall()
                    found+=[row for row in batch if row[0] in ids and row[0] not in listed]
                    listed|={row[0] for row in batch}
                    if sum(ids[r[0]].get('status','active')=='active' for r in found)>=limit or len(tokens)==1:break   # resolved notes fill no slot
                rows=found
                ranked=[(ids[note_id],-score) for note_id,score,_ in rows]
                similarity,units,semantic_info=_semantic(db,query,ids,root,domain,[note_id for note_id,_,_ in rows])
                rowids_by_id={note_id:rowid for note_id,_,rowid in rows}
                if similarity is not None:
                    engine='fts5+semantic'
                    ranked=_fuse(ranked,similarity,ids)
                    missing=[note['id'] for note,_ in ranked if note['id'] not in rowids_by_id]
                    if missing:
                        marks=','.join('?'*len(missing))
                        rowids_by_id.update(db.execute(f'SELECT id,rowid FROM notes WHERE id IN ({marks})',missing).fetchall())
                cand_rowids=[rowids_by_id[note['id']] for note,_ in ranked if note['id'] in rowids_by_id]
                per_row,informative,common,weighted,word_df,indexed=_coverage_fts(db,tokens,cand_rowids)
                coverage={note['id']:per_row.get(rowids_by_id.get(note['id']),0)/max(1,len(informative)) if informative else 0.0 for note,_ in ranked}
                rarity={note['id']:weighted.get(rowids_by_id.get(note['id']),0.0) for note,_ in ranked}
            finally:db.close()
        else:
            ranked=_fallback(tokens,active)
            common=_common_fallback(tokens,notes)
        wanted={stem(t) for t in tokens if t not in common}
        if not fresh and wanted:   # no index: the words' note counts come from the inventory, as _common_fallback's do
            bags=[stems(n['title'])|stems(n['body']) for n in notes]
            df={t:sum(t in bag for bag in bags) for t in wanted}
        from . import aliases as learned
        named=learned.matched(root,domain,{stem(t) for t in tokens})
        output=[]
        room=max(1,min(100,limit))
        if resolved:   # a resolved note never takes an active note's slot: each kind keeps up to `limit` hits, in ranked order
            spent={'active':0,'resolved':0}
            kept=[]
            for note,score in ranked:
                kind='resolved' if note.get('status','active')=='resolved' else 'active'
                if spent[kind]<room:
                    spent[kind]+=1
                    kept.append((note,score))
            ranked=kept
            room=2*room
        for note,score in ranked[:room]:
            title=stems(note['title'])
            if note['id'] not in coverage:
                held=wanted&(title|stems(note['body']))
                coverage[note['id']]=len(held)/len(wanted) if wanted else 0.0
                rarity[note['id']]=idf_coverage(held,wanted,df,len(notes)) if wanted else 0.0
            field='title' if wanted&title else 'tags' if wanted&stems(' '.join(note.get('tags',[]))) else 'body'
            output.append({'id':note['id'],'domain':domain,'path':note['path'],'title':note['title'],'type':note.get('type','knowledge'),'updated':str(note.get('updated') or '')[:10],
                           'tags':note.get('tags',[]),'status':note.get('status','active'),'snippet':snippet(note['body'],tokens),'score':score,'rank':len(output)+1,'engine':engine,
                           'revision':note['revision'],'sourceField':field,'sourceScope':'active','coverage':coverage[note['id']],
                           'titleOverlap':len(wanted&title),'titleTerms':len(title),'aliasOverlap':len(named.get(note['id'],())) if note.get('status','active')=='active' else 0,'queryTerms':len(wanted),'relevance':round(coverage[note['id']],2),'idfCoverage':rarity.get(note['id'],0.0)})
            if fresh:_judge_by_block(output[-1],note['body'],informative,word_df,indexed,root)
            else:_judge_by_block(output[-1],note['body'],wanted,df,len(notes),root,fts=False)   # no index: stems, as the coverage above
            if note.get('sources'):output[-1]['sources']=note['sources']
            if note.get('file_hashes'):output[-1]['file_hashes']=note['file_hashes']
            if is_interim(note):output[-1]['interim']=True
            if similarity is not None:output[-1].update(similarity=round(similarity.get(note['id'],0.0),4),similarityScored=note['id'] in similarity)
            output[-1]['backend']=semantic_info['backend']
            if semantic_info.get('reason'):output[-1]['backendReason']=semantic_info['reason']
            # Scored units, best first: the prompt hook picks its evidence from them; the CLI shows their headings.
            if note['id'] in units and 'coverageScope' not in output[-1]:output[-1]['units']=units[note['id']]   # a block-judged hit is delivered as its block (snippet)
        LAST_SEMANTIC[domain]=semantic_info
        return output

def sibling_search(query,domain,root=None,limit=5):
    """search_domain for another project's portable notes (knowledge, bug and runbook notes that are active and have no project/ tag),
    from its search.sqlite3 alone: nothing is parsed and nothing is rebuilt, so a hook can afford a few of these. A missing index
    gives []; a stale one may name a note that changed since, which the caller checks (_unchanged). Hits are search_domain's hits
    (gate keys included) for the same query, without units, with sources and file_hashes for digests.mark."""
    from .notes import is_interim
    root=Path(root or memory_root()).resolve()
    tokens=query_terms(query)
    try:path=domain_dir(domain,root)/'search.sqlite3'
    except ValueError:return []
    if not tokens or not path.exists():return []
    try:
        db=sqlite3.connect(ro_uri(path),uri=True)
        try:
            ids={}
            for note_id,title,kind,updated,note_path,revision in db.execute("SELECT id,title,type,updated,path,revision FROM notes WHERE status='active' AND type IN ('knowledge','bug','runbook') AND tags NOT LIKE '%\"project/%'"):
                ids[note_id]={'id':note_id,'title':title,'type':kind,'updated':updated,'path':note_path,'revision':revision,'status':'active'}
            if not ids:return []
            found=[]
            listed=set()
            for joiner in (' AND ',' OR '):   # as search_domain: notes with every term first, then notes with some
                match=_match(joiner,tokens,root)
                batch=db.execute(f'SELECT n.id,{BM25},n.rowid FROM notes_fts JOIN notes n ON n.rowid=notes_fts.rowid WHERE notes_fts MATCH ? ORDER BY {BM25}',(match,)).fetchall()
                found+=[row for row in batch if row[0] in ids and row[0] not in listed]
                listed|={row[0] for row in batch}
                if len(found)>=limit or len(tokens)==1:break
            ranked=[(ids[note_id],-score) for note_id,score,_ in found]
            per_row,informative,common,weighted,df,total=_coverage_fts(db,tokens)
            coverage={note_id:per_row.get(rowid,0)/max(1,len(informative)) for note_id,_,rowid in found} if informative else {note_id:0.0 for note_id,_,_ in found}
            rarity={note_id:weighted.get(rowid,0.0) for note_id,_,rowid in found}
            from . import semantic
            similarity,_,info=_semantic(db,query,ids,root,domain,[note_id for note_id,_,_ in found]) if semantic.load(root) else (None,{},{'backend':'lexical'})   # no model: nothing to score, so no unit index is opened
            if similarity is not None:
                ranked=_fuse(ranked,similarity,ids)
                rowids=dict(db.execute('SELECT id,rowid FROM notes').fetchall())
                for note,_ in ranked:
                    if note['id'] not in coverage:
                        coverage[note['id']]=per_row.get(rowids[note['id']],0)/max(1,len(informative)) if informative else 0.0
                        rarity[note['id']]=weighted.get(rowids[note['id']],0.0)
            ranked=ranked[:max(1,min(100,limit))]
            bodies={i:(b,t) for i,b,t in db.execute(f"SELECT id,body,tags FROM notes WHERE id IN ({','.join('?'*len(ranked))})",[n['id'] for n,_ in ranked])} if ranked else {}
            # Where a note was made from: digests.mark withholds a hit whose file is now in a hidden document folder, as for local hits.
            try:made={i:(s,f) for i,s,f in db.execute(f"SELECT id,sources,file_hashes FROM notes WHERE id IN ({','.join('?'*len(ranked))})",[n['id'] for n,_ in ranked])} if ranked else {}
            except sqlite3.OperationalError:made={}   # an index from before these columns
        finally:db.close()
    except (sqlite3.Error,TypeError,IndexError):return []
    wanted={stem(t) for t in tokens if t not in common}
    from . import aliases as learned
    named=learned.matched(root,domain,{stem(t) for t in tokens})
    output=[]
    for note,score in ranked:
        title=stems(note['title'])
        body,tags=bodies.get(note['id'],('','[]'))
        try:tags=json.loads(tags or '[]')
        except ValueError:tags=[]
        output.append({'id':note['id'],'domain':domain,'path':note['path'],'title':note['title'],'type':note['type'],'updated':str(note['updated'] or '')[:10],'tags':tags,
                       'status':'active','snippet':snippet(body,tokens),'score':score,'rank':len(output)+1,'engine':'fts5+semantic' if similarity is not None else 'fts5','revision':note['revision'],
                       'sourceScope':'active','coverage':coverage[note['id']],'titleOverlap':len(wanted&title),'titleTerms':len(title),'aliasOverlap':len(named.get(note['id'],())) if note.get('status','active')=='active' else 0,'queryTerms':len(wanted),'relevance':round(coverage[note['id']],2),'idfCoverage':rarity[note['id']],'backend':info['backend']})
        _judge_by_block(output[-1],body,informative,df,total,root)
        if is_interim({'type':note['type'],'title':note['title'],'body':body}):output[-1]['interim']=True
        if similarity is not None:output[-1].update(similarity=round(similarity.get(note['id'],0.0),4),similarityScored=note['id'] in similarity)
        for key,raw in zip(('sources','file_hashes'),made.get(note['id'],('',''))):
            if raw and raw!='[]':
                try:output[-1][key]=json.loads(raw)
                except ValueError:pass
    return output

_queries={}
def _query_vector(model,query,weighted=True):
    """The query's embedding, computed once per process for a query searched in several domains."""
    key=(id(model),getattr(model,'weights_digest',None) if weighted else None,query)   # the same model reweighted embeds the query differently
    if key not in _queries:
        if len(_queries)>64:_queries.clear()
        _queries[key]=model.embed(query,weighted) if weighted is not True else model.embed(query)
    return _queries[key]

def _similarities(db,query,ids,root):
    """note id -> cosine with the query over the note-level vectors in search.sqlite3; None when the index or model has
    no vectors. The fallback when the unit index (core/vectors.py) is missing or stale."""
    from . import semantic
    model=semantic.load(root)
    if not model:return None
    try:
        # Vectors made with another model or weight snapshot (a reweight not yet rebuilt here) are not comparable: lexical only.
        if db.execute('SELECT vectors FROM metadata').fetchone()[0]!=_vector_identity(root):return None
        rows=db.execute('SELECT n.id,v.vec FROM vectors v JOIN notes n ON n.rowid=v.rowid').fetchall()
    except (sqlite3.Error,TypeError):return None   # built before the model was installed, or without it
    try:wanted=_query_vector(model,query)
    except (ValueError,struct.error):return None
    if wanted is None:return {}
    return {note_id:semantic.cosine(wanted,semantic.from_blob(blob)) for note_id,blob in rows if note_id in ids}

# How the semantic channel is served; the eval reads it. units: the unit index (core/vectors.py) when fresh;
# notes: only the note-level vectors in search.sqlite3 (the behaviour before units).
SEMANTIC_SOURCE='units'
# The best word matches whose units are scored by meaning. A common word matches most of a store, and scoring every
# unit of those notes took seconds at 2,000 notes; the notes closest in meaning are found on their own (top_notes).
SEMANTIC_LEXICAL=200
# domain -> the last search's semantic info (backend, reason, candidate counts, ms), for diagnostics in this process.
LAST_SEMANTIC={}

def _semantic(db,query,ids,root,domain,lexical):
    """(note id -> similarity, or None without a model; note id -> scored units; info) for one domain.

    The unit index finds candidates by meaning on its own, so a note with no query word can rank, each scored by its
    best unit. Lexical candidates are scored too, so the relevance gate sees every hit's similarity. info: backend
    (native, python, notes or lexical), reason when not native, candidate counts and milliseconds. A missing or stale
    unit index falls back to the note-level vectors; nothing here raises for a missing model or extension."""
    import time
    from . import semantic,vectors
    started=time.perf_counter()
    info={'backend':'lexical'}
    model=semantic.load(root)
    identity=_vector_identity(root) if model else None
    try:fingerprint=db.execute('SELECT fingerprint FROM metadata').fetchone()[0]
    except (sqlite3.Error,TypeError):fingerprint=None
    index,reason=vectors.open_index(domain,root,fingerprint,identity,model.dim if model else 0) if SEMANTIC_SOURCE=='units' else (None,'units_off')
    wanted_ids=[i for i in lexical if i in ids][:SEMANTIC_LEXICAL]
    try:
        wanted=None
        if model:
            try:wanted=_query_vector(model,query)
            except (ValueError,struct.error):wanted=None
        if index is not None and model and index.vectors:
            similarity={}
            if wanted is not None:similarity=dict(index.top_notes(wanted,ids,SEMANTIC_TOP))
            info.update(backend=index.backend,vectors=index.vectors,semantic_candidates=len(similarity))   # top_notes may fall back to python
            units=index.units(wanted,list(dict.fromkeys(wanted_ids+list(similarity))))
            for note_id,rows in units.items():
                scored=[u['similarity'] for u in rows if u['similarity'] is not None]
                if scored and note_id not in similarity:similarity[note_id]=max(scored)
            if index.reason:info['reason']=index.reason
        else:
            similarity=_similarities(db,query,ids,root) if model else None
            units=index.units(None,wanted_ids) if index is not None else {}
            if similarity is not None:info.update(backend='notes',reason=reason or 'no_unit_vectors')
            elif reason:info['reason']=reason
        info.update(lexical_candidates=len(lexical),ms=round((time.perf_counter()-started)*1000,1))
        return similarity,units,info
    finally:
        if index is not None:index.close()

def _fuse(ranked,similarity,ids):
    """Reciprocal rank fusion of the lexical order and the semantic top: 1/(k+lexical rank) + 1/(k+semantic rank).
    Ties keep the lexical order: word matches are the better-tested signal."""
    fused={}
    notes={}
    lexical={}
    for rank,(note,_) in enumerate(ranked,1):
        fused[note['id']]=1/(RRF_K+rank)
        notes[note['id']]=note
        lexical[note['id']]=rank
    top=sorted((i for i,s in similarity.items() if s>0),key=lambda i:(-similarity[i],i))[:SEMANTIC_TOP]
    for rank,note_id in enumerate(top,1):
        fused[note_id]=fused.get(note_id,0)+1/(RRF_K+rank)
        notes.setdefault(note_id,ids[note_id])
    order=sorted(fused,key=lambda i:(-round(fused[i],12),lexical.get(i,len(ranked)+1),i))
    return [(notes[i],fused[i]) for i in order]

def search_domains(query,domains,limit=3,root=None,filters=None,rebuild=False,weights=None,keep=None,resolved=False,ensure_fresh=True,view=None):
    """Rank-fused results across domains; the first domain counts double unless weights say otherwise.
    keep filters each domain's hits before the merge, so weak local hits cannot crowd out a strong
    match from another domain before relevance is judged. view (branches.View, where the reader stands) labels hits written on
    another branch and scores the ones on a branch that has not merged a little lower (branches.BRANCH_FACTOR)."""
    hits=[]
    for index,domain in enumerate(dict.fromkeys(domains)):
        weight=(weights or {}).get(domain,2 if index==0 else 1)
        mine=filters
        if filters and isinstance(filters.get('file'),dict):   # a path per domain: {domain: path or None (matches nothing), '*': the default}
            wanted=filters['file'].get(domain,filters['file'].get('*'))
            if wanted is None:continue
            mine={**filters,'file':wanted}
        early={'keep':keep} if keep and not ensure_fresh and not rebuild else {}
        found=search_domain(query,domain,max(20,limit),root,mine,rebuild,resolved,ensure_fresh=ensure_fresh,**early)
        for hit in keep(found) if keep and not early else found:
            placed=hit.get('status')=='resolved' and strong(hit,root)
            boost=hit.pop('titleBoost',1)   # not for a weak resolved hit: its half score must stay below the active ones
            hit['score']=weight/(60+hit['rank'])*(RESOLVED_FACTOR if hit.get('status')=='resolved' and not placed else boost)
            hits.append(hit)
    if view is not None and hits:
        from . import branches
        branches.mark(hits,view)
        drop=branches.factor(root or memory_root())
        for hit in hits:
            if hit.get('branchState')=='open':hit['score']*=drop
    # Fused scores sit close together (rank 1 is 2/61, rank 10 is 2/70; the strength nudge below is worth several places), so the half
    # score sinks a resolved note below every kept active hit. One that strongly matches is scored in full and merged by domain weight;
    # its position there, before reinforcement (a retired note gathers none), plus RESOLVED_DEMOTION is where it goes in the final order.
    order=sorted(hits,key=lambda h:(-h['score'],h['domain'],h['id']))
    placed=[(i,h) for i,h in enumerate(order) if h.get('status')=='resolved' and strong(h,root)]
    hits=[h for h in hits if not any(h is p for _,p in placed)]
    from . import usage
    if usage.USE_STRENGTH and hits:
        # Reinforcement breaks near-ties: notes in use recently and repeatedly rise a little.
        from .tuning import value as tuned
        power=usage.strength_map(Path(root or memory_root()),{h['domain'] for h in hits},indexed=not ensure_fresh)
        top=max(power.values(),default=0) or 1
        nudge=tuned(root or memory_root(),'STRENGTH_NUDGE',usage.STRENGTH_NUDGE)
        for hit in hits:hit['score']*=1+nudge*power.get(f"{hit['domain']}:{hit['id']}",0)/top
    ranked=sorted(hits,key=lambda h:(-h['score'],h['domain'],h['id']))
    for position,hit in placed:
        at=min(position+RESOLVED_DEMOTION,len(ranked))
        # a score between its new neighbours (or just below the last), so a later merge by score keeps the place
        if 0<at<len(ranked):hit['score']=(ranked[at-1]['score']+ranked[at]['score'])/2
        elif at and ranked:hit['score']=ranked[-1]['score']*(1-1e-6)
        ranked.insert(at,hit)
    return ranked[:limit]
def relevance_gate(query,root,trace=None,body=True,least=0):
    """The prompt hook's relevance test as a search_domains `keep` filter: enough of the query's informative
    words in a note's title or body, or (with a semantic model) a close match in meaning. trace, when a list,
    receives one row per candidate: ref, rank, engine, engine score, relevance, similarity and the verdict.
    body=False ignores body coverage: for a query spread over a whole long prompt, words found in a note's body
    match by chance ("each", "one", "change"), so only its title (or its meaning) can vouch for the note. least is
    the number of query words body coverage must find: a short piece of a long prompt covers itself too easily."""
    from .semantic import threshold
    from .tuning import value as tuned
    count=len({stem(t) for t in query_terms(query or '')})
    near=threshold(root)
    floor_margin=tuned(root,'COVERAGE_FLOOR_MARGIN',COVERAGE_FLOOR_MARGIN);margin=tuned(root,'STRONG_MARGIN',STRONG_MARGIN)
    # Body coverage needed: half the prompt's words; with no model to check meaning, the store may ask for more (LEX-1).
    floor=0.5 if near is not None else tuned(root,'LEXICAL_BODY_COVERAGE',0.5)
    # and, unless the title or an alias vouches for the note, those words must not be the routine ones while the rare ones are missing (LEX-1).
    rare=None if near is not None else tuned(root,'LEXICAL_IDF_COVERAGE',LEXICAL_IDF_COVERAGE)
    # Kept hits named for the prompt rank first (RANK-TITLE-1); search_domains applies the boost to the fused score.
    title_rank=0 if near is not None else tuned(root,'LEXICAL_TITLE_RANK',LEXICAL_TITLE_RANK)
    pair_floor=tuned(root,'TITLE_PAIR_SIMILARITY',TITLE_PAIR_SIMILARITY) if near is not None else 0
    def relevant(hits):
        kept=[]
        for hit in hits:
            overlap=hit.get('titleOverlap',0)
            title=hit.get('titleTerms',0)
            informative=hit.get('queryTerms',count)
            # A learned alias (core/aliases.py) whose every word is in the query: the agent's own name for the note.
            alias=hit.get('aliasOverlap',0)>0
            pair_ok=not pair_floor or not hit.get('similarityScored') or hit.get('similarity',0)>=pair_floor
            titled=(title and overlap/title>=0.5) or overlap>=3 or (overlap==2 and pair_ok)
            if not informative:gate='dropped:no_informative'   # only words that appear in most notes
            # One-word prompts ("continue", "yes") inject only on a title (or alias) hit.
            elif informative==1:gate='kept:title' if overlap else 'kept:alias' if alias else 'dropped:one_word_no_title'
            elif body and hit.get('coverage',0)>=floor and (informative<4 or hit.get('coverage',0)>0.5) and round(hit.get('coverage',0)*informative)>=least \
                    and (rare is None or titled or alias or hit.get('idfCoverage',1.0)>=rare):
                # Generic words ("python", "query", "file") sit in many bodies; with a model, the note's meaning must not be far off.
                # A hit the model never scored (a note with no vectors yet) keeps the word test alone.
                off=near is not None and hit.get('similarityScored') and hit.get('similarity',0)<near-floor_margin
                gate='kept:title' if off and titled else 'kept:alias' if off and alias else 'dropped:off_meaning' if off else 'kept:coverage'
            elif titled:gate='kept:title'
            elif alias:gate='kept:alias'
            # Same meaning in other words ("laid out" for "layout"): only a clear semantic match counts. Just above the
            # threshold, a generic prompt ("a good name for this python variable") matches notes that merely share its topic.
            elif near is not None and hit.get('similarity',0)>=near+margin:gate='kept:semantic'
            else:gate='dropped:weak'
            hit['gate']=gate
            if gate.startswith('kept'):
                kept.append(hit)
                if title_rank and informative:hit['titleBoost']=1+title_rank*overlap/informative
            if isinstance(trace,list):
                # keep runs before search_domains replaces score with the fused rank score
                trace.append({'ref':f"{hit['domain']}:{hit['id']}",'rank':hit.get('rank'),'engine':hit.get('engine'),
                              'engine_score':round(hit['score'],4) if isinstance(hit.get('score'),(int,float)) else None,
                              'relevance':hit.get('relevance'),'similarity':hit.get('similarity'),'gate':gate,
                              # the gate's word inputs, so a labeled trace shows why a note was kept or dropped (core/traces.py)
                              'coverage':round(hit['coverage'],3) if isinstance(hit.get('coverage'),(int,float)) else None,
                              'idf_coverage':round(hit['idfCoverage'],3) if isinstance(hit.get('idfCoverage'),(int,float)) else None,
                              'title_overlap':overlap,'query_terms':informative,'coverage_scope':hit.get('coverageScope','note')})
        return kept
    return relevant
def strong(hit,root):
    """True when the relevance gate kept this hit on a clear match: its title, most of the query's words, or a similarity well above the model's threshold."""
    gate=hit.get('gate')
    if gate in ('kept:title','kept:alias'):return True
    from .tuning import value as tuned
    if gate=='kept:coverage':return hit.get('coverage',0)>=tuned(root,'STRONG_COVERAGE',STRONG_COVERAGE)
    if gate=='kept:semantic':
        from .semantic import threshold
        near=threshold(root)
        return near is not None and hit.get('similarity',0)>=near+tuned(root,'STRONG_MARGIN',STRONG_MARGIN)
    return False
def fact_similarity(domain,note_id,query,root):
    """First file line of each fact of one digest -> its closeness in meaning to the query; {} without a model or a fresh unit index."""
    from . import semantic,vectors
    model=semantic.load(root)
    if not model or not query:return {}
    try:
        db=sqlite3.connect(ro_uri(domain_dir(domain,root)/'search.sqlite3'),uri=True)
        try:fingerprint=db.execute('SELECT fingerprint FROM metadata').fetchone()[0]
        finally:db.close()
        wanted=_query_vector(model,query)
        index,_=vectors.open_index(domain,root,fingerprint,_vector_identity(root),model.dim)
        if index is None:return {}
        try:return index.facts(wanted,note_id) if wanted is not None else {}
        finally:index.close()
    except (sqlite3.Error,TypeError,ValueError,struct.error):return {}

def note_hits(refs,root=None,query=None):
    """Search-shaped hits for these 'domain:id' refs, active notes and resolved bugs and risks, in the order given, with their units scored
    against query when a model is installed. Read-only: from the derived indexes, never a rebuild. For a follow-up
    prompt ("why?") whose topic is the notes the previous prompt found."""
    from . import semantic,vectors
    from .notes import is_interim
    root=Path(root or memory_root()).resolve()
    found={}
    model=semantic.load(root)
    identity=_vector_identity(root) if model else None
    wanted=_query_vector(model,query) if model and query else None
    for domain in dict.fromkeys(r.split(':',1)[0] for r in refs):
        ids=[r.split(':',1)[1] for r in refs if r.startswith(domain+':')]
        try:
            path=domain_dir(domain,root)/'search.sqlite3'
            if not path.exists():continue
            db=sqlite3.connect(ro_uri(path),uri=True)
            try:
                fingerprint=db.execute('SELECT fingerprint FROM metadata').fetchone()[0]
                marks=','.join('?'*len(ids))
                live="(status='active' OR (status='resolved' AND type IN ('bug','risk')))"
                try:rows=db.execute(f"SELECT id,title,type,updated,body,revision,tags,sources,file_hashes,status FROM notes WHERE {live} AND id IN ({marks})",ids).fetchall()
                except sqlite3.OperationalError:rows=[r[:7]+('','',r[7]) for r in db.execute(f"SELECT id,title,type,updated,body,revision,tags,status FROM notes WHERE {live} AND id IN ({marks})",ids)]   # an index from before digests or file hashes
            finally:db.close()
        except (ValueError,sqlite3.Error,TypeError):continue
        index,_=vectors.open_index(domain,root,fingerprint,identity,model.dim if model else 0)
        try:units=index.units(wanted,[r[0] for r in rows]) if index is not None else {}
        finally:
            if index is not None:index.close()
        for note_id,title,kind,updated,body,revision,tags,digested,hashed,state in rows:
            hit={'id':note_id,'domain':domain,'title':title,'type':kind or 'knowledge','updated':str(updated or '')[:10],'status':state or 'active',
                 'revision':revision,'snippet':snippet(body,[]),'engine':'topic','units':units.get(note_id,[])}
            try:
                digest_sources=json.loads(digested or '[]')
                file_hashes=json.loads(hashed or '[]')
            except ValueError:
                digest_sources=[]
                file_hashes=[]
            if digest_sources:hit['sources']=digest_sources
            if file_hashes:hit['file_hashes']=file_hashes
            if is_interim({'type':kind,'title':title,'body':body}):hit['interim']=True
            found[f'{domain}:{note_id}']=hit
    return [found[r] for r in refs if r in found]

def recent_notes(domain,limit=3,root=None):
    notes=sorted(inventory(domain,root),key=lambda n:str(n.get('updated',n.get('created',''))),reverse=True)[:max(1,min(20,limit))]
    for note in notes:note.update(domain=domain,snippet=snippet(note['body'],[],SNIPPET))   # only the few that are shown
    return notes
def readonly_query(domain,sql,root=None):
    import time
    path=domain_dir(domain,root)/'search.sqlite3'
    db=sqlite3.connect(ro_uri(path.resolve()),uri=True)
    try:
        db.execute('PRAGMA query_only=ON')
        deadline=time.monotonic()+5
        db.set_progress_handler(lambda:int(time.monotonic()>deadline),1000)
        allowed={sqlite3.SQLITE_SELECT,sqlite3.SQLITE_READ,sqlite3.SQLITE_FUNCTION,sqlite3.SQLITE_RECURSIVE}
        db.set_authorizer(lambda action,*args:sqlite3.SQLITE_OK if action in allowed and not(action==sqlite3.SQLITE_FUNCTION and str(args[1]).lower() in {'load_extension','writefile','readfile'}) else sqlite3.SQLITE_DENY)
        cur=db.execute(sql)
        return {'columns':[c[0] for c in cur.description or []],'rows':cur.fetchmany(100)}
    finally:db.close()
