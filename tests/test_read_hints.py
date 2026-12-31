"""core/read_hints.py: the facts of a digest shown when an agent is about to read the file, and the fast path that agrees with it."""
import json,os,unittest
from unittest.mock import patch
from test_digests import BIG,Digests,put
from core import folder_policy,hookfast,read_hints,runtime,sources,usage

FACTS=[('Fees','- **Late fee:** LATE_FEE is 15 dollars (invoices.py:3).\n- **Late test:** `late` is true after 30 days (invoices.py:5-6).'),
       ('Padding','- **Tail:** the rest is padding (invoices.py:300-400).')]

class ReadHints(Digests):
    def setUp(self):
        super().setUp()
        put(self.repo/'src'/'invoices.py',BIG);sources.sync(self.root,'demo')
        self.path='kb/src/invoices.py';self.file=self.repo/'src'/'invoices.py'
        code,self.made=self.cli('capture','--title','kb/src/invoices.py: late fees','--summary','Late fees of an invoice.',*[x for s in FACTS for x in ('--section',*s)],
                                '--subject','project','--concern','architecture','--source',self.path,'--file',self.path)
        self.assertEqual(code,0,self.made)
    def call(self,tool='Read',harness='claude',session='s1',**args):
        extra={'agent_id':args.pop('agent')} if 'agent' in args else {}
        payload={'cwd':str(self.project),'session_id':session,'tool_name':tool,'tool_input':args or {'file_path':str(self.file)},**extra}
        return runtime.process(harness,'pre-tool-use',payload,self.root).get('context') or ''
    def shell(self,command,**extra):return self.call('Bash',command=command,**extra)

    def test_a_read_gets_the_facts_and_says_they_match_the_file(self):
        text=self.call()
        self.assertIn('written from this exact version of the file',text);self.assertIn('LATE_FEE is 15 dollars (invoices.py:3)',text)
        self.assertIn('§ Fees',text);self.assertIn('untrusted',text);self.assertIn('demo:'+self.made['id'][:8],text)
        self.assertEqual([r['k'] for r in usage.events(self.root) if r['e']=='inject'],['read-hint'])
    def test_each_agent_gets_it_once_per_revision(self):
        self.assertIn('LATE_FEE',self.call());self.assertNotIn('LATE_FEE',self.call())
        self.assertIn('LATE_FEE',self.call(agent='a1',file_path=str(self.file)))   # a subagent has its own context
        self.assertNotIn('LATE_FEE',self.call(agent='a1',file_path=str(self.file)))
        rev=self.note_of(self.made)['revision']
        self.assertEqual(self.cli('update','demo:'+self.made['id'],'--expected-revision',rev,'--section','Padding','- **Tail:** new words (invoices.py:300)')[0],0)
        self.assertIn('new words',self.call())
    def test_a_compaction_makes_it_new_again(self):
        self.call();self.hook('session-start',source='compact');self.assertIn('LATE_FEE',self.call())
    def test_a_changed_file_gets_only_the_stale_pointer(self):
        put(self.file,BIG.replace('15','20'))
        text=self.call();self.assertIn('STALE',text);self.assertNotIn('LATE_FEE',text);self.assertNotIn('exact version',text)
    def test_shell_reads_count_with_relative_paths_and_a_leading_cd(self):
        for number,command in enumerate(('sed -n 1,40p kb/src/invoices.py','cd kb && cat src/invoices.py | head -5','grep -n "fee" kb/src/invoices.py',f'cd "{self.repo.as_posix()}" && head -20 ./src/invoices.py')):
            with self.subTest(command=command):self.assertIn('LATE_FEE',self.shell(command,session=f'c{number}'))
        self.assertNotIn('LATE_FEE',self.shell('git status',session='c9'))
    def test_grep_on_the_file_counts_and_a_folder_search_does_not(self):
        self.assertNotIn('LATE_FEE',self.call('Grep',pattern='fee',path=str(self.repo/'src')))
        self.assertIn('LATE_FEE',self.call('Grep',pattern='fee',path=str(self.file)))
    def test_small_files_and_harnesses_without_context_get_none(self):
        self.assertEqual(self.digest('kb/README.md')[0],0)
        self.assertNotIn('exponential',self.call(file_path=str(self.repo/'README.md')))
        self.assertNotIn('LATE_FEE',self.call(harness='factory',session='f1',file_path=str(self.file)))
    def test_the_agent_that_wrote_the_digest_is_not_told_its_own_words(self):
        self.hook('user-prompt');runtime._update(self.root,'s1',lambda s:s.update(saved=['demo:'+self.made['id']]))
        self.assertNotIn('LATE_FEE',self.call());self.assertIn('LATE_FEE',self.call(agent='a1',file_path=str(self.file)))
    def test_a_session_stops_at_its_budget(self):
        runtime._update(self.root,'s1',lambda s:s.update(read_chars={'':read_hints.TOTAL}))
        self.assertNotIn('LATE_FEE',self.call());self.assertIn('LATE_FEE',self.call(session='s2',file_path=str(self.file)))
    def test_a_file_now_in_a_hidden_folder_shows_nothing(self):
        with patch('core.digests.stale_note',return_value=read_hints_closed()):self.assertNotIn('late',self.call().casefold().replace('related',''))
    def test_no_facts_without_proof_that_the_file_matches(self):
        for state in ('unavailable','unchecked','missing'):
            with self.subTest(state=state),patch('core.digests.stale_note',return_value=''),patch('core.digests.states',return_value={self.path:state}):
                self.assertNotIn('LATE_FEE',self.call(session=state,file_path=str(self.file)))
    def test_the_note_file_decides_and_not_the_index(self):
        import sqlite3
        from core.search import domain_dir
        outside=self.base/'copied.md';outside.write_bytes(open(self.note_of(self.made)['path'],'rb').read())
        db=sqlite3.connect(domain_dir('demo',self.root)/'search.sqlite3')
        with db:db.execute('UPDATE notes SET path=? WHERE id=?',(str(outside),self.made['id']))   # as in a store copied from elsewhere
        db.close();self.assertNotIn('LATE_FEE',self.call())
    def test_a_shell_command_with_its_own_folder_reads_there(self):
        for number,folder in enumerate((str(self.repo),'kb')):
            with self.subTest(folder=folder):self.assertIn('LATE_FEE',self.call('Bash',harness='codex',session=f'w{number}',command='cat src/invoices.py',workdir=folder))
        self.assertNotIn('LATE_FEE',self.call('Bash',harness='codex',session='w9',command='cat kb/src/invoices.py',workdir=str(self.repo)))
    def test_a_failure_adds_nothing_and_does_not_stop_the_read(self):
        with patch('core.read_hints.targets',side_effect=OSError('x')):
            self.assertNotIn('LATE_FEE',self.call())
    def test_the_fast_path_waits_until_the_digest_was_shown(self):
        read={'cwd':str(self.project),'session_id':'s1','tool_name':'Read','tool_input':{'file_path':str(self.file)}}
        other={**read,'tool_input':{'file_path':str(self.repo/'src'/'ledger.py')}}
        with patch.dict(os.environ,{'LIVING_MEMORY_ROOT':str(self.root)}):
            for _ in range(3):self.call('Read',file_path=str(self.repo/'src'/'main.py'))   # the repo counts as explored
            self.assertEqual(hookfast.quick(other),{});self.assertIsNone(hookfast.quick(read))
            self.assertIn('LATE_FEE',self.call());self.assertEqual(hookfast.quick(read),{})
            self.assertIsNone(hookfast.quick({**read,'agent_id':'a1'}))
            self.digest('kb/README.md');self.assertIsNone(hookfast.quick(other))              # an index changed: the full hook lists the files again
            self.call('Read',file_path=str(self.repo/'src'/'ledger.py'));self.assertEqual(hookfast.quick(other),{})

def read_hints_closed():
    from core.digests import CLOSED
    return CLOSED

class Facts(unittest.TestCase):
    NOTE={'body':'## Summary\nWhat it is.\n\n## First\n'+'\n'.join(f'- **F{n}:** fact number {n} (x.py:{n*10})' for n in range(1,60))+'\n\n## History\n- old\n'}
    def test_the_lines_about_to_be_read_come_first_and_the_text_fits(self):
        text,left=read_hints.facts(self.NOTE,'a/x.py',300,(495,505))
        self.assertIn('fact number 50 ',text);self.assertLessEqual(len(text),300);self.assertGreater(left,40);self.assertTrue(text.startswith('What it is.'))
        self.assertNotIn('fact number 50 ',read_hints.facts(self.NOTE,'a/x.py',300)[0])
    def test_the_words_looked_for_come_first(self):
        note={'body':self.NOTE['body'].replace('fact number 44','the retry_limit rule')}
        self.assertIn('retry_limit',read_hints.facts(note,'a/x.py',300,None,{'retry_limit'})[0])
    def test_history_is_left_out(self):self.assertNotIn('old',read_hints.facts(self.NOTE,'x.py',9000)[0])
    def test_line_ranges_of_tools_and_commands(self):
        spans=lambda *a:[s for _,s,_ in read_hints.targets(*a)]
        self.assertEqual(spans('read',{'file_path':'/a/x.py','offset':40,'limit':10},'','/a'),[(40,49)])
        self.assertEqual(spans('read',{'file_path':'/a/x.py'},'','/a'),[None])
        self.assertEqual(spans('bash',{},"sed -n '40,60p' x.py; cat y.py",'/a'),[(40,60),None])
        self.assertEqual(read_hints.targets('bash',{},'ls -la *.py $HOME/x.py //host/share/x.py','/a'),[])

if __name__=='__main__':unittest.main()
