"""evaluation/tune_retrieval.py: per-store tuning proposed from labeled prompts and checked on held-back ones."""
import importlib.util,json,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch

from test_core import StoreFixture
from core.notes import capture

REPO=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(REPO/'evaluation'))
SPEC=importlib.util.spec_from_file_location('tune_retrieval',REPO/'evaluation'/'tune_retrieval.py')
TUNE=importlib.util.module_from_spec(SPEC);SPEC.loader.exec_module(TUNE)
TAGS=['subject/project','concern/architecture']
NOTES=(('Worktree refused','Git reports the capital letters in the path differ.'),
       ('Deploy runbook','Copy the package to the server and restart the service.'),
       ('Cache eviction policy','The cache uses LRU eviction with a 500 entry cap.'),
       ('Webcam fix','The laptop webcam needs the vendor driver.'),
       ('Release checklist','Tag the release and update the changelog.'),
       ('Proxy timeout','Raise the proxy timeout to stop dropped uploads.'))
# Each negative holds one of its two words in some note's body: kept today without a model (LEX-1).
NEGATIVES=('capital of australia','server rack prices','vendor lock-in','changelog poetry','stop smoking tips','restart my bicycle')


class Tune(StoreFixture):
    def setUp(self):
        super().setUp()
        self.refs={t:f"demo:{capture(t,b,TAGS,'demo',self.root)['id']}" for t,b in NOTES}

    def fixture(self,negatives=NEGATIVES):
        cases=[{'prompt':t.casefold(),'expect':[r]} for t,r in self.refs.items()]+[{'prompt':p,'expect':[]} for p in negatives]
        path=Path(tempfile.mkdtemp(dir=self.base))/'labels.json'
        path.write_text(json.dumps({'domain':'demo','cwd':str(self.base/'project'),'retrieval':cases}),encoding='utf-8')
        return path

    def test_every_grid_value_is_a_value_the_store_accepts(self):
        from core import tuning
        self.assertEqual(set(TUNE.GRID),set(tuning.TUNABLE))
        for key,values in TUNE.GRID.items():
            low,high=tuning.TUNABLE[key]
            self.assertTrue(all(low<=v<=high for v in values),key)
        self.assertIn('LEXICAL_IDF_COVERAGE',TUNE.LEXICAL)   # LEX-1: tuned without a model
        self.assertNotIn('LEXICAL_IDF_COVERAGE',TUNE.MODEL)
        self.assertEqual(TUNE.defaults(self.root)['LEXICAL_IDF_COVERAGE'],0.7)
        self.assertIn('LEXICAL_TITLE_RANK',TUNE.LEXICAL)   # RANK-TITLE-1
        self.assertNotIn('LEXICAL_TITLE_RANK',TUNE.MODEL)
        self.assertEqual(TUNE.defaults(self.root)['LEXICAL_TITLE_RANK'],1.0)
        self.assertIn('LEXICAL_BLOCK_WORDS',TUNE.LEXICAL)   # BIG-NOTE-1
        self.assertNotIn('LEXICAL_BLOCK_WORDS',TUNE.MODEL)
        self.assertEqual(TUNE.defaults(self.root)['LEXICAL_BLOCK_WORDS'],3000)

    def test_a_stricter_lexical_body_coverage_is_proposed_and_checked_on_held_back_prompts(self):
        before=(self.root/'bindings.json').read_bytes()
        report=TUNE.tune(self.fixture(),self.root)
        self.assertEqual(report['semantic'],'off')
        self.assertTrue(report['accepted'],report)
        self.assertGreater(report['changed']['LEXICAL_BODY_COVERAGE'],0.5)
        self.assertGreater(report['tune']['before']['false_injection'],0)
        self.assertEqual(report['holdout']['after']['false_injection'],0.0)
        self.assertEqual(report['holdout']['after']['hit@3'],1.0)
        self.assertTrue(report['command'].startswith(f"alm --root '{self.root}' config set retrieval_tuning '{{\"LEXICAL_BODY_COVERAGE\""),report['command'])
        self.assertIn('{\\"LEXICAL_BODY_COVERAGE\\":',report['command_powershell'])   # PowerShell 5.1 keeps escaped quotes only
        self.assertEqual((self.root/'bindings.json').read_bytes(),before)   # the store itself is never written

    def test_guards_run_as_the_live_hook_does(self):
        seen=[]
        with patch.object(TUNE.ev,'run',lambda path,**kw:seen.append(kw['config']) or {'retrieval':{'hit@3':1.0}}):
            TUNE.guards(['g.json'],{},{},False,None);TUNE.guards(['g.json'],{},{},True,'model')
        self.assertEqual(seen,['L','L','E','E'])   # the injection controller on, with or without the model

    def test_a_failed_setup_removes_its_copy_and_scoring_ignores_session_steps(self):
        made=[]
        real=TUNE.tempfile.mkdtemp
        with patch.object(TUNE.tempfile,'mkdtemp',lambda **kw:made.append(real(**kw)) or made[-1]):
            with self.assertRaisesRegex(ValueError,'needs a semantic model'):TUNE.Store(self.root,{'domain':'demo'},'on')
            store=TUNE.Store(self.root,{'domain':'demo','cwd':'x','retrieval':[],'sessions':[{'steps':[{'edit':'@a'}]}]},None)
        try:
            self.assertFalse(Path(made[0]).exists())
            self.assertEqual(store.fixture,{'domain':'demo','cwd':'x'})
        finally:store.close()

    def test_gain_counts_holdout_cases_turned_right(self):
        part=[{'expect':['x']}]*4+[{'expect':[]}]*5
        self.assertEqual(TUNE.gain(part,{'hit@3':0.5,'false_injection':0.6},{'hit@3':0.75,'false_injection':0.2}),3)
        twelve=[{'expect':['x']}]*12   # two hits to four, from rates rounded to three places: 1.992 is two cases
        self.assertEqual(TUNE.gain(twelve,{'hit@3':0.167,'false_injection':None},{'hit@3':0.333,'false_injection':None}),2)

    def test_an_unattended_run_changes_one_key_and_needs_a_holdout_gain(self):
        report=TUNE.tune(self.fixture(),self.root,min_holdout_gain=99)
        self.assertFalse(report['accepted']);self.assertIn('at least 99 holdout case',report['reason'])
        two=lambda store,start,keys,cases,passes,log:({**start,'STRONG_COVERAGE':0.9,'LEXICAL_BODY_COVERAGE':1.0},0)
        with patch.object(TUNE,'search',two):report=TUNE.tune(self.fixture(),self.root,max_changes=1)
        self.assertEqual(list(report['changed']),['LEXICAL_BODY_COVERAGE'])   # the one that scores best alone

    def test_nothing_is_proposed_when_no_value_does_better(self):
        report=TUNE.tune(self.fixture(('recipe for pancakes','weather in lisbon','tallest mountain','best chess opening')),self.root)
        self.assertFalse(report['accepted'])
        self.assertEqual((report['changed'],report['reason']),({},'no value scored better on the tune cases'))

    def test_a_worse_guard_fixture_blocks_the_proposal(self):
        worse={'g.json':[{'metric':'units.hit','baseline':1.0,'now':0.5}]}
        with patch.object(TUNE,'guards',return_value=worse):
            report=TUNE.tune(self.fixture(),self.root,guard_paths=['g.json'])
        self.assertFalse(report['accepted'])
        self.assertIn('g.json: units.hit',report['reason'])

    def test_synthetic_fixtures_and_thin_fixtures_are_refused(self):
        with self.assertRaisesRegex(ValueError,'guard'):TUNE.tune(REPO/'evaluation'/'fixtures'/'eval_hard.json',self.root)
        path=Path(tempfile.mkdtemp(dir=self.base))/'thin.json'
        path.write_text(json.dumps({'domain':'demo','cwd':str(self.base/'project'),'retrieval':[{'prompt':'x','expect':[]}]}),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'at least 2 positive'):TUNE.tune(path,self.root)

    def test_the_split_is_stratified_and_seeded(self):
        cases=[{'prompt':str(i),'expect':['x']} for i in range(6)]+[{'prompt':f'n{i}','expect':[]} for i in range(6)]
        tune,hold=TUNE.split(cases,1/3,0)
        self.assertEqual((len(tune),len(hold),sum(bool(c['expect']) for c in hold)),(8,4,2))
        self.assertEqual(TUNE.split(cases,1/3,0),(tune,hold))
        self.assertNotEqual(TUNE.split(cases,1/3,1)[1],hold)
        few=cases[:2]+cases[6:10]   # 2 positives at 0.2 would round to none held back
        for part in TUNE.split(few,0.2,0):
            self.assertTrue(any(c['expect'] for c in part) and any(not c['expect'] for c in part))


if __name__=='__main__':
    unittest.main()
