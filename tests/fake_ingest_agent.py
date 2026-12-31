"""The fake agent scripts/ingest_run.py drives in tests/test_ingest_run.py: it reads the prompt, captures a digest per listed file
through the real LM CLI against a temp store, and prints a JSON report with a cost. No real claude or codex process starts.

    python fake_ingest_agent.py ROOT CLI CWD CALLS [--cost N] [--fail] [--confirm-stale] [--update-stale] [--skip-util]
                                [--fail-util] [--no-failed-key] [--denials] [--wrap]   (prompt on stdin)

run() is the same agent in-process: `call(cli_argv)` runs one CLI command and returns (exit code, stdout, stderr)."""
import json,re,subprocess,sys
from pathlib import Path

def run(argv,prompt,call):
    """(exit code, stdout, stderr) of one agent run."""
    root,cli,cwd,calls,*options=argv
    cost=float(options[options.index('--cost')+1]) if '--cost' in options else 0.5
    with open(calls,'a',encoding='utf-8') as f:f.write(json.dumps(prompt)+'\n')
    if '--fail' in options:return 3,'',''
    digested,confirmed,skipped,failed,items=[],[],[],[],[]
    for line in prompt.splitlines():
        old=re.match(r'^   old digest: (\S+) ',line)
        if old and items:items[-1][-1]=old[1];continue
        found=re.match(r'^\d+\. ("(?:[^"\\]|\\.)*") \((\w+), (\d+) bytes, ([\w, ]+?), up to [\d,]+ characters(, no --file)?\) read: (.+)$',line)
        if found:items.append([found,None])
    class Failed(Exception):pass
    def lm(*args):
        code,out,err=call(['--root',root,'--domain','demo','--cwd',cwd,*args])
        if code:raise Failed(out+err)
        return json.loads(out)
    try:
        for found,ref in items:
            path=json.loads(found[1]);kind=found[2];status=found[4];abs_=found[6]
            if ref and '--confirm-stale' in options:
                lm('confirm',ref,'--expected-revision',lm('read',ref,'--metadata-only')['revision']);confirmed.append(path);continue
            if ref and '--update-stale' in options:
                lm('update',ref,'--expected-revision',lm('read',ref,'--metadata-only')['revision'],'--set-detail',f'**Facts:** {path} was updated in place ({path}:1).');digested.append(path);continue
            if '--skip-util' in options and path.endswith('util.py'):skipped.append({'path':path,'reason':'trivial'});continue
            if '--fail-util' in options and path.endswith('util.py'):failed.append({'path':path,'reason':'capture blocked'});continue
            wording=len(Path(abs_).read_text(encoding='utf-8'))
            args=['capture','--type','decision' if kind=='adr' else 'knowledge',
                  '--title',f'{path}: a {kind} file of the kb','--summary',f'What {path} is.','--detail',f'**Facts:** {path} is {status}, {wording} characters long ({path}:1).',
                  '--subject','project','--concern','architecture','--source',path]
            if not found[5]:args+=['--file',path]
            lm(*args)
            digested.append(path)
    except Failed as exc:return 4,'',str(exc)
    report={'digested':digested,**({'confirmed':confirmed} if confirmed else {}),'skipped':skipped,**({'failed':failed} if '--no-failed-key' not in options else {})}
    denials=[{'tool_name':'PowerShell','tool_input':{'command':'Remove-Item '+'x'*1200}}] if '--denials' in options else []
    if '--wrap' in options:return 0,json.dumps({'type':'result','is_error':False,'total_cost_usd':cost,'permission_denials':denials,'result':'Done.\n'+json.dumps(report)}),''
    return 0,json.dumps({**report,'cost_usd':cost}),''

def _subprocess_call(cli):
    def call(argv):
        done=subprocess.run([sys.executable,cli,*argv],capture_output=True,text=True,encoding='utf-8')
        return done.returncode,done.stdout,done.stderr
    return call

if __name__=='__main__':
    code,out,err=run(sys.argv[1:],sys.stdin.read(),_subprocess_call(sys.argv[2]))
    print(out);print(err,file=sys.stderr);sys.exit(code)
