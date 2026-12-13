"""Branch-aware notes (core/branches.py): a code-tied note written on a feature branch records that branch, sessions elsewhere read it
labelled and ranked a little lower, and housekeep clears the field once the branch reaches the default branch."""
import os, shutil, subprocess, unittest
from pathlib import Path
from unittest.mock import patch

from cli_case import JsonCli
from core import branches
from core.common import checkout_identity, default_branch, head_branch, load_bindings
from core.notes import find_note, promotion_cleaned
from core.repository import validate

GIT = shutil.which('git')
ORIGIN = 'https://github.com/acme/ledger.git'
IDENTITY = 'github.com/acme/ledger'


def git(repo, *args):
    env = {**os.environ, 'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@example.org', 'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@example.org'}
    return subprocess.run(['git', '-C', str(repo), *args], check=True, capture_output=True, env=env, text=True).stdout.strip()


def commit(repo, files, message='change'):
    for name, text in files.items():
        path = Path(repo) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
    git(repo, 'add', '-A')
    git(repo, 'commit', '-q', '-m', message)
    return git(repo, 'rev-parse', 'HEAD')


class Helpers(unittest.TestCase):
    """The git helpers read the .git files without running git."""
    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory(prefix='living-memory-branches-')
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name).resolve()

    def repo(self, name='r', origin=None):
        git_dir = self.base / name / '.git'
        (git_dir / 'refs' / 'heads').mkdir(parents=True)
        (git_dir / 'config').write_text('[core]\n' + (f'[remote "origin"]\n\turl = {origin}\n' if origin else ''), encoding='utf-8')
        (git_dir / 'HEAD').write_text('ref: refs/heads/main\n', encoding='utf-8')
        return self.base / name

    def test_head_branch_treats_the_reftable_placeholder_as_no_branch(self):
        repo = self.repo()
        self.assertEqual(head_branch(repo), 'main')
        (repo / '.git' / 'HEAD').write_text('ref: refs/heads/.invalid\n', encoding='utf-8')
        self.assertIsNone(head_branch(repo))

    def test_default_branch_falls_back_to_main_then_master(self):
        repo = self.repo()
        self.assertEqual(default_branch(repo), 'main')   # neither branch exists
        (repo / '.git' / 'refs' / 'heads' / 'master').write_text('a' * 40 + '\n', encoding='utf-8')
        self.assertEqual(default_branch(repo), 'master')
        (repo / '.git' / 'packed-refs').write_text('# pack-refs\n' + 'b' * 40 + ' refs/remotes/origin/main\n', encoding='utf-8')
        self.assertEqual(default_branch(repo), 'main')
        (repo / '.git' / 'refs' / 'remotes' / 'origin').mkdir(parents=True)
        (repo / '.git' / 'refs' / 'remotes' / 'origin' / 'HEAD').write_text('ref: refs/remotes/origin/trunk\n', encoding='utf-8')
        self.assertEqual(default_branch(repo), 'trunk')

    def test_a_repo_without_origin_has_a_local_identity_its_worktrees_share(self):
        repo = self.repo()
        wt_git = repo / '.git' / 'worktrees' / 'wt'
        wt_git.mkdir(parents=True)
        (wt_git / 'commondir').write_text('../..\n', encoding='utf-8')
        (wt_git / 'HEAD').write_text('ref: refs/heads/feat/x\n', encoding='utf-8')
        worktree = self.base / 'wt'
        worktree.mkdir()
        (worktree / '.git').write_text(f'gitdir: {wt_git.as_posix()}\n', encoding='utf-8')
        self.assertTrue(checkout_identity(repo).startswith('local:'))
        self.assertEqual(checkout_identity(worktree), checkout_identity(repo))
        self.assertEqual(head_branch(worktree), 'feat/x')
        self.assertEqual(head_branch(repo), 'main')
        self.assertEqual(checkout_identity(self.repo('o', ORIGIN)), IDENTITY)

    def test_branch_names_that_could_leave_the_refs_folder_are_refused(self):
        for name in ('feat/x', 'fix-1', 'user/topic.v2'):
            self.assertTrue(branches.valid_name(name), name)
        for name in ('', '../x', 'a..b', '/abs', 'a b', 'x/', 'C:\\x', 'x.lock', 'a' * 251, None):
            self.assertFalse(branches.valid_name(name), name)


@unittest.skipUnless(GIT, 'git is not installed')
class BranchCase(JsonCli):
    """A store whose project folder is a real git repo on main, with a feature branch feat/x."""
    def setUp(self):
        super().setUp()
        (self.root / 'tag_taxonomy.json').write_text('{"tags":["subject/project","subject/user","concern/architecture","concern/decision","concern/bug","concern/knowledge","concern/preference","concern/workflow","concern/constraint"]}')
        self.project = self.base / 'project'
        self.project.mkdir(exist_ok=True)
        git(self.project, 'init', '-q', '-b', 'main')
        git(self.project, 'config', 'commit.gpgsign', 'false')
        git(self.project, 'remote', 'add', 'origin', ORIGIN)
        self.base_commit = commit(self.project, {'core/a.py': 'a = 1\n', 'core/b.py': 'b = 1\n'}, 'base')
        git(self.project, 'checkout', '-q', '-b', 'feat/x')

    def capture(self, title, *extra, cwd=None, kind='bug'):
        out = self.ok('--cwd', str(cwd or self.project), 'capture', '--type', kind, '--title', title, '--summary', f'{title} is what this note says.', *extra)
        return out['id']

    def stored(self, note_id, domain='demo'):
        return find_note(note_id, domain, self.root)[1]

    def on(self, branch, repo=None):
        git(repo or self.project, 'checkout', '-q', branch)


class Recording(BranchCase):
    def test_a_bug_on_a_feature_branch_records_it_without_head_before_the_first_commit(self):
        note = self.stored(self.capture('Parser drops empty lines'))
        self.assertEqual(note['branch'], {'repo': IDENTITY, 'name': 'feat/x'})

    def test_head_is_recorded_once_the_branch_has_its_own_commits(self):
        tip = commit(self.project, {'core/a.py': 'a = 2\n'})
        note = self.stored(self.capture('Parser drops empty lines'))
        self.assertEqual(note['branch'], {'repo': IDENTITY, 'name': 'feat/x', 'head': tip})

    def test_what_records_no_branch(self):
        self.on('main')
        self.assertNotIn('branch', self.stored(self.capture('Written on main')))
        self.on('feat/x')
        self.assertNotIn('branch', self.stored(self.capture('A preference without files', kind='preference')))
        self.assertNotIn('branch', self.stored(self.capture('Told not to record', '--branch', 'none')))
        self.assertNotIn('branch', self.stored(self.capture('Codebase map', '--file', '.', kind='map')))
        git(self.project, 'checkout', '-q', '--detach')
        self.assertNotIn('branch', self.stored(self.capture('Written on a detached head')))

    def test_files_in_the_repo_or_auto_make_any_type_record_it(self):
        self.assertEqual(self.stored(self.capture('A preference about a file', '--file', 'core/a.py', kind='preference'))['branch']['name'], 'feat/x')
        self.assertEqual(self.stored(self.capture('A preference forced', '--branch', 'auto', kind='preference'))['branch']['name'], 'feat/x')

    def test_a_global_note_records_no_branch(self):
        out = self.ok('--cwd', str(self.project), 'capture', '--global', '--type', 'knowledge', '--title', 'A global fact', '--summary', 'It holds everywhere.', '--tag', 'subject/user')
        self.assertNotIn('branch', find_note(out['id'], out.get('domain') or '_global', self.root)[1])

    def test_a_worktree_records_its_own_branch_not_the_main_checkout_one(self):
        worktree = self.base / 'wt'
        git(self.project, 'worktree', 'add', '-q', '-b', 'feat/y', str(worktree))
        self.on('main')
        note = self.stored(self.capture('Seen in the worktree', '--file', 'core/a.py', cwd=worktree))
        self.assertEqual(note['branch']['name'], 'feat/y')

    def test_validation_and_promotion(self):
        note = self.stored(self.capture('Parser drops empty lines'))
        for bad in ({'repo': IDENTITY}, {'repo': IDENTITY, 'name': '../x'}, {'repo': '', 'name': 'x'}, {'repo': IDENTITY, 'name': 'x', 'head': 'zz'},
                    {'repo': IDENTITY, 'name': 'x', 'extra': 1}, 'feat/x'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate(dict(note, branch=bad), 'demo', self.root)
        self.assertNotIn('branch', promotion_cleaned(note))


class Updating(BranchCase):
    def test_a_rewrite_on_the_default_branch_clears_it_and_on_a_feature_branch_sets_it(self):
        ref = self.capture('Parser drops empty lines')
        self.on('main')
        rev = self.stored(ref)['revision']
        self.ok('--cwd', str(self.project), 'update', f'demo:{ref}', '--expected-revision', rev, '--summary', 'Checked on main: it still drops them.')
        self.assertNotIn('branch', self.stored(ref))
        self.on('feat/x')
        rev = self.stored(ref)['revision']
        self.ok('--cwd', str(self.project), 'update', f'demo:{ref}', '--expected-revision', rev, '--summary', 'On the branch it is fixed.')
        self.assertEqual(self.stored(ref)['branch']['name'], 'feat/x')

    def test_a_tag_edit_keeps_it_and_does_not_move_updated(self):
        ref = self.capture('Parser drops empty lines')
        self.on('main')
        before = self.stored(ref)
        self.ok('--cwd', str(self.project), 'update', f'demo:{ref}', '--expected-revision', before['revision'], '--add-tag', 'concern/workflow')
        after = self.stored(ref)
        self.assertEqual(after['branch'], before['branch'])
        self.assertEqual(after['updated'], before['updated'])

    def test_branch_none_clears_it_without_moving_updated(self):
        ref = self.capture('Parser drops empty lines')
        before = self.stored(ref)
        self.ok('--cwd', str(self.project), 'update', f'demo:{ref}', '--expected-revision', before['revision'], '--branch', 'none')
        after = self.stored(ref)
        self.assertNotIn('branch', after)
        self.assertEqual(after['updated'], before['updated'])

    def test_confirm_clears_on_the_default_branch_and_keeps_it_elsewhere(self):
        ref = self.capture('Parser drops empty lines')
        git(self.project, 'checkout', '-q', '-b', 'other')
        self.ok('--cwd', str(self.project), 'confirm', f'demo:{ref}', '--expected-revision', self.stored(ref)['revision'])
        self.assertEqual(self.stored(ref)['branch']['name'], 'feat/x')
        self.on('main')
        self.ok('--cwd', str(self.project), 'confirm', f'demo:{ref}', '--expected-revision', self.stored(ref)['revision'])
        self.assertNotIn('branch', self.stored(ref))


def no_git(*args, **kwargs):
    raise AssertionError('a hook ran a process: ' + repr(args[0] if args else kwargs))


class Showing(BranchCase):
    """Readers on another branch see the label; the note's own branch sees none. Hooks read ref files only."""
    def setUp(self):
        super().setUp()
        self.ref = self.capture('Ledger rounding bug in invoice totals', '--file', 'core/a.py')
        self.on('main')

    def search(self, query='ledger rounding invoice totals'):
        return self.ok('--cwd', str(self.project), 'search', query)['results']

    def hit(self, hits):
        return next(h for h in hits if h['id'] == self.ref)

    def test_search_labels_an_open_branch_and_the_branch_itself_sees_none(self):
        hit = self.hit(self.search())
        self.assertEqual(hit['branchState'], 'open')
        self.assertTrue(hit['snippet'].startswith('ON BRANCH feat/x (not merged): '), hit['snippet'])
        self.on('feat/x')
        hit = self.hit(self.search())
        self.assertEqual(hit['branchState'], 'here')
        self.assertNotIn('branchMark', hit)

    def test_a_deleted_branch_reads_gone_and_a_repo_without_a_checkout_reads_unknown(self):
        git(self.project, 'branch', '-D', 'feat/x')
        self.assertTrue(self.hit(self.search())['snippet'].startswith('BRANCH feat/x GONE (merged or abandoned?): '))
        rev = self.stored(self.ref)['revision']
        from core.notes import change
        change(self.ref, 'demo', 'update', self.root, rev, branch={'repo': 'github.com/acme/elsewhere', 'name': 'feat/z'})
        hit = self.hit(self.search())
        self.assertEqual(hit['branchState'], 'unknown')
        self.assertTrue(hit['snippet'].startswith('ON BRANCH feat/z: '))

    def test_read_names_the_state(self):
        out = self.ok('--cwd', str(self.project), 'read', f'demo:{self.ref}')
        self.assertEqual(out['branch_state'], 'open')
        self.assertEqual(out['branch_label'], 'ON BRANCH feat/x (not merged)')
        from core.render import render
        self.assertIn('ON BRANCH feat/x (not merged)', render(out))

    def test_an_open_branch_scores_lower_but_stays_in_the_results(self):
        from core.search import search_domains
        plain = self.hit(search_domains('ledger rounding invoice totals', ['demo'], 10, self.root))
        view = branches.View(str(self.project), self.root)
        with patch('subprocess.run', no_git):
            seen = self.hit(search_domains('ledger rounding invoice totals', ['demo'], 10, self.root, view=view))
        self.assertAlmostEqual(seen['score'], plain['score'] * branches.BRANCH_FACTOR)

    def test_the_prompt_hook_labels_the_note_without_running_git(self):
        from core.prompt_context import context
        with patch('subprocess.run', no_git):
            text, ids, _ = context(str(self.project), 'why are the ledger invoice totals rounding wrong', self.root)
        self.assertIn(f'demo:{self.ref}', ids)
        self.assertIn('ON BRANCH feat/x (not merged): ', text)

    def test_file_hints_carry_the_label(self):
        from core.runtime import file_hints
        with patch('subprocess.run', no_git):
            text, _ = file_hints(['core/a.py'], {}, self.root, 'demo', load_bindings(self.root), cwd=str(self.project))
        self.assertIn('ON BRANCH feat/x (not merged): ', text)

    def test_session_start_lists_an_open_branch_decision_with_its_label_and_never_as_guidance(self):
        self.on('feat/x')
        decision = self.capture('Invoices round half to even', kind='decision')
        self.on('main')
        from core.session_start import build_context
        with patch('subprocess.run', no_git):
            text, guided, _ = build_context(str(self.project), self.root)
        line = next(l for l in text.splitlines() if decision[:8] in l)
        self.assertIn('ON BRANCH feat/x (not merged): Invoices round half to even', line)
        self.assertNotIn(f'demo:{decision}', guided)


class Landing(BranchCase):
    """housekeep clears the field once the branch reached the default branch, by a merge or a squash merge."""
    def note_on_branch(self):
        commit(self.project, {'core/a.py': 'a = 2\n'}, 'fix a')
        ref = self.capture('Ledger rounding bug in invoice totals', '--file', 'core/a.py')
        self.assertIn('head', self.stored(ref)['branch'])
        return ref

    def test_a_merge_clears_it_journaled_undoable_and_without_moving_updated(self):
        ref = self.note_on_branch()
        before = self.stored(ref)
        self.on('main')
        git(self.project, 'merge', '-q', '--no-ff', '-m', 'merge', 'feat/x')
        self.assertEqual(branches.auto_land(self.root), [f'demo:{ref[:8]}'])
        after = self.stored(ref)
        self.assertNotIn('branch', after)
        self.assertEqual(after['updated'], before['updated'])
        from core import governance
        governance.undo(self.root, governance.history(self.root, limit=1)[0]['operation_id'])
        self.assertEqual(self.stored(ref)['branch'], before['branch'])

    def test_a_squash_merge_that_left_the_files_as_the_branch_had_them_clears_it(self):
        ref = self.note_on_branch()
        self.on('main')
        git(self.project, 'merge', '-q', '--squash', 'feat/x')
        git(self.project, 'commit', '-q', '-m', 'squashed')
        self.assertEqual(branches.auto_land(self.root), [f'demo:{ref[:8]}'])
        self.assertNotIn('branch', self.stored(ref))

    def test_an_abandoned_branch_is_left_for_review_and_git_answers_are_cached(self):
        ref = self.note_on_branch()
        self.on('main')
        commit(self.project, {'core/a.py': 'a = 3\n'}, 'main went its own way')
        git(self.project, 'branch', '-D', 'feat/x')
        self.assertEqual(branches.auto_land(self.root), [])
        self.assertEqual(self.stored(ref)['branch']['name'], 'feat/x')
        with patch('subprocess.run', no_git):
            self.assertEqual(branches.auto_land(self.root), [])   # every question was answered before: no git process
        out = self.ok('--cwd', str(self.project), 'review', '--kind', 'branch')
        row = next(r for r in out['notes'] if r['ref'] == f'demo:{ref}')
        self.assertIn('branch feat/x is gone', row['reason'])

    def test_an_open_unmerged_branch_is_kept_and_not_listed_for_review(self):
        ref = self.note_on_branch()
        self.on('main')
        self.assertEqual(branches.auto_land(self.root), [])
        out = self.ok('--cwd', str(self.project), 'review', '--kind', 'branch')
        self.assertNotIn(f'demo:{ref}', [r['ref'] for r in out['notes']])

    def test_housekeep_runs_it_once_a_day(self):
        from core import runtime
        ref = self.note_on_branch()
        self.on('main')
        git(self.project, 'merge', '-q', '--no-ff', '-m', 'merge', 'feat/x')
        self.assertEqual(runtime.housekeep(self.root)['landed'], [f'demo:{ref[:8]}'])
        self.assertFalse(branches.land_due(self.root))
        self.assertIsNone(runtime.housekeep(self.root)['landed'])


if __name__ == '__main__':
    unittest.main()
