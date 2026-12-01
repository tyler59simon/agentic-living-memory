"""Document folders, stage E: every file of a registered folder is a page. Agents read any file with `doc read --file` and stage
edits to text files (UTF-8, or cp1252 written back as cp1252) with `doc propose --file`; binary files, PDF and Word documents and
Hivemind's rich pages are read only, and the edit guard denies every direct edit. Design: DOCUMENT_FOLDERS.md."""
import builtins,contextlib,io,json,os,sqlite3,unittest
from pathlib import Path
from unittest.mock import patch
from test_docs_folder_proposals import Folder
from docfixture import junction
from test_sources import Kb
from core import extract,folder_docs,folder_policy,runtime,sources
from core.repository import digest


class Formats(unittest.TestCase):
    def test_kind_of_by_extension_and_bytes(self):
        cases=[('a.md',b'# x\n',('text','utf-8')),('a.md',b'\xef\xbb\xbf# x\n',('text','utf-8')),('a.md','café €'.encode('cp1252'),('text','cp1252')),
               ('a.py',b'',('text','utf-8')),('a.png',b'\x89PNG\r\n\x1a\n\x00\x00',('binary',None)),('a.txt',b'one\x00two',('binary',None)),
               ('a.pdf',b'%PDF-1.7 text',('pdf',None)),('a.DOCX',b'PK\x03\x04',('docx',None)),('a.hmdoc',b'{"blocks":[]}',('rich','utf-8')),
               ('a.canvas',b'{}',('rich','utf-8')),('a.canvas',b'\x00',('binary',None)),('new.pdf',None,('pdf',None)),('new.txt',None,('text','utf-8'))]
        cases+=[('a.txt',b'ok '+bytes([b]),('binary',None)) for b in (0x81,0x8D,0x8F,0x90,0x9D)]   # cp1252's undefined bytes
        for name,data,want in cases:
            with self.subTest(name=name,data=data):self.assertEqual(folder_policy.kind_of(name,data),want)
        cut='€'.encode()[:2]   # a character cut by the 8 KiB prefix the guard reads is not an error
        self.assertEqual(folder_policy.kind_of('a.txt',b'x'+cut,final=False),('text','utf-8'))


class Files(Folder):
    def test_text_files_read_propose_and_accept(self):
        for rel,data,body in (('a.txt',b'one\r\n',b'two\r\n'),('src/app.py',b'print(1)\n',b'print(2)\n'),('conf/settings.json',b'{"a": 1}',b'{"a": 2}')):
            with self.subTest(rel=rel):
                self.put(rel,data)
                read=self.read(rel)
                self.assertEqual((read['format'],read['read_only'],read['encoding'],read['text'],read['revision']),('text',False,'utf-8',data.decode(),digest(data)))
                self.assertNotIn('reason',read)
                pid=self.propose(rel,body)['id'];self.assertNotIn('encoding',self.record(pid))   # no encoding: UTF-8
                self.ok('proposals','accept',pid);self.assertEqual((self.nb/rel).read_bytes(),body)

    def test_a_cp1252_file_is_read_and_written_back_as_cp1252(self):
        old='Café menu\r\nPrice: 5 €\r\n';new='Café menu\r\nPrice: 6 € – à la carte\r\n'
        path=self.put('menu.md',old.encode('cp1252'))
        read=self.read('menu.md')
        self.assertEqual((read['format'],read['encoding'],read['text'],read['read_only']),('text','cp1252',old,False))
        self.assertEqual(read['revision'],digest(old.encode('cp1252')))   # the hash of the raw bytes
        read=self.ok('doc','read','--file',str(path),'--max-chars','4');self.assertEqual((read['text'],read['truncated']),('Café',True))
        pid=self.propose('menu.md',new.encode('utf-8'))['id']
        record=self.record(pid);self.assertEqual((record['encoding'],record['body']),('cp1252',new))
        done=self.ok('proposals','accept',pid)
        self.assertEqual(path.read_bytes(),new.encode('cp1252'));self.assertEqual(done['revision'],digest(new.encode('cp1252')))
        undo=self.ok('undo',done['operation_id']);self.assertTrue(undo['ok']);self.assertEqual(path.read_bytes(),old.encode('cp1252'))   # the old bytes exactly

    def test_a_cp1252_file_refuses_text_it_cannot_hold_and_writes_nothing(self):
        data='café\n'.encode('cp1252');path=self.put('menu.txt',data)
        code,text=self.fails('doc','propose','--file',str(path),'--base-revision',digest(data),'--body-file',self.body_file('café → 中\n'.encode()),actor='subagent')
        self.assertIn('cp1252',text);self.assertIn('U+2192',text)
        self.assertEqual(path.read_bytes(),data);self.assertEqual(self.listing(),[])
        pid=self.propose('menu.txt','café ok\n'.encode())['id']   # an edited accept follows the same rule
        code,text=self.fails('proposals','accept',pid,'--edited','--expected-revision',digest(data),stdin='中\n')
        self.assertIn('cp1252',text);self.assertEqual(path.read_bytes(),data);self.assertEqual(self.record(pid)['status'],'pending')
        self.ok('proposals','accept',pid,'--edited','--expected-revision',digest(data),stdin='café merged\n')
        self.assertEqual(path.read_bytes(),'café merged\n'.encode('cp1252'))

    def test_binary_pdf_docx_and_rich_files_are_read_only(self):
        files={'logo.png':b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR','blob.dat':b'ab\x00cd','odd.txt':b'ok \x81','paper.pdf':b'%PDF-1.7\n','memo.docx':b'PK\x03\x04',
               'board.canvas':b'{"nodes":[]}','page.hmdoc':b'{"type":"doc","content":[]}'}
        for rel,data in files.items():self.put(rel,data)
        for rel,data in files.items():
            with self.subTest(rel=rel):
                read=self.read(rel)
                kind=folder_policy.kind_of(rel,data)[0]
                self.assertEqual((read['format'],read['read_only'],read['revision']),(kind,True,digest(data)));self.assertTrue(read['reason'])
                if kind=='rich':self.assertEqual((read['text'],read['encoding']),(data.decode(),'utf-8'))
                else:self.assertIsNone(read['text']);self.assertNotIn('encoding',read)
                if kind in ('pdf','docx'):self.assertRegex(read['reason'],r'^(pdf_off|damaged): ')   # stage F: no text in these bytes (test_document_folder_extract)
                code,text=self.fails('doc','propose','--file',str(self.nb/rel),'--base-revision',digest(data),'--body-file',self.body_file(b'text'),actor='subagent')
                self.assertIn('read_only',text);self.assertIn('tell the user',text)
                self.assertEqual((self.nb/rel).read_bytes(),data)
        for rel in ('new.pdf','new.docx','new.hmdoc','sub/new.canvas'):   # a new file named like a read-only one
            with self.subTest(rel=rel):
                code,text=self.fails('doc','propose','--file',str(self.nb/rel),'--body-file',self.body_file(b'text'),actor='subagent');self.assertIn('read_only',text)
        self.assertEqual(self.listing(),[])

    def test_a_body_with_a_nul_character_is_refused(self):
        code,text=self.fails('doc','propose','--file',str(self.nb/'new.txt'),'--body-file',self.body_file(b'a\x00b'),actor='subagent')
        self.assertIn('NUL',text);self.assertFalse((self.nb/'new.txt').exists())

    def test_a_text_file_has_no_tasks(self):
        self.set('--visibility','injectable')
        self.put('todo.txt',b'- [ ] From a text file\n');self.put('plan.md',b'- [ ] From a page\n')
        tasks=[r['task'] for r in self.ok('open')['items'] if r['kind']=='page']
        self.assertEqual(tasks,['From a page'])

    def test_version_reports_docs_files(self):
        self.assertEqual(self.ok('version')['capabilities']['docs']['files'],1)


class Guard(Folder):
    def hook(self,tool,tool_input):
        payload={'cwd':str(self.base),'session_id':'s1','tool_name':tool,'tool_input':tool_input}
        with patch.dict(os.environ,{'LIVING_MEMORY_ROOT':str(self.root)}):return runtime.process('claude','pre-tool-use',payload,self.root)

    def test_text_files_get_the_propose_denial_and_read_only_files_the_read_only_one(self):
        self.put('app.py',b'print(1)\n');self.put('logo.png',b'\x89PNG\x00');self.put('a.pdf',b'%PDF');self.put('b.docx',b'PK');self.put('c.hmdoc',b'{}')
        for rel in ('app.py','new.txt','menu.md'):
            with self.subTest(rel=rel):
                deny=self.hook('Write',{'file_path':str(self.nb/rel)})['deny'];self.assertIn('doc propose --file',deny)
        for rel,label in (('logo.png','binary file'),('a.pdf','PDF'),('b.docx','Word document'),('c.hmdoc','Hivemind rich page'),('new.canvas','Hivemind rich page')):
            with self.subTest(rel=rel):
                deny=self.hook('Edit',{'file_path':str(self.nb/rel)})['deny']
                self.assertIn(f'is a {label} of document folder',deny);self.assertIn('doc read --file',deny);self.assertIn('Tell the user',deny)
                self.assertNotIn('doc propose',deny)
        self.assertNotIn('deny',self.hook('Write',{'file_path':str(self.nb/'.obsidian'/'x.json')}))   # dot-folders are not pages
        self.assertNotIn('deny',self.hook('Write',{'file_path':str(self.base/'elsewhere.py')}))

    def test_the_guard_reads_no_file_outside_registered_folders_and_only_the_first_8_kib_inside(self):
        outside=self.base/'other'/'x.py';outside.parent.mkdir();outside.write_bytes(b'x')
        inside=self.put('long.txt',b'a'*folder_policy.SNIFF_BYTES+b'\x81')   # binary only past the first 8 KiB
        self.assertIsNone(runtime.folder_rule(str(outside),str(self.base),self.root))   # primes the registry cache
        opened=[];real_open=builtins.open
        def spy(file,*args,**kw):
            opened.append(str(file));handle=real_open(file,*args,**kw)
            if str(file)==str(inside.resolve()) or Path(str(file)).name=='long.txt':
                read=handle.read
                def bounded(n=-1):
                    self.assertTrue(0<n<=folder_policy.SNIFF_BYTES,n);return read(n)
                handle.read=bounded
            return handle
        with patch('builtins.open',spy),patch.object(Path,'read_bytes',side_effect=AssertionError('read_bytes')):
            self.assertIsNone(runtime.folder_rule(str(outside),str(self.base),self.root))
            self.assertEqual(opened,[])
            self.assertEqual(runtime.folder_rule(str(inside),str(self.base),self.root)['kind'],'text')
        self.assertEqual([Path(p).name for p in opened if Path(p).parent.resolve()!=self.root.resolve()],['long.txt'])   # beside the registry files a hit reads


class Index(Kb):
    def set(self,folder,visibility='searchable'):
        code,result=self.cli('--json','doc','folder','set',str(folder),'--visibility',visibility);self.assertEqual(code,0,result)
    def rows(self):
        with contextlib.closing(sqlite3.connect(sources.db_path(self.root,'demo'))) as db:return db.execute('SELECT source,path,skipped FROM file').fetchall()

    def test_a_folder_in_a_bound_repo_is_indexed_once_by_its_own_source_with_any_text_file(self):
        book=self.repo/'book';(book/'sub').mkdir(parents=True)
        (book/'Guide.md').write_text('# Guide\n\nThe narwhal ledger guide.\n');(book/'sub'/'notes.txt').write_text('narwhal ledger notes in plain text\n')
        (book/'tool.xyz').write_text('narwhal ledger in an unknown extension\n');(book/'legacy.ini').write_bytes('narwhal ledger café\n'.encode('cp1252'))
        (book/'blob.dat').write_bytes(b'narwhal\x00ledger');(book/'paper.pdf').write_bytes(b'%PDF narwhal ledger')
        self.set(book);specs=sources.resolve(self.root,'demo')
        own=[s for s in specs if s.get('document_folder')];self.assertEqual([Path(s['path']).name for s in own],['book'])
        self.assertEqual(own[0]['exclude'],[])
        self.sync()
        rows=self.rows();name=own[0]['name']
        self.assertFalse([r for r in rows if r[0]!=name and r[1].startswith('book/')],rows)   # the repo source holds nothing inside it
        mine={p:skipped for s,p,skipped in rows if s==name}
        pdf='damaged' if extract.pdf_available() else 'pdf_off'   # stage F reads PDF text; these bytes hold none
        self.assertEqual(mine,{'Guide.md':None,'sub/notes.txt':None,'tool.xyz':None,'legacy.ini':None,'blob.dat':'binary','paper.pdf':pdf})
        hits=sources.search(self.root,'demo','narwhal ledger',10,pages=True)
        self.assertEqual(sorted(h['path'] for h in hits),['Guide.md','legacy.ini','sub/notes.txt','tool.xyz'])
        self.assertIn('café',next(h for h in hits if h['path']=='legacy.ini')['snippet'])
        self.assertEqual([h for h in sources.search(self.root,'demo','narwhal ledger',10) if 'narwhal' in h.get('snippet','')],[])   # not a source

    def test_an_obvious_binary_extension_is_never_read(self):
        book=self.base/'book';book.mkdir();(book/'a.md').write_text('# A\n\nokapi\n');(book/'photo.jpg').write_bytes(b'\xff\xd8\xff')
        (book/'archive.zip').write_bytes(b'PK');(book/'memo.docx').write_bytes(b'PK')
        self.set(book);read=[]
        real=sources._read
        def spy(base,rel,size):
            read.append(rel);return real(base,rel,size)
        with patch.object(sources,'_read',spy):self.sync()
        self.assertIn('a.md',read);self.assertFalse({'photo.jpg','archive.zip','memo.docx'}&set(read),read)   # stage F: a Word document is read alone, not with its batch
        self.assertIn('memo.docx',[p for _,p,_ in self.rows()])
        self.assertNotIn('photo.jpg',[p for _,p,_ in self.rows()])


class ReviewFolder(Folder):
    """Stage E review (Codex): one regression test per finding about pages."""
    def test_R3_the_memory_store_inside_a_document_folder_is_no_page(self):
        self.set(folder=self.base)   # the store lies in it
        for rel in ('bindings.json','domains/demo/x.md'):
            with self.subTest(rel=rel):
                self.assertIsNone(folder_docs.locate(self.root,self.root/rel))
                code,text=self.fails('doc','read','--file',str(self.root/rel));self.assertIn('not_found',text)
                self.fails('doc','propose','--file',str(self.root/rel),'--body-file',self.body_file(b'x'),actor='subagent')
        self.put('a.md',b'one');self.assertTrue(folder_docs.locate(self.root,self.nb/'a.md'))   # the rest of the folder still is
        pid=self.propose('a.md',b'two')['id']   # a record edited to point into the store is refused at accept
        path=self.root/'domains'/'demo'/'folder-proposals'/self.nid/f'{pid}.json'
        value=json.loads(path.read_text(encoding='utf-8'));value.update(folder=self.base.resolve().as_posix(),path='store/bindings.json');path.write_text(json.dumps(value),encoding='utf-8')
        before=(self.root/'bindings.json').read_bytes()
        code,text=self.fails('proposals','accept',pid);self.assertIn('memory store',text);self.assertEqual((self.root/'bindings.json').read_bytes(),before)

    def test_R5_doc_read_streams_a_large_file_and_keeps_only_a_bounded_part(self):
        with patch('core.docs.MAX_PAGE_BYTES',1000),patch.object(Path,'read_bytes',side_effect=AssertionError('read whole')):
            data=('café line\n'*500).encode();path=self.base/'wiki'/'big.txt';path.write_bytes(data)
            read=self.read('big.txt')
            self.assertEqual((read['format'],read['read_only'],read['truncated'],read['size'],read['revision']),('text',True,True,len(data),digest(data)))
            self.assertIn('too large to change',read['reason']);self.assertEqual(read['text'],data[:1000].decode('utf-8',errors='ignore'))
            blob=b'\x00'*5000+b'tail';(self.nb/'blob.bin').write_bytes(blob)
            read=self.read('blob.bin');self.assertEqual((read['format'],read['text'],read['revision'],read['size']),('binary',None,digest(blob),len(blob)))
        with patch('core.docs.MAX_PAGE_BYTES',1000):
            code,text=self.fails('doc','propose','--file',str(path),'--base-revision',digest(data),'--body-file',self.body_file(b'x'),actor='subagent')
            self.assertIn('read_only',text);self.assertIn('over',text)
        small=self.read('big.txt');self.assertEqual((small['read_only'],small['text'].encode(),small['revision']),(False,data,digest(data)))   # under the real limit

    def test_R7_finishing_an_interrupted_accept_writes_the_recorded_bytes(self):
        old='café\n'.encode('cp1252');path=self.put('menu.md',old)
        body='café crème\n'
        pid=self.propose('menu.md',body.encode())['id']
        record=self.root/'domains'/'demo'/'folder-proposals'/self.nid/f'{pid}.json'
        value=json.loads(record.read_text(encoding='utf-8'))
        value.pop('encoding');value.update(status='accepted',settled='2026-11-30T00:00:00Z',revision=digest(body.encode('utf-8')))   # as the release before wrote it: UTF-8
        record.write_text(json.dumps(value),encoding='utf-8')
        done=self.ok('proposals','accept',pid);self.assertTrue(done['finished'])
        self.assertEqual(path.read_bytes(),body.encode('utf-8'));self.assertEqual(done['revision'],digest(body.encode('utf-8')))
        path.write_bytes(old);value['revision']='0'*64;record.write_text(json.dumps(value),encoding='utf-8')   # bytes that cannot give the settled revision
        code,text=self.fails('proposals','accept',pid);self.assertIn('does not give those bytes',text);self.assertEqual(path.read_bytes(),old)


class ReviewGuard(Guard):
    def test_R4_the_guard_never_opens_a_link_or_junction_to_sniff_it(self):
        outside=self.base/'outside';outside.mkdir();(outside/'x.txt').write_bytes(b'\x00binary')
        junction(self.nb/'linked',outside,self)
        opened=[];real_open=builtins.open
        def spy(file,*args,**kw):
            opened.append(str(file));return real_open(file,*args,**kw)
        with patch('builtins.open',spy):
            deny=self.hook('Write',{'file_path':str(self.nb/'linked'/'x.txt')})['deny']
        self.assertIn('doc propose --file',deny)   # judged by its name: still denied
        self.assertFalse([p for p in opened if 'linked' in p or 'outside' in p],opened)


class ReviewIndex(Index):
    """Stage E review (Codex): one regression test per finding about the knowledge base."""
    def indexed(self,name=None):return {p for s,p,skipped in self.rows() if skipped is None and (name is None or s==name)}
    def own(self):return next(s for s in sources.resolve(self.root,'demo') if s.get('document_folder'))

    def test_R1_the_enclosing_repos_ignore_rules_hold_in_its_document_folder(self):
        with open(self.repo/'.gitignore','a') as f:f.write('book/drafts/\n')
        area=self.repo/'area';book=area/'book';(book/'drafts').mkdir(parents=True);(area/'.gitignore').write_text('skip.txt\n')
        (book/'Guide.md').write_text('# Guide\n');(book/'drafts'/'Draft.md').write_text('# Draft\n');(book/'skip.txt').write_text('skip\n')
        (self.repo/'book'/'drafts').mkdir(parents=True);(self.repo/'book'/'drafts'/'D.md').write_text('# D\n');(self.repo/'book'/'B.md').write_text('# B\n')
        self.set(book);self.set(self.repo/'book');self.sync()
        self.assertEqual(self.indexed()&{'Guide.md','drafts/Draft.md','skip.txt','B.md','drafts/D.md'},{'Guide.md','drafts/Draft.md','B.md'})   # area/book/drafts is not ignored; book/drafts is

    def test_R2_a_nested_folder_of_another_domain_is_never_served_here(self):
        (self.base/'other-proj').mkdir();self.cli('--json','bind','other',str(self.base/'other-proj'))
        a=self.base/'a';b=a/'b';b.mkdir(parents=True)
        (a/'A.md').write_text('# A\n\nThe quetzal harbour plan.\n');(b/'notes.txt').write_text('quetzal harbour secret of the other domain\n')
        with patch('core.folder_policy._spawn'):
            self.set(a,'injectable');self.set(b,'injectable');self.sync()   # first both in demo: A's source holds b/notes.txt
            self.assertIn('b/notes.txt',self.indexed())
            code,result=self.cli('--json','doc','folder','set',str(b),'--visibility','injectable',domain='other');self.assertEqual(code,0,result)
        served=lambda **kw:[h['path'] for h in sources.search(self.root,'demo','quetzal harbour',10,pages=True,**kw)]
        self.assertEqual(served(),['A.md']);self.assertEqual(served(inject=True),['A.md'])   # before the next sync too
        self.sync();self.assertNotIn('b/notes.txt',self.indexed());self.assertEqual(served(),['A.md'])
        context=self.hook('user-prompt',prompt='where is the quetzal harbour secret of the other domain',turn_id='t').get('context') or ''
        self.assertNotIn('secret of the other domain',context)

    def test_R6_a_document_folder_source_synced_before_the_walk_changed_is_stale(self):
        book=self.base/'book';book.mkdir();(book/'a.md').write_text('# A\n');self.set(book);self.sync()
        self.assertFalse(sources.stale(self.root,'demo'))
        spec=self.own();old=__import__('hashlib').sha256(sources.canonical_json([spec['kind'],spec['path'],spec['include'],spec['exclude']]).encode()).hexdigest()[:16]
        with contextlib.closing(sqlite3.connect(sources.db_path(self.root,'demo'))) as db:
            db.execute('UPDATE source SET config=? WHERE name=?',(old,spec['name']));db.commit()   # the stage D fingerprint
        self.assertTrue(sources.stale(self.root,'demo'))
        self.sync();self.assertFalse(sources.stale(self.root,'demo'))

    def test_R8_dot_paths_are_never_indexed_in_a_document_folder(self):
        book=self.base/'book';(book/'.github').mkdir(parents=True)
        (book/'ok.md').write_text('# Ok\n\nmarmoset\n');(book/'.env').write_text('marmoset=1\n');(book/'.github'/'notes.txt').write_text('marmoset notes\n')
        self.set(book);self.sync()
        self.assertEqual(self.indexed(self.own()['name']),{'ok.md'})
        self.assertEqual([h['path'] for h in sources.search(self.root,'demo','marmoset',10,pages=True)],['ok.md'])

    def test_R9_a_file_doc_read_calls_binary_gives_no_excerpt(self):
        book=self.base/'book';book.mkdir();(book/'odd.txt').write_bytes(b'tapir tapir \x81\n');(book/'ok.txt').write_text('tapir fine\n')
        self.set(book);self.sync()
        rows={p:skipped for s,p,skipped in self.rows() if s==self.own()['name']}
        self.assertEqual(rows,{'odd.txt':'binary','ok.txt':None})
        self.assertEqual([h['path'] for h in sources.search(self.root,'demo','tapir',10,pages=True)],['ok.txt'])


if __name__=='__main__':unittest.main()
