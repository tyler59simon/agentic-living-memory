"""The prompt hook's injection controller (core/injection.py): levels, follow-ups, acknowledgments, section-level dedupe
and the one budget, through the real hook path. Lexical only unless a test installs the tiny model."""
from unittest.mock import patch
from core import injection,runtime,semantic
from core.notes import capture
from core.repository import digest
from test_core import StoreFixture
from pathlib import Path
from core.notes import change
from core.search import file_notes
from core import session_start

TAGS=['subject/project','concern/decision']
DECISION='''Event delivery uses the outbox table polled by the dispatcher.

## Why
Polling the outbox keeps delivery inside the database transaction, so no message is lost when the dispatcher restarts.

## Alternatives considered
- Kafka streaming: rejected because running a broker cluster costs more than the volume needs.
- Direct webhooks from request handlers: rejected because a failed call loses the event.
'''
RUNBOOK='''Rotate the signing keys every quarter.

## Steps
1. Run `keyctl rotate --all --confirm` on the vault host.
2. Restart the gateway with `svc restart gateway`.
3. Check `keyctl status` shows the new key id.
'''

class Base(StoreFixture):
    def setUp(self):
        super().setUp()
        self.decision=capture('Event delivery design',DECISION,TAGS,'demo',self.root,type='decision')
    def prompt(self,text,session='s'):
        payload={'cwd':str(self.base/'project'),'session_id':session,'prompt':text}
        return runtime.process('claude','user-prompt',payload,self.root)['context']
    def start(self,session='s',source='startup'):
        runtime.process('claude','session-start',{'cwd':str(self.base/'project'),'session_id':session,'source':source},self.root)

class BestFacts(Base):
    LIMITS='## Limits\n'+'\n'.join(f'- **{n}:** {t}' for n,t in (('Backups','the store keeps seven snapshots before it prunes the oldest one of them'),('Bundles','an import holds fifty thousand entries and one hundred megabytes'),
        ('Retries','a connector retries a failed request three times with a growing pause'),('Pages','a sync stops after five thousand pages of one remote space'),('Tokens','an access token lives for ninety minutes and is never written to disk')))
    def test_evidence_shows_the_bullets_that_answer_and_not_the_opening(self):
        capture('Store limits','Limits of the store.\n\n'+self.LIMITS,TAGS,'demo',self.root,type='decision')
        text=self.prompt('how long does an access token live in minutes')
        self.assertIn('ninety minutes',text);self.assertNotIn('seven snapshots',text)
    def test_the_choice_keeps_the_order_and_the_width(self):
        best=injection._best(self.LIMITS.split('\n')[1:],{'token','minute','snapshot'},300)
        self.assertLess(best.index('seven snapshots'),best.index('ninety minutes'));self.assertIn('…',best);self.assertLessEqual(len(best),304)
    def test_a_short_section_a_fence_and_no_shared_word_keep_the_opening(self):
        self.assertIsNone(injection._best(['one token','two'],{'token'},300))
        self.assertIsNone(injection._best(self.LIMITS.split('\n'),{'zebra'},300))
        note=self.base/'n.md';note.write_bytes(b'## A\n- one\n  more\n\n```\ntoken\n```\n- two\n');hit={'path':str(note),'revision':digest(note.read_bytes())}
        self.assertEqual(injection._rows(hit,{'lines':[1,3]}),['one more']);self.assertEqual(injection._rows(hit,{'lines':[1,8]}),[])
        self.assertEqual(injection._rows({**hit,'revision':'0'},{'lines':[1,3]}),[])

class DigestFacts(Base):
    """The facts of a digest come from every section of it, not from one."""
    BODY='## Retry rules\n- **Attempts:** a failed call runs again five times (queue.py:12)\n- **Pause:** the worker sleeps between attempts (queue.py:14)\n\n## Storage\n- **Batch:** one commit writes 250 rows (queue.py:40)\n- **Path:** the table lives beside the outbox (queue.py:44)\n'
    def hit(self,body=BODY,title='demo/queue.py: work queue'):
        from core import units
        path=self.base/'digest.md';path.write_bytes(body.encode('utf-8'))
        note={'id':'d1','title':title,'body':body,'path':str(path),'sources':[{'path':'demo/queue.py','sha256':'0'}]}
        return {'path':str(path),'revision':digest(path.read_bytes()),'title':title,'sources':note['sources'],'units':units.extract(note)}
    def test_facts_come_from_two_sections_in_the_order_of_the_note(self):
        found=injection.facts(self.hit(),{'attempt','commit'})
        self.assertLess(found['facts'].index('runs again five times'),found['facts'].index('250 rows'));self.assertLessEqual(len(found['facts']),injection.EVIDENCE)
    def test_a_word_of_the_title_or_a_number_alone_brings_no_fact(self):
        self.assertIsNone(injection.facts(self.hit(),{'queue'}))
        self.assertIsNone(injection.facts(self.hit(),{'zebra'},'how many zebras at most'))
    def test_the_line_names_one_section_with_its_lines_or_says_that_there_are_more(self):
        hit={**self.hit(),'domain':'demo','id':'d1','type':'knowledge'}
        self.assertIn('§ Storage (lines 5-7): ',injection.line(hit,injection.facts(hit,{'commit'}),'evidence',300))
        both=injection.line(hit,injection.facts(hit,{'attempt','commit'}),'evidence',300)
        self.assertIn('§ Facts from 2 sections: ',both);self.assertNotIn('(lines',both)
    def test_a_rejected_option_stays_out_of_mixed_facts(self):
        found=injection.facts(self.hit(self.BODY+'\n## Alternatives considered\n- **Broker:** a commit in Kafka holds each attempt\n'),{'attempt','commit'})
        self.assertIn('250 rows',found['facts']);self.assertNotIn('Kafka',found['facts'])
    def test_a_long_fact_gives_the_sentence_that_answers(self):
        body='## Notes\n- **Worker:** '+'The worker polls the table and sleeps when there is nothing to do. '*6+'The capacity is 64 jobs.\n'
        self.assertIn('64 jobs',injection.facts(self.hit(body),{'capacity'})['facts'])
    def test_the_note_is_read_once(self):
        with patch.object(injection,'_note_lines',wraps=injection._note_lines) as read:injection.facts(self.hit(),{'attempt','commit'})
        self.assertEqual(read.call_count,1)
    def test_an_amount_prefers_the_fact_with_a_number_and_ignores_cited_lines(self):
        body='## Limits\n- **Batch rule:** a batch ends when the clock says so (queue.py:12)\n- **Batch size:** a batch holds 250 rows (queue.py:40)\n'
        with patch.object(injection,'EVIDENCE',60):
            self.assertIn('250',injection.facts(self.hit(body),{'batch'},'how large is a batch')['facts'])
            self.assertIn('clock',injection.facts(self.hit(body),{'batch'},'when does a batch end')['facts'])
    def test_other_facts_of_the_same_note_have_another_key(self):
        with patch.object(injection,'EVIDENCE',60):
            keys={injection.unit_key(injection.facts(self.hit(),{w})) for w in ('attempt','commit')}
        self.assertEqual(len(keys),2)
    def test_the_prompt_hook_shows_a_fact_from_the_second_section(self):
        import hashlib
        source=self.base/'project/queue.py';source.parent.mkdir(exist_ok=True);source.write_text('x=1\n',encoding='utf-8')
        try:capture('project/queue.py: work queue','Runs queued work.\n\n'+self.BODY+'\n## Why\nThe worker sleeps between attempts so that the database recovers.\n',TAGS,'demo',self.root,type='knowledge',sources=[{'path':'project/queue.py','sha256':hashlib.sha256(source.read_bytes()).hexdigest()}])
        except TypeError as exc:self.fail(exc)
        why=self.prompt('why does the queue worker sleep between attempts',session='why')
        self.assertIn('§ Why',why);self.assertIn('database recovers',why)
        text=self.prompt('queue attempts and rows in one commit')
        self.assertIn('runs again five times',text);self.assertIn('250 rows',text)

class Delivery(Base):
    def test_a_section_question_gets_that_section_as_evidence(self):
        text=self.prompt('why do we poll the outbox dispatcher transaction')
        self.assertIn('Event delivery design — Event delivery uses the outbox table polled by the dispatcher. § Why',text)   # the summary leads the section
        self.assertIn('no message is lost',text)
        self.assertRegex(text,r'§ Why \(lines \d+-\d+\)')

    def test_a_rejected_option_is_labelled_and_never_shown_as_the_choice(self):
        text=self.prompt('kafka streaming broker cluster')
        self.assertIn('§ Alternatives considered [rejected or considered options, not the decision]',text)

    def test_a_general_question_gets_the_pointer_line(self):
        text=self.prompt('event delivery design')
        line=next(l for l in text.splitlines() if 'Event delivery design' in l)
        self.assertNotIn('§',line);self.assertIn(' — ',line)

    def test_acknowledgments_retrieve_nothing(self):
        for text in ('thanks!','ok, go ahead','LGTM','sounds good.'):
            self.assertNotIn('Event delivery',self.prompt(text,'ack-'+text[:3]))

    def test_a_short_follow_up_answers_from_the_previous_topic(self):
        self.prompt('event delivery design')
        text=self.prompt('why?')
        self.assertIn('§ Why',text);self.assertIn('no message is lost',text)
        text=self.prompt('what were the alternatives?')
        self.assertIn('§ Alternatives considered',text)

    def test_a_follow_up_answers_stale_when_a_hashed_file_changed_since_the_topic_was_found(self):
        src=self.base/'project'/'cfg.py';src.parent.mkdir(parents=True,exist_ok=True);src.write_bytes(b'retry = 3\n')
        capture('Retry limit config','The retry limit is read from the config.\n\n## Why\nThe limit keeps a failing call from looping forever.',['subject/project','concern/architecture'],'demo',self.root,files=['cfg.py'])
        self.assertNotIn('STALE',self.prompt('retry limit config'))
        src.write_bytes(b'retry = 5\n');text=self.prompt('why?')
        self.assertIn('Retry limit config',text);self.assertIn('STALE: cfg.py changed since this note',text)

    def test_a_follow_up_with_no_previous_topic_is_quiet(self):
        self.assertNotIn('Event delivery',self.prompt('why?','fresh'))

    def test_the_same_section_is_not_repeated_but_another_section_is_delivered(self):
        first=self.prompt('why do we poll the outbox dispatcher transaction')
        self.assertIn('§ Why',first)
        again=self.prompt('outbox dispatcher transaction polling')
        self.assertNotIn('§ Why',again)
        other=self.prompt('kafka streaming broker cluster rejected')
        self.assertIn('§ Alternatives considered',other)

    def test_an_explicit_request_and_a_new_revision_deliver_again(self):
        self.prompt('why do we poll the outbox dispatcher transaction')
        self.assertIn('§ Why',self.prompt('remind me why we poll the outbox dispatcher transaction'))
        path=next((self.root/'domains/demo/notes').glob('*event-delivery*'))
        path.write_text(path.read_text(encoding='utf-8').replace('dispatcher restarts','dispatcher restarts or crashes'),encoding='utf-8')
        from core.search import rebuild_index
        rebuild_index('demo',self.root)
        self.assertIn('§ Why',self.prompt('why do we poll the outbox dispatcher transaction'))

    def test_a_new_session_or_compaction_forgets_what_was_delivered(self):
        self.prompt('why do we poll the outbox dispatcher transaction')
        self.start(source='compact')
        self.assertIn('§ Why',self.prompt('why do we poll the outbox dispatcher transaction'))

    def test_asking_for_detail_expands_the_section(self):
        capture('Signing key rotation',RUNBOOK,TAGS,'demo',self.root,type='runbook',allow_similar=True)
        text=self.prompt('show me the exact steps to rotate signing keys with keyctl')
        self.assertIn('keyctl status',text)   # the last step: the section was not cut to the evidence width
        self.assertIn('§ Steps',text)

    def test_the_budget_keeps_the_first_hit_and_drops_later_ones(self):
        for i in range(4):capture(f'Outbox fact {i}','Outbox dispatcher transaction detail. '*40,TAGS,'demo',self.root,allow_similar=True)
        with patch.object(injection,'PROMPT_CAP',300):
            text=self.prompt('outbox dispatcher transaction detail')
        self.assertEqual(sum(1 for l in text.splitlines() if l.startswith('- [')),1)

    def test_within_never_drops_the_first_line(self):
        self.assertEqual(injection.within(['x'*500,'y'],'h',10),1)
        self.assertEqual(injection.within(['a','b','c'],'h',100),3)

    def test_the_line_format_before_units_is_one_switch_away(self):
        with patch.object(runtime,'DELIVERY',False):
            text=self.prompt('why do we poll the outbox dispatcher transaction','legacy')
        self.assertIn('Event delivery design — ',text);self.assertNotIn('§',text)

    def test_cuts_are_at_sentence_ends(self):
        text=injection._cut('First sentence is here. Second sentence goes on and on and on.',40)
        self.assertEqual(text,'First sentence is here. …')

class Classifiers(StoreFixture):
    def test_follow_up_roles(self):
        self.assertEqual(injection.follow_up('why?',set()),'rationale')
        self.assertEqual(injection.follow_up('what was the alternative?',{'alternative'}),'alternative')
        self.assertEqual(injection.follow_up('does that still apply?',{'apply'}),'overview')
        self.assertIsNone(injection.follow_up('why does the gateway cache keys for an hour',{'gateway','cache','keys','hour'}))
        self.assertIsNone(injection.follow_up('ok',set()))

    def test_acks(self):
        for text in ('yes','Thanks!','ok go ahead','lgtm','sounds good, proceed'):self.assertTrue(injection.is_ack(text),text)
        for text in ('yes, but why the outbox?','ok so what about kafka','no'):self.assertFalse(injection.is_ack(text),text)

class ReviewFindings(Base):
    """Regressions for the 2026-11-12 Codex review of this branch."""
    def test_a_named_new_topic_is_not_a_follow_up(self):
        self.assertIsNone(injection.follow_up('why Redis?',{'redis'}))
        self.assertEqual(injection.follow_up('why is that slow?',{'slow'}),'rationale')
        self.prompt('event delivery design')
        self.assertNotIn('§ Why',self.prompt('why Redis?'))

    def test_a_prompt_that_finds_nothing_clears_the_topic(self):
        self.prompt('event delivery design')
        self.prompt('banana orchard harvest schedule')
        self.assertNotIn('Event delivery',self.prompt('why?'))

    def test_fenced_steps_keep_their_lines_and_indentation(self):
        fence='`'*3
        body=('Recreate the queue config.\n\n## Steps\nRun this on the broker host:\n'+fence+'bash\ncat <<EOF > /etc/q.conf\n  retention: 7d\nEOF\n'+fence+'\nThen restart the broker.')
        capture('Queue config recreation',body,TAGS,'demo',self.root,type='runbook',allow_similar=True)
        text=self.prompt('show me the exact steps to recreate the queue config on the broker host')
        self.assertIn('cat <<EOF > /etc/q.conf\n      retention: 7d\n    EOF',text)   # indented under the hit line, inner indent kept

    def test_a_long_first_code_block_is_left_out_with_a_pointer(self):
        # HOOK-4b: a first fence was kept whole however long, and _block's indent was not counted, so one hit could reach 4,000+ characters.
        fence='`'*3
        long=fence+'bash\n'+'true\n'*700+fence+'\nThen restart the broker.'
        out=injection._cut(long,injection.EXPANDED,injection.BLOCK_INDENT,'demo:ab12')
        self.assertIn('(a 700-line code block is left out; read demo:ab12 for it)',out)
        self.assertNotIn(fence,out);self.assertIn('Then restart the broker.',out)
        capture('Index rebuild procedure','Rebuild the search index.\n\n## Steps\n'+long,TAGS,'demo',self.root,type='runbook',allow_similar=True)
        text=self.prompt('show me the exact steps for the index rebuild procedure')
        line=text[text.index('- [RUNBOOK'):]
        line=line[:line.index('\n- [')] if '\n- [' in line else line
        self.assertLessEqual(len(line),injection.LINE_MAX);self.assertIn('code block is left out',line)

    def test_the_indent_counts_against_the_width(self):
        fence='`'*3
        code=fence+'\n'+'xxxx\n'*40+fence   # 212 characters as stored, 380 once indented under the hit line
        self.assertEqual(injection._cut(code+'\nmore',300),code+'\nmore')
        self.assertIn('code block is left out',injection._cut(code+'\nmore',300,injection.BLOCK_INDENT))
        prose='First sentence is here. Second sentence goes on and on and on.'
        self.assertEqual(injection._cut(prose,40,injection.BLOCK_INDENT),injection._cut(prose,40))

    def test_the_first_hit_fits_the_reserve(self):
        self.assertLessEqual(len(injection.HEADING)+1+injection.LINE_MAX+1,runtime.HIT_RESERVE)

    def test_recall_cut_by_the_budget_stays_eligible(self):
        self.start(source='compact')
        with patch('core.recall.auto',return_value=('x'*(injection.PROMPT_CAP+1),[1,2])),patch.object(runtime,'RECALL_HARNESSES',{'claude'}):
            self.prompt('event delivery design')
        state=runtime.read_json(runtime._pointer(self.root,'s'),{})
        self.assertEqual(state.get('recalled'),[])

    def test_read_section_returns_that_section_of_the_served_body(self):
        import io,json,contextlib
        from revision_fill import main
        out=io.StringIO()
        with contextlib.redirect_stdout(out):code=main(['--root',str(self.root),'--domain','demo','read',self.decision['id'],'--section','why'])
        result=json.loads(out.getvalue())
        self.assertEqual(code,0);self.assertEqual(result['section']['heading'],'Why');self.assertIn('no message is lost',result['body'])
        self.assertNotIn('Kafka',result['body'])
        path=next((self.root/'domains/demo/notes').glob('*event-delivery*'));lines=path.read_text(encoding='utf-8').split('\n')
        first,last=result['section']['lines'];self.assertEqual(lines[first-1],'## Why');self.assertIn('no message is lost',lines[last-1])

    def test_read_section_gives_no_lines_when_the_served_body_differs_from_the_file(self):
        import io,json,contextlib
        from core import notes
        from revision_fill import main
        real=notes.find_note
        def approved(note_id,domain,root=None,*a,**k):
            path,note=real(note_id,domain,root,*a,**k)
            return path,dict(note,body=note['body'].replace('no message is lost','APPROVED TEXT'))   # a served body the file no longer holds
        out=io.StringIO()
        with patch.object(notes,'find_note',approved),contextlib.redirect_stdout(out):
            main(['--root',str(self.root),'--domain','demo','read',self.decision['id'],'--section','Why'])
        result=json.loads(out.getvalue())
        self.assertIn('APPROVED TEXT',result['body']);self.assertNotIn('no message is lost',result['body'])
        self.assertIsNone(result['section']['lines'])   # the file no longer holds that body, so its line numbers would mislead


class RedeliveryAndCaps(StoreFixture):
    def prompt(self, text):
        return runtime.process('claude', 'user-prompt', {'cwd': str(self.base / 'project'), 'session_id': 's', 'prompt': text}, self.root)['context']

    def test_a_corrected_note_is_delivered_again_and_an_unchanged_one_is_not(self):
        n = capture('Deployment rollback checklist', 'Drain, revert, verify.', TAGS, 'demo', self.root)
        self.assertIn('Deployment rollback checklist', self.prompt('deployment rollback checklist steps'))
        self.assertNotIn('Deployment rollback checklist', self.prompt('deployment rollback checklist again'))
        change(n['id'], 'demo', 'update', self.root, body='Drain, snapshot the database, revert, verify.')
        self.assertIn('snapshot the database', self.prompt('deployment rollback checklist steps'))


    def test_file_hint_skips_a_row_whose_canonical_file_changed(self):
        n = capture('Parser module note', 'The parser in src/parser.py is hand written.', TAGS, 'demo', self.root, files=['src/parser.py'])
        self.assertEqual([h['id'] for h in file_notes('src/parser.py', ['demo'], self.root, ensure_fresh=False)], [n['id']])
        path = Path(n['path'])
        path.write_text(path.read_text(encoding='utf-8').replace('["src/parser.py"]', '[]').replace('src/parser.py', 'the parser'), encoding='utf-8')
        self.assertEqual(file_notes('src/parser.py', ['demo'], self.root, ensure_fresh=False), [])

    def test_session_start_never_passes_the_hard_cap(self):
        capture('Prefer small commits', 'Keep commits small.', TAGS, 'demo', self.root, type='preference')
        with patch.object(runtime, 'protocol', lambda *a, **k: 'protocol line\n' * 1000):
            text = runtime.process('claude', 'session-start', {'cwd': str(self.base / 'project'), 'session_id': 'cap'}, self.root)['context']
        self.assertLessEqual(len(text), session_start.HARD_CAP)


class DueTitlesBudget(StoreFixture):
    def test_long_due_titles_stay_within_the_budget(self):
        for i in range(3):
            capture(f'Overdue {i} ' + ' '.join(f'word{j}' for j in range(200)), 'A.', TAGS, 'demo', self.root,
                    type='status', review_by='2020-01-01', allow_similar=True)
        for budget in (300, 800):
            text = session_start.build_context(str(self.base / 'project'), self.root, budget)[0]
            self.assertLessEqual(len(text), budget, budget)
