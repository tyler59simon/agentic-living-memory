"""The docs that list the note types name every type of core.note_types.NOTE_TYPES."""
import re,unittest
from pathlib import Path
from core.note_types import NOTE_TYPES

ROOT=Path(__file__).resolve().parent.parent

class NoteTypeLists(unittest.TestCase):
    def test_each_doc_lists_every_note_type(self):
        for name in ('README.md','docs/ARCHITECTURE.md','docs/SCRIPT_REFERENCE.md'):
            with self.subTest(doc=name):
                lines=[l for l in (ROOT/name).read_text(encoding='utf-8').splitlines() if 'knowledge, decision, preference' in l]
                self.assertEqual(len(lines),1,'expected one line listing the note types')
                listed=set(re.findall(r'[a-z]+',lines[0].split('knowledge, decision',1)[1].split('.',1)[0]))|{'knowledge','decision'}
                self.assertFalse(set(NOTE_TYPES)-listed,'missing: '+', '.join(sorted(set(NOTE_TYPES)-listed)))

class MaintenanceDocs(unittest.TestCase):
    def test_the_maintenance_clause_is_stated_where_writes_are_described_and_the_reference_ships(self):
        from core.instructions import PROTOCOL,TOPICS
        from core.installer_lifecycle import SOFTWARE_ROOTS
        for part in ('maintenance the user enabled','records why','restore REF'):self.assertIn(part,TOPICS['writes'][1])
        self.assertIn('asks the user before delete, merge and retag',PROTOCOL)
        for name in ('AGENTS.md','docs/PROTOCOL.md'):
            self.assertIn('maintenance the user enabled'.lower(),(ROOT/name).read_text(encoding='utf-8').lower(),name)
        self.assertIn('docs',SOFTWARE_ROOTS);self.assertTrue((ROOT/'docs'/'NOTE_MAINTENANCE.md').is_file())

class ReleaseGates(unittest.TestCase):   # REL-R4
    def test_every_file_the_installer_ships_exists(self):
        from core.installer_lifecycle import ROOT_DOCUMENTS
        self.assertFalse([name for name in ROOT_DOCUMENTS if not (ROOT/name).is_file()])

    def test_no_python_file_starts_with_a_byte_order_mark(self):
        skip={'.git','__pycache__','.cache','build','dist'}
        found=[str(p.relative_to(ROOT)) for p in ROOT.rglob('*.py') if not skip&set(p.relative_to(ROOT).parts) and p.read_bytes()[:3]==b'\xef\xbb\xbf']
        self.assertFalse(found,'remove the UTF-8 BOM from: '+', '.join(found))

USER_DOCS=sorted([*ROOT.glob('*.md'),*ROOT.glob('docs/**/*.md'),*ROOT.glob('templates/*.md')])

def anchors(doc):
    """The GitHub anchors of a Markdown file's headings."""
    text=re.sub(r'```.*?```','',doc.read_text(encoding='utf-8'),flags=re.S)
    return {re.sub(r'[^\w\- ]','',h.strip().lower()).replace(' ','-') for h in re.findall(r'^#{1,6} (.+)$',text,flags=re.M)}

class DocLinks(unittest.TestCase):   # REL-R2
    def test_relative_links_point_at_files_that_exist(self):
        for doc in USER_DOCS:
            text=re.sub(r'```.*?```','',doc.read_text(encoding='utf-8'),flags=re.S)
            for target in re.findall(r'\]\(([^)\s]+)\)',text):
                path,_,anchor=target.partition('#')
                if re.match(r'[a-z]+:',path):continue
                with self.subTest(doc=doc.name,link=target):
                    linked=doc.parent/path if path else doc
                    self.assertTrue(linked.exists(),f'{doc.relative_to(ROOT)} links to missing {target}')
                    if anchor and linked.suffix=='.md':self.assertIn(anchor,anchors(linked),f'{doc.relative_to(ROOT)} links to a missing heading: {target}')

    def test_the_readme_indexes_every_doc(self):
        readme=(ROOT/'README.md').read_text(encoding='utf-8')
        for doc in [*ROOT.glob('*.md'),*ROOT.glob('docs/*.md')]:
            if doc.name in ('README.md','AGENTS.md'):continue   # AGENTS.md is the repo's own agent instructions
            with self.subTest(doc=doc.name):self.assertIn(f']({doc.relative_to(ROOT).as_posix()})',readme)

    def test_install_docs_do_not_pin_one_python_version(self):
        for doc in [ROOT/'README.md',ROOT/'docs'/'INSTALLATION.md',ROOT/'docs'/'INTEGRATION.md',*ROOT.glob('docs/adapters/**/*.md')]:
            with self.subTest(doc=doc.name):self.assertNotIn('py -3.15',doc.read_text(encoding='utf-8'))

class CompatibilityPromise(unittest.TestCase):   # REL-COMPAT: what INSTALLATION.md says 1.x keeps stable matches the code
    def setUp(self):
        text=(ROOT/'docs'/'INSTALLATION.md').read_text(encoding='utf-8')
        self.section=text.split('## Versions and compatibility',1)[1].split('\n## ',1)[0]

    def bullet(self,label):
        found=re.search(r'^- \*\*'+re.escape(label)+r':\*\*(.*)$',self.section,re.M)
        self.assertIsNotNone(found,f'no {label} bullet in Versions and compatibility')
        # A bullet goes on in its indented lines (a nested list, a second paragraph), up to the next line that is not indented
        rest=re.match(r'(?:\n(?:[ \t]+\S.*|[ \t]*(?=\n[ \t]+\S)))*',self.section[found.end():]).group(0)
        return found.group(1)+rest

    def test_error_codes_and_exit_codes(self):
        import io,contextlib
        from core.cli import error_code,report_error
        line=self.bullet('Errors and exit codes')
        named=set(re.findall(r'`([a-z_]+)`',line.split('keep their meaning')[0]))-{'ok','error','code','message','next'}
        samples={'busy':error_code('timed out locking store',TimeoutError()),'revision_required':error_code('revision_required: pass it'),
                 'stale':error_code('stale_revision: changed'),'conflict':error_code('conflict: two notes'),'invalid':error_code('bad_arguments: x')}
        self.assertEqual(named,set(samples.values()))
        for code in named:
            with contextlib.redirect_stderr(io.StringIO()):exit_code=report_error('x',code,True)
            with self.subTest(code=code):self.assertRegex(line,rf'{exit_code} for [^.]*`{code}`')

    def test_mcp_tool_names(self):
        from core.mcp_server import _tools
        line=self.bullet('MCP tools')
        read,write=line.split('alm-write')
        self.assertEqual(set(re.findall(r'`([a-z]+)`',read)),set(_tools('read')))
        self.assertEqual(set(re.findall(r'`([a-z]+)`',write)),set(_tools('write')))

    def test_version_fields(self):
        from types import SimpleNamespace
        from core.cli import _cmd_version
        from core.installer_lifecycle import installed_stamp
        result=_cmd_version(None,None,None,None,None,SimpleNamespace(choices={'version':None}))
        line=self.bullet('`alm version`')
        top,install=line.split('(',1)[0]+line.split(')',1)[1],line.split('(',1)[1].split(')',1)[0]
        self.assertEqual(set(re.findall(r'`([a-z_]+)`',top)),set(result)-{'ok'})
        stamp=installed_stamp(ROOT) or {'release':0,'commit':0,'dirty':0,'source':0,'interpreter':0}
        self.assertEqual(set(re.findall(r'`([a-z_]+)`',install)),set(stamp))

if __name__=='__main__':unittest.main()
