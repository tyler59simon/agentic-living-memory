"""Hidden document folders out of agents' file tools (PRIV-1 read guard, the user's decision of 2026-12-01): the PreToolUse hook refuses a
read, search or listing that reaches into a hidden document folder, best effort.

Refused: a read tool's path inside a hidden folder (as written or resolved, so a link into it counts); a search tool (Grep,
Glob, grep_search, find_by_name) whose root, its path or else the working folder, contains a hidden folder or lies in one; a
shell command that names a path inside one (absolute, or relative to its working folder when the word has a path separator
or names an existing file); and a shell command of RECURSIVE_PROGRAMS whose root (its path arguments, else the working folder)
contains one. A listing tool (LS, list_dir) lists one folder, so only a listing inside a hidden folder is refused. Commands
of Living Memory itself (alm, living_memory.py) are left to its own refusals. Not covered: a command built at run time
(variables, an interpreter's script that opens files), git commands other than git grep (git show, git diff), archivers, and
tools the hook never sees.

The registry is read on each call (folder_policy.load); a damaged one refuses nothing here (doctor warns), as the edit guard
does. Only the standard library and folder_policy at import: hookfast imports this module for the Read hook."""
from __future__ import annotations
import os,re

FILE_TOOLS={'read','read_file','view','view_image','notebookread'}
SEARCH_TOOLS={'grep','glob','search','grep_search','find_by_name'}
LIST_TOOLS={'ls','list','list_dir'}
TOOLS=FILE_TOOLS|SEARCH_TOOLS|LIST_TOOLS
PATH_KEYS=('file_path','path','notebook_path','filepath','file','paths','directory_path','dir_path','directory','folder','target','target_path','targetpath')
WILD=re.compile(r'[*?\[{]')
SEPARATORS=re.compile(r'[\\/]')
# Absolute paths inside a word ("cat /x", if=/x, -Path:C:\x), as runtime.raw_paths finds them in a command.
ABSOLUTE=re.compile(r'(?:(?<![\w])[A-Za-z]:[\\/]|(?<![\w:/])/)[^\s\"\x27;|<>]+')
# The programs whose recursive search, listing or copy counts (shell commands), and what makes each recursive.
RECURSIVE_PROGRAMS=('rg','ripgrep','ag','ack','grep -r','egrep -r','fgrep -r','git grep','findstr /s','find','fd','fdfind','tree','ls -R','dir /s','dir -Recurse',
                    'Get-ChildItem -Recurse (gci, ls, dir)','cp -r','Copy-Item -Recurse (copy, cpi)','robocopy /s /e /mir','xcopy /s /e','rsync -r -a')


def folders(root):
    """[(compare keys, path, title)] of the hidden document folders in the registry, tombstones included (a folder unset while
    hidden stays hidden until `--forget`). Each folder has the keys of its path as written and resolved. ValueError when
    the registry is damaged."""
    from .folder_policy import TITLE_MAX,_strictest,entry_level,key,load,real
    out=[]
    # Only private rows are resolved: a folder with any private row is private, so _strictest over them alone picks the same row.
    for e in _strictest([e for e in load(root)['folders'] if entry_level(e)=='hidden']).values():
        path=e['path']
        title=e.get('title').strip()[:TITLE_MAX] if isinstance(e.get('title'),str) else ''
        out.append(({key(path),key(real(path))},path,title or os.path.basename(os.path.normpath(path)) or path))
    return out


def _absolute(value,cwd):
    """The path joined to `cwd`, not normalised: on POSIX `link/..` is the link target's parent, which only real() (in _keys)
    can tell; key() normalises the as-written form itself."""
    path=os.path.expanduser(os.path.expandvars(str(value)))
    return path if os.path.isabs(path) else os.path.join(str(cwd),path)


def _keys(path):
    from .folder_policy import key,real
    return {key(path),key(real(path))}


def _within(k,top):return k==top or k.startswith(top.rstrip(os.sep)+os.sep)


def inside(path,found):
    """The hidden folder that holds `path` (absolute), or None."""
    keys=_keys(path)
    return next((f for f in found if any(_within(k,top) for k in keys for top in f[0])),None)


def covering(path,found):
    """The hidden folder that lies inside the folder `path` (absolute), or None."""
    keys=_keys(path)
    return next((f for f in found if any(_within(top,k) for k in keys for top in f[0])),None)


def _fixed(word):
    """The part of a path or glob before its first wildcard, cut back to a whole folder ('.' when nothing is fixed)."""
    hit=WILD.search(word)
    if not hit:return word
    head=word[:hit.start()]
    cut=max(head.rfind('/'),head.rfind('\\'))
    return head[:cut+1] if cut>=0 else '.'


def _literal(word,cwd,literal):
    """The root a search word names: the word whole when it is literal (a tool's path, a quoted POSIX word) and exists as
    written (a folder named src[old]), else the part before its first wildcard, which an unquoted word may expand to."""
    return word if literal and os.path.lexists(_absolute(word,cwd)) else _fixed(word)


def _root(word,cwd,found,literal=False):
    """('read', folder) when a search root lies in a hidden folder, ('search', folder) when it holds one, else None."""
    path=_absolute(_literal(word,cwd,literal),cwd)
    hit=inside(path,found)
    if hit:return 'read',hit
    if os.path.isfile(path):return None
    hit=covering(path,found)
    return ('search',hit) if hit else None


def _tool_paths(args):
    out=[]
    for k in PATH_KEYS:
        value=args.get(k)
        for item in value if isinstance(value,list) else [value]:
            if isinstance(item,str) and item.strip():out.append(item.strip())
    return out


def tool_reach(name,args,cwd,found):
    """(kind, folder, path) when a file tool reaches into a hidden folder, else None. kind 'read': the path lies in it;
    'search': the search root holds it."""
    args=args if isinstance(args,dict) else {}
    paths=_tool_paths(args)
    if name in FILE_TOOLS or name in LIST_TOOLS:
        for value in paths or ([str(cwd)] if name in LIST_TOOLS else []):
            hit=inside(_absolute(value,cwd),found)
            if hit:return 'read',hit,value
        return None
    if name not in SEARCH_TOOLS:return None
    pattern=args.get('pattern') if name in ('glob','find_by_name') else None
    for base in paths or [str(cwd)]:
        root=base
        if isinstance(pattern,str) and pattern.strip():
            fixed=_fixed(pattern.strip())
            root=fixed if os.path.isabs(os.path.expanduser(fixed)) else os.path.join(_absolute(base,cwd),fixed)
        hit=_root(root,cwd,found,True)
        if hit:return hit[0],hit[1],os.path.normpath(_absolute(_literal(root,cwd,True),cwd))
    return None


# ---- shell commands ---------------------------------------------------------------------------------------------------
def _split(args,short='',long=()):
    """(option words, positional words, values taken by options) of a command's arguments: an option in `short` (one letter,
    also at the end of a cluster such as -ie) or `long` (a --name) takes the next word as its value unless one is attached."""
    flags,pos,values=[],[],[]
    i=0
    ended=False
    while i<len(args):
        a=args[i]
        if ended or a=='-' or not a.startswith('-'):pos.append(a)
        elif a=='--':ended=True
        elif a.startswith('--'):
            flags.append(a)
            if '=' in a:values.append((a[2:].split('=',1)[0],a.split('=',1)[1]))
            elif a[2:] in long and i+1<len(args):
                values.append((a[2:],args[i+1]))
                i+=1
        else:
            flags.append(a)
            for j,ch in enumerate(a[1:]):
                if ch in short:
                    rest=a[j+2:]
                    if rest:values.append((ch,rest))
                    elif i+1<len(args):
                        values.append((ch,args[i+1]))
                        i+=1
                    break
        i+=1
    return flags,pos,values


def _short(flags,letters,stop=''):
    """Whether a cluster of short options (-rn) holds one of `letters` before any value-taking letter in `stop`."""
    for f in flags:
        if f.startswith('--'):continue
        for ch in f[1:]:
            if ch in letters:return True
            if ch in stop:break
    return False


RG_SHORT='efgtTABCmMjEdr'
RG_LONG=('regexp','file','glob','iglob','type','type-not','type-add','type-clear','after-context','before-context','context','max-count','max-columns',
         'max-depth','threads','encoding','replace','pre','pre-glob','sort','sortr','path-separator','color','colors','context-separator',
         'field-context-separator','field-match-separator','dfa-size-limit','regex-size-limit','max-filesize','ignore-file','engine')
AG_SHORT='ABCGgmpW'
AG_LONG=('after','before','context','file-search-regex','max-count','depth','ignore','ignore-dir','path-to-ignore','pager','width','workers')
ACK_SHORT='ABCmg'
ACK_LONG=('after-context','before-context','context','max-count','type','type-set','type-add','type-del','ignore-dir','noignore-dir','ignore-file',
          'match','output','pager','range-start','range-end','files-from','color-filename','color-match','color-lineno','color-colno')
GREP_SHORT='efmABCdD'
GREP_LONG=('regexp','file','max-count','after-context','before-context','context','directories','devices','include','exclude','exclude-dir','exclude-from','label','color','colour','binary-files')
GIT_GREP_SHORT='efABCmO'
GIT_GREP_LONG=('regexp','file','after-context','before-context','context','max-count','max-depth','threads','open-files-in-pager')
FD_SHORT='etEdSocj'
FD_LONG=('extension','type','exclude','max-depth','min-depth','exact-depth','size','changed-within','changed-before','owner','color','threads',
         'max-results','path-separator','ignore-file','batch-size','format')
TREE_SHORT='LPIo'
TREE_LONG=('filelimit','timefmt','sort','charset')
LS_SHORT='IwT'
LS_LONG=('ignore','hide','format','sort','time','color','block-size','tabsize','width','quoting-style','time-style','indicator-style')
CP_SHORT='tS'
CP_LONG=('target-directory','suffix')
RSYNC_SHORT='efT'
RSYNC_LONG=('rsh','exclude','include','filter','exclude-from','include-from','files-from','temp-dir','partial-dir','compare-dest','copy-dest','link-dest','chmod','log-file','password-file')
PS_SWITCHES=('recurse','force','name','directory','file','hidden','readonly','system','followsymlink','container','passthru','whatif','confirm')
PS_PATHS=('path','literalpath','lp','pspath')


def _ps_roots(args):
    """(recursive, path words) of a PowerShell Get-ChildItem or Copy-Item command: -Recurse (or an abbreviation) or -Depth
    makes it recursive; the paths are -Path and -LiteralPath values, else the first positional word."""
    recursive=False
    named,pos=[],[]

    def array(i,value):
        """A comma-separated array that may go on over several words (src, pages): (its text, index of its last word)."""
        while i+1<len(args) and (value.endswith(',') or args[i+1].startswith(',')):
            i+=1
            value+=args[i]
        return value,i
    i=0
    while i<len(args):
        a=args[i]
        if a.startswith('-') and len(a)>1:
            name,_,attached=a[1:].partition(':')
            low=name.lower()
            switch=next((s for s in PS_SWITCHES if s.startswith(low)),None) if low else None
            if switch=='recurse' or (len(low)>=2 and 'depth'.startswith(low)):recursive=True
            if not switch:
                if attached:value,i=array(i,attached)
                elif i+1<len(args):value,i=array(i+1,args[i+1])
                else:value=''
                if low in PS_PATHS:named+=value.split(',')
        else:
            value,i=array(i,a)
            pos.append(value)
        i+=1
    if not named and pos:named=pos[0].split(',')
    return recursive,[p for p in named if p]


def _cmd_switch(args,letters):
    """Whether a cmd.exe-style switch (/s, /S, /s/b) names one of `letters`."""
    return any(part.lower() in letters for a in args if a.startswith('/') and ':' not in a for part in a.split('/') if part)


def _roots(prog,args,grammar,cwd='.'):
    """The root words a recursive search, listing or copy runs over ([] means the working folder), or None when the command
    is not one of RECURSIVE_PROGRAMS run recursively."""
    ps=grammar=='powershell'
    posix=grammar!='powershell'
    if prog in ('rg','ripgrep'):
        flags,pos,values=_split(args,RG_SHORT,RG_LONG)
        given=any(k in ('e','f','regexp','file') for k,_ in values) or '--files' in flags
        return pos if given else pos[1:]
    if prog=='ag':
        flags,pos,values=_split(args,AG_SHORT,AG_LONG)
        return pos if any(k=='g' for k,_ in values) else pos[1:]   # -g PATTERN lists the files whose names match
    if prog=='ack':
        flags,pos,values=_split(args,ACK_SHORT,ACK_LONG)
        return pos if any(k in ('g','match') for k,_ in values) or '-f' in flags else pos[1:]
    if prog in ('grep','egrep','fgrep'):
        flags,pos,values=_split(args,GREP_SHORT,GREP_LONG)
        recursive=(_short(flags,'rR',GREP_SHORT) or any(f in ('--recursive','--dereference-recursive') for f in flags)
                   or any(k in ('d','directories') and v=='recurse' for k,v in values))
        if not recursive:return None
        given=any(k in ('e','f','regexp','file') for k,_ in values)
        return pos if given else pos[1:]
    if prog=='git':
        i=0
        base=None
        while i<len(args) and args[i].startswith('-'):
            if args[i] in ('-C','-c','--git-dir','--work-tree','--namespace') and i+1<len(args):
                if args[i]=='-C':base=args[i+1] if base is None else os.path.join(base,args[i+1])
                i+=1
            i+=1
        if i>=len(args) or args[i]!='grep':return None
        rest=args[i+1:]
        specs=rest[rest.index('--')+1:] if '--' in rest else []
        flags,pos,values=_split(rest[:rest.index('--')] if '--' in rest else rest,GIT_GREP_SHORT,GIT_GREP_LONG)
        given=any(k in ('e','f','regexp','file') for k,_ in values)
        here=_absolute(base,cwd) if base is not None else str(cwd)
        # Before --, a word after the pattern is a path when it exists, else a revision (HEAD, main), whose tree git searches.
        paths=[w for w in (pos if given else pos[1:]) if os.path.lexists(_absolute(_fixed(w),here))]
        words=[w for w in paths+specs if not w.startswith(':')]
        if base is not None:return [os.path.join(base,w) for w in words] or [base]
        return words
    if prog=='findstr':
        if not _cmd_switch(args,{'s'}) and not any(a.lower()=='-s' for a in args):return None
        named=[a[3:] for a in args if a.lower().startswith('/d:')]
        pos=[a for a in args if not a.startswith(('/','-'))]
        given=any(a.lower().startswith(('/c:','/g:')) for a in args)
        specs=[_fixed(s) if WILD.search(s) else os.path.dirname(s) or '.' for s in (pos if given else pos[1:])]
        dirs=[d for n in named for d in n.split(';') if d]
        # With /d:, findstr looks for each file spec inside each listed folder, not in the working folder.
        return [os.path.join(d,s) for d in dirs for s in specs or ['.']] if dirs else specs
    if prog=='find' and posix:
        i=0
        while i<len(args) and args[i] in ('-H','-L','-P') or (i<len(args) and args[i].startswith('-O')):i+=1
        roots=[]
        for a in args[i:]:
            if a.startswith(('-','(','!',')')):break
            roots.append(a)
        return roots
    if prog in ('fd','fdfind'):
        cut=next((k for k,a in enumerate(args) if a in ('-x','--exec','-X','--exec-batch')),len(args))
        flags,pos,values=_split(args[:cut],FD_SHORT,FD_LONG+('search-path','base-directory'))
        searched=[v for k,v in values if k=='search-path']
        base=next((v for k,v in values if k=='base-directory'),None)
        roots=searched or pos[1:]
        if base is not None:return [os.path.join(base,r) for r in roots] or [base]
        return roots
    if prog=='tree':
        flags,pos,values=_split([a for a in args if not re.fullmatch(r'/[A-Za-z]',a)],TREE_SHORT,TREE_LONG)
        return pos
    if prog in ('ls','dir') and posix:
        flags,pos,values=_split(args,LS_SHORT,LS_LONG)
        if _short(flags,'R',LS_SHORT) or '--recursive' in flags:return pos
        if prog=='dir' and _cmd_switch(args,{'s'}):return [_fixed(a) for a in args if not a.startswith(('/','-'))]
    if prog in ('get-childitem','gci','childitem','ls','dir','copy-item','cpi','copy','cp') and (ps or grammar is None):
        if prog=='dir' and _cmd_switch(args,{'s'}):return [_fixed(a) for a in args if not a.startswith(('/','-'))]
        recursive,roots=_ps_roots(args)
        if recursive:return roots
    if prog=='cp' and posix:
        flags,pos,values=_split(args,CP_SHORT,CP_LONG)
        if _short(flags,'rRa',CP_SHORT) or any(f in ('--recursive','--archive') for f in flags):
            return pos if any(k in ('t','target-directory') for k,_ in values) else pos[:-1]
    if prog in ('robocopy','xcopy'):
        if not _cmd_switch(args,{'s','e','mir'}):return None
        pos=[a for a in args if not a.startswith(('/','-'))]
        return pos[:1]
    if prog=='rsync':
        flags,pos,values=_split(args,RSYNC_SHORT,RSYNC_LONG)
        if _short(flags,'ra',RSYNC_SHORT) or any(f in ('--recursive','--archive') for f in flags):
            return [p for p in pos[:-1] if not re.match(r'[^/\\]{2,}:',p)]   # host:path is remote
    return None


def _candidates(word):
    """The path-like parts of a shell word: the word, or an option's attached value (--file=x, -Path:x), and any absolute path
    inside it."""
    if '://' in word:return []
    out=[]
    if word.startswith('-'):
        value=word.split('=',1)[1] if '=' in word else word.split(':',1)[1] if ':' in word else ''
        if value:out.append(value)
    else:out.append(word)
    return out+[p for p in ABSOLUTE.findall(word) if p not in out]


def _redirects(text,ps):
    """(text without its redirections, their target words): `> out.txt`, `>>f`, `2> f`, `*> f`, `&> f` and `< in` are no
    arguments of the command, so they must not count as its search roots. A descriptor copy (2>&1), a here-document's
    delimiter (<<EOF) and a process substitution (<(cmd)) name no file."""
    out=[]
    targets=[]
    state=None
    i=0
    n=len(text)
    while i<n:
        ch=text[i]
        if state:
            out.append(ch)
            if ch==state:state=None
            elif ch=='\\' and state=='"' and not ps and i+1<n:
                out.append(text[i+1])
                i+=1
            i+=1
            continue
        if ch in '\'"':
            state=ch
        elif (ch=='\\' and not ps) or (ch=='`' and ps):
            out.append(text[i:i+2])
            i+=2
            continue
        elif ch in '<>' and text[i+1:i+2]!='(':
            j=i
            while j<n and text[j] in '<>&|':j+=1
            op=text[i:j]
            if out and re.fullmatch(r'\d|\*|&',out[-1]) and (len(out)<2 or out[-2].isspace() or out[-2] in ';|&('):out.pop()   # 2> *> &>
            if op.endswith('&') and re.match(r'\d|-',text[j:j+1]):
                i=j+1
                out.append(' ')
                continue
            while j<n and text[j] in ' \t':j+=1
            k=j
            quote=None
            while k<n and (quote or not (text[k].isspace() or text[k] in ';|&<>()')):
                if quote:
                    if text[k]==quote:quote=None
                elif text[k] in '\'"':quote=text[k]
                k+=1
            word=text[j:k].strip('\'"')
            if word and not op.startswith('<<'):targets.append(word)
            out.append(' ')
            i=k
            continue
        out.append(ch)
        i+=1
    return ''.join(out),targets


CD=('cd','chdir','pushd','set-location','sl')
TEXT_ONLY=('echo','printf','write-host','write-output')   # their words are printed, never opened
WRAPPER_GRAMMAR={'bash':'posix','sh':'posix','zsh':'posix','dash':'posix','pwsh':'powershell','powershell':'powershell'}


def shell_reach(text,grammar,cwd,found,depth=0):
    """(kind, folder, path or root) for the first part of a shell command that reaches into a hidden folder, else None.
    Each command of a chain, pipe, $( ) and shell wrapper (bash -c "...", cmd /c ...) is judged on its own, and cd moves the
    working folder of the commands after it. Living Memory's own commands (alm, living_memory.py) are skipped."""
    from .shell_guard import ASSIGNMENT,INTERPRETER,PREFIX_COMMANDS,SHELL_WRAPPERS,_command_words,_names_memory
    if depth>4 or not text:return None
    text,targets=_redirects(text,grammar=='powershell')
    for value in targets:   # a redirection target is judged as a path the command names (2c), never as a search root
        path=_absolute(value,cwd)
        if os.path.isabs(os.path.expanduser(os.path.expandvars(value))) or SEPARATORS.search(value) or os.path.lexists(path):
            hit=inside(path,found)
            if hit:return 'read',hit,value
    layout=[]
    scanned=_command_words(text,grammar=='powershell',layout)
    if scanned is None:   # a quote left open: judge the absolute paths unless a memory command is in it
        if _names_memory(re.split(r'''[\s;&|()"'`{}<>=,]+''',text)):return None
        for path in ABSOLUTE.findall(text):
            hit=inside(_absolute(path,cwd),found)
            if hit:return 'read',hit,path
        return None
    commands,nested=scanned
    state={'cwd':str(cwd)}
    posix_ps=grammar=='powershell' and os.sep=='/'   # pwsh on macOS and Linux takes \ as a path separator (its escape is `)

    def judge(words,depth):
        i=0
        while i<len(words) and (words[i][0].lower() in PREFIX_COMMANDS or ASSIGNMENT.match(words[i][0]) or words[i][0].startswith('-')
                                or re.fullmatch(r'/[A-Za-z]',words[i][0])):
            i+=1
        head=words[i:]
        if not head:return None
        prog=SEPARATORS.split(head[0][0])[-1].lower().removesuffix('.exe')
        if _names_memory([head[0][0]]):return None
        if INTERPRETER.fullmatch(prog):
            script=next((w for w,_ in head[1:] if not w.startswith('-')),None)
            if script is not None and _names_memory([script]):return None
        here=state['cwd']
        if prog in SHELL_WRAPPERS:
            inner=WRAPPER_GRAMMAR.get(prog,grammar)
            first=next((w for w in head[1:] if not (w[0].startswith('-') or re.fullmatch(r'/[A-Za-z]',w[0]))),None)
            if first is not None and not first[1]:   # cmd /c dir /s "src": one command, its quoted words are its arguments
                return judge(head[1:],depth+1)
            for word,quoted in head[1:]:   # bash -c "rg x": each quoted word is a script
                if quoted:
                    hit=shell_reach(word,inner,here,found,depth+1)
                    if hit:return hit
            return judge([w for w in head[1:] if not w[1]],depth+1)
        args=[w for w,_ in head[1:]]
        quoted={w for w,q in head[1:] if q} if grammar=='posix' else set()   # PowerShell -Path expands [ ] even when quoted
        logical=prog in CD and '-P' not in args   # cd link/.. goes to the link's own folder, not its target's parent
        for word in [head[0][0]]*bool(SEPARATORS.search(head[0][0]))+(args if prog not in TEXT_ONLY else []):
            for value in _candidates(word):
                if posix_ps:value=value.replace('\\','/')
                path=_absolute(value,here)
                if not (os.path.isabs(os.path.expanduser(os.path.expandvars(value))) or SEPARATORS.search(value) or os.path.lexists(path)):continue
                hit=inside(os.path.normpath(path) if logical else path,found)
                if hit:return 'read',hit,value
        if prog in CD:
            target=next((a for a in args if not a.startswith('-')),None)
            if target and posix_ps:target=target.replace('\\','/')
            if target:state['cwd']=os.path.normpath(_absolute(target,here))   # cd is logical: cd link/.. is the link's folder
            return None
        roots=_roots(prog,args,grammar,here)
        if roots is None or not roots and state.get('piped') and prog in ('rg','ripgrep','ag','ack') and not {'--files','-f','-g'}&set(args):return None   # it searches the pipe
        for root in roots or ['.']:
            hit=_root(root,here,found,root in quoted)
            if hit:return hit[0],hit[1],os.path.normpath(_absolute(_literal(root,here,root in quoted),here))
        return None

    # A POSIX ( ) group is a subshell: a cd inside it ends with it. PowerShell and cmd groups share the caller's folder.
    frames=[]   # [(group number, working folder outside it)]
    for words,(groups,subs,piped) in zip(commands,layout):
        if grammar=='posix':
            while frames and (len(frames)>len(groups) or frames[-1][0]!=groups[len(frames)-1]):state['cwd']=frames.pop()[1]
            frames+=[(g,state['cwd']) for g in groups[len(frames):]]
        for k in subs:   # a $( ) runs where its command runs, after the cd commands before it
            hit=shell_reach(nested[k],grammar,state['cwd'],found,depth+1)
            if hit:return hit
        state['piped']=piped
        hit=judge(words,depth)
        if hit:return hit
    return None


def deny_text(kind,folder,shown,shell=False):
    """The refusal: it names the folder's title and where it lies, never anything it holds."""
    _,path,title=folder
    if kind=='read':
        return (f'Living Memory: {shown} is in the hidden document folder "{title}"; agents may not read, search or list its files. '
                'Tell the user if the task needs them.')
    try:rel=os.path.relpath(path,shown)
    except ValueError:rel=path
    where=path if rel.startswith('..') else rel.replace('\\','/')
    return (f'Living Memory: this {"command" if shell else "search"} would reach into the hidden document folder "{title}" ({where} under {shown}); '
            'agents may not read, search or list its files. Search a narrower path instead: a subfolder or file that does not contain it.')
