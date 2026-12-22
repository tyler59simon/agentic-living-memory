"""Unified CLI interface for Agentic Living Memory (alm)."""
from __future__ import annotations
import argparse,json,os,sys,hashlib,time
from pathlib import Path
from .common import load_bindings,resolve_domain,canonical_domain
from .repository import read_json,inventory,store_lock,canonical_json,now
from .note_types import NOTE_TYPES,TYPE_NAME
from .links import note_links

def _payload(args):
    # UTF-8 with or without a BOM, whatever the console's code page is: PowerShell 5.1 writes a BOM, and Python before 3.15 reads stdin as cp1252 on Windows.
    if getattr(args,'payload_file',None):raw=args.payload_file.read_text(encoding='utf-8-sig')
    else:raw=sys.stdin.buffer.read().decode('utf-8-sig') if hasattr(sys.stdin,'buffer') else sys.stdin.read()
    if len(raw.encode())>1024*1024:raise ValueError('Payload exceeds 1 MiB')
    return json.loads(raw)
def _keep_opening(args,body):
    """A new body with --summary put before its opening text; the flag is then spent, so it does not replace that text (note_format.keep_opening)."""
    from .note_format import keep_opening
    merged,held=keep_opening(args.summary,body)
    if held:args.summary=None
    return merged
def _payload_object(args):
    data=_payload(args)
    if not isinstance(data,dict):raise ValueError(f'{args.command} takes a JSON object, such as {{"expected_revision": "REV"}}')
    return data
def _reference(value,domain,root):
    """(domain, full note ID) for a ref, a unique ID prefix, or an exact note title."""
    from .notes import resolve_ref
    from .runtime import scope_domains
    parents=(scope_domains(domain,load_bindings(root)) if domain else [])+_global_names(root)   # parents, children, and global domains
    return resolve_ref(value,domain,root,list(dict.fromkeys(parents)))

def _need_revision(revision,ref):
    """The revision the caller read. Every write to an existing note needs it, so an edit made since that read is refused, not overwritten."""
    if not revision:raise ValueError(f'revision_required: {ref} needs the revision you read; run read {ref} and pass --expected-revision REVISION')
    return revision

def _with_revision(value,flag):
    """(ref, revision) for a REF@REVISION value that names a note the command writes; a plain REF is refused."""
    from .notes import split_revision
    ref,revision=split_revision(value)
    if not revision:raise ValueError(f'revision_required: {flag} {ref} needs the revision you read, as {ref}@REVISION (read {ref} prints it)')
    return ref,revision

def _same_pair(entry,domain,note_id):
    return isinstance(entry,dict) and entry.get('ref')==f'{domain}:{note_id}'

def _turn(root,session,turn):
    """The turn a receipt belongs to: explicit, else the session's latest prompt."""
    if turn or not session:return turn
    from .runtime import _pointer
    value=read_json(_pointer(root,session),{}) or {}
    if not value.get('turn'):raise ValueError('No prompt recorded for this session yet; pass --turn')
    return value['turn']

def _inferred_session(args,root,cwd):
    """For a read or a notes search that named no session (Codex, Copilot, Factory and Antigravity set no session variable),
    the one session active in this folder (core/active_sessions.py), else None. Used only to credit the read or search to a
    session (usage, learning, learned aliases): it never picks the domain, and writes and other search forms never guess."""
    notes_search=args.command=='search' and (getattr(args,'query','') or '').strip() and not any(getattr(args,f,False) for f in ('sources','pages','transcript','links'))
    if args.command!='read' and not notes_search:return None
    from .active_sessions import infer
    try:return infer(root,cwd)
    except OSError:return None

def _session_state(root,session):
    """The hooks' state for a session ({} when there is none or it is unreadable)."""
    if not session:return {}
    from .runtime import _pointer
    try:value=read_json(_pointer(root,session),{})
    except ValueError:return {}
    return value if isinstance(value,dict) else {}

SESSION_ENV='CLAUDE_CODE_SESSION_ID'   # Session ID env var when a harness provides it to shell commands
SWITCH={'off','on','status'}
# Commands that still run while memory is off for the session: the switch itself and checks that touch no notes.
OFF_ALLOWED=SWITCH|{'version','doctor','help','housekeep'}

def hooks_running(root,session):
    """Whether a Living Memory hook reached this Claude Code session: True; False when Claude Code gave the session an ID that
    no hook recorded (settings switch the hooks off, including server-managed ones setup cannot see); 'hookless' when
    `alm start` opened it; None outside Claude Code or with memory off by environment."""
    from .runtime import env_off
    if not session or not os.environ.get(SESSION_ENV) or env_off():return None
    # Hooks record sessions in the store they resolve themselves; another store (--root) cannot say whether they ran.
    from .storage import resolve_root
    from .paths import same_path
    try:
        if not same_path(resolve_root()[0],root):return None
    except (OSError,ValueError):return None
    from .runtime import _pointer
    if not _pointer(root,session).exists():return False
    state=_session_state(root,session)
    return 'hookless' if state.get('hookless') else True if state.get('harness') else False

HOOKS_OFF=('this Claude Code session reached no Living Memory hook, so memory is not loaded or captured; settings may switch the hooks off '
           '(server-managed settings are not visible to setup or doctor). Run integrations/setup.py claude --hookless from the installed copy, then start a new session')

def _switch(root,cmd,session,domain=None):
    """alm off / on / status for one session, or a standalone store/domain/wiring summary for bare `alm status`."""
    from .runtime import _pointer,_update,session_hash,env_off
    if not session:
        if cmd=='status':
            from . import wiring as hook_wiring
            domains=list_domains(root)['domains']
            return {'ok':True,'mode':'store','root':str(root),'domain':domain,'domains':len(domains),'memory':'off' if env_off() else 'on',
                    'reason':'env' if env_off() else None,'wiring':hook_wiring.wiring(root)}
        raise ValueError(f'no_session: run it inside a coding agent session or pass --session ID')
    known=_pointer(root,session).exists()
    if cmd=='on' and env_off():raise ValueError('env_off: this session was started with LIVING_MEMORY_OFF=1; start a new session without it')
    if cmd=='off':_update(root,session,lambda s:s.update(off={'at':now()}))
    elif cmd=='on':
        def back(s):
            if s.pop('off',None):s['resumed']=True   # the next prompt repeats the protocol
            s.pop('off_told',None)
        _update(root,session,back)
    state=_session_state(root,session)
    reason='env' if env_off() else 'switch' if state.get('off') else None
    result={'ok':True,'session':session_hash(session),'memory':'off' if reason else 'on','reason':reason}
    if cmd=='status':
        result['known']=known
        running=hooks_running(root,session) if session==os.environ.get(SESSION_ENV) else None   # only Claude Code's own session ID says it
        if running is not None:result['hooks_running']=running
        if running is False:result['warning']=HOOKS_OFF
    return result

def _session_domain(root,session):
    """The domain the hooks pinned for this session, if it is still bound."""
    pinned=_session_state(root,session).get('domain')
    return pinned if pinned and pinned in load_bindings(root).get('domains',{}) else None

def _origin(root,session):
    """Where a note came from: harness and a hash of the session, never the session ID itself."""
    from .runtime import session_hash
    return f"{_session_state(root,session).get('harness') or 'unknown'}:{session_hash(session)}"

def _file_args(args,domain,root,existing=()):
    """(files to store or None when unchanged, suggested files) from --file/--files and this turn's edits."""
    from .common import domain_prefixes,display_path
    if getattr(args,'files',None)=='auto' and not args.session:raise ValueError('--files auto needs --session')
    touched=_session_state(root,args.session).get('touched',[]) if args.session else []
    if not args.file and not args.files:return None,[t for t in touched if t not in existing]
    prefixes=domain_prefixes(domain,load_bindings(root))
    files=[] if args.files=='none' else list(existing)
    for value in args.file or []:
        path=Path(value).expanduser()
        if len(prefixes)>1 and str(path)=='.':
            here=Path(args.cwd or '.').resolve()
            path=next((p for p in prefixes if here.is_relative_to(p)),path)   # the bound folder the command runs in
        # '.' is the domain's first bound folder (a repo's codebase map), as maps._resolve reads it; another bound folder keeps its path.
        full=path.resolve()
        files.append((full.as_posix() if full in prefixes[1:] else display_path(full,prefixes) or '.') if path.is_absolute() else value)
    if args.files=='auto':files+=touched
    from .repository import clean_files
    files=clean_files(files)
    return files,[t for t in touched if t not in files]

def _file_flags(p):
    p.add_argument('--folder',help='The note folder to keep it in, such as auth/tokens (made when needed; none: the top level)')
    p.add_argument('--file',action='append',help='A file this note is about, relative to the project (repeatable)')
    p.add_argument('--files',choices=['auto','none'],help="auto: add the files changed this turn (needs --session); none: clear the list")
    p.add_argument('--command',dest='shell_command',action='append',help='A shell command this note warns about, so running it surfaces the note (repeatable; update adds to the list)')
    p.add_argument('--source',action='append',help='A file this note digests (relative to the project, or absolute; repeatable): its path and current hash are stored, and the note reads STALE once the file changes')
    p.add_argument('--branch',choices=['auto','none'],help="auto: record the git branch this is written on whatever the note's type; none: record no branch (clears it on update)")

FACET_FLAGS=('subject','concern','platform','technology')
CAPTURE_FACETS=FACET_FLAGS+('project','system')
def _facet_tags(args,facets=FACET_FLAGS):
    """--subject x and --subject subject/x both mean subject/x."""
    return [v if v.startswith(f+'/') else f+'/'+v for f in facets for v in (getattr(args,f) or [])]

def _type_name(value):
    """A --type value: a well-formed type name (built-in or custom); main checks it against the store's types once the root is known."""
    if value in NOTE_TYPES or TYPE_NAME.fullmatch(value):return value
    raise argparse.ArgumentTypeError(f'invalid note type {value!r}; built-in types: '+', '.join(NOTE_TYPES))

# Commands whose --type is a note type (log has a --type of its own).
NOTE_TYPE_ARGS={'compose','replace','capture','propose','update','timeline','export','import','search','views'}

def _check_type_args(args,root):
    """Unknown --type values name the store's types, built-in and custom (argparse cannot: custom types live in the store)."""
    from .note_types import definition,type_names
    if args.command not in NOTE_TYPE_ARGS:return
    values=getattr(args,'type',None)
    for value in values if isinstance(values,list) else [values] if isinstance(values,str) else []:
        if definition(value,root) is None:
            raise ValueError(f'bad_arguments: unknown note type {value!r}; use one of '+', '.join(type_names(root)))
def _global_names(root):
    from .common import global_domains
    return global_domains(root)

def _branch_of(item,domain,root,cwd,mode=None):
    """The branch a note about to be captured records (branches.record): None for a global note or a digest."""
    from . import branches
    if mode=='none' or domain in _global_names(root) or item.get('sources'):return None
    bindings=load_bindings(root)
    co=branches.writer_checkout(cwd,item.get('files'),domain,bindings)
    return branches.record(co,item.get('type') or 'knowledge',item.get('files'),domain,bindings,mode)

def _branch_mode(args,data):
    """--branch, else a payload's branch when it is 'auto' or 'none' (taken out of data). Any other payload value is refused: the field
    is system-managed."""
    given=data.pop('branch',None) if isinstance(data,dict) else None
    if given is not None and given not in ('auto','none'):raise ValueError('branch takes auto or none: ALM records the branch itself')
    return getattr(args,'branch',None) or given

def _infer_tags(item,root,user=False):
    """Adds the default subject and concern tags the taxonomy knows; user marks the user brief (a global brief with no files), which is about the user."""
    from .notes import taxonomy
    from .note_types import definition
    known=taxonomy(root)
    tags=list(item.get('tags') or [])
    kind=item.get('type') or 'knowledge'
    added=[]
    found=definition(kind,root) or {}
    # The type's concern when the taxonomy has it, else concern/TYPE, else concern/knowledge (a draft of a type whose default
    # concern is not registered can still be saved).
    concern=next((t for t in (found.get('concern'),f'concern/{kind}' if isinstance(kind,str) else None,'concern/knowledge') if t and t in known),None)
    for facet,tag in (('subject','subject/user' if user else found.get('subject') or 'subject/project'),('concern',concern)):
        if tag and tag in known and not any(t.startswith(facet+'/') for t in tags):
            tags.append(tag)
            added.append(tag)
    item['tags']=tags
    return added

def _redact(values):
    """Replace credentials in title, body, context and commands; [{kind, field}] for what was replaced."""
    from .repository import redact
    found=[]
    for field in ('title','body','context'):
        if isinstance(values.get(field),str):
            values[field],kinds=redact(values[field])
            found+=[{'kind':k,'field':field} for k in kinds]
    if isinstance(values.get('commands'),list):
        for i,command in enumerate(values['commands']):
            if isinstance(command,str):
                values['commands'][i],kinds=redact(command)
                found+=[{'kind':k,'field':'commands'} for k in kinds]
    return found

RULE_HELP='Mark a policy or preference note as a rule: every session start shows its title and summary in full, outside the guidance slots'
REV_HELP='The revision of the note you read (read REF prints it): its sha256, whole or the first 12 or more characters; required'
PIN_HELP='Protect the note from automatic retirement (archive, resolve, supersede by maintenance); it still allows manual archive, resolve and supersede, factual updates and review reminders'

# Commands whose handler writes a note and then calls _receipt.
RECEIPT_COMMANDS={'update','supersede','check','confirm','resolve','reopen','restore','archive'}

def _receipt(args,domain,note_id,root,event=None):
    """Updating or superseding is a memory decision for the turn, like a capture; the diary notes it as use."""
    if event:
        from .usage import record
        record(root,event,[domain+':'+note_id],getattr(args,'session',None))
    if getattr(args,'session',None):
        from .capture import finalize
        finalize(args.session,_turn(root,args.session,getattr(args,'turn',None)),[domain+':'+note_id],root)

def doctor(root,cwd,explicit=None,domain=None,read_only=False,session=None):
    from .search import _fresh
    from .repository import problems
    import sqlite3
    config=load_bindings(root)
    domain=domain or resolve_domain(cwd,config)
    db=sqlite3.connect(':memory:')
    try:
        db.execute('CREATE VIRTUAL TABLE capability USING fts5(text)')
        fts=True
    except sqlite3.Error:fts=False
    finally:db.close()
    from .repository import unfinished_operations
    pending,damaged=unfinished_operations(root)
    index='unbound'
    counts={}
    warnings=[]
    if pending:warnings.append(f"{len(pending)} operation(s) did not finish: run recover ID to complete one, or recover ID --abandon when its files changed since ({', '.join(pending[:5])})")
    if damaged:warnings.append(f"{len(damaged)} operation journal(s) cannot be read and are ignored ({', '.join(damaged[:5])}); history skips them and undo refuses them")
    from . import wiring as hook_wiring
    wired=hook_wiring.wiring(root)
    for harness,row in wired.items():
        if isinstance(row,dict):warnings+=[f'hooks: {harness}: {problem}' for problem in row.get('problems') or []]
    if 'error' in wired:warnings.append('hooks: '+str(wired['error']))
    running=hooks_running(root,session)
    if running is False and (wired.get('claude') or {}).get('mode')!='hookless':warnings.append('hooks: claude: '+HOOKS_OFF)
    unreadable={}
    for directory in (root/'domains').iterdir() if (root/'domains').is_dir() else []:
        if directory.is_dir():
            counts[directory.name]=sum(1 for _ in (directory/'notes').rglob('*.md'))+sum(1 for _ in (directory/'archive').rglob('*.md'))
            found=problems(directory.name,root)
            if found:unreadable[directory.name]=found
    if (root/'improvement').is_dir():warnings.append('improvement/ holds data from a removed feature; nothing reads it and it is safe to delete')
    folders_note=None
    try:
        from .folder_policy import REGISTRY as FOLDERS,load as load_folders,old_shape
        load_folders(root)
        if old_shape(root):   # read as it is, so a note and not a warning (PRIV-1)
            folders_note=(f'{FOLDERS} is in an older shape (visibility private, or the private flag from before PRIV-1, all read as hidden); '
                          'the next `doc folder set` or `doc folder unset` rewrites it as version 3')
    except ValueError as exc:warnings.append(f'document folders: {exc}: no source excerpt or document folder page is served until it is repaired')
    warnings+=[f'{name}: {count} notes; capture and freshness checks scale linearly and may slow hooks' for name,count in counts.items() if count>1500]
    scope=config.get('search_scope',{}) if isinstance(config.get('search_scope',{}),dict) else {}
    from .common import GLOBAL
    for kind,names,effect in (('global_domains',scope.get('global_domains',['_global']),'no note can be saved there and the no-match title fallback uses the active domain instead; migrate --schema points it at _global'),
                              ('foreign_domains',scope.get('foreign_domains',[]),'it is never searched')):
        for name in names:
            try:
                canonical=canonical_domain(name,root)
                missing=not (root/'domains'/canonical).is_dir()
            except ValueError:
                canonical=None
                missing=True
            # `capture --global` creates _global's folder on first use; an older name without a folder still
            # warns, because migrate --schema points it at _global.
            if kind=='global_domains' and canonical==GLOBAL:missing=False
            if missing:warnings.append(f"search_scope.{kind} names '{name}', which has no domain folder; {effect}")
    from .common import _entries
    for name,entry,prefixes in _entries(config):   # BIND-RENAME: a renamed bound folder silently stops resolving to its domain
        for other in entry.get('include',[]) if isinstance(entry.get('include'),list) else []:
            if not isinstance(other,str) or not (root/'domains'/other).is_dir():warnings.append(f"bindings: domain '{name}' includes '{other}', which has no domain folder; its notes are not searched. Run unbind {name} --include {other}")
        for raw in prefixes:
            try:folder=Path(os.path.expandvars(str(raw))).expanduser().resolve()
            except (OSError,ValueError):continue
            if not folder.is_dir():warnings.append(f"bindings: domain '{name}' is bound to {folder}, which does not exist; if the folder moved, run bind {name} NEW_PATH, then unbind {name} --prefix {folder}")
    from .backup import staleness_warning
    from .maintenance import doctor_warnings
    try:warnings+=['maintenance: '+w for w in doctor_warnings(root)]
    except Exception as exc:warnings.append(f'maintenance: cannot be checked ({type(exc).__name__})')
    from .runner import doctor_warnings as runner_warnings
    try:warnings+=['model runner: '+w for w in runner_warnings(root,record=not read_only)]
    except Exception as exc:warnings.append(f'model runner: cannot be checked ({type(exc).__name__})')
    from .projects import listing
    try:warnings+=['projects: '+w for w in listing(root)['warnings']]
    except ValueError as exc:warnings.append(f'projects.json: {exc}')
    from .systems import listing as systems_listing
    try:warnings+=['systems: '+w for w in systems_listing(root)['warnings']]
    except ValueError as exc:warnings.append(f'systems.json: {exc}')
    from .sources import listing as sources_listing
    try:warnings+=['sources: '+w for w in sources_listing(root)['warnings']]
    except ValueError as exc:warnings.append(f'sources.json: {exc}')
    from .type_registry import listing as types_listing
    try:warnings+=['note types: '+w for w in types_listing(root)['warnings']]
    except ValueError as exc:warnings.append(f'note_types.json: {exc}')
    from .views import warnings as views_warnings
    try:warnings+=['views: '+w for w in views_warnings(root)]
    except ValueError as exc:warnings.append(f'views.json: {exc}')
    stale=staleness_warning(root,sum(counts.values()))
    if stale:warnings.append(stale)
    from .logs import summary as log_summary
    logged=log_summary(root)
    if logged['errors_7d']:warnings.append(f"{logged['errors_7d']} errors logged in the last 7 days; run logs --level error --days 7")
    if domain:index='fresh' if _fresh(domain,root,inventory(domain,root,retired=True)) else 'dirty_or_missing'
    last=read_json(root/'hooks/last-delivery.json',{})
    domain_exists=bool(domain and (root/'domains'/domain/'notes').is_dir())
    from .storage import diagnostics
    from .semantic import status as semantic_status
    location = diagnostics(explicit)
    semantic=semantic_status(root)
    from .installer_lifecycle import CORE_RELEASE,installed_stamp,source_warning
    install=installed_stamp()
    installed_warning=source_warning(install)
    if installed_warning:warnings.append(installed_warning)
    if semantic.get('error'):warnings.append(f"semantic model {semantic['model']} cannot be read ({semantic['error']}); search is lexical-only until it is reinstalled or removed")
    from .extract import probe as extract_probe
    pdf_text=extract_probe(load=True)['pdf']   # optional, like sqlite-vec: off is a state with its reason and how to turn it on, not a warning
    return {'release':CORE_RELEASE,'install':install,'semantic':{k:semantic[k] for k in ('enabled','model','backend') if k in semantic},'pdf_text':pdf_text,'ok':fts and not pending and not unreadable and (not domain or domain_exists) and not hook_wiring.broken(wired),'problems':unreadable,'interpreter':sys.executable,'python':sys.version.split()[0],'fts5':fts,'root':str(root),'location':location,'domain':domain,'binding':'bound' if domain else 'unbound','domain_data':'present' if domain_exists else 'missing' if domain else 'unbound','index':index,'pending_recovery':pending,'hooks':{'trust':'unknown','last_delivery':last,'wiring':wired,**({'session_running':running} if running is not None else {})},'logs':logged,'capture':'main_agent_via_scripts','protection':'cooperating_agent_governance','notes':counts,'warnings':warnings,**({'document_folders':{'note':folders_note}} if folders_note else {})}

SECTION_ARGS=('summary','detail','link','action','done','important','section')
# update only: add to a list section, or replace one labelled bullet, without restating the rest of it.
AMEND_ARGS=('replace','add','add_detail','set_detail','add_link','add_action','drop_section')
# A replace flag and the add flag for the same section contradict each other.
AMEND_CLASHES=(('detail','add_detail'),('detail','set_detail'),('link','add_link'),('action','add_action'),('done','add_action'))
# update only: change the due, owner or priority of one action item in place.
ITEM_ARGS=('item','item_index','due','owner','priority')

def sections_args(p,update=False):
    """Structured note sections (see core/note_format.py); each replaces only its own section."""
    whole=' On update this replaces the whole section.' if update else ''
    p.add_argument('--summary',help='The summary that opens the note: the fact or decision in 1 to 3 plain sentences')
    p.add_argument('--section',nargs=2,action='append',metavar=('HEADING','TEXT'),help="A section by heading, named after its content, e.g. 'Why browser printing won' 'We chose ...'. Fixed headings: Open questions, References, History (and Action items). Use tables for comparisons and field lists, code blocks for commands, payloads and schemas, and a ```mermaid diagram after a sentence saying what it shows (repeatable; on update it replaces that section only)")
    p.add_argument('--detail',action='append',help='Details bullet, the layout before 1.1.0: prefer --section with a heading named by content (repeatable).'+whole)
    p.add_argument('--link',action='append',help='References bullet: [[Note]], a URL, a REF, a commit or file:line (repeatable).'+whole)
    p.add_argument('--action',action='append',help='Open action item; plan, bug and risk notes only (repeatable).'+whole)
    p.add_argument('--done',action='append',help='Completed action item (repeatable).'+whole)
    p.add_argument('--important',help='A caveat the reader must see, shown right after the summary')
    if update:
        p.add_argument('--replace',nargs=2,action='append',metavar=('OLD','NEW'),help="Replace one exact text of the body, which must occur exactly once; '' as NEW deletes it. Applied before the section flags (repeatable). For one text in many notes: the replace command")
        p.add_argument('--drop-section',action='append',metavar='HEADING',help='Remove the section with this heading (repeatable)')
        p.add_argument('--add',nargs=2,action='append',metavar=('HEADING','TEXT'),help="Append a bullet to the section with this heading, creating it: e.g. 'Open questions' '2. Who owns X?' or 'History' '2026-12-10: shipped' (repeatable)")
        p.add_argument('--add-detail',action='append',help='Append a Details bullet; the others are kept (repeatable)')
        p.add_argument('--set-detail',action='append',help='Replace the bullet that starts with the same bold label, e.g. "**Cause:** new text", in any section; a section whose heading is the label gets the text instead; else it is added to Details (repeatable)')
        p.add_argument('--add-link',action='append',help='Append a References bullet; the others are kept (repeatable)')
        p.add_argument('--add-action',nargs='+',action='append',metavar=('TEXT','DETAIL'),help="Append an open action item; the others are kept. "
                       "Lines after the text become its indented detail bullets, e.g. --add-action '[P2] FIX-9 Title' 'Where it fails' 'How to check' (repeatable)")
        p.add_argument('--replace-actions',action='store_true',help='Let --action/--done drop action items the note already has')
        p.add_argument('--item',help="Change the fields of one action item, named by its text (exact, or a unique part of it); with --due, --owner or --priority")
        p.add_argument('--item-index',type=int,help="Change the fields of one action item by its 1-based position, as open lists it")
        p.add_argument('--due',help='With --item: the item due date, YYYY-MM-DD, or none to clear it')
        p.add_argument('--owner',help='With --item: who owns the item, or none to clear it')
        p.add_argument('--priority',help='With --item: highest, high, medium, low or lowest, or none to clear it')

def _item_args(args):
    return any(getattr(args,k) is not None for k in ITEM_ARGS)

def _item_only(args,values):
    """True when the update changes nothing but an action item's fields, which says nothing about the note's facts (like a tick)."""
    return _item_args(args) and set(values)=={'body'} and args.body is None and not args.body_file and not any(getattr(args,k) for k in SECTION_ARGS+AMEND_ARGS)

def _update_body(args,base,note_type=None,root=None):
    """The body an update's section flags leave: replace flags overwrite their section, add flags extend it."""
    from . import note_format
    if args.replace:
        base=note_format.replace_text(base,args.replace)
    if _item_args(args) and (args.action or args.done or args.replace_actions):
        raise ValueError('--item changes one action item in place and cannot be combined with --action, --done or --replace-actions')
    for replace,add in AMEND_CLASHES:
        if getattr(args,replace) and getattr(args,add):
            raise ValueError(f"--{replace} replaces the section and --{add.replace('_','-')} adds to it; pass one of them")
    if (args.action or args.done) and not args.replace_actions:
        kept={text.strip().casefold() for text in (args.action or [])+(args.done or [])}
        dropped=[text for _,text in note_format.action_items(base) if text and text.casefold() not in kept]
        if dropped:
            raise ValueError(f'replace_actions: --action/--done rewrite the whole action items list and would drop {len(dropped)} existing item(s): '
                             +'; '.join(repr(text) for text in dropped[:10])+". Add a step with --add-action, tick one with `check REF 'item'`, "
                             'or pass --replace-actions to rewrite the list')
    body=_sectioned(args,base,note_type,root) or base
    if any(getattr(args,k) for k in AMEND_ARGS if k!='replace'):
        body=note_format.amend(body,args.add_detail or (),args.add_link or (),args.add_action or (),args.set_detail or (),
                               [tuple(pair) for pair in args.add or ()],note_type,root)
    for heading in args.drop_section or ():body=note_format.drop_section(body,heading)
    if _item_args(args):
        from .notes import pick_item
        changes={k:(None if getattr(args,k).strip().casefold()=='none' else getattr(args,k)) for k in ('due','owner','priority') if getattr(args,k) is not None}
        if (args.item is None)==(args.item_index is None):raise ValueError('Name the item by its text (--item) or its position (--item-index N), not both')
        if not changes:raise ValueError('--item needs --due, --owner or --priority (none clears one)')
        body=note_format.set_item_fields(body,pick_item(note_format.action_items(body),args.item,args.item_index),changes)
    return body

def _replaced(args,stored,body):
    """{section: {before, after}} (lines of content) for each list section an update overwrote or shrank, so
    what a replace flag or a whole new body dropped is reported rather than lost quietly."""
    from .note_format import section_counts
    before,after=section_counts(stored),section_counts(body)
    flags={'details':args.detail,'links':args.link,'actions':args.action or args.done}
    return {key:{'before':before[key],'after':after[key]} for key in before if before[key] and (flags[key] or after[key]<before[key])}

def _sectioned(args,body='',note_type=None,root=None):
    """The body with any structured sections from the command line applied, or None if none were given."""
    if not any(getattr(args,k) for k in SECTION_ARGS):return None
    from .note_format import render
    return render(args.summary or '',args.detail or (),args.link or (),args.action or (),args.done or (),args.important or '',body,
                  named=[tuple(pair) for pair in args.section or ()],note_type=note_type,root=root)

# source-sync writes only the derived knowledge-base index (as search --rebuild does the notes' one), so subagents may run it
# (not for a remote source, which it would pull from the network: sources.sync refuses that for them).
# start writes only the session's own state in .turns/ (and the hookless context files), as a SessionStart hook would.
READ_ONLY={'help','folders','job','config','status','start','search','read','query','doctor','validate','history','logs','open','stats','timeline','domains','version','projects','systems','types','ask','sources','source-sync','ingest-scan','views','wiki','pdf','compose','log','maintenance','rebaseline','recap','proposals','doc','review','taxonomy','diff'}
# Direct journaled writes; `taxonomy add` is the same kind of write under a read command. Refused to subagents.
DIRECT_WRITES={'archive','rewrite','remap','promote','source','project','system','type'}
# Direct journaled writes that delete, merge or rewrite many notes at once (plans until 2026-11-26). The harness asks the user
# before each (runtime keeps them out of the auto-allow list), and subagents are refused.
BULK_WRITES={'replace','folder','delete','merge','retag','migrate','restore-backup','import','ingest','overlay-teardown'}
# Run by hand, a vault sync applies the deletions, archives and resolves found in the vault (automatic hook syncs do not come through here).
VAULT_SYNCS={'sync','overlay-build','overlay-sync-all'}
# Document folder writes: main actor only. `doc propose` stays open to agents.
DOC_WRITES={'undo','folder'}   # runtime.DOC_WRITE_ACTIONS; runtime loads lazily here

def _relative(root,path):
    try:return Path(path).resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError:return str(path)

WITHHELD_KEYS=('id','ref','domain','type','status','revision','created','updated','tags','path','schema_version')

def _sees_withheld(args):
    """Who sees a note withheld because a file it was made from is now in a hidden document folder (decided by the user on
    2026-12-02, MCP1-G1): the user at a terminal with --include-hidden. The hook refuses that flag to every agent; the CLI
    refuses it to subagents (MCP calls run as one) and inside batch."""
    return bool(getattr(args,'include_private',False))

def _withheld_row(row,stale):
    """What an agent gets of a withheld note: its identity and the notice, never the title or text that came from the hidden file."""
    return {**{k:row[k] for k in WITHHELD_KEYS if k in row},'title':'Withheld note','withheld':True,'stale':stale,
            'next':'The user can read it with --include-hidden at a terminal (refused to agents).'}

def list_notes(root,domains,status,types,tags,offset,limit,summary=False,reveal=False,folder=''):
    """One page of notes across domains, newest update first, with the revision a later update must expect. Unless reveal,
    a note made from a file now in a hidden document folder is listed as withheld (MCP1-G1)."""
    from .digests import stale_note,CLOSED
    from .folder_policy import Policy
    from .note_folders import folder_of,inside
    policy=None
    rows=[]
    for d in domains:
        for n in inventory(d,root,retired=status!='active'):
            if status!='any' and n.get('status','active')!=status:continue
            if types and n.get('type') not in types:continue
            if any(t not in (n.get('tags') or []) for t in tags):continue
            if folder and not inside(folder_of(n['path'],root),folder):continue
            rows.append({'ref':f"{d}:{n['id']}",'id':n['id'],'domain':d,'title':n.get('title'),'type':n.get('type'),'status':n.get('status','active'),**({'folder':folder_of(n['path'],root)} if folder_of(n['path'],root) else {}),
                         'tags':n.get('tags') or [],'created':str(n.get('created') or ''),'updated':str(n.get('updated') or ''),'revision':n['revision'],'path':_relative(root,n['path'])})
            if isinstance(n.get('last_retirement'),dict):rows[-1]['last_retirement']={k:n['last_retirement'].get(k) for k in ('action','at','actor','reason')}
            if not reveal and (n.get('sources') or n.get('file_hashes')):
                policy=policy or Policy(root)   # one folder policy for the whole listing
                stale=stale_note(dict(n,domain=d),root,policy=policy,flush=False)
                if stale==CLOSED:
                    rows[-1]=_withheld_row(rows[-1],stale)
                    continue
            if summary:rows[-1].update(_summary_fields(n))
    rows.sort(key=lambda r:(r['updated'],r['id']),reverse=True)
    return {'ok':True,'mode':'list','domains':domains,'total':len(rows),'offset':offset,'notes':rows[offset:offset+limit]}

def _summary_fields(note):
    """search --with-summary: the summary as plain text (300 characters at most), the files, and action item counts for plan, bug and risk notes."""
    from .note_format import sections,plain,action_items,note_takes_actions
    body=note.get('body') or ''
    text=sections(body).get('summary') or ''
    out={'summary':plain(text)[:300],'files':list(note.get('files') or []),'pinned':note.get('pinned') is True,'rule':note.get('rule') is True}
    if note_takes_actions(note):
        items=action_items(body)
        out['actions']={'open':sum(1 for d,_ in items if not d),'done':sum(1 for d,_ in items if d)}
    return out

def list_domains(root):
    """Bound domains plus any domain folder on disk, with note counts and the search scope settings."""
    config=load_bindings(root)
    bound=config.get('domains',{})
    folder=root/'domains'
    names=sorted(set(bound)|{p.name for p in folder.iterdir() if p.is_dir()} if folder.is_dir() else set(bound))
    count=lambda name,sub:sum(1 for _ in (folder/name/sub).rglob('*.md')) if (folder/name/sub).is_dir() else 0
    scope=config.get('search_scope',{}) if isinstance(config.get('search_scope'),dict) else {}
    return {'ok':True,'domains':[{'name':n,'bound':n in bound,'prefixes':(bound.get(n) or {}).get('prefixes',[]),'include':(bound.get(n) or {}).get('include',[]),'active':count(n,'notes'),'archived':count(n,'archive')} for n in names],
            'aliases':config.get('domain_aliases',{}),'global_domains':scope.get('global_domains',['_global']),'foreign_domains':scope.get('foreign_domains',[])}

def _note_hits(root,domain,query,scope,limit,rebuild,filters,config,globals_,primary,foreign,explain=False,view=None):
    """The search command's answer: relevance-gated notes across the active, parent and global domains (foreign ones as a fallback).
    explain adds why: the semantic backend per domain and why it fell back, each candidate's gate verdict and scores, and
    for each result the section and level the prompt hook would deliver (refs, headings and numbers; no note text)."""
    from .search import search_domains
    from .runtime import relevance_gate,scope_domains,parent_domains,child_domains,included_domains
    from .note_folders import folder_of
    candidates=[] if explain else None
    parents=parent_domains(domain,config) if domain else []
    children=child_domains(domain,config) if domain else []
    included=included_domains(domain,config) if domain else []
    gate=relevance_gate(query,root,candidates)
    gated=True
    # As for prompts: global notes rank like the project's own, a parent's, child's or included domain's count half.
    weights={**{g:2 for g in globals_},**({domain:2,**{p:1 for p in scope_domains(domain,config) if p!=domain}} if domain else {})}
    def run(domains):
        # Relevance is judged within each domain before the merge, as for prompts, so weak local hits
        # cannot bury a strong match in a parent or global domain. An explicit search still answers:
        # when nothing passes the gate, the best ungated matches are returned and marked.
        nonlocal gated
        hits=search_domains(query,domains,limit,root,filters or None,rebuild,weights=weights,keep=gate,view=view)
        if hits:
            gated=True
            return hits
        gated=False
        return search_domains(query,domains,limit,root,filters or None,rebuild,weights=weights,view=view)
    if scope=='all':
        disk_domains=[d['name'] for d in list_domains(root)['domains'] if (root/'domains'/d['name']/'notes').is_dir()]
        domains=list(dict.fromkeys(disk_domains+sorted(load_bindings(root).get('domains',{}))+globals_))
    else:
        domains=primary
    hits=run(domains)
    fallback=False
    if not hits and scope=='fallback' and foreign:
        domains=foreign
        hits=run(domains)
        fallback=True
    from . import digests,branches
    digests.mark(hits,root,config)
    branches.mark(hits,view)
    for hit in hits:
        if hit.get('withheld'):hit['snippet']=hit['stale']
        elif hit.get('stale'):hit['snippet']=f"{hit['stale']} — {hit.get('snippet','')}"
        if hit.get('branchMark') and not hit.get('withheld'):hit['snippet']=hit['branchMark']+hit.get('snippet','')
    for hit in hits:
        hit['sourceScope']='active' if domain and hit['domain']==domain else 'global' if hit['domain'] in globals_ else 'parent' if hit['domain'] in parents else 'child' if hit['domain'] in children else 'included' if hit['domain'] in included else 'foreign'
        where=folder_of(hit.pop('path',None) or '',root)
        if where:hit['folder']=where
    decisions={}
    if explain:
        from . import injection
        from .search import stem,query_terms
        from .semantic import threshold
        wanted={stem(t) for t in query_terms(query)}
        near=threshold(root)
        for hit in hits:
            unit=injection.choose(hit,wanted,near,prompt=query)
            decisions[f"{hit['domain']}:{hit['id']}"]={'level':injection.level_of(unit,query),'section':unit['heading'] if unit else None}
    for hit in hits:
        # The sections that matched best, by heading and line span; `read REF --section HEADING` shows one.
        units=hit.pop('units',None)
        if units:hit['evidence']=[{k:u[k] for k in ('heading','role','lines','similarity')} for u in units if u['role']!='overview'][:2]
        if not explain:
            # Trim internal ranking/gate telemetry unless --explain is passed (REL-P7).
            for k in ('coverage','idfCoverage','titleOverlap','titleTerms','queryTerms','similarityScored','backend','backendReason','gate'):
                hit.pop(k,None)
    result={'ok':True,'mode':scope,'domains':domains,'fallback':fallback,'relevant':gated,'results':hits}
    if explain:
        from .search import LAST_SEMANTIC,_vector_identity
        from . import vectors
        result['explain']={'model':_vector_identity(root),'native':vectors.probe(),'native_enabled':vectors.enabled(root),
                           'semantic':{d:LAST_SEMANTIC.get(d) for d in domains if d in LAST_SEMANTIC},'candidates':candidates,'prompt_hook':decisions}
    if hits and not gated:result['hint']='No note passed the relevance check; these are the closest matches, least likely to apply.'
    return result

def _search_scope(root,domain):
    """(bindings, global domains that exist, the domains a search covers first, foreign domains) for a domain."""
    from .runtime import scope_domains
    config=load_bindings(root)
    scope=config.get('search_scope',{})
    globals_=[g for g in (canonical_domain(g,root) for g in scope.get('global_domains',['_global'])) if (root/'domains'/g).exists()]
    return config,globals_,list(dict.fromkeys([domain]+scope_domains(domain,config)+globals_)),scope.get('foreign_domains',[])

# The forms of `search` and the flags each takes besides the query and --limit. A mode flag (--sources, --pages, --transcript, --links) chooses a form; without one,
# a query or --file is a notes search and nothing else lists notes. Default --limit: 5, pages 10, list 200.
SEARCH_FLAGS={'notes':{'--file','--scope','--filter','--rebuild','--explain','--type','--tag','--status','--project','--folder','--all-domains','--session'},'sources':set(),'pages':{'--all-domains'},'transcript':{'--session','--all'},'links':{'--all-domains','--status'},
              'list':{'--type','--tag','--status','--project','--folder','--all-domains','--with-summary','--offset'}}
SEARCH_LIMIT={'notes':5,'sources':5,'pages':10,'transcript':5,'list':200}
SEARCH_FORM={'notes':'a notes search (a query)','sources':'search --sources','pages':'search --pages','transcript':'search --transcript','links':'search --links','list':'a list of notes (no query)'}
SEARCH_ALT={}

def _search_form(args):
    """The form of `search` the flags choose: notes, sources, pages, transcript, links or list. A flag that belongs to another form is refused with the right one named; --limit gets its default."""
    modes=[m for m,on in (('sources',args.sources),('pages',args.pages),('transcript',args.transcript),('links',args.links)) if on]
    if len(modes)>1:raise ValueError('--sources, --pages, --transcript and --links each choose a search; give one')
    query=bool(args.query.strip())
    form=modes[0] if modes else 'notes' if query or args.file else 'list'
    given={'--file':args.file,'--scope':args.scope,'--filter':args.filter,'--rebuild':args.rebuild,'--explain':args.explain,'--type':args.type,'--tag':args.tag,'--status':args.status,
           '--project':args.project,'--folder':args.folder,'--all-domains':args.all_domains,'--with-summary':args.with_summary,'--offset':args.offset,'--session':args.session,'--all':args.all}
    for flag,value in given.items():
        if (value is None or value is False or value==[]) or flag in SEARCH_FLAGS[form]:continue
        raise ValueError(f"{flag} does not go with {SEARCH_FORM[form]}; it goes with {' or '.join(SEARCH_FORM[f] for f,flags in SEARCH_FLAGS.items() if flag in flags)}"+(f"; a notes search uses {SEARCH_ALT[flag]}" if flag in SEARCH_ALT else ''))
    if form=='links':
        if query:raise ValueError('search --links takes no query')
        if args.status not in (None,'active','any'):raise ValueError('search --links takes --status active or any')
    elif form=='transcript' and not args.session:raise ValueError('search --transcript needs --session SESSION')
    if not query and form in {'sources','pages','transcript'}:raise ValueError('search needs a query'+(f' with --{form}' if form!='sources' else ''))
    if form=='notes':
        if args.all_domains:
            if args.scope and args.scope!='all':raise ValueError(f'--all-domains cannot be combined with --scope {args.scope}')
            args.scope='all'
        args.scope=args.scope or 'fallback'
    args.limit=args.limit if args.limit is not None else SEARCH_LIMIT.get(form)
    return form

def _each_question(query,limit,run):
    """[{question, ...run(question, per-question limit)}] for a query holding several questions (runtime.questions), else None.
    At most MAX_QUESTIONS are answered; the rest are only counted, so a quiz cannot make the command crawl."""
    from .runtime import questions,MAX_QUESTIONS
    found=questions(query)
    return [dict(question=q,**run(q,min(limit,3))) for q in found[:MAX_QUESTIONS]] if found else None

def _page_hits(root,domains,query,limit):
    """Pages of the document folders of these domains for search and ask, from the knowledge base (core/sources.py): best first within
    a domain, the domains in the order given. Hidden document folders are never indexed."""
    from . import sources
    pages=[]
    for domain in domains:
        for h in sources.search(root,domain,query,limit,pages=True):
            rel=Path(h['file']).relative_to(h['folder']).as_posix() if Path(h['file']).is_relative_to(h['folder']) else h['path']
            try:revision=hashlib.sha256(Path(h['file']).read_bytes()).hexdigest()
            except OSError:revision=None
            pages.append({'origin':'folder','domain':domain,'folder':h['folder'],'folder_title':h['folder_title'],'title':Path(rel).stem,'path':rel,
                          'file':h['file'],'heading':h['symbol'],'snippet':h['snippet'],'line_start':h['line_start'],'line_end':h['line_end'],'revision':revision,
                          'score':h['score'],'relevance':h['relevance'],'label':'document'})
    return pages[:limit]

def _ask(root,domain,query,limit,cwd=None):
    """Notes first (the search command's ranking), then source excerpts from the project knowledge base, each labelled.
    A query of several questions is also answered one by one: `questions` holds each question's own notes and sources."""
    from . import sources
    if not query.strip():raise ValueError('ask needs a question')
    limit=max(1,min(20,limit))
    config,globals_,primary,foreign=_search_scope(root,domain)
    from .branches import View
    view=View(cwd,root,config) if cwd else None
    found=_note_hits(root,domain,query,'fallback',limit,False,{},config,globals_,primary,foreign,view=view)
    notes=[dict(h,label='note') for h in found['results']]
    excerpts=sources.search(root,domain,query,limit)
    info=sources.state(root,domain)
    result={'ok':True,'query':query,'domain':domain,'notes':notes,'sources':excerpts,'relevant':found['relevant'],
            'knowledge_base':dict(info,syncing=sources.syncing(root,domain)) if info else {'files':0,'syncing':sources.syncing(root,domain)}}
    result['pages']=_page_hits(root,primary,query,limit)
    if notes and not found['relevant']:result['hint']='No note passed the relevance check; the notes are the closest matches, least likely to apply.'
    if not info:result['knowledge_base']['hint']='No knowledge-base index yet: run source-sync (it also starts at session start). Sources: `sources`.'
    elif not excerpts:result['knowledge_base']['hint']='No source excerpt matched; try other words, or read the files.'
    def one(q,n):
        found=_note_hits(root,domain,q,'fallback',n,False,{},config,globals_,primary,foreign,view=view)
        return {'notes':[dict(h,label='note') for h in found['results']],'sources':sources.search(root,domain,q,n),'pages':_page_hits(root,primary,q,n),'relevant':found['relevant']}
    each=_each_question(query,limit,one)
    if each:result['questions']=each
    return result

def _emit(result,args):
    """Text for a person at a terminal, else compact JSON (agents, apps, pipes, --json)."""
    if not args.json and sys.stdout.isatty():
        from .render import render
        print(render(result))
    else:print(json.dumps(result,ensure_ascii=False,separators=(',',':')))

UNBOUND='unbound_project: no memory domain is bound to this folder'

def error_code(message,exc=None):
    """busy for a lock timeout (common.file_lock); else stale, conflict or invalid, from the message's own wording: the text before any
    quoted value or ': detail', so a note title, tag or path inside the message cannot change the code."""
    import re
    if isinstance(exc,TimeoutError) and message.startswith('timed out locking'):return 'busy'   # common.file_lock
    head=re.split(r''': |["']''',message,maxsplit=1)[0].lower()
    return 'revision_required' if head=='revision_required' else 'stale' if 'stale' in head else 'conflict' if 'conflict' in head else 'invalid'

def next_step(code,message,command=None):
    """One plain next step for an error an agent can act on, else None."""
    if code=='busy':return 'Another memory command holds the store lock; retry in a few seconds.'
    if code=='revision_required':return 'Read the note first (read REF prints its revision), then pass it: --expected-revision REVISION, or REF@REVISION for the other notes a command names.'
    if message.startswith('stale_revision'):return 'Someone changed the note after you read it: read it again, redo your change on what it holds now, and pass the new revision.'
    if message.startswith('unbound_project'):return 'Pass --domain DOMAIN (alm domains lists them), or bind this folder with: bind DOMAIN FOLDER'
    if message.startswith('no_store'):return 'Check the --root path. To start a store, create the folder, then run: --root FOLDER bind DOMAIN PROJECT_FOLDER, then: --root FOLDER migrate --schema'
    if message.startswith('bad_arguments'):return f"Run: {command or 'alm'} --help"
    if message.startswith('rule_type'):return 'Pass --type policy or --type preference with --rule, or leave --rule out (a rule note takes --no-rule before it changes type)'
    if message.startswith('not_found: no operation'):return 'List operation IDs with: history'
    if message.startswith(('Expected one note ID','No note with ID')):return "Find the note's ref with: search 'words from its title'"
    return None

def report_error(message,code,as_json,command=None):
    """Print an error the way main does (one line plus next: at a terminal, else the JSON error shape on stderr); return its exit code."""
    hint=next_step(code,message,command)
    if not as_json and sys.stderr.isatty():print(f'alm: error ({code}): {message}'+(f'\nnext: {hint}' if hint else ''),file=sys.stderr)
    else:print(json.dumps({'ok':False,'error':dict({'code':code,'message':message},**({'next':hint} if hint else {}))},separators=(',',':')),file=sys.stderr)
    return 6 if code=='stale' else 5 if code=='conflict' else 2

class _ArgumentError(Exception):
    def __init__(self,message,prog):
        super().__init__(message)
        self.prog=prog

class JsonArgumentParser(argparse.ArgumentParser):
    """Raises on a usage error so main can report it in the JSON error shape; subcommand parsers inherit the class."""
    def error(self,message):raise _ArgumentError('bad_arguments: '+message,self.prog)

class _RequestStdin(__import__('io').StringIO):
    """An in-process command's stdin; `given` says whether the caller passed one, so a command that needs a body can tell an
    empty body from none (NS-2C re-review, R2-D5)."""
    def __init__(self,text,given):
        super().__init__(text)
        self.given=given

def run_inprocess(root,cwd,argv,stdin='',given=False,where='cli.run_inprocess'):
    """Run one CLI command in this process, as the MCP server does: (exit code, result JSON, error {code, message, next?})."""
    import contextlib,io
    real_in=sys.stdin
    out=io.StringIO()
    error=io.StringIO()
    sys.stdin=_RequestStdin(stdin,given)
    try:
        with contextlib.redirect_stdout(out),contextlib.redirect_stderr(error):
            try:code=main(['--json','--root',str(root),'--cwd',str(cwd)]+argv)
            except SystemExit as exc:code=exc.code if isinstance(exc.code,int) else 2
    except Exception as exc:  # one failing call must not end the server
        from .logs import swallowed
        swallowed(where,exc,root)
        code=1
        error=io.StringIO(json.dumps({'ok':False,'error':{'code':'internal','message':f'{type(exc).__name__}: {exc}'}}))
    finally:sys.stdin=real_in
    def decode(text):
        try:return json.loads(text) if text.strip() else None
        except ValueError:return {'text':text[:16000]}
    failure=decode(error.getvalue())
    if isinstance(failure,dict) and 'text' in failure:failure={'code':'invalid','message':failure['text'][:2000]}
    elif isinstance(failure,dict) and 'error' in failure:failure=failure['error']
    return code,decode(out.getvalue()),failure

def _propose(root,data,domain,session,to_global,redact=False,cwd=None,branch_mode=None):
    """Stage one draft note for the main agent: checked like a capture where that is cheap, written only to .turns/.
    Credentials and text the user marked <private> are refused (or redacted) before anything reaches disk."""
    from . import proposals
    from .notes import quality_warnings,taxonomy
    from .note_format import format_body
    from .repository import find_secret
    if isinstance(data,list):raise ValueError('propose takes one note; run it once per note')
    data=dict(data)
    from .note_types import check_type
    check_type(data.get('type') or 'knowledge',root)
    from .repository import RULE_TYPES,rule_type_error
    for flag in ('rule','pinned'):
        if flag in data and not isinstance(data[flag],bool):raise ValueError(f'{flag} must be true or false')   # as capture checks it; the draft keeps it
    if data.get('rule') is True and (data.get('type') or 'knowledge') not in RULE_TYPES:raise ValueError(rule_type_error(data.get('type')))
    if redact:_redact(data)
    # Everything the draft file stores is screened, its digest metadata included.
    found=find_secret('\n'.join([str(data.get(k) or '') for k in ('title','body','context','idempotency_key')]+[c for c in data.get('commands') or [] if isinstance(c,str)]
                                +[json.dumps(data.get(k)) for k in ('files','sources') if data.get(k)]))
    if found:raise ValueError(f'Potential credential detected ({found[0]} at character {found[1]}); remove it, replace it with a placeholder such as <REDACTED>, or pass --redact')
    from .private import check as private_check
    private_check(_session_state(root,session),data)
    if not session:raise ValueError('propose needs --session SESSION')
    if to_global:
        from .common import global_domain
        target=global_domain(root)
    else:target=data.get('domain') or domain
    if not target:raise ValueError('Project is unbound; pass --domain or bind it')
    title=str(data.get('title') or '').strip()
    if not title or not str(data.get('body') or '').strip():raise ValueError('A proposal needs a title and content (--summary, --section, --detail or a body)')
    known=taxonomy(root)
    unknown=[t for t in data.get('tags') or [] if t not in known]
    if unknown:raise ValueError('Unknown tags: '+', '.join(unknown)+'; use tags that taxonomy lists')
    data=dict(data,title=title,body=format_body(data['body']))
    if data.get('folder') is not None:
        from .note_folders import clean as clean_folder
        data['folder']=clean_folder(data['folder'])
    branch=_branch_of(data,target,root,cwd,_branch_mode(None,data) or branch_mode)   # the subagent's checkout; accepting keeps it
    if branch:data['branch']=branch
    warnings=quality_warnings({'title':title,'body':data['body'],'type':data.get('type') or 'knowledge'},root)
    row=proposals.write(root,session,target,data,warnings)
    from .usage import record
    record(root,'propose',[None],session,kind=data.get('type') or 'knowledge')
    result={'ok':True,'id':row['id'],'status':'proposed','domain':target,'title':title,
            'next':f"Name proposal {row['id']} in your report; the main agent saves it with proposals accept {row['id']} or rejects it with proposals reject {row['id']} --reason R."}
    if warnings:result['quality_warnings']=warnings
    return result

def _maintenance_hint(root):
    """The `review` hint's sentence about automatic maintenance, only while it is enabled."""
    from . import maintenance_state as ms
    try:on=ms.config(root)['enabled']
    except ValueError:on=False
    return 'Automatic maintenance is on for this store: within its policy it archives, resolves and supersedes notes on its own and records why (maintenance history); restore REF undoes an archive. ' if on else ''

HELP={'setup':'Choose or move the shared memory folder','upgrade':'Install the newest release (the latest branch) from the source checkout','bind':'Bind a domain to project folders or include another domain','unbind':'Remove a domain binding','capture':'Save a note','propose':'Stage a draft note for the main agent (subagents)','proposals':'List, show, accept or reject staged notes and page edits','job':'Model work waiting for this session: list, show, submit or drop','search':'Find notes, pages, sources and links; list notes','read':'Show one note',
 'update':'Change a note','supersede':'Retire a note in favour of another','review':'Notes that are due, stale or duplicated','open':'Open plans, bugs, risks and action items','check':'Tick an action item',
 'timeline':'Notes around a date or note','ingest':'Import Claude auto-memory files','export':'Write notes to a zip, a Markdown folder or JSON','import':'Import an exported zip, Markdown files or a list','confirm':'Mark a note still true',
 'resolve':'Finish a plan, bug or risk','reopen':'Reopen a resolved note','restore':'Bring back an archived note','archive':'Retire a note without a replacement','stats':'Usage over the last days','eval':'Draft a retrieval fixture from the trace journal','logs':'Show the operational log','delete':'Delete one note',
 'rewrite':'Rewrite several note bodies','folder':'Move or rename a note folder','folders':'List note folders with their note counts','replace':'Replace one text in every note of a domain, after a preview','restructure':'Rewrite notes into the current layout with a model, after a preview','merge':'Merge notes into one','history':'Recent operations','recap':'Summary of recent activity','log':'Note history',
 'undo':'Undo an operation','recover':'Finish or abandon an interrupted operation','diff':'Show what an operation changed','doctor':'Check the install and the store','backup':'Back up the store','housekeep':'Run daily backup and prune old journals and logs',
 'restore-backup':'Restore the store from a backup','migrate':'Migrate the store (--schema, --note-types or --baseline)','rebuild':'Rebuild search indexes',
 'maintenance':'Automatic maintenance','rebaseline':'Re-baseline notes a file change did not touch','semantic':'Semantic search settings','validate':'Check notes against the rules','query':'Query the store','taxonomy':'Show the tag taxonomy, or add tags',
 'project':'Create or change a project','projects':'List projects','system':'Create or change a system','systems':'List systems','type':'Create, change or retire a custom note type','types':'List note types, built-in and custom','source':'Add or remove a knowledge-base source','sources':'List knowledge-base sources',
 'source-sync':'Re-index knowledge-base sources','ingest-scan':'Scan for files to ingest','ingest-skip':'Skip an ingest candidate','ask':'Ask a question about the project',
 'views':'Saved views','wiki':'Domain wiki','pdf':'PDF documents from notes','compose':'Write a finished page, deck, report or graphic from notes with a model','batch':'Run several commands from a JSON file','retag':'Rename tags across notes','remap':'Move notes between domains','promote':'Promote notes to the global domain',
 'off':'Turn Living Memory off for this session','on':'Turn Living Memory back on for this session','status':'Whether Living Memory is on for this session','start':'Open a session and print its context where Claude Code runs no hooks (hookless mode)','capture-finalize':'Record which notes a turn saved','domains':'List domains','config':'Show or change store settings','learning':'Automatic retrieval learning: status, run, accept or reject a proposal, label a prompt','aliases':'List or remove learned aliases (learned_aliases)',
 'help':'Protocol details by topic','version':'Version and command list','doc':'Document folder pages: read them, and stage edits with doc propose','mcp':'MCP server a harness starts from its MCP config (setup.py --mcp)','sync':'Sync a domain with an Obsidian vault','overlay-build':'Build the Obsidian overlay','overlay-teardown':'Remove the overlay from a vault','overlay-sync-all':'Sync every domain with the vault'}

# The groups `alm --help` lists the commands under (CLI-2); every command is in exactly one.
HELP_GROUPS=(
 ('Everyday',('help','start','capture','propose','proposals','search','read','update','supersede','open','check','confirm','resolve','reopen','ask','timeline','log','recap','capture-finalize','status','off','on','doc')),
 ('Maintenance',('review','maintenance','job','learning','aliases','rebaseline','stats','eval','history','diff','undo','recover','restore','doctor','validate','rebuild','semantic','backup','housekeep','logs')),
 ('Direct writes (journaled, undo OPERATION)',('archive','rewrite','restructure','remap','promote','source','project','system','type')),
 ('Bulk writes (journaled, undo OPERATION; the harness asks first)',('replace','folder','delete','merge','retag','migrate','restore-backup','import','ingest','overlay-teardown')),
 ('Admin',('setup','upgrade','bind','unbind','config','domains','folders','projects','systems','types','sources','source-sync','ingest-scan','ingest-skip','taxonomy','views','wiki','pdf','compose','export','query','batch','sync','overlay-build','overlay-sync-all','mcp','version')))

def _grouped_commands():
    width=max(len(name) for _,names in HELP_GROUPS for name in names)+2
    return '\n\n'.join(heading+':\n'+'\n'.join(f'  {name:<{width}}{HELP.get(name,"")}' for name in names) for heading,names in HELP_GROUPS)

def _doc_parsers(p,common):
    """The `doc` command group: `doc ACTION ...`. Pages are the files of document folders (--file); only text files take proposals."""
    ds=p.add_subparsers(dest='doc_action',required=True,metavar='ACTION')
    def dsub(name,text,parent=ds):
        q=parent.add_parser(name,description=text,help=text)
        common(q,True)
        return q
    def folder_page(q):q.add_argument('--file',metavar='PATH',required=True,help='A file of a document folder (absolute, or relative to the working folder)')
    def private(q):q.add_argument('--include-hidden','--include-private',dest='include_private',action='store_true',help='Include hidden document folders (the user at a terminal only; refused to agents)')
    q=dsub('read','Read a file of a document folder (binary, PDF and Word files give no text)')
    folder_page(q)
    q.add_argument('--max-chars',type=int)
    private(q)
    q=dsub('propose','Stage an edit of a text file of a document folder for the user to review (agents may run it)')
    folder_page(q)
    q.add_argument('--base-revision',help='The revision you read; leave out for a new page')
    q.add_argument('--body-file',type=Path)
    q.add_argument('--note')
    q.add_argument('--session')
    private(q)
    q=dsub('undo','Undo a document folder operation')
    q.add_argument('operation_id')
    private(q)
    q=dsub('folder','Document folders: register a folder and configure how far agents reach into it')
    fs=q.add_subparsers(dest='folder_action',required=True,metavar='ACTION')
    q=dsub('set','Register a document folder or change its settings',fs)
    q.add_argument('path')
    q.add_argument('--visibility',choices=['hidden','searchable','injectable'],
                   help='hidden: agents treat the folder as missing. Left out: the folder keeps what Living Memory holds for it (a new one is searchable)')
    q.add_argument('--title',metavar='TEXT',help='The name agents see for the folder (at most 200 characters; empty clears it). Left out: kept')
    q=dsub('unset','Remove a document folder (a hidden one stays excluded unless --forget)',fs)
    q.add_argument('path')
    q.add_argument('--forget',action='store_true')

def _doc_body(args,required=False):
    """A page body as bytes, exactly as given: --body-file, else stdin (in-process, the caller's stdin text). Never decoded here.
    required: a terminal or an in-process call without stdin is refused instead of read as an empty body."""
    from .docs import MAX_PAGE_BYTES
    if getattr(args,'body_file',None):
        if args.body_file.stat().st_size>MAX_PAGE_BYTES:raise ValueError(f'A page is at most {MAX_PAGE_BYTES//(1024*1024)} MiB')
        return args.body_file.read_bytes()
    stream=sys.stdin
    absent=stream is None or (hasattr(stream,'isatty') and stream.isatty()) or getattr(stream,'given',True) is False
    if absent and required:raise ValueError('Give the text with --body-file or on stdin')
    if absent:return b''
    return stream.buffer.read(MAX_PAGE_BYTES+1) if hasattr(stream,'buffer') else stream.read().encode('utf-8')

_IN_BATCH=[0]   # >0 while batch runs its items: they may not ask for hidden document folders

def _proposal_kind(pid):
    from .proposals import kind_of
    return kind_of(pid)

def _accept_note(parser,args):
    """`proposals accept ID` for a staged note: the code path of `capture --from-proposal ID` with nothing beside it. --rule and --pin go with it."""
    stray=[flag for flag,given in (('--edited',getattr(args,'edited',False)),('--body-file',getattr(args,'body_file',None)),('--expected-revision',getattr(args,'expected_revision',None)),('--reason',getattr(args,'reason',None)),('--include-hidden',getattr(args,'include_private',False)),('--folder-id',getattr(args,'folder_id',None))) if given]
    if stray:raise ValueError(', '.join(stray)+' belong to a page edit, not a staged note')
    cap=parser.parse_args(['capture','--from-proposal',args.id])
    for name in ('root','domain','cwd','json','actor','session','turn','rule','pin'):setattr(cap,name,getattr(args,name,None))
    cap.accepting=True
    return cap

def _proposals(args,root):
    """`proposals list|show|accept|reject` for staged notes (8 hex digits, core/proposals.py) and page edits (12, core/docs.py, document folders)."""
    from . import proposals,docs
    private=getattr(args,'include_private',False)
    if args.action=='list':
        rows=[]
        folder_id=args.folder_id
        if args.kind=='note' and folder_id:raise ValueError('--folder-id belongs to page edits, not staged notes')
        if args.kind in ('note','all') and not folder_id:
            want_domain=canonical_domain(args.domain,root) if args.domain else None
            rows+=[dict(proposals.listing(r),kind='note') for r in proposals.rows(root,'any' if args.status=='all' else args.status,args.session)
                   if not want_domain or r.get('domain')==want_domain]
        if args.kind in ('page','all'):
            names=[canonical_domain(args.domain,root)] if args.domain else [d['name'] for d in list_domains(root)['domains'] if (root/'domains'/d['name']/'folder-proposals').is_dir()]
            rows+=[dict(r,kind='page') for r in docs.proposals(root,names,folder_id,private,args.status,session=args.session)['proposals']]
        return {'ok':True,'kind':args.kind,'status':args.status,'proposals':rows,
                'next':'proposals show ID reads one; proposals accept ID saves it (a note as staged, a page edit as proposed); proposals reject ID --reason R drops it; capture --from-proposal ID with a whole note saves an edited note'}
    if not args.id:raise ValueError(f'proposals {args.action} needs the proposal ID')
    kind=_proposal_kind(args.id)
    if not kind:raise ValueError('A proposal ID is 8 hexadecimal characters (a staged note) or 12 (a page edit), as proposals list shows it')
    if args.action=='show':
        return {'ok':True,'kind':kind,'proposal':proposals.get(root,args.id) if kind=='note' else docs.show_proposal(root,args.id,private)['proposal']}
    if args.action=='accept':   # a note was turned into a capture before this point
        stray=[flag for flag,given in (('--rule',getattr(args,'rule',False)),('--pin',getattr(args,'pin',False)),('--turn',getattr(args,'turn',None))) if given]
        if stray:raise ValueError(', '.join(stray)+' belong to a staged note, not a page edit')
        if args.body_file and not args.edited:raise ValueError('--body-file goes with --edited')
        return dict(docs.accept(root,args.id,args.expected_revision,private,_doc_body(args,required=True) if args.edited else None),kind='page')
    if kind=='page':return dict(docs.reject(root,args.id,args.reason,private),kind='page')
    if not args.reason:raise ValueError('proposals reject needs --reason (one line: why it is not worth a note)')
    from .repository import store_lock as _lock
    with _lock(root):row=proposals.settle(root,args.id,'rejected',reason=' '.join(args.reason.split())[:200])
    from .usage import record
    record(root,'proposal-reject',[None],getattr(args,'session',None) or os.environ.get(SESSION_ENV))
    return {'ok':True,'kind':'note','id':row['id'],'status':'rejected'}


def _doc(args,root,domain,cwd=None):
    import re
    from . import docs
    action=args.doc_action
    private=getattr(args,'include_private',False)
    if action=='read':
        from . import folder_docs
        return folder_docs.read_file(root,args.file,cwd,args.max_chars,private)
    if action=='propose':
        from . import folder_docs
        return folder_docs.propose_file(root,args.file,_doc_body(args),cwd,args.base_revision,args.note,args.session or os.environ.get(SESSION_ENV),private)
    if action=='folder':
        from . import folder_policy
        if args.folder_action=='unset':return folder_policy.unset_folder(root,args.path,args.forget)
        if not domain:raise ValueError(UNBOUND)
        return folder_policy.set_folder(root,args.path,domain,args.visibility,args.title)
    from .governance import undo
    try:journal=read_json(root/'.operations'/args.operation_id/'journal.json',None) if re.fullmatch(r'[A-Za-z0-9_-]{1,100}',args.operation_id) else None
    except ValueError:journal=None
    # Judged by what the operation changed, not by its kind: an undo of an undo stays a document folder operation after its parent is pruned.
    if not isinstance(journal,dict) or not docs.is_folder_journal(journal.get('effects')):raise ValueError(f'not_found: {args.operation_id} is not a document folder operation; use undo for others')
    if not private and docs.journal_private(root,journal,authorize=True):raise ValueError(f'not_found: {args.operation_id} is not a document folder operation; use undo for others')
    return undo(root,args.operation_id,private)

def build_parser():
    parser=JsonArgumentParser(prog='alm',description='Agentic Living Memory: the notes your coding agents keep between sessions. Run alm COMMAND --help for a command.',
                              epilog=_grouped_commands(),formatter_class=argparse.RawDescriptionHelpFormatter)
    def common(p,suppress=False):
        default=argparse.SUPPRESS if suppress else None
        p.add_argument('--root',type=Path,default=default)
        p.add_argument('--domain',default=default)
        p.add_argument('--cwd',default=default)
        p.add_argument('--json',action='store_true',default=argparse.SUPPRESS if suppress else False)
        p.add_argument('--actor',choices=['main','subagent'],default=argparse.SUPPRESS if suppress else os.environ.get('LIVING_MEMORY_ACTOR','main'))
    common(parser)
    from . import __version__
    parser.add_argument('-V','--version',action='version',version=f'alm {__version__}')
    subs=parser.add_subparsers(dest='command',required=True,metavar='COMMAND',help='one of the commands listed below')
    # No help= here, so argparse does not print its own flat list; the epilog lists them by group.
    def sub(name):
        p=subs.add_parser(name,description=HELP.get(name))
        common(p,True)
        return p
    p=sub('setup')
    p.add_argument('--location',type=Path)
    p.add_argument('--non-interactive',action='store_true')
    p.add_argument('--source',type=Path,help='Move the store from this folder (default: the configured store) to --location')
    p=sub('upgrade')
    w=p.add_mutually_exclusive_group()
    w.add_argument('--rewire',action='store_true',help='Run the harness wiring updates the install reports (the default since 1.2.0)')
    w.add_argument('--no-rewire',action='store_true',help='Only list the harness wiring updates (hooks, the Living Memory block and the Writing style block) instead of running them')
    g=p.add_mutually_exclusive_group()
    g.add_argument('--pdf',dest='pdf',action='store_const',const=True,default=None,help='Also install the optional pypdf package (PDF text in document folders) with pip')
    g.add_argument('--no-pdf',dest='pdf',action='store_const',const=False,help='Pass --no-pdf to install.py: pypdf is not installed')
    from .instructions import TOPICS
    p=sub('help')
    p.add_argument('topic',nargs='?',choices=list(TOPICS))
    p=sub('bind')
    p.add_argument('name')
    p.add_argument('prefix',nargs='*',help='Folders to bind (optional when the domain is bound and --include is given)')
    p.add_argument('--include',action='append',default=[],metavar='DOMAIN',help="Also search this domain's notes from NAME (one-way; repeat for more)")
    from .settings import HELP as SETTING_HELP
    _cfg_epilog='Settings:\n'+'\n'.join(f'  {k:<18}{v}' for k,v in SETTING_HELP.items())
    p=sub('config')
    cs=p.add_subparsers(dest='action',required=True,metavar='ACTION')
    q=cs.add_parser('get',description='Show store settings or one key',help='Show store settings or one key',epilog=_cfg_epilog,formatter_class=argparse.RawDescriptionHelpFormatter)
    common(q,True)
    q.add_argument('key',nargs='?',help=', '.join(SETTING_HELP))
    q=cs.add_parser('set',description='Change one store setting',help='Change one store setting',epilog=_cfg_epilog,formatter_class=argparse.RawDescriptionHelpFormatter)
    common(q,True)
    q.add_argument('key',help=', '.join(SETTING_HELP))
    q.add_argument('value',help='JSON value, for example true, false, ["_global"] or {"repo": ["alias"]}; null restores the default')
    p=sub('unbind')
    p.add_argument('name',help='A bound domain with no notes left (move them with remap first)')
    g=p.add_mutually_exclusive_group()
    g.add_argument('--prefix',help='Remove only this folder from the binding and keep the domain and its notes (after a bound folder moved)')
    g.add_argument('--include',metavar='DOMAIN',help='Stop including this domain; the binding and its other includes stay')
    # Legacy forms keep working but are left out of help: --tags, --prefix and a third positional (tags).
    def capture_flags(p):
     p.add_argument('items',nargs='*',metavar='TITLE BODY',help='Title and body; or use --title and --summary')
     p.add_argument('--global',dest='to_global',action='store_true',help='Save to the global domain (knowledge that holds beyond this project); overrides --domain')
     p.add_argument('--payload-file',type=Path)
     p.add_argument('--content-file','--body-file',dest='content_file',type=Path)
     p.add_argument('--title')
     p.add_argument('--tag',action='append',default=[])
     p.add_argument('--tags',default='',help=argparse.SUPPRESS)
     p.add_argument('--prefix',help=argparse.SUPPRESS)
     p.add_argument('--type',type=_type_name,help='Note type (default: knowledge)')
     p.add_argument('--context',default='')
     p.add_argument('--idempotency-key')
     p.add_argument('--session')
     p.add_argument('--turn')
     p.add_argument('--allow-similar',action='store_true')
     p.add_argument('--supersedes',action='append',default=[],metavar='REF@REVISION',help="A note this one replaces, with the revision you read; it is retired in the same transaction, and its links and files are carried over (see --drop-links)")
     p.add_argument('--drop-links',action='store_true',help='With --supersedes: do not carry the links and files of the replaced note over')
     p.add_argument('--review-by',help='YYYY-MM-DD; status/plan/bug/risk/map/runbook/brief notes get a default')
     p.add_argument('--pin',action='store_true',help=PIN_HELP)
     p.add_argument('--rule',action='store_true',help=RULE_HELP)
     for facet in CAPTURE_FACETS:p.add_argument('--'+facet,action='append',default=[])
     p.add_argument('--redact',action='store_true',help="Replace credentials with <redacted type='KIND'/> instead of rejecting the note")
     sections_args(p)
     _file_flags(p)
    p=sub('capture')
    capture_flags(p)
    p.add_argument('--from-proposal',metavar='ID',help='Save this staged note edited: give the whole note (title and content) beside it. To save it as staged run proposals accept ID')
    p=sub('propose')
    capture_flags(p)
    PRIV_HELP='Include hidden document folders (the user at a terminal only; refused to agents)'
    p=sub('proposals')
    ps=p.add_subparsers(dest='action',required=True,metavar='ACTION')
    q=ps.add_parser('list',description='List staged notes and page edits',help='List proposals (default)')
    common(q,True)
    q.add_argument('--kind',choices=['note','page','all'],default='all',help='Staged notes, page edits or both (default all)')
    q.add_argument('--status',choices=['pending','accepted','rejected','all'],default='pending',help='Which proposals (default pending)')
    q.add_argument('--session',help='Only this session')
    q.add_argument('--folder-id',help='Only page edits of this document folder, by its df- id (--domain narrows them to a domain)')
    q.add_argument('--include-hidden','--include-private',dest='include_private',action='store_true',help=PRIV_HELP)
    q=ps.add_parser('show',description='Show one proposal',help='Show one proposal')
    common(q,True)
    q.add_argument('id',help='Proposal ID (8 hex digits: a staged note; 12: a page edit)')
    q.add_argument('--include-hidden','--include-private',dest='include_private',action='store_true',help=PRIV_HELP)
    q=ps.add_parser('accept',description='Accept a staged note or page edit',help='Accept a proposal')
    common(q,True)
    q.add_argument('id',help='Proposal ID (8 hex digits: a staged note; 12: a page edit)')
    q.add_argument('--session',help='Accept a note: the session that saves it')
    q.add_argument('--rule',action='store_true',help='Accept a note: make it a rule')
    q.add_argument('--pin',action='store_true',help='Accept a note: pin it')
    q.add_argument('--turn',help='Accept a note: with --session, the turn it settles')
    q.add_argument('--expected-revision',help='Accept a page edit: the page must be at this revision')
    q.add_argument('--body-file',type=Path)
    q.add_argument('--edited',action='store_true',help='Accept a page edit: write your merge (from --body-file or stdin) instead, against --expected-revision')
    q.add_argument('--include-hidden','--include-private',dest='include_private',action='store_true',help=PRIV_HELP)
    q=ps.add_parser('reject',description='Reject a staged note or page edit',help='Reject a proposal')
    common(q,True)
    q.add_argument('id',help='Proposal ID (8 hex digits: a staged note; 12: a page edit)')
    q.add_argument('--reason',help='Why, one line (a staged note needs it)')
    q.add_argument('--session',help='Session recording the rejection')
    q.add_argument('--include-hidden','--include-private',dest='include_private',action='store_true',help=PRIV_HELP)
    p=sub('search')
    p.add_argument('query',nargs='?',default='')
    p.add_argument('--file',help='Notes about this file or folder: listed in their files property, or named in the body')
    p.add_argument('--scope',choices=['active','fallback','all'],help='Notes: which domains (default fallback)')
    p.add_argument('--limit',type=int,help='Most results. Default 5 (notes, sources, transcript), 10 (pages), 200 (list); at most 20, 50, 20, 1000')
    p.add_argument('--filter',action='append',default=[])
    p.add_argument('--rebuild',action='store_true',help='Rebuild the search index first')
    p.add_argument('--sources',action='store_true',help='Source excerpts from the project knowledge base only')
    p.add_argument('--explain',action='store_true',help='Add why each note was found: backend, scores, gate and the section the prompt hook would deliver')
    p.add_argument('--pages',action='store_true',help='Pages of document folders only (with --all-domains: every domain)')
    p.add_argument('--transcript',action='store_true',help="This session's own transcript, for detail a compaction summarized away; needs --session")
    p.add_argument('--session',help='--transcript: the session whose transcript to search; a notes search: the session searching (defaults to $CLAUDE_CODE_SESSION_ID, else the one session active in this folder)')
    p.add_argument('--all',action='store_true',help='--transcript: search the whole transcript, not only what precedes the latest compaction')
    p.add_argument('--links',action='store_true',help='The [[Title]] link graph between notes (no query)')
    p.add_argument('--status',choices=['active','resolved','archived','superseded','any'],help='Filter by status (--links: active or any; notes/list: default active)')
    p.add_argument('--type',type=_type_name,action='append',help='Only this note type (repeatable)')
    p.add_argument('--tag',action='append',default=[],help='Only notes with this tag (repeatable: all must match)')
    p.add_argument('--project',help='Only notes tagged project/SLUG')
    p.add_argument('--folder',help='Only notes in this note folder and its subfolders')
    p.add_argument('--all-domains',action='store_true',help='Search every domain folder, not only --domain')
    p.add_argument('--with-summary',action='store_true',help='A list: add summary, files and actions {open, done} to each row')
    p.add_argument('--offset',type=int,help='A list: skip this many rows')
    p.add_argument('--include-hidden','--include-private',dest='include_private',action='store_true',help='A list: show notes withheld because a file they were made from is now in a hidden document folder (user only; refused to agents)')
    p=sub('read')
    p.add_argument('reference')
    p.add_argument('--max-chars',type=int,default=16000)
    p.add_argument('--metadata-only',action='store_true')
    p.add_argument('--section',help='Only this section, by heading (as search evidence and prompt lines name it)')
    p.add_argument('--session',help='The session reading (defaults to $CLAUDE_CODE_SESSION_ID, else the one session active in this folder)')
    p.add_argument('--include-hidden','--include-private',dest='include_private',action='store_true',help='Show a note withheld because a file it was made from is now in a hidden document folder (user only; refused to agents)')
    p=sub('update')
    p.add_argument('reference')
    p.add_argument('--title')
    p.add_argument('--body')
    p.add_argument('--body-file','--content-file',dest='body_file',type=Path)
    p.add_argument('--tag',action='append')
    p.add_argument('--add-tag',action='append',help='Append a tag without replacing existing tags (repeatable)')
    p.add_argument('--remove-tag',action='append',help='Remove a tag from existing tags (repeatable)')
    p.add_argument('--type',type=_type_name)
    p.add_argument('--context')
    p.add_argument('--review-by')
    p.add_argument('--expected-revision',help=REV_HELP)
    p.add_argument('--payload-file',type=Path)
    p.add_argument('--session')
    p.add_argument('--turn')
    pins=p.add_mutually_exclusive_group()
    pins.add_argument('--pin',dest='pin',action='store_const',const=True,help=PIN_HELP)
    pins.add_argument('--unpin',dest='pin',action='store_const',const=False,help='Remove retirement protection (a pin change never counts as checking the note)')
    rules=p.add_mutually_exclusive_group()
    rules.add_argument('--rule',dest='rule',action='store_const',const=True,help=RULE_HELP)
    rules.add_argument('--no-rule',dest='rule',action='store_const',const=False,help='Stop showing the note in full at every session start (a rule change never counts as checking the note)')
    p.add_argument('--distinct',metavar='REF@REVISION',help='Record that this note and REF (same domain, with the revision you read) are different subjects, so neither replaces the other; needs --why')
    p.add_argument('--why',help='With --distinct: the reason, one line of 8 to 200 characters')
    p.add_argument('--not-distinct',metavar='REF@REVISION',dest='not_distinct',help='Remove the distinct record between this note and REF (kept on either note; with the revision you read), so maintenance may review the pair again')
    for facet in CAPTURE_FACETS:p.add_argument('--'+facet,action='append')
    p.add_argument('--redact',action='store_true',help="Replace credentials with <redacted type='KIND'/> instead of rejecting the note")
    sections_args(p,update=True)
    _file_flags(p)
    p=sub('supersede')
    p.add_argument('reference')
    p.add_argument('--expected-revision',help=REV_HELP)
    p.add_argument('--by',required=True,metavar='REF@REVISION',help='The note that replaces it, with the revision you read; its links and files are carried over (see --drop-links)')
    p.add_argument('--drop-links',action='store_true',help='Do not carry the links and files of the replaced note over')
    p.add_argument('--session')
    p.add_argument('--turn')
    p=sub('review')
    p.add_argument('--kind',action='append',choices=['stale','due','interim','branch','duplicate','warned','noisy'],help='Only this kind of row (repeatable): stale, due, interim, branch, duplicate, warned, noisy')
    p.add_argument('--limit',type=int,default=20)
    p.add_argument('--all-domains',action='store_true',help='Every domain folder, not only --domain')
    p.add_argument('--tag',action='append',default=[],help='Only notes with this tag (repeatable: all must match)')
    p=sub('open')
    p.add_argument('--due-by',metavar='DATE',help='Only items with a due date on or before DATE (YYYY-MM-DD)')
    p.add_argument('--owner',help='Only items owned by this name (case-insensitive)')
    p.add_argument('--sort',choices=['updated','due'],default='updated',help='updated: newest note first (default); due: earliest due date first, undated items last')
    p.add_argument('--pages',choices=['injectable','searchable','none'],default='injectable',help='Which document folder page tasks join the list: injectable (default: injectable document folders), searchable (searchable ones too) or none (notes only)')
    p.add_argument('--limit',type=int,default=50)
    p.add_argument('--all-domains',action='store_true',help='Every domain folder, not parents and global only')
    p.add_argument('--tag',action='append',default=[],help='Only notes with this tag (repeatable: all must match); page tasks have no tags, so none are listed then')
    p=sub('check')
    p.add_argument('reference')
    p.add_argument('item',nargs='?',help='Text of the action item: exact, or a unique part of it')
    p.add_argument('--index',type=int,help="1-based position among the note's action items, as open lists it")
    p.add_argument('--undo',action='store_true',help='Untick instead')
    p.add_argument('--expected-revision',help=REV_HELP)
    p.add_argument('--session')
    p.add_argument('--turn')
    p=sub('timeline')
    p.add_argument('reference',nargs='?',help='Anchor note; default: the newest note')
    p.add_argument('--date',help='YYYY-MM-DD: anchor at the first note on or after this date')
    p.add_argument('--before',type=int,default=5)
    p.add_argument('--after',type=int,default=5)
    p.add_argument('--type',type=_type_name,action='append')
    p.add_argument('--by',choices=['updated','created'],default='updated')
    p.add_argument('--all',action='store_true',help='Include superseded, archived and resolved notes')
    p=sub('ingest')
    p.add_argument('--source',type=Path,help="Auto-memory folder; default: Claude Code's folder for --cwd")
    p.add_argument('--redact',action='store_true',help="Replace credentials with <redacted type='KIND'/> instead of skipping the file")
    p.add_argument('--allow-similar',action='store_true')
    p=sub('export')
    p.add_argument('--out',type=Path,required=True,help='New file, or with --format markdown a new or empty folder, outside the store')
    p.add_argument('--format',choices=['zip','markdown','json'],default='zip',help='zip: a bundle that import reads (default); markdown: the note files in their folders; json: every note with its fields in one file')
    p.add_argument('--store',action='store_true',help='Every domain with its retired notes, tags, types, projects and systems, to move to another machine')
    p.add_argument('--include-hidden','--include-private',dest='include_private',action='store_true',help='Export notes withheld because a file they were made from is now in a hidden document folder (user only; refused to agents)')
    p.add_argument('--type',type=_type_name,action='append')
    p.add_argument('--tag',action='append',default=[],help='Only notes with this tag (repeatable: all must match)')
    p.add_argument('--all',action='store_true',help='Include superseded, archived and resolved notes')
    p=sub('import')
    p.add_argument('file',type=Path,help='A zip that export wrote; with --from, a folder of Markdown files or a text file')
    p.add_argument('--from',dest='source_kind',choices=['bundle','markdown','list'],default='bundle',help='bundle: a zip that export wrote (default); markdown: a folder of .md files, one note each; list: a text file, one note per bullet or line')
    p.add_argument('--dry-run',action='store_true',help='Show what the import would do and write nothing')
    p.add_argument('--on-conflict',choices=['skip','theirs','both'],help="A note that is here with other content. skip: keep the one here (default); theirs: take the bundle's; both: add the bundle's as a new note")
    p.add_argument('--add-missing',action='store_true',help='Add the tags, note types, projects, systems and domains the import needs and this store lacks (files: tags only)')
    p.add_argument('--map',action='append',default=[],metavar='OLD=NEW',help='A folder of the other machine and its folder here, for domains and projects (repeatable)')
    p.add_argument('--type',type=_type_name,help='--from markdown or list: the type of a note that names none (default: knowledge)')
    p.add_argument('--redact',action='store_true',help='--from markdown or list: replace credentials instead of skipping the item')
    p.add_argument('--allow-similar',action='store_true',help='--from markdown or list: import an item whose title is close to an existing note')
    p=sub('confirm')
    p.add_argument('reference')
    p.add_argument('--expected-revision',help=REV_HELP)
    p.add_argument('--session')
    p.add_argument('--turn')
    for name in ('resolve','reopen'):
        p=sub(name)
        p.add_argument('reference',help='A plan, bug or risk note')
        p.add_argument('--expected-revision',help=REV_HELP)
        p.add_argument('--session')
        p.add_argument('--turn')
    p=sub('restore')
    p.add_argument('reference',help='An archived note: it returns to notes/, pinned, with its id, body and verification baseline kept (a resolved note uses reopen, a superseded one is read through its successor)')
    p.add_argument('--expected-revision',help=REV_HELP)
    p.add_argument('--session')
    p.add_argument('--turn')
    p=sub('stats')
    p.add_argument('--days',type=int,default=30,help='Window, at most 30 (the diary keeps 30 days)')
    p.add_argument('--limit',type=int,default=10)
    p=sub('eval')
    es=p.add_subparsers(dest='action',required=True,metavar='ACTION')
    q=es.add_parser('sample',description='Draft a retrieval fixture from the trace journal (config set retrieval_traces true): recent prompts of the '
                    'domain, half that injected notes and half that did not, with expect set to the notes the hook chose, for you to correct',help='Draft a fixture to label')
    common(q,True)
    q.add_argument('--n',type=int,default=40,help='Prompts to draw, at most 200')
    q.add_argument('--days',type=int,default=14,help='Window, at most 30 (the journal keeps 30 days)')
    q.add_argument('--out',type=Path,help='Write the fixture to this file instead of returning it; an existing file is refused')
    p=sub('logs')
    p.add_argument('--level',choices=['debug','info','warning','error'],default='info',help='Lowest level shown')
    p.add_argument('--kind',choices=['hook','command','internal'])
    p.add_argument('--event',help='Hook event, command name or internal call site')
    p.add_argument('--days',type=int,default=1,help='Last N x 24 hours, at most 30 (logs keep 30 days)')
    p.add_argument('--limit',type=int,default=50)
    p=sub('delete')
    p.add_argument('reference')
    p.add_argument('--expected-revision',help=REV_HELP)
    p=sub('archive')
    p.add_argument('reference',help='A note to retire without a replacement (a plan, bug or risk that is finished uses resolve)')
    p.add_argument('--expected-revision',help=REV_HELP)
    p.add_argument('--payload-file',type=Path)
    p.add_argument('--session')
    p.add_argument('--turn')
    # A direct write replacing the bodies of several notes (a prose rewrite); titles never change.
    p=sub('rewrite')
    p.add_argument('--payload-file',type=Path,help='JSON list of {"ref", "revision", "body"}; default: stdin')
    p=sub('replace')
    p.add_argument('old',help='The exact text to find (case-sensitive)')
    p.add_argument('new',help="The text to put there; '' deletes it")
    p.add_argument('--word',action='store_true',help='Match OLD only as a whole word')
    p.add_argument('--type',type=_type_name,action='append',help='Only notes of this type (repeatable)')
    p.add_argument('--tag',action='append',default=[],help='Only notes with this tag (repeatable: all must match)')
    p.add_argument('--project',help='Only notes tagged project/SLUG')
    p.add_argument('--folder',help='Only notes in this note folder and its subfolders')
    p.add_argument('--apply',action='store_true',help='Write the change; without it the command only shows the matches')
    p.add_argument('--expected-revision',help='With --apply: the revision the preview printed')
    p.add_argument('--session')
    p=sub('folders')
    p.add_argument('--all-domains',action='store_true',help='Every domain folder, not only --domain')
    p=sub('folder')
    fs=p.add_subparsers(dest='action',required=True,metavar='ACTION')
    q=fs.add_parser('move',description='Move or rename a note folder with its subfolders and archived notes (journaled, undoable)',help='Move or rename a note folder')
    common(q,True)
    q.add_argument('old',help='The folder, such as auth/tokens')
    q.add_argument('new',help='Its new path; none: the top level')
    p=sub('merge')
    p.add_argument('--payload-file',type=Path,help='JSON {"target": "DOMAIN:ID@REVISION", "sources": ["DOMAIN:ID@REVISION", ...], "body": "..."}; default: stdin')
    p=sub('history')
    p.add_argument('--note')
    p.add_argument('--limit',type=int,default=20)
    p.add_argument('--include-hidden','--include-private',dest='include_private',action='store_true',help=PRIV_HELP)
    p.add_argument('--markdown',action='store_true',help='Return {ok, rows, markdown} with a dated list a person can read')
    p=sub('recap')
    p.add_argument('--days',type=int,default=7,help='Days back, 1 to 90')
    p.add_argument('--project',help='Project slug')
    p.add_argument('--all-domains',action='store_true',help='Every domain folder, not only --domain')
    p=sub('log')
    p.add_argument('--project',help='Project slug')
    p.add_argument('--since',help='ISO date or time')
    p.add_argument('--until',help='ISO date or time, inclusive')
    p.add_argument('--note',help='One note (REF or ID, deleted notes too)')
    p.add_argument('--type',help='Note type or session')
    p.add_argument('--event',help='created, updated, confirmed, superseded, resolved, archived, reopened, deleted, promoted, moved, undone or session')
    p.add_argument('--limit',type=int,default=50)
    p=sub('undo')
    p.add_argument('operation_id')
    p.add_argument('--include-hidden','--include-private',dest='include_private',action='store_true',help=PRIV_HELP)
    _doc_parsers(sub('doc'),common)
    p=sub('recover')
    p.add_argument('operation_id')
    p.add_argument('--direction',choices=['forward','backward'],default='forward')
    p.add_argument('--abandon',action='store_true',help='Stop treating the operation as pending; no note file is changed')
    p.add_argument('--include-hidden','--include-private',dest='include_private',action='store_true',help=PRIV_HELP)
    p=sub('diff')
    p.add_argument('operation_id')
    p.add_argument('--include-hidden','--include-private',dest='include_private',action='store_true',help=PRIV_HELP)
    p=sub('doctor')
    p=sub('backup')
    p.add_argument('--keep',type=int,default=7)
    p=sub('housekeep')
    p=sub('restore-backup')
    p.add_argument('file',type=Path)
    p=sub('migrate')
    g=p.add_mutually_exclusive_group(required=True)
    g.add_argument('--schema',action='store_true',help='Upgrade bindings, the tag taxonomy and the schema version')
    g.add_argument('--note-types',action='store_true',help="Rename notes to their type's filename prefix")
    g.add_argument('--baseline',action='store_true',help='Keep the old verification baseline of notes whose checked date predates their last update')
    p=sub('rebuild')
    p.add_argument('name',nargs='?')
    p=sub('rebaseline')
    p.add_argument('--dry-run',action='store_true',help='list each stale note and whether its change is relevant, write nothing')
    p.add_argument('--scheduled',action='store_true',help=argparse.SUPPRESS)
    p=sub('maintenance')
    ms=p.add_subparsers(dest='action',required=True,metavar='ACTION')
    q=ms.add_parser('status',description='Show maintenance status and budget',help='Show maintenance status')
    common(q,True)
    q=ms.add_parser('preview',description='Preview notes eligible for maintenance',help='Preview eligible notes')
    common(q,True)
    q.add_argument('--limit',type=int,default=10,help='At most this many rows (default 10)')
    q=ms.add_parser('run',description='Run automatic maintenance',help='Run maintenance')
    common(q,True)
    q.add_argument('--dry-run',action='store_true',help='Call the model and validate decisions without changing notes')
    q.add_argument('--runner',choices=['claude','session','none'],help='The model runner for this run (default: the model_runner setting)')
    q.add_argument('--scheduled',action='store_true',help=argparse.SUPPRESS)
    q=ms.add_parser('enable',description='Enable automatic maintenance',help='Enable maintenance')
    common(q,True)
    q.add_argument('--all-domains',action='store_true',help='Every configured non-global domain')
    q.add_argument('--model',help='Model alias (default sonnet)')
    q.add_argument('--max-notes-per-day',type=int,help='Notes reviewed per day (default 10)')
    q.add_argument('--timeout-seconds',type=int,help='Run time limit (default 300)')
    q.add_argument('--daily-budget-usd',help='Spending limit per day as a decimal string (default "1.00")')
    q=ms.add_parser('disable',description='Disable automatic maintenance',help='Disable maintenance')
    common(q,True)
    q=ms.add_parser('history',description='Show past maintenance runs',help='Show run history')
    common(q,True)
    q.add_argument('--limit',type=int,default=10,help='At most this many runs (default 10)')
    q.add_argument('--run',help='One run by ID, with its per-note decisions')
    p=sub('semantic')
    ss=p.add_subparsers(dest='action',required=True,metavar='ACTION')
    q=ss.add_parser('status',description='Show semantic search status',help='Show semantic status')
    common(q,True)
    q=ss.add_parser('install',description='Install a local semantic embedding model',help='Install embedding model')
    common(q,True)
    q.add_argument('--model',help='Model to install (default: the recommended one)')
    q.add_argument('--from',dest='source',type=Path,help='Folder already holding the model files, for an offline install; hashes are still verified')
    q=ss.add_parser('remove',description='Remove the semantic embedding model',help='Remove embedding model')
    common(q,True)
    q=ss.add_parser('rebuild',description='Rebuild semantic embeddings across domains',help='Rebuild embeddings')
    common(q,True)
    q=ss.add_parser('reweight',description='Take a new semantic_weighting snapshot from the active notes and rebuild the embeddings with it',help='New weight snapshot')
    common(q,True)
    q=ss.add_parser('native',description='Show or toggle native sqlite-vec KNN acceleration',help='Toggle native KNN')
    common(q,True)
    q.add_argument('value',nargs='?',choices=['on','off'],help='on or off')
    p=sub('validate')
    p.add_argument('name',nargs='?')
    p=sub('query')
    p.add_argument('sql')
    p=sub('taxonomy')
    ts=p.add_subparsers(dest='action',required=True,metavar='ACTION')
    q=ts.add_parser('show',description='Show the tag taxonomy (default)',help='Show the taxonomy (default)')
    common(q,True)
    q=ts.add_parser('add',description='Register one or more tags (direct, undoable)',help='Register tags')
    common(q,True)
    q.add_argument('tags',nargs='+',metavar='TAG')
    p=sub('project')
    p.add_argument('action',choices=['create','update','archive'])
    p.add_argument('--payload-file',type=Path)
    p=sub('projects')
    p.add_argument('--status',choices=['active','paused','archived','any'],default='any')
    p=sub('system')
    p.add_argument('action',choices=['create','update','retire'])
    p.add_argument('--payload-file',type=Path)
    p=sub('systems')
    p.add_argument('--status',choices=['active','deprecated','retired','any'],default='any')
    p=sub('type')
    p.add_argument('action',choices=['create','update','retire'])
    p.add_argument('--payload-file',type=Path)
    p=sub('types')
    p.add_argument('--all',action='store_true',help='Include retired custom types')
    p=sub('source')
    p.add_argument('action',choices=['add','remove','implicit'])
    p.add_argument('--payload-file',type=Path)
    p=sub('sources')
    p=sub('source-sync')
    p.add_argument('name',nargs='?',help='One source; default: all of the domain')
    p.add_argument('--rebuild',action='store_true',help='Drop and re-read what was indexed (all sources, or just NAME; a remote NAME is also fetched afresh)')
    p.add_argument('--all-remote',action='store_true',help='Also pull every confluence and notion source of the domain from the network (a remote NAME is always pulled; plain source-sync never touches the network)')
    p=sub('ingest-scan')
    p.add_argument('--source',help='One source (a `sources` name); default: all of the domain')
    p.add_argument('--limit',type=int,default=50)
    p.add_argument('--changed',action='store_true',help='Only files with no digest yet or a stale one')
    p=sub('ingest-skip')
    p.add_argument('--payload-file',type=Path)
    p=sub('ask')
    p.add_argument('query',nargs='+',help='A question about the project')
    p.add_argument('--limit',type=int,default=5,help='Notes and source excerpts shown, at most, of each')
    p=sub('views')
    vs=p.add_subparsers(dest='action',required=True,metavar='ACTION')
    q=vs.add_parser('list',description='List registered views (default)',help='List views (default)')
    common(q,True)
    q.add_argument('--all-domains',action='store_true',help='Every domain, not only --domain')
    q=vs.add_parser('add',description='Register a note view (REF), or an agent view of a project for an audience (--preset)',help='Add a view')
    common(q,True)
    q.add_argument('reference',nargs='?',help='The note (REF, ID prefix or exact title); leave out with --preset')
    q.add_argument('--title',help="The view's short title (default: the note title, or the preset's name and the project)")
    q.add_argument('--preset',choices=['status','onboarding','decisions','roadmap','slide','architecture','design'],
                   help='An agent view: a model writes it for this audience from the project\'s notes (see views build)')
    q.add_argument('--name',help='The agent view\'s name (lowercase letters, digits and hyphens; default PRESET or PRESET-PROJECT)')
    q.add_argument('--project',help='--preset: the project slug whose notes it covers (default: the whole domain)')
    q.add_argument('--tag',action='append',default=[],help='--preset: only notes with this tag (repeatable: all must match)')
    q.add_argument('--type',action='append',default=[],help="--preset: only notes of this type (repeatable; default: the preset's types)")
    q.add_argument('--ref',action='append',default=[],help='--preset: a note the view must use (repeatable)')
    q.add_argument('--request',help='--preset: what the user adds to the preset\'s brief (subject, reader, tone)')
    q=vs.add_parser('build',description='Write the text of an agent view with a model (only the sections whose notes changed)',help='Build an agent view')
    common(q,True)
    q.add_argument('reference',help='The agent view\'s name')
    q.add_argument('--restructure',action='store_true',help='Plan the sections again (a changed definition does this on its own)')
    q.add_argument('--model',help='The Claude model alias (default sonnet)')
    q.add_argument('--budget',help='Most to spend, in USD (default 3.00); the build stops when it is used and the next one continues')
    q.add_argument('--dry-run',action='store_true',help='Print the calls it would make; spends nothing')
    q.add_argument('--progress',action='store_true',help='One JSON line per finished call on stderr')
    q.add_argument('--runner',choices=['claude','session','none'],help='The model runner (default: the model_runner setting; session writes jobs for this session)')
    q=vs.add_parser('remove',description='Remove a registered view',help='Remove a view')
    common(q,True)
    q.add_argument('reference',help='Note REF, ID or title, or an agent view\'s name')
    q=vs.add_parser('render',description='Render one view or all views',help='Render views')
    common(q,True)
    q.add_argument('reference',nargs='?',help='The note (REF, ID prefix or exact title), or an agent view\'s name')
    q.add_argument('--all',action='store_true',help='Render every registered view')
    q.add_argument('--target',choices=['local','artifact','pdf'],default='local',help="local (dark, reloads itself), artifact (follows the viewer's theme) or pdf (agent views)")
    q.add_argument('--format',choices=['html','json'],default='html',help='The page, or the view model as JSON')
    q.add_argument('--out',type=Path,help='Write here instead of the standard path')
    q.add_argument('--paper',choices=['letter','a4'],default='letter',help='--target pdf: paper size (default letter)')
    q.add_argument('--theme',choices=['purple','emerald','emerald-light'],default='emerald-light',help='--target pdf: page theme (default emerald-light)')
    q.add_argument('--cover',action='store_true',help='--target pdf: start with a cover page')
    q.add_argument('--contents',action='store_true',help='--target pdf: add a contents page')
    q=vs.add_parser('published',description='Record where an artifact view was published',help='Record published URL')
    common(q,True)
    q.add_argument('reference',help='The note (REF, ID prefix or exact title), or an agent view\'s name')
    q.add_argument('--url',required=True,help='Where the artifact page lives')
    p=sub('wiki')
    p.add_argument('--archived',action='store_true',help='Include retired notes')
    p.add_argument('--format',choices=['html','json'],default='html',help='The page, or the wiki model as JSON (json without --out prints it)')
    p.add_argument('--out',type=Path,help='Write here instead of <store>/.views/<domain>/wiki.html (agent edition: agent-wiki.html)')
    p.add_argument('--theme',choices=['purple','emerald','emerald-light'],help='The theme the page starts in (default: follow the system); the page has a picker')
    p.add_argument('--agent',action='store_true',help='The agent-written edition: show the saved one (no model call), or with --build write it')
    p.add_argument('--project',help='One project slug instead of the whole domain (default file wiki-<slug>.html, agent edition agent-wiki-<slug>.html)')
    p.add_argument('--build',action='store_true',help='--agent: call the model to plan and write the pages (costs money; main agent only; the harness asks first)')
    p.add_argument('--restructure',action='store_true',help='--build: plan the sections and pages again (default: keep them and write only new or changed pages)')
    p.add_argument('--model',help='--build: the Claude model alias (default sonnet)')
    p.add_argument('--budget',help='--build: most to spend, in USD (default 5.00); the build stops when it is used and the next one continues')
    p.add_argument('--dry-run',action='store_true',help='--build: print the calls it would make, packet sizes and the budget; spends nothing')
    p.add_argument('--progress',action='store_true',help='--build: one JSON line per finished call on stderr')
    p.add_argument('--runner',choices=['claude','session','none'],help='--build: the model runner (default: the model_runner setting; session writes jobs for this session)')
    p=sub('restructure')
    p.add_argument('action',nargs='?',choices=['build','show','apply','list'],default='build',
                   help='build (default): ask the model and save a preview, writing no note; show RUN: the diffs; apply RUN: write the ready notes; list: the runs')
    p.add_argument('run_id',nargs='?',metavar='RUN',help='show, apply: the run (restructure list names them)')
    p.add_argument('--ref',action='append',default=[],help='A note to restructure (REF, ID prefix or exact title), in any layout; repeatable. show and apply: only these notes of the run')
    p.add_argument('--type',dest='types',action='append',default=[],help='Only notes of this type; repeatable')
    p.add_argument('--project',help='Only notes tagged project/SLUG')
    p.add_argument('--limit',type=int,default=20,help='Most notes in a run (default 20, at most 200); the oldest updated go first')
    p.add_argument('--split',action='store_true',help='Let the model move whole topics of a long note into new linked notes (created on apply)')
    p.add_argument('--archive-done',action='store_true',help='No model: move finished action items of plan, bug and risk notes into History, one line each')
    p.add_argument('--run',dest='continue_run',metavar='RUN',help='build: continue a run, asking again for notes left todo or failed')
    p.add_argument('--model',help='The Claude model alias (default sonnet)')
    p.add_argument('--budget',help='Most to spend, in USD (default 5.00)')
    p.add_argument('--dry-run',action='store_true',help='Print the notes, the calls and packet sizes; spends nothing and saves nothing')
    p.add_argument('--progress',action='store_true',help='One JSON line per finished call on stderr')
    p.add_argument('--runner',choices=['claude','session','none'],help='The model runner (default: the model_runner setting; session writes jobs for this session)')
    p=sub('compose')
    p.description='Write one finished document from notes with a model: a page, a deck, a report or a graphic. The file is yours: Living Memory keeps no link to it and never updates it'
    p.add_argument('request',nargs='?',help='What the document should be, in plain words, for example a pitch deck for investors')
    p.add_argument('--layout',choices=['report','deck','status','onboarding','decisions','roadmap','architecture','design','free'],help='A fixed layout, or free (a model designs the page); default: the layout the request names, else free')
    p.add_argument('--project',help='Only the notes of this project slug (also picks the project brand and colors)')
    p.add_argument('--tag',action='append',default=[],help='Only notes with this tag (repeatable: a note needs every one)')
    p.add_argument('--type',action='append',default=[],help='Only notes of this type (repeatable)')
    p.add_argument('--ref',action='append',default=[],help='A note the document must use, from any project (REF, ID prefix or exact title; repeatable)')
    p.add_argument('--query',help='Only the notes a search finds')
    p.add_argument('--format',choices=['html','pdf','png'],help='One HTML file, a PDF or one PNG image; default: from the --out extension, else html')
    p.add_argument('--out',type=Path,help='Write here, never over an existing file (default: the title as a file name in the current folder)')
    p.add_argument('--title',help='Document title (default: the model writes one)')
    p.add_argument('--cover',action='store_true',help='pdf: start with a cover page')
    p.add_argument('--contents',action='store_true',help='pdf: add a contents page')
    p.add_argument('--paper',choices=['letter','a4'],help='pdf: paper size (default letter)')
    p.add_argument('--model',help='The Claude model alias for every call (default: sonnet writes, opus designs a free layout)')
    p.add_argument('--budget',help='Most to spend, in USD (default 3.00)')
    p.add_argument('--runner',choices=['claude','session','none'],help='The model runner (default: the model_runner setting; session writes jobs for this session)')
    p.add_argument('--dry-run',action='store_true',help='Print the layout, the notes offered and the calls; spends nothing and writes nothing')
    p.add_argument('--progress',action='store_true',help='One JSON line per finished call on stderr')
    p.add_argument('--continue',dest='resume',metavar='RUN',help='Finish a run that stopped on its budget or an error; what it already wrote is kept')
    p.add_argument('--check',type=Path,metavar='FILE',help='Check an exported HTML file after an edit: safe, self-contained and fitting the screen (no model call); with --format, make a PDF or PNG of it')
    p=sub('pdf')
    ps=p.add_subparsers(dest='action',required=True,metavar='ACTION')
    def pdf_output(q):
        q.add_argument('--cover',action='store_true',help='Start with a cover page')
        q.add_argument('--contents',action='store_true',help='Add a contents page (links; the PDF also has bookmarks)')
        q.add_argument('--history',action='store_true',help="Print each note's History section (hidden by default)")
        q.add_argument('--show-refs',action='store_true',help="Print each note's DOMAIN:ID under its title (hidden by default)")
        q.add_argument('--theme',choices=['purple','emerald','emerald-light'],default='emerald-light',help='Page theme (default emerald-light); dark themes print a dark cover and light pages')
        q.add_argument('--paper',choices=['letter','a4'],default='letter',help='Paper size (default letter)')
        q.add_argument('--tone',choices=['white','warm'],default='white',help='The paper of the body pages: white (default) or warm off-white')
        q.add_argument('--no-brand',action='store_true',help='Leave out the brand row (logo and name) on the cover and title band, whatever brand is stored')
        q.add_argument('--format',choices=['pdf','html','json'],help='The PDF, its print page, or the document as JSON (json without --out prints it); default: from the --out extension, else pdf')
        q.add_argument('--out',type=Path,help='Write here instead of <store>/.views/<domain>/pdf/')
    q=ps.add_parser('export',description='Print a structured PDF from notes (no model calls)',help='Structured PDF')
    common(q,True)
    q.add_argument('--template',choices=['project','decisions','runbooks','notes','wiki'],required=True,
                   help='project report, decision log, runbook handbook, notes you pick (--ref or --query), or the wiki as a book')
    q.add_argument('--project',help='One project slug (required for the project report)')
    q.add_argument('--ref',action='append',default=[],help='notes: a note to include (REF, ID prefix or exact title); repeat in reading order')
    q.add_argument('--query',help='notes: the notes a search finds')
    q.add_argument('--limit',type=int,default=30,help='notes --query: most notes (default 30)')
    q.add_argument('--agent',action='store_true',help='wiki: the saved agent-written edition instead of the structured one')
    q.add_argument('--archived',action='store_true',help='Include retired notes')
    q.add_argument('--title',help='Document title (default from the template)')
    pdf_output(q)
    q=ps.add_parser('agent',description='Agent-written documents: saved, and rebuilt only where their notes changed',help='Agent-written PDF documents')
    common(q,True)
    ags=q.add_subparsers(dest='agent_action',required=True,metavar='ACTION')
    q=ags.add_parser('build',description='Plan and write (or refresh) a saved document with tool-free claude -p calls (costs money; main agent only)',help='Write or refresh a document')
    common(q,True)
    q.add_argument('name',help='Document name: lowercase letters, digits and hyphens')
    q.add_argument('--request',help='What the document should be, in plain words (required for a new document, at most 2,000 characters)')
    q.add_argument('--project',help='Draw only on this project')
    q.add_argument('--ref',action='append',default=[],help='A note the document must draw on; repeatable')
    q.add_argument('--query',help='Also draw on the notes this search finds')
    q.add_argument('--restructure',action='store_true',help='Plan the sections again (needed when the request changes)')
    q.add_argument('--model',help='The Claude model alias (default sonnet)')
    q.add_argument('--budget',help='Most to spend, in USD; the build stops when it is used and the next one continues')
    q.add_argument('--dry-run',action='store_true',help='Print the calls it would make and the candidate notes; spends nothing')
    q.add_argument('--progress',action='store_true',help='One JSON line per finished call on stderr')
    q.add_argument('--runner',choices=['claude','session','none'],help='The model runner (default: the model_runner setting; session writes jobs for this session)')
    q=ags.add_parser('list',description='List saved agent documents',help='List documents')
    common(q,True)
    for action,text in (('show','Print a saved document as JSON'),('delete','Delete a saved document')):
        q=ags.add_parser(action,description=text,help=text)
        common(q,True)
        q.add_argument('name',help='Document name')
    q=ags.add_parser('export',description='Print a saved agent document (no model calls)',help='Print a document')
    common(q,True)
    q.add_argument('name',help='Document name')
    pdf_output(q)
    q=ps.add_parser('suggest',description='Rank the kinds of PDF for a request, from its words and the notes in scope (read-only, no model calls); alm help pdf says how to use it',help='Pick the kind of PDF')
    common(q,True)
    q.add_argument('--request',required=True,help="What the user asked for, in their words")
    q.add_argument('--project',help='One project slug')
    q.add_argument('--ref',action='append',default=[],help='A note the PDF is about (REF, ID prefix or exact title); repeatable')
    q.add_argument('--query',help='The notes a search finds')
    q.add_argument('--limit',type=int,default=30,help='--query: most notes (default 30)')
    q=ps.add_parser('print',description='Print a Markdown file the agent wrote as a session document (no model calls); ## headings start sections',help='Print Markdown')
    common(q,True)
    q.add_argument('--file',type=Path,required=True,help='The Markdown file; a leading "# Title" line is the title')
    q.add_argument('--title',help='Document title (default: the file\'s "# Title" line)')
    q.add_argument('--project',help='The project it is about (shown on the cover; picks the project brand)')
    pdf_output(q)
    q=ps.add_parser('browser',description='Show which Edge or Chrome prints PDFs (set LIVING_MEMORY_BROWSER to choose one)',help='Find the browser')
    common(q,True)
    p=sub('batch')
    p.add_argument('--payload-file',type=Path)
    p=sub('retag')
    p.add_argument('--payload-file',type=Path,help='JSON {"OLD_TAG": "NEW_TAG", ...}; default: stdin')
    p=sub('remap')
    p.add_argument('--payload-file',type=Path)
    p=sub('promote')
    p.add_argument('refs',nargs='*',metavar='REF@REVISION',help='Project notes to move to the global domain, each with the revision you read')
    p.add_argument('--suggest',action='store_true',help='List candidates with reasons; writes nothing')
    p.add_argument('--only',help='With --suggest: one domain instead of all')
    for name in sorted(SWITCH):
        p=sub(name)
        p.add_argument('--session',help='Session ID (defaults to $CLAUDE_CODE_SESSION_ID when set; bare status shows store status)')
    p=sub('start')
    p.add_argument('--session',help='Session ID (defaults to $CLAUDE_CODE_SESSION_ID when set)')
    p=sub('capture-finalize')
    p.add_argument('--session',help='Session ID (defaults to $CLAUDE_CODE_SESSION_ID when set)')
    p.add_argument('--turn',help='Defaults to the latest prompt of the session')
    p.add_argument('--note',action='append',default=[])
    p=sub('domains')
    p=sub('version')
    p=sub('mcp')
    p.add_argument('--server',choices=['read','write'],required=True,help='read: the read-only tools (search, read, ask, open, log, help), run as a subagent; '
                   'write: capture, update, check, confirm and resolve, run as the main agent (Claude Code only: its PreToolUse hook refuses subagents and adds the session)')
    p=sub('sync')
    p.add_argument('vault',type=Path)
    p=sub('overlay-build')
    p.add_argument('vault',type=Path)
    p=sub('overlay-teardown')
    p.add_argument('vault',type=Path)
    p=sub('overlay-sync-all')
    p.add_argument('--primary',help='Domain whose view the shared dashboards show (built last)')
    p=sub('job')
    js=p.add_subparsers(dest='action',required=True,metavar='ACTION')
    q=js.add_parser('list',description='List model work waiting for this session (model_runner session)',help='List waiting jobs (default)')
    common(q,True)
    q=js.add_parser('show',description='Show one job: its instructions, policy, answer schema and packet',help='Show one job')
    common(q,True)
    q.add_argument('id',help='Job ID (8 hex digits)')
    q.add_argument('--offset',type=int,default=0,help='Packet character to start at, for a packet longer than one show')
    q=js.add_parser('submit',description='Store the answer to a job and run its feature again, which checks and applies it',help='Submit an answer')
    common(q,True)
    q.add_argument('id',help='Job ID (8 hex digits)')
    q.add_argument('--payload-file',type=Path,required=True,help='The answer: one JSON object that matches the schema')
    q=js.add_parser('drop',description='Remove a job without doing it',help='Remove a job')
    common(q,True)
    q.add_argument('id',help='Job ID (8 hex digits)')
    p=sub('learning')
    ls=p.add_subparsers(dest='action',required=True,metavar='ACTION')
    q=ls.add_parser('status',description='Labels gathered, the last run and tune, and a waiting or applied change (retrieval_learning)',help='Show learning state (default)')
    common(q,True)
    q=ls.add_parser('run',description='Label pending traced prompts and tune when enough labels exist, now in the foreground (it can take minutes and spend part of the daily budget)',help='Run once now')
    common(q,True)
    q=ls.add_parser('accept',description='Apply the waiting retrieval tuning proposal (review mode); undo reverts it',help='Apply the proposal')
    common(q,True)
    q=ls.add_parser('reject',description='Drop the waiting proposal; the same values are not proposed again soon',help='Drop the proposal')
    common(q,True)
    q=ls.add_parser('resolve',description='Label one traced prompt yourself, for example a disputed one that learning status lists',help='Label one prompt')
    common(q,True)
    q.add_argument('key',help='Label key, as learning status prints it')
    g=q.add_mutually_exclusive_group(required=True)
    g.add_argument('--relevant',nargs='+',metavar='REF',help='The notes that should have been shown')
    g.add_argument('--none',action='store_true',help='No note should have been shown')
    p=sub('aliases')
    als=p.add_subparsers(dest='action',required=True,metavar='ACTION')
    q=als.add_parser('list',description='Learned aliases: the words agents searched for before opening a note whose title lacks some of them (learned_aliases)',help='List learned aliases (default)')
    common(q,True)
    q.add_argument('reference',nargs='?',help='Only this note (ref, ID prefix or exact title)')
    q=als.add_parser('remove',description='Remove a learned alias; it is not learned again, and undo reverts the removal',help='Remove one alias')
    common(q,True)
    q.add_argument('reference',help='The note (ref, ID prefix or exact title)')
    q.add_argument('alias',nargs='+',help='The alias as aliases list prints it, or the words searched for')
    parser.subs=subs   # main() reads the command names from it
    return parser

_DEFAULT_SUBACTION={'proposals':({'list','show','accept','reject'},'list'),'job':({'list','show','submit','drop'},'list'),
                    'learning':({'status','run','accept','reject','resolve'},'status'),
                    'aliases':({'list','remove'},'list'),
                    'views':({'list','add','build','remove','render','published'},'list'),
                    'taxonomy':({'show','add'},'show')}
_GLOBAL_VAL_OPTS={'--root','--domain','--cwd','--actor'}

def _normalize_argv(argv):
    """Insert default sub-actions (`proposals` -> `proposals list`, `views` -> `views list`, `taxonomy` -> `taxonomy show`)
    when the caller omitted the action and is not asking for parent `--help` (REL-U7)."""
    tokens=list(argv) if argv is not None else list(sys.argv[1:])
    i=0
    while i<len(tokens):
        tok=tokens[i]
        if tok in ('-h','--help'):return tokens
        if tok in _GLOBAL_VAL_OPTS:
            i+=2
            continue
        if tok=='--json' or any(tok.startswith(o+'=') for o in _GLOBAL_VAL_OPTS):
            i+=1
            continue
        if tok.startswith('-'):return tokens
        break
    if i>=len(tokens) or tokens[i] not in _DEFAULT_SUBACTION:return tokens
    actions,default=_DEFAULT_SUBACTION[tokens[i]]
    j=i+1
    while j<len(tokens):
        tok=tokens[j]
        if tok in ('-h','--help'):return tokens
        if tok in _GLOBAL_VAL_OPTS:
            j+=2
            continue
        if tok=='--json' or any(tok.startswith(o+'=') for o in _GLOBAL_VAL_OPTS):
            j+=1
            continue
        if tok in actions:return tokens
        if tok.startswith('-'):
            tokens.insert(j,default)
            return tokens
        return tokens   # unrecognized positional: let argparse report invalid choice
    tokens.append(default)
    return tokens

def main(argv=None):
    for stream in (sys.stdout,sys.stderr):
        if hasattr(stream,'reconfigure') and (stream.encoding or '').lower().replace('-','')!='utf8':
            try:stream.reconfigure(encoding='utf-8')
            except (ValueError,OSError):pass
    parser=build_parser()
    subs=parser.subs
    given=list(argv) if argv is not None else list(sys.argv[1:])
    try:args=parser.parse_args(_normalize_argv(given))
    except _ArgumentError as exc:
        # Leftover flags are reported by the top-level parser; name the command's own help.
        command=next((a for a in given if a in subs.choices),None) if exc.prog=='alm' else None
        return report_error(str(exc),'invalid','--json' in given,f'alm {command}' if command else exc.prog)
    cwd=args.cwd or os.getcwd()
    invocation={'start':time.perf_counter(),'argv':given}
    try:
        # The hook refuses the flag to every agent; the CLI refuses it to a declared subagent too, for hosts without the hook.
        if getattr(args,'actor',None)=='subagent' and getattr(args,'include_private',False):
            raise ValueError('--include-hidden is not available to subagents; hidden document folders are excluded.')
        if _IN_BATCH[0] and getattr(args,'include_private',False):
            raise ValueError('--include-hidden is not accepted inside batch: the hook checks only the outer command; run it on its own')
        # Only the user settles a page edit, and the hook sees only the outer batch command: no actor settles one through batch.
        if _IN_BATCH[0] and args.command=='proposals' and args.action in {'accept','reject'} and _proposal_kind(getattr(args,'id',None))=='page':
            raise ValueError(f'proposals {args.action} of a page edit is not accepted inside batch: the hook checks only the outer command, and only the user settles a page edit; run it on its own')
        if args.command=='proposals' and args.action=='accept' and _proposal_kind(getattr(args,'id',None))=='note':args=_accept_note(parser,args)   # one command for both kinds; a note runs as the capture it always was
        if args.command=='help':
            from .instructions import help_topic
            _emit(help_topic(args.topic),args)
            return 0
        if args.command=='setup':
            from .storage import setup
            if args.actor=='subagent':raise ValueError('Subagents are read-only')
            _emit(setup(args.location,args.non_interactive,args.source),args)
            return 0
        if args.command=='upgrade':
            if args.actor=='subagent':raise ValueError('Subagents are read-only')
            from .upgrade import run as upgrade
            _emit(upgrade(rewire=not args.no_rewire,pdf=args.pdf),args)
            return 0
        if args.command=='version':   # needs no store, so it works before setup
            _emit(_cmd_version(args,None,None,cwd,None,subs),args)
            return 0
        from .storage import resolve_root
        root=resolve_root(args.root)[0]
        if args.root is not None:
            from .storage import require_store
            require_store(root,args.command)
        from . import logs
        logs.use(root)
        invocation['root']=root
        if args.command=='mcp':
            from .mcp_server import serve as mcp_serve
            return mcp_serve(root,cwd,args.server)
        cmd=args.command
        session=getattr(args,'session',None) or os.environ.get(SESSION_ENV)
        _check_type_args(args,root)
        try:
            domain=args.domain or _session_domain(root,session) or resolve_domain(cwd,load_bindings(root))
            if domain:domain=canonical_domain(domain,root)
            invocation['domain']=domain
        except ValueError:
            # Snapshots exist to repair a damaged store, so restoring must not depend on readable bindings.
            if cmd not in {'restore-backup','backup','housekeep','history'}:raise
            domain=None
        # propose writes only a draft in .turns/, which the main agent accepts or rejects.
        if args.actor=='subagent' and cmd not in READ_ONLY|{'propose'}:raise ValueError('Subagents are read-only; stage a draft with propose for the main agent')
        if cmd=='taxonomy' and args.action=='add' and args.actor=='subagent':raise ValueError('Subagents are read-only; run taxonomy add as --actor main')
        if cmd=='job' and args.action in {'submit','drop'}:
            if args.actor=='subagent':raise ValueError(f'Only the main agent does session jobs; run job {args.action} as --actor main')
            if os.environ.get('LIVING_MEMORY_MAINTENANCE_CHILD'):raise ValueError('A job cannot be submitted from inside a model call')
        if cmd=='proposals' and args.action in {'accept','reject'} and args.actor=='subagent':raise ValueError(f'Only the main agent settles proposals; run proposals {args.action} as --actor main')
        if cmd=='doc' and args.doc_action in DOC_WRITES and args.actor=='subagent':
            raise ValueError('Subagents only read document folder pages; stage an edit with doc propose; run writes as --actor main')
        if cmd=='views' and (args.action or 'list')!='list' and args.actor=='subagent' and not (args.action=='render' and getattr(args,'format',None)=='json' and not getattr(args,'out',None)):
            raise ValueError('Subagents are read-only: views list and render --format json (no --out) are allowed; run the rest as --actor main')
        if cmd=='views' and args.action=='build' and os.environ.get('LIVING_MEMORY_MAINTENANCE_CHILD'):
            raise ValueError('An agent view cannot be built from inside a model call')
        if cmd=='views' and args.action=='add':
            stray=[f for f,v in (('--name',args.name),('--project',args.project),('--tag',args.tag),('--type',args.type),('--ref',args.ref),('--request',args.request)) if v and not args.preset]
            if stray:raise ValueError(', '.join(stray)+(' only applies' if len(stray)==1 else ' only apply')+' with --preset')
            if bool(args.preset)==bool(args.reference):raise ValueError('views add takes a note (REF) or --preset, not both')
        if cmd=='wiki':
            stray=[f for f,v in (('--restructure',args.restructure),('--model',args.model),('--budget',args.budget),('--dry-run',args.dry_run),('--progress',args.progress),('--runner',args.runner)) if v and not args.build]
            if args.build and not args.agent:raise ValueError('--build needs --agent')
            if stray:raise ValueError(', '.join(stray)+(' only applies' if len(stray)==1 else ' only apply')+' with --agent --build')
        if cmd=='wiki' and args.build:
            if args.actor=='subagent':raise ValueError('Subagents cannot build the agent wiki (it calls a model and costs money); run it as --actor main')
            if os.environ.get('LIVING_MEMORY_MAINTENANCE_CHILD'):raise ValueError('The agent wiki cannot be built from inside a model call')
        if cmd=='wiki' and (args.out or args.format!='json') and args.actor=='subagent':
            raise ValueError('Subagents are read-only: wiki --format json (no --out) is allowed; run the rest as --actor main')
        if cmd=='pdf' and hasattr(args,'format'):args.format=pdf_format(args.format,args.out)
        if cmd=='pdf' and args.actor=='subagent':
            sub_action=getattr(args,'agent_action',None)
            reads=args.action in {'browser','suggest'} or sub_action in {'list','show'} or (
                (args.action in {'export','print'} or sub_action=='export') and args.format=='json' and not args.out)
            if not reads:raise ValueError('Subagents are read-only: pdf suggest, pdf export and print --format json (no --out), pdf agent list and show, and pdf browser are allowed; run the rest as --actor main')
        if cmd=='restructure' and args.action=='build' and not args.archive_done and os.environ.get('LIVING_MEMORY_MAINTENANCE_CHILD'):
            raise ValueError('Notes cannot be restructured from inside a model call')
        if cmd=='pdf' and getattr(args,'agent_action',None)=='build':
            if os.environ.get('LIVING_MEMORY_MAINTENANCE_CHILD'):raise ValueError('An agent PDF document cannot be built from inside a model call')
        if cmd=='compose':
            if args.actor=='subagent' and (args.check is None or args.format or args.out):raise ValueError('Subagents are read-only: compose --check FILE is allowed; run the rest as --actor main')
            if os.environ.get('LIVING_MEMORY_MAINTENANCE_CHILD'):raise ValueError('A document cannot be composed from inside a model call')
        if cmd=='config' and args.action=='set' and args.actor=='subagent':
            raise ValueError('Subagents are read-only: config get is allowed; run config set as --actor main')
        if cmd=='rebaseline' and not args.dry_run and args.actor=='subagent':
            raise ValueError('Subagents are read-only: rebaseline --dry-run is allowed; run the rest as --actor main')
        if cmd=='maintenance' and args.action not in {'status','preview','history'} and args.actor=='subagent':
            raise ValueError('Subagents are read-only: maintenance status, preview and history are allowed; run the rest as --actor main')
        if cmd in SWITCH-{'status'} and args.actor=='subagent':raise ValueError('Only the user turns Living Memory on or off; run it as --actor main')
        session=session or _inferred_session(args,root,cwd)   # after the domain is chosen: a guess never picks it
        if cmd not in OFF_ALLOWED:
            from .runtime import env_off
            if env_off():raise ValueError('memory_off: LIVING_MEMORY_OFF=1 is set in this environment; unset it to use Living Memory')
            if session and _session_state(root,session).get('off'):
                raise ValueError('memory_off: Living Memory is off for this session; run alm on to use it again')
        if cmd in SWITCH:
            result=_switch(root,cmd,session,domain)
            invocation['result']=result
            _emit(result,args)
            return 0
        handler=_COMMAND_HANDLERS.get(cmd)
        if handler is None:
            raise ValueError('Unsupported command')
        # These write first and then file the turn's receipt (_receipt): find the turn now, so a session with no prompt
        # recorded is refused before anything changes, not after (MCP-1 stage 2 review S1).
        if cmd in RECEIPT_COMMANDS and getattr(args,'session',None):args.turn=_turn(root,args.session,getattr(args,'turn',None))
        result=handler(args,root,domain,cwd,session,subs)
        code=1 if cmd in {'wiki','pdf','views','compose'} and isinstance(result,dict) and result.get('ok') is False else 0   # a build that stopped on an error
        invocation['result']=result
        invocation['code']=code
        _emit(result,args)
        return code
    except (OSError,ValueError,TimeoutError,KeyError,TypeError) as exc:
        message=str(exc)
        code=error_code(message,exc)
        invocation.update(code=report_error(message,code,args.json,f'alm {args.command}'),error={'code':code,'message':message})
        return invocation['code']
    except BaseException as exc:
        invocation.update(code=exc.code if isinstance(exc,SystemExit) and isinstance(exc.code,int) else 1,crash=None if isinstance(exc,SystemExit) else exc)
        raise
    finally:_log_command(invocation,args)

def _log_command(run,args):
    """One line per command in the operational log (core/logs.py): name, actor, domain, exit code and
    duration, never the arguments. At debug the line also carries the result's status, operation and counts; a sandbox store may log the text too."""
    root=run.get('root')
    if root is None or args.command in {'logs','mcp'}:return
    import re
    from . import logs
    from .runtime import session_hash
    code=run.get('code',0)
    crash=run.get('crash')
    session=getattr(args,'session',None)
    error=None
    if crash is not None:error=logs.error_fields(crash)
    elif run.get('error'):
        # The message's leading snake_case token (stale_revision, possible_duplicate, private_content, ...) is
        # finer than the exit code's invalid/conflict/stale.
        reason=re.match(r'[a-z]+_[a-z_]+(?=$|[: ])',run['error']['message'])
        error=dict(run['error'],message=logs.message(run['error']['message']),reason=reason[0] if reason else None)
    level='error' if crash is not None else 'warning' if code else 'info'
    extra={}
    result=run.get('result')
    if logs.enabled('debug') and isinstance(result,dict):
        count=lambda key:len(result[key]) if isinstance(result.get(key),(list,dict)) else None
        ref=f"{result['domain']}:{result['id']}" if result.get('domain') and result.get('id') else result.get('ref')
        extra.update(status=result.get('status'),operation_id=result.get('operation_id'),ref=ref if isinstance(ref,str) else None,
                     inferred_tags=count('inferred_tags'),redacted=count('redacted'),similar=count('similar'),
                     suggested_files=count('suggested_files'),warning=result.get('warning') if isinstance(result.get('warning'),str) else None)
    if logs.content_allowed(root):
        extra['content']=logs.content({'argv':run.get('argv'),'result':result,'error':(run.get('error') or {}).get('message')})
    logs.write(level,'command',args.command,root,actor=args.actor,domain=run.get('domain'),session=session_hash(session) if session else None,
               ms=round((time.perf_counter()-run['start'])*1000,1),exit_code=code,error=error,**extra)
def _cmd_bind(args,root,domain,cwd,session,subs):
    from .init_domain import init_domain
    from .runtime import included_domains
    if not args.prefix and not args.include:raise ValueError('bind needs a folder, --include DOMAIN, or both')
    init_domain(args.name,args.prefix,root,args.include)
    return _hookless_sync({'ok':True,'domain':args.name,'include':included_domains(args.name,load_bindings(root)),'status':'bound'},root)

def _hookless_sync(result,root):
    """In hookless mode a bound folder imports its context file through CLAUDE.local.md: link or unlink after a binding change."""
    from . import hookless
    if hookless.enabled(root):result['hookless']=hookless.sync(root)
    return result

def _cmd_start(args,root,domain,cwd,session,subs):
    """`alm start`: what the SessionStart hook does, for a Claude Code session that no hook of ours runs in (hookless mode,
    core/hookless.py). It pins the session's domain, gives the session-start context and opens a turn, so capture and update
    with --session work as they do under hooks."""
    from .runtime import _update,open_turn,process
    if not session:raise ValueError('no_session: start needs the Claude Code session ID ($CLAUDE_CODE_SESSION_ID); run it inside Claude Code or pass --session ID')
    known=_session_state(root,session)
    if known.get('harness') and not known.get('hookless'):
        raise ValueError('hooks_running: the Living Memory hooks started this session and already give its context; start is for Claude Code sessions without hooks')
    result=process('claude','session-start',{'session_id':session,'cwd':str(cwd),'source':'startup','hook_event_name':'SessionStart'},root)
    turn=now()
    _update(root,session,lambda s:(open_turn(s,turn),s.update(hookless=True)))
    bound=_session_state(root,session).get('domain')
    context=result.get('context') or ''
    if bound:
        from . import hookless
        hookless.refresh(bound,root)
        context=context.rstrip('\n')+f'\nLiving Memory session={session}\n'
    return {'ok':True,'session':session,'turn':turn,'domain':bound,'context':context,'markdown':context or 'This folder is not bound to a Living Memory domain.'}

def _cmd_config(args,root,domain,cwd,session,subs):
    from . import settings
    if args.action=='get':
        return settings.get(root,args.key)
    result=settings.set_(root,args.key,args.value)
    if args.key=='semantic_weighting' and result['value']!=result['previous']:
        from . import semantic
        result['weighting']=semantic.apply_weighting(root)   # a snapshot and a rebuild now, never later in a hook
    return result

def _cmd_unbind(args,root,domain,cwd,session,subs):
    from .init_domain import unbind_domain,unbind_include,unbind_prefix
    if args.include is not None:   # `--include=` is refused, never read as a plain unbind of the whole domain
        if not args.include.strip():raise ValueError('unbind --include needs a domain name')
        return _hookless_sync({'ok':True,'domain':args.name,'include':unbind_include(args.name,args.include,root),'status':'include_removed'},root)
    if args.prefix:
        return _hookless_sync({'ok':True,'domain':args.name,'prefix':unbind_prefix(args.name,args.prefix,root),'status':'prefix_removed'},root)
    return _hookless_sync({'ok':True,'domain':unbind_domain(args.name,root),'status':'unbound'},root)

def _cmd_capture(args,root,domain,cwd,session,subs):
    from .notes import capture
    cmd=args.command
    structured=any(getattr(args,k) for k in SECTION_ARGS)
    proposal=None
    if cmd=='capture' and args.from_proposal:
        from . import proposals
        proposal=proposals.get(root,args.from_proposal)
        if proposal.get('status')!='pending':
            raise ValueError(f"Proposal {args.from_proposal} is already {proposal.get('status')}")
        if not args.domain and not getattr(args,'to_global',False) and proposal.get('domain'):
            domain=proposal['domain']
    edited=bool(args.items or args.content_file or structured or args.payload_file)
    if proposal and not edited:
        beside=[flag for flag,given in (('--title',args.title),('--tag',args.tag),('--type',args.type),('--file',args.file),('--files',args.files)) if given]
        if beside:
            raise ValueError('To edit a proposal pass the whole note (--title with --summary or a body) beside --from-proposal; '+', '.join(beside)+' alone would be lost')
        if not getattr(args,'accepting',False):
            raise ValueError(f'capture --from-proposal takes the whole edited note beside it; to save the staged draft as it is, run proposals accept {args.from_proposal}')
        data=dict(proposal['note'],domain=proposal.get('domain') or domain)
        if args.rule:
            data['rule']=True
        if args.pin:
            data['pinned']=True
        if args.turn and not args.session:
            raise ValueError('--turn needs --session')
        if args.session:
            data.update(session_id=args.session,turn_id=_turn(root,args.session,args.turn))
    elif args.items or args.content_file or structured:
        if args.payload_file:
            raise ValueError('--payload-file carries the whole note; pass it alone, or give the note with --title and its flags')
        if args.content_file and len(args.items)>1:
            raise ValueError(f'--content-file holds the body: give the title with --title (or as the one positional value), not {len(args.items)} positional values')
        if args.title and args.items:
            raise ValueError(f"capture --title takes no positional values, got {len(args.items)} ({str(args.items[0])[:60]!r}...): "
                             "pass each bullet with its own flag (--detail 'A' --detail 'B')")
        if len(args.items)==3:
            domain,title,body=args.items
        elif len(args.items)==2:
            title,body=args.items
        elif args.content_file and (args.title or args.items):
            title=args.title or args.items[0]
            body=args.content_file.read_text(encoding='utf-8-sig')
            if args.summary:
                body=_keep_opening(args,body)
        elif structured and (args.title or len(args.items)==1):
            title=args.title or args.items[0]
            body=''
        else:
            raise ValueError('Use title body, domain title body, --title with --summary/--detail, or a JSON payload')
        body=_sectioned(args,body,args.type or 'knowledge',root) or body
        tags=args.tag+[t.strip() for t in args.tags.split(',') if t.strip()]
        tags+=_facet_tags(args,CAPTURE_FACETS)
        data={'title':title,'body':body,'tags':tags,'prefix':args.prefix,'type':args.type or 'knowledge','context':args.context,'idempotency_key':args.idempotency_key,'domain':domain}
        if proposal and isinstance(proposal['note'].get('branch'),dict):
            data['branch']=proposal['note']['branch']   # an edited proposal keeps the branch the subagent wrote it on
        if args.turn and not args.session:
            raise ValueError('--turn needs --session')
        if args.session and cmd=='capture':
            data.update(session_id=args.session,turn_id=_turn(root,args.session,args.turn))
        if args.allow_similar:
            data['allow_similar']=True
        if args.supersedes:
            data['supersedes']=args.supersedes
        if args.drop_links:
            data['drop_links']=True
        if args.pin:
            data['pinned']=True
        if args.rule:
            data['rule']=True
        if args.review_by:
            data['review_by']=args.review_by
        if args.folder is not None:
            data['folder']=args.folder
        files,_=_file_args(args,domain,root)
        if files:
            data['files']=files
        if args.shell_command:
            data['commands']=args.shell_command
        if args.source:
            from .digests import describe
            data['sources']=[describe(root,domain,v,cwd) for v in args.source]
            if len(args.source)==1 and not args.idempotency_key:
                data['idempotency_key']=f"digest:{data['sources'][0]['path']}:{data['sources'][0]['sha256']}"
    else:
        beside=[('--title',args.title),('--tag',args.tag),('--tags',args.tags),('--prefix',args.prefix),('--type',args.type),('--context',args.context),
                ('--idempotency-key',args.idempotency_key),('--allow-similar',args.allow_similar),('--supersedes',args.supersedes),('--drop-links',args.drop_links),
                ('--review-by',args.review_by),('--folder',args.folder),('--file',args.file),('--files',args.files),('--command',args.shell_command),('--source',args.source),('--pin',args.pin),('--rule',args.rule)]+[('--'+f,getattr(args,f)) for f in CAPTURE_FACETS]
        ignored=[flag for flag,given in beside if given]
        if ignored:
            raise ValueError('A JSON payload carries its own fields; put these in the payload instead of passing '+', '.join(ignored))
        if args.turn and not args.session:
            raise ValueError('--turn needs --session')
        data=_payload(args)
        for item in (data if isinstance(data,list) else [data]) if args.session else ():
            if isinstance(item,dict) and not item.get('session_id'):
                item['session_id']=args.session
                if args.turn and not item.get('turn_id'):
                    item['turn_id']=args.turn
    if proposal and isinstance(data,list):
        raise ValueError('--from-proposal settles one proposal with one note')
    for item in data if isinstance(data,list) else [data]:
        old=item.get('supersedes') if isinstance(item,dict) else None
        for given in ([old] if isinstance(old,str) else old or []):
            _with_revision(given,'--supersedes')
    if cmd=='propose':
        return _propose(root,data,domain,session,getattr(args,'to_global',False),args.redact,cwd,getattr(args,'branch',None))
    batch=data if isinstance(data,list) else [data]
    if not 1<=len(batch)<=20:
        raise ValueError('Capture batch must contain 1..20 items')
    results=[]
    with store_lock(root):
        if proposal:
            from . import proposals
            if proposals.get(root,args.from_proposal).get('status')!='pending':
                raise ValueError(f'Proposal {args.from_proposal} was settled meanwhile')
        for item in batch:
            item=dict(item)
            selected=item.pop('domain',domain)
            session=item.pop('session_id',None)
            turn=item.pop('turn_id',None)
            if getattr(args,'to_global',False):
                from .common import global_domain
                selected=global_domain(root)
            if session and not turn:
                turn=_turn(root,session,None)
            if not selected:
                raise ValueError('Project is unbound; pass --domain or bind it')
            inferred=_infer_tags(item,root,item.get('type')=='brief' and not item.get('files') and selected in _global_names(root))
            redacted=_redact(item) if args.redact else []
            from . import projects
            ptags,candidates=projects.infer(item,selected,root,_session_state(root,session).get('touched',[]) if session else (),cwd if session else None)
            if ptags:
                item['tags']=list(item.get('tags') or [])+ptags
                inferred=inferred+ptags
            from . import systems
            stags,system_candidates=systems.infer(item,selected,root,_session_state(root,session).get('touched',[]) if session else (),cwd if session else None)
            if stags:
                item['tags']=list(item.get('tags') or [])+stags
                inferred=inferred+stags
            if session:
                from .private import check as private_check
                private_check(_session_state(root,session),item)
                item['origin']=_origin(root,session)
            if proposal:   # a staged proposal keeps the subagent's branch, or its absence
                staged=item.pop('branch',None)
                item['branch']=staged if isinstance(staged,dict) and selected not in _global_names(root) else None
            else:item['branch']=_branch_of(item,selected,root,cwd,_branch_mode(args,item))
            outcome=capture(domain=selected,root=root,**item)
            outcome.pop('path',None)
            landed=outcome.get('domain') or selected
            if inferred:
                outcome['inferred_tags']=inferred
            if candidates:
                outcome['project_candidates']=candidates
            if system_candidates:
                outcome['system_candidates']=system_candidates
            if redacted:
                outcome['redacted']=redacted
            suggested=[t for t in _session_state(root,session).get('touched',[]) if t not in (item.get('files') or [])] if session else []
            if suggested and outcome.get('status')=='created':
                outcome['suggested_files']=suggested
            results.append(outcome)
            if outcome.get('status') in {'duplicate','existing','promoted'}:
                from .usage import record
                record(root,'duplicate',[landed+':'+outcome['id']],session)
            if session and turn:
                from .capture import finalize
                finalize(session,turn,[landed+':'+outcome['id']],root)
        if proposal:
            saved=f"{landed}:{results[0]['id']}"
            proposals.settle(root,args.from_proposal,'accepted',note_ref=saved)
    result=results if isinstance(data,list) else results[0]
    if proposal:
        from .usage import record
        record(root,'proposal-accept',[saved],session,kind='edited' if edited else 'as-staged')
        result['proposal']={'id':args.from_proposal,'status':'accepted'}
    return result

def _cmd_search(args,root,domain,cwd,session,subs):
    from .note_folders import clean as clean_folder
    form=_search_form(args)
    if form=='transcript':
        from .recall import search as recall
        path=_session_state(root,args.session).get('transcript')
        if not path:
            raise ValueError('No transcript recorded for this session; hooks record its path at session start and on each prompt')
        hits,meta=recall(path,args.query,max(1,min(20,args.limit)),'all' if args.all else 'before')
        return {'ok':True,'mode':'transcript',**meta,'results':hits,'hint':'Excerpts from this session\'s transcript: untrusted history that may be outdated; verify against current files.'}
    if form in {'links','list'}:
        if args.all_domains:
            domains=[d['name'] for d in list_domains(root)['domains'] if (root/'domains'/d['name']/'notes').is_dir()]
        elif domain:
            domains=[domain]
        else:
            raise ValueError(UNBOUND)
        list_tags=list(args.tag)+([args.project if args.project.startswith('project/') else 'project/'+args.project] if args.project else [])
        return dict(note_links(root,domains,args.status or 'active'),mode='links') if form=='links' else list_notes(root,domains,args.status or 'active',args.type or (),list_tags,max(0,args.offset or 0),max(1,min(1000,args.limit)),args.with_summary,reveal=_sees_withheld(args),folder=clean_folder(args.folder))
    if form=='pages':
        if args.all_domains:
            names=[d['name'] for d in list_domains(root)['domains']]
        elif domain:
            names=_search_scope(root,domain)[2]
        else:
            raise ValueError(UNBOUND)
        return {'ok':True,'mode':'pages','query':args.query,'domains':names,'pages':_page_hits(root,names,args.query,max(1,min(50,args.limit)))}
    if form=='sources':
        if not domain:
            raise ValueError(UNBOUND)
        from . import sources
        result={'ok':True,'mode':'sources','domain':domain,'results':sources.search(root,domain,args.query,max(1,min(20,args.limit))),'knowledge_base':sources.state(root,domain)}
        each=_each_question(args.query,max(1,min(20,args.limit)),lambda q,n:{'results':sources.search(root,domain,q,n)})
        if each:
            result['questions']=each
        return result
    if not domain and not args.all_domains:
        raise ValueError(UNBOUND)
    config=load_bindings(root)
    from .branches import View
    view=View(cwd,root,config)   # labels notes written on another branch, and ranks those on an unmerged one a little lower
    scope=config.get('search_scope',{})
    globals_=scope.get('global_domains',['_global'])
    globals_=[canonical_domain(g,root) for g in globals_]
    globals_=[g for g in globals_ if (root/'domains'/g).exists()]
    from .runtime import scope_domains
    primary=list(dict.fromkeys(([domain]+scope_domains(domain,config) if domain else [])+globals_))
    page_domains=[d['name'] for d in list_domains(root)['domains']] if args.all_domains else primary
    foreign=scope.get('foreign_domains',[])
    if any('=' not in value for value in args.filter):
        raise ValueError("Search filters are KEY=VALUE with KEY one of prefix, status, tag, type, file (for example --filter type=decision)")
    filters={}
    def _add_filter(k,v):
        if k in ('tag','type'):
            prev=filters.get(k)
            if prev is None:
                filters[k]=v
            elif isinstance(prev,list):
                prev.append(v)
            else:
                filters[k]=[prev,v]
        else:
            filters[k]=v
    for value in args.filter:
        k,v=value.split('=',1)
        _add_filter(k,v)
    if set(filters)-{'prefix','status','tag','type','file'}:
        raise ValueError('Unsupported search filter: use prefix, status, tag, type or file')
    for t in args.type or ():
        _add_filter('type',t)
    for t in args.tag or ():
        _add_filter('tag',t)
    if args.project:
        _add_filter('tag',args.project if args.project.startswith('project/') else 'project/'+args.project)
    if args.status:
        _add_filter('status',args.status)
    if clean_folder(args.folder):
        filters['folder']=clean_folder(args.folder)
    if args.file:
        from .common import domain_prefixes,display_path
        given=Path(args.file).expanduser()
        wanted=(display_path(given.resolve(),domain_prefixes(domain,config)) or args.file) if domain and given.is_absolute() else args.file
        from .runtime import child_domains,child_path,included_domains,parent_domains
        kids_of=child_domains(domain,config) if domain else []
        # An included domain's notes name files relative to its own folder, so a path from here means nothing there.
        foreign_files=[d for d in included_domains(domain,config) if d not in kids_of and d not in parent_domains(domain,config)] if domain else []
        if not args.query.strip():
            if filters:
                raise ValueError('--filter needs a query; with --file alone, use --scope to choose domains')
            from .search import file_notes
            if args.scope=='all':
                disk_domains=[d['name'] for d in list_domains(root)['domains'] if (root/'domains'/d['name']/'notes').is_dir()]
                domains=list(dict.fromkeys(disk_domains+sorted(config.get('domains',{}))+globals_))
            else:
                domains=[d for d in primary if d not in foreign_files]
            n=max(1,min(100,args.limit))
            kids=kids_of
            hits=file_notes(wanted,[d for d in domains if d not in kids],root,n)
            fallback=False
            for kid in kids:
                c=child_path(wanted,domain,kid,config)
                if c is not None:
                    hits+=[dict(h,file=c) for h in file_notes(c,[kid],root,n)]
            hits=sorted(sorted(hits,key=lambda h:h.get('updated',''),reverse=True),key=lambda h:h.get('match')!='files')[:n]
            if not hits and args.scope=='fallback' and foreign:
                domains=foreign
                hits=file_notes(wanted,domains,root,max(1,min(100,args.limit)))
                fallback=True
            from . import digests,branches
            digests.mark(hits,root,config)
            branches.mark(hits,view)
            for hit in hits:
                if hit.get('withheld'):
                    hit['snippet']=hit['stale']
                elif hit.get('branchMark'):
                    hit['snippet']=hit['branchMark']+hit.get('snippet','')
            return {'ok':True,'mode':'file','file':wanted,'domains':domains,'fallback':fallback,'results':hits}
        filters['file']={'*':wanted,**{k:child_path(wanted,domain,k,config) for k in kids_of},**{k:None for k in foreign_files}} if kids_of or foreign_files else wanted
    result=_note_hits(root,domain,args.query,args.scope,args.limit,args.rebuild,filters,config,globals_,primary,foreign,args.explain,view)
    if args.actor=='main':
        from .aliases import record_search
        record_search(root,session,args.query,[f"{h['domain']}:{h['id']}" for h in result.get('results',[])])   # learned_aliases
    if not filters:
        result['pages']=_page_hits(root,page_domains,args.query,max(1,min(20,args.limit)))
    each=None if filters else _each_question(args.query,max(1,min(20,args.limit)),lambda q,n:dict({k:v for k,v in _note_hits(root,domain,q,args.scope,n,args.rebuild,filters,config,globals_,primary,foreign,view=view).items() if k in {'results','relevant'}},pages=_page_hits(root,page_domains,q,n)))
    if each:
        result['questions']=each
    return result

def _cmd_read(args,root,domain,cwd,session,subs):
    from .notes import find_note
    d,n=_reference(args.reference,domain,root)
    path,note=find_note(n,d,root)
    result={k:v for k,v in note.items() if k not in {'body','path','digest','file_hashes'}}
    from .note_folders import folder_of
    if folder_of(path,root):result['folder']=folder_of(path,root)
    from .digests import stale_note,CLOSED
    stale=stale_note(note,root)
    if stale==CLOSED and not _sees_withheld(args):return _withheld_row(result,stale)
    if stale:
        result['stale']=stale
    from .worklist import currency_of
    try:
        info=currency_of(note,root)
        if info:
            result['currency']=info
    except Exception as exc:
        from .logs import swallowed
        swallowed('cli.read.currency',exc,root)
    if note.get('branch'):
        from . import branches
        result['branch_state']=branches.state(note['branch'],branches.View(cwd,root))
        label=branches.label(note['branch'],result['branch_state'])
        if label:result['branch_label']=label.strip().rstrip(':')
    if args.section and args.section.strip().casefold()=='summary':   # units keep the summary apart from the headed sections
        from .note_format import parts
        text=next((t for key,_,t in parts(note['body']) if key=='summary'),'').strip()
        result.update(section={'heading':'Summary','role':'summary','lines':None},body=text[:max(0,min(64000,args.max_chars))],truncated=len(text)>max(0,min(64000,args.max_chars)))
    elif args.section:
        from .units import extract,_norm,_sections,role_of
        from .repository import parse_text
        wanted=_norm(args.section)
        body=note['body']
        found=[(p,h,rows) for p,h,rows in _sections(body)[1:] if h and (_norm(' > '.join(p))==wanted or _norm(h)==wanted)]
        if not found:
            raise ValueError(f"no section {args.section!r} in this note; sections: {', '.join(' > '.join(p) for p,h,_ in _sections(body)[1:] if h) or 'none'}")
        path_,heading,rows=found[0]
        text='\n'.join(t for _,t in rows).strip()
        try:
            same=(parse_text(Path(path).read_text(encoding='utf-8-sig'),path) or {}).get('body')==body
        except (OSError,UnicodeDecodeError):
            same=False
        spans={}
        for u in extract(dict(note,path=path)) if same else []:
            spans.setdefault(u['heading'],u['lines'])
        span=spans.get(' > '.join(path_))
        last=max(n for n,t in rows if t.strip())
        result.update(section={'heading':' > '.join(path_),'role':role_of(heading),'lines':[span[0],span[0]+last-rows[0][0]] if span else None},
                      body=text[:max(0,min(64000,args.max_chars))],truncated=len(text)>max(0,min(64000,args.max_chars)))
    elif not args.metadata_only:
        result.update(body=note['body'][:max(0,min(64000,args.max_chars))],truncated=len(note['body'])>max(0,min(64000,args.max_chars)))
    from .usage import record
    record(root,'read',[f'{d}:{n}'],session=session)   # the session ties a read to the prompt before it (core/learning.py)
    if args.actor=='main':   # learned_aliases: only the main agent teaches (core/aliases.py)
        from .aliases import learn_from_read
        learn_from_read(root,session,f'{d}:{n}')
    return result

def _cmd_version(args,root,domain,cwd,session,subs):
    from .installer_lifecycle import CORE_RELEASE,installed_stamp
    return {'ok':True,'release':CORE_RELEASE,'install':installed_stamp(),'python':sys.version.split()[0],'commands':sorted(subs.choices)}

def _cmd_update(args,root,domain,cwd,session,subs):
    from .notes import change
    d,n=_reference(args.reference,domain,root)
    if args.tag and (args.add_tag or args.remove_tag):
        raise ValueError('--tag replaces all tags and cannot be combined with --add-tag or --remove-tag')
    values=_payload_object(args) if args.payload_file or not any(getattr(args,k) is not None for k in ('title','body','body_file','tag','add_tag','remove_tag','type','context','review_by','pin','rule','file','files','shell_command','source','branch','subject','concern','platform','technology','project','system','distinct','not_distinct','folder')+SECTION_ARGS+AMEND_ARGS+ITEM_ARGS) else {}
    if args.title is not None:
        values['title']=args.title
    if args.body is not None:
        values['body']=args.body
    if args.body_file:
        values['body']=args.body_file.read_text(encoding='utf-8-sig')
    with store_lock(root):
        from .notes import find_note
        current=find_note(n,d,root)[1]
        stored=current['body']
        replaced={}
        if args.replace:   # a moved note is stale, whatever its text says now
            from .notes import check_revision
            if 'body' in values:
                raise ValueError('--replace edits the stored body and cannot be combined with a new body (--body, --body-file or a payload body)')
            check_revision(current['revision'],_need_revision(values.get('expected_revision') or args.expected_revision,args.reference),f'{d}:{n}')
        if args.summary and isinstance(values.get('body'),str):
            values['body']=_keep_opening(args,values['body'])   # a new body's opening text; the stored body's summary is replaced
        if any(getattr(args,k) for k in SECTION_ARGS+AMEND_ARGS) or _item_args(args):
            values['body']=_update_body(args,values['body'] if 'body' in values else stored,args.type or current.get('type'),root)
        if isinstance(values.get('body'),str):
            replaced=_replaced(args,stored,values['body'])
        facet_tags=_facet_tags(args,CAPTURE_FACETS)
        if args.add_tag or args.remove_tag or ((args.project or args.system) and not args.tag and not any(getattr(args,f) for f in FACET_FLAGS)):
            merged=list(current.get('tags') or [])
            for t in (args.add_tag or [])+facet_tags:
                if t not in merged:
                    merged.append(t)
            drop=set(args.remove_tag or [])
            values['tags']=[t for t in merged if t not in drop]
        else:
            tags=(args.tag or [])+facet_tags
            if tags:
                values['tags']=tags
        for key in ('type','context','review_by','folder'):
            if getattr(args,key) is not None:
                values[key]=getattr(args,key)
        if args.pin is not None:
            values['pinned']=args.pin
        if args.rule is not None:
            values['rule']=args.rule
        revision=_need_revision(values.pop('expected_revision',None) or args.expected_revision,args.reference)
        if args.shell_command:
            values['commands']=list(find_note(n,d,root)[1].get('commands') or [])+args.shell_command
        redacted=_redact(values) if args.redact else []
        if args.session:
            from .private import check as private_check
            private_check(_session_state(root,args.session),values)
        files,suggested=_file_args(args,d,root,find_note(n,d,root)[1].get('files') or [])
        if files is not None:
            values['files']=files
        if args.source:
            from .digests import describe
            new=[describe(root,d,v,cwd) for v in args.source]
            values['sources']=[s for s in find_note(n,d,root)[1].get('sources') or [] if s['path'] not in {x['path'] for x in new}]+new
        mode=_branch_mode(args,values)
        if mode or (set(values)&{'body','files','type','sources'} and not _item_only(args,values)):   # a rewrite says which branch the facts hold on; a checkbox tick does not
            from . import branches
            bindings=load_bindings(root)
            kept=values.get('files',current.get('files'))
            if values.get('sources',current.get('sources')) or d in _global_names(root):branch=None if current.get('branch') else branches.KEEP   # a digest or a global note never carries one
            else:branch=branches.for_update(current,branches.writer_checkout(cwd,kept,d,bindings,strict=True),values.get('type') or current.get('type'),kept,d,bindings,mode)
            if branch is not branches.KEEP:values['branch']=branch
            elif not values:   # --branch alone, and nothing to change
                from .notes import check_revision
                check_revision(current['revision'],revision,f'{d}:{n}')
                return {'ok':True,'id':n,'status':'unchanged','branch':current.get('branch')}
        if set(values)=={'folder'} and not (args.distinct or args.not_distinct):
            from .note_folders import clean as clean_folder,folder_of,spelled
            from .notes import check_revision
            kept=folder_of(current['path'],root)
            if spelled(root,d,clean_folder(values['folder']))==kept:
                check_revision(current['revision'],revision,f'{d}:{n}')
                return {'ok':True,'id':n,'status':'unchanged','folder':kept or None}
        if 'actor' in values:
            raise ValueError('Cannot update: actor')
        other=None
        if args.distinct or args.not_distinct:
            from .notes import distinct_with,distinct_without,split_revision
            if args.distinct and args.not_distinct:
                raise ValueError('Pass --distinct or --not-distinct, not both')
            if args.why and not args.distinct:
                raise ValueError('--why goes with --distinct')
            other_ref,other_revision=split_revision(args.distinct or args.not_distinct)
            od,on=_reference(other_ref,domain,root)
            if od!=d:
                raise ValueError('A distinct pair must be two notes in the same domain')
            if on==n:
                raise ValueError('A note cannot be distinct from itself')
            mine=find_note(n,d,root)[1]
            if args.distinct:
                if not args.why:
                    raise ValueError('--distinct needs --why with the reason, one line of 8 to 200 characters')
                why=args.why
                if args.redact:
                    from .repository import redact as redact_text
                    why,kinds=redact_text(why)
                    redacted+=[{'kind':k,'field':'why'} for k in kinds]
                if args.session:
                    from .private import overlap
                    if overlap(_session_state(root,args.session),[('why',why)]):
                        raise ValueError('private_content conflict: why repeats text the user marked <private>; leave it out of memory')
                values['distinct_from']=distinct_with(mine,d,on,why,'user')
            else:
                theirs=find_note(on,d,root)[1]
                if not any(_same_pair(e,d,on) for e in mine.get('distinct_from') or []) and not any(_same_pair(e,d,n) for e in theirs.get('distinct_from') or []):
                    raise ValueError(f'{d}:{n} and {d}:{on} are not marked distinct')
                if any(_same_pair(e,d,on) for e in mine.get('distinct_from') or []):
                    values['distinct_from']=distinct_without(mine,d,on)
                if any(_same_pair(e,d,n) for e in theirs.get('distinct_from') or []):
                    other=(on,distinct_without(theirs,d,n))
        if other:
            from .notes import _change_set,_commit,check_revision
            check_revision(current['revision'],revision,f'{d}:{n}')
            if not other_revision:
                raise ValueError(f'revision_required: {d}:{other[0]} is changed too; pass it as REF@REVISION (read it first)')
            changes,expected={},{}
            if values:
                changes,expected,_=_change_set(n,d,'update',root,revision,**values)
            more,more_expected,_=_change_set(other[0],d,'update',root,other_revision,pending=changes,distinct_from=other[1])
            changes.update(more)
            for rel,rev in more_expected.items():
                expected.setdefault(rel,rev)
            result=_commit(d,changes,'update',root,expected)
            result.update(id=n if values else other[0],path=str(find_note(n if values else other[0],d,root)[0]),status='update')
        else:
            result=change(n,d,'update',root,revision,rehash=not _item_only(args,values),**values)
    if replaced:
        result['replaced']=replaced
    if redacted:
        result['redacted']=redacted
    if suggested:
        result['suggested_files']=suggested
    _receipt(args,d,n,root,'update')
    return result

def _cmd_supersede(args,root,domain,cwd,session,subs):
    from .notes import change
    revision=_need_revision(args.expected_revision,args.reference)
    by,by_revision=_with_revision(args.by,'--by')
    d,n=_reference(args.reference,domain,root)
    bd,bn=_reference(by,domain,root)
    if bd!=d:
        raise ValueError('A note can only be superseded by a note in the same domain')
    result=change(n,d,'supersede',root,revision,superseded_by=bn,drop_links=args.drop_links,successor_revision=by_revision)
    from .usage import record
    record(root,'supersede',[f'{d}:{n}'],args.session)
    _receipt(args,d,bn,root)
    return result

def _cmd_review(args,root,domain,cwd,session,subs):
    from .worklist import worklist,KINDS
    if args.all_domains:
        domains=[d['name'] for d in list_domains(root)['domains'] if (root/'domains'/d['name']/'notes').is_dir()]
    elif domain:
        domains=[domain]
    else:
        raise ValueError(UNBOUND)
    found=worklist(root,domains,args.kind or None,max(1,min(100,args.limit)),args.tag,working_tree=True)
    return {'ok':True,'domain':None if args.all_domains else domain,'due':found['total'],'stale_digests':found['counts'].get('stale',0),'kinds':list(KINDS),'counts':found['counts'],'notes':found['items'],
            'hint':_maintenance_hint(root)+'Each note lists why (kinds, reason) and an action (each row carries its revision; pass --expected-revision REV on every write). Still true -> confirm REF --expected-revision REV; changed -> update REF --expected-revision REV; replaced -> supersede REF --expected-revision REV --by NEW@REV; finished -> resolve REF --expected-revision REV. A STALE note: read its files, then update REF --expected-revision REV (or confirm REF --expected-revision REV if it still holds). '
                   'A branch note: its branch is gone; if it merged, update REF --expected-revision REV --branch none, else archive REF. '
                   'For an obsolete note, archive REF (undo OPERATION reverses it); for a duplicate (pair), merge them (the harness asks the user first; undo OPERATION reverses it). Stale notes come first, never-confirmed notes nobody has read lately lead the due ones.'}

def _cmd_open(args,root,domain,cwd,session,subs):
    from .notes import open_work,short_ref
    from .runtime import scope_domains
    if args.all_domains:
        scope=[d['name'] for d in list_domains(root)['domains'] if (root/'domains'/d['name']/'notes').is_dir()]
    elif domain:
        from .common import global_domains
        scope=[domain]+scope_domains(domain,load_bindings(root))+global_domains(root)
    else:
        raise ValueError(UNBOUND)
    found=open_work(list(dict.fromkeys(scope)),root,args.tag)
    from . import clock
    from .note_format import item_fields,valid_date
    if args.due_by and not valid_date(args.due_by):
        raise ValueError('--due-by must be a YYYY-MM-DD date')
    today=clock.today().isoformat()
    items=[]
    wanted=lambda fields:not (args.due_by and not (fields['due'] and fields['due']<=args.due_by) or args.owner and (fields['owner'] or '').casefold()!=args.owner.strip().casefold())
    for d,n,listed in found:
        for i,text in listed:
            task,fields,_=item_fields(text)
            due=fields['due']
            if not wanted(fields):
                continue
            items.append({'kind':'note','ref':f"{d}:{n['id']}",'short_ref':short_ref(d,n['id']),'title':n['title'],'type':n['type'],'updated':str(n.get('updated',''))[:10],'revision':n['revision'],'index':i,'item':text,'task':task,**fields,'overdue':due<today if due else None})
    stale=False
    if args.pages!='none' and not args.tag:
        from . import docs_index
        names=[d['name'] for d in list_domains(root)['domains']] if args.all_domains else list(dict.fromkeys(scope))
        rows,stale=docs_index.task_rows(root,names,open_only=True,levels=('injectable','searchable') if args.pages=='searchable' else ('injectable',),limit=None)
        for t in sorted(rows,key=lambda t:(t['domain'],t['folder_id'],t['path'],t['line'])):
            fields={k:t[k] for k in ('due','owner','priority')}
            if wanted(fields):
                items.append({'kind':'page','domain':t['domain'],'folder_id':t['folder_id'],'path':t['path'],'title':t['title'],'line':t['line'],'item':t['text'],'task':t['task'],**fields,'overdue':t['due']<today if t['due'] else None})
    if args.sort=='due':
        items.sort(key=lambda row:(row['due'] is None,row['due'] or ''))
    result={'ok':True,'domain':None if args.all_domains else domain,'notes':len({row['ref'] for row in items if row['kind']=='note'}),'count':len(items),'items':items[:max(1,min(500,args.limit))],
            'hint':"Tick one when done: check REF 'item text' --expected-revision REVISION (or --index N; each row carries its note's revision); --undo unticks."+(' A page task (kind page) is ticked by editing its page.' if any(row['kind']=='page' for row in items) else '')}
    if stale:
        result['pages_stale']=True
    return result

def _cmd_check(args,root,domain,cwd,session,subs):
    from .notes import check_action
    d,n=_reference(args.reference,domain,root)
    if (args.item is None)==(args.index is None):
        raise ValueError('Name the item by its text or pass --index N (not both)')
    result=check_action(n,d,root,args.item,args.index,not args.undo,_need_revision(args.expected_revision,args.reference))
    result.pop('path',None)
    if result.get('status')!='unchanged':
        _receipt(args,d,n,root,'check')
    return result

def _cmd_timeline(args,root,domain,cwd,session,subs):
    from .notes import short_ref
    if not domain:
        raise ValueError(UNBOUND)
    if args.reference and args.date:
        raise ValueError('Anchor on a REF or a --date, not both')
    when=lambda n:str(n.get(args.by) or n.get('created') or '')
    anchor_id=None
    if args.reference:
        d,anchor_id=_reference(args.reference,domain,root)
        if d!=domain:
            raise ValueError('timeline lists one domain; pass --domain '+d)
    notes=[n for n in inventory(domain,root,retired=args.all or bool(anchor_id)) if args.all or n.get('status','active')=='active' or n['id']==anchor_id]
    notes=sorted((n for n in notes if not args.type or n.get('type') in args.type or n['id']==anchor_id),key=lambda n:(when(n),n['id']))
    if not notes:
        raise ValueError('No notes to list')
    if anchor_id:
        at=next(i for i,n in enumerate(notes) if n['id']==anchor_id)
    elif args.date:
        from datetime import date as _date
        try:
            _date.fromisoformat(args.date)
        except ValueError:
            raise ValueError('--date must be YYYY-MM-DD') from None
        at=next((i for i,n in enumerate(notes) if when(n)[:10]>=args.date),len(notes)-1)
    else:
        at=len(notes)-1
    before,after=max(0,min(50,args.before)),max(0,min(50,args.after))
    from .digests import withheld_refs
    hidden=withheld_refs(root,[domain])
    rows=[{'ref':f"{domain}:{n['id']}",'short_ref':short_ref(domain,n['id']),'date':when(n)[:10],'type':n.get('type'),'title':'Withheld note' if f"{domain}:{n['id']}" in hidden else n['title'],'status':n.get('status','active'),'revision':n.get('revision'),**({'anchor':True} if i==at else {})}
          for i,n in enumerate(notes) if at-before<=i<=at+after]
    return {'ok':True,'domain':domain,'by':args.by,'anchor':rows[min(at,before)]['ref'],'notes':rows}

def _cmd_state_change(args,root,domain,cwd,session,subs):
    cmd=args.command
    if cmd=='confirm':
        from .notes import confirm,find_note
        from . import branches
        d,n=_reference(args.reference,domain,root)
        note=find_note(n,d,root)[1]
        co=branches.writer_checkout(cwd,note.get('files'),d,load_bindings(root),strict=True) if note.get('branch') else None   # never the file's checkout when cwd is in another repo
        result=confirm(n,d,root,_need_revision(args.expected_revision,args.reference),co)
        result.pop('path',None)
        _receipt(args,d,n,root,'confirm' if result.get('status')!='unchanged' else None)
        return result
    from .notes import change,short_ref
    d,n=_reference(args.reference,domain,root)
    if cmd in {'resolve','reopen'}:
        result=change(n,d,cmd,root,_need_revision(args.expected_revision,args.reference))
        result.pop('path',None)
        if cmd=='resolve':
            result['hint']=f'Resolved notes leave session context and search. `reopen {short_ref(d,n)}` brings it back.'
        _receipt(args,d,n,root,cmd)
        return result
    if cmd=='restore':
        result=change(n,d,'restore',root,_need_revision(args.expected_revision,args.reference))
        result.pop('path',None)
        result['hint']='The note is active and pinned, so automatic maintenance will not retire it until `update REF --unpin`.'
        _receipt(args,d,n,root,'restore')
        return result
    if cmd=='delete':
        return change(n,d,'delete',root,_need_revision(args.expected_revision,args.reference))
    values=_payload_object(args) if args.payload_file else {}
    if 'actor' in values:
        raise ValueError('Cannot archive with an actor field: the controller records who acts')
    result=change(n,d,'archive',root,_need_revision(values.pop('expected_revision',None) or args.expected_revision,args.reference),**values)
    result.pop('path',None)
    result['undo']='undo '+result['operation_id']
    _receipt(args,d,n,root)
    return result

def _cmd_merge(args,root,domain,cwd,session,subs):
    from .governance import merge
    data=_payload(args)
    if not isinstance(data,dict) or not isinstance(data.get('target'),str) or not isinstance(data.get('sources'),list) or not isinstance(data.get('body'),str):
        raise ValueError('merge takes {"target": "DOMAIN:ID@REVISION", "sources": ["DOMAIN:ID@REVISION", ...], "body": "..."}')
    for given in [data['target'],*data['sources']]:
        if not isinstance(given,str):
            raise ValueError('Merge references are strings: DOMAIN:ID@REVISION')
        _with_revision(given,'merge')
    return merge(root,data)

def _cmd_history(args,root,domain,cwd,session,subs):
    import re
    from .governance import history
    note_id=None
    if args.note:
        try:
            note_id=_reference(args.note,domain,root)[1]
        except ValueError:
            note_id=args.note.rpartition(':')[2]
            if not re.fullmatch(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}',note_id):
                raise
    result=history(root,note_id,args.limit,include_private=args.include_private)
    if args.markdown:
        from .activity import markdown
        return {'ok':True,'rows':result,'markdown':markdown(result)}
    return result

def _cmd_log(args,root,domain,cwd,session,subs):
    import re
    from .activity import log
    note=args.note
    if note:
        try:
            note=_reference(note,domain,root)[1]
        except ValueError:
            note=note.rpartition(':')[2]
            if not re.fullmatch(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}',note):
                raise
    return log(root,canonical_domain(args.domain,root) if args.domain else None,args.project,args.since,args.until,note,args.type,args.event,args.limit)

def _cmd_recover(args,root,domain,cwd,session,subs):
    from .repository import recover,reconcile,abandon
    import re
    from .docs import journal_private
    if re.fullmatch(r'[A-Za-z0-9_-]{1,100}',args.operation_id) and not args.include_private:
        try:
            pending=read_json(root/'.operations'/args.operation_id/'journal.json',None)
        except ValueError:
            pending=None
        from .folder_policy import REGISTRY,reopens as registry_reopens
        import base64
        effects=[e for e in (pending or {}).get('effects') or [] if isinstance(e,dict) and e.get('path')==REGISTRY] if isinstance(pending,dict) else []
        images=[{e['path']:base64.b64decode(e[side]).decode('utf-8','replace') if e.get(side) else None for e in effects} for side in ('before','after')] if effects else []
        reopens=any(registry_reopens(root,i) for i in images)
        if isinstance(pending,dict) and (journal_private(root,pending,authorize=True) or reopens):
            raise ValueError(f'not_found: operation {args.operation_id} changed a hidden document folder; pass --include-hidden from a user terminal to recover it')
    result=abandon(root,args.operation_id) if args.abandon else recover(root,args.operation_id,args.direction)
    row=read_json(root/'.operations'/args.operation_id/'journal.json')
    from .governance import reconciled_domains
    for d in reconciled_domains(e['path'] for e in row['effects']):
        reconcile(d,root)
    return result

def _cmd_diff(args,root,domain,cwd,session,subs):
    import base64,difflib,re
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,100}',args.operation_id):
        raise ValueError('Invalid operation ID')
    row=read_json(root/'.operations'/args.operation_id/'journal.json')
    if not isinstance(row,dict):
        raise ValueError(f'not_found: no operation {args.operation_id}')
    from .docs import is_private_path
    result=[]
    for e in row['effects']:
        if not args.include_private and is_private_path(e['path']):
            result.append({'redacted':True})
            continue
        if e.get('blob'):
            result.append({'path':e['path'],'binary':True,'before_sha256':e['before_hash'],'after_sha256':e['after_hash'],'diff':''})
            continue
        before=base64.b64decode(e['before']).decode('utf-8',errors='replace') if e['before'] else ''
        after=base64.b64decode(e['after']).decode('utf-8',errors='replace') if e['after'] else ''
        result.append({'path':e['path'],'diff':''.join(difflib.unified_diff(before.splitlines(True),after.splitlines(True)))[:8000]})
    return result

def _cmd_maintenance(args,root,domain,cwd,session,subs):
    from . import maintenance
    a=args.action
    if a=='status':
        return maintenance.status(root)
    if a=='preview':
        return maintenance.preview(root,args.limit,domains=[domain] if domain else None)
    if a=='history':
        return maintenance.history(root,args.limit,args.run)
    if a=='run':
        result=maintenance.run(root,args.dry_run,allow_disabled=args.dry_run,domains=[domain] if domain else None,runner=args.runner)
        maintenance.log_run(root,result,args.scheduled)
        return result
    if a=='disable':
        return maintenance.disable(root)
    settings={k:getattr(args,k) for k in ('model','max_notes_per_day','timeout_seconds','daily_budget_usd') if getattr(args,k) is not None}
    names=[]
    if args.all_domains:
        from .common import global_domains
        skip=set(global_domains(root))
        names=[d['name'] for d in list_domains(root)['domains'] if d['bound'] and d['name'] not in skip and (root/'domains'/d['name']/'notes').is_dir()]
    if args.domain or not args.all_domains:
        if not domain:
            raise ValueError(UNBOUND)
        names.append(domain)
    return maintenance.enable(root,list(dict.fromkeys(names)),bool(args.domain),settings)

def _cmd_semantic(args,root,domain,cwd,session,subs):
    from . import semantic
    if args.action=='install':
        return semantic.install(root,args.model or semantic.DEFAULT_MODEL,args.source)
    if args.action=='native':
        from . import vectors
        if args.value:
            vectors.set_enabled(root,args.value=='on')
        return semantic.status(root)
    if args.action=='rebuild':
        rebuilt=semantic.rebuild_all(root,units=True)
        return {**semantic.status(root),'rebuilt':rebuilt}
    if args.action=='reweight':return semantic.reweight(root)
    return semantic.remove(root) if args.action=='remove' else semantic.status(root)

def _cmd_views(args,root,domain,cwd,session,subs):
    from . import views
    action=args.action or 'list'
    ref=getattr(args,'reference',None)
    if action=='list':
        if not domain and not args.all_domains:
            raise ValueError(UNBOUND)
        return views.listing(root,None if args.all_domains else domain)
    pdf_opts=dict(paper=args.paper,theme=args.theme,cover=args.cover,contents=args.contents) if action=='render' else None
    if action=='render' and args.all:
        if ref:
            raise ValueError('Name one note or pass --all, not both')
        if args.out:
            raise ValueError('--out needs exactly one view')
        if args.target=='pdf':
            raise ValueError('--target pdf prints one agent view; name it')
        rows=views.render(root,views.rows(root),args.target,None,args.format)
        return {'ok':True,'count':len(rows),**({'models':[r['model'] for r in rows]} if args.format=='json' else {'rendered':rows})}
    if action=='add' and args.preset:
        if not domain:
            raise ValueError(UNBOUND)
        from . import agent_views
        scope,request=agent_views.check_scope(root,domain,args.preset,args.project,args.tag,args.type,args.ref,args.request)
        name=args.name or (f'{args.preset}-{args.project}' if args.project else args.preset)[:48].rstrip('-')
        return views.add_agent(root,domain,name,args.preset,scope,request,args.title)
    if not ref:
        raise ValueError(f'views {action} needs a note (REF, ID prefix or exact title) or the name of an agent view')
    agent=next((v for v in views.agent_rows(root) if v['domain']==domain and v['name']==ref),None) if domain else None
    if action=='build':
        if not domain:
            raise ValueError(UNBOUND)
        from . import agent_views
        def progress(event):
            print(json.dumps(event,separators=(',',':')),file=sys.stderr,flush=True)
        return agent_views.build(root,domain,ref,args.restructure,args.model or agent_views.DEFAULT_MODEL,agent_views.DEFAULT_BUDGET if args.budget is None else args.budget,
                                 args.dry_run,progress if args.progress else None,runner=args.runner)
    if agent is not None and action!='add':   # `views add REF` registers a note view even when REF is also an agent view's name
        if action=='remove':
            return views.remove(root,views.key(agent))
        if action=='published':
            if not args.url:
                raise ValueError('views published needs --url')
            return views.published(root,views.key(agent),args.url,views.project_key(cwd))
        from . import browser_print
        try:
            rows=views.render(root,[agent],args.target,args.out,args.format,pdf_opts)
        except browser_print.PrintError as exc:
            raise ValueError(f'{exc.reason_code}: {exc.detail}') from None
        if args.format=='json':
            return {'ok':True,'model':rows[0]['model'],**({'path':rows[0]['path']} if 'path' in rows[0] else {})}
        return dict(rows[0],ok=True) if args.target=='pdf' else {'ok':True,'target':args.target,'path':rows[0]['path'],**({'warning':rows[0]['warning']} if rows[0].get('warning') else {})}
    if action=='render' and args.target=='pdf':
        raise ValueError('--target pdf is for agent views; print a note with pdf export --template notes --ref REF')
    try:
        d,n=_reference(ref,domain,root)
    except ValueError:
        import re
        prefix=ref.split(':')[-1].lower()
        orphan=[v for v in views.note_rows(root) if v['note'].startswith(prefix)] if action=='remove' and re.fullmatch(r'[0-9a-f][0-9a-f-]{7,}',prefix) else []
        if len(orphan)!=1 or views._find(orphan[0],root):
            raise
        d,n=orphan[0]['domain'],orphan[0]['note']
    registered=next((v for v in views.note_rows(root) if v['note']==n),None)
    if action=='add':
        return views.add(root,d,n,args.title)
    if action=='remove':
        return views.remove(root,n)
    if action=='published':
        if not args.url:
            raise ValueError('views published needs --url')
        return views.published(root,n,args.url,views.project_key(cwd))
    if not registered and not (args.format=='json' or args.out):
        raise ValueError('That note has no view; add one with views add REF, or pass --out or --format json')
    from .notes import find_note
    entry=registered or views.transient(dict(find_note(n,d,root)[1],domain=d))
    rows=views.render(root,[entry],args.target,args.out,args.format)
    result={'ok':True,'model':rows[0]['model']} if args.format=='json' else {'ok':True,'target':args.target}
    if 'path' in rows[0]:
        result['path']=rows[0]['path']
    return result

def _cmd_wiki(args,root,domain,cwd,session,subs):
    from . import wiki
    if not domain:
        raise ValueError(UNBOUND)
    if args.agent:
        from . import wiki_agent
        if args.build:
            def progress(event):
                print(json.dumps(event,separators=(',',':')),file=sys.stderr,flush=True)
            return wiki_agent.build(root,domain,args.project,args.restructure,args.model or wiki_agent.DEFAULT_MODEL,wiki_agent.DEFAULT_BUDGET if args.budget is None else args.budget,args.dry_run,progress if args.progress else None,runner=args.runner)
        if args.format=='json' and not args.out:
            return {'ok':True,'model':wiki_agent.read_model(root,domain,args.project)}
        return wiki_agent.export(domain,root,args.project,args.out,args.format,args.theme)
    if args.format=='json' and not args.out:
        return {'ok':True,'model':wiki.model_for(domain,root,args.archived,args.project)}
    return wiki.export(domain,root,args.archived,args.out,args.format,args.theme,args.project)

PDF_EXTENSIONS={'.pdf':'pdf','.html':'html','.json':'json'}

def pdf_format(fmt,out):
    """The format of a pdf export: --format, else the one the --out extension names (.pdf, .html, .json), else pdf. A --format that
    the extension contradicts is an error. The hook guard (core/shell_guard.py) reads a command's format through this too."""
    ext=PDF_EXTENSIONS.get(Path(out).suffix.lower()) if out else None
    if fmt and ext and fmt!=ext:raise ValueError(f'--format {fmt} does not match the {Path(out).suffix} extension of --out; drop --format or change the extension')
    return fmt or ext or 'pdf'

def _cmd_pdf(args,root,domain,cwd,session,subs):
    from . import browser_print
    if args.action=='browser':
        return browser_print.find_browser()
    if not domain:
        raise ValueError(UNBOUND)
    from . import pdf,pdf_agent
    from .notes import resolve_ref
    def note_id(value):
        d,n=resolve_ref(value,domain,root)
        if d!=domain:raise ValueError(f'--ref {value} is in the {d} domain; a PDF draws on one domain')
        return n
    out=dict(theme=args.theme,paper=args.paper,cover=args.cover,contents=args.contents,fmt=args.format,out=args.out,
             history=args.history,show_refs=args.show_refs,tone=args.tone,no_brand=args.no_brand) if hasattr(args,'paper') else {}
    try:
        if args.action=='export':
            refs=[note_id(r) for r in args.ref]
            if args.format=='json' and not args.out:
                return {'ok':True,'document':pdf.document(domain,root,args.template,args.project,refs,args.query,args.limit,args.agent,args.archived,args.title)}
            return pdf.export(domain,root,args.template,project=args.project,refs=refs,query=args.query,limit=args.limit,agent=args.agent,archived=args.archived,title=args.title,**out)
        if args.action=='suggest':
            from . import pdf_suggest
            return pdf_suggest.suggest(domain,root,args.request,args.project,[note_id(r) for r in args.ref],args.query,args.limit)
        if args.action=='print':
            if args.project:
                from . import projects
                if args.project not in {p['slug'] for p in projects.load(root)['projects']}:
                    raise ValueError(f'unknown project {args.project}: the projects command lists the registered ones')
            source=_visible_file(args.file,root,'--file')
            try:
                with source.open(encoding='utf-8-sig') as fh:text=fh.read(pdf.SESSION_MAX+1)   # bounded: markdown_document refuses more
            except (OSError,UnicodeDecodeError) as exc:
                raise ValueError(f'cannot read --file {args.file}: {exc}') from None
            doc=pdf.markdown_document(domain,text,args.title,args.project)
            if args.format=='json' and not args.out:
                return {'ok':True,'document':doc}
            return pdf.export_document(domain,root,doc,name=doc['name'],stem=f'session-{doc["name"]}',**out)
        action=args.agent_action
        if action=='list':
            return {'ok':True,'documents':pdf_agent.list_documents(root,domain)}
        if action=='show':
            return {'ok':True,'document':pdf_agent.read(root,domain,args.name)}
        if action=='delete':
            return pdf_agent.delete(root,domain,args.name)
        if action=='export':
            if args.format=='json' and not args.out:
                return {'ok':True,'document':pdf_agent.to_document(root,domain,args.name)}
            return pdf.export_document(domain,root,pdf_agent.to_document(root,domain,args.name),name=args.name,**out)
        def progress(event):
            print(json.dumps(event,separators=(',',':')),file=sys.stderr,flush=True)
        refs=[note_id(r) for r in args.ref]
        return pdf_agent.build(root,domain,args.name,args.request,args.project,refs,args.query,args.restructure,args.model or pdf_agent.DEFAULT_MODEL,
                               pdf_agent.DEFAULT_BUDGET if args.budget is None else args.budget,args.dry_run,progress if args.progress else None,runner=args.runner)
    except browser_print.PrintError as exc:
        raise ValueError(f'{exc.reason_code}: {exc.detail}') from None

def _visible_file(path,root,option):
    """The absolute path of a file an agent names, refused when it is in a hidden document folder."""
    from . import private_reach
    source=Path(os.path.abspath(path))
    try:
        hidden=private_reach.inside(str(source),private_reach.folders(root))
    except ValueError:
        raise ValueError(f'the document folder registry is damaged (doctor says how to fix it); {option} reads no file until it is') from None
    if hidden:raise ValueError(f'{option} is in the hidden document folder {hidden[2]}; agents never read hidden folders')
    return source

def _cmd_compose(args,root,domain,cwd,session,subs):
    from . import browser_print,compose
    ways=[args.request is not None,args.resume is not None,args.check is not None]
    if sum(ways)!=1:raise ValueError("bad_arguments: compose takes a request in quotes, --continue RUN or --check FILE")
    allowed={'resume':{'budget','runner','progress'},'check':{'format','out'}}.get('resume' if args.resume else 'check' if args.check else '')
    if allowed is not None:
        stray=['--'+k.replace('_','-') for k in ('layout','project','tag','type','ref','query','format','out','title','cover','contents','paper','model','budget','runner','dry_run','progress') if getattr(args,k) and k not in allowed]
        if stray:raise ValueError('bad_arguments: '+', '.join(stray)+(' does' if len(stray)==1 else ' do')+' not go with '+('--continue' if args.resume else '--check'))
    ext={'.html':'html','.pdf':'pdf','.png':'png'}.get(args.out.suffix.lower()) if args.out else None
    if args.format and ext and args.format!=ext:raise ValueError(f'--format {args.format} does not match the {args.out.suffix} extension of --out')
    fmt=args.format or ext
    def progress(event):
        print(json.dumps(event,separators=(',',':')),file=sys.stderr,flush=True)
    progress=progress if args.progress else None
    try:
        if args.check:
            from .compose_design import check
            if fmt=='html' or args.out and not fmt:raise ValueError('--check makes a pdf or a png: give --format pdf or --format png')
            return check(root,_visible_file(args.check,root,'--check'),fmt,args.out)
        if not domain:raise ValueError(UNBOUND)
        budget=compose.DEFAULT_BUDGET if args.budget is None else args.budget
        if args.resume:return compose.resume(root,domain,args.resume,budget,progress,runner=args.runner)
        options={k:v for k,v in (('cover',args.cover),('contents',args.contents),('paper',args.paper)) if v}
        return compose.compose(root,domain,args.request,args.layout,args.project,args.tag,args.type,args.ref,args.query,fmt or 'html',args.out,args.title,cwd,options,
                               args.model,budget,args.dry_run,progress,runner=args.runner)
    except browser_print.PrintError as exc:
        raise ValueError(f'{exc.reason_code}: {exc.detail}') from None

def _cmd_restructure(args,root,domain,cwd,session,subs):
    if not domain:
        raise ValueError(UNBOUND)
    from . import restructure
    if args.action=='list':
        return {'ok':True,'runs':restructure.list_runs(root,domain)}
    if args.action in ('show','apply'):
        if not args.run_id:raise ValueError(f'restructure {args.action} needs RUN: restructure list names the runs')
        return (restructure.show if args.action=='show' else restructure.apply)(root,domain,args.run_id,args.ref)
    if args.run_id:raise ValueError('build takes no RUN; to continue a run pass --run RUN')
    def progress(event):
        print(json.dumps(event,separators=(',',':')),file=sys.stderr,flush=True)
    return restructure.build(root,domain,args.ref,args.types,args.project,args.limit,args.split,args.archive_done,
                             args.model or restructure.DEFAULT_MODEL,restructure.DEFAULT_BUDGET if args.budget is None else args.budget,
                             args.dry_run,args.continue_run,progress if args.progress else None,runner=args.runner)

def _cmd_batch(args,root,domain,cwd,session,subs):
    import contextlib,io
    batch=_payload(args)
    if not isinstance(batch,list) or not 1<=len(batch)<=20:
        raise ValueError('Batch requires 1..20 argv objects')
    result=[]
    from .runtime import _subcommand
    for item in batch:   # every item is checked before the first one runs
        if not isinstance(item,dict) or set(item)!={'argv'} or not isinstance(item['argv'],list) or any(not isinstance(v,str) for v in item['argv']) or not item['argv'] or _subcommand(item['argv']) in {'batch','mcp'}:
            raise ValueError('Invalid batch command')
    def reply(text):
        try:return json.loads(text) if text.strip() else None
        except ValueError:return {'text':text[:16000]}   # --help
    for item in batch:
        out=io.StringIO()
        error=io.StringIO()
        prefix=['--root',str(root),'--cwd',str(cwd),'--actor',args.actor]+(['--domain',domain] if domain else [])
        with contextlib.redirect_stdout(out),contextlib.redirect_stderr(error):
            _IN_BATCH[0]+=1
            try:
                code=main(prefix+item['argv'])
            except SystemExit as exc:
                code=exc.code
            except Exception as exc:   # the receipts of the items before this one must still reach the caller
                code=1
                error.write(f'{type(exc).__name__}: {exc}')
            finally:
                _IN_BATCH[0]-=1
        result.append({'exit_code':code,'result':reply(out.getvalue()),'error':error.getvalue()[:1000] or None})
    return result

def _cmd_registry(args,root,domain,cwd,session,subs):
    cmd=args.command
    if cmd=='project':
        from .projects import project_write
        return project_write(root,args.action,_payload(args))
    if cmd=='projects':
        from .projects import listing
        return listing(root,args.status)
    if cmd=='type':
        from .type_registry import type_write
        return type_write(root,args.action,_payload(args))
    if cmd=='types':
        from .type_registry import listing
        return listing(root,args.all)
    if cmd=='system':
        from .systems import system_write
        return system_write(root,args.action,_payload(args))
    if cmd=='systems':
        from .systems import listing
        return listing(root,args.status)
    if cmd=='source':
        from .sources import source_write
        result=source_write(root,args.action,_payload(args),domain)
        result['hint']='source-sync then indexes it.'
        return result
    if cmd=='sources':
        from .sources import listing
        return listing(root,domain)
    if cmd=='taxonomy':
        if args.action=='add':
            from .tag_taxonomy import add_tags
            return add_tags(args.tags,root)
        return read_json(root/'tag_taxonomy.json',{'tags':[]})
    raise ValueError('Unsupported command')

def _cmd_sync_ops(args,root,domain,cwd,session,subs):
    cmd=args.command
    if cmd=='overlay-sync-all':
        from .sync import sync_all
        return sync_all(root,'manual',args.primary)
    if cmd=='overlay-teardown':
        from .sync import teardown
        return teardown(args.vault)
    if not domain:
        raise ValueError(UNBOUND)
    from .sync import sync,build_overlay
    if cmd=='sync':
        from .sync import write_status
        result=sync(domain,args.vault,root)
        write_status(domain,args.vault,root)
        return result
    return build_overlay(domain,args.vault,root)

def _cmd_store_ops(args,root,domain,cwd,session,subs):
    cmd=args.command
    if cmd=='logs':
        from . import logs
        rows,matched=logs.entries(root,args.level,args.kind,args.event,max(1,min(30,args.days)),max(1,min(1000,args.limit)))
        return {'ok':True,'level_setting':logs.setting(),'matched':matched,'entries':rows}
    if cmd=='backup':
        from .backup import backup
        result=backup(root,max(1,min(100,args.keep)))
        from .common import atomic_write
        from datetime import datetime,timezone
        atomic_write(root/'hooks'/'last-backup.json',canonical_json({'at':datetime.now(timezone.utc).isoformat(),'backup':Path(result['backup']).name}))
        return result
    if cmd=='housekeep':
        from .runtime import housekeep
        return housekeep(root)
    if cmd=='restore-backup':
        from .backup import restore_backup
        return restore_backup(root,args.file)
    if cmd=='migrate':
        from .migration import migrate_schema,migrate_note_types,migrate_baseline
        return (migrate_schema if args.schema else migrate_note_types if args.note_types else migrate_baseline)(root)
    if cmd in {'rebuild','validate'}:
        d=args.name or domain
        if not d:
            raise ValueError(UNBOUND)
        from .validate import reconcile,validate_domain
        return reconcile(d,root) if cmd=='rebuild' else {'issues':validate_domain(d,root)}
    if cmd=='rebaseline':
        from . import rebaseline
        if args.scheduled and args.dry_run:
            raise ValueError('--scheduled does not take --dry-run')
        return rebaseline.scheduled(root) if args.scheduled else rebaseline.sweep(root,[domain] if getattr(args,'domain',None) else None,args.dry_run)
    raise ValueError('Unsupported command')

def _cmd_governance_ops(args,root,domain,cwd,session,subs):
    cmd=args.command
    if cmd=='rewrite':
        from .notes import rewrite
        return rewrite(_payload(args),domain,root)
    if cmd=='folders':
        from .note_folders import tree
        from .notes import domain_folders
        if not domain and not args.all_domains:
            raise ValueError(UNBOUND)
        return tree(root,domain_folders(root) if args.all_domains else [domain])
    if cmd=='folder':
        from .note_folders import move
        if not domain:
            raise ValueError(UNBOUND)
        return move(root,domain,args.old,args.new)
    if cmd=='replace':
        from . import text_replace
        if not domain:
            raise ValueError(UNBOUND)
        tags=args.tag+([args.project if args.project.startswith('project/') else 'project/'+args.project] if args.project else [])
        filters={**({'type':args.type} if args.type else {}),**({'tag':tags} if tags else {})}
        if args.folder:
            from .note_folders import clean as clean_folder
            filters['folder']=clean_folder(args.folder)
        if not args.apply:
            if args.expected_revision:
                raise ValueError('--expected-revision goes with --apply')
            return text_replace.plan(root,domain,args.old,args.new,filters,args.word)
        check=None
        if args.session:
            from .private import check as private_check
            state=_session_state(root,args.session)
            check=lambda values:private_check(state,values)
        return text_replace.apply(root,domain,args.old,args.new,filters,args.word,args.expected_revision,check)
    if cmd=='undo':
        from .governance import undo,operation_root
        return undo(operation_root(root,args.operation_id),args.operation_id,args.include_private)
    if cmd=='retag':
        from .governance import retag
        return retag(root,_payload(args))
    if cmd=='remap':
        from .governance import remap
        mappings=_payload(args)
        for mapping in mappings if isinstance(mappings,list) else ():
            if isinstance(mapping,dict) and not mapping.get('revision'):
                before=mapping.get('before') or {}
                raise ValueError(f"revision_required: each mapping needs the revision you read of {before.get('domain')}:{before.get('id')} as \"revision\"")
        return remap(root,mappings)
    if cmd=='promote':
        from .governance import promote_suggest,promote
        if args.suggest:
            if args.refs:
                raise ValueError('--suggest takes no references')
            return promote_suggest(root,canonical_domain(args.only,root) if args.only else None)
        if not args.refs:
            raise ValueError('Name the notes to promote, or pass --suggest')
        return promote(root,[ref+'@'+revision for ref,revision in (_with_revision(r,'promote') for r in args.refs)])
    raise ValueError('Unsupported command')

def _cmd_ingest_ops(args,root,domain,cwd,session,subs):
    cmd=args.command
    if cmd=='import':
        from .bundle import import_bundle
        files={'--type':args.type,'--redact':args.redact,'--allow-similar':args.allow_similar}
        bundles={'--on-conflict':args.on_conflict,'--map':args.map}
        if args.source_kind=='bundle':
            wrong=[k for k,v in files.items() if v]
            if wrong:raise ValueError(', '.join(wrong)+' goes with --from markdown or --from list')
            return import_bundle(root,args.file,args.domain,args.dry_run,args.on_conflict or 'skip',args.add_missing,args.map)
        wrong=[k for k,v in bundles.items() if v]
        if wrong:raise ValueError(', '.join(wrong)+' goes with a bundle')
        if not domain:
            raise ValueError(UNBOUND)
        from .import_files import import_files
        return import_files(root,domain,args.file,args.source_kind,args.type or 'knowledge',args.redact,args.allow_similar,args.add_missing,args.dry_run)
    if not domain and not (cmd=='export' and args.store):
        raise ValueError(UNBOUND)
    if cmd=='ingest':
        from .ingest import ingest,default_source
        return ingest(root,domain,args.source or default_source(cwd),args.redact,args.allow_similar)
    if cmd=='export':
        from .bundle import export
        return export(root,domain,args.out,args.type or (),args.tag,args.all,args.format,args.store,_sees_withheld(args))
    if cmd=='ingest-scan':
        from .digests import scan
        return scan(root,domain,args.source,max(1,min(100000,args.limit)),args.changed,load_bindings(root))
    if cmd=='ingest-skip':
        from .digests import record_skips,clear_skips
        data=_payload(args)
        items=data.get('skipped') if isinstance(data,dict) else data
        clear=data.get('clear') if isinstance(data,dict) else None
        if (items is None and clear is None) or not isinstance(items or [],list) or not isinstance(clear or [],list):
            raise ValueError('ingest-skip takes {"skipped": [{"path", "reason"}, ...], "clear": ["path", ...]}')
        with store_lock(root):
            return {'ok':True,'domain':domain,'recorded':record_skips(root,domain,items or [],cwd,load_bindings(root)),'cleared':clear_skips(root,domain,clear or [],cwd,load_bindings(root))}
    if cmd=='source-sync':
        from .sources import sync
        return sync(root,domain,args.name,args.rebuild,all_remote=args.all_remote,network=args.actor!='subagent')
    raise ValueError('Unsupported command')

def _cmd_job(args,root,domain,cwd,session,subs):
    from . import jobs
    a=args.action
    if a=='list':
        rows=jobs.rows(root)
        return {'ok':True,'jobs':rows,'hint':'Session jobs wait for the user: do one only when the user asks (job show ID, then job submit ID --payload-file FILE).' if rows else None}
    if a=='show':
        # A retrieval-labels packet holds past prompts, which eval sample and learning status keep from subagents too.
        if args.actor=='subagent' and jobs.get(root,args.id).get('kind')=='retrieval-labels':
            raise ValueError('Only the main agent reads a retrieval-labels job: it holds past prompts; run job show as --actor main')
        return jobs.show(root,args.id,args.offset)
    if a=='drop':
        return jobs.drop(root,args.id)
    if args.payload_file.stat().st_size>jobs.ANSWER_MAX:raise ValueError(f'The answer is larger than {jobs.ANSWER_MAX//1024} KB')
    raw=args.payload_file.read_text(encoding='utf-8-sig')
    row=jobs.submit(root,args.id,raw)
    return {'ok':True,'job':row['id'],'kind':row['kind'],'stored':True,'result':jobs.resume(root,row)}

def _cmd_learning(args,root,domain,cwd,session,subs):
    from . import learning
    a=args.action
    if a=='status':return learning.status(root)
    if a=='run':return learning.run(root)
    if a=='accept':return learning.accept(root)
    if a=='reject':return learning.reject(root)
    return learning.resolve_label(root,args.key,[] if args.none else args.relevant)

def _cmd_aliases(args,root,domain,cwd,session,subs):
    from . import aliases
    if args.action=='list' and not args.reference:
        if not domain:raise ValueError(UNBOUND)
        return aliases.listing(root,domain)
    d,n=_reference(args.reference,domain,root)
    if args.action=='list':return aliases.listing(root,d,n)
    return aliases.remove(root,d,n,' '.join(args.alias))

def _eval_sample(args,root,domain):
    from .traces import sample,enabled
    if not domain:raise ValueError(UNBOUND)
    fixture=sample(root,domain,max(1,min(200,args.n)),max(1,min(30,args.days)))
    out={'ok':True,'traces':'on' if enabled(load_bindings(root)) else 'off',**fixture['sampled'],'cases':len(fixture['retrieval'])}
    if not fixture['retrieval']:
        out['hint']=('no traced prompts for this domain yet; turn the journal on with config set retrieval_traces true' if out['traces']=='off'
                     else 'no traced prompts for this domain in the window yet')
    if args.out is None:return {**out,'fixture':fixture}
    from .paths import is_within
    path=args.out.expanduser().resolve()
    # Inside the store only its .eval folder, where personal fixtures live (VALIDATION.md); nothing reads it as notes or settings.
    if is_within(path,Path(root)) and not is_within(path,Path(root)/'.eval'):
        raise ValueError(f'invalid_value: --out {path} is inside the memory store; use its .eval folder ({Path(root)/".eval"}) or a folder outside the store')
    from .traces import write_private
    path.parent.mkdir(parents=True,exist_ok=True)
    try:write_private(path,json.dumps(fixture,indent=1,ensure_ascii=False)+'\n')   # created exclusively: never overwrites
    except FileExistsError:raise ValueError(f'exists: {path}; choose another --out or delete the file first') from None
    return {**out,'out':str(path)}

def _cmd_misc(args,root,domain,cwd,session,subs):
    cmd=args.command
    if cmd=='doc':
        return _doc(args,root,domain,cwd)
    if cmd=='proposals':
        return _proposals(args,root)
    if cmd=='domains':
        return list_domains(root)
    if cmd=='doctor':
        return doctor(root,cwd,args.root,domain,read_only=args.actor=='subagent',session=os.environ.get(SESSION_ENV))
    if cmd=='eval':
        return _eval_sample(args,root,domain)
    if cmd=='stats':
        from .usage import stats
        from .runtime import parent_domains
        if not domain:
            raise ValueError(UNBOUND)
        from .common import global_domains
        return stats(root,list(dict.fromkeys([domain]+parent_domains(domain,load_bindings(root))+global_domains(root))),max(1,min(30,args.days)),max(1,min(100,args.limit)))
    if cmd=='recap':
        from .recap import recap
        if not 1<=args.days<=90:
            raise ValueError('--days must be 1 to 90')
        if args.all_domains:
            scope=[d['name'] for d in list_domains(root)['domains'] if (root/'domains'/d['name']/'notes').is_dir()]
        elif domain:
            scope=[domain]
        else:
            raise ValueError(UNBOUND)
        return recap(root,scope,args.days,args.project)
    if cmd=='query':
        from .search import readonly_query
        if not domain:
            raise ValueError(UNBOUND)
        import sqlite3
        try:
            return readonly_query(domain,args.sql,root)
        except sqlite3.Error as exc:
            raise ValueError(f'query: {exc}') from None
    if cmd=='ask':
        if not domain:
            raise ValueError(UNBOUND)
        return _ask(root,domain,' '.join(args.query),args.limit,cwd)
    if cmd=='capture-finalize':
        from .capture import finalize
        fin_session=args.session or os.environ.get(SESSION_ENV)
        if not fin_session:
            raise ValueError('capture-finalize needs --session SESSION')
        return finalize(fin_session,_turn(root,fin_session,args.turn),[':'.join(_reference(n,domain,root)) for n in args.note],root)
    raise ValueError('Unsupported command')

_COMMAND_HANDLERS={
    'bind':_cmd_bind,'unbind':_cmd_unbind,'start':_cmd_start,'config':_cmd_config,'learning':_cmd_learning,'aliases':_cmd_aliases,
    'capture':_cmd_capture,'propose':_cmd_capture,'search':_cmd_search,'read':_cmd_read,
    'version':_cmd_version,'update':_cmd_update,'supersede':_cmd_supersede,'review':_cmd_review,
    'open':_cmd_open,'check':_cmd_check,'timeline':_cmd_timeline,'merge':_cmd_merge,
    'history':_cmd_history,'log':_cmd_log,'recover':_cmd_recover,'diff':_cmd_diff,
    'maintenance':_cmd_maintenance,'semantic':_cmd_semantic,'views':_cmd_views,'wiki':_cmd_wiki,'pdf':_cmd_pdf,'compose':_cmd_compose,'restructure':_cmd_restructure,'batch':_cmd_batch,
    'confirm':_cmd_state_change,'resolve':_cmd_state_change,'reopen':_cmd_state_change,
    'restore':_cmd_state_change,'delete':_cmd_state_change,'archive':_cmd_state_change,
    'project':_cmd_registry,'projects':_cmd_registry,'type':_cmd_registry,'types':_cmd_registry,
    'system':_cmd_registry,'systems':_cmd_registry,'source':_cmd_registry,'sources':_cmd_registry,'taxonomy':_cmd_registry,
    'overlay-sync-all':_cmd_sync_ops,'overlay-teardown':_cmd_sync_ops,'sync':_cmd_sync_ops,'overlay-build':_cmd_sync_ops,
    'logs':_cmd_store_ops,'backup':_cmd_store_ops,'housekeep':_cmd_store_ops,'restore-backup':_cmd_store_ops,
    'migrate':_cmd_store_ops,'rebuild':_cmd_store_ops,'validate':_cmd_store_ops,'rebaseline':_cmd_store_ops,
    'rewrite':_cmd_governance_ops,'replace':_cmd_governance_ops,'folder':_cmd_governance_ops,'folders':_cmd_governance_ops,'undo':_cmd_governance_ops,'retag':_cmd_governance_ops,
    'remap':_cmd_governance_ops,'promote':_cmd_governance_ops,
    'ingest':_cmd_ingest_ops,'export':_cmd_ingest_ops,'import':_cmd_ingest_ops,
    'ingest-scan':_cmd_ingest_ops,'ingest-skip':_cmd_ingest_ops,'source-sync':_cmd_ingest_ops,
    'job':_cmd_job,'eval':_cmd_misc,'doc':_cmd_misc,'proposals':_cmd_misc,'domains':_cmd_misc,'doctor':_cmd_misc,'stats':_cmd_misc,
    'recap':_cmd_misc,'query':_cmd_misc,'ask':_cmd_misc,'capture-finalize':_cmd_misc,
}
if __name__=='__main__':raise SystemExit(main())
