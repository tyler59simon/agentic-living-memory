"""New notes filed in PROJECT/TOPIC: the topic the writer names, the vote of similar notes, folders --unsorted and folder sort."""
import json
from pathlib import Path
from unittest.mock import patch

from core import note_folders, proposals
from core.mcp_server import _write_tools
from core.note_folders import project_folder, topic_of, topics, topics_line
from core.notes import change
from core.render import render
from core.runtime import protocol
from core.tag_taxonomy import load_tags
from test_note_folders import Folders

LIVE = 'project/living-memory'


class Topics(Folders):
    def setUp(self):
        super().setUp()
        path = self.root / 'tag_taxonomy.json'
        value = json.loads(path.read_text(encoding='utf-8')) if path.is_file() else None
        known = sorted(set(load_tags(self.root)) | {LIVE, 'project/hivemind'})
        if isinstance(value, dict) and isinstance(value.get('tags'), list):
            value['tags'] = known
        else:
            value = {'version': 1, 'tags': known}
        path.write_text(json.dumps(value), encoding='utf-8')
        self.assertIn(LIVE, load_tags(self.root))

    def save(self, title, summary, *argv, project='living-memory'):
        tags = ['--project', project] if project else []
        return self.ok('capture', '--allow-similar', '--title', title, '--summary', summary, '--tag', 'subject/project', '--tag', 'concern/decision', *tags, *argv)

    def filed(self, *argv, **kw):
        return self.at(self.save(*argv, **kw)['id'])[1]


class Capture(Topics):
    def test_the_named_topic_makes_the_folder(self):
        done = self.save('Rank fusion', 'Search fuses two rankings.', '--topic', 'search')
        self.assertEqual((done['folder'], self.at(done['id'])[:2]), ('living-memory/search', ('notes', 'living-memory/search')))
        self.assertNotIn('folder_hint', done)
        self.assertEqual(self.filed('Paint', 'The window paints twice.', '--topic', 'editor', project='hivemind'), 'hivemind/editor')
        self.assertEqual(self.filed('Laptop', 'The laptop has 16 GB.', '--topic', 'machine', project=None), 'machine')

    def test_a_topic_said_another_way_is_the_same_topic(self):
        self.save('Stop hook', 'The stop hook reminds.', '--topic', 'hooks')
        for said in ('Hook', 'HOOKS', 'hook'):
            with self.subTest(said=said):
                self.assertEqual(self.filed(f'{said} timing', f'Timing of {said}.', '--topic', said), 'living-memory/hooks')
        self.assertEqual(self.filed('Other', 'Another project.', '--topic', 'hook', project='hivemind'), 'hivemind/hook')

    def test_different_topics_stay_apart(self):
        for topic, other in (('TLS-1.3', 'TLS-1.2'), ('note search', 'search note'), ('plan a', 'plan b'), ('process', 'proces')):
            with self.subTest(topic=topic):
                self.assertEqual(note_folders._known(topic, {other}), topic)
        self.assertEqual(note_folders._known('Note Folders', {'note-folder'}), 'note-folder')

    def test_a_project_folder_spelled_another_way_is_still_the_project(self):
        self.save('Stop hook', 'The stop hook reminds.', '--folder', 'Living-Memory/hooks')
        self.assertEqual(self.filed('Start hook', 'The start hook briefs.', '--topic', 'hook'), 'Living-Memory/hooks')
        self.save('Loose end', 'Only in its project.', '--folder', 'Living-Memory')
        self.assertEqual([r['title'] for r in self.ok('folders', '--unsorted')['unsorted']], ['Loose end'])

    def test_notes_of_another_project_do_not_vote(self):
        for text in ('daily', 'weekly', 'monthly'):
            self.save(f'Backup snapshot rotation {text}', f'The backup snapshot rotation runs {text}.', '--folder', 'living-memory/backup', project='hivemind')
        self.assertEqual(self.filed('Backup snapshot rotation yearly', 'The backup snapshot rotation runs yearly.'), 'living-memory')

    def test_relative_links_follow_the_folder_alm_picks(self):
        target = Path(self.at(self.save('Target', 'The target.', '--folder', 'none')['id'])[2]['path'])
        link = f'See [target]({target.name.replace(" ", "%20")}).'
        for argv in (('--topic', 'search'), ()):
            with self.subTest(argv=argv):
                words = ('Pointer to it', *argv)
                first = self.save(words[0] + str(len(argv)), link, *argv)
                rel = '../' * (first['folder'].count('/') + 1)
                self.assertIn(f']({rel}{target.name.replace(" ", "%20")})', self.body(first['id']))
                again = self.save(words[0] + str(len(argv)), link, *argv)
                self.assertEqual((again['id'], again['status']), (first['id'], 'duplicate'))
        kept = self.save('Pointer in an exact folder', link, '--folder', 'auth')
        self.assertIn(link, self.body(kept['id']))

    def test_the_hint_can_be_run_as_it_is(self):
        done = self.save('Loose', 'A loose fact.')
        argv = done['folder_hint'].split('update ')[1].split(' (')[0].replace('PROJECT/TOPIC', 'living-memory/search').split()
        self.write(*argv)
        self.assertEqual(self.at(done['id'])[1], 'living-memory/search')

    def test_similar_notes_choose_the_topic(self):
        for i, text in enumerate(('daily', 'weekly', 'monthly')):
            self.save(f'Backup snapshot rotation {text}', f'The backup snapshot rotation runs {text}.', '--topic', 'backup')
        self.save('Editor caret', 'The caret lands on the wrong line.', '--topic', 'editor')
        done = self.save('Backup snapshot rotation yearly', 'The backup snapshot rotation runs yearly.')
        self.assertEqual(done['folder'], 'living-memory/backup')
        self.assertIn('similar', done['folder_hint'])
        other = self.save('Backup snapshot rotation elsewhere', 'The backup snapshot rotation of another project.', project='hivemind')
        self.assertEqual(other['folder'], 'hivemind')   # topics of one project never file a note of another

    def test_one_similar_note_is_no_majority(self):
        self.save('Backup snapshot rotation', 'The backup snapshot rotation runs daily.', '--topic', 'backup')
        done = self.save('Backup snapshot rotation yearly', 'The backup snapshot rotation runs yearly.')
        self.assertEqual(done['folder'], 'living-memory')
        self.assertIn('project folder', done['folder_hint'])

    def test_no_project_or_several_stay_out_of_project_folders(self):
        done = self.save('Loose', 'A loose fact.', project=None)
        self.assertEqual((self.at(done['id'])[1], 'folder' in done), ('', False))
        self.assertEqual(self.filed('Both', 'A fact about two.', '--project', 'hivemind'), '')
        self.assertEqual(project_folder(['project/con']), '')

    def test_the_writer_and_the_replaced_note_come_first(self):
        self.assertEqual(self.filed('Exact', 'An exact place.', '--folder', 'auth/tokens'), 'auth/tokens')
        self.assertEqual(self.filed('Top', 'Kept at the top.', '--folder', 'none'), '')
        old = self.save('Cache size', 'The cache holds 10.', '--folder', 'auth')
        self.assertEqual(self.filed('Cache size now', 'The cache holds 20.', '--supersedes', 'demo:' + old['id']), 'auth')
        flat = self.save('Queue size', 'The queue holds 10.', '--folder', 'none')
        self.assertEqual(self.filed('Queue size now', 'The queue holds 20.', '--supersedes', 'demo:' + flat['id'], '--topic', 'queue'), 'living-memory/queue')
        for bad in (['--topic', 'a', '--folder', 'b'], ['--topic', 'a/b'], ['--topic', '..']):
            with self.subTest(bad=bad):
                self.assertNotEqual(self.run_cli('capture', '--title', 'Bad', '--summary', 'Bad.', '--tag', 'subject/project', '--tag', 'concern/decision', *bad)[0], 0)

    def test_the_setting_turns_it_off(self):
        self.ok('config', 'set', 'auto_folders', 'false')
        self.assertEqual(self.filed('Plain', 'A plain fact.'), '')
        self.assertEqual(self.filed('Named', 'A named fact.', '--topic', 'search'), 'living-memory/search')

    def test_a_failed_lookup_still_saves_the_note(self):
        self.save('Stop hook', 'The stop hook reminds.', '--topic', 'hooks')
        with patch('core.search.search_domains', side_effect=OSError('no index')):
            self.assertEqual(note_folders.auto(self.root, 'demo', [LIVE], near=('Stop hook', 'It reminds.')), ('living-memory', 'project'))

    def test_a_retried_capture_with_carried_links_is_the_same_note(self):
        target = self.save('Target', 'The target.', '--folder', 'auth')
        name = self.at(target['id'])[2]['path']
        old = self.save('Pointer', 'It points.', '--link', f'[target](auth/{Path(name).name.replace(" ", "%20")})', '--folder', 'none')
        argv = ('Pointer two', 'It points again.', '--supersedes', 'demo:' + old['id'], '--idempotency-key', 'k-1')
        first = self.save(*argv)
        self.assertEqual(first['folder'], 'living-memory')
        again = self.save(*argv)
        self.assertEqual((again['id'], again['status']), (first['id'], 'existing'))

    def test_a_proposal_keeps_its_topic(self):
        self.prompt('s1')
        base = ('--session', 's1', '--summary', 'A staged note.', '--tag', 'subject/project', '--tag', 'concern/decision', '--project', 'living-memory')
        named = self.ok('propose', '--title', 'Staged', '--topic', 'search', *base)
        top = self.ok('propose', '--title', 'Kept at the top level', '--folder', 'none', *base)
        self.assertEqual(proposals.get(self.root, named['id'])['note']['topic'], 'search')
        self.assertEqual(self.at(self.ok('proposals', 'accept', named['id'], '--session', 's1')['id'])[1], 'living-memory/search')
        self.assertEqual(self.at(self.ok('proposals', 'accept', top['id'], '--session', 's1')['id'])[1], '')


class Shown(Topics):
    def test_session_start_lists_the_topics(self):
        self.assertIn('none yet', topics_line(self.root, 'demo'))
        self.save('Rank', 'Ranks.', '--topic', 'search')
        self.save('Rank two', 'Ranks twice.', '--topic', 'search')
        self.save('Caret', 'A caret.', '--topic', 'editor', project='hivemind')
        self.save('Laptop', 'A laptop.', '--topic', 'machine', project=None)
        self.assertEqual(topics(self.root, 'demo'), {'living-memory': {'search': 2}, 'hivemind': {'editor': 1}, '': {'machine': 1}})
        self.assertIn('{machine}; hivemind/{editor}; living-memory/{search}', protocol(self.root, 'demo', 'claude'))
        self.assertIn('topic', _write_tools()['capture']['schema']['properties'])


class Sort(Topics):
    def plan(self, value, *argv):
        path = self.base / 'plan.json'
        path.write_text(json.dumps(value), encoding='utf-8')
        return self.run_cli('folder', 'sort', '--payload-file', str(path), *argv)

    def test_preview_then_apply_then_undo(self):
        a = self.save('Rank fusion', 'Search fuses.', '--folder', 'none')
        b = self.save('Caret', 'The caret.', '--folder', 'none', project='hivemind')
        c = self.save('Brief', 'The brief.', '--folder', 'none')
        d = self.save('Done', 'Already filed.', '--topic', 'search')
        listed = self.ok('folders', '--unsorted')
        self.assertEqual([(r['title'], r['project']) for r in listed['unsorted']], [('Caret', 'hivemind'), ('Brief', 'living-memory'), ('Rank fusion', 'living-memory')])
        self.assertIn('Rank fusion', render(listed))
        dates = [self.at(n['id'])[2]['updated'] for n in (a, b, c)]
        refs = {r['title']: r['ref'] for r in listed['unsorted']}
        plan = {'Search': [refs['Rank fusion'], 'demo:' + d['id']], 'editor': [refs['Caret']], 'none': [refs['Brief']]}
        code, shown, err = self.plan(plan)
        self.assertEqual(code, 0, err)
        self.assertEqual((shown['applied'], shown['moves']), (False, 3))
        self.assertEqual([f['folder'] for f in shown['sorted']], ['hivemind/editor', 'living-memory', 'living-memory/search'])
        self.assertIn('living-memory/search', render(shown))
        self.assertEqual(self.at(a['id'])[1], '')
        self.assertNotEqual(self.plan(plan, '--apply')[0], 0)
        self.assertNotEqual(self.plan(plan, '--expected-revision', shown['revision'])[0], 0)
        code, done, err = self.plan(plan, '--apply', '--expected-revision', shown['revision'][:12])
        self.assertEqual(code, 0, err)
        self.assertEqual([self.at(n['id'])[1] for n in (a, b, c, d)], ['living-memory/search', 'hivemind/editor', 'living-memory', 'living-memory/search'])
        self.assertEqual([self.at(n['id'])[2]['updated'] for n in (a, b, c)], dates)
        self.assertEqual([r['title'] for r in self.ok('folders', '--unsorted')['unsorted']], ['Brief'])
        self.ok('undo', done['operation_id'])
        self.assertEqual([self.at(n['id'])[1] for n in (a, b, c)], ['', '', ''])

    def test_a_change_after_the_preview_refuses(self):
        a = self.save('Rank fusion', 'Search fuses.', '--folder', 'none')
        filed = self.save('Filed', 'Already there.', '--topic', 'search')
        plan = {'search': ['demo:' + a['id'], 'demo:' + filed['id']]}
        first = self.plan(plan)[1]['revision']
        self.write('demo:' + filed['id'], '--summary', 'Edited where it is.')
        self.assertNotEqual(self.plan(plan, '--apply', '--expected-revision', first)[0], 0)
        revision = self.plan(plan)[1]['revision']
        self.write('demo:' + a['id'], '--summary', 'Search fuses two lists.')
        code, _, err = self.plan(plan, '--apply', '--expected-revision', revision)
        self.assertNotEqual(code, 0)
        self.assertIn('stale_revision', err['error']['message'])

    def test_one_topic_spelled_two_ways_is_one_folder(self):
        a, b = self.save('One', 'First.', '--folder', 'none'), self.save('Two', 'Second.', '--folder', 'none')
        shown = self.plan({'hook': ['demo:' + a['id']], 'Hooks': ['demo:' + b['id']]})[1]
        self.assertEqual([(f['folder'], len(f['notes'])) for f in shown['sorted']], [('living-memory/hook', 2)])

    def test_bad_plans_write_nothing(self):
        a = self.save('One', 'First.', '--folder', 'none')
        ref = 'demo:' + a['id']
        gone = self.save('Gone', 'Archived.', '--folder', 'none')
        change(gone['id'], 'demo', 'archive', self.root)
        for bad in ([], {}, {'x': ref}, {'x': [ref, ref]}, {'a/b': [ref]}, {'x': ['demo:00000000']}, {'x': [ref[:9]]}, {'x': ['other:' + a['id']]}, {'x': ['demo:' + gone['id']]}):
            with self.subTest(bad=bad):
                self.assertNotEqual(self.plan(bad)[0], 0)
        self.assertEqual(self.at(a['id'])[1], '')

    def test_topic_names(self):
        self.assertEqual([topic_of(v) for v in (None, '', 'none', ' search ')], ['', '', '', 'search'])
        with self.assertRaises(ValueError):
            topic_of('a/b')
