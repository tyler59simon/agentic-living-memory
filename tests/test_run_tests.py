"""scripts/run_tests.py: shards are balanced, heavy modules split by class, failures and missing tests fail the run."""
import contextlib,importlib.util,io,json,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch

REPO=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('run_tests',REPO/'scripts'/'run_tests.py')
run_tests=importlib.util.module_from_spec(spec);spec.loader.exec_module(run_tests)

class Plan(unittest.TestCase):
    def test_every_test_lands_in_exactly_one_shard_and_the_load_is_balanced(self):
        ids=[f'test_{m}.C.test_{i}' for m in 'abcdef' for i in range(3)]
        timings={'test_a':3,'test_b':3,'test_c':2,'test_d':2,'test_e':1,'test_f':1}
        shards=run_tests.plan(ids,2,timings)
        self.assertEqual(sorted(t for s in shards for t in s),sorted(ids))
        loads=[sum(timings[m] for m in {t.split('.')[0] for t in s}) for s in shards]
        self.assertEqual(loads,[6,6])

    def test_a_module_heavier_than_half_a_shard_is_split_by_class(self):
        ids=['test_big.A.test_1','test_big.B.test_1','test_small.C.test_1']
        shards=run_tests.plan(ids,2,{'test_big':10,'test_big.A':5,'test_big.B':5,'test_small':1})
        self.assertEqual(len(shards),2)
        self.assertTrue(all(any(t.startswith('test_big.') for t in s) for s in shards))

    def test_unknown_units_weigh_the_median(self):
        shards=run_tests.plan(['test_new.C.test_1','test_old.C.test_1'],4,{'test_old':2})
        self.assertEqual(len(shards),2)

    def test_unit_seconds_sum_by_module_and_class(self):
        units=run_tests.unit_seconds({'test_a.C.test_1':1,'test_a.C.test_2':2,'test_a.D.test_1':4})
        self.assertEqual(units,{'test_a':7,'test_a.C':3,'test_a.D':4})

class Run(unittest.TestCase):
    def run_main(self,*argv):
        out=io.StringIO()
        with contextlib.redirect_stdout(out),contextlib.redirect_stderr(io.StringIO()):code=run_tests.main(list(argv))
        return code,out.getvalue()

    def test_a_passing_run_reports_ok_and_a_failing_one_shows_the_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            tests=Path(tmp);(tests/'test_fake_pass.py').write_text('import unittest\nclass T(unittest.TestCase):\n    def test_ok(self):pass\n')
            (tests/'test_fake_fail.py').write_text('import unittest\nclass T(unittest.TestCase):\n    def test_bad(self):self.assertEqual(1,2)\n')
            with patch.object(run_tests,'TESTS',tests),patch.object(run_tests,'load_timings',lambda:{}),patch.object(sys,'path',[str(tests),*sys.path]):
                code,out=self.run_main('-j','2','-p','test_fake_pass.py')
                self.assertEqual(code,0,out);self.assertIn('Ran 1 tests',out);self.assertIn('OK',out)
                code,out=self.run_main('-j','2','-p','test_fake_*.py')
                self.assertEqual(code,1,out);self.assertIn('FAILED',out);self.assertIn('test_bad',out)

    def test_a_shard_that_runs_fewer_tests_than_planned_fails(self):
        fake={'index':1,'expected':2,'code':0,'summary':{'run':1,'failures':0,'errors':0,'skipped':0,'unexpected':0,'seconds':{}},
              'output':'','stdout':'','wall':0.1}
        with patch.object(run_tests,'collect',lambda *a:(['test_x.C.test_1','test_x.C.test_2'],[])),patch.object(run_tests,'run_shard',lambda *a:fake):
            code,out=self.run_main('-j','1')
        self.assertEqual(code,1);self.assertIn('ran 1 of 2 tests',out)

    def test_a_run_that_finds_no_tests_fails_and_records_nothing(self):
        with patch.object(run_tests,'collect',lambda *a:([],[])),patch.object(run_tests,'TIMINGS',Path('unused')) as timings:
            self.assertEqual(self.run_main('-j','2')[0],1)
            self.assertEqual(self.run_main('-j','2','--record')[0],1)
        self.assertFalse(Path('unused').exists())

    def test_record_refuses_a_partial_run(self):
        with patch.object(run_tests,'collect',side_effect=AssertionError('ran')):
            for argv in (['test_core','--record'],['-k','x','--record'],['-p','test_a*.py','--record']):
                with self.subTest(argv=argv):self.assertEqual(self.run_main(*argv)[0],2)

    def test_the_summary_is_the_last_json_line(self):
        self.assertEqual(run_tests.summary_of('noise\n{"run": 3}\n')['run'],3)
        self.assertIsNone(run_tests.summary_of('Traceback ...\n'))

if __name__=='__main__':unittest.main()
