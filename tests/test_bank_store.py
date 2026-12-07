"""evaluation/bank_store.py and the split and on-disk source options of the eval scripts, on corpora of one or two services."""
import importlib.util,json,os,re,shutil,tempfile,unittest
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
def _load(name):
    spec=importlib.util.spec_from_file_location(name,ROOT/'evaluation'/f'{name}.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module
BANK=_load('bank_store')
ONE=['deposits-accounts']

class Generator(unittest.TestCase):
    def tmp(self):
        tmp=tempfile.TemporaryDirectory(ignore_cleanup_errors=True);self.addCleanup(tmp.cleanup);return Path(tmp.name)

    def data(self,facts=(),ask=None):
        """A copy of the bank data folder with these facts (and question fixture) in place of the shipped ones."""
        folder=self.tmp()/'bank'
        folder.mkdir()
        for name in ('model.json','lexicon.json'):shutil.copy(BANK.DATA/name,folder/name)
        (folder/'facts.jsonl').write_text(''.join(json.dumps(f)+'\n' for f in facts),encoding='utf-8')
        if ask is not None:(folder/'ask-bank.json').write_text(json.dumps(ask),encoding='utf-8')
        return folder

    def test_the_same_seed_gives_the_same_bytes_and_another_seed_does_not(self):
        data=self.data()
        first=BANK.manifest(BANK.corpus(1,0.02,data,ONE)[1]);again=BANK.manifest(BANK.corpus(1,0.02,data,ONE)[1])
        self.assertEqual(first,again)
        self.assertNotEqual(first,BANK.manifest(BANK.corpus(2,0.02,data,ONE)[1]))

    def test_a_service_repo_holds_code_tests_docs_and_migrations(self):
        files=BANK.corpus(1,0.02,self.data(),ONE)[1]
        repo=[k for k in files if k.startswith('deposits-accounts/')]
        self.assertGreater(len(repo),300)
        for part in ('/src/main/java/','/src/test/java/','/docs/runbooks/','/docs/adr/','/db/migration/','/config/'):
            self.assertTrue(any(part in k for k in repo),part)
        self.assertTrue(any(k.startswith('eng-wiki/postmortems/') for k in files));self.assertTrue(any(k.startswith('platform-infra/') for k in files))

    def test_no_generated_file_trips_the_credential_scanner(self):
        from core.repository import find_secrets
        files=BANK.corpus(1,0.05,self.data(),['deposits-accounts','api-gateway'])[1]
        self.assertEqual([k for k,v in files.items() if find_secrets(v)],[])

    def test_a_fact_lands_once_where_it_was_placed(self):
        doc={'id':'T-1','service':'deposits-accounts','path':'deposits-accounts/docs/entities/hold.md','heading':'Weekend holds',
             'passage':'Holds placed on a Saturday release on the following Tuesday at 06:10 ET, not Monday, because the branch ledger closes late.','anchor':'following Tuesday at 06:10 ET'}
        code={'id':'T-2','service':'deposits-accounts','path':'deposits-accounts/src/main/java/com/harborpoint/depositsaccounts/service/HoldService.java',
              'passage':'Tellers may extend a hold once, by at most two business days.','code':'static final int MAX_TELLER_EXTENSIONS = 1;','anchor':'MAX_TELLER_EXTENSIONS = 1'}
        data=self.data([doc,code]);files=BANK.corpus(1,0.02,data,ONE)[1]
        page=files[doc['path']]
        self.assertEqual(page.count(doc['anchor']),1)
        heads=[l for l in page.split('\n') if l.startswith('## ')]
        self.assertEqual(heads[1],'## Weekend holds')   # before the page's second section
        java=files[code['path']].split('\n')
        at=next(i for i,l in enumerate(java) if 'MAX_TELLER_EXTENSIONS' in l)
        self.assertTrue(java[at-1].startswith('    // '));self.assertTrue(any(l.startswith('public class HoldService') for l in java[:at]))
        self.assertEqual(BANK.check(data=data,only=ONE),[])

    def test_check_reports_an_anchor_that_is_not_unique(self):
        fact={'id':'T-3','service':'deposits-accounts','path':'deposits-accounts/README.md','heading':'Owners','passage':'Deposit Accounts is the deposit system.','anchor':'Deposit Accounts'}
        problems=BANK.check(data=self.data([fact]),only=ONE)
        self.assertTrue(any('T-3' in p and 'occurs' in p for p in problems),problems)

    def test_check_refuses_a_paraphrase_that_reuses_the_passage_words(self):
        fact={'id':'T-4','service':'deposits-accounts','path':'deposits-accounts/README.md','heading':'Sweep timing',
              'passage':'The overnight sweep moves surplus balances into the money market account at 21:35 ET.','anchor':'money market account at 21:35 ET'}
        ask={'domain':'bank','cases':[
            {'fact':'T-4','kind':'paraphrase','split':'dev','question':'When does the overnight sweep move surplus balances into money market?',
             'expect':[{'source':'deposits-accounts','path':'README.md','anchor':'money market account at 21:35 ET'}]},
            {'fact':'T-4','kind':'paraphrase','split':'holdout','question':'At what hour is spare cash parked each night?',
             'expect':[{'source':'deposits-accounts','path':'README.md','anchor':'money market account at 21:35 ET'}]},
            {'kind':'negative','split':'dev','question':'How do we price gold bullion?','absent':['bullion'],'expect':[]},
            {'kind':'negative','split':'dev','question':'Who owns the hold service?','absent':['Hold'],'expect':[]}]}
        problems=BANK.check(data=self.data([fact],ask),only=ONE)
        self.assertTrue(any('shares' in p and 'overnight' in p for p in problems),problems)
        self.assertFalse(any('spare cash' in p for p in problems),problems)
        self.assertTrue(any('both splits' in p for p in problems),problems)
        self.assertTrue(any("'Hold' appears" in p for p in problems),problems)
        self.assertFalse(any('bullion' in p for p in problems),problems)

    def test_note_titles_are_unique_and_types_take_their_sections(self):
        specs=BANK.note_specs(BANK.Bank())
        self.assertEqual(len({n['title'] for n in specs}),len(specs));self.assertGreater(len(specs),4000)
        self.assertTrue(all(n['status'] in (None,'resolved') for n in specs))
        self.assertTrue(all(n['type'] in BANK.NOTE_TYPE_TAG for n in specs))

    def test_build_and_generate_refuse_a_folder_that_overlaps_a_store_or_the_repository(self):
        out=self.tmp()
        from core import storage
        with patch.object(storage,'_configured',return_value=(out/'store').resolve()):   # the configured store is OUT/store
            with self.assertRaisesRegex(SystemExit,'refusing'):BANK.build(out)
        with patch.dict(os.environ,{'LIVING_MEMORY_ROOT':str(self.tmp())}):   # an override does not hide the configured store
            with patch.object(storage,'_configured',return_value=(out/'corpus'/'nested').resolve()):
                with self.assertRaisesRegex(SystemExit,'refusing'):BANK.generate(out,1,0.02,self.data(),ONE)
        with patch.dict(os.environ,{'LIVING_MEMORY_ROOT':str(out/'live')}):
            with self.assertRaisesRegex(SystemExit,'refusing'):BANK.generate(out,1,0.02,self.data(),ONE)
        with self.assertRaisesRegex(SystemExit,'refusing'):BANK.generate(ROOT/'evaluation'/'local-bank',1,0.02,self.data(),ONE)   # the installer ships evaluation/
        self.assertFalse((out/'store').exists());self.assertFalse((out/'corpus').exists());self.assertFalse((ROOT/'evaluation'/'local-bank').exists())

    def test_build_checks_its_inputs_before_removing_the_previous_store(self):
        out=self.tmp();(out/'store').mkdir();(out/'store'/'keep').write_text('x')
        with self.assertRaisesRegex(SystemExit,'no generated corpus'):BANK.build(out,skip_generate=True)
        with self.assertRaisesRegex(SystemExit,'no model folder'):BANK.build(out,model_from=self.tmp(),skip_generate=False)
        self.assertTrue((out/'store'/'keep').is_file());self.assertNotIn(str(out),os.environ.get('LIVING_MEMORY_ROOT',''))

    def test_a_build_passes_its_own_guard(self):
        out=self.tmp();data=self.data();real=BANK.corpus
        from core import sources
        with patch.object(BANK,'corpus',lambda *a,**k:real(1,0.02,data,ONE)),patch.object(BANK,'write_notes',return_value={}),             patch.object(sources,'sync',return_value={'files':3,'chunks':9}):
            timings=BANK.build(out)
        self.assertGreater(timings['generate']['files'],300);self.assertTrue((out/'store'/'bindings.json').is_file())

    def test_the_shipped_facts_refuse_another_seed(self):
        fact={'id':'T-5','service':'deposits-accounts','path':'deposits-accounts/README.md','heading':'X','passage':'Sweeps run at 21:35 ET.','anchor':'21:35 ET'}
        with self.assertRaisesRegex(SystemExit,'seed 1'):BANK.corpus(2,0.02,self.data([fact]),ONE)

    def test_declarations_land_where_their_language_allows_them(self):
        kt='package x\n\nclass HoldService {\n    fun a() {}\n}'
        rows=BANK.splice(kt,'r/a/HoldService.kt',{'passage':'Holds cap at two.','code':'const val MAX_HOLDS = 2','anchor':'MAX_HOLDS = 2'}).split('\n')
        self.assertLess(rows.index('const val MAX_HOLDS = 2'),rows.index('class HoldService {'))   # top level, not in the class body
        ts=BANK.splice('export class Push {\n  send() {}\n}','r/a/push.ts',{'passage':'Retry twice.','code':'export const MAX_PUSH = 2;','anchor':'MAX_PUSH = 2'}).split('\n')
        self.assertEqual(ts[1],'export const MAX_PUSH = 2;')
        cpy='      * copybook\n       01  CT-RECORD.\n           05  CT-ID   PIC X(10).'
        rows=BANK.splice(cpy,'r/a/CTREC.cpy',{'passage':' '.join(['hash total digits']*12),'code':'           05  CT-DIGITS PIC 99 VALUE 11.','anchor':'CT-DIGITS PIC 99'}).split('\n')
        self.assertGreater(rows.index('           05  CT-DIGITS PIC 99 VALUE 11.'),rows.index('       01  CT-RECORD.'))   # under its 01 record
        self.assertTrue(all(len(r)<=72 for r in rows),rows)   # fixed-format COBOL ends at column 72

    def test_check_reports_a_question_off_its_fact_and_a_split_shared_across_fixtures(self):
        fact={'id':'T-6','service':'deposits-accounts','path':'deposits-accounts/README.md','heading':'Sweep timing',
              'passage':'The overnight sweep moves surplus balances at 21:35 ET.','anchor':'surplus balances at 21:35 ET'}
        ask={'domain':'bank','cases':[{'fact':'T-6','kind':'why','split':'dev','question':'Why sweep?','expect':[{'source':'deposits-accounts','path':'README.md','anchor':'# Deposit Accounts'}]}]}
        data=self.data([fact],ask)
        (data/'notes.jsonl').write_text(json.dumps({'key':'N-1','title':'t','body':'b','type':'decision','fact':'T-6'})+'\n',encoding='utf-8')
        (data/'retrieval-bank.json').write_text(json.dumps({'retrieval':[{'prompt':'when is the sweep','note':'N-1','split':'holdout','expect':['t']}],
                                                            'sources':[{'question':'sweep hour','fact':'T-6','split':'holdout','expect':'deposits-accounts:README.md'}]}),encoding='utf-8')
        problems=BANK.check(data=data,only=ONE)
        self.assertTrue(any('not the anchor of its fact' in p for p in problems),problems)
        self.assertTrue(any("'when is the sweep': split holdout" in p for p in problems),problems)
        self.assertTrue(any("'sweep hour': split holdout" in p for p in problems),problems)

class EvalOptions(unittest.TestCase):
    """The --split option of eval_ask and eval_retrieval, and eval_retrieval's source cases on a store whose knowledge base is on disk."""
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory(ignore_cleanup_errors=True);out=Path(cls.tmp.name)
        cls.env=patch.dict(os.environ,{'LIVING_MEMORY_NO_BACKGROUND':'1'});cls.env.start()
        BANK.generate(out,1,0.01,BANK.DATA,ONE)
        from core.init_domain import init_domain
        from core import sources
        cls.root=out/'store';init_domain('bank',[str(out/'corpus')],cls.root);sources.sync(cls.root,'bank')
        cls.out=out
    @classmethod
    def tearDownClass(cls):
        cls.env.stop();cls.tmp.cleanup()

    def fixture(self,value):
        path=self.out/f'fixture-{len(value)}.json';path.write_text(json.dumps(value),encoding='utf-8');return path

    def test_eval_ask_scores_only_the_requested_split(self):
        ask=_load('eval_ask')
        cases=[{'question':'Which error code means no hold matches the reference?','kind':'identifier','split':'dev',
                'expect':[{'source':'deposits-accounts','path':'docs/error-codes.md','anchor':'| hold |'}]},
               {'question':'How do I page the deposits on-call?','kind':'paraphrase','split':'holdout','expect':[{'source':'deposits-accounts','path':'README.md','anchor':'# Deposit Accounts'}]},
               {'question':'How is gold bullion priced?','kind':'negative','split':'holdout','expect':[]}]
        path=self.fixture({'domain':'bank','cases':cases})
        dev=ask.run(path,self.root,['L'],split='dev')['variants']['L']['overall']
        self.assertEqual((dev['positive'],dev['negative']),(1,0))
        held=ask.run(path,self.root,['L'],split='holdout')
        self.assertEqual((held['variants']['L']['overall']['positive'],held['variants']['L']['overall']['negative']),(1,1));self.assertEqual(held['split'],'holdout')
        self.assertIn('split holdout',ask._table(held))
        with self.assertRaises(SystemExit):ask.run(self.fixture({'domain':'bank','cases':cases[:1]}),self.root,['L'],split='holdout')

    def test_eval_ask_reports_questions_that_share_no_word_with_their_answer(self):
        ask=_load('eval_ask')
        readme=[{'source':'deposits-accounts','path':'README.md','anchor':'# Deposit Accounts'}]
        cases=[{'question':'Where are deposit accounts described?','kind':'paraphrase','expect':readme},
               {'question':'Whom do I phone at midnight?','kind':'paraphrase','expect':readme},
               {'question':'How is gold bullion priced?','kind':'negative','expect':[]}]
        report=ask.run(self.fixture({'domain':'bank','cases':cases}),self.root,['L'])['variants']['L']
        shared=[r['shared'] for r in report['cases']]
        self.assertGreater(shared[0],0);self.assertEqual(shared[1],0);self.assertIsNone(shared[2])
        self.assertEqual(report['by_kind']['paraphrase']['positive'],2)
        self.assertEqual(report['by_kind']['paraphrase (no shared word)']['positive'],1)
        self.assertNotIn('negative (no shared word)',report['by_kind'])

    def test_eval_ask_hook_variant_scores_what_the_prompt_hook_injects(self):
        ask=_load('eval_ask')
        cases=[{'question':'Which error code means no hold matches the reference?','kind':'identifier',
                'expect':[{'source':'deposits-accounts','path':'docs/error-codes.md','anchor':'| hold |'}]},
               {'question':'How is gold bullion priced?','kind':'negative','expect':[]}]
        report=ask.run(self.fixture({'domain':'bank','cases':cases}),self.root,['H'])['variants']['H']
        hit,negative=report['cases']
        self.assertEqual(hit['first_file'],1,hit['got']);self.assertLessEqual(hit['returned'],2)   # the hook injects at most SOURCE_EXCERPTS
        from core import runtime
        text=runtime.prompt_sources(cases[0]['question'],self.root,'bank',{'domain':'bank'},{})[0]   # what a bound session is shown
        cited=[re.search(r'(\S+:\d+-\d+)',l.split(' — ')[0]).group(1) for l in text.split('\n')[1:]]
        self.assertEqual(hit['got'][0],'deposits-accounts:'+cited[0],(hit['got'],cited))   # the excerpt's cited range, not its chunk's
        self.assertGreater(hit['chars'],0)
        self.assertEqual(negative['returned'],0);self.assertEqual(report['overall']['negatives_with_excerpts'],0.0)
        self.assertNotIn('H',ask.run(self.fixture({'domain':'bank','cases':cases[1:]}),self.root)['variants'])   # asked for by name only

    def test_eval_retrieval_scores_source_cases_of_a_store_and_keeps_one_split(self):
        ev=_load('eval_retrieval')
        value={'domain':'bank','retrieval':[{'prompt':'how is gold bullion priced','expect':[],'split':'dev'}],
               'sources':[{'question':'Which error codes does the hold record use?','expect':'deposits-accounts:docs/error-codes.md','split':'dev'},
                          {'question':'what is the configuration of deposit accounts','expect':'docs/configuration.md','split':'holdout'}]}
        report=ev.run(self.fixture(value),self.root,split='dev')
        src=report['sources']
        self.assertEqual((src['positive'],src['negative']),(1,1),src)   # the dev source case, and the dev retrieval negative checked for false injection
        self.assertEqual(src['hit@3'],1.0,src);self.assertIsNotNone(src['false_injection'])   # named by source and path

    def test_a_split_keeps_setup_lists_scores_source_negatives_and_names_the_run(self):
        ev=_load('eval_retrieval')
        value={'domain':'bank','retrieval':[{'prompt':'how is gold bullion priced','expect':[],'split':'dev'}],
               'aliases':[{'note':'@x','search':'bullion'}],
               'sources':[{'question':'Which error codes does the hold record use?','expect':'deposits-accounts:docs/error-codes.md','split':'holdout'}]}
        captured={}
        real=ev.evaluate
        def spy(fixture,*a,**k):captured.update(fixture);return real(fixture,*a,**k)
        with patch.object(ev,'evaluate',spy):report=ev.run(self.fixture(value),self.root,split='dev')
        self.assertEqual(captured['aliases'],value['aliases'])   # a setup list is not a case list
        self.assertEqual(report['sources']['negative'],1,report['sources'])   # no dev source question, its negative still scored
        with self.assertRaisesRegex(ValueError,'split'):ev.run(self.fixture(value),self.root,split='other')
        path=self.fixture(value)
        self.assertNotEqual(ev.run_identity(path,split='dev'),ev.run_identity(path,split='holdout'))
        self.assertNotIn('split',ev.run_identity(path))   # an unsplit run keeps the identity older baselines recorded

    def test_cwd_defaults_through_the_binding_loader(self):
        ev=_load('eval_retrieval')
        bindings=json.loads((self.root/'bindings.json').read_text(encoding='utf-8'))
        legacy=json.loads(json.dumps(bindings));entry=legacy['domains']['bank'];entry['paths']=entry.pop('prefixes')   # the older "paths" spelling
        backup=(self.root/'bindings.json').read_bytes()
        try:
            (self.root/'bindings.json').write_bytes(b'\xef\xbb\xbf'+json.dumps(legacy).encode())   # with a BOM
            report=ev.run(self.fixture({'domain':'bank','retrieval':[{'prompt':'how is gold bullion priced','expect':[]}]}),self.root)
            self.assertEqual(report['retrieval']['negative'],1)   # it ran: the older reader failed on "paths" and on the BOM
        finally:(self.root/'bindings.json').write_bytes(backup)

    def test_a_related_negative_is_reported_apart_from_false_injection(self):
        ev=_load('eval_retrieval')
        value={'domain':'bank','retrieval':[{'prompt':'how is gold bullion priced','expect':[]},
                                            {'prompt':'which hold codes does Deposit Accounts return for frozen gold bars','expect':[],'negative':'related'}]}
        from core import runtime
        real=runtime.context
        def context(cwd,prompt,*a,**k):return ('x',['bank:n1'],False) if 'Deposit' in prompt else real(cwd,prompt,*a,**k)
        with patch.object(runtime,'context',context):report=ev.run(self.fixture(value),self.root)
        r=report['retrieval']
        self.assertEqual((r['negative'],r['false_injection']),(1,0.0),r)
        self.assertEqual((r['related']['cases'],r['related']['injected']),(1,1.0))
        self.assertEqual(r['related']['prompts'][0]['injected'],['bank:n1'])
        self.assertIn('related negatives  1.0',ev._table(report))

    def test_a_source_path_holding_a_colon_matches_as_a_path(self):
        ev=_load('eval_retrieval')
        from core import sources,runtime
        hit=[{'source':'kb','path':'docs/payment:flow.md','line':20}]
        with patch.object(sources,'search',return_value=hit),patch.object(runtime,'prompt_sources',return_value=('',['kb:docs/payment:flow.md:20'])):
            report=ev.run(self.fixture({'domain':'bank','retrieval':[],'sources':[{'question':'payment flow','expect':'docs/payment:flow.md'}]}),self.root)
        self.assertEqual((report['sources']['hit@3'],report['sources']['prompt_recall']),(1.0,1.0),report['sources'])

if __name__=='__main__':unittest.main()
