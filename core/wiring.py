"""Whether each harness's hooks still reach this package: read-only checks for `doctor`.

Hook handlers hold absolute paths to an interpreter and an adapter script. When Python is upgraded or
the package moves, every hooked tool call fails inside the harness, where nothing from this package can
say why. `doctor` is the one place that can, so it reads each harness's hook configuration and checks
what the handlers point at. Nothing here writes."""
from __future__ import annotations
import os,re,shlex,shutil,subprocess
from pathlib import Path
from .instructions import INSTRUCTION_FILE,harness_home,installed

ROOT=Path(__file__).resolve().parents[1]
COMMAND_KEYS=('command','commandWindows','bash','powershell')
SHELLS={'powershell','powershell.exe','pwsh','pwsh.exe','bash','sh','cmd','cmd.exe'}
LAUNCHER_VERSION=re.compile(r'-\d+(?:\.\d+)?')

ENCODED=re.compile(r'-EncodedCommand\s+([A-Za-z0-9+/=]+)')

def _handlers(value):
    """Every mapping in a hook configuration that carries a command."""
    if isinstance(value,dict):
        if any(isinstance(value.get(key),str) for key in COMMAND_KEYS):yield value
        for item in value.values():yield from _handlers(item)
    elif isinstance(value,list):
        for item in value:yield from _handlers(item)

def _plain(text):
    """A command line as written, with a PowerShell -EncodedCommand payload decoded (Codex on Windows without the py launcher)."""
    match=ENCODED.search(text)
    if not match:return text
    try:
        import base64
        return base64.b64decode(match[1]).decode('utf-16-le')
    except (ValueError,UnicodeError):return text

def _script(handler,harness):
    """The adapter script a handler runs (this package's hooks/<harness>_hooks.py, in any copy), else None."""
    tail=r'[\\/]hooks[\\/]'+re.escape(harness)+r'_hooks\.py'
    for argument in handler.get('args') or []:
        if re.search(tail+r'\Z',str(argument)):return str(argument)
    for key in COMMAND_KEYS:
        if not isinstance(handler.get(key),str):continue
        text=_plain(handler[key])
        if harness=='antigravity' and os.name!='nt':
            try:return next((word for word in shlex.split(text) if re.search(tail+r'\Z',word)),None)
            except ValueError:return None
        match=re.search(r'"([^"]*'+tail+r')"',text) or re.search(r"'([^']*"+tail+r")'",text) or re.search(r'(\S*'+tail+r')',text)
        if match:return match[1]
    return None

def _first_words(line):
    """The first two words of a shell command line, quotes and a leading PowerShell call operator removed."""
    line=line.strip()
    if line.startswith('&'):line=line[1:].lstrip()
    words=[]
    for match in re.finditer(r'"([^"]*)"|\'([^\']*)\'|(\S+)',line):
        words.append(next(group for group in match.groups() if group is not None))
        if len(words)==2:break
    return words+['']*(2-len(words))

def _interpreter(handler,harness=None):
    """(what the handler runs first, the word after it) on this platform."""
    if isinstance(handler.get('args'),list):return str(handler.get('command','')),''
    windows=os.name=='nt'
    line=next((handler[key] for key in (('commandWindows','powershell','command','bash') if windows else ('command','bash'))
               if isinstance(handler.get(key),str) and handler[key].strip()),'')
    if harness=='antigravity' and not windows:
        try:return (shlex.split(line)+['',''])[:2]
        except ValueError:return '',''
    first,second=_first_words(_plain(line))
    return first,second

def _runs(program,argument):
    """True when the program exists, None when it cannot be told (a shell wrapper), False when it is missing."""
    if not program:return False
    name=Path(program).name.lower()
    if name in SHELLS:return None
    found=program if Path(program).is_absolute() and Path(program).exists() else shutil.which(program)
    if not found:return False
    if name in {'py','py.exe'} and LAUNCHER_VERSION.fullmatch(argument or ''):
        # The Windows launcher is there, but the Python version the handler asks for may not be.
        try:return subprocess.run([found,argument,'-c','pass'],capture_output=True,timeout=10).returncode==0
        except (OSError,subprocess.SubprocessError):return False
    return True

def _same(a,b):
    from .paths import same_path
    try:return same_path(Path(a).resolve(),Path(b).resolve())
    except (OSError,ValueError):return False

def _current(harness,config,setup,root=None):
    """True when the managed handlers are exactly what this copy (or the copy at root) and this interpreter would write."""
    generated=setup.hooks(harness,root)
    if harness=='copilot' and not setup._copilot_file(config):return False   # Copilot would not load it
    wanted={'hooks':generated} if harness in setup.NESTED else generated
    return setup.managed_handlers(config,harness)==setup.managed_handlers(wanted,harness)

def _claude_blocked(setup,config,path):
    """The settings that stop Claude Code from running the hooks in settings.json: managed allowManagedHooksOnly or disableAllHooks, or the user's own disableAllHooks."""
    blocked=[{'source':label,'setting':'allowManagedHooksOnly'} for label in setup._managed_hooks_lock()]+[{'source':label,'setting':'disableAllHooks'} for label in setup._hooks_disabled()]
    if isinstance(config,dict) and config.get('disableAllHooks') is True:blocked.append({'source':str(path),'setting':'disableAllHooks'})
    return blocked

def _hookless(home,path,record,setup,root):
    """Claude Code in hookless mode (core/hookless.py): no handlers are expected, so the row says whether the mode still fits
    the machine and whether each bound folder imports its context file."""
    from .repository import read_json
    try:config=read_json(path,{}) if path.is_file() else {}
    except ValueError:config={}
    blocked=_claude_blocked(setup,config,path)
    result={'config':str(path),'wired':False,'mode':'hookless','forced':bool(record.get('forced')),'blocked':blocked,
            'instructions':'current' if installed('claude') else 'stale_or_missing','problems':[],'writing':writing('claude',setup,home)}
    problem=_writing_problem('claude',result['writing'],home/'CLAUDE.md')
    if problem:result['problems'].append(problem)
    if not blocked and not result['forced']:
        result['problems'].append(f'no setting switches the Claude Code hooks off any more; run integrations/setup.py claude from {ROOT} to wire the hooks again')
    if any(policy.get('allowManagedPermissionRulesOnly') is True for _,policy in setup._managed_policies()):
        result['problems'].append('managed settings set allowManagedPermissionRulesOnly, so Claude Code ignores the deny rules that keep agents from editing store files directly and the allow rules that let alm commands run without a prompt')
    if result['instructions']=='stale_or_missing':
        result['problems'].append(f'the managed instruction block in {home/"CLAUDE.md"} is missing or out of date; run integrations/setup.py claude from {ROOT}')
    if root is not None:
        from . import hookless
        projects=hookless.status(root)
        result['projects']=projects
        if not projects.get('enabled'):result['problems'].append(f'hookless mode is not on in the store {root}; run integrations/setup.py claude from {ROOT}')
        for folder in projects.get('missing',[])+projects.get('stale',[]):
            result['problems'].append(f'{folder} does not import its Living Memory context; run integrations/setup.py claude from {ROOT}')
        for folder in projects.get('edited',[]):
            result['problems'].append(f'the Living Memory context block in {Path(folder)/hookless.LOCAL} was edited, so setup leaves it alone; remove the block and run integrations/setup.py claude')
    return result

def claude_record(setup,home=None):
    """Claude Code's ownership record (mode and forced live there), or {}."""
    from .repository import read_json
    try:value=read_json(Path(home or harness_home('claude'))/setup.OWNERSHIP,{})
    except ValueError:return {}
    return value if isinstance(value,dict) else {}

def writing(harness,setup,home=None):
    """The Writing style block in the harness's instruction file (core/instructions.py writing_state): 'current', 'ours' (an
    older block setup replaces), 'edited', 'unmarked' or 'missing'; 'unreadable' when the file or record cannot be read."""
    from .instructions import INSTRUCTION_FILE,writing_state
    from .repository import read_json
    home=Path(home or harness_home(harness))
    try:
        record=read_json(home/(setup.ANTIGRAVITY_OWNERSHIP if harness=='antigravity' else setup.OWNERSHIP),{})
        path=home/INSTRUCTION_FILE[harness]
        text=path.read_text(encoding='utf-8-sig').replace('\r\n','\n') if path.is_file() else ''
        return writing_state(text,record.get('writing_hash') if isinstance(record,dict) else None)
    except (OSError,ValueError):return 'unreadable'

def _writing_problem(harness,state,path):
    """The doctor line for a Writing style block that setup would write, or None."""
    if state in ('ours','missing'):
        return f'the Writing style block in {path} is {"out of date" if state=="ours" else "missing"}; run alm upgrade, or integrations/setup.py {harness} from {ROOT}'
    if state=='overlap':return f'the Writing style markers in {path} enclose the Living Memory block; move one marker so the blocks do not overlap'
    if state=='unreadable':return f'the Writing style block in {path} cannot be read, or the file holds more than one; keep one block between the writing-style markers'
    return None

def check(harness,setup,root=None):
    """One harness's wiring, or None when it has no hook handlers of ours."""
    import json
    home=harness_home(harness)
    path=home/setup.CONFIG[harness]
    if harness=='claude':
        record=claude_record(setup,home)
        if record.get('mode')=='hookless':return _hookless(home,path,record,setup,root)
    expected=harness=='antigravity' and (home/setup.ANTIGRAVITY_OWNERSHIP).is_file()
    if not path.is_file() and not expected:return None
    try:
        raw=path.read_text(encoding='utf-8-sig')
        config=json.loads(raw) if raw.strip() else {}
    except FileNotFoundError:
        config={}
    except PermissionError:
        return {'config':str(path),'wired':expected,'config_ok':False,
                'problems':[f'{path} cannot be read (permission denied)']}
    except OSError as exc:
        return {'config':str(path),'wired':expected,'config_ok':False,
                'problems':[f'{path} cannot be read ({exc})']}
    except ValueError:
        return {'config':str(path),'wired':expected,'config_ok':False,
                'problems':[f'{path} is not valid JSON, so the harness cannot load its hooks']}
    managed=setup.managed_handlers(config,harness) if harness=='antigravity' else config
    ours=[(handler,_script(handler,harness)) for handler in _handlers(managed)]
    ours=[(handler,script) for handler,script in ours if script]
    if not ours:
        if expected or (harness=='antigravity' and managed):
            return {'config':str(path),'wired':True,'config_ok':False,
                    'problems':[f'{path} has no Living Memory Antigravity commands; rerun integrations/setup.py antigravity from the installed copy']}
        return None
    handler,script=ours[0]
    program,argument=_interpreter(handler,harness)
    runs=_runs(program,argument)
    here=_same(script,ROOT/'hooks'/(harness+'_hooks.py'))
    result={'config':str(path),'wired':True,'handlers':len(ours),'script':script,'script_exists':Path(script).is_file(),
            'interpreter':' '.join(part for part in (program,argument if LAUNCHER_VERSION.fullmatch(argument or '') else '') if part),
            'interpreter_ok':runs,'this_copy':here,'problems':[],'writing':writing(harness,setup,home)}
    fix=(f'run integrations/setup.py {harness} --hooks from {ROOT} with the Python you use now, then restart the harness')
    if not result['script_exists']:
        result['problems'].append(f'the hook script {script} is missing, so every hooked event fails; {fix}')
    if runs is False:
        result['problems'].append(f'the hook interpreter {result["interpreter"] or "(none)"} is missing, so every hooked event fails; {fix}')
    if harness=='copilot' and not setup._copilot_file(config):
        result['config_ok']=False
        result['problems'].append(f'{path} is not a Copilot hooks file of version 1, so Copilot may not load it and setup refuses it; set "version" to 1 (or remove it), then {fix}')
    if harness=='antigravity':
        group=managed[setup.ANTIGRAVITY_GROUP]
        if isinstance(group,dict) and group.get('enabled') is False:
            result['blocked']=[{'source':str(path),'setting':'enabled'}]
            result['problems'].append(f'the Living Memory hook group is disabled in {path}; {fix}')
    if harness=='claude':
        # Claude Code skips these handlers (without a word) under managed allowManagedHooksOnly or disableAllHooks, or the user's own disableAllHooks.
        ask=('run integrations/setup.py claude again to switch to hookless mode (docs/INTEGRATION.md, Managed Claude Code), or ask whoever manages '
             'this computer to deploy the hooks through managed settings or to lift the setting')
        blocked=_claude_blocked(setup,config,path)
        result['blocked']=blocked
        for row in blocked:
            if row['source']==str(path):result['problems'].append(f'{path} sets disableAllHooks, so Claude Code runs no hooks and memory is never loaded or captured in Claude sessions; remove "disableAllHooks" from it')
            elif row['setting']=='disableAllHooks':result['problems'].append(f'managed settings in {row["source"]} set disableAllHooks, so Claude Code runs no hooks and memory is never loaded or captured in Claude sessions; {ask}')
            else:result['problems'].append(f'managed settings in {row["source"]} set allowManagedHooksOnly, so Claude Code skips the hooks in {path} and memory is never loaded or captured in Claude sessions; {ask}')
    if here:
        # Only this copy can say what its own handlers and instruction block should look like.
        try:result['handlers_current']=_current(harness,config,setup)
        except Exception:result['handlers_current']=None
        result['instructions']='current' if installed(harness) else 'stale_or_missing'
        if result['handlers_current'] is False and not result['problems']:
            result['problems'].append(f"the hook handlers differ from what this copy and interpreter would write (events, matcher or timeouts changed); {fix}")
        if result.get('instructions')=='stale_or_missing':
            result['problems'].append(f'the managed instruction block is missing or out of date, so each session start injects the full protocol instead; {fix}')
        problem=_writing_problem(harness,result['writing'],home/INSTRUCTION_FILE[harness])
        if problem:result['problems'].append(problem)
    else:
        result['note']='the hooks run another copy of this package; run doctor from that copy to check its handlers and instruction block'
    return result

def has_handlers(harness,setup):
    """Whether the harness config holds hook handlers of ours; True when the config cannot be read, so a rewire keeps --hooks."""
    from .repository import read_json
    path=harness_home(harness)/setup.CONFIG[harness]
    try:config=read_json(path,{}) if path.is_file() else {}
    except ValueError:return True
    return not isinstance(config,dict) or bool(setup.managed_handlers(config,harness))

def needs_rewire(harness,setup,package_root):
    """Whether integrations/setup.py HARNESS, run from package_root with this interpreter, would change the harness's hook
    handlers or managed instruction block: True or False, or None when the harness was never wired (no handlers of ours
    and no managed block). Ownership and --adopt conflicts are not checked here; setup.py reports those itself."""
    from .instructions import BEGIN,INSTRUCTION_FILE
    from .repository import read_json
    home=harness_home(harness)
    path=home/setup.CONFIG[harness]
    # alm upgrade runs every step this reports, so a harness counts as wired only with handlers of ours or setup's own
    # ownership record; a config it cannot read is listed only when setup wired the harness before.
    owned=(home/(setup.ANTIGRAVITY_OWNERSHIP if harness=='antigravity' else setup.OWNERSHIP)).is_file()
    try:config=read_json(path,{}) if path.is_file() else {}
    except ValueError:return True if owned else None
    if not isinstance(config,dict):return True if owned else None
    handlers=setup.managed_handlers(config,harness)
    try:text=(home/INSTRUCTION_FILE[harness]).read_text(encoding='utf-8-sig').replace('\r\n','\n')
    except (OSError,ValueError):text=''
    if not handlers and not (owned and BEGIN in text):return None
    if writing(harness,setup,home) in ('ours','missing'):return True   # setup would write the current Writing style block
    if harness=='claude' and setup.claude_mode(claude_record(setup,home),None,config)[0]=='hookless':
        # Hookless mode (core/hookless.py): no handlers of ours, and the hookless block.
        # An allow rule the user took out stays recorded, so only a rule setup never offered counts as missing.
        perms=config.get('permissions')
        offered=[*(claude_record(setup,home).get('allow') or []),*((perms.get('allow') if isinstance(perms,dict) else None) or [])]
        return bool(handlers) or setup.instruction_block(harness,False,package_root,mode='hookless') not in text or any(r not in offered for r in setup._store_rules(None,lambda store:setup.allow_rules(store,package_root)))
    hooked=bool(handlers) or harness!='factory'   # Factory without handlers of ours runs in instructions-only mode
    if setup.instruction_block(harness,hooked,package_root) not in text:return True
    return hooked and not _current(harness,config,setup,package_root)

def wiring(root=None):
    """{harness: check} for every harness that has our hook handlers (or, for Claude Code, runs in hookless mode). Never raises.
    root: the store whose hookless project links to check."""
    try:
        from integrations import setup
    except Exception as exc:
        return {'error':f'integrations/setup.py cannot be loaded ({type(exc).__name__}: {exc})'}
    found={}
    for harness in sorted(setup.CONFIG):
        try:result=check(harness,setup,root)
        except Exception as exc:result={'wired':None,'problems':[f'could not be checked ({type(exc).__name__}: {exc})']}
        if result:found[harness]=result
    return found

def broken(found):
    """True when a wired harness's hooks cannot run at all (a missing script or interpreter, an unloadable file, or a setting that switches them off)."""
    return any(isinstance(row,dict) and row.get('wired') and (row.get('script_exists') is False or row.get('interpreter_ok') is False or row.get('config_ok') is False or row.get('blocked')) for row in found.values())
