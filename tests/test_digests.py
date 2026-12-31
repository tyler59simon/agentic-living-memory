"""Digest notes (remediation phase 5): `sources` provenance (path + sha256) on any note, staleness when the file changes, the STALE prefix
where a digest is injected, review and follow-through, ingest-scan's ranked worklist, and capture-key idempotency."""
import contextlib,hashlib,io,json,os,shutil,sys,unittest
from pathlib import Path
from unittest.mock import patch
from test_core import StoreFixture
from core import digests,runtime,sources
from revision_fill import main
from core.notes import find_note
from core.repository import clean_sources,inventory,validate

README='# Billing Service\n\n## Retry policy\n\nFailed payment captures are retried with exponential backoff. The first retry waits 30 seconds.\n'
ADR='# 0003 Use event sourcing\n\nStatus: accepted\n\nThe ledger is an append-only event log.\n'
LEDGER='"""Ledger."""\n\ndef reconcile_ledger(db):\n    return db.read("balance_snapshot")\n'+'# padding\n'*60
MAIN='import ledger\n\ndef main():\n    ledger.reconcile_ledger(None)\n'
UTIL='def tiny():\n    return 1\n'

def sha(text):return hashlib.sha256(text.encode()).hexdigest()
def put(path,text):Path(path).write_bytes(text.encode())   # bytes as written: no newline translation, so the hash is sha(text)

class Digests(StoreFixture):
    """A bound project holding a git repo `kb/` with docs and code."""
    def setUp(self):
        super().setUp()
        self.project=self.base/'project';self.repo=self.project/'kb'
        for rel,text in {'README.md':README,'docs/adr/0003-use-event-sourcing.md':ADR,'src/ledger.py':LEDGER,'src/main.py':MAIN,'src/util.py':UTIL,
                         'docs/guide.md':'# Guide\n\nHow to run the billing service locally.\n','tests/test_ledger.py':'import ledger\n'+'# padding\n'*60}.items():
            path=self.repo/rel;path.parent.mkdir(parents=True,exist_ok=True);put(path,text)
        (self.repo/'.git').mkdir()
        self.scratch=self.base/'scratch';self.scratch.mkdir()
    def cli(self,*argv,domain='demo'):
        out,err=io.StringIO(),io.StringIO()
        with contextlib.redirect_stdout(out),contextlib.redirect_stderr(err):
            try:code=main(['--root',str(self.root),'--cwd',str(self.project),*(['--domain',domain] if domain else []),*argv])
            except SystemExit as exc:code=exc.code
        text=out.getvalue() or err.getvalue()
        return code,(json.loads(text) if text.strip().startswith(('{','[')) else text)
    def digest(self,path,title=None,*extra,detail='**Rule:** failed payment captures are retried with exponential backoff (README.md:5).'):
        return self.cli('capture','--title',title or f'{path}: digest','--summary','What it is.','--detail',detail,
                        '--subject','project','--concern','architecture','--source',path,'--file',path,*extra)
    def note_of(self,made):return find_note(made['id'],'demo',self.root)[1]
    def hook(self,event,session='s1',**extra):
        return runtime.process('claude',event,{'cwd':str(self.project),'session_id':session,'prompt':'go','scratchpad_dir':str(self.scratch),**extra},self.root)

class CitedLines(Digests):
    """capture and update of a digest warn about a cited line that does not hold what the text says."""
    def warned(self,out):return [w for w in out.get('quality_warnings') or [] if w.startswith('cited lines')]
    def test_a_wrong_line_is_named_and_the_note_is_still_saved(self):
        code,made=self.digest('kb/src/ledger.py',detail='**Entry:** `reconcile_ledger` reads the balance (src/ledger.py:3). **End:** `reconcile_ledger` ends (ledger.py:400).')
        self.assertEqual((code,made['status']),(0,'created'));[warning]=self.warned(made)
        self.assertIn('ledger.py:400',warning);self.assertNotIn('ledger.py:3;',warning);self.assertNotIn('ledger.py:3,',warning)
        ref='demo:'+made['id'];rev=self.note_of(made)['revision']
        code,out=self.cli('update',ref,'--expected-revision',rev,'--section','Details','- **Entry:** `reconcile_ledger` (ledger.py:3)')
        self.assertEqual((code,self.warned(out)),(0,[]))
    def test_a_file_in_a_hidden_folder_is_not_read_and_source_names_count(self):
        from core import citations
        code,made=self.digest('kb/src/ledger.py',detail='`reconcile_ledger` ends (ledger.py:400).');note=dict(self.note_of(made),domain='demo')
        self.assertEqual([r['state'] for r in citations.note_check(note,self.root)],['wrong'])
        put(self.root/'document-folders.json',json.dumps({'version':3,'folders':[{'path':str((self.repo/'src').resolve()),'domain':'demo','visibility':'hidden'}]}))
        self.assertEqual([r['state'] for r in citations.note_check(note,self.root)],['unchecked'])
        read=citations.reader({'wiki:Retry-Policy.md':self.repo/'src'/'ledger.py'})
        for cite,state in (('wiki:Retry-Policy.md:900','wrong'),('Retry-Policy.md:900','wrong'),('other:Retry-Policy.md:900','unchecked')):
            with self.subTest(cite=cite):self.assertEqual([r['state'] for r in citations.check(f'- `reconcile_ledger` ({cite})',read)],[state])
    def test_both_ends_of_a_range_must_be_in_the_file(self):
        from core import citations
        for cite,state in (('a.py:1-2','ok'),('a.py:1-900','wrong'),('a.py:2-1','wrong')):
            with self.subTest(cite=cite):self.assertEqual([r['state'] for r in citations.check(f'- `LATE_FEE` ({cite})',lambda p:['LATE_FEE=1','x'])],[state])
    def test_a_right_citation_and_a_note_without_sources_do_not_warn(self):
        self.assertEqual(self.warned(self.digest('kb/README.md')[1]),[])
        code,made=self.cli('capture','--title','Ledger rule','--summary','A rule.','--detail','`reconcile_ledger` ends at kb/src/ledger.py:50.','--subject','project','--concern','architecture')
        self.assertEqual((code,self.warned(made)),(0,[]))

BIG='"""Invoices."""\n\nLATE_FEE=15\n\ndef late(invoice):\n    return invoice.days>30\n'+'# padding line\n'*500

class AskForDigests(Digests):
    """A Stop in a session that edits asks for a digest of the larger files the turn edited or read twice."""
    def setUp(self):
        super().setUp()
        for name in ('invoices.py','fees.py'):put(self.repo/'src'/name,BIG)
        put(self.repo/'tests'/'test_big.py',BIG);sources.sync(self.root,'demo')
        self.transcript=self.base/'transcript.jsonl'
    def turn(self,*edits,reads=(),session='s1'):
        use=lambda n,path:[{'type':'assistant','message':{'content':[{'type':'tool_use','id':f'r{n}','name':'Read','input':{'file_path':str(self.repo/path)}}]}},
                           {'type':'user','message':{'content':[{'type':'tool_result','tool_use_id':f'r{n}','content':'text'}]}}]
        rows=[{'type':'user','message':{'content':'go'}}]+[r for n,path in enumerate(reads) for r in use(n,path)]
        self.transcript.write_text('\n'.join(map(json.dumps,rows)),encoding='utf-8');extra={'session':session,'transcript_path':str(self.transcript)}
        self.hook('user-prompt',**extra)
        for path in edits:self.hook('pre-tool-use',tool_name='Edit',tool_input={'file_path':str(self.repo/path)},**extra)
        return self.hook('stop',**extra).get('continue_reason','')
    def test_an_edited_file_without_a_digest_is_asked_about_once_a_session(self):
        text=self.turn('src/invoices.py');self.assertIn('No digest holds the facts of kb/src/invoices.py.',text)
        self.assertIn("--source 'kb/src/invoices.py' --file 'kb/src/invoices.py'",text);self.assertLessEqual(len(text),runtime.STOP_TEXT_CAP)
        self.assertEqual(self.turn('src/invoices.py'),'');self.assertIn('kb/src/invoices.py',self.turn('src/invoices.py',session='s2'))
    def test_a_file_read_twice_counts_in_a_session_that_edits(self):
        self.assertEqual(self.turn(reads=['src/fees.py']*2),'')                      # nothing edited
        text=self.turn('src/util.py',reads=['src/fees.py','src/invoices.py','src/fees.py'])
        self.assertIn('kb/src/fees.py',text);self.assertNotIn('invoices',text)
    def test_small_files_tests_skipped_files_and_digested_files_are_not_asked_about(self):
        digests.record_skips(self.root,'demo',[{'path':'kb/src/fees.py','reason':'generated'}])
        self.assertEqual(digests.undigested(self.root,'demo',['kb/src/invoices.py','kb/src/fees.py','kb/src/util.py','kb/tests/test_big.py','kb/none.py'],floor=6000),['kb/src/invoices.py'])
        self.assertEqual(self.digest('kb/src/invoices.py',detail='`LATE_FEE` is 15 (invoices.py:3)')[0],0)
        self.assertEqual(digests.undigested(self.root,'demo',['kb/src/invoices.py']),[])
    def test_a_file_only_a_shell_command_edited_is_asked_about_unless_it_was_a_pull(self):
        found={'kb/src/invoices.py':self.repo/'src'/'invoices.py'}
        for session,pulled in (('s1',False),('s2',True)):
            with self.subTest(pulled=pulled),patch.object(runtime,'turn_changed',return_value=(found,pulled,set())):
                self.hook('user-prompt',session=session)
                self.hook('pre-tool-use',session=session,tool_name='Bash',tool_input={'command':"sed -i 's/15/16/' kb/src/invoices.py"})
                (self.assertNotIn if pulled else self.assertIn)('kb/src/invoices.py',self.hook('stop',session=session).get('continue_reason',''))
    def test_the_first_reminder_is_trimmed_to_the_cap_too(self):
        paths=[f"kb/{'deep/'*10}file{n}.py" for n in range(3)];used=[]
        text=runtime.stop_text([('undigested',paths)],'s1',used)
        self.assertLessEqual(len(text),runtime.STOP_TEXT_CAP);self.assertNotIn('Also:',text);self.assertLess(len(used[0][1]),3)
    def test_a_domain_without_a_source_index_is_not_asked(self):
        with patch('core.sources._readonly',return_value=None):self.assertEqual(self.turn('src/invoices.py'),'')

class Provenance(Digests):
    def test_capture_stores_the_path_relative_to_the_bound_folder_and_the_current_hash(self):
        code,made=self.digest('kb/README.md');self.assertEqual(code,0,made)
        self.assertEqual(self.note_of(made)['sources'],[{'path':'kb/README.md','sha256':sha(README)}])
        self.assertEqual(made['status'],'created')

    def test_an_absolute_path_and_a_cwd_relative_one_store_the_same_path(self):
        code,made=self.digest(str(self.repo/'README.md'));self.assertEqual(code,0,made)
        self.assertEqual(self.note_of(made)['sources'][0]['path'],'kb/README.md')

    def test_a_path_outside_the_bound_folders_and_registered_sources_is_refused(self):
        outside=self.base/'elsewhere.md';outside.write_text('x',encoding='utf-8')
        code,error=self.digest(str(outside));self.assertNotEqual(code,0);self.assertIn('outside the bound folders',json.dumps(error))
        code,error=self.digest('kb/missing.md');self.assertNotEqual(code,0);self.assertIn('no such file',json.dumps(error))

    def test_a_file_of_a_registered_source_outside_the_bound_folders_is_named_by_its_source(self):
        wiki=self.base/'wiki';wiki.mkdir();put(wiki/'Retry-Policy.md','# Retry\n\nBackoff.\n')
        from core.repository import canonical_json
        put(self.root/'sources.json',canonical_json({'version':1,'sources':[{'name':'wiki','domain':'demo','kind':'git-wiki','path':str(wiki),'include':[],'exclude':[]}],'implicit':{}}))
        code,made=self.digest(str(wiki/'Retry-Policy.md'));self.assertEqual(code,0,made)
        self.assertEqual(self.note_of(made)['sources'][0]['path'],'wiki:Retry-Policy.md')
        self.assertEqual(digests.changed(self.note_of(made)['sources'],'demo',self.root),[])
        put(wiki/'Retry-Policy.md','# Retry\n\nChanged.\n')
        self.assertEqual(digests.changed(self.note_of(made)['sources'],'demo',self.root),['wiki:Retry-Policy.md'])

    def test_update_source_rehashes_one_path_and_keeps_the_others(self):
        code,made=self.digest('kb/README.md');ref=f"demo:{made['id']}"
        self.assertEqual(self.cli('update',ref,'--source','kb/docs/guide.md')[0],0)
        paths=[s['path'] for s in self.note_of(made)['sources']];self.assertEqual(paths,['kb/README.md','kb/docs/guide.md'])
        put(self.repo/'README.md',README+'more\n')
        self.assertEqual(self.cli('update',ref,'--source','kb/README.md')[0],0)
        found={s['path']:s['sha256'] for s in self.note_of(made)['sources']}
        self.assertEqual(found['kb/README.md'],sha(README+'more\n'));self.assertEqual(len(found),2)

    def test_sources_validation(self):
        good={'path':'a.md','sha256':'0'*64}
        self.assertEqual(clean_sources([dict(good,path='a\\b.md')]),[{'path':'a/b.md','sha256':'0'*64}])
        for bad in ('x',[{'path':'a.md'}],[dict(good,sha256='xyz')],[dict(good,sha256='A'*64)],[dict(good,path='p'*301)],[dict(good,path='')],[dict(good,extra=1)],[dict(good,path=3)],[dict(good,path=str(i)) for i in range(21)],['a.md']):
            with self.subTest(bad=str(bad)[:40]),self.assertRaises(ValueError):clean_sources(bad)
        self.assertEqual(len(clean_sources([dict(good,path=str(i)) for i in range(20)])),20)
        made=self.note('Plain note','Nothing digested.');note=self.note_of(made)
        for bad in ('x',[{'path':'a.md','sha256':'zz'}]):
            with self.subTest(note=str(bad)),self.assertRaises(ValueError):validate({**note,'sources':bad},'demo',self.root)

    def test_a_payload_capture_may_carry_sources_and_a_flag_beside_it_is_refused(self):
        body=json.dumps({'title':'Payload digest','body':'A note.\n','tags':['subject/project','concern/architecture'],'sources':[{'path':'kb/README.md','sha256':sha(README)}]})
        with patch('sys.stdin',io.StringIO(body)):code,made=self.cli('capture')
        self.assertEqual(code,0,made);self.assertEqual(self.note_of(made)['sources'][0]['path'],'kb/README.md')
        with patch('sys.stdin',io.StringIO(body)):code,error=self.cli('capture','--source','kb/README.md')
        self.assertNotEqual(code,0);self.assertIn('--source',json.dumps(error))

class Staleness(Digests):
    def setUp(self):
        super().setUp()
        code,self.made=self.digest('kb/README.md');self.assertEqual(code,0,self.made)
        self.ref=f"demo:{self.made['id']}";self.short='demo:'+self.made['id'][:8]
    def sources(self):return self.note_of(self.made)['sources']

    def test_a_changed_or_missing_file_makes_the_digest_stale(self):
        self.assertEqual(digests.changed(self.sources(),'demo',self.root),[])
        put(self.repo/'README.md',README+'new\n')
        self.assertEqual(digests.changed(self.sources(),'demo',self.root),['kb/README.md'])
        self.assertEqual(digests.stale_text(['kb/README.md']),'STALE: kb/README.md changed since this digest')
        (self.repo/'README.md').unlink()
        self.assertEqual(digests.changed(self.sources(),'demo',self.root),['kb/README.md'])
        self.assertEqual(digests.stale_text(['a','b','c','d']),'STALE: a, b, c and 1 more changed since this digest')

    def test_a_note_in_a_domain_without_bound_folders_is_never_called_stale(self):
        self.assertEqual(digests.changed(self.sources(),'_global',self.root),[])

    def test_the_prompt_hit_says_stale_until_the_digest_is_updated(self):
        prompt='how does the exponential backoff retry for failed payment captures work'
        self.assertNotIn('STALE',runtime.context(str(self.project),prompt,self.root,'demo')[0])
        put(self.repo/'README.md',README+'new\n')
        text=runtime.context(str(self.project),prompt,self.root,'demo',shown=())[0]
        self.assertIn('STALE: kb/README.md changed since this digest — ',text);self.assertIn('README.md: digest',text)

    def test_session_start_lines_carry_the_prefix(self):
        from core.session_start import build_context
        put(self.repo/'README.md',README+'new\n')
        text=build_context(str(self.project),self.root)[0]
        self.assertIn('STALE: kb/README.md changed since this digest — kb/README.md: digest',text)
        self.assertEqual(self.cli('confirm',self.short)[0],0)
        self.assertNotIn('STALE',build_context(str(self.project),self.root)[0])

    def test_a_file_hint_carries_the_prefix(self):
        put(self.repo/'README.md',README+'new\n')
        self.hook('user-prompt')
        text=self.hook('pre-tool-use',tool_name='Edit',tool_input={'file_path':'kb/README.md'})['context']
        self.assertIn('Living Memory notes about kb/README.md',text);self.assertIn('STALE: kb/README.md changed since this digest — ',text)

    def test_ask_and_search_mark_the_hit_and_hide_the_source_list(self):
        question='exponential backoff retry failed payment captures'
        code,found=self.cli('ask',question);self.assertEqual(code,0,found)
        self.assertNotIn('stale',found['notes'][0]);self.assertNotIn('sources',found['notes'][0])
        put(self.repo/'README.md',README+'new\n')
        code,found=self.cli('ask',question);hit=found['notes'][0]
        self.assertEqual(hit['stale'],'STALE: kb/README.md changed since this digest');self.assertTrue(hit['snippet'].startswith('STALE: kb/README.md'))
        self.assertNotIn('sources',hit)
        code,found=self.cli('search','exponential backoff retry');self.assertEqual(found['results'][0]['stale'],hit['stale'])

    def test_review_lists_stale_digests_and_confirm_or_update_clears_them(self):
        code,found=self.cli('review');self.assertEqual((found['due'],found['stale_digests']),(0,0))
        put(self.repo/'README.md',README+'new\n')
        code,found=self.cli('review');self.assertEqual((found['due'],found['stale_digests']),(1,1))
        self.assertEqual(found['notes'][0]['ref'],self.ref);self.assertIn('kb/README.md changed',found['notes'][0]['stale'])
        self.assertEqual(self.cli('confirm',self.ref)[0],0)
        self.assertEqual(self.sources()[0]['sha256'],sha(README+'new\n'))
        self.assertEqual(self.cli('review')[1]['due'],0)
        put(self.repo/'README.md',README+'newer\n')
        self.assertEqual(self.cli('review')[1]['stale_digests'],1)
        self.assertEqual(self.cli('update',self.ref,'--set-detail','**Rule:** backoff doubles each time.')[0],0)
        self.assertEqual(self.sources()[0]['sha256'],sha(README+'newer\n'));self.assertEqual(self.cli('review')[1]['stale_digests'],0)

    def test_a_tag_only_update_does_not_pretend_the_file_was_checked(self):
        put(self.repo/'README.md',README+'new\n')
        self.assertEqual(self.cli('update',self.ref,'--context','x')[0],0)
        self.assertEqual(self.cli('review')[1]['stale_digests'],1)

    def test_editing_a_digested_file_asks_the_digest_at_stop(self):
        self.hook('user-prompt');hint=self.hook('pre-tool-use',tool_name='Edit',tool_input={'file_path':'kb/README.md'})
        self.assertIn('Living Memory notes about kb/README.md',hint['context'])
        reason=self.hook('stop')['continue_reason']
        self.assertIn('You edited kb/README.md',reason);self.assertIn(self.short,reason);self.assertIn('CMD confirm '+self.short,reason)

    def test_a_digest_with_only_a_source_and_no_files_entry_still_follows_its_file(self):
        code,other=self.cli('capture','--title','Guide digest','--summary','How to run it.','--detail','**Run:** make run (docs/guide.md:1).','--subject','project','--concern','architecture','--source','kb/docs/guide.md')
        self.assertEqual(code,0,other);self.assertNotIn('files',self.note_of(other))
        self.hook('user-prompt');text=self.hook('pre-tool-use',tool_name='Edit',tool_input={'file_path':'kb/docs/guide.md'})['context']
        self.assertIn('Guide digest',text)
        self.assertIn('Guide digest',self.hook('stop')['continue_reason'])

class BatchedFollowThrough(Digests):
    """Digests of the files edited in one turn are asked about in one Stop sentence."""
    FILES=['kb/src/ledger.py','kb/src/main.py','kb/src/util.py','kb/src/mod1.py','kb/src/mod2.py','kb/src/mod3.py']   # code, so no document reminder takes them
    def setUp(self):
        super().setUp()
        for name in ('mod1','mod2','mod3','plain'):put(self.repo/'src'/(name+'.py'),f'def {name}():\n    return 1\n')
    def made(self,count):
        shorts={}
        for path in self.FILES[:count]:
            code,made=self.digest(path);self.assertEqual(code,0,made);shorts[path]='demo:'+made['id'][:8]
        return shorts
    def edit(self,path):
        return self.hook('pre-tool-use',tool_name='Edit',tool_input={'file_path':path})
    def state(self):return json.loads(runtime._pointer(self.root,'s1').read_text(encoding='utf-8'))

    def test_three_edited_digests_give_one_sentence_naming_all_three(self):
        shorts=self.made(3);self.hook('user-prompt')
        for path in shorts:self.edit(path)
        self.assertEqual(len(self.state()['hinted_digests']),3)
        reason=self.hook('stop')['continue_reason']
        self.assertEqual(reason.count('You edited'),1);self.assertIn('whose digests may be outdated',reason)
        for path,short in shorts.items():self.assertIn(f'{short} ({path})',reason)
        self.assertIn('CMD confirm REF --session s1',reason);self.assertIn('CMD update REF --session s1 --section',reason)
        self.assertLessEqual(len(reason),runtime.STOP_TEXT_CAP)
        self.assertEqual(len(self.state()['followed']),3)

    def test_a_leading_digest_batch_is_trimmed_to_the_text_budget(self):
        session='0b5e2d6c-7a1f-4c3e-9d2b-8f6a1e4c7b90'
        pending=[('follow',{'ref':f'demo:{i}'*4,'short':f'demo:{i:08d}','title':'t','type':'knowledge','path':f'very/long/package/path/segment/number/{i}/module_with_a_long_name.py','digest':True}) for i in range(5)]
        used=[];text=runtime.stop_text(pending,session,used)
        self.assertLessEqual(len(text),runtime.STOP_TEXT_CAP);self.assertIn('whose digests may be outdated',text)
        self.assertTrue(0<len(used)<5);self.assertEqual(len(used),text.count('module_with_a_long_name.py'))

    def note_of_short(self,short):return find_note(short.split(':',1)[1],'demo',self.root)[1]

    def test_confirming_a_digest_from_the_reminder_clears_its_stale_flag(self):
        shorts=self.made(2);self.hook('user-prompt')
        for path in shorts:put(self.project/path,(self.project/path).read_text(encoding='utf-8')+'# edited\n');self.edit(path)
        self.assertEqual(self.cli('review')[1]['stale_digests'],2)
        self.assertIn('digests may be outdated',self.hook('stop')['continue_reason'])
        for short in shorts.values():self.assertEqual(self.cli('confirm',short,'--session','s1')[0],0)
        self.assertEqual(self.cli('review')[1]['stale_digests'],0)
        note=self.note_of_short(shorts[self.FILES[0]]);self.assertEqual(digests.stale_note(dict(note,domain='demo'),self.root),'')

    def test_six_edited_digests_name_five(self):
        shorts=self.made(6);self.hook('user-prompt')
        for path in shorts:self.edit(path)
        reason=self.hook('stop')['continue_reason']
        named=[s for s in shorts.values() if s+' (' in reason]
        self.assertEqual(named,list(shorts.values())[:runtime.STOP_FOLLOW]);self.assertLessEqual(len(reason),runtime.STOP_TEXT_CAP)
        self.assertEqual(len(self.state()['followed']),runtime.STOP_FOLLOW)

    def test_a_note_that_is_not_a_digest_joins_the_one_sentence_with_other_wording(self):
        shorts=self.made(3);plain=self.note('Util decision','tiny returns one.',files=['kb/src/plain.py'],type='decision')
        self.hook('user-prompt')
        for path in [*shorts,'kb/src/plain.py']:self.edit(path)
        reason=self.hook('stop')['continue_reason']
        self.assertEqual(reason.count('You edited'),1);self.assertIn('You edited files that notes cover: ',reason);self.assertNotIn('digests may be outdated',reason)
        self.assertIn(f"demo:{plain['id'][:8]} (kb/src/plain.py)",reason)
        for path,short in shorts.items():self.assertIn(f'{short} ({path})',reason)
        self.assertLessEqual(len(reason),runtime.STOP_TEXT_CAP);self.assertEqual(len(self.state()['followed']),4)

    def test_one_edited_note_keeps_its_own_sentence_and_a_bug_adds_one_resolve_clause(self):
        plain=self.note('Util gotcha','tiny returns one.',files=['kb/src/plain.py'],type='bug');self.hook('user-prompt');self.edit('kb/src/plain.py')
        reason=self.hook('stop')['continue_reason']
        self.assertIn(f"You edited kb/src/plain.py, which note demo:{plain['id'][:8]} Util gotcha covers",reason);self.assertEqual(reason.count('CMD resolve'),1)
        self.hook('user-prompt');two=[self.note('Mod one bug','m1 fails.',files=['kb/src/mod1.py'],type='bug'),self.note('Mod two bug','m2 fails.',files=['kb/src/mod2.py'],type='bug')]
        for path in ('kb/src/mod1.py','kb/src/mod2.py'):self.edit(path)
        reason=self.hook('stop')['continue_reason']
        self.assertEqual(reason.count('You edited'),1);self.assertEqual(reason.count('CMD resolve'),1);self.assertIn("'How it was fixed' '...' then CMD resolve REF",reason)
        for n in two:self.assertIn(f"demo:{n['id'][:8]}",reason)

    def test_a_file_past_the_hint_cap_is_still_followed(self):
        notes={p:self.note(f'{p} gotcha',f'{p} is odd.',files=[f'kb/src/{p}.py'],type='bug',allow_similar=True) for p in ('mod1','mod2','mod3','plain')}
        for p in notes:put(self.repo/'src'/(p+'.py'),f'def {p}():'+chr(10)+'    return 2'+chr(10))
        self.hook('user-prompt')
        paths=[f'kb/src/{p}.py' for p in notes]
        self.assertEqual(runtime.HINT_FILES_PER_CALL,3)
        # One call editing four files looks up three; the fourth is found by the batch at Stop.
        self.hook('pre-tool-use',tool_name='MultiEdit',tool_input={'edits':[{'file_path':p} for p in paths]})
        self.assertEqual(self.state().get('unlooked'),[paths[3]])
        reason=self.hook('stop')['continue_reason']
        for p in paths:self.assertIn(f"demo:{notes[p.split('/')[-1][:-3]]['id'][:8]} ({p})",reason)
        self.assertEqual(len(self.state()['followed']),4)

    def test_a_shell_change_git_cannot_report_is_not_asked_about(self):   # a real repo is covered by tests/scenarios/shell-follow.json
        shorts=self.made(1);self.hook('user-prompt')
        put(self.repo/'src'/'ledger.py',LEDGER+'# changed by a script\n')
        self.hook('pre-tool-use',tool_name='Bash',tool_input={'command':'make format'})
        self.assertNotIn('hinted_digests',self.state())
        self.assertNotIn(list(shorts.values())[0],self.hook('stop').get('continue_reason',''))
        self.assertEqual(self.cli('review')[1]['stale_digests'],1)   # stays STALE for a later ingest_run.py

class Idempotency(Digests):
    def test_the_same_file_content_is_digested_once_whatever_the_wording(self):
        code,first=self.digest('kb/README.md');self.assertEqual(first['status'],'created')
        code,again=self.digest('kb/README.md','kb/README.md: another wording');self.assertEqual((code,again['status'],again['id']),(0,'existing',first['id']))
        self.assertEqual(len(inventory('demo',self.root)),1)

    def test_a_changed_file_replaces_the_old_digest_instead_of_duplicating_it(self):
        code,first=self.digest('kb/README.md')
        put(self.repo/'README.md',README+'## New section\n\nTimeouts are 5 seconds.\n')
        code,second=self.digest('kb/README.md',None,detail='**Rule:** timeouts are 5 seconds (README.md:7).');self.assertEqual((code,second['status']),(0,'created'),second)
        self.assertEqual(second['superseded'],[f"demo:{first['id']}"])
        active=[n for n in inventory('demo',self.root) if n.get('status','active')=='active'];self.assertEqual([n['id'] for n in active],[second['id']])
        self.assertEqual(digests.changed(active[0]['sources'],'demo',self.root),[])

    def test_a_changed_file_whose_digest_still_reads_true_gets_its_hash_refreshed(self):
        code,first=self.digest('kb/README.md');put(self.repo/'README.md',README+'\nMore detail.\n')
        code,second=self.digest('kb/README.md');self.assertEqual((code,second['status']),(0,'created'),second)   # same title and body: not a duplicate of the stale note
        self.assertEqual(second['superseded'],[f"demo:{first['id']}"])
        active=[n for n in inventory('demo',self.root) if n.get('status','active')=='active'];self.assertEqual([n['id'] for n in active],[second['id']])
        self.assertEqual(digests.changed(active[0]['sources'],'demo',self.root),[]);self.assertEqual(self.cli('review')[1]['stale_digests'],0)

    def test_content_that_reverts_to_an_archived_digest_is_not_answered_with_the_archived_note(self):
        code,first=self.digest('kb/README.md');put(self.repo/'README.md',README+'v2\n')
        code,second=self.digest('kb/README.md',None,detail='**Rule:** the first retry waits 30 seconds (README.md:5).');self.assertEqual(second['superseded'],[f"demo:{first['id']}"])
        put(self.repo/'README.md',README);code,third=self.digest('kb/README.md');self.assertEqual((code,third['status']),(0,'created'),third)
        self.assertNotIn(third['id'],(first['id'],second['id']));active=[n for n in inventory('demo',self.root) if n.get('status','active')=='active']
        self.assertEqual([n['id'] for n in active],[third['id']]);self.assertEqual(active[0]['sources'],[{'path':'kb/README.md','sha256':sha(README)}])

    def test_digests_of_different_files_may_have_similar_titles_but_a_plain_note_may_not_copy_one(self):
        self.digest('kb/README.md','kb/README.md: billing service overview');code,other=self.digest('kb/docs/guide.md','kb/docs/guide.md: billing service overview')
        self.assertEqual((code,other['status']),(0,'created'),other)
        code,error=self.cli('capture','--title','kb/README.md: billing service overview!','--summary','A plain note.','--subject','project','--concern','architecture')
        self.assertNotEqual(code,0);self.assertIn('possible_duplicate',json.dumps(error))

    def test_a_digest_of_other_files_does_not_replace_a_note(self):
        code,first=self.digest('kb/README.md');code,other=self.digest('kb/docs/guide.md')
        self.assertEqual(other['status'],'created');self.assertNotIn('superseded',other);self.assertEqual(len(inventory('demo',self.root)),2)

class Scan(Digests):
    def setUp(self):
        super().setUp()
        put(self.repo/'src'/'server.py','def serve():\n    pass\n'+'# padding\n'*60)
        put(self.repo/'pom.xml','<project>\n'+'<!-- padding -->\n'*40+'</project>\n')
        for rel,text in {'tests/fixtures/kb_repo/docs/adr/0003-use-event-sourcing.md':ADR,'docs/adr/README.md':'# Decision records\n\nIndex of the records in this folder.\n'}.items():
            (self.repo/rel).parent.mkdir(parents=True,exist_ok=True);put(self.repo/rel,text)
        sources.sync(self.root,'demo')
    def scan(self,*argv):
        code,found=self.cli('ingest-scan',*argv);self.assertEqual(code,0,found);return found
    def test_the_worklist_is_ranked_adrs_readmes_docs_entry_points_then_modules(self):
        items=self.scan('--limit','100')['items'];paths=[i['path'] for i in items]
        self.assertEqual(paths[0],'kb/docs/adr/0003-use-event-sourcing.md')
        self.assertEqual(paths[1:4],['kb/README.md','kb/docs/adr/README.md','kb/docs/guide.md'])
        kinds=[i['kind'] for i in items];self.assertEqual(kinds[:4],['adr','readme','readme','doc'])
        entry=[i['path'] for i in items if i['kind'] in ('entry','build')];self.assertEqual(entry,['kb/pom.xml','kb/src/main.py','kb/src/server.py'])
        self.assertLess(paths.index('kb/src/server.py'),paths.index('kb/src/ledger.py'))   # entry points before modules
        self.assertLess(paths.index('kb/src/ledger.py'),paths.index('kb/src/util.py'))      # a referenced, larger module before a tiny one
        self.assertEqual(items[paths.index('kb/src/util.py')]['kind'],'other')
        self.assertEqual(items[paths.index('kb/tests/test_ledger.py')]['kind'],'test')
        for item in items:self.assertEqual(set(item)-{'digest','file'},{'path','source','kind','size','status','abs'});self.assertTrue(Path(item['abs']).is_file())
        self.assertTrue(all(i['status']=='new' for i in items))

    def test_a_fixture_adr_is_a_test_and_an_adr_folders_readme_is_a_readme(self):
        by={i['path']:i for i in self.scan('--limit','100')['items']};paths=list(by)
        self.assertEqual(by['kb/tests/fixtures/kb_repo/docs/adr/0003-use-event-sourcing.md']['kind'],'test')
        self.assertEqual(by['kb/docs/adr/README.md']['kind'],'readme');self.assertEqual([i['path'] for i in by.values() if i['kind']=='adr'],['kb/docs/adr/0003-use-event-sourcing.md'])
        self.assertLess(paths.index('kb/docs/adr/README.md'),paths.index('kb/docs/guide.md'))
        self.assertEqual(digests.classify('tests/fixtures/pom.xml'),(5,'test'));self.assertEqual(digests.classify('docs/adr/README.md'),(1,'readme'))

    def test_references_count_other_files_that_mention_the_module(self):
        found=self.scan('--limit','100');modules=[i for i in found['items'] if i['kind']=='module'];self.assertEqual(modules[0]['path'],'kb/src/ledger.py')

    def test_status_follows_the_digests(self):
        code,made=self.digest('kb/README.md');self.digest('kb/docs/guide.md')
        put(self.repo/'docs'/'guide.md','# Guide\n\nChanged.\n')
        found=self.scan('--limit','100');by={i['path']:i for i in found['items']}
        self.assertEqual((by['kb/README.md']['status'],by['kb/README.md']['digest']),('current',f"demo:{made['id']}"))
        self.assertEqual(by['kb/docs/guide.md']['status'],'stale');self.assertIn('digest',by['kb/docs/guide.md'])
        self.assertEqual(by['kb/src/main.py']['status'],'new');self.assertNotIn('digest',by['kb/src/main.py'])
        self.assertEqual((found['counts']['current'],found['counts']['stale']),(1,1));self.assertEqual(found['total'],sum(found['counts'].values()))
        changed=self.scan('--limit','100','--changed');self.assertEqual({i['status'] for i in changed['items']},{'new','stale'});self.assertNotIn('kb/README.md',[i['path'] for i in changed['items']])

    def test_a_superseded_digest_no_longer_counts(self):
        code,made=self.digest('kb/README.md');self.cli('supersede',f"demo:{made['id']}",'--by',self.digest('kb/docs/guide.md')[1]['id'])
        by={i['path']:i for i in self.scan('--limit','100')['items']};self.assertEqual(by['kb/README.md']['status'],'new')

    def test_limit_source_and_errors(self):
        self.assertEqual(len(self.scan('--limit','3')['items']),3)
        name=next(s['name'] for s in sources.resolve(self.root,'demo'));self.assertEqual(self.scan('--source',name)['total'],self.scan()['total'])
        code,error=self.cli('ingest-scan','--source','nope');self.assertNotEqual(code,0);self.assertIn('unknown source',json.dumps(error))

    def test_no_index_says_to_sync_and_subagents_may_scan(self):
        os.unlink(sources.db_path(self.root,'demo'))
        code,error=self.cli('ingest-scan');self.assertNotEqual(code,0);self.assertIn('source-sync',json.dumps(error))
        sources.sync(self.root,'demo')
        code,found=self.cli('--actor','subagent','ingest-scan','--limit','2');self.assertEqual(code,0);self.assertIn('ingest-scan',runtime.ALLOWED_SUBCOMMANDS)
        self.assertNotEqual(self.cli('--actor','subagent','capture','--title','x','--summary','y')[0],0)

class HashCache(Digests):
    """C1: stat-cached hashing, absolute paths, and the digest/note wording."""
    def setUp(self):
        super().setUp();digests._HASHES.clear();digests._DIRTY.clear()
    def old(self,path,age=3600):
        stamp=os.stat(path).st_mtime-age;os.utime(path,(stamp,stamp))
    def cache_file(self):return self.root/'.cache'/'file-hashes.json'

    def test_a_settled_file_is_cached_and_flushed_once(self):
        path=self.repo/'README.md';self.old(path)
        self.assertEqual(digests.cached_sha256(path,self.root),sha(README));self.assertFalse(self.cache_file().exists())
        digests.flush_hashes(self.root);found=json.loads(self.cache_file().read_text(encoding='utf-8'))
        self.assertEqual(found[str(path)][2],sha(README));self.assertEqual(found[str(path)][0],len(README))
        before=self.cache_file().stat().st_mtime_ns;digests.cached_sha256(path,self.root);digests.flush_hashes(self.root)
        self.assertEqual(self.cache_file().stat().st_mtime_ns,before)   # a hit adds nothing to write

    def test_a_cache_hit_does_not_read_the_file(self):
        path=self.repo/'README.md';self.old(path);digests.cached_sha256(path,self.root)
        with patch.object(digests,'file_sha256',side_effect=AssertionError('read')):self.assertEqual(digests.cached_sha256(path,self.root),sha(README))

    def test_a_file_modified_in_the_last_two_seconds_is_never_cached(self):
        path=self.repo/'README.md'
        self.assertEqual(digests.cached_sha256(path,self.root),sha(README));digests.flush_hashes(self.root)
        self.assertFalse(self.cache_file().exists())
        put(path,README.replace('30','31'));self.assertEqual(digests.cached_sha256(path,self.root),sha(README.replace('30','31')))

    def test_a_changed_size_or_mtime_is_hashed_again(self):
        path=self.repo/'README.md';self.old(path);digests.cached_sha256(path,self.root)
        same_size=README.replace('30','31');put(path,same_size);self.old(path,1800)   # same length, a different mtime
        self.assertEqual(digests.cached_sha256(path,self.root),sha(same_size))

    def test_the_cache_keeps_at_most_2000_entries_and_survives_a_bad_file(self):
        path=self.repo/'README.md';self.old(path);cache=digests._hash_cache(self.root)
        for i in range(digests.HASH_CACHE_MAX+5):cache[f'/x/{i}']=[1,1,'0'*64]
        digests.cached_sha256(path,self.root);self.assertEqual(len(cache),digests.HASH_CACHE_MAX);self.assertIn(str(path),cache);self.assertNotIn('/x/0',cache)
        digests.flush_hashes(self.root);digests._HASHES.clear();self.cache_file().write_text('not json',encoding='utf-8')
        self.assertEqual(digests.cached_sha256(path,self.root),sha(README))

    def test_changed_uses_the_cache_and_still_notices_an_edit(self):
        self.digest('kb/README.md');sources=[{'path':'kb/README.md','sha256':sha(README)}]
        self.old(self.repo/'README.md');self.assertEqual(digests.changed(sources,'demo',self.root),[]);self.assertTrue(self.cache_file().exists())
        edited=README.replace('30','31');put(self.repo/'README.md',edited);self.old(self.repo/'README.md',1800)
        self.assertEqual(digests.changed(sources,'demo',self.root),['kb/README.md'])

    def test_an_absolute_path_is_found_and_a_missing_one_is_unknown_not_stale(self):
        outside=self.base/'elsewhere.md';put(outside,'x'+chr(10))
        self.assertEqual(digests.locate(self.root,'demo',str(outside)),(outside,True))
        gone=str(self.base/'gone.md');self.assertEqual(digests.locate(self.root,'demo',gone),(None,False))
        self.assertEqual(digests.changed([{'path':gone,'sha256':'0'*64},{'path':str(outside),'sha256':sha('x'+chr(10))}],'demo',self.root),[])
        self.assertEqual(digests.changed([{'path':str(outside),'sha256':'0'*64}],'demo',self.root),[str(outside)])

    def test_stale_text_names_a_digest_or_a_note(self):
        self.assertEqual(digests.stale_text(['a.md'],'note'),'STALE: a.md changed since this note')
        self.assertEqual(digests.stale_text(['a.md']),'STALE: a.md changed since this digest')
        item=[{'path':'kb/README.md','sha256':'0'*64}]
        self.assertEqual(digests.stale_note({'domain':'demo','file_hashes':item},self.root),'STALE: kb/README.md changed since this note')
        self.assertEqual(digests.stale_note({'domain':'demo','sources':item},self.root),'STALE: kb/README.md changed since this digest')
        self.assertEqual(digests.stale_note({'domain':'demo','sources':[{'path':'kb/README.md','sha256':sha(README)}],'file_hashes':[]},self.root),'')

    def test_mark_reads_file_hashes_and_drops_both_lists(self):
        hits=[{'domain':'demo','file_hashes':[{'path':'kb/README.md','sha256':'0'*64}]},{'domain':'demo','sources':[{'path':'kb/README.md','sha256':sha(README)}],'file_hashes':[]},{'domain':'demo'}]
        digests.mark(hits,self.root)
        self.assertEqual(hits[0],{'domain':'demo','stale':'STALE: kb/README.md changed since this note'});self.assertEqual(hits[1:],[{'domain':'demo'},{'domain':'demo'}])

if __name__=='__main__':unittest.main()
