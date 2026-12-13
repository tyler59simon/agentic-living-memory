"""`alm upgrade`: update the installed copy from the git checkout it was installed from.

It runs the install.py of origin/latest, which installs the package as one journaled write (undo OPERATION reverses it). install.py runs in its
own process, with the Python that made the install: the new code must do the install, and install.py refuses to run
from inside the installed copy. The result relays the install's `next_steps` (the harnesses whose wiring the new copy changes)
and `wiring_current`, and `pdf_text` (whether the optional pypdf package gives PDF text; install.py asks only on a terminal, so
here only --pdf installs it).

It installs the `latest` branch of origin, which release.yml moves to each release (the user's decision of 2026-12-12; before
that it followed release tags). It fetches origin/latest first, then:

- a checkout on `latest` (where the one-line installers leave a new clone) fast-forwards and installs itself;
- a checkout detached at a release tag (where the installers left clones before 2026-12-12) moves onto `latest` once;
- a checkout on any other branch, such as a maintainer's clone on main, is left as it is: origin/latest is installed from a
  temporary worktree, and install.py records the checkout as the source (--record-source).

It never installs an older commit: when the installed commit already holds origin/latest (a copy installed from main by hand),
it reports the copy current."""
from __future__ import annotations
import json,re,shutil,sys,tempfile
from pathlib import Path
from .common import head_branch
from .installer_lifecycle import LATEST,_git,installed_stamp

PULL_TIMEOUT=300
INSTALL_TIMEOUT=600
RESTART='Restart running harness sessions to load the new copy.'
RELEASE_TAG=re.compile(r'v\d+(?:\.\d+)*')   # a stable release; a pre-release such as v1.1.0-rc1 is never installed by upgrade

def release_tags(source,at=None):
    """The stable release tags in the checkout, newest first (git's version order); with at, only those on that commit."""
    out=_git(source,'tag','--list','v*','--sort=-v:refname',*(['--points-at',at] if at else []))
    return [tag for tag in (out or '').split() if RELEASE_TAG.fullmatch(tag)]

def _run(argv,cwd,timeout):
    """(exit code, stdout, stderr) of a command. Git never prompts for credentials (it would wait until the timeout). Tests replace it."""
    import os,subprocess
    try:done=subprocess.run(argv,cwd=str(cwd),capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=timeout,env={**os.environ,'GIT_TERMINAL_PROMPT':'0'})
    except (OSError,subprocess.SubprocessError) as exc:return 1,'',str(exc)
    return done.returncode,done.stdout,done.stderr

def _last_json(stdout):
    for line in reversed(stdout.strip().splitlines()):
        try:return json.loads(line)
        except ValueError:continue
    return None

def _install(python,source,*args):
    """The JSON result of the checkout's install.py with args. Raises ValueError with install.py's error when it fails."""
    code,out,err=_run([python,str(Path(source)/'install.py'),*args],source,INSTALL_TIMEOUT)
    result=_last_json(out)
    if code or not isinstance(result,dict):
        lines=[line for line in err.strip().splitlines() if line.strip()]
        raise ValueError(f'{" ".join(["install.py",*args])} failed in {source}: '+(lines[-1] if lines else f'exit {code}'))
    return result

def _install_worktree(python,source,commit,args):
    """_install from a temporary detached worktree of `source` at `commit`, recording `source` as the install's source. The
    checkout's own branch and files are never touched; the worktree is removed afterwards, also when the install fails."""
    folder=Path(tempfile.mkdtemp(prefix='alm-latest-'))
    tree=folder/'agentic-living-memory'
    try:
        code,out,err=_run(['git','-C',source,'worktree','add','-q','--detach',str(tree),commit],source,PULL_TIMEOUT)
        if code:raise ValueError(f'git worktree add failed in {source}: '+((err or out).strip().splitlines() or [f'exit {code}'])[-1])
        return _install(python,tree,*args,'--record-source',str(source))
    finally:
        _run(['git','-C',source,'worktree','remove','--force',str(tree)],source,PULL_TIMEOUT)
        shutil.rmtree(folder,ignore_errors=True)
        _run(['git','-C',source,'worktree','prune'],source,PULL_TIMEOUT)

def _rewire(python,steps,warnings=None):
    """Run each setup.py --hooks step reported by install.next_steps(); returns (rewired_harnesses, errors). warnings gets
    each successful setup's own warning."""
    import install
    return install.wire_harnesses(steps,python=python,warnings=warnings)

PDF_CODE='import json,sys;sys.path.insert(0,sys.argv[1]);import install;print(json.dumps(install.pdf_text(True)))'

def _pdf_text(python,folder):
    """(pdf_text, warning or None) of `install.pdf_text(True)` from the installed copy in `folder`, run by the recorded interpreter
    `python`, so pip installs pypdf into the Python the install uses and the probe asks that Python."""
    code,out,err=_run([python,'-c',PDF_CODE,str(folder)],folder,INSTALL_TIMEOUT)
    found=_last_json(out)
    if code or not isinstance(found,list) or len(found)!=2 or not isinstance(found[0],dict):
        lines=[line for line in err.strip().splitlines() if line.strip()]
        reason=f'pypdf could not be installed with {python}: '+(lines[-1] if lines else f'exit {code}')
        return {'enabled':False,'reason':reason},reason
    return found[0],found[1]

def run(rewire=False,pdf=None):
    """pdf: True (--pdf) or False (--no-pdf) is passed to install.py, which never asks here (no terminal); when the copy is
    current, --pdf installs pypdf through the installed copy's install.py, run by the recorded interpreter."""
    stamp=installed_stamp()
    if not stamp or not stamp.get('source') or not stamp.get('commit'):
        raise ValueError('upgrade works from an installed copy made from a git checkout; this copy records none. Run install.py from your checkout instead.')
    source=stamp['source']
    old=stamp['commit']
    if not Path(source).is_dir():raise ValueError(f'The checkout this copy was installed from ({source}) is gone; clone it again and run install.py from it.')
    status=_git(source,'status','--porcelain')
    if status is None:raise ValueError(f'{source} is not a git checkout git can read')
    branch=head_branch(source)
    # The checkout itself follows latest when it is on latest, or detached at a release tag (moved onto latest once); any other
    # branch is never touched, and latest is installed from a worktree.
    follows=branch==LATEST or (branch is None and bool(release_tags(source,'HEAD')))
    if follows and status:raise ValueError(f'{source} has uncommitted changes; commit or stash them first')
    def fail(what,code,out,err):
        return ValueError(f'{what} failed in {source}: '+((err or out).strip().splitlines() or [f'exit {code}'])[-1])
    code,out,err=_run(['git','-C',source,'fetch','origin',f'+refs/heads/{LATEST}:refs/remotes/origin/{LATEST}'],source,PULL_TIMEOUT)
    if code:raise fail(f'git fetch origin {LATEST}',code,out,err)
    new=_git(source,'rev-parse','--verify','-q',f'refs/remotes/origin/{LATEST}^{{commit}}')
    if not new:raise ValueError(f'Cannot read origin/{LATEST} in {source} after the fetch')
    if follows:
        move=['merge','--ff-only',f'origin/{LATEST}'] if branch==LATEST else ['checkout','-q','-B',LATEST,'--track',f'origin/{LATEST}']
        code,out,err=_run(['git','-C',source,*move],source,PULL_TIMEOUT)
        if code:raise fail('git '+' '.join(move[:2]),code,out,err)
    python=stamp.get('interpreter') if stamp.get('interpreter') and Path(stamp['interpreter']).is_file() else sys.executable
    result={'ok':True,'source':source,'branch':LATEST if follows else branch,'channel':LATEST,'from':old[:12],'to':new[:12]}
    if not follows:result['worktree']=True
    # Never back: a copy installed by hand from main already holds latest when latest is one of its ancestors.
    if new!=old and _git(source,'merge-base','--is-ancestor',new,old) is not None:result['ahead']=True
    if new==old or result.get('ahead'):
        import install   # the installed copy's own install.py: its next_steps() checks wiring against this copy
        steps,current=install.next_steps()
        result['next_steps'],result['wiring_current']=steps,current
        if pdf:
            result['pdf_text'],warning=_pdf_text(python,Path(install.__file__).resolve().parent)
            if warning:result['warnings']=[warning]
        if rewire and steps:
            notes=[];wired,errors=_rewire(python,steps,notes)
            result['rewired']=wired
            if notes:result.setdefault('warnings',[]).extend(notes)
            if errors:result.setdefault('warnings',[]).extend('rewire failed: '+e for e in errors)   # after a pypdf warning, if any
            else:
                result['next_steps']=[]
                result['wiring_current']=sorted(set(current)|set(wired))
        return {**result,'status':'current','commits':0}
    count=_git(source,'rev-list','--count',f'{old}..{new}')
    result['commits']=int(count) if count and count.isdigit() else None
    args=[*{True:['--pdf'],False:['--no-pdf']}.get(pdf,[])]
    receipt=_install(python,source,*args) if follows else _install_worktree(python,source,new,args)
    summary=receipt.get('summary') or {}
    steps=summary.get('next_steps') or []
    current=summary.get('wiring_current') or []
    result.update(files=summary.get('files'),next_steps=steps,wiring_current=current,
                  operation_id=receipt.get('operation_id'),undo=receipt.get('undo'))
    for key in ('warnings','notice','pdf_text'):
        if receipt.get(key):result[key]=receipt[key]
    if rewire and steps:
        notes=[];wired,errors=_rewire(python,steps,notes)
        result['rewired']=wired
        if notes:result.setdefault('warnings',[]).extend(notes)
        if errors:result.setdefault('warnings',[]).extend('rewire failed: '+e for e in errors)
        else:
            result['next_steps']=[]
            result['wiring_current']=sorted(set(current)|set(wired))
    return {**result,'status':'upgraded','restart':RESTART}
