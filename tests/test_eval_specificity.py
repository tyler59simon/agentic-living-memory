"""core/citations.py and evaluation/eval_specificity.py: the citation check, the fact patterns and a whole run on a tiny store."""
import importlib.util,json,sys,tempfile,unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from core import citations
spec=importlib.util.spec_from_file_location('eval_specificity',ROOT/'evaluation'/'eval_specificity.py')
EVAL=importlib.util.module_from_spec(spec);spec.loader.exec_module(EVAL)

SOURCE=['"""Queue."""','import time','','RETRY_LIMIT=7','','','','','','def drain(queue):','    while queue:','        queue.pop()','','','','','','','def close(queue):','    queue.stop()']

class Citations(unittest.TestCase):
    def states(self,body,lines=SOURCE):
        return [r['state'] for r in citations.check(body,lambda path:lines if path.endswith('queue.py') else None)]
    def test_a_name_or_value_near_the_cited_line_holds(self):
        self.assertEqual(self.states('- **Limit:** RETRY_LIMIT is 7 (queue.py:4)'),['ok'])
        self.assertEqual(self.states('- RETRY_LIMIT caps it (core/queue.py:7)'),['ok'])
    def test_a_name_far_from_the_cited_line_is_wrong(self):
        self.assertEqual(self.states('- `RETRY_LIMIT` caps it (queue.py:19)'),['wrong'])
    def test_a_line_past_the_end_is_wrong(self):
        self.assertEqual(self.states('- `drain` empties it (queue.py:400)'),['wrong'])
    def test_each_citation_is_checked_against_the_text_before_it(self):
        self.assertEqual(self.states('- `drain` pops (queue.py:10) and `close` stops (queue.py:19)'),['ok','ok'])
        self.assertEqual(self.states('- `close` stops (queue.py:10-12) and `RETRY_LIMIT` caps (queue.py:4)'),['wrong','ok'])
    def test_an_unknown_file_and_plain_text_are_not_checked(self):
        self.assertEqual(self.states('- `drain` pops (other.py:10)'),['unchecked'])
        self.assertEqual(self.states('- it does so (queue.py:10)'),['unchecked'])
    def test_code_fences_urls_and_times_are_not_citations(self):
        self.assertEqual(self.states('```\nqueue.py:400\n```\nSee http://host.example:8080 at 10:30'),[])
    def test_a_tail_that_fits_two_files_is_unknown(self):
        read=citations.reader({'a/queue.py':Path('a'),'b/queue.py':Path('b')})
        self.assertIsNone(read('queue.py'))

class Facts(unittest.TestCase):
    def test_every_pattern_must_match_close_together(self):
        need=[r'\b7\b','retr']
        self.assertTrue(EVAL.holds('It retries 7 times',need))
        self.assertFalse(EVAL.holds('7 files'+' x'*200+' retries',need))
        self.assertFalse(EVAL.holds(None,need))
    def test_hit_blocks_split_the_hook_text_by_note(self):
        text='Heading:\n- [x] sandbox:0123abcd One: a\n  more\n- [y] sandbox:4567abcd Two: b\nOther'
        self.assertEqual({k:v.count('\n') for k,v in EVAL.hit_blocks(text).items()},{'sandbox:0123abcd':2,'sandbox:4567abcd':1})
    def test_shipped_questions_are_still_true(self):
        data=json.loads(EVAL.QUESTIONS[0].read_text(encoding='utf-8'))
        self.assertEqual({q['split'] for q in data['questions']},{'dev','holdout'})
        for q in data['questions']:
            self.assertIn(q['source'],(ROOT/q['file']).read_text(encoding='utf-8-sig'),q['q'])

    def test_a_missed_fact_has_one_reason(self):
        self.assertIsNone(EVAL.missed(True,True,['a'],['a']))
        self.assertIsNone(EVAL.missed(False,False,['a'],[]))
        self.assertEqual([EVAL.missed(True,False,['a'],s) for s in ([],['b'],['a','b'])],['no_note','other_note','wrong_part'])
    def test_two_domains_in_one_run_are_refused(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp,patch('core.search.rebuild_index'),self.assertRaisesRegex(ValueError,'more than one domain'):
            EVAL.evaluate(tmp,[{'domain':'a'},{'domain':'b'}])
    def test_each_set_has_both_halves_and_valid_patterns(self):
        import re
        for path in EVAL.QUESTIONS:
            rows=json.loads(path.read_text(encoding='utf-8'))['questions']
            self.assertEqual(len({q['q'] for q in rows}),len(rows))
            self.assertEqual({q['split'] for q in rows},{'dev','holdout'})
            for q in rows:
                for pattern in q['answer']:re.compile(pattern)

class Lookups(unittest.TestCase):
    def test_reads_searches_and_memory_calls_are_counted_apart(self):
        use=lambda name,**args:json.dumps({'message':{'content':[{'type':'tool_use','name':name,'input':args}]}})
        with tempfile.TemporaryDirectory() as tmp:
            for n in (1,2):
                Path(tmp,f'{n}.jsonl').write_text('\n'.join([use('Read',file_path='C:\\r\\a.py'),use('Grep',pattern='x'),use('Bash',command='sed -n 1,9p a.py'),
                    use('Bash',command='alm --json ask q'),use('Bash',command='git status')]),encoding='utf-8')
            report=EVAL.lookups(tmp,1)
        # `git status` is neither, so each session has 4 counted calls plus its read
        self.assertEqual((report['sessions'],report['median_lookups'],report['median_memory_calls'],report['reads'],report['reread_share']),(2,3,1,2,0.5))

if __name__=='__main__':unittest.main()
