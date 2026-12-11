import os,re,sys,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
from core import browser_print as bp

# A small complete PDF: a catalog, n pages, an outline of (title, page) bookmarks, and the cross-reference table that
# browser_print.outline reads. Titles go in as UTF-16 hex when they are not ASCII, as browsers write them.
MAKE_PDF=r'''
def make_pdf(n,marks=()):
    def text(t):
        return '<FEFF%s>'%t.encode('utf-16-be').hex().upper() if any(ord(c)>126 for c in t) else '('+t.replace('\\','\\\\').replace('(','\\(').replace(')','\\)')+')'
    pages=list(range(3,3+n));first=3+n;items=list(range(first+1,first+1+len(marks)))
    objs={1:'<< /Type /Catalog /Pages 2 0 R /Outlines %d 0 R >>'%first,2:'<< /Type /Pages /Kids [%s] /Count %d >>'%(' '.join('%d 0 R'%k for k in pages),n)}
    for k in pages:objs[k]='<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >>'
    objs[first]='<< /Type /Outlines'+(' /First %d 0 R /Last %d 0 R'%(items[0],items[-1]) if items else '')+' >>'
    for i,(k,(t,pg)) in enumerate(zip(items,marks)):
        objs[k]='<</Title %s /Dest [%d 0 R /XYZ 0 792 0] /Parent %d 0 R%s>>'%(text(t),pages[pg-1],first,' /Next %d 0 R'%items[i+1] if i+1<len(items) else '')
    out='%PDF-1.4\n';at={}
    for k in sorted(objs):at[k]=len(out);out+='%d 0 obj\n%s\nendobj\n'%(k,objs[k])
    size=max(objs)+1;x=len(out)
    out+='xref\n0 %d\n0000000000 65535 f \n'%size+''.join('%010d 00000 n \n'%at[k] for k in range(1,size))
    return (out+'trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n'%(size,x)).encode('latin-1')
'''
exec(MAKE_PDF)

FAKE='''import json,os,subprocess,sys,time
'''+MAKE_PDF+'''
args=sys.argv[1:];mode=os.environ.get('FAKE_MODE','ok')
if '--dump-dom' in args:
    # The drawing pass: the page back, marked ready unless FAKE_DOM says never (or only on the retry), logged on its own.
    from urllib.request import url2pathname
    from urllib.parse import urlparse
    log=os.environ['FAKE_LOG']+'.dump';runs=json.load(open(log)) if os.path.exists(log) else []
    runs.append(args);json.dump(runs,open(log,'w'))
    html=open(url2pathname(urlparse(args[-1]).path),encoding='utf-8').read();dom=os.environ.get('FAKE_DOM','ready')
    if dom=='ready' or dom=='retry' and len(runs)>1:html=html.replace('<html','<html data-alm-ready="1"',1) if '<html' in html else '<html data-alm-ready="1">'+html
    sys.stdout.write(html.replace('<!doctype html>','',1));sys.exit(0)
out=next(a.split('=',1)[1] for a in args if a.startswith('--print-to-pdf='))
json.dump({'argv':args,'cwd':os.getcwd(),'page':open(os.path.join(os.getcwd(),'page.html'),encoding='utf-8').read()},open(os.environ['FAKE_LOG'],'w'))
marks=json.loads(os.environ.get('FAKE_MARKS','[]'));n=int(os.environ.get('FAKE_PAGES','1'))
if os.environ.get('FAKE_GROW') and '<span class="pg">1' in open(os.path.join(os.getcwd(),'page.html'),encoding='utf-8').read():n+=1
def pdf(n):return make_pdf(n,marks)
if mode=='ok':open(out,'wb').write(pdf(n))
elif mode=='noisy':sys.stderr.write('e'*100000);sys.stderr.flush();open(out,'wb').write(pdf(2))
elif mode=='fail':open(out,'wb').write(b'%PDF-1.4 half');sys.stderr.write('render crashed\\n');sys.exit(3)
elif mode=='policy':sys.stderr.write('[1129/1:ERROR] Headless mode is disabled by policy (HeadlessModeEnabled)\\n');sys.exit(1)
elif mode=='junk':open(out,'wb').write(b'<html>not a pdf</html>')
elif mode=='partial':open(out,'wb').write(b'%PDF-1.4\\n1 0 obj')
elif mode=='silent':pass
elif mode=='hang':
    child=subprocess.Popen([sys.executable,'-c','import os,time;open(os.environ["FAKE_CHILD_PID"],"w").write(str(os.getpid()));time.sleep(120)'])
    open(os.environ['FAKE_PARENT_PID'],'w').write(str(os.getpid()));time.sleep(120)
'''

def alive(pid):
    if os.name=='nt':
        import ctypes
        k=ctypes.windll.kernel32;k.OpenProcess.restype=ctypes.c_void_p
        handle=k.OpenProcess(0x1000,False,pid)
        if not handle:return False
        code=ctypes.c_ulong();k.GetExitCodeProcess(ctypes.c_void_p(handle),ctypes.byref(code));k.CloseHandle(ctypes.c_void_p(handle))
        return code.value==259
    try:os.kill(pid,0);return True
    except OSError:return False

class Fake(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.dir=Path(self.tmp.name)
        self.script=self.dir/'fake_browser.py';self.script.write_text(FAKE,encoding='utf-8');self.exe=[sys.executable,str(self.script)]
        self.out=self.dir/'out'/'doc.pdf'
        self.env=patch.dict(os.environ,{'FAKE_LOG':str(self.dir/'log.json'),'FAKE_PARENT_PID':str(self.dir/'parent.pid'),'FAKE_CHILD_PID':str(self.dir/'child.pid')})
        self.env.start();self.addCleanup(self.env.stop)
    def run_fake(self,mode='ok',html='<p>hi</p>',**kw):
        with patch.dict(os.environ,{'FAKE_MODE':mode,'FAKE_PAGES':str(kw.pop('pages',1))}):return bp.print_pdf(html,self.out,browser=self.exe,**kw)
    def log(self):
        import json;return json.loads((self.dir/'log.json').read_text(encoding='utf-8'))
    def fails(self,mode,code,**kw):
        with self.assertRaises(bp.PrintError) as cm:self.run_fake(mode,**kw)
        self.assertEqual(cm.exception.reason_code,code);return cm.exception

class Print(Fake):
    def test_argv_page_profile_and_no_budget_without_diagrams(self):
        out=self.run_fake(html='<h1>T</h1>');log=self.log()
        # The browser runs in the temp folder; on macOS its cwd reads /private/var/... for the /var/... the argv names.
        folder=Path(next(a.split('=',1)[1] for a in log['argv'] if a.startswith('--user-data-dir='))).parent
        self.assertEqual(Path(log['cwd']).resolve(),folder.resolve())
        self.assertEqual(log['argv'],['--headless','--no-first-run','--no-default-browser-check','--disable-extensions','--disable-background-networking',
                                      '--disable-sync','--disable-component-update','--host-resolver-rules=MAP * ~NOTFOUND',f'--user-data-dir={folder/"profile"}',
                                      '--no-pdf-header-footer','--generate-pdf-document-outline',f'--print-to-pdf={folder/"out.pdf"}',(folder/'page.html').resolve().as_uri()])
        self.assertTrue(folder.name.startswith('alm-pdf-'));self.assertFalse(folder.exists())   # private temp folder, removed afterwards
        self.assertEqual(out['browser'],{'name':'custom','path':sys.executable})
    def dumps(self):
        import json;path=Path(str(self.dir/'log.json')+'.dump')
        runs=json.loads(path.read_text(encoding='utf-8')) if path.exists() else [];path.unlink(missing_ok=True);return runs
    def test_budget_flag_only_on_the_drawing_pass_and_capped(self):
        self.run_fake(diagrams=3);runs=self.dumps();self.assertEqual(len(runs),1);self.assertIn('--virtual-time-budget=18000',runs[0])
        self.assertEqual(runs[0][-2:-1],['--virtual-time-budget=18000']);self.assertIn('--dump-dom',runs[0]);self.assertNotIn('--print-to-pdf',' '.join(runs[0]))
        self.assertFalse([a for a in self.log()['argv'] if a.startswith('--virtual-time-budget')])   # the print pass runs no script
        self.run_fake(diagrams=200);self.assertIn('--virtual-time-budget=60000',self.dumps()[0])
        self.run_fake(diagrams=0);self.assertEqual(self.dumps(),[])
        self.assertEqual(self.log()['argv'][-1][:8],'file:///')
    def test_default_timeout_adds_the_budget_to_the_drawing_pass(self):
        seen=[];real=bp._run
        def spy(argv,cwd,timeout,**kw):seen.append(timeout);return real(argv,cwd,timeout,**kw)
        with patch.object(bp,'_run',spy):self.run_fake(diagrams=3);self.run_fake();self.run_fake(timeout=5)
        self.assertEqual(seen,[78,60,60,5])
    def test_the_drawn_page_is_printed_without_scripts(self):
        page=('<!doctype html>\n<html lang="en"><head><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; script-src \'unsafe-inline\'">'
              '</head><body><figure class="diagram" data-fit="landscape"><div class="diagram-view"><svg></svg></div></figure>'
              '<figure class="diagram"><p class="diagram-error">x</p></figure><script>var a="</p>";</script><SCRIPT type="x">y</SCRIPT></body></html>')
        out=self.run_fake(html=page,diagrams=2);printed=self.log()['page']
        self.assertTrue(printed.startswith('<!doctype html>\n<html data-alm-ready="1" lang="en">'),printed[:60])
        self.assertNotIn('<script',printed.lower());self.assertIn("script-src 'none'",printed);self.assertNotIn('unsafe-inline',printed)
        self.assertEqual(out['diagrams'],{'drawn':1,'failed':1,'turned':0,'landscape':1})
        self.assertNotIn('diagrams',self.run_fake(html=page))   # no diagrams: one pass, the page as written
        self.assertIn('<script>',self.log()['page'])
    def test_a_page_whose_diagrams_never_settle_is_tried_twice_then_refused(self):
        with patch.dict(os.environ,{'FAKE_DOM':'retry'}):self.run_fake(diagrams=1)
        runs=self.dumps();self.assertEqual([r[-2] for r in runs],['--virtual-time-budget=16000','--virtual-time-budget=32000'])
        with patch.dict(os.environ,{'FAKE_DOM':'never'}):e=self.fails('ok','diagrams_unsettled',diagrams=1)
        self.assertIn('32 s',e.detail);self.assertEqual(len(self.dumps()),2)
    TOC=('<!doctype html>\n<html><head></head><body><nav><a><span>One</span><span class="pg"></span></a><a><span>Two</span><span class="pg"></span></a>'
         '<a><span>Gone</span><span class="pg"></span></a></nav><h1>One</h1><h1>Two</h1><script>x()</script></body></html>')
    def contents(self,**env):
        import json
        env={'FAKE_MARKS':json.dumps([['One',1],['Body heading',2],['Two',3]]),**env}
        with patch.dict(os.environ,env):return self.run_fake(html=self.TOC,pages=3,contents=['One','Two','Gone'])
    def test_contents_are_numbered_from_the_bookmarks(self):
        out=self.contents();printed=self.log()['page']
        self.assertTrue(out['contents_numbered']);self.assertEqual(out['pages'],3);self.assertEqual(len(self.dumps()),1)   # one drawing pass
        self.assertEqual(re.findall(r'<span class="pg">([^<]*)</span>',printed),['1','3',''])   # an entry with no bookmark stays blank
        self.assertNotIn('<script',printed)
    def test_numbers_that_add_a_page_are_dropped(self):
        out=self.contents(FAKE_GROW='1')
        self.assertFalse(out['contents_numbered']);self.assertEqual(out['pages'],3)   # the first print, unnumbered
        self.assertEqual(bp.page_count(self.out.read_bytes()),3)
        out=self.contents(FAKE_MARKS='[]');self.assertFalse(out['contents_numbered'])   # no bookmarks: no second print
    def test_outline_reads_titles_pages_and_odd_strings(self):
        data=make_pdf(3,[('Chapter one',1),('Café (draft)',2),('Back\\slash',3)])
        self.assertEqual(bp.outline(data),[('Chapter one',1),('Café (draft)',2),('Back\\slash',3)])
        self.assertEqual(bp.contents_pages(data,['Café  (draft)','Chapter one','Back\\slash']),[2,None,3])   # in order only
        self.assertEqual(bp.outline(make_pdf(2)),[]);self.assertEqual(bp.outline(b'%PDF-1.4\n%%EOF\n'),[])
        self.assertEqual(bp._pdf_string(b'/Title (a\\050b\\)\\\nc)',b'Title'),'a(b)c')   # octal, escaped paren, line continuation
        self.assertEqual(bp.fill_contents('<span class="pg"></span>x<span class="pg"></span>',[7]),'<span class="pg">7</span>x<span class="pg"></span>')
    def test_pages_bytes_and_atomic_replace(self):
        self.out.parent.mkdir();self.out.write_bytes(b'old')
        out=self.run_fake(pages=3);data=self.out.read_bytes()
        self.assertEqual((out['ok'],out['path'],out['pages'],out['bytes']),(True,str(self.out),3,len(data)));self.assertTrue(data.startswith(b'%PDF-'))
        self.assertEqual(sorted(p.name for p in self.out.parent.iterdir()),['doc.pdf'])
    def test_missing_output_folder_is_created(self):
        self.out=self.dir/'a'/'b'/'c.pdf';self.assertEqual(self.run_fake()['pages'],1);self.assertTrue(self.out.is_file())
    def test_noisy_stderr_does_not_stop_the_print(self):
        self.assertEqual(self.run_fake('noisy')['pages'],2)
    def test_failures_leave_the_old_file_and_no_temp(self):
        self.out.parent.mkdir()
        for mode,why in (('fail','exit code 3: render crashed'),('junk','the output is not a complete PDF'),('partial','the output is not a complete PDF'),('silent','no PDF written')):
            with self.subTest(mode=mode):
                self.out.write_bytes(b'old')
                err=self.fails(mode,'browser_failed');self.assertEqual(err.detail,why)
                self.assertEqual(self.out.read_bytes(),b'old');self.assertEqual([p.name for p in self.out.parent.iterdir()],['doc.pdf'])
                self.assertFalse(Path(self.log()['cwd']).exists())
    def test_failure_without_old_file_leaves_nothing(self):
        self.fails('junk','browser_failed');self.assertFalse(self.out.exists())
        self.assertFalse(self.out.parent.exists() and list(self.out.parent.iterdir()))
    def test_headless_policy_is_named(self):
        err=self.fails('policy','browser_failed');self.assertIn('HeadlessModeEnabled policy blocks headless mode',err.detail)
    def test_timeout_kills_the_browser_and_its_children(self):
        start=time.monotonic();err=self.fails('hang','browser_timeout',timeout=3)
        self.assertLess(time.monotonic()-start,60);self.assertIn('3 s',err.detail)
        self.assertFalse(self.out.exists());self.assertFalse(Path(self.log()['cwd']).exists())
        for name in ('parent.pid','child.pid'):
            pid=int((self.dir/name).read_text());end=time.monotonic()+10
            while alive(pid) and time.monotonic()<end:time.sleep(0.1)
            self.assertFalse(alive(pid),name)
    def test_browser_argument_checks(self):
        with self.assertRaises(bp.PrintError) as cm:bp.print_pdf('x',self.out,browser=str(self.dir/'none.exe'))
        self.assertEqual(cm.exception.reason_code,'browser_unavailable')
        shim=self.dir/'edge.cmd';shim.write_text('@echo off')
        with self.assertRaises(bp.PrintError) as cm:bp.print_pdf('x',self.out,browser=str(shim))
        self.assertEqual(cm.exception.reason_code,'browser_unsupported')
        with patch.dict(os.environ,{'LIVING_MEMORY_BROWSER':str(self.dir/'missing.exe')}),self.assertRaises(bp.PrintError) as cm:bp.print_pdf('x',self.out)
        self.assertEqual(cm.exception.reason_code,'browser_unavailable')
        with patch.object(bp,'_run',side_effect=OSError('no such file')),self.assertRaises(bp.PrintError) as cm:bp.print_pdf('x',self.out,browser=self.exe)
        self.assertEqual(cm.exception.reason_code,'browser_unavailable');self.assertFalse(self.out.exists())
    @unittest.skipIf(os.name=='nt','POSIX file modes')
    def test_the_pdf_is_private_to_the_user(self):
        old=os.umask(0o022)
        try:self.run_fake()
        finally:os.umask(old)
        self.assertEqual(self.out.stat().st_mode&0o777,0o600)
    def test_the_destination_temp_is_made_with_mkstemp_in_its_folder(self):
        made=[];real=tempfile.mkstemp
        def spy(*a,**kw):
            made.append(kw.get('dir'));return real(*a,**kw)
        with patch.object(bp.tempfile,'mkstemp',spy):self.run_fake()
        self.assertEqual(made,[self.out.parent]);self.assertEqual(sorted(p.name for p in self.out.parent.iterdir()),['doc.pdf'])
    def test_cleanup_runs_when_the_job_object_fails_or_an_interrupt_comes(self):
        # The browser hangs; the job object raises (or the wait is interrupted): the browser and its child are still killed.
        def boom(process):raise KeyboardInterrupt
        for target in ('_Job','wait') if os.name=='nt' else ('wait',):   # the job object exists only on Windows
            with self.subTest(target=target):
                for name in ('parent.pid','child.pid'):(self.dir/name).unlink(missing_ok=True)
                real_popen=bp.subprocess.Popen
                def popen(*a,**kw):
                    p=real_popen(*a,**kw)
                    if target=='wait':
                        real_wait=p.wait;calls=[0]
                        def wait(timeout=None):
                            calls[0]+=1
                            if calls[0]==1:
                                end=time.monotonic()+30
                                while not (self.dir/'child.pid').exists() and time.monotonic()<end:time.sleep(0.05)
                                raise KeyboardInterrupt
                            return real_wait(timeout)
                        p.wait=wait
                    else:
                        end=time.monotonic()+30
                        while not (self.dir/'child.pid').exists() and time.monotonic()<end:time.sleep(0.05)
                    return p
                patches=[patch.object(bp.subprocess,'Popen',popen)]+([patch.object(bp.agent,'_Job',side_effect=boom)] if target=='_Job' else [])
                for p in patches:p.start()
                try:
                    with self.assertRaises(KeyboardInterrupt):self.run_fake('hang',timeout=60)
                finally:
                    for p in patches:p.stop()
                for name in ('parent.pid','child.pid'):
                    pid=int((self.dir/name).read_text());end=time.monotonic()+15
                    while alive(pid) and time.monotonic()<end:time.sleep(0.1)
                    self.assertFalse(alive(pid),(target,name))
                self.assertFalse(Path(self.log()['cwd']).exists())
    @unittest.skipUnless(os.name=='nt','taskkill')
    def test_without_a_job_object_the_tree_is_killed_with_a_bounded_taskkill(self):
        class NoJob:
            handle=None
            def __init__(self,process):pass
            def kill(self):pass
            def close(self):pass
        seen=[];real=bp.subprocess.run
        def run(argv,*a,**kw):
            seen.append((argv[0],kw.get('timeout')));return real(argv,*a,**kw)
        with patch.object(bp.agent,'_Job',NoJob),patch.object(bp.subprocess,'run',run):self.run_fake()
        self.assertEqual(seen,[('taskkill',10)])
    def test_page_count(self):
        self.assertEqual(bp.page_count(b'<< /Type /Pages /Count 2 >> << /Type /Page >> <</Type/Page/Parent 2 0 R>> /Type /PageLabel'),2)

class Find(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.dir=Path(self.tmp.name)
    def make(self,*parts):
        p=self.dir.joinpath(*parts);p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b'');return str(p)
    def test_env_override(self):
        edge=self.make('bin','msedge.exe')
        self.assertEqual(bp.find_browser({'LIVING_MEMORY_BROWSER':edge}),{'ok':True,'path':edge,'name':'edge','source':'env'})
        self.assertEqual(bp.find_browser({'LIVING_MEMORY_BROWSER':self.make('bin','mybrowser')})['name'],'custom')
        for value,code in (('msedge.exe','browser_unavailable'),(str(self.dir/'gone.exe'),'browser_unavailable'),(self.make('bin','edge.cmd'),'browser_unsupported'),
                           (self.make('bin','edge.BAT'),'browser_unsupported')):
            with self.subTest(value=value):
                out=bp.find_browser({'LIVING_MEMORY_BROWSER':value});self.assertEqual((out['ok'],out['reason_code']),(False,code));self.assertTrue(out['detail'])
    def test_windows_order(self):
        env={'ProgramFiles(x86)':str(self.dir/'x86'),'ProgramFiles':str(self.dir/'pf'),'LOCALAPPDATA':str(self.dir/'local')}
        with patch.object(bp,'_system',return_value='windows'),patch.object(bp,'_registry',return_value=[]) as reg:
            self.assertEqual(bp.find_browser(env)['reason_code'],'browser_unavailable')
            chrome=self.make('x86',*bp.WIN_CHROME.split('/'))
            self.assertEqual(bp.find_browser(env),{'ok':True,'path':chrome,'name':'chrome','source':'default'})
            reg.side_effect=lambda exe:[self.make('reg',exe)] if exe=='chrome.exe' else []
            self.assertEqual(bp.find_browser(env)['source'],'registry')   # App Paths before the Chrome folders
            edge=self.make('local',*bp.WIN_EDGE.split('/'))
            self.assertEqual(bp.find_browser(env),{'ok':True,'path':edge,'name':'edge','source':'default'})
            edge2=self.make('pf',*bp.WIN_EDGE.split('/'));self.assertEqual(bp.find_browser(env)['path'],edge2)   # Program Files before LOCALAPPDATA
            self.assertEqual(bp.find_browser({**env,'ProgramFiles':'relative'})['path'],edge)
    @unittest.skipUnless(os.name=='nt','winreg')
    def test_registry_lookup_tolerates_missing_keys(self):
        self.assertEqual(bp._registry('alm-no-such-browser.exe'),[])
    def test_mac_order(self):
        env={'HOME':str(self.dir/'home')}
        with patch.object(bp,'_system',return_value='mac'),patch.object(bp,'MAC_ROOTS',(str(self.dir/'apps'),)):
            self.assertFalse(bp.find_browser(env)['ok'])
            chromium=self.make('home','Applications',*bp.MAC_APPS[2][1].split('/'))
            self.assertEqual(bp.find_browser(env),{'ok':True,'path':chromium,'name':'chromium','source':'default'})
            chrome=self.make('apps',*bp.MAC_APPS[1][1].split('/'));self.assertEqual(bp.find_browser(env)['path'],chrome)
            edge=self.make('home','Applications',*bp.MAC_APPS[0][1].split('/'));self.assertEqual(bp.find_browser(env)['path'],edge)
    def test_linux_path(self):
        found={'google-chrome-stable':self.make('usr','google-chrome-stable'),'chromium':self.make('usr','chromium')}
        with patch.object(bp,'_system',return_value='linux'),patch.object(bp.shutil,'which',side_effect=lambda c,path=None:found.get(c)) as which:
            self.assertEqual(bp.find_browser({'PATH':'/usr/bin'}),{'ok':True,'path':found['google-chrome-stable'],'name':'chrome','source':'path'})
            self.assertEqual(which.call_args_list[0].kwargs['path'],'/usr/bin')
            found.pop('google-chrome-stable');self.assertEqual(bp.find_browser({})['name'],'chromium')
            found.clear();self.assertEqual(bp.find_browser({})['reason_code'],'browser_unavailable')
    def test_every_source_needs_an_absolute_executable(self):
        rel=Path('alm-rel-'+self.dir.name)/'chromium';shim=self.make('reg','chrome.cmd');old=os.getcwd()
        os.chdir(self.dir)
        try:
            self.make(str(rel));self.assertTrue(rel.is_file())   # it exists relative to the working folder
            with patch.object(bp,'_candidates',return_value=[('chromium',str(rel),'path')]):self.assertEqual(bp.find_browser({})['reason_code'],'browser_unavailable')
            with patch.object(bp,'_candidates',return_value=[('chrome',shim,'registry')]):
                out=bp.find_browser({});self.assertEqual((out['ok'],out['reason_code']),(False,'browser_unsupported'))
            edge=self.make('pf','msedge.exe')
            with patch.object(bp,'_candidates',return_value=[('chromium',str(rel),'path'),('chrome',shim,'registry'),('edge',edge,'default')]):
                self.assertEqual(bp.find_browser({}),{'ok':True,'path':edge,'name':'edge','source':'default'})
        finally:os.chdir(old)
    def test_system(self):
        for plat,want in (('win32','windows'),('darwin','mac'),('linux','linux')):
            with patch.object(bp.sys,'platform',plat):self.assertEqual(bp._system(),want)

@unittest.skipUnless(os.environ.get('ALM_TEST_BROWSER')=='1','set ALM_TEST_BROWSER=1 to print with the installed browser')
class RealBrowser(unittest.TestCase):
    def test_letter_page_with_outline(self):
        found=bp.find_browser();self.assertTrue(found['ok'],found)
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/'real.pdf'
            html=('<!doctype html><html><head><meta charset="utf-8"><style>@page{size:Letter;margin:1in}h1{break-before:page}</style></head>'
                  '<body><h1>First</h1><p>One</p><h2>Sub</h2><h1>Second</h1><p>Two</p></body></html>')
            res=bp.print_pdf(html,out,paper='letter');data=out.read_bytes()
            self.assertEqual(res['browser'],{'name':found['name'],'path':found['path']});self.assertEqual(res['bytes'],len(data))
            self.assertGreaterEqual(res['pages'],2);self.assertIn(b'/Outlines',data)
            self.assertTrue(re.search(rb'/MediaBox\s*\[\s*0\s+0\s+612\s+792\s*\]',data))
    def test_contents_numbers_and_a_landscape_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/'real.pdf'
            html=('<!doctype html><html><head><meta charset="utf-8"><style>@page{size:Letter;margin:1in}@page wide{size:Letter landscape}'
                  'h1{break-before:page}.wide{page:wide}</style></head><body><nav><a>First<span class="pg"></span></a> <a>Second<span class="pg"></span></a></nav>'
                  '<h1>First</h1><p>One</p><div class="wide">Wide</div><h1>Second</h1><p>Two</p>'
                  '<script>document.documentElement.setAttribute("data-alm-ready","1")</script></body></html>')
            res=bp.print_pdf(html,out,paper='letter',contents=['First','Second']);data=out.read_bytes()
            self.assertTrue(res['contents_numbered'],res);self.assertEqual(bp.contents_pages(data,['First','Second']),[2,4])
            self.assertTrue(re.search(rb'/MediaBox\s*\[\s*0\s+0\s+792\s+612\s*\]',data))   # the named landscape page

if __name__=='__main__':unittest.main()
