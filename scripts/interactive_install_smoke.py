"""Run an install the way a person at a terminal does, on macOS or Linux, and check what they would see.

The command runs with stderr on a pseudo-terminal that is also its controlling terminal, so `/dev/tty` works. Stdin is
that terminal too (`--stdin tty`), or an empty pipe as under `curl | sh` (`--stdin pipe`), where install.sh must read the
answers from `/dev/tty`. Each `--answer PATTERN TEXT` types TEXT and Enter the first time the regular expression PATTERN
appears in the output; a prompt that does not appear is not an error. Each `--want TEXT` must be in the output once the
command ends. The output is printed at the end, and stdout goes to `--stdout FILE` (default: the terminal).

    python scripts/interactive_install_smoke.py --stdin pipe --answer 'Memory folder' '' --want 'Living Memory is installed.' -- sh install.sh

Exit 0 when the command exits 0 and every --want text is there, else 1. Used by the bootstrap-smoke job of
.github/workflows/python-versions.yml; it needs POSIX (pty, termios)."""
import argparse,os,re,select,subprocess,sys,time


def run(command,answers,stdin='tty',stdout=None,timeout=900):
    """(exit code or None on timeout, the terminal output) of command, typing each answer when its pattern first appears."""
    import fcntl,termios
    master,slave=os.openpty()
    out=open(stdout,'wb') if stdout else None

    def controlling_terminal():   # runs in the child after setsid: stderr (the pty) becomes the controlling terminal
        fcntl.ioctl(2,termios.TIOCSCTTY,0)

    child=subprocess.Popen(command,stdin=subprocess.PIPE if stdin=='pipe' else slave,stdout=out or slave,stderr=slave,
                           start_new_session=True,preexec_fn=controlling_terminal)
    os.close(slave)
    if child.stdin:child.stdin.close()   # an empty pipe: what is left of stdin under `curl | sh`
    pending=[(re.compile(pattern),text) for pattern,text in answers]
    seen,deadline='',time.monotonic()+timeout
    try:
        while time.monotonic()<deadline:
            ready,_,_=select.select([master],[],[],0.5)
            if ready:
                try:chunk=os.read(master,4096)
                except OSError:chunk=b''   # Linux reports the closed terminal as EIO
                if not chunk:break
                seen+=chunk.decode('utf-8','replace')
                for item in list(pending):
                    if item[0].search(seen):
                        os.write(master,(item[1]+'\n').encode())
                        pending.remove(item)
            elif child.poll() is not None:break
        else:
            child.kill()
            return None,seen
        return child.wait(timeout=60),seen
    finally:
        os.close(master)
        if out:out.close()


def main():
    parser=argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--stdin',choices=['tty','pipe'],default='tty')
    parser.add_argument('--answer',nargs=2,action='append',default=[],metavar=('PATTERN','TEXT'))
    parser.add_argument('--want',action='append',default=[])
    parser.add_argument('--stdout')
    parser.add_argument('--timeout',type=int,default=900)
    parser.add_argument('command',nargs=argparse.REMAINDER)
    args=parser.parse_args()
    command=args.command[1:] if args.command[:1]==['--'] else args.command
    if not command:parser.error('give the command after --')
    code,seen=run(command,args.answer,args.stdin,args.stdout,args.timeout)
    print(seen)
    missing=[text for text in args.want if text not in seen]
    if code is None:print(f'FAILED: no exit within {args.timeout} s (an unanswered prompt?)')
    elif code:print(f'FAILED: exit {code}')
    for text in missing:print(f'FAILED: not in the output: {text}')
    return 0 if code==0 and not missing else 1


if __name__=='__main__':
    sys.exit(main())
