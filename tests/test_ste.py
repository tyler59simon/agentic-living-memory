"""The ste: checks based on the ASD-STE100 rules (core/ste.py) and the ste_dictionary word list."""
import json
import unittest
from pathlib import Path

from test_core import StoreFixture
from core.notes import capture
from core.ste import is_command, load_dictionary, ste_warnings
from core.style import style_warnings


def rules(note, dictionary=None):
    return ' | '.join(ste_warnings(note, dictionary))


def runbook(steps):
    return {'type': 'runbook', 'title': 'Rebuild the index', 'body': 'Rebuild the index after a crash.\n\n## Steps\n' + steps}


class Checks(unittest.TestCase):
    def test_a_note_that_follows_the_rules_gets_no_ste_lines(self):
        body = ('The hook refuses a write when the lock is held.\n\n## Steps\n1. Stop the watcher.\n2. Run `alm search --rebuild`.\n'
                '3. If the lock is held, wait one minute.\n\n## When not to use it\nDo not use it on a live store.\n\n'
                '> **Warning:** Back up the store first. A crash can break the index.')
        self.assertEqual(ste_warnings({'type': 'runbook', 'title': 'T', 'body': body}), [])
        self.assertEqual(ste_warnings({'type': 'knowledge', 'title': 'T', 'body': 'The cache is rebuilt from the notes. Settings live in bindings.json.'}), [])

    def test_a_long_step_and_a_long_descriptive_sentence(self):
        step = '1. Open the log file in the folder of the store and read each line that the last rebuild wrote for the domain you rebuilt.\n'
        self.assertIn('words; write a procedural sentence in 20 words or fewer', rules(runbook(step)))
        long = ' '.join(['word'] * 26) + '.'
        self.assertIn('has 26 words; write a descriptive sentence in 25', rules({'type': 'knowledge', 'title': 'T', 'body': long}))
        self.assertNotIn('descriptive', rules({'type': 'knowledge', 'title': 'T', 'body': ' '.join(['word'] * 25) + '.'}))

    def test_one_instruction_per_step(self):
        for step in ('1. Stop the watcher. Remove the lock file.\n', '1. Stop the watcher and then remove the lock file.\n',
                     '1. Stop the watcher, then remove the lock file.\n', '1. Stop the watcher; remove the lock file.\n'):
            with self.subTest(step):
                self.assertIn('more than one instruction', rules(runbook(step)))
        self.assertNotIn('more than one instruction', rules(runbook('1. Stop the watcher. The watcher holds the lock.\n')))

    def test_a_step_starts_with_the_verb(self):
        self.assertIn('does not start with a command', rules(runbook('1. The watcher must be stopped first.\n')))
        self.assertIn('does not start with a command', rules(runbook('1. Runs the rebuild.\n')))
        self.assertNotIn('does not start with a command', rules(runbook('1. If the lock is held, wait one minute.\n')))
        self.assertNotIn('does not start with a command', rules(runbook('1. `alm doctor` prints the state.\n')))
        self.assertEqual([is_command(s) for s in ('Run it.', 'Access the file.', 'Runs it.', 'Running it.', 'You run it.')],
                         [True, True, False, False, False])

    def test_passive_steps(self):
        self.assertIn('the step uses the passive ("is removed")', rules(runbook('1. Make sure the lock is removed.\n')))
        self.assertNotIn('passive', rules(runbook('1. Check that the folder is open.\n')))

    def test_numbered_lists_are_steps_only_in_runbooks_and_procedure_sections(self):
        listed = '## Options\n1. The cache is rebuilt.\n'
        self.assertNotIn('step', rules({'type': 'knowledge', 'title': 'T', 'body': 'Two options.\n\n' + listed}))
        self.assertIn('does not start with a command', rules({'type': 'knowledge', 'title': 'T', 'body': 'Setup.\n\n## How to set up\n1. The cache is rebuilt.\n'}))
        self.assertNotIn('step', rules({'type': 'runbook', 'title': 'T', 'body': 'X.\n\n## Open questions\n1. Who owns the lock?\n'}))
        self.assertNotIn('step', rules(runbook('1. In the store folder:\n   - Remove the lock.\n')))

    def test_paragraph_length(self):
        seven = ' '.join(f'Fact {n} is true.' for n in range(7))
        self.assertIn('a paragraph has 7 sentences', rules({'type': 'knowledge', 'title': 'T', 'body': seven}))
        self.assertNotIn('paragraph', rules({'type': 'knowledge', 'title': 'T', 'body': seven.replace('Fact 3 is true. ', 'Fact 3 is true.\n\n')}))

    def test_ing_verb_forms(self):
        for text in ('The hook is running now.', 'Running the rebuild takes a minute.', 'The hook stops, leaving the lock.'):
            with self.subTest(text):
                self.assertIn('uses an -ing verb form', rules({'type': 'knowledge', 'title': 'T', 'body': text}))
        for text in ('Nothing changes during a rebuild.', 'Settings live in bindings.json.', 'The string is empty.', 'Living Memory keeps notes.'):
            with self.subTest(text):
                self.assertNotIn('-ing', rules({'type': 'knowledge', 'title': 'T', 'body': text}))

    def test_a_warning_starts_with_a_command(self):
        self.assertIn('the warning "The store can break." does not start with a command',
                      rules({'type': 'knowledge', 'title': 'T', 'body': 'X.\n\n> **Warning:** The store can break.'}))
        self.assertNotIn('warning', rules({'type': 'knowledge', 'title': 'T', 'body': 'X.\n\nCaution: Stop the hook first.'}))

    def test_code_tables_and_references_are_left_out(self):
        body = ('Run the check.\n\n## How it runs\n```text\n' + ' '.join(['word'] * 40) + '\n```\n\n| A | B |\n|---|---|\n| '
                + ' '.join(['cell'] * 30) + ' | x |\n\n## References\n- ' + ' '.join(['link'] * 30))
        self.assertEqual(ste_warnings({'type': 'knowledge', 'title': 'T', 'body': body}), [])

    def test_codex_review_cases(self):   # 2026-12-12 Codex review A1 to A7
        from core.restructure import needs_restructure
        self.assertFalse(needs_restructure({'type': 'knowledge', 'title': 'T', 'body': 'A heading is useful. ' + ' '.join(['word'] * 30) + '.'}))
        self.assertIn('more than one instruction', rules(runbook('1. Stop the service.\n   Remove the cache.\n')))   # a wrapped step
        self.assertIn('procedural sentence in 20 words or fewer',
                      rules(runbook('1. Open the log file in the folder of the store\n   and read each line that the last rebuild wrote for the domain.\n')))
        self.assertEqual(rules(runbook('1. **Run** the tests.\n')), '')   # bold that is not a label keeps its words
        self.assertIn('uses an -ing verb form', rules({'type': 'knowledge', 'title': 'T', 'body': 'Using the cache saves time.'}))
        self.assertIn('"is using"', rules({'type': 'knowledge', 'title': 'T', 'body': 'The CLI is using the cache.'}))
        self.assertEqual(rules({'type': 'knowledge', 'title': 'T', 'body': 'The default is Living Memory.'}), '')
        self.assertEqual(rules(runbook('1. If the file exists, then delete it.\n')), '')
        self.assertEqual(rules(runbook('1. Open the file, e.g. README.md.\n2. Open the log, i.e. `run.log`.\n')), '')
        self.assertEqual(rules(runbook('1. Ping the server.\n2. Proceed to the next step.\n')), '')

    def test_one_message_per_rule(self):
        long = ' '.join(['word'] * 30) + '.'
        found = ste_warnings({'type': 'knowledge', 'title': 'T', 'body': long + ' ' + long})
        self.assertEqual(len([w for w in found if 'descriptive' in w]), 1)


class Dictionary(StoreFixture):
    def words(self, text):
        path = self.base / 'ste-words.txt'
        path.write_text(text, encoding='utf-8')
        return path

    def test_words_not_on_the_list_are_named_with_their_approved_word(self):
        words = load_dictionary(self.words('# approved\nthe\nhook\nstops\na\nwrite\n\nutilize\tuse\n'))
        found = rules({'type': 'knowledge', 'title': 'T', 'body': 'The hook stops a write. The hook utilize a lock-file. The Codex hook stops.'}, words)
        self.assertEqual(found, 'ste: words not on the STE word list: "utilize" (use "use"), "lock-file"; use an approved word, '
                                'or add a technical name to the list')   # "Codex" inside a sentence is a name
        # The first word of a sentence is checked in lower case, so a name that starts a sentence is checked as a word.
        self.assertIn('"codex"', rules({'type': 'knowledge', 'title': 'T', 'body': 'Codex stops.'}, load_dictionary(self.words('stops\n'))))

    def test_at_most_five_words_are_quoted(self):
        words = load_dictionary(self.words('the\n'))
        found = rules({'type': 'knowledge', 'title': 'T', 'body': 'The one two three four five six seven.'}, words)
        self.assertIn('and 2 more', found)

    def test_the_store_setting_names_the_list_and_capture_reports_it(self):
        path = self.words('the\nhook\nstops\n')
        bindings = json.loads((self.root / 'bindings.json').read_text(encoding='utf-8'))
        bindings['ste_dictionary'] = str(path)
        (self.root / 'bindings.json').write_text(json.dumps(bindings), encoding='utf-8')
        result = capture('Hook', 'The hook stops quickly.', ['subject/project', 'concern/architecture'], 'demo', self.root)
        self.assertTrue(any('"quickly"' in w for w in result['quality_warnings']), result['quality_warnings'])
        self.assertFalse(any('STE word list' in w for w in style_warnings({'type': 'knowledge', 'title': 'T', 'body': 'Quickly.'})))

    def test_an_unreadable_list_gives_one_message(self):
        found = rules({'type': 'knowledge', 'title': 'T', 'body': 'The hook stops.'}, load_dictionary(self.base / 'gone.txt'))
        self.assertIn('cannot be read (ste_dictionary setting)', found)

    def test_a_bad_path_or_file_never_stops_a_write(self):   # Codex review D1, D2
        for path in ('bad\0name.txt', str(self.base)):
            with self.subTest(path=path):
                self.assertTrue(load_dictionary(path).startswith('missing:'))
        big = self.base / 'big.txt'
        big.write_bytes(b'a\n' * (3 * 1024 * 1024))
        self.assertTrue(load_dictionary(big).startswith('missing:'))

    def test_a_replaced_file_with_the_same_time_is_read_again(self):   # Codex review D3
        import os
        path = self.words('the\n')
        stamp = os.stat(path).st_mtime_ns
        self.assertNotIn('hook', load_dictionary(path)[0])
        path.write_text('the\nhook\n', encoding='utf-8')
        os.utime(path, ns=(stamp, stamp))
        self.assertIn('hook', load_dictionary(path)[0])

    def test_a_changed_file_is_read_again(self):
        path = self.words('the\n')
        self.assertNotIn('hook', load_dictionary(path)[0])
        path.write_text('the\nhook\n', encoding='utf-8')
        import os
        os.utime(path, ns=(1, 10 ** 18))
        self.assertIn('hook', load_dictionary(path)[0])


if __name__ == '__main__':
    unittest.main()
