"""Document folders, stage F: the text of PDF and Word files (core/extract.py). `doc read --file` returns it read-only and the df-
source index chunks it (a PDF by page, a Word document at its Markdown headings). PDF text needs the optional pypdf package: without
it a PDF reads `pdf_off`, and the next sync after pypdf arrives reads it again. Encrypted and damaged files are skipped and named.
install.py offers pypdf (--pdf, --no-pdf, a terminal prompt); these tests never run pip. Design: DOCUMENT_FOLDERS.md."""
import contextlib,importlib.util,io,json,os,sqlite3,subprocess,sys,types,unittest,zipfile
from pathlib import Path
from unittest.mock import patch
from test_docs_folder_proposals import Folder
import test_upgrade
from core import extract,folder_docs,sources
from core.repository import digest

HAS_PYPDF=importlib.util.find_spec('pypdf') is not None
NS='xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
OFF=(False,None,'the optional pypdf package is not installed')


def para(text,style=None,ilvl=None):
    props=''
    if style or ilvl is not None:
        props='<w:pPr>'+(f'<w:pStyle w:val="{style}"/>' if style else '')+(f'<w:numPr><w:ilvl w:val="{ilvl}"/><w:numId w:val="1"/></w:numPr>' if ilvl is not None else '')+'</w:pPr>'
    return f'<w:p>{props}<w:r><w:t xml:space="preserve">{text}</w:t></w:r></w:p>'


def docx(body=None,doctype=False,styles=True):
    """A Word package built by hand: a title, headings (one through a custom style named `heading 2`), a tab and a break, a
    two-level list, a deleted run and a table."""
    body=body if body is not None else (para('Quarterly plan','Title')+para('Scope','Heading1')+para('Details','MyHead')
        +'<w:p><w:r><w:t>left</w:t><w:tab/><w:t>right</w:t><w:br/><w:t>next line</w:t></w:r><w:del><w:r><w:delText>gone</w:delText></w:r></w:del></w:p>'
        +para('first item',ilvl=0)+para('nested item',ilvl=1)
        +'<w:tbl><w:tr><w:tc>'+para('Name')+'</w:tc><w:tc>'+para('Value')+'</w:tc></w:tr><w:tr><w:tc>'+para('pangolin')+'</w:tc><w:tc>'+para('a|b')+'</w:tc></w:tr></w:tbl>'
        +para('after'))
    head='<?xml version="1.0" encoding="UTF-8"?>'+('<!DOCTYPE w:document [<!ENTITY x "boom">]>' if doctype else '')
    out=io.BytesIO()
    with zipfile.ZipFile(out,'w') as z:
        z.writestr('word/document.xml',f'{head}<w:document {NS}><w:body>{body}<w:sectPr/></w:body></w:document>')
        if styles:z.writestr('word/styles.xml',f'<?xml version="1.0" encoding="UTF-8"?><w:styles {NS}><w:style w:styleId="MyHead"><w:name w:val="heading 2"/></w:style></w:styles>')
    return out.getvalue()

DOCX_TEXT='''# Quarterly plan

# Scope

## Details

left\tright
next line

- first item
  - nested item

| Name | Value |
|---|---|
| pangolin | a\\|b |

after
'''


def pdf(pages):
    """A minimal valid PDF (Helvetica text, one content stream per page, an exact xref table)."""
    objs=['<< /Type /Catalog /Pages 2 0 R >>',None,'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>']
    kids=[]
    for lines in pages:
        stream='\n'.join(['BT','/F1 12 Tf','14 TL','72 720 Td']+[f'({line}) Tj T*' for line in lines]+['ET']).encode('latin-1')
        objs.append(b'<< /Length %d >>\nstream\n'%len(stream)+stream+b'\nendstream')
        kids.append(len(objs)+1)
        objs.append(f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> /Contents {len(objs)} 0 R >>')
    objs[1]=f"<< /Type /Pages /Kids [{' '.join(f'{k} 0 R' for k in kids)}] /Count {len(kids)} >>"
    out=bytearray(b'%PDF-1.4\n')
    offsets=[]
    for i,o in enumerate(objs,1):
        offsets.append(len(out))
        out+=b'%d 0 obj\n'%i+(o if isinstance(o,bytes) else o.encode('latin-1'))+b'\nendobj\n'
    start=len(out)
    out+=b'xref\n0 %d\n0000000000 65535 f \n'%(len(objs)+1)+b''.join(b'%010d 00000 n \n'%o for o in offsets)
    out+=b'trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n'%(len(objs)+1,start)
    return bytes(out)

PAGES=[['The first page talks about the harbour crane schedule for the spring season.','Each crane is inspected weekly by the yard crew.','A third line keeps this page long enough to stand alone.'],
       ['The second page holds the quokka relocation budget and the ferry timetable.','The ferry leaves the harbour twice a day in summer.','Another line keeps the second page long enough as well.']]


def fake_pypdf(reader):
    """Modules standing in for pypdf, whose PdfReader is `reader`: the error classes pypdf 6 and 7 both define."""
    errors=types.ModuleType('pypdf.errors')
    class DependencyError(Exception):pass
    class PdfReadError(Exception):pass
    class FileNotDecryptedError(PdfReadError):pass
    errors.DependencyError,errors.PdfReadError,errors.FileNotDecryptedError=DependencyError,PdfReadError,FileNotDecryptedError
    module=types.ModuleType('pypdf');module.errors=errors;module.PdfReader=lambda stream:reader(errors)
    return patch.dict(sys.modules,{'pypdf':module,'pypdf.errors':errors})


class Locked:
    """A reader of an encrypted PDF whose empty-password decrypt fails."""
    is_encrypted=True
    def __init__(self,errors):self.errors=errors
    def decrypt(self,password):return 0
    @property
    def pages(self):raise self.errors.FileNotDecryptedError('File has not been decrypted')


def aes(errors):raise errors.DependencyError('cryptography>=3.1 is required for AES algorithm')


class Pdf(unittest.TestCase):
    def setUp(self):extract._found.clear();self.addCleanup(extract._found.clear)

    def test_without_pypdf_pdf_text_is_off_and_says_how_to_turn_it_on(self):
        with patch.object(extract,'_pdf_state',return_value=OFF):
            with self.assertRaisesRegex(ValueError,r'^pdf_off: .*install\.py --pdf.*pip install'):extract.text('a.pdf',pdf(PAGES))
            state=extract.probe()
        self.assertEqual((state['pdf']['enabled'],state['docx']),(False,{'enabled':True}));self.assertIn('pypdf',state['pdf']['reason'])

    def test_the_probe_finds_pypdf_without_importing_it_and_holds_the_version_range(self):
        before='pypdf' in sys.modules
        with patch('importlib.util.find_spec',return_value=object()),patch.object(extract,'_version',return_value='5.9.0'):
            self.assertEqual(extract.probe(fresh=True)['pdf']['enabled'],False)   # below pypdf 6
        with patch('importlib.util.find_spec',return_value=object()),patch.object(extract,'_version',return_value='7.2.0'):
            self.assertEqual(extract.probe(fresh=True)['pdf'],{'enabled':True,'version':'7.2.0'})
        with patch('importlib.util.find_spec',return_value=None):self.assertFalse(extract.probe(fresh=True)['pdf']['enabled'])
        extract.probe(fresh=True)
        if not before:self.assertNotIn('pypdf',sys.modules)   # find_spec and metadata only

    def test_encrypted_pdfs_are_reported_as_encrypted(self):
        on=(True,'7.2.0',None)
        for reader in (aes,Locked):
            with self.subTest(reader=reader.__name__),patch.object(extract,'_pdf_state',return_value=on),fake_pypdf(reader):
                with self.assertRaisesRegex(ValueError,r'^encrypted: '):extract.text('a.pdf',b'%PDF-1.7\n')

    @unittest.skipUnless(HAS_PYPDF,'pypdf is not installed (the optional pdf extra)')
    def test_real_pypdf_reads_each_page_and_refuses_damaged_and_locked_files(self):
        import pypdf
        data=pdf(PAGES)
        self.assertEqual(extract.text('a.pdf',data).split('\f\n'),['\n'.join(p) for p in PAGES])
        for bad in (b'',b'%PDF-1.4\ngarbage',b'not a pdf',data[:200]):
            with self.subTest(bad=bad[:20]),self.assertRaisesRegex(ValueError,r'^damaged: '):extract.text('a.pdf',bad)
        for user,want in (('secret',None),('',PAGES[0][0])):   # RC4 needs no cryptography: a password locks it, an empty one does not
            writer=pypdf.PdfWriter(clone_from=pypdf.PdfReader(io.BytesIO(data)));writer.encrypt(user,'owner',algorithm='RC4-128')
            out=io.BytesIO();writer.write(out)
            with self.subTest(user=user):
                if want is None:
                    with self.assertRaisesRegex(ValueError,r'^encrypted: '):extract.text('a.pdf',out.getvalue())
                else:self.assertIn(want,extract.text('a.pdf',out.getvalue()))
        with patch.object(pypdf,'PdfReader',side_effect=pypdf.errors.DependencyError('cryptography>=3.1 is required for AES algorithm')):
            with self.assertRaisesRegex(ValueError,r'^encrypted: .*AES'):extract.text('a.pdf',data)


class Docx(unittest.TestCase):
    def test_headings_lists_tables_tabs_and_breaks_become_markdown(self):
        self.assertEqual(extract.text('memo.DOCX',docx()),DOCX_TEXT)
        self.assertEqual(extract.text('m.docx',docx(styles=False)).splitlines()[4],'Details')   # an unknown style id is a paragraph

    def test_content_controls_in_a_table_are_read_and_a_tracked_move_is_read_once(self):
        tc=lambda t:'<w:tc>'+para(t)+'</w:tc>'
        control=lambda x:f'<w:sdt><w:sdtContent>{x}</w:sdtContent></w:sdt>'
        text=extract.text('a.docx',docx('<w:tbl><w:tr>'+tc('Name')+tc('Owner')+'</w:tr><w:tr>'+tc('Budget')+control(tc('Dana'))+'</w:tr>'+control('<w:tr>'+tc('Rent')+tc('Kim')+'</w:tr>')+'</w:tbl>'))
        self.assertIn('| Budget | Dana |',text);self.assertIn('| Rent | Kim |',text)
        run='<w:r><w:t>Moved sentence.</w:t></w:r>'
        text=extract.text('a.docx',docx(f'<w:p><w:moveFrom>{run}</w:moveFrom></w:p>'+para('Middle.')+f'<w:p><w:moveTo>{run}</w:moveTo></w:p>'))
        self.assertEqual(text.count('Moved sentence.'),1)

    def test_the_md_chunker_finds_its_headings(self):
        symbols=' | '.join(c['symbol'] for c in sources.chunk_file('memo.docx',DOCX_TEXT))
        self.assertIn('Scope > Details',symbols)

    def test_a_dtd_a_non_zip_and_a_package_without_a_document_are_damaged(self):
        out=io.BytesIO()
        with zipfile.ZipFile(out,'w') as z:z.writestr('other.xml','<x/>')
        for data,why in ((docx(doctype=True),'document type'),(b'PK\x03\x04',''),(b'plain text',''),(out.getvalue(),'document.xml'),
                         (docx(body='<w:p><w:r><w:t>broken</w:r></w:p>'),'')):
            with self.subTest(why=why or data[:12]),self.assertRaisesRegex(ValueError,r'^damaged: .*'+why):extract.text('a.docx',data)


    def test_a_file_or_a_part_over_the_limit_is_too_large_and_never_unpacked(self):
        packed=io.BytesIO()   # deflated, as Word writes it: the part unpacks to more than the file holds
        with zipfile.ZipFile(io.BytesIO(docx(body=para('x'*4000)))) as src,zipfile.ZipFile(packed,'w',zipfile.ZIP_DEFLATED) as z:
            for name in src.namelist():z.writestr(name,src.read(name))
        data=packed.getvalue()
        with self.assertRaisesRegex(ValueError,r'^too_large: the file is .*document_max_mb'):extract.text('a.docx',data,limit=len(data)-1)
        with self.assertRaisesRegex(ValueError,r'^too_large: word/document.xml unpacks to'):extract.text('a.docx',data,limit=len(data)+1)   # a zip bomb
        with patch.object(zipfile.ZipFile,'read',side_effect=AssertionError('read')),self.assertRaises(ValueError):extract.text('a.docx',data,limit=len(data)+1)
        with self.assertRaisesRegex(ValueError,r'^too_large: '):extract.text('a.pdf',b'%PDF-1.4 '+b'x'*100,limit=50)


class PdfUnits(unittest.TestCase):
    def test_a_pdf_is_chunked_by_page(self):
        text='\f\n'.join('\n'.join(p) for p in PAGES)
        chunks=sources.chunk_file('a.pdf',text)
        self.assertEqual([(c['symbol'],c['line_start'],c['line_end']) for c in chunks],[('Page 1',1,3),('Page 2',4,6)])


class ReadAndIndex(Folder):
    def setUp(self):
        super().setUp()
        extract._found.clear();self.addCleanup(extract._found.clear)
    def sync(self):return sources.sync(self.root,'demo')
    def rows(self):
        with contextlib.closing(sqlite3.connect(sources.db_path(self.root,'demo'))) as db:
            return {p:(skipped,chunks) for p,skipped,chunks in db.execute('SELECT path,skipped,chunks FROM file WHERE source=?',(self.nid,))}
    def own(self,result):return next(s for s in result['sources'] if s['name']==self.nid)
    def pages(self,query):return sources.search(self.root,'demo',query,10,pages=True)

    def test_a_word_document_reads_as_markdown_and_is_indexed_at_its_headings(self):
        data=docx();self.put('memo.docx',data)
        read=self.read('memo.docx')
        self.assertEqual((read['format'],read['read_only'],read['text'],read['revision'],read['size']),('docx',True,DOCX_TEXT,digest(data),len(data)))
        self.assertIn('not change',read['reason']);self.assertNotIn('encoding',read)
        cut=self.ok('doc','read','--file',str(self.nb/'memo.docx'),'--max-chars','10');self.assertEqual((cut['text'],cut['truncated']),(DOCX_TEXT[:10],True))
        code,text=self.fails('doc','propose','--file',str(self.nb/'memo.docx'),'--base-revision',digest(data),'--body-file',self.body_file(b'x'),actor='subagent')
        self.assertIn('read_only',text)
        self.sync();self.assertEqual(self.rows()['memo.docx'][0],None)
        hit=next(h for h in self.pages('pangolin') if h['path']=='memo.docx');self.assertIn('pangolin',hit['snippet'])   # a word from the table

    def test_large_pdf_and_word_files_bypass_the_text_size_cap(self):
        out=io.BytesIO(docx(body=para('pangolin')))
        with zipfile.ZipFile(out,'a') as z:z.writestr(zipfile.ZipInfo('word/media/image1.bin'),os.urandom(sources.MAX_BYTES+10))   # stored: the file passes the cap
        path=self.put('big.docx',out.getvalue())
        self.assertGreater(path.stat().st_size,sources.MAX_BYTES)
        self.assertTrue(self.read('big.docx')['text'].startswith('pangolin'))
        self.sync();self.assertEqual(self.rows()['big.docx'][0],None)

    def test_a_document_over_document_max_mb_is_named_and_read_once_the_limit_lets_it_in(self):
        out=io.BytesIO(docx(body=para('pangolin')))
        with zipfile.ZipFile(out,'a') as z:z.writestr(zipfile.ZipInfo('word/media/image1.bin'),os.urandom(1024*1024+10))   # stored: over 1 MB
        data=out.getvalue();self.put('big.docx',data)
        self.ok('config','set','document_max_mb','1')
        read=self.read('big.docx')
        self.assertEqual((read['read_only'],read['text'],read['revision'],read['size']),(True,None,digest(data),len(data)))   # hashed, never unpacked
        self.assertRegex(read['reason'],r'^too_large: the file is 1 MB, over the 1 MB limit .*document_max_mb')
        self.sync();self.assertEqual(self.rows()['big.docx'],('too_large',0))
        self.assertEqual(self.own(self.sync())['changed'],0)   # not read again while the limit stands
        self.ok('config','set','document_max_mb','2')
        self.assertEqual(self.own(self.sync())['changed'],1);self.assertEqual(self.rows()['big.docx'][0],None)
        self.assertTrue(self.read('big.docx')['text'].startswith('pangolin'))

    def test_without_pypdf_a_pdf_reads_pdf_off_and_is_read_again_once_pypdf_arrives(self):
        self.put('report.pdf',pdf(PAGES))
        with patch.object(extract,'_pdf_state',return_value=OFF):
            read=self.read('report.pdf')
            self.assertEqual((read['format'],read['read_only'],read['text']),('pdf',True,None))
            self.assertRegex(read['reason'],r'^pdf_off: .*install\.py --pdf.*pip install')
            result=self.sync()
            self.assertEqual(result['pdf_text']['enabled'],False);self.assertIn('pip install',result['pdf_text']['reason'])
            self.assertEqual(self.rows()['report.pdf'],('pdf_off',0))
            again=self.sync();self.assertEqual(self.own(again)['changed'],0)   # still off: not read again
        text='\f\n'.join('\n'.join(p) for p in PAGES)
        with patch.object(extract,'_pdf_state',return_value=(True,'7.2.0',None)),patch.object(extract,'_pdf',return_value=text):
            result=self.sync()
            self.assertEqual((result['pdf_text'],self.own(result)['changed']),({'enabled':True},1))
            self.assertEqual(self.rows()['report.pdf'],(None,2))
            self.assertEqual(self.own(self.sync())['changed'],0)   # indexed: unchanged from now on
        hit=next(h for h in self.pages('quokka relocation') if h['path']=='report.pdf');self.assertEqual(hit['symbol'],'Page 2')

    def test_encrypted_and_damaged_pdfs_are_skipped_and_named(self):
        self.put('locked.pdf',b'%PDF-1.7 locked')
        def reader(errors):
            raise errors.DependencyError('cryptography>=3.1 is required for AES algorithm')
        with patch.object(extract,'_pdf_state',return_value=(True,'7.2.0',None)):
            with fake_pypdf(reader):
                read=self.read('locked.pdf');self.assertIsNone(read['text']);self.assertRegex(read['reason'],r'^encrypted: .*AES.*agents cannot change')
                result=self.sync()
            self.assertEqual(self.own(result)['encrypted'],['locked.pdf'])
            self.assertEqual(self.rows()['locked.pdf'][0],'encrypted')
            def torn(errors):raise ValueError('Invalid Elementary Object')
            (self.nb/'locked.pdf').unlink();self.put('torn.pdf',b'%PDF-1.7 torn')
            with fake_pypdf(torn):
                read=self.read('torn.pdf');self.assertRegex(read['reason'],r'^damaged: ')
                result=self.sync()
            self.assertNotIn('encrypted',self.own(result))
            self.assertEqual(self.rows(),{'torn.pdf':('damaged',0)})

    @unittest.skipUnless(HAS_PYPDF,'pypdf is not installed (the optional pdf extra)')
    def test_real_pypdf_reads_and_indexes_a_pdf_by_page(self):
        data=pdf(PAGES);self.put('report.pdf',data)
        read=self.read('report.pdf')
        self.assertEqual((read['format'],read['read_only'],read['revision']),('pdf',True,digest(data)))
        self.assertEqual(read['text'].split('\f\n'),['\n'.join(p) for p in PAGES]);self.assertIn('not change',read['reason'])
        result=self.sync();self.assertEqual(result['pdf_text'],{'enabled':True})
        self.assertEqual(self.rows()['report.pdf'],(None,2))
        hit=next(h for h in self.pages('ferry timetable') if h['path']=='report.pdf');self.assertEqual(hit['symbol'],'Page 2')
        hit=next(h for h in self.pages('crane schedule') if h['path']=='report.pdf');self.assertEqual(hit['symbol'],'Page 1')


class TTY(io.StringIO):
    def isatty(self):return True


class Install(unittest.TestCase):
    OFF={'enabled':False,'reason':'PDF text is off: the optional pypdf package is not installed; turn it on with ...'}
    ON={'enabled':True,'version':'7.2.0'}
    def setUp(self):
        import install
        self.install=install
        self.calls=[]
    def offer(self,choice=None,tty=False,answer='',pip=0,probes=None):
        """pdf_text(choice) with pip and the probe replaced: (result, warning, prompt on stderr, stdout)."""
        probes=list(probes or [self.OFF,self.ON])
        def run(argv):
            self.calls.append(argv)
            if isinstance(pip,BaseException):raise pip
            return subprocess.CompletedProcess(argv,pip,'','ERROR: Could not find a version that satisfies the requirement' if pip else '')
        stdin,stdout=(TTY(answer),io.StringIO()) if tty else (io.StringIO(answer),io.StringIO())   # stdout may be a pipe: the bootstrap scripts discard it
        err=TTY() if tty else io.StringIO()
        with patch.object(self.install,'_pdf_probe',side_effect=lambda:probes.pop(0) if len(probes)>1 else probes[0]),patch.object(self.install,'_run_pip',side_effect=run),\
             patch('sys.stdin',stdin),patch('sys.stdout',stdout),contextlib.redirect_stderr(err):
            result,warning=self.install.pdf_text(choice)
        return result,warning,err.getvalue(),stdout.getvalue()
    ARGV=[sys.executable,'-m','pip','install','--disable-pip-version-check','pypdf>=6,<8']

    def test_a_terminal_yes_installs_with_the_exact_command(self):
        result,warning,prompt,out=self.offer(tty=True,answer='y\n')
        self.assertEqual((result,warning,self.calls),(self.ON,None,[self.ARGV]))
        self.assertIn('[y/N]',prompt);self.assertEqual(out,'')   # the prompt is on stderr: stdout carries the JSON result

    def test_a_terminal_decline_or_no_answer_installs_nothing(self):
        for answer in ('n\n','\n',''):
            with self.subTest(answer=answer):
                result,warning,prompt,_=self.offer(tty=True,answer=answer)
                self.assertEqual((result['enabled'],warning,self.calls),(False,None,[]));self.assertIn('declined',result['reason'])

    def test_no_terminal_and_no_flag_asks_nothing(self):
        result,warning,prompt,_=self.offer(tty=False,answer='y\n')
        self.assertEqual((result,warning,prompt,self.calls),({'enabled':False,'reason':self.OFF['reason']},None,'',[]))

    def test_the_flags(self):
        result,warning,prompt,_=self.offer(choice=True)
        self.assertEqual((result,prompt,self.calls),(self.ON,'',[self.ARGV]))
        self.calls.clear()
        result,warning,prompt,_=self.offer(choice=False,tty=True,answer='y\n')
        self.assertEqual((result['enabled'],prompt,self.calls),(False,'',[]));self.assertIn('--no-pdf',result['reason'])
        self.calls.clear()
        result,warning,prompt,_=self.offer(choice=True,probes=[self.ON])   # already there
        self.assertEqual((result,self.calls),(self.ON,[]))

    def test_a_pip_failure_or_timeout_is_a_warning(self):
        for pip in (1,subprocess.TimeoutExpired('pip',300),OSError('No module named pip')):
            with self.subTest(pip=pip):
                self.calls.clear()
                result,warning,_,_=self.offer(choice=True,pip=pip,probes=[self.OFF])
                self.assertEqual((result['enabled'],warning,len(self.calls)),(False,result['reason'],1));self.assertIn('failed',warning)
        result,warning,_,_=self.offer(choice=True,probes=[self.OFF])   # pip says yes, but the interpreter still cannot see it
        self.assertFalse(result['enabled']);self.assertIn('still cannot',warning)

    def test_the_install_carries_on_and_reports_pdf_text(self):
        receipt={'ok':True,'operation_id':'i-'+'d'*32,'undo':'undo i-'+'d'*32,'summary':{'files':2,'next_steps':[]}}
        def main(argv,offer):
            out=io.StringIO()
            with patch.object(self.install,'install',return_value=dict(receipt)),patch('core.storage.ensure_setup'),patch('core.storage.refuse_agent_setup'),patch.object(self.install,'print_next_steps'),\
                 patch.object(self.install,'pdf_text',side_effect=offer) as called,patch.object(sys,'argv',['install.py',*argv]),contextlib.redirect_stdout(out):
                code=self.install.main()
            return code,json.loads(out.getvalue().splitlines()[-1]),called
        code,result,called=main(['--pdf'],lambda choice:({'enabled':False,'reason':'pip install failed'},'pip install failed'))
        self.assertEqual((code,result['pdf_text']['enabled'],result['warnings'],result['operation_id']),(0,False,['pip install failed'],receipt['operation_id']))
        called.assert_called_once_with(True)
        for argv,want in (([],None),(['--no-pdf'],False)):
            code,result,called=main(argv,lambda choice:(self.ON,None));called.assert_called_once_with(want);self.assertEqual(result['pdf_text'],self.ON)
        with patch.object(self.install,'install',return_value=dict(receipt)),patch('core.storage.refuse_agent_setup'),patch.object(self.install,'pdf_text') as offer,patch.object(sys,'argv',['install.py','--uninstall']),contextlib.redirect_stdout(io.StringIO()):
            self.install.main()
        offer.assert_not_called()   # not on an uninstall
        for argv in (['--uninstall','--pdf'],['--pdf','--no-pdf']):
            with self.subTest(argv=argv),contextlib.redirect_stderr(io.StringIO()),patch.object(sys,'argv',['install.py',*argv]),self.assertRaises(SystemExit):self.install.main()


class UpgradePdf(test_upgrade.LatestClone):
    def test_upgrade_passes_the_flag_and_relays_pdf_text(self):
        from core import upgrade
        on={'enabled':True,'version':'7.2.0'}
        with patch.object(upgrade,'_install',side_effect=lambda python,source,*args:self.calls.append(args) or {**test_upgrade.RECEIPT,'pdf_text':on}):
            self.release('v2');result=upgrade.run(pdf=True)
            self.assertEqual((self.calls,result['pdf_text']),([('--pdf',)],on))
            self.calls.clear();upgrade.run(pdf=False);self.assertEqual(self.calls,[('--no-pdf',)])   # the stamp still names the old commit
        from core.render import render
        self.assertIn('PDF text is on (pypdf 7.2.0)',render(result))

    def test_a_current_copy_installs_pypdf_only_with_the_flag_and_with_the_recorded_python(self):
        import install
        from core import upgrade
        recorded=self.base/'recorded-python.exe';recorded.write_text('')   # differs from this process's sys.executable
        self.stamp['interpreter']=str(recorded)
        real,calls=upgrade._run,[]
        def run(argv,cwd,timeout):
            if argv[0]=='git':return real(argv,cwd,timeout)
            calls.append(argv);return 0,'pip output\n[{"enabled": true, "version": "7.2.0"}, null]\n',''
        with patch.object(install,'next_steps',return_value=([],['claude'])),patch.object(upgrade,'_run',side_effect=run),patch.object(install,'pdf_text') as here:
            self.assertNotIn('pdf_text',upgrade.run());self.assertEqual(calls,[])
            result=upgrade.run(pdf=True)
            self.assertEqual((result['status'],result['pdf_text']),('current',{'enabled':True,'version':'7.2.0'}))
            here.assert_not_called()   # never pip in alm's own interpreter
        self.assertEqual(calls[0][:2],[str(recorded),'-c']);self.assertIn('install.pdf_text(True)',calls[0][2])
        self.assertEqual(Path(calls[0][3]),Path(install.__file__).resolve().parent)
        with patch.object(install,'next_steps',return_value=([],[])),patch.object(upgrade,'_run',side_effect=lambda argv,cwd,timeout:real(argv,cwd,timeout) if argv[0]=='git' else (1,'','No module named pip')):
            result=upgrade.run(pdf=True)
        self.assertFalse(result['pdf_text']['enabled']);self.assertIn('No module named pip',result['warnings'][0])

    def test_the_command_takes_the_flags(self):
        from revision_fill import main
        # Since 1.2.0 upgrade rewires by default; --no-rewire only lists the wiring steps, and --rewire is still taken.
        for argv,want,rewire in (([],None,True),(['--pdf'],True,True),(['--no-pdf'],False,True),(['--rewire'],None,True),(['--no-rewire'],None,False)):
            with self.subTest(argv=argv),patch('core.upgrade.run',return_value={'ok':True}) as run,contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(['--root',str(self.root),'--actor','main','--json','upgrade',*argv]),0)
                run.assert_called_once_with(rewire=rewire,pdf=want)


class Reporting(Folder):
    def test_doctor_reports_pdf_text(self):
        for state,on in ((OFF,False),((True,'7.2.0',None),True)):
            with self.subTest(on=on),patch.object(extract,'_pdf_state',return_value=state):
                doctor=self.ok('doctor')
                self.assertEqual(doctor['pdf_text']['enabled'],on)
                self.assertFalse([w for w in doctor['warnings'] if 'pypdf' in w or 'PDF text' in w])   # off is a state, not a warning
                if not on:self.assertIn('install.py --pdf',doctor['pdf_text']['reason'])
                from core.render import render
                self.assertIn('PDF text',render(doctor))


def strict(body):
    """A Strict OOXML Word package: the same parts under the purl.oclc.org WordprocessingML namespace."""
    out=io.BytesIO()
    ns='xmlns:w="http://purl.oclc.org/ooxml/wordprocessingml/main"'
    with zipfile.ZipFile(out,'w') as z:z.writestr('word/document.xml',f'<?xml version="1.0" encoding="UTF-8"?><w:document {ns}><w:body>{body}</w:body></w:document>')
    return out.getvalue()


def utf16(doc,bom=True):
    out=io.BytesIO()
    with zipfile.ZipFile(out,'w') as z:z.writestr('word/document.xml',doc.encode('utf-16' if bom else 'utf-16-le'))
    return out.getvalue()


class Review(unittest.TestCase):
    """Stage F review (Codex): the extractor and the chunker."""
    def test_R3_pdf_pages_are_never_merged(self):
        text='Short first page.\f\n'+'\n'.join(PAGES[1])+'\f\n\f\nThe fourth page closes the report.'
        chunks=sources.chunk_file('a.pdf',text)
        self.assertEqual([c['symbol'] for c in chunks],['Page 1','Page 2','Page 4'])   # an empty page gives no chunk
        self.assertEqual(chunks[1]['text'],'\n'.join(PAGES[1]));self.assertEqual(chunks[0]['text'],'Short first page.')

    def test_R6_strict_ooxml_reads_and_an_unknown_namespace_is_damaged(self):
        body='<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Strict heading</w:t></w:r></w:p><w:p><w:r><w:t>strict body</w:t><w:tab/><w:t>x</w:t></w:r></w:p>'
        self.assertEqual(extract.text('s.docx',strict(body)),'# Strict heading\n\nstrict body\tx\n')
        out=io.BytesIO()
        with zipfile.ZipFile(out,'w') as z:z.writestr('word/document.xml','<?xml version="1.0"?><d:document xmlns:d="urn:other"><d:body><d:p>x</d:p></d:body></d:document>')
        with self.assertRaisesRegex(ValueError,r'^damaged: .*no WordprocessingML body'):extract.text('u.docx',out.getvalue())

    def test_R7_utf16_parts_are_decoded_before_the_dtd_check(self):
        doc=f'<?xml version="1.0" encoding="UTF-16" standalone="yes"?><w:document {NS}><w:body>{para("sixteen bits")}</w:body></w:document>'
        self.assertEqual(extract.text('a.docx',utf16(doc)),'sixteen bits\n')
        self.assertEqual(extract.text('a.docx',utf16(doc,bom=False)),'sixteen bits\n')
        for bad in (doc.replace('?>','?><!DOCTYPE w:document [<!ENTITY x "boom">]>',1),doc.replace('sixteen','six\0teen')):
            with self.subTest(bad=bad[60:100]),self.assertRaisesRegex(ValueError,r'^damaged: .*(document type|NUL)'):extract.text('a.docx',utf16(bad))
        out=io.BytesIO()
        with zipfile.ZipFile(out,'w') as z:z.writestr('word/document.xml',doc.replace('UTF-16','ISO-8859-7'))
        with self.assertRaisesRegex(ValueError,r'^damaged: .*encoding'):extract.text('a.docx',out.getvalue())

    def test_R9_source_sync_text_shows_pdf_text_and_encrypted_files(self):
        from core.render import render
        result={'ok':True,'domain':'demo','rebuilt':False,'files':3,'chunks':7,'vectors':None,'ms':5,
                'sources':[{'name':'df-0123456789','added':2,'changed':0,'removed':0,'unchanged':1,'skipped':2,'redacted':0,'files':3,'chunks':7,'encrypted':['a/locked.pdf','b.pdf']}],
                'pdf_text':{'enabled':False,'reason':'PDF text is off: the optional pypdf package is not installed; turn it on with `py -3 install.py --pdf`'}}
        text=render(result)
        self.assertIn('2 encrypted PDF(s) skipped: a/locked.pdf, b.pdf',text);self.assertIn('install.py --pdf',text);self.assertIn('df-0123456789: 3 files',text)
        self.assertIn('PDF text: on.',render(dict(result,pdf_text={'enabled':True})))


class ReviewIndex(ReadAndIndex):
    """Stage F review (Codex): reading and indexing."""
    def test_R1_documents_are_read_one_at_a_time_and_a_failure_costs_only_its_own(self):
        for name in ('a.docx','b.docx','c.docx'):self.put(name,docx(body=para(f'ocelot {name[0]}')))
        self.put('notes.md',b'# Notes\n\nocelot notes\n')
        events=[]
        real_document,real_text=sources._document,extract.text
        def document(base,rel,*limits):
            events.append('read '+rel);return real_document(base,rel,*limits)
        def text(name,data,*limit):
            events.append('text '+name)
            if name=='b.docx':raise RuntimeError('unexpected')
            return real_text(name,data,*limit)
        with patch.object(sources,'_document',side_effect=document),patch.object(extract,'text',side_effect=text):result=self.sync()
        order=[e.split()[1] for e in events[::2]]   # walk order; each document is read, then extracted, before the next is read
        self.assertEqual(sorted(order),['a.docx','b.docx','c.docx']);self.assertEqual(events,[f'{verb} {n}' for n in order for verb in ('read','text')])
        rows=self.rows()
        self.assertEqual({k:v[0] for k,v in rows.items()},{'a.docx':None,'b.docx':'damaged','c.docx':None,'notes.md':None})
        self.assertEqual(self.own(result)['skipped'],1)

    def test_R2_the_walk_version_makes_an_older_folder_index_stale(self):
        self.assertGreaterEqual(sources.FOLDER_WALK,3)
        self.put('a.md',b'# A\n\nwalk\n')
        with patch.object(sources,'FOLDER_WALK',sources.FOLDER_WALK-1):
            self.sync();self.assertFalse(sources.stale(self.root,'demo'))
        self.assertTrue(sources.stale(self.root,'demo'))   # the stage F walk reads PDF and Word files the older one left out

    def test_R4_pdf_off_reads_only_the_start_of_the_file(self):
        data=pdf(PAGES)+b'%'+b'x'*(1<<20)+b'\n'
        self.put('big.pdf',data)
        reads=[]
        real_open=open
        class Spy:
            def __init__(self,f):self.f=f
            def __enter__(self):return self
            def __exit__(self,*a):self.f.close()
            def read(self,n=-1):
                reads.append(n);return self.f.read(n)
        with patch.object(extract,'_pdf_state',return_value=OFF),patch('core.folder_docs.open',create=True,side_effect=lambda p,m='r',*a,**k:Spy(real_open(p,m,*a,**k))),\
             patch.object(extract,'text',side_effect=AssertionError('no extraction while PDF text is off')):
            read=self.read('big.pdf')
        self.assertEqual((read['text'],read['revision'],read['size']),(None,digest(data),len(data)));self.assertRegex(read['reason'],r'^pdf_off: ')
        self.assertTrue(reads and all(n is not None and 0<n<=1<<20 for n in reads),reads)   # streamed in bounded reads, never the whole file

    def test_R5_a_broken_pypdf_is_pdf_off_and_the_rest_of_the_folder_syncs(self):
        self.put('a.pdf',pdf(PAGES));self.put('b.docx',docx(body=para('quokka word')));self.put('c.md',b'# C\n\nquokka text\n')
        real=importlib.util.find_spec
        with patch('importlib.util.find_spec',side_effect=lambda name,*a,**k:object() if name=='pypdf' else real(name,*a,**k)),patch.object(extract,'_version',return_value='7.2.0'),\
             patch.dict(sys.modules,{'pypdf':None}):   # import pypdf now raises ImportError, as a partial install or a shadowing module does
            extract._found.clear()
            self.assertTrue(extract.pdf_available())
            read=self.read('a.pdf');self.assertRegex(read['reason'],r'^pdf_off: .*cannot be imported')
            extract._found.clear()
            result=self.sync()
            self.assertEqual(result['pdf_text']['enabled'],False);self.assertIn('cannot be imported',result['pdf_text']['reason'])
            self.assertEqual({k:v[0] for k,v in self.rows().items()},{'a.pdf':'pdf_off','b.docx':None,'c.md':None})
            self.assertIn('cannot be imported',extract.probe(fresh=True,load=True)['pdf']['reason'])


class BrokenPypdf(unittest.TestCase):
    def test_R5_a_shadowing_pypdf_package_on_disk_reads_as_off(self):
        import tempfile
        repo=Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp)/'pypdf').mkdir();(Path(tmp)/'pypdf'/'__init__.py').write_text('raise ImportError("partial install")\n')
            code=('import sys;sys.path[:0]=[sys.argv[1],sys.argv[2]]\nfrom core import extract\n'
                  'try:extract.text("a.pdf",b"%PDF-1.4")\nexcept ValueError as e:print(str(e).split(":")[0])\n'
                  'print(extract.probe()["pdf"]["enabled"],"cannot be imported" in extract.probe()["pdf"]["reason"])\n'
                  'print(extract.probe(fresh=True,load=True)["pdf"]["enabled"])')
            done=subprocess.run([sys.executable,'-I','-c',code,tmp,str(repo)],capture_output=True,text=True,timeout=60)
        self.assertEqual((done.returncode,done.stdout.split()),(0,['pdf_off','False','True','False']),done.stderr)


class HookPath(unittest.TestCase):
    def test_no_hook_module_imports_extract_or_pypdf(self):
        repo=Path(__file__).resolve().parents[1]
        code=('import sys;sys.path.insert(0,sys.argv[1])\n'
              'import hooks.claude_hooks,hooks.codex_hooks,hooks.copilot_hooks,hooks.factory_hooks,hooks.antigravity_hooks,core.runtime,core.hookfast,core.folder_docs,core.folder_policy,core.sources\n'
              'print(sorted(m for m in sys.modules if m=="core.extract" or m.split(".")[0]=="pypdf"))')
        done=subprocess.run([sys.executable,'-I','-c',code,str(repo)],capture_output=True,text=True,cwd=str(repo),timeout=60)
        self.assertEqual((done.returncode,done.stdout.strip()),(0,'[]'),done.stderr)


if __name__=='__main__':unittest.main()
