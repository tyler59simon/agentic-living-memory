"""core/aliases.py: learned aliases, from a search followed by a read to a word the index and the relevance gate treat like a title word."""
import contextlib,io,json,os,unittest
from datetime import datetime,timedelta,timezone
from unittest.mock import patch

from test_core import StoreFixture
from core import aliases,governance,settings
from core.cli import main
from core.search import relevance_gate,search_domains

FLAKY=aliases.phrase('flaky downloads')


class Base(StoreFixture):
    def setUp(self):
        super().setUp()
        self.proxy=self.note('Raise the upload proxy timeout','Large files were dropped at 60 seconds. Set proxy_read_timeout to 300 seconds.')
        self.ref=f"demo:{self.proxy['id']}"
        self.other=self.note('Cache eviction policy','The cache uses LRU eviction with a 500 entry cap.')

    def on(self):settings.set_(self.root,'learned_aliases','true')

    def cli(self,*argv,session='s1',actor=None):
        out,err=io.StringIO(),io.StringIO()
        env={'CLAUDE_CODE_SESSION_ID':session}
        extra=['--actor',actor] if actor else []
        with patch.dict(os.environ,env),contextlib.redirect_stdout(out),contextlib.redirect_stderr(err):
            code=main(['--root',str(self.root),'--domain','demo',*argv[:1],*extra,*argv[1:]])
        return code,json.loads(out.getvalue() or err.getvalue())

    def teach(self,query='dropped uploads',session='s1'):
        """The agent searches, then opens the note the search returned."""
        _,found=self.cli('search',query,session=session)
        self.assertIn(self.proxy['id'],[h['id'] for h in found['results']],found)
        self.cli('read',self.ref,session=session)

    def hook(self,prompt):
        """The prompt hook's lookup: the read-only index and the relevance gate."""
        return {h['id']:h['gate'] for h in search_domains(prompt,['demo'],5,self.root,keep=relevance_gate(prompt,self.root),ensure_fresh=False)}

    def journal(self):return list((self.root/'.turns').glob('searches-*.jsonl'))


class Learning(Base):
    def test_off_by_default_nothing_is_journaled_or_learned(self):
        self.teach();self.teach(session='s2')
        self.assertEqual(self.journal(),[])
        self.assertFalse((self.root/'domains/demo/aliases.json').exists())

    def test_two_sessions_teach_an_alias_and_one_is_only_a_candidate(self):
        self.on()
        self.teach()
        self.assertEqual(aliases.active(self.root,'demo'),{})
        self.teach(session='s2')
        self.assertEqual(aliases.active(self.root,'demo'),{self.proxy['id']:[aliases.phrase('dropped uploads')]})
        _,listed=self.cli('aliases','list')
        self.assertEqual([(a['ref'],a['alias'],a['active']) for a in listed['aliases']],[(self.ref,aliases.phrase('dropped uploads'),True)])

    def test_the_same_session_twice_is_not_enough(self):
        self.on();self.teach();self.teach()
        self.assertEqual(aliases.active(self.root,'demo'),{})

    def test_a_title_that_already_holds_every_word_teaches_nothing(self):
        self.on();self.teach('upload proxy');self.teach('upload proxy',session='s2')
        self.assertEqual(aliases.active(self.root,'demo'),{})

    def test_a_read_after_the_window_teaches_nothing(self):
        self.on()
        later=datetime.now(timezone.utc)+timedelta(seconds=aliases.WINDOW+60)
        for session in ('s1','s2'):
            self.cli('search','dropped uploads',session=session)
            with patch('core.aliases._now',return_value=later):self.cli('read',self.ref,session=session)
        self.assertEqual(aliases.active(self.root,'demo'),{})

    def test_a_read_of_a_note_the_search_did_not_return_teaches_nothing(self):
        self.on()
        for session in ('s1','s2'):
            self.cli('search','dropped uploads',session=session)
            self.cli('read',f"demo:{self.other['id']}",session=session)
        self.assertEqual(aliases.active(self.root,'demo'),{})

    def test_a_long_query_is_a_sentence_and_is_not_journaled(self):
        self.on();self.cli('search','why were large uploads dropped by the proxy at sixty seconds')
        self.assertEqual(self.journal(),[])

    def test_a_viewer_search_is_not_journaled(self):
        self.on();self.cli('search','dropped uploads',actor='viewer')
        self.assertEqual(self.journal(),[])

    def test_a_query_with_private_text_or_a_credential_is_never_journaled(self):
        self.on()
        self.cli('search','<private>dropped</private> uploads')
        self.cli('search','dropped uploads AKIAABCDEFGHIJKLMNOP')
        self.assertEqual(self.journal(),[])

    def test_subagents_teach_nothing(self):
        self.on()
        self.cli('search','dropped uploads',actor='subagent')
        self.assertEqual(self.journal(),[])
        for session in ('s1','s2'):   # the main agent searched; a subagent's read is not a vote
            self.cli('search','dropped uploads',session=session)
            self.cli('read',self.ref,session=session,actor='subagent')
        self.assertEqual(aliases.active(self.root,'demo'),{})


class Retrieval(Base):
    def setUp(self):
        super().setUp()
        # Body and title share no word with the prompt: only an alias can bridge it.
        self.timeout=self.note('Proxy timeout settings','Set proxy_read_timeout to 300 seconds for large files.')
        self.on()

    def learn(self,note,words,sessions=('s1','s2')):
        for s in sessions:aliases._candidate(self.root,'demo',note['id'],words,s)

    def test_an_alias_lets_the_prompt_hook_find_a_note_by_the_agents_words(self):
        self.assertNotIn(self.timeout['id'],self.hook('flaky downloads'))
        self.learn(self.timeout,FLAKY)
        self.assertEqual(self.hook('flaky downloads').get(self.timeout['id']),'kept:alias')

    def test_the_words_as_typed_are_indexed_so_fts_stems_them_like_the_prompt(self):
        # "dropped" stems to "dropp" here but to "drop" in FTS5's porter: only the word as typed matches the prompt
        for s in ('s1','s2'):aliases._candidate(self.root,'demo',self.timeout['id'],aliases.phrase('dropped'),s,'dropped')
        self.assertEqual(self.hook('dropped').get(self.timeout['id']),'kept:alias')

    def test_an_index_built_with_aliases_stops_matching_them_once_the_setting_is_off(self):
        self.learn(self.timeout,FLAKY)
        settings.set_(self.root,'learned_aliases','false')   # no CLI search, so the index still holds the alias text
        self.assertNotIn(self.timeout['id'],{h['id'] for h in search_domains('flaky downloads',['demo'],5,self.root,ensure_fresh=False)})

    def test_an_alias_holding_a_common_word_still_matches(self):
        for i in range(8):self.note(f'Topic {i}',f'Note {i} about the cache layer and item {i}.')
        self.learn(self.timeout,aliases.phrase('flaky cache'))
        self.assertEqual(self.hook('flaky cache').get(self.timeout['id']),'kept:alias')

    def test_alias_words_join_the_vocabulary_so_long_prompts_keep_them(self):
        from core.search import vocabulary
        self.assertEqual(vocabulary(['demo'],self.root,['flaky'])[1].get('flaky',0),0)
        self.learn(self.timeout,FLAKY)
        self.assertEqual(vocabulary(['demo'],self.root,['flaky'])[1].get('flaky'),1)

    def test_a_backup_keeps_aliases_and_removals_and_a_restore_puts_them_back(self):
        from core.backup import backup,restore_backup
        self.learn(self.timeout,FLAKY)
        made=backup(self.root)
        self.cli('aliases','remove',f"demo:{self.timeout['id']}",*FLAKY.split())
        restore_backup(self.root,made['backup'])
        self.assertEqual(aliases.active(self.root,'demo'),{self.timeout['id']:[FLAKY]})

    def test_a_removal_that_lands_first_wins_over_an_activation(self):
        self.learn(self.timeout,FLAKY)
        self.cli('aliases','remove',f"demo:{self.timeout['id']}",*FLAKY.split())
        import sys
        real=aliases.stored
        def stale(root,domain):   # _candidate's own checks read the registry before the removal committed
            return {'notes':{},'removed':{}} if sys._getframe(1).f_code.co_name=='_candidate' else real(root,domain)
        with patch('core.aliases.stored',stale):self.learn(self.timeout,FLAKY,('s5','s6'))
        self.assertEqual(aliases.active(self.root,'demo'),{})

    def test_a_resolved_note_gets_no_alias_evidence(self):
        bug=self.note('Downloads stall','Large downloads stall at the proxy.',type='bug')
        self.learn(bug,FLAKY)
        _,out=self.cli('read',f"demo:{bug['id']}",'--metadata-only')
        self.cli('resolve',f"demo:{bug['id']}",'--expected-revision',out['revision'])
        hits=[h for h in search_domains('flaky downloads',['demo'],5,self.root,resolved=True,ensure_fresh=False) if h['id']==bug['id']]
        self.assertTrue(hits);self.assertEqual(hits[0]['status'],'resolved');self.assertEqual(hits[0]['aliasOverlap'],0)

    def test_part_of_an_alias_is_not_title_evidence(self):
        self.learn(self.timeout,FLAKY)
        self.assertNotIn(self.timeout['id'],self.hook('downloads of reports run nightly'))

    def test_an_alias_never_counts_as_body_coverage(self):
        self.learn(self.timeout,FLAKY)
        hit=[h for h in search_domains('flaky downloads',['demo'],5,self.root,ensure_fresh=False) if h['id']==self.timeout['id']][0]
        self.assertEqual(hit['coverage'],0.0);self.assertEqual(hit['titleOverlap'],0);self.assertEqual(hit['aliasOverlap'],2)

    def test_one_word_prompts_keep_an_alias_hit(self):
        self.learn(self.timeout,aliases.phrase('flaky'))
        self.assertEqual(self.hook('flaky').get(self.timeout['id']),'kept:alias')

    def test_turning_it_off_drops_aliases_from_search(self):
        self.learn(self.timeout,FLAKY)
        settings.set_(self.root,'learned_aliases','false')
        self.cli('search','anything')   # a CLI search brings a stale index up to date
        self.assertNotIn(self.timeout['id'],self.hook('flaky downloads'))

    def test_an_archived_note_keeps_no_alias_in_the_index(self):
        self.learn(self.timeout,FLAKY)
        self.cli('archive',f"demo:{self.timeout['id']}",'--reason','gone')
        self.assertNotIn(self.timeout['id'],{h['id'] for h in search_domains('flaky downloads',['demo'],5,self.root,filters={'status':'archived'})})

    def test_removed_aliases_are_not_learned_again_and_undo_restores_them(self):
        self.learn(self.timeout,FLAKY)
        code,out=self.cli('aliases','remove',f"demo:{self.timeout['id']}",*FLAKY.split())
        self.assertEqual(code,0,out)
        self.assertNotIn(self.timeout['id'],self.hook('flaky downloads'))
        self.learn(self.timeout,FLAKY,('s3','s4'))
        self.assertEqual(aliases.active(self.root,'demo'),{})
        governance.undo(self.root,out['operation_id'])
        self.assertEqual(aliases.active(self.root,'demo'),{self.timeout['id']:[FLAKY]})

    def test_remove_accepts_the_words_as_searched(self):
        self.learn(self.timeout,FLAKY)
        code,out=self.cli('aliases','remove',f"demo:{self.timeout['id']}",'flaky','downloads')
        self.assertEqual((code,out['removed']),(0,FLAKY),out)

    def test_at_most_five_aliases_per_note_and_old_ones_expire(self):
        start=datetime.now(timezone.utc)-timedelta(days=aliases.KEEP_DAYS+10)
        words=['alpha','bravo','charlie','delta','echo','foxtrot','golf']
        for i,word in enumerate(words):   # alpha has expired; of the six left, the five most recent stay
            with patch('core.aliases._now',return_value=start+timedelta(days=i*12)):self.learn(self.timeout,word)
        self.assertEqual(aliases.active(self.root,'demo')[self.timeout['id']],words[:1:-1])

    def test_a_candidate_seen_again_keeps_an_active_alias_alive(self):
        old=datetime.now(timezone.utc)-timedelta(days=aliases.KEEP_DAYS-5)
        with patch('core.aliases._now',return_value=old):self.learn(self.timeout,FLAKY)
        self.learn(self.timeout,FLAKY,('s9',))
        with patch('core.aliases._now',return_value=datetime.now(timezone.utc)+timedelta(days=10)):
            self.assertEqual(aliases.active(self.root,'demo'),{self.timeout['id']:[FLAKY]})


if __name__=='__main__':unittest.main()
