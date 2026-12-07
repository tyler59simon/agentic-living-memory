"""`alm upgrade`: update the installed copy from the git checkout it was installed from.

It updates the checkout (no uncommitted changes allowed), then runs that checkout's install.py, which installs the package as one journaled write (undo OPERATION reverses it). install.py runs in its
own process, with the Python that made the install: the checkout's new code must do the install, and install.py refuses to run
from inside the installed copy. The result relays the install's `next_steps` (the harnesses whose wiring the new copy changes)
and `wiring_current`, and `pdf_text` (whether the optional pypdf package gives PDF text; install.py asks only on a terminal, so
here only --pdf installs it).

Two channels, read from the checkout. On the remote's default branch it pulls (fast-forward only). Detached at a release tag
(v1.0.0; the one-line installers leave a new clone there) it fetches tags and moves to the newest stable release tag. Any other
branch or a detached HEAD that is no release tag is refused, so work in progress is never installed."""
from __future__ import annotations
import json,re,sys
from pathlib import Path
from .common import default_branch,head_branch
from .installer_lifecycle import _git,installed_stamp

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

def _rewire(python,steps):
    """Run each setup.py --hooks step reported by install.next_steps(); returns (rewired_harnesses, errors)."""
    import install
    return install.wire_harnesses(steps,python=python)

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
    if status:raise ValueError(f'{source} has uncommitted changes; commit or stash them first')
    branch=head_branch(source)
    release=None if branch else next(iter(release_tags(source,'HEAD')),None)
    tag=None
    if release:
        code,out,err=_run(['git','-C',source,'fetch','--tags'],source,PULL_TIMEOUT)
        if code:raise ValueError(f'git fetch --tags failed in {source}: '+((err or out).strip().splitlines() or [f'exit {code}'])[-1])
        tag=next(iter(release_tags(source)),release)
        if tag!=release:
            code,out,err=_run(['git','-C',source,'-c','advice.detachedHead=false','checkout','--detach',tag],source,PULL_TIMEOUT)
            if code:raise ValueError(f'git checkout {tag} failed in {source}: '+((err or out).strip().splitlines() or [f'exit {code}'])[-1])
    else:
        wanted=default_branch(source)
        if branch!=wanted:raise ValueError(f'{source} is on {branch or "a detached HEAD that is no release tag"}; upgrade installs only from {wanted}, or from the newest release tag when the checkout sits on one. Switch to {wanted} first.')
        code,out,err=_run(['git','-C',source,'pull','--ff-only'],source,PULL_TIMEOUT)
        if code:raise ValueError(f'git pull --ff-only failed in {source}: '+((err or out).strip().splitlines() or [f'exit {code}'])[-1])
    new=_git(source,'rev-parse','HEAD')
    if not new:raise ValueError(f'Cannot read HEAD in {source} after the pull')
    python=stamp.get('interpreter') if stamp.get('interpreter') and Path(stamp['interpreter']).is_file() else sys.executable
    result={'ok':True,'source':source,'branch':branch,'channel':'release' if release else 'branch','from':old[:12],'to':new[:12],**({'tag':tag} if tag else {})}
    if new==old:
        import install   # the installed copy's own install.py: its next_steps() checks wiring against this copy
        steps,current=install.next_steps()
        result['next_steps'],result['wiring_current']=steps,current
        if pdf:
            result['pdf_text'],warning=_pdf_text(python,Path(install.__file__).resolve().parent)
            if warning:result['warnings']=[warning]
        if rewire and steps:
            wired,errors=_rewire(python,steps)
            result['rewired']=wired
            if errors:result.setdefault('warnings',[]).extend('rewire failed: '+e for e in errors)   # after a pypdf warning, if any
            else:
                result['next_steps']=[]
                result['wiring_current']=sorted(set(current)|set(wired))
        return {**result,'status':'current','commits':0}
    count=_git(source,'rev-list','--count',f'{old}..{new}')
    result['commits']=int(count) if count and count.isdigit() else None
    receipt=_install(python,source,*({True:['--pdf'],False:['--no-pdf']}.get(pdf,[])))
    summary=receipt.get('summary') or {}
    steps=summary.get('next_steps') or []
    current=summary.get('wiring_current') or []
    result.update(files=summary.get('files'),next_steps=steps,wiring_current=current,
                  operation_id=receipt.get('operation_id'),undo=receipt.get('undo'))
    for key in ('warnings','notice','migration','pdf_text'):   # migration: the store write install.py made, whose operation undo takes
        if receipt.get(key):result[key]=receipt[key]
    if rewire and steps:
        wired,errors=_rewire(python,steps)
        result['rewired']=wired
        if errors:result.setdefault('warnings',[]).extend('rewire failed: '+e for e in errors)
        else:
            result['next_steps']=[]
            result['wiring_current']=sorted(set(current)|set(wired))
    return {**result,'status':'upgraded','restart':RESTART}
