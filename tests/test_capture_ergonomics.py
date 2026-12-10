import contextlib,io,json,unittest
from pathlib import Path
from test_core import StoreFixture
from core import runtime
from revision_fill import main
from core.notes import find_note
from core.repository import find_secret,find_secrets,redact
from cli_case import Cli
from core import note_format
from core.repository import inventory
from core.capture import status as receipt
from cli_case import JsonCli

TOKEN='ghp_'+'a1B2'*9

TAGS = ['subject/project', 'concern/architecture']


class CaptureErgonomics(StoreFixture):
    def setUp(self):
        super().setUp()
        (self.root/'tag_taxonomy.json').write_text(json.dumps({'tags':['subject/project','subject/user','concern/architecture','concern/decision',
                                                                        'concern/preference','concern/knowledge']}))
        self.elsewhere=self.base/'elsewhere';self.elsewhere.mkdir()
    def cli(self,*argv):
        out,err=io.StringIO(),io.StringIO()
        with contextlib.redirect_stdout(out),contextlib.redirect_stderr(err):code=main(['--root',str(self.root),*argv])
        return code,json.loads(out.getvalue() or err.getvalue())
    def start(self,session='s1'):
        payload={'cwd':str(self.base/'project'),'session_id':session,'prompt':'hello'}
        runtime.process('claude','session-start',payload,self.root);runtime.process('claude','user-prompt',payload,self.root)
    def tags(self,result):return find_note(result['id'],'demo',self.root)[1]['tags']

    def test_related_lists_same_group_notes_the_new_one_may_replace(self):
        old=self.note('Index storage engine','We keep the search index in SQLite FTS5 files, one per domain.',type='decision')
        policy=self.note('Per-domain SQLite rule','Each domain keeps its search index in a SQLite FTS5 file beside its notes.',type='policy')
        self.note('Index search tuning','Query weights for the SQLite FTS5 search index were tuned on a fixture.',type='knowledge')
        self.note('Index digest of kb','The SQLite FTS5 search index lives in one file per domain.',type='knowledge',sources=[{'path':'kb/README.md','sha256':'a'*64}])
        new=self.note('Search index moves to one shared file','The search index moves from per-domain SQLite FTS5 files to one shared SQLite FTS5 file.',type='decision')
        self.assertEqual({r['ref'] for r in new['related']},{f"demo:{old['id']}",f"demo:{policy['id']}"})   # decision and policy are one group
        self.assertEqual({r['type'] for r in new['related']},{'decision','policy'})
        self.assertIn(f"supersede REF --expected-revision ITS_REV --by demo:{new['id']}@{new['revisions']['demo:'+new['id']]}",new['related_hint']);self.assertNotIn(f"demo:{new['id']}",[r['ref'] for r in new['related']])
        self.assertNotIn('related',self.note('Unrelated billing rounding','Invoices round half up to cents.',type='decision'))
    def test_a_negated_decision_lists_the_decision_it_contradicts(self):
        # Polarity is invisible to retrieval: the contradicting note must still be offered for supersede at capture.
        old=self.note('Use asynchronous processing for payments','Card payments are processed asynchronously by a background worker.',type='decision')
        with self.assertRaisesRegex(ValueError,rf"possible_duplicate.*demo:{old['id']}.*--supersedes"):   # a lookalike title is refused
            self.note('Do not use asynchronous processing for payments','Card payments are not processed asynchronously.',type='decision')
        new=self.note('Payments are processed synchronously again','Card payments are no longer processed asynchronously by a background worker; checkout waits for the payment.',type='decision')
        self.assertIn(f"demo:{old['id']}",[r['ref'] for r in new.get('related',[])])
    def test_related_hits_carry_the_signals_a_reminder_would_weigh(self):
        from core.notes import _related_hits,related_domains
        old=self.note('Index storage engine','We keep the search index in SQLite FTS5 files, one per domain.',type='decision')
        new=self.note('Search index moves to one shared file','The search index moves from per-domain SQLite FTS5 files to one shared SQLite FTS5 file.',type='decision')
        note=find_note(new['id'],'demo',self.root)[1]
        hits=_related_hits(note,'demo',self.root,set())
        self.assertEqual([h['id'] for h in hits],[old['id']])
        hit=hits[0]
        for key in ('domain','rank','gate','coverage','similarity','pair_score','strong','owed_bar'):self.assertIn(key,hit)
        self.assertEqual((hit['domain'],hit['rank']),('demo',1));self.assertIsNone(hit['similarity'])   # no semantic model in the test store
        self.assertFalse(hit['owed_bar'] and hit['pair_score']<0.5)   # coverage alone never owes
        self.assertEqual(_related_hits(note,'demo',self.root,{old['id']}),[])
        self.assertEqual(related_domains('demo',self.root)[0],'demo');self.assertEqual(len(set(related_domains('demo',self.root))),len(related_domains('demo',self.root)))
    def test_extra_values_after_one_detail_flag_are_refused_not_read_as_title_or_domain(self):
        base=('--domain','demo','capture','--title','Cache policy','--summary','The cache is rebuilt nightly.','--detail','**A:** one')
        for extra in (['**B:** two'],['**B:** two','**C:** three'],['**B:** two','**C:** three','**D:** four']):
            code,result=self.cli(*base,*extra)
            self.assertEqual(code,2,result);self.assertIn("--detail 'A' --detail 'B'",result['error']['message'])
        code,result=self.cli(*base,'--detail','**B:** two');self.assertEqual(code,0,result)
        self.assertEqual(find_note(result['id'],'demo',self.root)[1]['title'],'Cache policy')
        code,result=self.cli('--domain','demo','capture','Positional title','Positional body.');self.assertEqual(code,0,result)   # the positional form still works
    def test_session_supplies_the_domain(self):
        self.start()
        code,result=self.cli('--cwd',str(self.elsewhere),'capture','--session','s1','--type','decision','--title','Use SQLite','--summary','We chose SQLite.')
        self.assertEqual(code,0,result);self.assertEqual(find_note(result['id'],'demo',self.root)[1]['domain'],'demo')
    def test_unbound_without_session_still_fails(self):
        code,result=self.cli('--cwd',str(self.elsewhere),'capture','--type','decision','--title','Use SQLite','--summary','We chose SQLite.')
        self.assertEqual(code,2);self.assertIn('unbound',result['error']['message'])
    def test_inferred_tags_by_type(self):
        cases={'decision':['concern/decision','subject/project'],'preference':['concern/preference','subject/user'],'knowledge':['concern/knowledge','subject/project']}
        for kind,expected in cases.items():
            with self.subTest(kind=kind):
                code,result=self.cli('--domain','demo','capture','--type',kind,'--title',f'Distinct {kind} subject','--summary','A fact.')
                self.assertEqual(code,0,result);self.assertEqual(sorted(result['inferred_tags']),expected);self.assertEqual(self.tags(result),expected)
    def test_explicit_tags_are_not_overridden(self):
        code,result=self.cli('--domain','demo','capture','--type','decision','--subject','user','--concern','architecture','--title','Layered cache','--summary','A fact.')
        self.assertEqual(code,0,result);self.assertNotIn('inferred_tags',result);self.assertEqual(self.tags(result),['concern/architecture','subject/user'])
    def test_a_default_outside_the_taxonomy_falls_back_to_knowledge(self):
        # bug's default concern/bug is not in this taxonomy (neither concern/TYPE); concern/knowledge is.
        code,result=self.cli('--domain','demo','capture','--type','bug','--title','Some bug','--summary','A fact.')
        self.assertEqual(code,0,result);self.assertIn('concern/knowledge',result['inferred_tags'])
        code,result=self.cli('--domain','demo','capture','--type','bug','--concern','architecture','--title','Another bug','--summary','A fact.')
        self.assertEqual(code,0,result);self.assertIn('concern/architecture',self.tags(result))   # --concern still wins
    def test_a_non_text_type_is_left_to_type_validation(self):
        from core.cli import _infer_tags
        item={'type':1,'title':'x'}
        _infer_tags(item,self.root)   # must not raise before check_type reports the bad type
        self.assertNotIn('concern/1',item['tags'])
    def test_no_registered_concern_at_all_still_errors(self):
        path=self.root/'tag_taxonomy.json';data=json.loads(path.read_text(encoding='utf-8'))
        tags=data['tags'] if isinstance(data,dict) else data
        kept=[t for t in tags if not str(t).startswith('concern/')]
        path.write_text(json.dumps({**data,'tags':kept} if isinstance(data,dict) else kept),encoding='utf-8')
        code,result=self.cli('--domain','demo','capture','--type','bug','--title','Some bug','--summary','A fact.')
        self.assertEqual(code,2);self.assertIn('concern/',result['error']['message'])
    def test_facet_flags_accept_both_forms(self):
        code,result=self.cli('--domain','demo','capture','--subject','subject/project','--concern','architecture','--title','Cache tiers','--summary','A fact.')
        self.assertEqual(code,0,result);self.assertEqual(self.tags(result),['concern/architecture','subject/project'])
        code,result=self.cli('--domain','demo','update','demo:'+result['id'],'--subject','subject/user','--concern','concern/decision')
        self.assertEqual(code,0,result);self.assertEqual(self.tags(result),['concern/decision','subject/user'])

    def test_secret_rejected_by_default(self):
        code,result=self.cli('--domain','demo','capture','--title','Token location','--summary',f'The CI token is {TOKEN}.')
        self.assertEqual(code,2);self.assertIn('--redact',result['error']['message'])
    def test_redact_on_capture(self):
        code,result=self.cli('--domain','demo','capture','--redact','--title','Token location','--summary',f'The CI token is {TOKEN}.','--detail','**Config:** DB_PASSWORD=hunter2hunter2')
        self.assertEqual(code,0,result)
        self.assertEqual(result['redacted'],[{'kind':'GitHub token','field':'body'},{'kind':'credential assignment','field':'body'}])
        body=find_note(result['id'],'demo',self.root)[1]['body']
        self.assertNotIn(TOKEN,body);self.assertNotIn('hunter2',body)
        self.assertIn("<redacted type='GitHub token'/>",body);self.assertIn("DB_PASSWORD=<redacted type='credential assignment'/>",body)
        self.assertNotIn(TOKEN,Path(find_note(result['id'],'demo',self.root)[0]).read_text(encoding='utf-8'))
    def test_redact_on_update(self):
        n=self.note()
        code,result=self.cli('--domain','demo','update','demo:'+n['id'],'--redact','--summary',f'Rotated; old value {TOKEN}.')
        self.assertEqual(code,0,result);self.assertEqual(result['redacted'],[{'kind':'GitHub token','field':'body'}])
        self.assertNotIn(TOKEN,find_note(n['id'],'demo',self.root)[1]['body'])
    def test_redacted_text_passes_the_secret_check(self):
        text,kinds=redact(f'a {TOKEN} b api_key=sk-'+'x1'*15+' c')
        self.assertEqual(len(kinds),2);self.assertIsNone(find_secret(text));self.assertEqual(find_secrets(text),[])
    def test_private_key_block_is_redacted_whole(self):
        key='-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEAsecretmaterial\nQkVZTUFURVJJQUw=\n-----END RSA PRIVATE KEY-----'
        text,kinds=redact(f'before\n{key}\nafter')
        self.assertEqual(kinds,['private key']);self.assertEqual(text,"before\n<redacted type='private key'/>\nafter")
        unterminated,_=redact('x -----BEGIN PRIVATE KEY-----\nMIIEsecret')
        self.assertEqual(unterminated,"x <redacted type='private key'/>")
        code,result=self.cli('--domain','demo','capture','--redact','--title','Key note','--summary','A key.','--detail',key.replace('\n',' '))
        self.assertEqual(code,0,result);self.assertNotIn('secretmaterial',find_note(result['id'],'demo',self.root)[1]['body'])
    def test_overlapping_matches_are_redacted_once(self):
        jwt='eyJ'+'a'*12+'.eyJ'+'b'*12+'.'+'c'*12
        text,kinds=redact(f'Authorization: Bearer {jwt}')
        self.assertEqual(kinds,['bearer token']);self.assertNotIn('eyJ',text)


class SectionUpdates(Cli):
    """Adding to a section must not replace it, and a replacement must be visible."""

    def plan(self):
        return self.ok('capture', '--type', 'plan', '--concern', 'architecture', '--title', 'Ship the importer', '--summary', 'Importer rollout.',
                       '--detail', '**Cause:** legacy rows', '--detail', '**Owner:** data team',
                       '--action', 'Write the importer', '--done', 'Agree the schema')['id']

    def test_add_flags_keep_what_the_section_already_holds(self):
        note = self.plan()
        self.ok('update', note, '--add-action', 'Run it on staging', '--add-detail', '**Risk:** long locks', '--add-link', 'https://example.com/runbook')
        items = note_format.action_items(self.body(note))
        self.assertEqual(items, [(False, 'Write the importer'), (True, 'Agree the schema'), (False, 'Run it on staging')])
        details = note_format.sections(self.body(note))['details']
        for kept in ('**Cause:** legacy rows', '**Owner:** data team', '**Risk:** long locks'):
            self.assertIn(kept, details)
        self.assertIn('https://example.com/runbook', note_format.sections(self.body(note))['links'])

    def test_add_action_detail_lines_go_under_the_checkbox(self):
        note = self.plan()
        self.ok('update', note, '--add-action', '[P2] IMP-3 Rows over 1 MB are skipped', 'Seen in the staging run', '- Check: import a 2 MB row',
                '--add-action', 'Tell support')
        self.assertIn('- [ ] [P2] IMP-3 Rows over 1 MB are skipped\n  - Seen in the staging run\n  - Check: import a 2 MB row\n- [ ] Tell support',
                      note_format.sections(self.body(note))['actions'])
        self.assertNotIn('details', {k for k, v in note_format.sections(self.body(note)).items() if 'IMP-3' in v and k != 'actions'})
        self.assertEqual(note_format.action_items(self.body(note))[-2:], [(False, '[P2] IMP-3 Rows over 1 MB are skipped'), (False, 'Tell support')])

    def test_set_detail_replaces_only_the_bullet_with_that_label(self):
        note = self.plan()
        self.ok('update', note, '--set-detail', '**Cause:** nulls in the legacy rows', '--set-detail', '**Deadline:** end of month')
        details = note_format.sections(self.body(note))['details'].split('\n')
        self.assertEqual(details, ['- **Cause:** nulls in the legacy rows', '- **Owner:** data team', '- **Deadline:** end of month'])

    def test_replacing_action_items_is_refused_unless_asked_for(self):
        note = self.plan()
        before = self.body(note)
        code, _, err = self.run_cli('update', note, '--action', 'A different step')
        self.assertEqual(code, 2)
        self.assertTrue(err['error']['message'].startswith('replace_actions'), err)
        self.assertIn('Write the importer', err['error']['message'])
        self.assertEqual(self.body(note), before)
        # Restating every item (here: ticking one) drops nothing, so it needs no extra flag.
        self.ok('update', note, '--done', 'Write the importer', '--done', 'Agree the schema')
        result = self.ok('update', note, '--action', 'A different step', '--replace-actions')
        self.assertEqual(result['replaced'], {'actions': {'before': 2, 'after': 1}})

    def test_a_replaced_section_is_reported(self):
        note = self.plan()
        result = self.ok('update', note, '--detail', '**Cause:** rewritten')
        self.assertEqual(result['replaced'], {'details': {'before': 2, 'after': 1}})
        result = self.ok('update', note, '--body', 'Only a summary now.')
        self.assertEqual(result['replaced'], {'details': {'before': 1, 'after': 0}, 'actions': {'before': 2, 'after': 0}})
        self.assertNotIn('replaced', self.ok('update', note, '--add-detail', '**Risk:** none'))

    def test_replace_and_add_for_one_section_are_refused_together(self):
        note = self.plan()
        code, _, err = self.run_cli('update', note, '--detail', 'x', '--add-detail', 'y')
        self.assertEqual(code, 2)
        self.assertIn('--add-detail', err['error']['message'])


class FlagsBesideAPayload(Cli):
    """Flags beside a JSON payload are honoured or refused, never dropped."""

    def payload(self, **fields):
        path = self.base / 'note.json'
        path.write_text(json.dumps({'title': 'Queue choice', 'body': 'We use the durable queue.', 'tags': TAGS, **fields}), encoding='utf-8')
        return str(path)

    def test_session_beside_a_payload_gives_the_capture_its_receipt_and_origin(self):
        self.prompt('pay')
        created = self.ok('capture', '--session', 'pay', '--payload-file', self.payload())
        self.assertEqual(receipt('pay', 't-1', self.root)['outcome'], 'saved')
        self.assertTrue(find_note(created['id'], 'demo', self.root)[1]['origin'].startswith('claude:'))

    def test_session_beside_a_payload_applies_the_private_text_check(self):
        secret = 'the launch codename is periwinkle falcon seventeen and nobody outside may hear it'
        self.prompt('priv', f'Context only: <private>{secret}</private>')
        code, _, err = self.run_cli('capture', '--session', 'priv', '--payload-file', self.payload(body=secret.capitalize() + '.'))
        self.assertNotEqual(code, 0)
        self.assertIn('private', err['error']['message'])
        self.assertEqual(inventory('demo', self.root), [])

    def test_other_flags_beside_a_payload_are_refused_by_name(self):
        code, _, err = self.run_cli('capture', '--type', 'decision', '--allow-similar', '--payload-file', self.payload())
        self.assertEqual(code, 2)
        self.assertIn('--type', err['error']['message'])
        self.assertIn('--allow-similar', err['error']['message'])
        self.assertEqual(inventory('demo', self.root), [])


class DefaultConcern(Cli):
    """Plan/context/status/risk/research default their concern; a missing concern names the flag and options."""

    def test_plan_without_concern_infers_workflow(self):
        (self.root / 'tag_taxonomy.json').write_text(json.dumps({'tags': TAGS + ['concern/workflow']}))
        out = self.ok('capture', '--type', 'plan', '--title', 'Ship the batch', '--summary', 'Order of the fixes.')
        self.assertIn('concern/workflow', out['inferred_tags'])

    def test_missing_concern_error_names_flag_and_registered_tags(self):
        code, out, err = self.run_cli('capture', '--type', 'plan', '--title', 'Ship the batch', '--summary', 'Order of the fixes.')
        self.assertEqual(code, 2)
        message = err['error']['message']
        self.assertIn('Capture requires a registered concern/ tag', message)
        self.assertIn('--concern', message)
        self.assertIn('concern/architecture', message)


class TagFlagsAndBodyFile(JsonCli):
    def test_repeated_filters_update_tags_and_body_file_aliases(self):
        body_file = self.base / 'body.md'
        body_file.write_text('Summary line for body file test.\n', encoding='utf-8')
        cap = self.ok('capture', '--title', 'Body file capture', '--body-file', str(body_file),
                      '--tag', 'subject/project', '--tag', 'concern/architecture')
        ref = f"demo:{cap['id']}"
        rev = self.ok('read', ref)['revision']

        # --add-tag preserves existing tags; --remove-tag removes only the named tag
        self.ok('update', ref, '--expected-revision', rev, '--add-tag', 'concern/decision')
        got = self.ok('read', ref)
        self.assertIn('subject/project', got['tags'])
        self.assertIn('concern/architecture', got['tags'])
        self.assertIn('concern/decision', got['tags'])

        self.ok('update', ref, '--expected-revision', got['revision'], '--remove-tag', 'concern/decision')
        got2 = self.ok('read', ref)
        self.assertNotIn('concern/decision', got2['tags'])
        self.assertIn('concern/architecture', got2['tags'])

        # --content-file works on update
        body_file.write_text('Updated via content-file alias.\n', encoding='utf-8')
        self.ok('update', ref, '--expected-revision', got2['revision'], '--content-file', str(body_file))
        self.assertIn('Updated via content-file alias.', self.ok('read', ref)['body'])

        # Repeated --filter tag=a --filter tag=b requires BOTH tags
        both = self.ok('search', 'content-file', '--filter', 'tag=subject/project', '--filter', 'tag=concern/architecture')
        self.assertEqual([r['id'] for r in both['results']], [cap['id']])
        miss = self.ok('search', 'content-file', '--filter', 'tag=subject/project', '--filter', 'tag=concern/decision')
        self.assertEqual(miss['results'], [])


if __name__=='__main__':unittest.main()


class ReceiptConcurrency(StoreFixture):
    def test_parallel_writes_in_one_turn_all_land_in_the_receipt(self):
        # Two memory writes of one turn often run as parallel tool calls; each merges its ref into the turn's receipt.
        # Reading is slowed so every writer reads before any writes: without the turn lock only the last one survived.
        import threading,time,unittest.mock
        from core import capture
        refs=['demo:'+self.note(f'Parallel note {i}',f'Fact number {i} about parallel receipts.')['id'] for i in range(4)]
        real=capture.status
        def slow(*args,**kwargs):
            row=real(*args,**kwargs);time.sleep(.2);return row
        with unittest.mock.patch.object(capture,'status',slow):
            threads=[threading.Thread(target=capture.finalize,args=('s1','t1',[ref],self.root)) for ref in refs]
            for t in threads:t.start()
            for t in threads:t.join()
        self.assertEqual(sorted(receipt('s1','t1',self.root)['notes']),sorted(refs))
