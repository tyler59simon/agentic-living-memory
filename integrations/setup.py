"""Native adapter setup: one direct, journaled write per harness home (undo OPERATION reverses it). Never changes sandbox or trust policies."""
from __future__ import annotations
import argparse,difflib,hashlib,json,os,re,shlex,shutil,sys,uuid
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core.common import retry_sharing
from core.repository import read_json,canonical_json,digest
from core.governance import commit
from core.instructions import BLOCK,INSTRUCTION_FILE,WRITING_BLOCK,WRITING_STYLE,harness_home,instruction_block as _block,merge_block,merge_writing,writing_state
ROOT=Path(__file__).resolve().parents[1]
EVENTS={'SessionStart':'session-start','UserPromptSubmit':'user-prompt','SubagentStart':'subagent-start','PreToolUse':'pre-tool-use','Stop':'stop','PreCompact':'pre-compact'}
# Tools that can write files or run the memory script need the guard. Read, Glob, Grep and subagent spawns
# (Agent, formerly Task) come for codebase maps; hooks/claude_hooks.py answers repeat reads from core/hookfast.py.
# Tools of the optional alm-write MCP server need the hook too: it refuses subagents and adds the session (MCP-1 stage 2).
PRE_TOOL_MATCHER='Write|Edit|MultiEdit|NotebookEdit|Bash|PowerShell|Read|Glob|Grep|Agent|Task|mcp__alm-write__.*'

CONFIG={'claude':'settings.json','codex':'hooks.json','copilot':'hooks/agentic-living-memory.json','factory':'hooks.json','antigravity':'hooks.json'}
ANTIGRAVITY_GROUP='agentic-living-memory'
ANTIGRAVITY_OWNERSHIP='.living-memory-antigravity-ownership.json'
# Claude and Codex nest the event map under "hooks"; Factory's hooks.json is the event map itself.
NESTED={'claude','codex'}

# Claude Code's system folder for managed-settings.json and managed-settings.d/ (code.claude.com/docs/en/managed-settings).
MANAGED_DIR=Path(r'C:\Program Files\ClaudeCode') if os.name=='nt' else Path('/Library/Application Support/ClaudeCode') if sys.platform=='darwin' else Path('/etc/claude-code')

def _script(harness,root=None):return Path(root or ROOT)/'hooks'/(harness+'_hooks.py')

def _registry_policies():
    """(label, text) for the Claude Code policy JSON in the HKLM and HKCU registry, on Windows."""
    if os.name!='nt':return
    import winreg
    for hive,name in ((winreg.HKEY_LOCAL_MACHINE,'HKLM'),(winreg.HKEY_CURRENT_USER,'HKCU')):
        try:
            with winreg.OpenKey(hive,r'SOFTWARE\Policies\ClaudeCode') as key:value,kind=winreg.QueryValueEx(key,'Settings')
        except OSError:continue
        if kind in (winreg.REG_SZ,winreg.REG_EXPAND_SZ):yield name+r'\SOFTWARE\Policies\ClaudeCode\Settings',value

def _managed_policies():
    """(label, settings) for each local Claude Code managed settings source that holds a JSON object. Missing,
    unreadable and invalid sources are skipped. Server-managed settings have no documented local file, so they are not seen."""
    files=[MANAGED_DIR/'managed-settings.json']
    try:files+=sorted((MANAGED_DIR/'managed-settings.d').glob('*.json'))
    except OSError:pass
    texts=[]
    for path in files:
        try:texts.append((str(path),path.read_text(encoding='utf-8-sig')))
        except (OSError,UnicodeError):pass
    for label,text in texts+list(_registry_policies()):
        try:value=json.loads(text)
        except ValueError:continue
        if isinstance(value,dict):yield label,value

def _managed_hooks_lock():
    """Managed sources that set allowManagedHooksOnly, under which Claude Code skips the hooks in ~/.claude/settings.json."""
    return [label for label,policy in _managed_policies() if policy.get('allowManagedHooksOnly') is True]

def _hooks_disabled():
    """Managed sources that set disableAllHooks, under which Claude Code runs no hooks at all."""
    return [label for label,policy in _managed_policies() if policy.get('disableAllHooks') is True]

OWNERSHIP='.living-memory-ownership.json'

def claude_mode(record,hookless=None,config=None):
    """(mode, forced, reasons) for Claude Code: 'hookless' or 'hooks'. --hookless (True) forces hookless mode and --no-hookless
    (False) clears it; otherwise a forced record stays, and a setting that switches the hooks off (managed allowManagedHooksOnly
    or disableAllHooks, or the user's own disableAllHooks) turns hookless mode on. Server-managed settings are not seen."""
    if hookless is True:return 'hookless',True,['--hookless was given']
    if hookless is False:return 'hooks',False,[]
    if isinstance(record,dict) and record.get('mode')=='hookless' and record.get('forced'):return 'hookless',True,['--hookless was given before']
    reasons=[f'allowManagedHooksOnly is true in managed settings ({label})' for label in _managed_hooks_lock()]
    reasons+=[f'disableAllHooks is true in managed settings ({label})' for label in _hooks_disabled()]
    if isinstance(config,dict) and config.get('disableAllHooks') is True:reasons.append('disableAllHooks is true in your settings.json')
    return ('hookless' if reasons else 'hooks'),False,reasons

def store_rules(store):
    """Claude Code permission rules that refuse Edit (which covers Write and shell redirects) inside the store: in hookless
    mode they stand in for the PreToolUse guard. A store under the home folder is named from ~/, any other as //absolute."""
    store=Path(store).resolve()
    try:text='~/'+store.relative_to(Path.home().resolve()).as_posix()
    except ValueError:
        posix=store.as_posix()
        drive=re.match(r'([A-Za-z]):(/.*)',posix)
        text='//'+drive[1].lower()+drive[2] if drive else '/'+posix
    return [f'Edit({text}/**)']

# The commands hookless mode allows without a prompt (the user's choice of 2026-12-31): reads, everyday saves and the receipt that
# says nothing was durable. Delete, merge, retag, replace, import and paid commands keep their prompt. core/hookless.py guard checks the arguments.
ALLOW_VERBS=('start','search','read','ask','open','log','help','capture','update','confirm','check','resolve','capture-finalize')

def allow_rules(store):
    """Claude Code permission rules that let ALLOW_VERBS run without a prompt, or [] when CMD is not the bare `alm` launcher."""
    from core.runtime import command
    cmd=command(store)
    if not cmd.startswith('alm '):return []
    return [f'{shell}({cmd} {verb}{rest})' for shell in ('Bash','PowerShell') for verb in ALLOW_VERBS for rest in ('',' *')]

def _claude_allow(config,previous,wanted):
    """_claude_permissions for the allow rules. A rule the user took out of settings.json stays out, and stays recorded."""
    perms=config.get('permissions')
    now=(perms.get('allow') if isinstance(perms,dict) else None) or []
    refused=[r for r in wanted if r in previous and r not in now]
    config,added=_claude_permissions(config,previous,[r for r in wanted if r not in refused],'allow')
    return config,added+refused

def _claude_permissions(config,previous,wanted,kind='deny'):
    """(settings.json with the rules of this kind that this setup added before taken out and wanted put in, the rules this setup owns now).
    A rule the user already had stays theirs: it is neither recorded nor removed later."""
    if not isinstance(config.get('permissions',{}),dict):return config,[]
    perms=dict(config.get('permissions') or {})
    rules=[r for r in perms.get(kind) or [] if r not in previous]
    added=[r for r in wanted if r not in rules]
    rules+=added
    if rules:perms[kind]=rules
    else:perms.pop(kind,None)
    out={k:v for k,v in config.items() if k!='permissions'}
    if perms:out['permissions']=perms
    return out,added

def _legacy_script(harness):
    """Where releases before the harness-neutral install put this adapter (CODEX_HOME/agentic-living-memory)."""
    return Path(os.environ.get('CODEX_HOME',Path.home()/'.codex')).expanduser()/'agentic-living-memory'/'hooks'/(harness+'_hooks.py')

def _copies():
    """Folders this package may have been wired from: this copy, the installed copy, and the source checkout this copy was installed from."""
    found=[ROOT]
    try:
        import install
        found.append(install.INSTALL_DIR)
    except Exception:pass   # no install.py beside this copy: nothing more to know
    try:recorded=read_json(ROOT/'.core-ownership-v1.json',{}).get('source')
    except (ValueError,AttributeError):recorded=None   # an unreadable record: this copy was not installed by install.py
    return found+([Path(recorded)] if isinstance(recorded,str) and recorded else [])

def _runs(text,script):
    """True when text runs this script: path case and, on Windows, slash direction are ignored, and the path must end at a quote, whitespace or the end (not claude_hooks.py.bak)."""
    text,script=os.path.normcase(text),os.path.normcase(str(script));start=text.find(script)
    while start>=0:
        end=start+len(script)
        if end==len(text) or text[end] in '"\' \t\r\n':return True
        start=text.find(script,start+1)
    return False

def _ours(handler,harness):
    """A handler this package manages: it runs our adapter script from this copy, the installed copy, its source checkout or the legacy location."""
    if not isinstance(handler,dict):return False
    text=' '.join([str(handler.get(key,'')) for key in ('command','commandWindows','bash','powershell')]+[str(a) for a in handler.get('args',[]) or []])
    if any(_runs(text,marker) for marker in [c/'hooks'/(harness+'_hooks.py') for c in _copies()]+[_legacy_script(harness)]):return True
    # The old Codex installer recognised its handlers by these two names (its Windows command may be encoded).
    return harness=='codex' and 'agentic-living-memory' in text and any(_runs(text,lead+'codex_hooks.py') for lead in ('/','\\',' ','"',"'"))   # the whole file name: not my_codex_hooks.py

def _events(config,harness):return config.get('hooks',{}) if harness in NESTED else config

def _copilot_file(config):
    """A Copilot hooks file: an object of version 1 (the one Copilot documents) whose hooks, if any, map each event to a list of handlers."""
    events=config.get('hooks',{}) if isinstance(config,dict) else None
    version=config.get('version',1) if isinstance(config,dict) else None
    return isinstance(events,dict) and version==1 and not isinstance(version,bool) and all(isinstance(handlers,list) for handlers in events.values())

def managed_handlers(config,harness):
    if harness=='antigravity':
        return {ANTIGRAVITY_GROUP:config[ANTIGRAVITY_GROUP]} if isinstance(config,dict) and ANTIGRAVITY_GROUP in config else {}
    if harness=='copilot':   # Copilot lists handlers under each event directly, with no groups
        events=config.get('hooks',{}) if _copilot_file(config) else {}
        return {event:[h for h in handlers if _ours(h,harness)] for event,handlers in events.items() if any(_ours(h,harness) for h in handlers)}
    events=_events(config,harness)
    return {event:[{**group,'hooks':[h for h in group.get('hooks',[]) if _ours(h,harness)]} for group in groups if any(_ours(h,harness) for h in group.get('hooks',[]))] for event,groups in events.items() if isinstance(groups,list) and any(isinstance(group,dict) and any(_ours(h,harness) for h in group.get('hooks',[])) for group in groups)}

def _plain_path(path):
    """True when a program path can sit unquoted in both PowerShell and cmd.exe: no whitespace and no shell syntax characters."""
    return bool(path) and not re.search(r"""[\s"'`$%&|<>()^;,{}\[\]@#!]""",path)

def _short_path(path):
    """The Windows 8.3 short form of a path, or None when the call fails. A volume without 8.3 names returns the long path unchanged."""
    try:
        import ctypes
        buffer=ctypes.create_unicode_buffer(32768)
        size=ctypes.windll.kernel32.GetShortPathNameW(str(path),buffer,len(buffer))
        return buffer.value if 0<size<len(buffer) else None
    except (AttributeError,OSError):return None

def hook_command(script,action):
    """A Codex command handler. On Windows Codex runs commandWindows through a shell that is not pinned down (PowerShell or
    cmd.exe), and a quoted executable alone is a string expression in PowerShell, so the program must be a bare path without
    spaces: the py launcher, else this interpreter, else its 8.3 short path. Only when none of them qualifies does it fall
    back to an encoded PowerShell command, which EDR tools may flag (setup warns)."""
    bad='"$`'+('%' if os.name=='nt' else '')
    if any(c in str(script) for c in bad):raise ValueError(f'The hook script path {script} contains one of {" ".join(bad)}, which no quoting makes safe in both PowerShell and cmd.exe. Install Living Memory in a folder without them.')
    script_arg=f'"{script}"'
    if os.name=='nt':
        launcher=shutil.which('py');tail=f'-X utf8 {script_arg} {action}'
        if _plain_path(launcher):windows=f'{launcher} -{sys.version_info.major}.{sys.version_info.minor} {tail}'
        else:
            program=next((p for p in (sys.executable,_short_path(sys.executable)) if _plain_path(p)),None)
            if program:windows=f'{program} {tail}'
            else:
                import base64
                expression='& "'+str(sys.executable).replace('"','`"')+'" '+tail
                windows='powershell.exe -NoProfile -NonInteractive -EncodedCommand '+base64.b64encode(expression.encode('utf-16-le')).decode('ascii')
        return {'type':'command','command':f'python3 {script_arg} {action}','commandWindows':windows}
    return {'type':'command','command':f'"{sys.executable}" {script_arg} {action}'}

def codex_groups(script):
    def handler(action,status,limit=None):
        item={**hook_command(script,action),'statusMessage':status,'timeout':30}
        if limit is not None:item['additionalContextLimit']=limit
        return item
    return {'SessionStart':[{'matcher':'startup|resume|clear|compact|fork','hooks':[handler('session-start','Loading project memory',9000)]}],
            'UserPromptSubmit':[{'hooks':[handler('user-prompt','Searching project memory',9000)]}],
            'SubagentStart':[{'hooks':[handler('subagent-start','Applying memory access rules',1000)]}],
            'PreToolUse':[{'hooks':[handler('pre-tool-use','Checking protected memory paths')]}],
            'Stop':[{'hooks':[handler('stop','Checking durable capture completion')]}],
            'PreCompact':[{'hooks':[handler('pre-compact','Recording the memory handoff')]}],
            # Starts the backup and pruning worker; Codex gives SessionEnd at most 3 seconds, so vault sync stays at SessionStart.
            'SessionEnd':[{'hooks':[{**hook_command(script,'session-end'),'timeout':3}]}]}

def hooks(harness,root=None):
    """The handlers setup writes for a harness. root is the package copy they run (default: this copy); install.py passes
    the installed copy to tell which harnesses an update would rewire."""
    script=_script(harness,root)
    if harness=='antigravity':
        from hooks.antigravity_hooks import EVENTS as ANTIGRAVITY_EVENTS, TOOLS
        if os.name=='nt':
            for path in (sys.executable,str(script)):
                if any(char in path for char in ('"', '%', '!', '\r', '\n')):
                    raise ValueError(f'Antigravity CLI cannot safely quote the hook path {path}')
            command=f'"{sys.executable}" -X utf8 "{script}"'
        else:
            command=f'{shlex.quote(sys.executable)} -X utf8 {shlex.quote(str(script))}'
        events={}
        for event in ANTIGRAVITY_EVENTS:
            handlers=[{'type':'command','command':f'{command} {event}','timeout':30}]
            events[event]=[{'matcher':'|'.join(TOOLS),'hooks':handlers}] if event=='PreToolUse' else handlers
        return {ANTIGRAVITY_GROUP:events}
    if harness=='codex':return codex_groups(script)
    if harness=='copilot':
        # preCompact is notification-only in Copilot: it records the compaction, and the next prompt carries the handoff.
        mapped={'sessionStart':'sessionStart','userPromptTransformed':'userPromptTransformed','subagentStart':'subagentStart','preToolUse':'preToolUse','agentStop':'agentStop','preCompact':'preCompact','sessionEnd':'sessionEnd'}
        return {'version':1,'hooks':{event:[{'type':'command','bash':f'"{sys.executable}" "{script}" {action}','powershell':f'& "{sys.executable}" "{script}" {action}','timeoutSec':15}] for event,action in mapped.items()}}
    groups={}
    for event,action in EVENTS.items():
        if harness=='factory' and event=='SubagentStart':continue  # Factory has no SubagentStart event.
        # Factory shows PreCompact stdout only in transcript views and cannot block on it, so the hook would add nothing;
        # its SessionStart(source=compact) still delivers the handoff.
        if harness=='factory' and event=='PreCompact':continue
        if harness=='claude':
            # Exec form runs without a shell, so it works with or without Git Bash on Windows.
            handler={'type':'command','command':sys.executable,'args':[str(script),action],'timeout':15}
        else:
            # Factory documents only shell-form command strings.
            handler={'type':'command','command':f'"{sys.executable}" "{script}" {action}','timeout':15}
        group={'hooks':[handler]}
        if event=='PreToolUse':group={'matcher':PRE_TOOL_MATCHER,**group}
        groups[event]=[group]
    # Claude Code's session end syncs managed Obsidian vaults (a no-op without one), takes a backup when one is due and prunes old
    # journals; Factory's only starts the backup and pruning worker (core/runtime.py).
    if harness=='claude':groups['SessionEnd']=[{'hooks':[{'type':'command','command':sys.executable,'args':[str(script),'session-end'],'timeout':60}]}]
    else:groups['SessionEnd']=[{'hooks':[{'type':'command','command':f'"{sys.executable}" "{script}" session-end','timeout':15}]}]
    return groups

def instruction_block(harness,enable_hooks,root=None,mode='hooks'):
    # Hooked harnesses get the machine-independent static protocol; instructions-only Factory needs the script path.
    return _block(harness,enable_hooks,f'"{sys.executable}" "{Path(root or ROOT)/"living_memory.py"}"',mode=mode)

def pretty(value):return json.dumps(value,indent=2,ensure_ascii=False)+'\n'

def _diff(name,edited,managed):
    """A unified diff from the edited text to what this package would write."""
    return '\n'.join(difflib.unified_diff(edited.splitlines(),managed.splitlines(),'edited '+name,'managed '+name,lineterm=''))

def _refuse(what,path,harness,uninstall):
    flag='--uninstall' if uninstall else '--hooks';script=ROOT/'integrations'/'setup.py'   # outside the f-string: nested quotes need Python 3.12
    raise ValueError(f'{what} preserved: {path} was edited. Run "{sys.executable}" "{script}" {harness} {flag} --adopt to take ownership (it prints the difference it replaced), or undo the edit and run it without --adopt')

def _reader(home):
    """Read files under home once each and record the digest of the bytes read, so the write refuses a file changed after this read."""
    read_set={}
    def read(rel):
        try:data=retry_sharing(lambda:(home/rel).read_bytes())
        except FileNotFoundError:data=None
        read_set[rel]=digest(data);return data
    def read_config(rel,default):
        """read_json() on the bytes read: the same default and the same error."""
        try:
            data=read(rel)
            return default if data is None else json.loads(data.decode('utf-8-sig'))
        except (OSError,UnicodeError,json.JSONDecodeError) as exc:raise ValueError(f'Invalid or unreadable configuration preserved: {home/rel}') from exc
    return read,read_config,read_set

def _write(home,harness,changes,uninstall,summary,read_set):
    """One journaled write in the harness home; its `s-HARNESS-` operation ID is what undo takes."""
    for rel in changes:   # refused by the journal as well, but with a message about the store
        if (Path(home)/rel).is_symlink():raise ValueError(f'{Path(home)/rel} is a symbolic link, and setup does not write through one; replace it with a regular file, then run setup again')
    receipt=commit(home,changes,harness+'_uninstall' if uninstall else harness+'_setup',summary=summary,guards={'read_set':read_set},
                   operation_id=f's-{harness}-{uuid.uuid4().hex}')
    home=Path(home).resolve()
    if home!=Path(harness_home(harness)).expanduser().resolve():   # undo looks only in the configured home; name this one
        receipt['undo']=f'--root {_quote(str(home))} undo {receipt["operation_id"]}'
    return receipt

def _writing(text,owned,uninstall,adopt,instruction,adopted):
    """(text, owned, warning): the instruction file with the current Writing style block (core/instructions.py
    WRITING_STYLE), whether this package owns the block after the write, and a warning when an edited block was kept.
    An edited block never stops the rest of the setup: it is kept unless --adopt, which replaces it and prints the diff."""
    if uninstall:return text,False,None   # uninstall keeps the block and never parses it
    state=writing_state(text,owned)
    merged,ours=merge_writing(text,owned,uninstall,adopt)
    if state in ('edited','unmarked','overlap'):
        if adopt:
            found=WRITING_BLOCK.findall(text)
            adopted[instruction+' (Writing style)']=(found[0],WRITING_STYLE) if found else (text,merged)
        elif state=='overlap':
            return merged,False,(f'The Writing style markers in {instruction} enclose the Living Memory block, so setup kept them; '
                                 'move one marker so the blocks do not overlap')
        else:
            return merged,False,(f'The Writing style section in {instruction} was edited, so setup kept it; run setup again with --adopt '
                                 'to replace it with the current rules (it prints the difference)')
    return merged,ours,None

def _quote(text):
    """Double quotes as before; a path with $, a backtick or a double quote, or on POSIX a backslash (double quotes collapse
    a doubled one), gets single quotes, which PowerShell and POSIX shells read literally (an apostrophe is then doubled for
    PowerShell or closed and escaped for POSIX shells)."""
    if not any(c in text for c in '$`"'+('' if os.name=='nt' else '\\')):return f'"{text}"'
    return "'"+text.replace("'","''" if os.name=='nt' else "'\\''")+"'"

def _antigravity(home,uninstall,adopt):
    """Own one named hook group in Antigravity's shared config file and the managed block in its global GEMINI.md."""
    read,read_config,read_set=_reader(home)
    name=CONFIG['antigravity']
    current=read_config(name,{})
    state=read_config(ANTIGRAVITY_OWNERSHIP,{})
    if not isinstance(current,dict) or not isinstance(state,dict):
        raise ValueError(f'Invalid Antigravity hook configuration or ownership record preserved under {home}')
    previous=managed_handlers(current,'antigravity')
    wanted={} if uninstall else hooks('antigravity')
    summary={'harness':'antigravity','hooks':not uninstall,'package':str(ROOT),'interpreter':sys.executable,'sandbox':'unchanged','trust':'native user review required',
             'note':'Antigravity: wire format verified live with agy 1.5.15 on Windows; the CLI and App read GEMINI.md from this folder, the IDE does not.'}
    adopted={}
    if (previous or state) and digest(canonical_json(previous).encode())!=state.get('hooks_hash'):
        if not adopt:
            _refuse('Unknown or modified managed hook group',home/name,'antigravity',uninstall)
        adopted[name]=(pretty(previous),pretty(wanted))
    instruction=INSTRUCTION_FILE['antigravity'];data=read(instruction)
    original=data.decode('utf-8').replace('\r\n','\n').replace('\r','\n') if data is not None else ''
    block=instruction_block('antigravity',True)
    owned_hash=state.get('instruction_hash')
    found=BLOCK.findall(original)
    if len(found)==1 and digest(found[0].encode())!=owned_hash:
        if not adopt:_refuse('Unknown or modified managed instructions',home/instruction,'antigravity',uninstall)
        adopted[instruction]=(found[0],'' if uninstall else block);owned_hash=digest(found[0].encode())
    text=merge_block(original,block,owned_hash,digest,uninstall)
    text,writing,warning=_writing(text,state.get('writing_hash'),uninstall,adopt,instruction,adopted)
    if warning:summary['warning']=warning
    if adopted:summary['adopt']={path:_diff(path,*texts) for path,texts in adopted.items()}
    updated={k:v for k,v in current.items() if k!=ANTIGRAVITY_GROUP}
    updated.update(wanted)
    record={'hooks_hash':digest(canonical_json(wanted).encode()),'instruction_hash':digest(block.encode())}
    if writing:record['writing_hash']=digest(WRITING_STYLE.encode())
    changes={ANTIGRAVITY_OWNERSHIP:None if uninstall else canonical_json(record)}
    if wanted or previous:
        changes[name]=pretty(updated)
    if data is not None or not uninstall:
        # A GEMINI.md that held only the block is removed with it.
        changes[instruction]=None if uninstall and not text.strip() else text
    return _write(home,'antigravity',changes,uninstall,summary,read_set)

def setup(harness,home=None,enable_hooks=False,uninstall=False,adopt=False,hookless=None,store=None):
    """hookless (Claude Code): True forces hookless mode, False clears it, None decides from the settings (claude_mode).
    store: the memory store whose bound folders hookless mode links (core/hookless.py); without it no project file changes."""
    if harness not in CONFIG:raise ValueError('Unknown harness')
    home=Path(home or harness_home(harness)).expanduser().resolve();home.mkdir(parents=True,exist_ok=True)
    if harness=='antigravity':return _antigravity(home,uninstall,adopt)
    read,read_config,read_set=_reader(home)
    state=read_config(OWNERSHIP,{'files':{},'instruction_hash':None})
    mode,forced,reasons='hooks',False,[]
    if harness=='claude' and not uninstall:mode,forced,reasons=claude_mode(state,hookless,read_config(CONFIG['claude'],{}))
    instruction=INSTRUCTION_FILE[harness]
    path=home/instruction;data=read(instruction)
    original=data.decode('utf-8').replace('\r\n','\n').replace('\r','\n') if data is not None else ''   # as read_text() did
    block=instruction_block(harness,enable_hooks,mode=mode)
    owned_hash=state.get('instruction_hash');adopted={};edited=None
    found=BLOCK.findall(original)
    if len(found)==1 and digest(found[0].encode())!=owned_hash:
        if not adopt:_refuse('Unknown or modified managed instructions',path,harness,uninstall)
        adopted[instruction]=(found[0],'' if uninstall else block);owned_hash=digest(found[0].encode())
    text=merge_block(original,block,owned_hash,digest,uninstall)
    text,writing,writing_warning=_writing(text,state.get('writing_hash'),uninstall,adopt,instruction,adopted)
    changes={instruction:text};owned=dict(state.get('files',{}));config_name=CONFIG[harness]
    config_path=home/config_name
    if harness!='factory' or enable_hooks or config_name in owned:
        current=read_config(config_name,{})
        owned_handlers=state.get('handlers',{}).get(config_name)
        if owned_handlers is not None:
            if digest(canonical_json(managed_handlers(current,harness)).encode())!=owned_handlers:
                if not adopt:_refuse('Modified managed handlers',config_path,harness,uninstall)
                edited=pretty(managed_handlers(current,harness))
        elif config_name in owned and digest(canonical_json(current).encode())!=owned[config_name]:
            if not adopt:_refuse('Modified managed hook configuration',config_path,harness,uninstall)
            edited=pretty(managed_handlers(current,harness) if harness=='copilot' else current)   # Copilot keeps the user's hooks, so the diff is ours only
        generated=hooks(harness)
        if harness=='copilot':
            # Our handlers are replaced and every other hook and key is kept; uninstall deletes the file only when nothing else is in it.
            if current and not _copilot_file(current):raise ValueError('Unknown existing Copilot file preserved')
            # A file that still matches a whole-file record from an older build is all ours, even handlers this copy no longer
            # recognises (a checkout that moved since), so it is replaced whole.
            whole=owned_handlers is None and config_name in owned and digest(canonical_json(current).encode())==owned[config_name]
            events=dict(current.get('hooks',{})) if current and not whole else {}
            for event in list(events)+[e for e in generated['hooks'] if e not in events]:
                kept=[h for h in events.get(event,[]) if not _ours(h,harness)]
                if not uninstall:kept+=generated['hooks'].get(event,[])
                if kept:events[event]=kept
                else:events.pop(event,None)
            updated={'version':generated['version'],**(current or {}),'hooks':events}
            if uninstall and not events and set(updated)<={'version','hooks'}:updated=None
        else:
            updated=dict(current);events=dict(_events(updated,harness))
            for event in sorted(set(generated)|set(EVENTS)):
                kept=[]
                for group in events.get(event,[]):
                    handlers=[h for h in group.get('hooks',[]) if not _ours(h,harness)]
                    if handlers:kept.append({**group,'hooks':handlers})
                if not uninstall and mode=='hooks':kept+=generated.get(event,[])   # hookless mode: Claude Code would not run them
                if kept:events[event]=kept
                else:events.pop(event,None)
            if harness in NESTED:updated['hooks']=events
            else:updated=events
            if harness=='codex' and not uninstall:updated.setdefault('description','Codex user-level lifecycle hooks.')
            if harness=='claude':
                # Hookless mode's stand-in for the PreToolUse guard: deny rules on the store. Only rules this setup added are recorded and removed.
                updated,rules=_claude_permissions(updated,state.get('permissions') or [],_store_rules(store) if mode=='hookless' and not uninstall else [])
                # In place of the hook's automatic approval: allow rules for reads and everyday saves.
                updated,allowed=_claude_allow(updated,state.get('allow') or [],_store_rules(store,allow_rules) if mode=='hookless' and not uninstall else [])
        changes[config_name]=pretty(updated) if updated is not None else None
        if edited is not None:
            managed=pretty(managed_handlers(updated,harness)) if updated is not None else pretty({})
            adopted[config_name]=(edited,managed)
        if updated is not None:owned[config_name]=digest(canonical_json(updated).encode())
    handler_state=dict(state.get('handlers',{}))
    if config_name in changes and not uninstall:handler_state[config_name]=digest(canonical_json(managed_handlers(updated,harness)).encode())
    record={'schema':2,'files':owned,'handlers':handler_state,'instruction_hash':digest(block.encode())}
    if writing:record['writing_hash']=digest(WRITING_STYLE.encode())
    if mode=='hookless':record.update(mode='hookless',forced=forced,permissions=rules,allow=allowed)
    changes[OWNERSHIP]=None if uninstall else canonical_json(record)
    summary={'harness':harness,'hooks':(harness!='factory' or enable_hooks) and mode=='hooks','package':str(ROOT),'interpreter':sys.executable,'sandbox':'unchanged','trust':'native user review required'}
    if adopted:summary['adopt']={name:_diff(name,*texts) for name,texts in adopted.items()}
    if harness=='factory':summary['note']='Factory: hooks.json shape verified against docs; not exercised in a live Droid session.'
    if harness=='copilot':summary['note']='Copilot: event names verified against the CLI hooks reference; not exercised in a live session.'
    if harness=='codex':summary['note']='Codex: handlers carry status messages and context limits; handlers of the old CODEX_HOME/agentic-living-memory copy are replaced.'
    if harness=='codex' and not uninstall and any('-EncodedCommand' in h.get('commandWindows','') for groups in generated.values() for group in groups for h in group['hooks']):
        summary['warning']='No py launcher or space-free Python path is available, so the Windows hook commands use an encoded PowerShell command, which EDR tools may flag. Installing the py launcher or Python in a folder without spaces in its path avoids it.'
    if harness=='claude' and not uninstall:
        summary['mode']=mode
        if mode=='hookless':
            summary['warning']=('; '.join(reasons)+', so setup installed hookless mode and no hooks. A bound project imports its '
                                'Living Memory context through CLAUDE.local.md, and the agent runs `alm start` for each request, which recalls notes and reports unsaved work. '
                                +('' if allowed else 'The `alm` launcher is not first on PATH here, so setup added no allow rules and Claude Code can ask before each command; open a new terminal and run setup again. ')+
                                'docs/INTEGRATION.md, Managed Claude Code, has the details.')
    if writing_warning:summary['warning']=' '.join(w for w in (summary.get('warning'),writing_warning+'.') if w)
    receipt=_write(home,harness,changes,uninstall,summary,read_set)
    if harness=='claude' and store is not None:
        # The project links live in the user's folders, outside the journaled write: core/hookless.py writes and removes only its own block.
        from core import hookless as hookless_mode
        on=mode=='hookless' and not uninstall
        try:
            if on or hookless_mode.state(store).get('enabled') or hookless_mode.state(store).get('linked'):
                receipt['summary']['hookless']=hookless_mode.sync(store,on)
        except (OSError,ValueError,TimeoutError) as exc:
            receipt['summary']['hookless']={'error':str(exc)}
            receipt['summary']['warning']=' '.join(w for w in (receipt['summary'].get('warning'),f'The project links for hookless mode were not all written ({exc}); run setup again.') if w)
    return receipt

def _store_rules(store,rules=store_rules):
    """rules (store_rules or allow_rules) for the store hookless mode protects: the given one, else the configured one, else none (no store yet)."""
    try:
        if store is None:
            from core.storage import resolve_root
            store=resolve_root()[0]
        return rules(store)
    except (OSError,ValueError):return []

# MCP-1: the opt-in MCP servers. Only `setup.py HARNESS --mcp` writes or removes them; a plain setup never touches them.
# alm-read goes to every harness; alm-write only to Claude Code, the one harness shown to mark subagent calls in its hook payload.
MCP_NAME='alm-read'
MCP_WRITE='alm-write'
MCP_KINDS={'read':MCP_NAME,'write':MCP_WRITE}
# The MCP config file in each harness home, from each vendor's docs (checked 2026-12-02). Claude Code keeps user servers in
# ~/.claude.json, which it rewrites itself, so its entry goes through `claude mcp add-json` instead of a file write.
MCP_FILE={'codex':'config.toml','copilot':'mcp-config.json','factory':'mcp.json','antigravity':'mcp_config.json'}
MCP_OWNERSHIP='.living-memory-mcp-ownership.json'
MCP_BEGIN='# BEGIN agentic-living-memory MCP server (integrations/setup.py --mcp)'
MCP_END='# END agentic-living-memory MCP server'
# Either line ending: an editor may save config.toml with CRLF.
MCP_BLOCK=re.compile('^'+re.escape(MCP_BEGIN)+r'\r?\n.*?^'+re.escape(MCP_END)+r'(?:\r?\n)?',re.S|re.M)

def mcp_command(root=None,kind='read'):
    """The exec-form command line that starts alm-read (or alm-write): no shell, so paths with spaces need no quoting."""
    return [sys.executable,'-X','utf8',str(Path(root or ROOT)/'living_memory.py'),'mcp','--server',kind]

def mcp_entry(harness,root=None,kind='read'):
    command,*args=mcp_command(root,kind)
    if harness=='copilot':return {'type':'local','command':command,'args':args,'env':{},'tools':['*']}   # Copilot documents "local" for stdio
    if harness=='antigravity':return {'command':command,'args':args}   # agy documents no type field
    return {'type':'stdio','command':command,'args':args,'env':{}}

def _mcp_ours(entry,kind='read'):
    """True when an alm-read (alm-write) entry runs `living_memory.py mcp --server read` (write) from any copy (checkout, installed, older)."""
    args=entry.get('args') if isinstance(entry,dict) else None
    return isinstance(args,list) and len(args)>=4 and args[-3:]==['mcp','--server',kind] and isinstance(args[-4],str) and re.split(r'[\\/]',args[-4])[-1]=='living_memory.py'

def _claude_json(home):
    """Where Claude Code keeps user-scope MCP servers: .claude.json in CLAUDE_CONFIG_DIR when that is set, else in the user's home."""
    home=Path(home).resolve()
    return home/'.claude.json' if home!=(Path.home()/'.claude').resolve() else Path.home()/'.claude.json'

def mcp_registered(harness,home=None,name=MCP_NAME):
    """The alm-read (or the named) entry a harness has registered, read without changing anything; None when there is none or the file cannot be read."""
    home=Path(home or harness_home(harness)).expanduser()
    try:
        if harness=='claude':servers=json.loads(_claude_json(home).read_text(encoding='utf-8-sig')).get('mcpServers',{})
        elif harness=='codex':
            import tomllib
            servers=tomllib.loads((home/MCP_FILE['codex']).read_text(encoding='utf-8-sig')).get('mcp_servers',{})
        else:servers=json.loads((home/MCP_FILE[harness]).read_text(encoding='utf-8-sig')).get('mcpServers',{})
    except (OSError,ValueError,AttributeError):return None
    return servers.get(name) if isinstance(servers,dict) else None

def _mcp_refuse(path,harness,uninstall,name=MCP_NAME):
    script=ROOT/'integrations'/'setup.py'
    raise ValueError(f'{name} preserved: {path} holds an {name} MCP server this setup did not write, or one that was edited. Run "{sys.executable}" "{script}" {harness} --mcp'
                     +(' --uninstall' if uninstall else '')+' --adopt to take it over, or rename that server')

def claude_guards_mcp_write(home):
    """True when Claude Code's settings.json in home runs this package's PreToolUse hook on every alm-write tool, and no setting
    stops Claude Code from running it (disableAllHooks there or in managed settings, managed allowManagedHooksOnly). Without it
    the server refuses every write (no session), and subagents would not be refused, so setup does not register alm-write."""
    from core.runtime import MCP_WRITE_TOOLS
    try:config=json.loads((Path(home)/CONFIG['claude']).read_text(encoding='utf-8-sig'))
    except (OSError,ValueError):return False
    if not isinstance(config,dict) or config.get('disableAllHooks') is True or _hooks_disabled() or _managed_hooks_lock():return False
    groups=_events(config,'claude').get('PreToolUse') if isinstance(_events(config,'claude'),dict) else None
    covered=set()
    for group in groups if isinstance(groups,list) else []:
        if not isinstance(group,dict) or not any(_ours(h,'claude') and 'pre-tool-use' in (h.get('args') or []) for h in group.get('hooks') or []):continue
        try:covered|={t for t in MCP_WRITE_TOOLS if re.fullmatch(f"(?:{group.get('matcher') or '.*'})",'mcp__alm-write__'+t)}
        except re.error:continue
    return covered==MCP_WRITE_TOOLS

def _toml_string(text):
    """A TOML basic string. JSON escapes with ensure_ascii off: TOML refuses the \\u surrogate pairs ensure_ascii writes for characters outside the BMP."""
    return json.dumps(text,ensure_ascii=False)

def _codex_mcp(text,uninstall,owned,adopt,path):
    """config.toml with the managed alm-read block put in, replaced or taken out; (new text, block). Bytes outside the block are kept,
    and the parsed settings other than alm-read must come out equal, or nothing is written."""
    import tomllib
    def parse(value):
        try:return tomllib.loads(value)
        except tomllib.TOMLDecodeError as exc:raise ValueError(f'Invalid TOML preserved: {path} ({exc})') from exc
    def others(data):
        servers={k:v for k,v in data.get('mcp_servers',{}).items() if k!=MCP_NAME}
        return {**{k:v for k,v in data.items() if k!='mcp_servers'},**({'mcp_servers':servers} if servers else {})}
    found=list(MCP_BLOCK.finditer(text))
    if len(found)>1:raise ValueError(f'More than one managed {MCP_NAME} block preserved in {path}; remove the extra one')
    if found and digest(found[0].group(0).replace('\r\n','\n').encode())!=owned and not adopt:_mcp_refuse(path,'codex',uninstall)
    if MCP_NAME in parse(MCP_BLOCK.sub('',text)).get('mcp_servers',{}):
        if not adopt:_mcp_refuse(path,'codex',uninstall)
        raise ValueError(f'{path} defines mcp_servers.{MCP_NAME} outside the managed block, which setup does not edit; remove that table by hand, then run setup again')
    before=others(parse(text))
    command,*args=mcp_command()
    nl='\r\n' if '\r\n' in text else '\n'
    block='' if uninstall else nl.join([MCP_BEGIN,f'[mcp_servers.{MCP_NAME}]',f'command = {_toml_string(command)}',
                                        'args = ['+', '.join(_toml_string(a) for a in args)+']',MCP_END])+nl
    if found:updated=text[:found[0].start()]+block+text[found[0].end():]
    elif block:
        lead=text if not text or text.endswith('\n') else text+nl
        updated=lead+(nl if lead.strip() else '')+block
    else:updated=text
    after=parse(updated)
    if others(after)!=before:
        raise ValueError(f'{path}: a setting below the managed {MCP_NAME} block belongs to its table; give it its own table header, then run setup again')
    if block and after.get('mcp_servers',{}).get(MCP_NAME)!={'command':command,'args':args}:
        raise ValueError(f'{path} already defines keys under mcp_servers.{MCP_NAME}')
    return updated,block

def _claude_cli(args,env=None):
    """(exit code, output) of one `claude` CLI call, or (None, why) when it cannot run; tests replace it."""
    import subprocess
    exe=shutil.which('claude')
    if not exe:return None,'the claude CLI is not on PATH'
    try:done=subprocess.run([exe,*args],capture_output=True,text=True,encoding='utf-8',errors='replace',env=env,timeout=60)
    except (OSError,subprocess.SubprocessError) as exc:return None,str(exc)
    return done.returncode,(done.stdout+done.stderr).strip()

def _claude_mcp(home,uninstall,adopt,kind='read'):
    """Register or remove alm-read (or alm-write) through `claude mcp`, which applies managed MCP policy (allowedMcpServers,
    deniedMcpServers, managed-mcp.json) itself. The JSON goes as an argument: Claude Code refuses add-json from stdin inside a
    session. An entry setup did not write is refused before anything changes; a refused add puts the previous entry back."""
    name=MCP_KINDS[kind]
    env=dict(os.environ)
    # `claude mcp` must edit the profile this setup reads (_claude_json): an inherited CLAUDE_CONFIG_DIR would send the default
    # ~/.claude home's entry to another profile.
    if Path(home).resolve()!=(Path.home()/'.claude').resolve():env['CLAUDE_CONFIG_DIR']=str(home)
    else:env.pop('CLAUDE_CONFIG_DIR',None)
    existing=mcp_registered('claude',home,name)
    wanted=mcp_entry('claude',kind=kind)
    summary={'harness':'claude','mcp':name,'installed':not uninstall,'config':str(_claude_json(home)),'command':mcp_command(kind=kind)}
    manual=f'claude mcp remove {name} --scope user' if uninstall else f'claude mcp add --scope user {name} -- '+' '.join(_quote(a) for a in mcp_command(kind=kind))
    def skipped(why):return {'ok':False,'status':'skipped','summary':dict(summary,warning=f'Claude Code skipped {name}: {why}. To do it by hand: {manual}')}
    if existing is not None and not _mcp_ours(existing,kind) and not adopt:_mcp_refuse(_claude_json(home),'claude',uninstall,name)
    if uninstall and existing is None:return {'ok':True,'status':'absent','summary':summary}
    if not uninstall and existing==wanted:return {'ok':True,'status':'current','summary':summary}
    if existing is not None:
        code,output=_claude_cli(['mcp','remove',name,'--scope','user'],env=env)
        if code is None:return skipped(output)
        if code!=0:raise ValueError(f'claude mcp remove {name} failed: {output}')
    if uninstall:return {'ok':True,'status':'removed','summary':summary}
    code,output=_claude_cli(['mcp','add-json','--scope','user',name,json.dumps(wanted)],env=env)
    if code!=0:
        if existing is not None:_claude_cli(['mcp','add-json','--scope','user',name,json.dumps(existing)],env=env)   # put the previous entry back
        if code is None:return skipped(output)
        return {'ok':False,'status':'skipped','summary':dict(summary,warning=f'Claude Code refused {name} ({output}); managed MCP policy may block it. Living Memory keeps working through hooks and the alm command.')}
    return {'ok':True,'status':'installed','summary':summary}

def _claude_servers(home,uninstall,adopt):
    """alm-read, then alm-write, in Claude Code. The result is alm-read's, with alm-write's under 'write' and its warning added.
    alm-write is registered only while the hook that guards it is wired; removal takes both out."""
    existing=mcp_registered('claude',home,MCP_WRITE)
    if existing is not None and not _mcp_ours(existing,'write') and not adopt:_mcp_refuse(_claude_json(home),'claude',uninstall,MCP_WRITE)   # before alm-read changes
    result=_claude_mcp(home,uninstall,adopt)
    if uninstall or claude_guards_mcp_write(home):write=_claude_mcp(home,uninstall,adopt,'write')
    else:
        script=ROOT/'integrations'/'setup.py'
        write={'ok':False,'status':'skipped','summary':{'harness':'claude','mcp':MCP_WRITE,'installed':False,
               'warning':f'{MCP_WRITE} skipped: the Living Memory PreToolUse hook in {Path(home)/CONFIG["claude"]} does not cover alm-write tools yet. '
                         f'Run "{sys.executable}" "{script}" claude --hooks, then this command again.'}}
    result['write']={'status':write['status'],**({'warning':write['summary']['warning']} if write['summary'].get('warning') else {})}
    if write['summary'].get('warning'):
        result['summary']['warning']=' '.join(w for w in (result['summary'].get('warning'),write['summary']['warning']) if w)
    return result

def setup_mcp(harness,home=None,uninstall=False,adopt=False):
    """Add or remove the optional MCP servers in one harness: alm-read everywhere, alm-write in Claude Code. Every other server
    and key in the file is kept."""
    if harness not in CONFIG:raise ValueError('Unknown harness')
    home=Path(home or harness_home(harness)).expanduser().resolve()
    if harness=='claude':return _claude_servers(home,uninstall,adopt)
    home.mkdir(parents=True,exist_ok=True)
    read,read_config,read_set=_reader(home)
    name=MCP_FILE[harness];path=home/name
    state=read_config(MCP_OWNERSHIP,{})
    if not isinstance(state,dict):raise ValueError(f'Invalid MCP ownership record preserved: {home/MCP_OWNERSHIP}')
    owned=state.get(MCP_NAME)
    summary={'harness':harness,'mcp':MCP_NAME,'installed':not uninstall,'config':str(path),'command':mcp_command()}
    changes={}
    if harness=='codex':
        data=read(name)
        bom=data is not None and data.startswith(b'\xef\xbb\xbf')
        text=data.decode('utf-8-sig') if data is not None else ''
        updated,block=_codex_mcp(text,uninstall,owned,adopt,path)
        if updated!=text:changes[name]=('﻿' if bom else '')+updated if updated.strip() or data is not None else None
        changes[MCP_OWNERSHIP]=canonical_json({MCP_NAME:digest(block.replace('\r\n','\n').encode())}) if block else None
    else:
        current=read_config(name,{})
        servers=current.get('mcpServers',{}) if isinstance(current,dict) else None
        if not isinstance(servers,dict):raise ValueError(f'Invalid MCP configuration preserved: {path}')
        present=MCP_NAME in servers
        if present and digest(canonical_json(servers[MCP_NAME]).encode())!=owned and not adopt:_mcp_refuse(path,harness,uninstall)
        if uninstall:
            if present:
                servers={k:v for k,v in servers.items() if k!=MCP_NAME}
                updated={**current,'mcpServers':servers}
                # A file left holding only an empty server map is removed with the entry.
                changes[name]=None if updated=={'mcpServers':{}} else pretty(updated)
        else:
            entry=mcp_entry(harness)
            changes[name]=pretty({**current,'mcpServers':{**servers,MCP_NAME:entry}})
        changes[MCP_OWNERSHIP]=None if uninstall else canonical_json({MCP_NAME:digest(canonical_json(mcp_entry(harness)).encode())})
        if harness=='antigravity':summary['note']='Antigravity: mcp_config.json path and shape from the vendor docs; not checked on a live install.'
        if harness in {'copilot','factory'}:summary['note']=harness.capitalize()+': MCP config shape from the vendor docs; not exercised in a live session.'
        summary['write']=f'{MCP_WRITE} is wired for Claude Code only: this harness is not shown to mark subagent calls in its hook payload.'
    return _write(home,harness,changes,uninstall,summary,read_set)

def main(argv=None):
    p=argparse.ArgumentParser();p.add_argument('harness',choices=sorted(CONFIG));p.add_argument('--home',type=Path);p.add_argument('--location',type=Path);p.add_argument('--hooks',action='store_true');p.add_argument('--uninstall',action='store_true');p.add_argument('--adopt',action='store_true',help='Take ownership of a managed block or handler you edited; the difference it replaced is printed')
    p.add_argument('--mcp',action='store_true',help='Only add (or with --uninstall remove) the optional MCP servers: alm-read, and in Claude Code alm-write; hooks and instructions are left as they are')
    g=p.add_mutually_exclusive_group()
    g.add_argument('--hookless',dest='hookless',action='store_const',const=True,default=None,help='Claude Code: install hookless mode even when setup sees no setting that switches the hooks off (server-managed settings); it stays until --no-hookless')
    g.add_argument('--no-hookless',dest='hookless',action='store_const',const=False,help='Claude Code: wire the hooks again after --hookless')
    a=p.parse_args(argv)
    from core.storage import refuse_agent_setup
    refuse_agent_setup()
    home=a.home or harness_home(a.harness)
    if not a.uninstall:
        from core.storage import ensure_setup
        ensure_setup(a.location)
    store=None
    if a.harness=='claude' and not a.mcp:
        from core.storage import resolve_root
        try:store=resolve_root()[0]
        except ValueError:store=None   # no store yet (an uninstall after it was removed): no project links to change
    result=setup_mcp(a.harness,home,a.uninstall,a.adopt) if a.mcp else setup(a.harness,home,a.hooks,a.uninstall,a.adopt,a.hookless,store)
    for name,diff in result['summary'].get('adopt',{}).items():print(f'Adopted {name}; this difference was replaced ({result["undo"]} puts it back):{chr(10)}{diff}',file=sys.stderr)
    if result['summary'].get('warning'):print('Warning: '+result['summary']['warning'],file=sys.stderr)
    print(json.dumps(result));return 0
if __name__=='__main__':raise SystemExit(main())
