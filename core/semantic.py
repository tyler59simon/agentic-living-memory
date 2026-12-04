"""Optional semantic search with a model2vec static model, read with the standard library only.

A static model is a WordPiece vocabulary plus one embedding row per word piece, distilled from a larger
sentence model. A text's vector is the normalized mean of its pieces' rows, so nothing runs but lookups and
arithmetic: no pip dependency and no network after the one explicit `semantic install`. The model lives in
`<root>/.models/<name>/`; it is a download, not canonical data, and backups skip it.
"""
from __future__ import annotations
import array,hashlib,json,math,operator,os,struct,time
from collections import OrderedDict
from pathlib import Path

# The eval flips this to compare orderings; with no model installed it changes nothing.
USE_SEMANTIC=True
FOLDER='.models'
MARKER='verified.json'
PARTIAL='.partial-'
MAX_TOKENS=512
# Vocabulary rows kept unpacked, most recently used last. A row is about 16 KB of Python floats at 512 dimensions, and
# serve --stdio (Hivemind) lives for hours, so the cache is bounded (SEM-1); the memory map serves the rest.
ROW_CACHE=1024
STALE_PARTIAL_SECONDS=3600   # a .partial- folder older than this is from an install that was killed
HEARTBEAT_SECONDS=60   # a download touches its .partial- folder this often
# Store-aware weighting (semantic_weighting, Phase 4 of the retrieval plan approved by the user on 2026-12-04). A word piece in many
# of the store's notes says little about any one of them, as lexical search's COMMON_SHARE already assumes: its row counts
# w(t) = max(WEIGHT_FLOOR, log(1 + N/df(t)) / log(1 + N)) in a text's sum, with df(t) the active notes, in every domain, holding
# it. The table is a frozen snapshot (WEIGHTS), so a note written later is embedded like the rest; `semantic reweight` takes a
# new one, and SessionStart suggests it once the active note count has moved REWEIGHT_DRIFT from the snapshot's.
WEIGHTS='weights.json'
WEIGHT_FLOOR=0.1
REWEIGHT_DRIFT=0.25
# Pinned to a Hugging Face commit and the bytes it served. min_similarity: the cosine at which a note found only by
# meaning is shown on a prompt. Chosen 2026-11-06 by an eval bake-off against potion-base-8M: both reached hit@3 1.0
# (lexical 0.909), but unrelated prompts scored at most 0.30 here and 0.46 with the smaller model.
MODELS={
    'potion-retrieval-32M':{'repo':'minishlab/potion-retrieval-32M','revision':'6fc8051fab2a1e0ee76689cf08c853792ac285e7','min_similarity':0.45,
        'files':{'config.json':'63c00d90824c832c04ec1d02b6a983fb90489bf049f29fbff15ba481b8a432ee',
                 'tokenizer.json':'7d75cbc54318138807c401b0f0c9721117c628b39de8e8e0edb6cb17e0ee7d18',
                 'model.safetensors':'07609e5bd33aad37900b3fd62f4ec96f6daec88ca4d46b9d8b928bfababf6ea0'}},
}
DEFAULT_MODEL='potion-retrieval-32M'
_DTYPES={'F32':('f',4),'F16':('e',2)}

def _punctuation(ch):
    code=ord(ch)
    if code<128:
        return 33<=code<=47 or 58<=code<=64 or 91<=code<=96 or 123<=code<=126
    import unicodedata
    return unicodedata.category(ch).startswith('P')

def _cjk(code):
    return any(a<=code<=b for a,b in ((0x4E00,0x9FFF),(0x3400,0x4DBF),(0x20000,0x2A6DF),(0x2A700,0x2B73F),(0x2B740,0x2B81F),(0x2B820,0x2CEAF),(0xF900,0xFAFF),(0x2F800,0x2FA1F)))

def __getattr__(name):
    """Lazy stdlib imports so `import core.semantic` stays fast while `patch.object(semantic.<mod>, ...)` still works."""
    if name=='urllib':
        import urllib.request
        globals()['urllib']=urllib
        return urllib
    if name in ('shutil','tempfile'):
        mod=__import__(name)
        globals()[name]=mod
        return mod
    raise AttributeError(f'module {__name__!r} has no attribute {name!r}')

def _lazy(name):
    return globals()[name] if name in globals() else __getattr__(name)

_SPEC_MODEL=('type','vocab','unk_token','continuing_subword_prefix','max_input_chars_per_word')
_SPEC_NORM=('type','lowercase','strip_accents','clean_text','handle_chinese_chars')
def _tokenizer_spec(folder):
    """The tokenizer.json fields the reader uses. Parsing the 1.5 MB file costs every hook process about as much as the rest of a
    prompt, so the parsed plain data is kept beside it as tokenizer.marshal, keyed by the source's size and mtime; a missing, stale or
    unreadable cache is rebuilt, and one that cannot be written (read-only folder) is skipped. Derived: safe to delete."""
    import marshal
    source=folder/'tokenizer.json'
    stat=source.stat()
    key=[stat.st_size,stat.st_mtime_ns]
    cache=folder/'tokenizer.marshal'
    try:
        stored=marshal.loads(cache.read_bytes())
        if stored.get('source')==key and isinstance(stored.get('spec'),dict):return stored['spec']
    except (OSError,EOFError,ValueError,TypeError,AttributeError):pass
    spec=json.loads(source.read_text(encoding='utf-8'))
    pick=lambda part,names:{k:part[k] for k in names if k in part} if isinstance(part,dict) else {}
    spec={'model':pick(spec.get('model'),_SPEC_MODEL),'normalizer':pick(spec.get('normalizer'),_SPEC_NORM),'pre_tokenizer':pick(spec.get('pre_tokenizer'),('type',))}
    try:
        fd,tmp=_lazy('tempfile').mkstemp(prefix='.tokenizer.',suffix='.tmp',dir=folder)
        try:
            with os.fdopen(fd,'wb') as out:out.write(marshal.dumps({'source':key,'spec':spec}))
            os.replace(tmp,cache)
        except BaseException:
            try:os.unlink(tmp)
            except OSError:pass
            raise
    except OSError:pass
    return spec

class Model:
    """A loaded static model: BERT normalization and pre-tokenization, greedy WordPiece, rows read on demand."""
    def __init__(self,folder):
        import mmap
        folder=Path(folder)
        spec=_tokenizer_spec(folder)
        model,norm,pre=spec.get('model') or {},spec.get('normalizer') or {},spec.get('pre_tokenizer') or {}
        if model.get('type')!='WordPiece' or norm.get('type')!='BertNormalizer' or pre.get('type')!='BertPreTokenizer':
            raise ValueError('semantic_model_unsupported: only WordPiece tokenizers with BERT normalization are read')
        self.name=folder.name
        self.vocab=model['vocab']
        self.unk=self.vocab.get(model.get('unk_token','[UNK]'))
        self.prefix=model.get('continuing_subword_prefix','##')
        self.max_chars=model.get('max_input_chars_per_word',100)
        self.lower=norm.get('lowercase',True)
        accents=norm.get('strip_accents')
        self.strip=self.lower if accents is None else accents
        self.clean=norm.get('clean_text',True)
        self.chinese=norm.get('handle_chinese_chars',True)
        with open(folder/'model.safetensors','rb') as handle:self._map=mmap.mmap(handle.fileno(),0,access=mmap.ACCESS_READ)
        size=struct.unpack_from('<Q',self._map,0)[0]
        header=json.loads(self._map[8:8+size])
        tensors=[v for k,v in header.items() if k!='__metadata__']
        if len(tensors)!=1 or tensors[0].get('dtype') not in _DTYPES or len(tensors[0].get('shape',[]))!=2:
            raise ValueError('semantic_model_unsupported: expected one F32 or F16 embedding matrix')
        tensor=tensors[0]
        self.rows,self.dim=tensor['shape']
        self._code,width=_DTYPES[tensor['dtype']]
        self._row_bytes=self.dim*width
        self._base=8+size+tensor['data_offsets'][0]
        if tensor['data_offsets'][1]-tensor['data_offsets'][0]!=self.rows*self._row_bytes or 8+size+tensor['data_offsets'][1]>len(self._map):
            raise ValueError('semantic_model_corrupt: embedding matrix size does not match its header')
        if max(self.vocab.values(),default=-1)>=self.rows:raise ValueError('semantic_model_corrupt: vocabulary is larger than the embedding matrix')
        self._format='<'+str(self.dim)+self._code
        self._cache=OrderedDict()
        self.weights=None   # {piece id: weight} from the store's snapshot (load sets it), else every piece counts 1
        self.weights_digest=None

    def close(self):self._map.close()

    def _normalize(self,text):
        # Fast path for plain ASCII text without control characters (REL-P6): avoids unicodedata NFD & category loops.
        if text.isascii():
            if self.clean:
                text=''.join(' ' if ch in '\t\n\r' else ch for ch in text if (ord(ch)>=32 and ord(ch)!=127) or ch in '\t\n\r')
            return text.lower() if self.lower else text
        import unicodedata
        out=[]
        for ch in text:
            code=ord(ch)
            if self.clean:
                if code in (0,0xFFFD) or (unicodedata.category(ch) in ('Cc','Cf') and ch not in '\t\n\r'):continue
                if ch.isspace():ch=' '
            if self.chinese and _cjk(code):ch=' '+ch+' '
            out.append(ch)
        text=''.join(out)
        if self.lower:text=text.lower()
        if self.strip:text=''.join(c for c in unicodedata.normalize('NFD',text) if unicodedata.category(c)!='Mn')
        return text

    def _words(self,text):
        words=[]
        for chunk in text.split():
            current=''
            for ch in chunk:
                if _punctuation(ch):
                    if current:
                        words.append(current)
                        current=''
                    words.append(ch)
                else:current+=ch
            if current:words.append(current)
        return words

    def tokenize(self,text,limit=MAX_TOKENS):
        """Vocabulary ids, as `tokenizers` gives them without special tokens, truncated to limit (None: the whole text, for
        counting), unknown pieces dropped."""
        ids=[]
        for word in self._words(self._normalize(text)):
            if limit and len(ids)>=limit:break
            if len(word)>self.max_chars:
                ids.append(self.unk)
                continue
            pieces=[]
            start=0
            while start<len(word):
                end=len(word)
                found=None
                while start<end:
                    piece=word[start:end] if not start else self.prefix+word[start:end]
                    if piece in self.vocab:
                        found=self.vocab[piece]
                        break
                    end-=1
                if found is None:
                    pieces=[self.unk]
                    break
                pieces.append(found)
                start=end
            ids.extend(pieces)
        return [i for i in (ids[:limit] if limit else ids) if i is not None and i!=self.unk]

    def row(self,index):
        cache=self._cache
        row=cache.get(index)
        if row is None:
            row=cache[index]=struct.unpack_from(self._format,self._map,self._base+index*self._row_bytes)
            if len(cache)>ROW_CACHE:cache.popitem(last=False)
        else:cache.move_to_end(index)
        return row

    def embed(self,text,weighted=True):
        """The unit-length mean of the text's piece rows (each scaled by its store weight when weighting is on and weighted),
        or None when no piece is known. The knowledge base embeds unweighted: the weights describe the notes, not documents."""
        ids=self.tokenize(text)
        if not ids:return None
        weights=self.weights if weighted else None
        if weights:
            total=[0.0]*self.dim
            for index in ids:
                factor=weights.get(index,1.0)
                total=[a+factor*b for a,b in zip(total,self.row(index))]
        else:
            total=list(self.row(ids[0]))
            add=operator.add
            for index in ids[1:]:
                total=list(map(add,total,self.row(index)))
        norm=math.sqrt(sum(map(operator.mul,total,total)))
        return array.array('f',(v/norm for v in total)) if norm else None

def to_blob(vector):return vector.tobytes()
def from_blob(blob):
    vector=array.array('f')
    vector.frombytes(blob)
    return vector
def cosine(a,b):return sum(map(operator.mul,a,b))

def models_dir(root):return Path(root)/FOLDER

def installed(root):
    """The name of the verified model in this store, or None. Cheap: reads one marker, loads nothing."""
    if not USE_SEMANTIC:return None
    folder=models_dir(root)
    for name in MODELS:
        if (folder/name/MARKER).is_file():return name
    return None

_loaded={}
_errors={}
def load(root):
    """The installed model, loaded once per process; None when absent or unreadable (the error is kept for status)."""
    name=installed(root)
    if not name:return None
    folder=str((models_dir(root)/name).resolve())
    if folder not in _loaded:
        try:
            _loaded[folder]=Model(folder)
            _errors.pop(folder,None)
        except (OSError,ValueError,KeyError,TypeError,struct.error) as error:
            _loaded[folder]=None
            _errors[folder]=str(error)
    model=_loaded[folder]
    if model:
        found=weights(root)
        model.weights,model.weights_digest=(found['table'],found['digest']) if found else (None,None)
    return model

def weighting_on(root):
    from .common import load_bindings
    return load_bindings(root).get('semantic_weighting') is True

_weight_cache={}
def weights(root):
    """The store's weight snapshot as {'digest', 'table', 'notes', 'made'} when semantic_weighting is on and the snapshot was made
    with the installed model; else None (every piece counts 1). Read once per file version."""
    name=installed(root)
    if not name or not weighting_on(root):return None
    path=models_dir(root)/WEIGHTS
    try:stat=path.stat()
    except OSError:return None
    key=(stat.st_mtime_ns,stat.st_size)
    cached=_weight_cache.get(str(path))
    if not cached or cached[0]!=key:
        try:
            raw=path.read_bytes();data=json.loads(raw)
            value={'digest':hashlib.sha256(raw).hexdigest()[:16],'table':{int(k):float(v) for k,v in data['weights'].items()},
                   'model':data['model'],'revision':data['revision'],'notes':int(data['notes']),'made':data.get('made')}
        except (OSError,ValueError,KeyError,TypeError,AttributeError):value=None
        cached=_weight_cache[str(path)]=(key,value)
    value=cached[1]
    return value if value and value['model']==name and value['revision']==MODELS[name].get('revision','') else None

def _active_notes(root):
    """Every active note's title and body, across the store's domains."""
    from .repository import inventory
    for directory in sorted((Path(root)/'domains').iterdir()) if (Path(root)/'domains').is_dir() else []:
        if (directory/'notes').is_dir():
            for note in inventory(directory.name,root):
                if note.get('status','active')=='active':yield note['title']+'\n'+note['body']

def reweight(root):
    """Take a new weight snapshot from the active notes, then rebuild every index with it. Needs a model and the setting on."""
    from .common import atomic_write
    name=installed(root)
    if not name:raise ValueError('semantic_model_missing: semantic weighting needs a model; run semantic install first')
    if not weighting_on(root):raise ValueError('semantic_weighting_off: turn it on with config set semantic_weighting true (that takes the snapshot too)')
    model=load(root)
    if not model:raise ValueError(f"semantic_model_unreadable: {_errors.get(str((models_dir(root)/name).resolve()),'unreadable')}")
    df={};total=0
    for text in _active_notes(root):
        total+=1
        for index in set(model.tokenize(text,None)):df[index]=df.get(index,0)+1   # a long note's later sections are embedded too
    scale=math.log(1+total) if total>1 else 0
    table={}
    for index,count in df.items():
        weight=max(WEIGHT_FLOOR,math.log(1+total/count)/scale) if scale else 1.0
        if weight<0.9995:table[str(index)]=round(weight,4)
    from .repository import store_lock
    text=json.dumps({'model':name,'revision':MODELS[name].get('revision',''),'notes':total,'made':time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),
                     'floor':WEIGHT_FLOOR,'weights':dict(sorted(table.items(),key=lambda kv:int(kv[0])))},separators=(',',':'))+'\n'
    # Index writers embed and label vectors under the store lock, so none sees the old weights with the new digest.
    with store_lock(Path(root).resolve()):atomic_write(models_dir(root)/WEIGHTS,text)
    rebuilt=rebuild_all(root,units=True)
    return {**status(root),'rebuilt':rebuilt}

def apply_weighting(root):
    """After config set semantic_weighting: on takes a snapshot and rebuilds; off rebuilds unweighted and keeps the snapshot,
    unused, so `undo` of that change (which restores only the setting) finds it again. Without a model nothing is stored."""
    if not installed(root):return {'rebuilt':[],'hint':'no semantic model is installed, so the setting waits for semantic install'}
    if weighting_on(root):return reweight(root)
    return {**status(root),'rebuilt':rebuild_all(root,units=True)}

def drift(root):
    """(snapshot notes, active notes now) when weighting is on and the count moved REWEIGHT_DRIFT or more, else None.
    Counts from the search indexes only, so a hook can afford it."""
    import sqlite3
    found=weights(root)
    if not found:return None
    now=0
    for directory in sorted((Path(root)/'domains').iterdir()) if (Path(root)/'domains').is_dir() else []:
        path=directory/'search.sqlite3'
        if not path.is_file():continue
        try:
            db=sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)
            try:now+=db.execute("SELECT count(*) FROM notes WHERE status='active'").fetchone()[0]
            finally:db.close()
        except sqlite3.Error:continue
    before=found['notes']
    return (before,now) if abs(now-before)/max(1,before)>=REWEIGHT_DRIFT else None

def _unload():
    """Close every mapped model file (Windows cannot delete a mapped file) and forget it."""
    for model in _loaded.values():
        if model:model.close()
    _loaded.clear()
    _errors.clear()

def threshold(root):
    """The installed model's similarity threshold (the store's retrieval_tuning may set it), or None without a model."""
    name=installed(root)
    if not name:return None
    from .tuning import value
    return value(root,'min_similarity',MODELS[name]['min_similarity'])

def _sha256(path):
    digest=hashlib.sha256()
    with open(path,'rb') as handle:
        for block in iter(lambda:handle.read(1<<20),b''):digest.update(block)
    return digest.hexdigest()

MAX_DOWNLOAD_BYTES=256*1024*1024

def _fetch(url,target):
    """Download url to target with an HTTPS-only redirect guard and a hard byte cap, touching the .partial- folder at least
    once a minute: Windows may not update an open file's write time, and _clear_stale_partials must see a long download as alive."""
    req=_lazy('urllib').request
    if not str(url).lower().startswith('https://'):
        raise ValueError(f'Model download requires https: {url}')
    if getattr(req.urlopen,'__module__','')!='urllib.request':
        stream_cm=req.urlopen(url,timeout=60)
    else:
        class _HttpsOnlyRedirect(req.HTTPRedirectHandler):
            def redirect_request(self,r,fp,code,msg,headers,newurl):
                if not str(newurl).lower().startswith('https://'):
                    raise ValueError(f'Refusing non-HTTPS redirect during model download: {newurl}')
                return super().redirect_request(r,fp,code,msg,headers,newurl)
        stream_cm=req.build_opener(_HttpsOnlyRedirect()).open(url,timeout=60)
    beat=0.0
    total=0
    with stream_cm as response,open(target,'wb') as out:
        for block in iter(lambda:response.read(1<<20),b''):
            total+=len(block)
            if total>MAX_DOWNLOAD_BYTES:raise ValueError('Model download exceeds maximum byte cap')
            out.write(block)
            if time.time()-beat>=HEARTBEAT_SECONDS:
                os.utime(target.parent)
                beat=time.time()

def rebuild_all(root,units=False):
    """Rebuild every domain's note index (and with it the unit index, core/vectors.py). units: discard each unit index
    first, so it is rebuilt from the notes with fresh embeddings rather than updated in place."""
    from .search import rebuild_index
    from .repository import store_lock
    from .common import retry_sharing
    from .vectors import FILE
    rebuilt=[]
    for directory in sorted((Path(root)/'domains').iterdir()) if (Path(root)/'domains').is_dir() else []:
        if not (directory/'notes').is_dir():continue
        with store_lock(Path(root).resolve()):
            if units and (directory/FILE).exists():retry_sharing((directory/FILE).unlink)
            rebuild_index(directory.name,root)
        rebuilt.append(directory.name)
    return rebuilt

def install(root,name=DEFAULT_MODEL,source=None):
    """Download (or copy from a local folder) the pinned model files, verify every SHA-256, then rebuild indexes."""
    sh,tf=_lazy('shutil'),_lazy('tempfile')
    if name not in MODELS:raise ValueError(f'unknown_model: choose one of {", ".join(MODELS)}')
    spec=MODELS[name]
    folder=models_dir(root)
    folder.mkdir(parents=True,exist_ok=True)
    _clear_stale_partials(folder)
    partial=Path(tf.mkdtemp(prefix=PARTIAL,dir=folder))   # one per installer, so two cannot share it
    try:
        for filename,expected in spec['files'].items():
            target=partial/filename
            if source:sh.copyfile(Path(source)/filename,target)
            else:_fetch(f"https://huggingface.co/{spec['repo']}/resolve/{spec['revision']}/{filename}",target)
            if _sha256(target)!=expected:raise ValueError(f'semantic_model_hash_mismatch: {filename} does not match the pinned SHA-256')
        Model(partial).close()   # refuse a model this reader cannot use before it replaces anything
        _unload()
        for other in folder.iterdir():
            if other.is_dir() and not other.name.startswith(PARTIAL):_retire(other)
        if (folder/name).exists():
            raise ValueError('semantic_model_in_use: another Living Memory process still has the old model open; search is lexical until install is retried')
        (partial/MARKER).write_text(json.dumps({'model':name,'revision':spec['revision'],'files':spec['files']},indent=1),encoding='utf-8')
        os.replace(partial,folder/name)
    finally:sh.rmtree(partial,ignore_errors=True)
    if weighting_on(root):return reweight(root)   # the old snapshot was made with another model's pieces
    rebuilt=rebuild_all(root)
    return {**status(root),'rebuilt':rebuilt}

def _clear_stale_partials(folder,now=None):
    """Delete .partial- folders left by an install that was killed (its finally never ran). One that an install is still
    writing may be older than an hour, and writing a file does not touch its folder's time, so a folder goes only when it
    and every file in it are older than STALE_PARTIAL_SECONDS."""
    sh=_lazy('shutil')
    cutoff=(now if now is not None else time.time())-STALE_PARTIAL_SECONDS
    for other in folder.iterdir():
        try:
            if not (other.is_dir() and other.name.startswith(PARTIAL)):continue
            if max([other.stat().st_mtime]+[p.stat().st_mtime for p in other.iterdir()])<cutoff:sh.rmtree(other,ignore_errors=True)
        except OSError:continue

def _retire(folder):
    """Make a model inert first (readers need its marker), then delete what can be deleted. On Windows a file another
    process has mapped cannot be deleted; that leftover has no marker, so nothing uses it, and a later remove clears it."""
    (folder/MARKER).unlink(missing_ok=True)
    _lazy('shutil').rmtree(folder,ignore_errors=True)

def remove(root):
    """Delete the downloaded model; indexes are rebuilt lexical-only."""
    folder=models_dir(root)
    existed=folder.is_dir()
    _unload()
    if existed:
        (folder/WEIGHTS).unlink(missing_ok=True)
        for other in folder.iterdir():
            if other.is_dir():_retire(other)
        from .paths import remove_empty_dir
        remove_empty_dir(folder)
    rebuilt=rebuild_all(root)
    result={**status(root),'removed':existed,'rebuilt':rebuilt}
    if folder.is_dir() and any(folder.iterdir()):result['leftover']=sorted(p.name for p in folder.iterdir())
    return result

def status(root):
    import sqlite3
    name=installed(root)
    model=load(root) if name else None
    folder=models_dir(root)/name if name else None
    indexes={}
    for directory in sorted((Path(root)/'domains').iterdir()) if (Path(root)/'domains').is_dir() else []:
        db_path=directory/'search.sqlite3'
        if not db_path.is_file():continue
        try:
            db=sqlite3.connect(db_path.as_uri()+'?mode=ro',uri=True)
            try:indexes[directory.name]='vectors' if db.execute("SELECT 1 FROM sqlite_master WHERE name='vectors'").fetchone() else 'lexical'
            finally:db.close()
        except sqlite3.Error:indexes[directory.name]='unreadable'
    from . import vectors
    units={directory.name:vectors.status(directory.name,root) for directory in sorted((Path(root)/'domains').iterdir()) if (directory/'search.sqlite3').is_file()} if (Path(root)/'domains').is_dir() else {}
    native={**vectors.probe(),'enabled':vectors.enabled(root)}
    # The backend a prompt would use now: native needs the extension, the switch on and a fresh vec0 table.
    backend='lexical' if not model else 'native' if native['loadable'] and native['enabled'] and units and all(u.get('native_table')=='fresh' for u in units.values()) else 'python'
    result={'enabled':bool(model),'model':name,'dim':model.dim if model else None,'available':list(MODELS),'indexes':indexes,'backend':backend,'native':native,'units':units}
    found=weights(root) if model else None
    result['weighting']={'setting':'on' if weighting_on(root) else 'off','snapshot':{k:found[k] for k in ('digest','notes','made')} if found else None}
    if folder:result['size_bytes']=sum(p.stat().st_size for p in folder.iterdir() if p.is_file())
    if name and not model:result['error']=_errors.get(str(folder.resolve()),'unreadable')
    return result
