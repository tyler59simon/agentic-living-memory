"""Search and source sync on ordinary stores that grew: no whole-store parse in a hook, one text match per word, a source folder
that is gone for a while, and words and repo names that used to collide (the 2026-12-22 review)."""
import contextlib,shutil,sqlite3,unittest
from pathlib import Path
from unittest.mock import patch
from cli_case import Cli
from core import repository,search,sources,usage
from core.common import load_bindings
from test_sources import Kb

class Scale(Cli):
    def test_a_hook_search_parses_no_note_file_and_ranks_as_before(self):
        for i in range(4):self.note(f'Cache number {i}',f'The cache of service {i} is rebuildable.',allow_similar=True)
        slow=search.search_domains('cache service',['demo'],3,self.root)
        with patch.object(repository,'inventory',side_effect=AssertionError('the whole store was parsed')):
            fast=search.search_domains('cache service',['demo'],3,self.root,ensure_fresh=False)
        self.assertEqual([h['id'] for h in fast],[h['id'] for h in slow])
        self.assertEqual(set(usage.strength_map(self.root,['demo'],indexed=True)),set(usage.strength_map(self.root,['demo'])))
    def test_each_word_is_matched_once_whatever_the_number_of_candidates(self):
        self.note()
        with contextlib.closing(sqlite3.connect(self.root/'domains/demo/search.sqlite3')) as db:
            seen=[];db.set_trace_callback(seen.append)
            rowid=db.execute('SELECT rowid FROM notes').fetchone()[0]
            found=search._coverage_fts(db,['cache','rebuildable'],[rowid,rowid+1])
        self.assertEqual(found[0][rowid],2);self.assertFalse([s for s in seen if 'rowid IN' in s])
    def test_a_word_with_a_sharp_s_is_found(self):
        self.note('Straße Validierung','Die Größe der Straße wird geprüft.')
        for query in ('Straße','größe'):self.assertTrue(search.search_domain(query,'demo',root=self.root),query)
    def test_session_start_updates_a_large_stale_index_note_by_note(self):
        path=Path(self.note()['path']);path.write_text(path.read_text(encoding='utf-8').replace('rebuildable','newkeyword'),encoding='utf-8')
        with patch.object(search,'REFRESH_MAX',0),patch.object(search,'rebuild_index',side_effect=AssertionError('full rebuild')):
            self.assertTrue(search.refresh_stale('demo',self.root))
        self.assertTrue(search.search_domain('newkeyword','demo',root=self.root,filters={'status':'active'}))

class MissingSource(Kb):
    def setUp(self):
        super().setUp()
        self.docs=self.base/'handbook';self.docs.mkdir();(self.docs/'guide.md').write_text('# Okapi guide\n\nThe okapi rota is weekly.\n')
        self.register(name='handbook',kind='folder',path=str(self.docs));self.sync()
    def found(self):return [h['path'] for h in sources.search(self.root,'demo','okapi rota',3)]
    def test_a_source_that_is_away_keeps_its_rows_and_does_not_stop_the_others(self):
        self.assertEqual(self.found(),['guide.md'])
        away=self.base/'away';self.docs.rename(away)
        self.assertFalse(sources.stale(self.root,'demo'))
        (self.repo/'docs'/'added.md').write_text('# Added\n\nA new page.\n')
        self.assertTrue(sources.stale(self.root,'demo'))
        row=next(s for s in self.sync()['sources'] if s['name']=='handbook')
        self.assertTrue(row['missing']);self.assertIn('docs/added.md',self.indexed());self.assertEqual(self.found(),['guide.md'])
        self.assertFalse(sources.stale(self.root,'demo'))
        away.rename(self.docs);self.sync();self.assertEqual(self.found(),['guide.md'])
    def test_a_source_first_synced_while_away_is_read_when_it_returns(self):
        other=self.base/'other'
        (self.base/'late').mkdir();(self.base/'late'/'quokka.md').write_text('# Quokka\n\nThe quokka budget.\n')
        self.register(name='late',kind='folder',path=str(self.base/'late'));(self.base/'late').rename(other);self.sync()
        self.assertFalse(sources.stale(self.root,'demo'))
        other.rename(self.base/'late');self.assertTrue(sources.stale(self.root,'demo'));self.sync()
        self.assertTrue(sources.search(self.root,'demo','quokka budget',3))
    def test_repos_with_the_same_folder_and_parent_names_are_separate_sources(self):
        for rel in ('x/backend/api','y/backend/api','z/Solo','w/solo'):(self.project/rel/'.git').mkdir(parents=True)
        names=[s['name'] for s in sources.implicit_sources('demo',load_bindings(self.root))]
        self.assertEqual(len(names),len(set(names)),names);self.assertIn('kb',names);self.assertIn('z-solo',names)

if __name__=='__main__':unittest.main()
