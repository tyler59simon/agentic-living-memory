"""config get and config set: the store-wide settings kept at the top level of bindings.json (FEAT-5).

`set` validates the value, then writes bindings.json through one journaled transaction (kind config_set), so `undo`
reverts it. Domain bindings and aliases are not settings: bind, unbind and remap own them. validate_include checks the
domain names `bind NAME --include OTHER` stores in a domain's binding."""
import json,os,re
from pathlib import Path
from .common import load_bindings,safe_domain
from .repository import canonical_json,digest,read_json,roll_forward_pending,store_lock,transaction

DEFAULTS={'search_scope':{'global_domains':['_global'],'foreign_domains':[]},'repo_aliases':{},
          'suggest_bind':True,'auto_resolve':True,'auto_rebaseline':True,'cross_project':True,'auto_folders':True,'digest_refresh':None,'brand':None,'model_runner':'auto',
          'retrieval_traces':False,'retrieval_tuning':None,'retrieval_learning':None,'learned_aliases':False,'semantic_weighting':False,
          'document_max_mb':50,'ste_dictionary':None}
HELP={'search_scope':'global_domains and foreign_domains: the domains search adds beyond the active, parent and child ones',
      'repo_aliases':'{"REPO_FOLDER_NAME": ["alias", ...]}: other names a prompt may use for a repo',
      'suggest_bind':'false stops the one-line hint to bind an unbound git repo at session start',
      'auto_resolve':'false stops SessionStart resolving finished work notes',
      'auto_rebaseline':'false stops the hourly re-baselining of notes a file change did not touch',
      'cross_project':'false stops the sibling-domain lookup when no local note matches strongly',
      'auto_folders':'false stops filing new notes in PROJECT/TOPIC folders: a note written without --topic or --folder goes to the top level',
      'digest_refresh':'{"daily_budget_usd": "1.00", "model": "haiku"} rewrites stale digests with a headless agent once a day (spends money; off by default); "new_files": ["SOURCE", ...] also writes digests for the files of those sources that have none, inside the same budget',
      'model_runner':'auto (default), claude, session or none: how maintenance, the digest refresh, retrieval learning and agent wiki and PDF builds get a model. auto uses claude -p and, after claude is refused, hands the work to the session as jobs; none uses no model',
      'brand':'{"name": "Acme Docs", "logo": "C:/path/logo.svg"}: the name and logo of wiki, dashboard and PDF pages not scoped to one branded project (default: Living Memory); the logo is copied into the store; false shows no brand',
      'retrieval_tuning':'{"STRONG_COVERAGE": 0.8, ...}: per-store values for retrieval constants (core/tuning.py lists the keys and ranges); evaluation/tune_retrieval.py proposes them from labeled prompts; null goes back to the code defaults',
      'retrieval_learning':'{"mode": "auto", "daily_budget_usd": "0.25", "model": "haiku"} labels traced prompts with a model once a day, checks the labels against which notes the agent read, and tunes retrieval_tuning from them once enough exist: auto applies an accepted change and says so once, review asks first (alm learning). Turns the trace journal on; spends money; off by default',
      'semantic_weighting':'true weighs each word piece by how few of the store\'s notes hold it, so words in most notes count less in semantic matches; turning it on or off rebuilds the vectors, and semantic reweight takes a new snapshot as the store grows (needs a semantic model; off by default)',
      'learned_aliases':'true learns the agent\'s own words for a note: words it searched for before opening a note whose title lacks some of them, once two sessions agree; indexed like title words, listed and removed with aliases list and aliases remove (off by default)',
      'ste_dictionary':'"C:/path/ste-words.txt": a local STE word list (one approved word per line, # comments, unapproved<TAB>approved lines) that note checks compare words with; ALM ships no STE dictionary and never copies this file (default: no word check)',
      'document_max_mb':'the largest PDF or Word file of a document folder, in MB, whose text doc read and the source index read (default 50); a larger one is listed but not read',
      'retrieval_traces':'true keeps a local journal of each prompt (private spans and credentials removed) and the notes the prompt hook weighed, for eval sample to turn into a fixture you label; kept 30 days in .turns, never backed up (off by default)'}

def _key(key):
    if key not in DEFAULTS:raise ValueError(f"unknown_setting: {key!r}; settings are {', '.join(DEFAULTS)}")
    return key

def _names(value,label):
    if not isinstance(value,list) or not all(isinstance(v,str) and v.strip() for v in value):raise ValueError(f'invalid_value: {label} must be a list of names')
    try:return [safe_domain(v) for v in value]
    except ValueError:raise ValueError(f'invalid_value: {label} holds a name that is not a domain name') from None

def validate_include(name,value,root):
    """The domains `name` may include, aliases resolved and duplicates dropped, in the order given. ValueError
    (invalid_value) for the domain itself, a global domain (every scope already holds it) and a domain with no folder."""
    from .common import canonical_domain,global_domains
    found=[]
    for other in _names(value,'include'):
        try:other=canonical_domain(other,root)
        except ValueError:raise ValueError(f'invalid_value: include names {other!r}, which is not a domain name') from None
        if other.casefold()==name.casefold():raise ValueError(f'invalid_value: {name} cannot include itself')
        if other.casefold() in {g.casefold() for g in global_domains(root)}:raise ValueError(f'invalid_value: {other} is a global domain, which every domain already searches')
        folder=Path(root)/'domains'
        # The folder's own spelling: on Windows and macOS is_dir() also finds DEMO for demo, which would make a second name for one domain.
        names=os.listdir(folder) if folder.is_dir() else []
        if other not in names or not (folder/other).is_dir():
            spelled=[d for d in names if d.casefold()==other.casefold()]
            raise ValueError(f'invalid_value: include names {other}, which has no domain folder; '+(f'did you mean {spelled[0]}?' if spelled else 'bind it first'))
        found.append(other)
    return list(dict.fromkeys(found))

def validate(key,value):
    """The value as it is stored; ValueError (invalid_value) when it has the wrong shape. None removes the key (the default applies)."""
    if value is None:return None
    if key=='brand':return value
    if key=='model_runner':
        from .runner import MODES
        if value not in MODES:raise ValueError('invalid_value: model_runner is auto, claude, session or none')
        return value   # checked and its logo read in set_, which has the store
    if key in ('suggest_bind','auto_resolve','auto_rebaseline','cross_project','auto_folders','retrieval_traces','learned_aliases','semantic_weighting'):
        if not isinstance(value,bool):raise ValueError(f'invalid_value: {key} is true or false')
        return value
    if key=='ste_dictionary':
        if not isinstance(value,str) or not value.strip():raise ValueError('invalid_value: ste_dictionary is the path of a word list file, for example "C:/path/ste-words.txt"')
        from .ste import load_dictionary
        try:path=str(Path(value.strip()).expanduser().resolve())
        except (OSError,ValueError):raise ValueError('invalid_value: ste_dictionary is not a usable file path') from None
        if isinstance(load_dictionary(path),str):raise ValueError(f'invalid_value: ste_dictionary names {path}, which is not a readable UTF-8 text file of at most 5 MB')
        return path
    if key=='document_max_mb':
        if isinstance(value,bool) or not isinstance(value,int) or not 1<=value<=2048:raise ValueError('invalid_value: document_max_mb is a whole number of MB from 1 to 2048')
        return value
    if key=='retrieval_tuning':
        from .tuning import validate as tuning
        return tuning(value) or None   # {} is the same as no overrides
    if key=='search_scope':
        if not isinstance(value,dict) or set(value)-{'global_domains','foreign_domains'}:raise ValueError('invalid_value: search_scope takes only global_domains and foreign_domains')
        scope={k:_names(value.get(k,DEFAULTS['search_scope'][k]),f'search_scope.{k}') for k in ('global_domains','foreign_domains')}
        if not scope['global_domains']:raise ValueError('invalid_value: search_scope.global_domains needs at least one domain')
        return scope
    if key=='retrieval_learning':
        if not isinstance(value,dict) or set(value)-{'mode','daily_budget_usd','model'} or not {'mode','daily_budget_usd'}<=set(value):
            raise ValueError('invalid_value: retrieval_learning takes mode, daily_budget_usd and an optional model, for example {"mode": "auto", "daily_budget_usd": "0.25", "model": "haiku"}')
        if value['mode'] not in ('auto','review'):raise ValueError('invalid_value: retrieval_learning.mode is auto (apply and say so) or review (ask first)')
        try:budget=float(str(value['daily_budget_usd']))
        except ValueError:budget=-1.0
        if isinstance(value['daily_budget_usd'],bool) or not 0.01<=budget<=5:raise ValueError('invalid_value: retrieval_learning.daily_budget_usd is a dollar amount from 0.01 to 5')
        model=value.get('model','haiku')
        if not isinstance(model,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,63}',model):raise ValueError('invalid_value: retrieval_learning.model is a model alias such as haiku or sonnet')
        return {'mode':value['mode'],'daily_budget_usd':f'{budget:.2f}','model':model}
    if key=='digest_refresh':
        if not isinstance(value,dict) or set(value)-{'daily_budget_usd','model','new_files'} or 'daily_budget_usd' not in value:
            raise ValueError('invalid_value: digest_refresh takes daily_budget_usd, an optional model and optional new_files, for example {"daily_budget_usd": "1.00", "model": "haiku"}')
        try:budget=float(str(value['daily_budget_usd']))
        except ValueError:budget=-1.0
        if isinstance(value['daily_budget_usd'],bool) or not 0<budget<=50:raise ValueError('invalid_value: digest_refresh.daily_budget_usd is a dollar amount above 0 and at most 50')
        model=value.get('model','haiku')
        if not isinstance(model,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,63}',model):raise ValueError('invalid_value: digest_refresh.model is a model alias such as haiku or sonnet')
        new=value.get('new_files',[])
        if not isinstance(new,list) or not all(isinstance(n,str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*',n) for n in new):raise ValueError('invalid_value: digest_refresh.new_files is a list of source names, as sources lists them')
        return {'daily_budget_usd':f'{budget:.2f}','model':model,**({'new_files':list(dict.fromkeys(new))} if new else {})}
    if not isinstance(value,dict) or not all(isinstance(k,str) and k.strip() for k in value):raise ValueError('invalid_value: repo_aliases maps repo folder names to lists of aliases')
    for repo,aliases in value.items():
        if not isinstance(aliases,list) or not all(isinstance(a,str) and a.strip() for a in aliases):raise ValueError(f'invalid_value: repo_aliases.{repo} must be a list of aliases')
    return {repo:[a.strip() for a in aliases] for repo,aliases in value.items()}

def get(root,key=None):
    """{ok, settings:{key: {value, default}}}: value is what applies now (the stored one, else the default)."""
    config=load_bindings(root)
    keys=[_key(key)] if key else list(DEFAULTS)
    return {'ok':True,'settings':{k:{'value':config.get(k,DEFAULTS[k]),'default':k not in config} for k in keys}}

def set_(root,key,text):
    """Store one setting. text is JSON (true, false, a list or object, or null to go back to the default)."""
    _key(key)
    try:value=json.loads(text)
    except ValueError:
        if key in ('model_runner','ste_dictionary'):value=text.strip()   # a bare word or path: config set model_runner session
        else:
            stripped=text.lstrip()[:1] in ('{','[') and '"' not in text
            raise ValueError(f'invalid_value: {key} takes JSON, for example true, false or {json.dumps(DEFAULTS[key])}'+
                             ('. The value has no double quotes: Windows PowerShell 5.1 removes them from an argument. Write \\" for each one, or run the command from Bash' if stripped else '')) from None
    value=validate(key,value)
    root=Path(root).resolve()
    with store_lock(root):
        roll_forward_pending(root)   # an interrupted bind or config change is finished first, so this reads what it wrote
        path=root/'bindings.json'
        read=path.read_bytes() if path.is_file() else b''
        config=read_json(path,None)
        if not isinstance(config,dict):raise ValueError('Invalid bindings preserved')
        before=config.get(key,DEFAULTS[key])
        old=canonical_json(config)
        files={}
        if key=='brand':
            from .brand import clean
            value,files=clean(value,before if isinstance(before,dict) else None,'default',True)
        if value is None:config.pop(key,None)
        else:config[key]=value
        new=canonical_json(config)  # an unchanged value writes nothing
        expected={'bindings.json':digest(read)}
        for rel,text in list(files.items()):
            path=root/rel
            current=path.read_bytes() if path.is_file() else None
            if current==(text.encode('utf-8') if text is not None else None):del files[rel]   # the same logo again writes nothing
            else:expected[rel]=digest(current)
        receipt=transaction(root,{'bindings.json':new,**files},'config_set',expected=expected) if new!=old or files else {}
    return {'ok':True,'setting':key,'value':config.get(key,DEFAULTS[key]),'default':key not in config,'previous':before,'operation_id':receipt.get('operation_id')}
