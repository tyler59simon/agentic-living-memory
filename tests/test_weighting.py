"""semantic_weighting: a frozen, store-wide weight per word piece, so words in most notes count less in semantic matches."""
import contextlib,io,json,os
from unittest.mock import patch

from core import semantic,settings
from core.cli import main
from core.search import _vector_identity,_query_vector
from core.session_start import _weights_line
from test_core import StoreFixture
from test_semantic import write_model


class Weighting(StoreFixture):
    def setUp(self):
        super().setUp()
        self.source=self.base/'tiny';hashes=write_model(self.source)
        models=patch.dict(semantic.MODELS,{'tiny':{'repo':'none/tiny','revision':'0','min_similarity':0.45,'files':hashes}},clear=True)
        models.start();self.addCleanup(models.stop);self.addCleanup(semantic._unload)
        # "note" is in every note: weighting should discount it.
        self.layout=self.note('Note layout','note layout')
        self.cache=self.note('Note cache','note cache rebuild')
        self.weather=self.note('Note weather','note weather tomorrow')

    def cli(self,*argv):
        out,err=io.StringIO(),io.StringIO()
        with contextlib.redirect_stdout(out),contextlib.redirect_stderr(err):code=main(['--root',str(self.root),'--domain','demo',*argv])
        return code,json.loads(out.getvalue() or err.getvalue())

    def install(self):return semantic.install(self.root,'tiny',self.source)

    def on(self):return self.cli('config','set','semantic_weighting','true')

    def similarity(self,query,text):
        model=semantic.load(self.root);return semantic.cosine(model.embed(query),model.embed(text))

    def test_off_by_default_nothing_is_stored_and_the_identity_is_unchanged(self):
        self.install()
        before=_vector_identity(self.root)
        self.assertEqual(semantic.status(self.root)['weighting'],{'setting':'off','snapshot':None})
        self.assertFalse((semantic.models_dir(self.root)/semantic.WEIGHTS).exists())
        self.assertNotIn('+w',before)

    def test_turning_it_on_takes_a_snapshot_and_rebuilds_with_a_new_identity(self):
        self.install();plain=_vector_identity(self.root)
        code,out=self.on()
        self.assertEqual(code,0,out)
        snapshot=out['weighting']['weighting']['snapshot']
        self.assertEqual(snapshot['notes'],3)
        self.assertEqual(_vector_identity(self.root),plain+'+w'+snapshot['digest'])
        table=semantic.weights(self.root)['table'];vocab=semantic.load(self.root).vocab
        self.assertLess(table[vocab['note']],1.0)            # in all three notes
        self.assertNotIn(vocab['layout'],table)              # in one note: full weight
        self.assertIn('demo',out['weighting']['rebuilt'])

    def test_a_word_every_note_holds_counts_less_in_a_match(self):
        self.install()
        before=self.similarity('note layout','note weather tomorrow')
        self.on()
        self.assertLess(self.similarity('note layout','note weather tomorrow'),before)
        self.assertGreater(self.similarity('note layout','note layout'),0.99)

    def test_turning_it_off_rebuilds_unweighted_and_undo_brings_the_weights_back(self):
        from core import governance
        self.install();plain=_vector_identity(self.root);self.on()
        weighted=_vector_identity(self.root);self.assertNotEqual(weighted,plain)
        code,out=self.cli('config','set','semantic_weighting','false')
        self.assertEqual(code,0,out)
        self.assertEqual(_vector_identity(self.root),plain)
        self.assertIsNone(semantic.load(self.root).weights)
        governance.undo(self.root,out['operation_id'])   # restores the setting only; the kept snapshot applies again
        self.assertEqual(_vector_identity(self.root),weighted)

    def test_reweight_publishes_the_snapshot_under_the_store_lock(self):
        import core.repository as repository
        self.install();self.on()
        real=repository.store_lock;held=[]
        import contextlib
        @contextlib.contextmanager
        def lock(root,*a,**k):
            with real(root,*a,**k):
                held.append(True)
                try:yield
                finally:held.pop()
        writes=[]
        from core import common
        real_write=common.atomic_write
        def write(path,*a,**k):
            if path.name==semantic.WEIGHTS:writes.append(bool(held))
            return real_write(path,*a,**k)
        with patch.object(repository,'store_lock',lock),patch.object(common,'atomic_write',write):semantic.reweight(self.root)
        self.assertEqual(writes,[True])

    def test_note_vectors_from_another_snapshot_are_not_scored(self):
        import sqlite3
        from core.search import _similarities,domain_dir
        self.install();self.on()
        db=sqlite3.connect(domain_dir('demo',self.root)/'search.sqlite3')
        try:
            ids={self.layout['id']}
            self.assertTrue(_similarities(db,'note layout',ids,self.root))
            db.execute("UPDATE metadata SET vectors='older'")
            self.assertIsNone(_similarities(db,'note layout',ids,self.root))
        finally:db.close()

    def test_a_long_note_counts_every_word_piece(self):
        for i in range(3):self.note(f'Long {i}','how '*600+'weather tomorrow')   # past the 512-piece input limit
        self.install();self.on()
        vocab=semantic.load(self.root).vocab
        self.assertIn(vocab['weather'],semantic.weights(self.root)['table'])   # in four of six notes

    def test_the_tuner_guards_run_weighted_when_the_store_is(self):
        import importlib.util
        from pathlib import Path
        spec=importlib.util.spec_from_file_location('tune_retrieval',Path(__file__).resolve().parents[1]/'evaluation'/'tune_retrieval.py')
        tune=importlib.util.module_from_spec(spec);spec.loader.exec_module(tune)
        seen=[]
        with patch.object(tune.ev,'run',lambda path,config,**k:seen.append(config) or {}),patch.object(tune.ev,'regressions',lambda *a:[]):
            tune.guards(['x'],{},{},True,'m',weighted=True);tune.guards(['x'],{},{},True,'m')
        self.assertEqual(seen,['W','W','E','E'])

    def test_without_a_model_the_setting_waits_and_stores_nothing(self):
        code,out=self.on()
        self.assertEqual((code,out['value']),(0,True),out)
        self.assertIn('semantic install',out['weighting']['hint'])
        self.assertFalse((semantic.models_dir(self.root)/semantic.WEIGHTS).exists())
        self.install()   # installing the model later takes the snapshot
        self.assertIsNotNone(semantic.weights(self.root))

    def test_reweight_needs_the_setting_and_takes_a_new_snapshot(self):
        self.install()
        code,out=self.cli('semantic','reweight')
        self.assertEqual(code,2);self.assertIn('semantic_weighting_off',out['error']['message'])
        self.on();first=semantic.weights(self.root)['digest']
        self.note('Deploy runbook','copy the package and restart')
        code,out=self.cli('semantic','reweight')
        self.assertEqual(code,0,out)
        self.assertEqual(out['weighting']['snapshot']['notes'],4);self.assertNotEqual(out['weighting']['snapshot']['digest'],first)

    def test_session_start_suggests_a_reweight_once_the_store_moved_a_quarter(self):
        self.install();self.on()
        self.assertEqual(_weights_line(self.root),[])
        self.note('Deploy runbook','copy the package and restart')   # 3 -> 4 notes: a third more
        self.assertIn('alm semantic reweight',_weights_line(self.root)[0])

    def test_the_query_cache_keeps_weighted_and_unweighted_vectors_apart(self):
        self.install();model=semantic.load(self.root)
        plain=_query_vector(model,'note layout')
        self.on();model=semantic.load(self.root)
        self.assertNotEqual(list(_query_vector(model,'note layout')),list(plain))

    def test_removing_the_model_removes_the_snapshot(self):
        self.install();self.on()
        semantic.remove(self.root)
        self.assertFalse((semantic.models_dir(self.root)/semantic.WEIGHTS).exists())

    def test_a_snapshot_from_another_model_is_ignored(self):
        self.install();self.on()
        path=semantic.models_dir(self.root)/semantic.WEIGHTS
        data=json.loads(path.read_text(encoding='utf-8'));data['revision']='other'
        path.write_text(json.dumps(data),encoding='utf-8')
        self.assertIsNone(semantic.weights(self.root));self.assertNotIn('+w',_vector_identity(self.root))


class EmptyStore(StoreFixture):
    def setUp(self):
        super().setUp()
        self.source=self.base/'tiny';hashes=write_model(self.source)
        models=patch.dict(semantic.MODELS,{'tiny':{'repo':'none/tiny','revision':'0','min_similarity':0.45,'files':hashes}},clear=True)
        models.start();self.addCleanup(models.stop);self.addCleanup(semantic._unload)

    def test_a_snapshot_of_an_empty_store_asks_for_a_reweight_only_once_notes_exist(self):
        semantic.install(self.root,'tiny',self.source);settings.set_(self.root,'semantic_weighting','true');semantic.apply_weighting(self.root)
        self.assertEqual(semantic.weights(self.root)['notes'],0)
        self.assertEqual(_weights_line(self.root),[])
        self.note('Deploy runbook','copy the package and restart')
        self.assertIn('alm semantic reweight',_weights_line(self.root)[0])


if __name__=='__main__':
    import unittest;unittest.main()
