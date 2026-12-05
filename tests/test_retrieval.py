"""Prompt retrieval relevance, session context, capture ergonomics and screening."""
import io
import json
import sys
from contextlib import redirect_stdout
from unittest.mock import patch

from test_core import StoreFixture
from core import runtime, session_start
from revision_fill import main as cli
from core.init_domain import init_domain
from core.notes import capture, similar_title, title_similarity, find_note
from core.repository import find_secret
from core.search import search_domain, search_domains, snippet, relevance_gate

TAGS = ['subject/project', 'concern/decision']


class Retrieval(StoreFixture):
    def prompt(self, text, session='s'):
        payload = {'cwd': str(self.base / 'project'), 'session_id': session, 'prompt': text}
        return runtime.process('claude', 'user-prompt', payload, self.root)['context']

    def test_plurals_and_conversational_filler_still_match(self):
        self.note('Webcam diagnosis', 'Camera driver is the inbox one.')
        self.assertIn('Webcam diagnosis', self.prompt('webcams', 'a'))
        self.assertIn('Webcam diagnosis', self.prompt('how is the webcam issue going', 'b'))

    def test_hit_lines_show_type_date_and_reference(self):
        n = capture('Build pipeline status', 'Green on main.', TAGS, 'demo', self.root, type='status')
        line = self.prompt('build pipeline').splitlines()[2]
        self.assertTrue(line.startswith('- [STATUS 20'), line)
        self.assertIn('demo:' + n['id'][:8] + ' ', line)

    def test_similar_plan_titles_rank_by_relevance_not_date(self):
        # Two shared title words do not make the newer plan a replacement for the older one.
        auth = capture('Payment API authentication', 'Rotate the signing tokens for payment authentication.', TAGS, 'demo', self.root, type='plan')
        capture('Payment API pagination', 'Cursor pagination for the payment list endpoint.', TAGS, 'demo', self.root, type='plan')
        hits = search_domain('payment api authentication tokens', 'demo', 5, self.root)
        self.assertEqual(hits[0]['id'], auth['id'])

    def test_notes_are_injected_once_per_session(self):
        self.note()
        self.assertIn('Cache', self.prompt('how is the cache rebuilt'))
        self.assertNotIn('Cache', self.prompt('the cache again'))
        self.assertIn('Cache', self.prompt('how is the cache rebuilt', 'other-session'))
        runtime.process('claude', 'session-start', {'cwd': str(self.base / 'project'), 'session_id': 's'}, self.root)
        self.assertIn('Cache', self.prompt('the cache again'))  # new or compacted context

    def test_harness_messages_are_not_searched(self):
        self.note()
        self.assertNotIn('Cache', self.prompt('<agent-message from="x">The cache report</agent-message>'))
        self.assertNotIn('Cache', self.prompt('[SYSTEM NOTIFICATION - NOT USER INPUT] cache task finished'))

    def test_long_prompts_keep_the_question_at_the_end(self):
        self.note('Deployment checklist', 'Run migrations before switching traffic.')
        pasted = ' '.join(f'logline{i}' for i in range(60))
        self.assertIn('Deployment checklist', self.prompt(pasted + ' what is our deployment checklist'))

    def test_parent_domain_notes_are_found_from_a_nested_project(self):
        init_domain('child', [str(self.base / 'project' / 'child')], self.root)
        self.note('Webcam conclusion', 'Likely hardware.')
        payload = {'cwd': str(self.base / 'project' / 'child'), 'session_id': 'c', 'prompt': 'webcam conclusion'}
        self.assertIn('Webcam conclusion', runtime.process('claude', 'user-prompt', payload, self.root)['context'])
        self.assertEqual(runtime.parent_domains('child', json.loads((self.root / 'bindings.json').read_text())), ['demo'])

    def test_no_match_offers_domain_titles_once_when_no_global_domain(self):
        self.note('Webcam conclusion', 'Likely hardware.')
        first = self.prompt('weather forecast tomorrow')
        self.assertIn('Recent titles in this domain', first)
        self.assertIn('Webcam conclusion', first)
        self.assertNotIn('No lexical match', self.prompt('holiday travel plans'))  # once per session
        self.assertNotIn('No lexical match', self.prompt('continue', 'one-word'))  # one term is not a question

    def test_no_match_prefers_global_titles_when_a_global_domain_exists(self):
        init_domain('_global', [str(self.base / 'elsewhere')], self.root)
        capture('Prefer concise answers', 'Keep replies short.', TAGS, '_global', self.root, type='preference')
        self.note('Webcam conclusion', 'Likely hardware.')
        context = self.prompt('weather forecast tomorrow')
        self.assertIn('Global titles', context)
        self.assertIn('Prefer concise answers', context)
        self.assertNotIn('Webcam conclusion', context)

    def test_doctor_warns_about_missing_scope_domains(self):
        def warnings():
            out = io.StringIO()
            with redirect_stdout(out):
                cli(['--root', str(self.root), 'doctor', '--cwd', str(self.base / 'project')])
            return json.loads(out.getvalue())['warnings']
        # _global's folder is created by the first `capture --global`, so its absence is expected.
        self.assertFalse(any('global_domains' in w for w in warnings()))
        config = json.loads((self.root / 'bindings.json').read_text());config['search_scope']['global_domains'] = ['shared']
        (self.root / 'bindings.json').write_text(json.dumps(config))
        self.assertTrue(any("global_domains names 'shared'" in w and 'migrate --schema' in w for w in warnings()))

    def test_snippets_respect_word_boundaries(self):
        body = ('filler words here ' * 40) + 'the important latest result is here ' + ('more filler text ' * 40)
        text = snippet(body, ['important'], 120)
        self.assertIn('important', text)
        self.assertTrue(text.startswith('… '))
        inner = text.strip('… ').split(' ')
        self.assertTrue(all(word in body.split() for word in inner))

    # Phase 5 (2026-12-04): a snippet must not cut a rejected option loose from what says it was rejected.
    FILLER = ' '.join(f'Context sentence {i} about the checkout service, its queue, the ledger and the billing team.' for i in range(12))
    DECISION = ('Payments run synchronously inside the checkout request.\n\n## Context\n' + FILLER + '\n\n## Alternatives considered\n'
                '- Asynchronous processing for payments through the job queue: rejected, because retries could double-charge a customer card.\n'
                '- Batch settlement at night: rejected, too slow for refunds.')

    def test_a_snippet_in_a_section_names_the_section_and_keeps_the_whole_sentence(self):
        text = snippet(self.DECISION, ['asynchronous', 'processing', 'payments', 'job', 'queue'])
        self.assertTrue(text.startswith('… § Alternatives considered: Asynchronous processing for payments'), text)
        self.assertIn('rejected, because retries could double-charge', text)

    def test_different_query_words_beat_a_word_repeated_in_filler(self):
        text = snippet(self.DECISION, ['job', 'queue', 'retries'])
        self.assertIn('§ Alternatives considered: Asynchronous processing', text)
        self.assertNotIn('Context sentence', text)

    def test_a_snippet_starts_at_the_sentence_that_holds_the_match(self):
        body = ('Opening line of the note. ' * 30) + 'The cache uses LRU eviction with a cap. ' + ('Closing words here. ' * 30)
        text = snippet(body, ['eviction'], 120)
        self.assertTrue(text.startswith('… The cache uses LRU eviction'), text)

    def test_a_snippet_from_the_start_or_of_a_short_note_has_no_heading(self):
        self.assertEqual(snippet('Short body.\n\n## Why\nBecause.', ['because']), 'Short body. Because.')
        self.assertFalse(snippet(self.DECISION, [], 120).startswith('…'))

    def test_each_section_in_a_snippet_keeps_its_own_heading(self):
        body = ('Deploys use the pipeline. ' * 20 + '\n\n## Alternatives considered\nManual deployment was rejected.\n\n'
                '## Details\nAutomation is the approved approach for production.')
        text = snippet(body, ['manual', 'deployment', 'automation'])
        self.assertIn('§ Alternatives considered: Manual deployment was rejected. § Details: Automation is the approved', text)

    def test_snapping_to_the_sentence_start_keeps_every_word_that_won(self):
        body = 'Intro. ' * 40 + 'Start ' + 'pad ' * 50 + 'alpha ' + 'pad ' * 75 + 'omega end. ' + 'Tail. ' * 60
        text = snippet(body, ['alpha', 'omega'])
        self.assertIn('alpha', text);self.assertIn('omega', text)
        self.assertLessEqual(len(text), 450 + 4)

    def test_a_heading_inside_a_fenced_example_is_not_a_section(self):
        body = ('Intro text. ' * 30 + '\n\n## Why\nAn example:\n```\n## Alternatives considered\nnot real\n```\n'
                + 'Use the approved retry policy for uploads. ' + 'More text. ' * 30)
        text = snippet(body, ['approved', 'retry', 'policy'])
        self.assertIn('§ Why:', text);self.assertNotIn('§ Alternatives considered', text)

    def test_a_long_heading_is_shortened_and_counts_toward_the_width(self):
        body = 'Intro text. ' * 40 + '\n\n## ' + 'Very long heading words ' * 10 + '\nThe cache eviction rule is LRU. ' + 'More. ' * 80
        text = snippet(body, ['eviction'], 200)
        self.assertIn('eviction', text);self.assertLessEqual(len(text), 200 + 4)
        self.assertIn('…: ', text)

    def test_a_long_repetitive_note_stays_quick(self):
        import time
        body = 'queue ' * 6000 + 'payment queue retries. ' + 'filler ' * 100
        started = time.perf_counter();snippet(body, ['queue', 'payment', 'retries'])
        self.assertLess(time.perf_counter() - started, 1.5)


class SessionContext(StoreFixture):
    def start(self):
        payload = {'cwd': str(self.base / 'project'), 'session_id': 'sess'}
        return runtime.process('claude', 'session-start', payload, self.root)['context']

    def test_protocol_lists_tags_and_session_and_stays_small(self):
        for i in range(6):
            capture(f'Decision {i} about caching', 'x' * 600, TAGS, 'demo', self.root, type='decision', allow_similar=True)
        text = self.start()
        self.assertIn('concern/{architecture,decision}', text)
        self.assertIn('--session sess', text)
        self.assertNotIn('--subject project --concern knowledge', text)
        # Measure the protocol, not this machine's paths: the store, the interpreter and the script all appear
        # in the command line, and a longer checkout or Python path must not decide whether this passes.
        for path in (str(self.root), sys.executable, str(runtime.SCRIPT)):
            text = text.replace(path, '')
        self.assertLess(len(text), 5440)   # the fallback injects the whole protocol; the user-brief, review and log sentences grew it by ~250 characters, the Save rule by ~280 characters, the project-brief sentence by ~225, the ask sentence and usage line by ~120, the several-questions sentence by ~75, the writing rule and per-type sections by ~590, and the found-yourself sentence by ~220, and the maintenance exception by ~140

    def test_a_user_brief_keeps_the_fallback_context_inside_the_cap(self):
        for i in range(6):
            capture(f'Decision {i} about caching', 'x' * 600, TAGS, 'demo', self.root, type='decision', allow_similar=True)
        capture('User brief', 'A terse developer on Windows.\n\n## Details\n- **Working style:** ' + 'Short answers first, ask before large refactors. ' * 30 + '\n- **Current focus:** The user brief.',
                ['subject/project', 'concern/decision'], '_global', self.root, type='brief')
        text = self.start()
        self.assertIn('User brief', text)
        body = text.split('Living Memory session=sess\n', 1)[1]
        # The fallback rules are outside BUDGET (INST-9), so the body gets the normal budget, and the whole context stays inside HARD_CAP.
        self.assertLessEqual(len(body), session_start.BUDGET)
        self.assertGreater(len(body), session_start.MIN_BUDGET)
        self.assertLessEqual(len(text), session_start.HARD_CAP)

    def test_guidance_notes_come_first(self):
        capture('Prefer small commits', 'Keep commits small.', TAGS, 'demo', self.root, type='preference')
        for i in range(3):
            capture(f'Status {i}', f'Progress {i}.', TAGS, 'demo', self.root, type='status', allow_similar=True)
        lines = [l for l in self.start().splitlines() if l.startswith('- [')]
        self.assertTrue(lines[0].startswith('- [PREFERENCE'), lines)

    def test_root_is_omitted_for_the_configured_store(self):
        with patch('core.runtime._configured_root', return_value=self.root.resolve()):
            self.assertNotIn('--root', runtime.command(self.root, 'demo'))
        self.assertIn('--root', runtime.command(self.root, 'demo'))


class CaptureErgonomics(StoreFixture):
    def cmd(self, rest):
        return f'"{sys.executable}" "{runtime.SCRIPT}" --root "{self.root}" --domain demo {rest}'

    def test_single_quoted_text_may_contain_shell_characters(self):
        allowed = self.cmd("capture --session s --type decision --subject project --concern decision 'A -> B' 'Uses $HOME | grep; x & y\nline two'")
        self.assertEqual(runtime.memory_subcommand(allowed), 'capture')
        self.assertEqual(runtime.memory_subcommand('& ' + self.cmd("capture 'It''s fine' 'ok'")), 'capture')
        for unsafe in ('capture "uses $HOME" body', "capture 'a' 'b'; rm -rf x", 'capture `whoami` body', "capture 'a' 'b' | tee x"):
            with self.subTest(unsafe=unsafe):
                self.assertIsNone(runtime.memory_subcommand(self.cmd(unsafe)))

    def test_turn_defaults_to_the_latest_prompt(self):
        runtime.process('claude', 'user-prompt', {'cwd': str(self.base / 'project'), 'session_id': 'sx', 'turn_id': 't-42', 'prompt': 'hi'}, self.root)
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(cli(['--root', str(self.root), '--domain', 'demo', 'capture', '--session', 'sx', '--type', 'decision',
                                  '--subject', 'project', '--concern', 'decision', 'Use WAL mode', 'SQLite WAL mode for the index.']), 0)
        from core.capture import status
        self.assertTrue(status('sx', 't-42', self.root))
        with redirect_stdout(io.StringIO()):
            self.assertEqual(cli(['--root', str(self.root), 'capture-finalize', '--session', 'sx']), 0)

    def test_near_miss_titles_are_warned_not_rejected(self):
        capture('Hook timeout settings', 'Fifteen seconds.', TAGS, 'demo', self.root)
        result = capture('Hook timeout for Codex sessions', 'Thirty seconds.', TAGS, 'demo', self.root)
        self.assertEqual(result['status'], 'created')
        self.assertEqual(len(result.get('similar', [])), 1)

    def test_duplicate_titles(self):
        self.assertGreaterEqual(title_similarity('Hook latency baseline', 'Hook latency baseline measured'), 0.8)
        self.assertGreaterEqual(title_similarity('Hook timeout', 'Hook timeouts'), 0.8)
        self.assertLess(title_similarity('How we deploy', 'Why we deploy'), 0.8)
        self.assertLess(title_similarity('Parallel 0', 'Parallel 1'), 0.8)


class SecretScreening(StoreFixture):
    def test_real_credentials_are_caught(self):
        for text in ('DB_PASSWORD=hunter2hunter2', 'aws_secret_access_key = Zr8pQ2vLx9TmW4yNb7KcHs1Fd6GjA3uE5oRi0Ytq',
                     'client_secret: 8f3k2m9x7q1w', 'sk_live_51HxxxxABCDEF0123456789', 'Authorization: Bearer abcdefghijklmnopqrstuvwxyz012345',
                     'glpat-abcdefghijklmnopqrst', 'postgres://admin:s3cretpw@db.internal/app',
                     'DefaultEndpointsProtocol=https;AccountName=x;AccountKey=abcdefghijklmnopqrstuvwxyz0123456789+/=='):
            with self.subTest(text=text):
                self.assertIsNotNone(find_secret(text))

    def test_placeholders_and_prose_are_allowed(self):
        for text in ('password=<REDACTED>', 'API_KEY=${API_KEY}', 'api_key=os.environ["API_KEY"]', 'The client secret: configured via Key Vault',
                     'token: ******', 'Set password: changeme in the example config'):
            with self.subTest(text=text):
                self.assertIsNone(find_secret(text))

    VENDOR = {
        'Hugging Face token': 'hf_' + 'aB3' * 12,
        'Docker token': 'dckr_pat_' + 'aB3_' * 6,
        'Linear key': 'lin_api_' + 'aB3' * 12,
        'Notion token': 'ntn_' + 'aB3' * 15,
        'SendGrid key': 'SG.' + 'aB3_' * 5 + '.' + 'aB3-' * 10,
        'DigitalOcean token': 'dop_v1_' + 'a1b2' * 16,
        'Shopify token': 'shpat_' + 'a1B2' * 8,
        'PyPI token': 'pypi-AgE' + 'aB3_' * 15,
        'Databricks token': 'dapi' + 'a1b2' * 8,
        'Vault token': 'hvs.' + 'aB3_' * 7,
        'Groq key': 'gsk_' + 'aB3' * 15,
        'xAI key': 'xai-' + 'aB3' * 15,
        'Supabase token': 'sbp_' + 'a1b2' * 10,
        'Sentry token': 'sntrys_' + 'aB3=' * 12,
        'Slack webhook': 'https://hooks.slack.com/services/T0ABC123/B0DEF456/' + 'aB3' * 8,
        'Discord webhook': 'https://discord.com/api/webhooks/123456789/' + 'aB3_' * 8,
        'Google OAuth token': 'ya29.' + 'aB3_' * 8,
        'GitLab token': 'glrt-' + 'aB3_' * 6,
        'basic auth credentials': 'Authorization: Basic dXNlcjpwYXNzd29yZDEyMw==',
    }

    def test_vendor_tokens_are_caught_by_name(self):
        for kind, text in self.VENDOR.items():
            with self.subTest(kind=kind):
                self.assertEqual(find_secret('Config: ' + text + ' end')[0], kind)

    def test_vendor_prefixes_in_prose_are_allowed(self):
        for text in ('Hugging Face tokens start with hf_ and are long', 'Docker PATs look like dckr_pat_ plus text',
                     'Use the SG. prefix for SendGrid', 'xai- keys come from the console', 'Basic authentication is disabled',
                     'Basic auth over HTTPS only', 'the secret_key setting', 'ya29. tokens expire hourly',
                     'shpat_ tokens are per store', 'see hooks.slack.com/services for webhooks', 'dapi tokens are per workspace'):
            with self.subTest(text=text):
                self.assertIsNone(find_secret(text))

    def test_rejection_names_what_matched(self):
        with self.assertRaisesRegex(ValueError, r'credential assignment at character \d+'):
            capture('Database', 'Use DB_PASSWORD=hunter2hunter2 locally.', TAGS, 'demo', self.root)


class ResolvedNotes(StoreFixture):
    """UX-C6: a resolved bug or risk still answers a prompt and a file edit; nothing else retired does."""
    def prompt(self, text, session='s'):
        payload = {'cwd': str(self.base / 'project'), 'session_id': session, 'prompt': text}
        return runtime.process('claude', 'user-prompt', payload, self.root)['context']

    def resolve(self, note):
        from core.notes import change
        change(note['id'], 'demo', 'resolve', self.root)

    def test_a_resolved_bug_is_injected_labelled(self):
        bug = capture('Zebra gateway timeout', 'ERR_ZEBRA_GATEWAY fixed by raising the proxy timeout.', TAGS, 'demo', self.root, type='bug')
        self.resolve(bug)
        self.assertEqual(search_domain('ERR_ZEBRA_GATEWAY', 'demo', 5, self.root), [])   # CLI search stays active-only
        context = self.prompt('ERR_ZEBRA_GATEWAY zebra gateway timeout')
        line = next(l for l in context.splitlines() if 'Zebra gateway timeout' in l)
        self.assertIn('[resolved] ', line)
        self.assertIn('demo:' + bug['id'][:8], line)

    def test_a_strongly_matching_resolved_bug_is_not_crowded_out(self):
        # A live store found it: halving a fused score sank a resolved bug that quoted the prompt below every kept active note.
        for i, words in enumerate(['zebra gateway sizing', 'zebra gateway owners', 'zebra gateway timeout budget', 'zebra gateway alerts', 'gateway timeout dashboards']):
            capture(f'Gateway note {i}', f'Notes on {words} for the proxy.', TAGS, 'demo', self.root, type='knowledge', allow_similar=True)
        self.resolve(capture('Zebra gateway timeout drops uploads', 'ERR_ZEBRA_GATEWAY: the zebra gateway timeout drops uploads; fixed by raising it.', TAGS, 'demo', self.root, type='bug'))
        context = self.prompt('zebra gateway timeout drops uploads')
        self.assertIn('[resolved] Zebra gateway timeout drops uploads', context)

    def test_a_resolved_hit_is_placed_from_its_merged_position(self):
        # A parent's resolved bug counts at its domain's weight: it is not lifted over the primary domain's hits by its own rank.
        init_domain('other', [str(self.base / 'other')], self.root)
        for i in range(3):
            capture(f'Zebra gateway note {i}', f'Zebra gateway timeout notes {i}.', TAGS, 'demo', self.root, type='knowledge', allow_similar=True)
        self.resolve_in('other', capture('Zebra gateway timeout', 'Zebra gateway timeout fixed by raising it.', TAGS, 'other', self.root, type='bug'))
        q = 'zebra gateway timeout'
        hits = search_domains(q, ['demo', 'other'], 10, self.root, weights={'demo': 2, 'other': 1}, keep=relevance_gate(q, self.root), resolved=True)
        self.assertEqual([h['domain'] for h in hits], ['demo', 'demo', 'demo', 'other'])

    def test_a_resolved_hit_placed_last_keeps_a_neighbouring_score(self):
        self.resolve(capture('Zebra gateway timeout', 'Zebra gateway timeout fixed by raising it.', TAGS, 'demo', self.root, type='bug'))
        capture('Gateway sizing', 'Zebra gateway sizing.', TAGS, 'demo', self.root, type='knowledge')
        q = 'zebra gateway timeout'
        hits = search_domains(q, ['demo'], 10, self.root, keep=relevance_gate(q, self.root), resolved=True)
        self.assertEqual([h['status'] for h in hits], ['active', 'resolved'])
        self.assertGreater(hits[1]['score'], 0.9 * hits[0]['score'])   # not the half score: a later merge by score keeps its place

    def resolve_in(self, domain, note):
        from core.notes import change
        change(note['id'], domain, 'resolve', self.root)

    def test_a_resolved_plan_is_not_injected(self):
        plan = capture('Zebra gateway rollout', 'ERR_ZEBRA_GATEWAY rollout steps for the proxy.', TAGS, 'demo', self.root, type='plan')
        self.resolve(plan)
        self.assertNotIn('Zebra gateway rollout', self.prompt('ERR_ZEBRA_GATEWAY zebra gateway rollout') or '')

    def test_an_active_note_outranks_a_resolved_one_on_the_same_words(self):
        old = capture('Zebra gateway timeout', 'ERR_ZEBRA_GATEWAY fixed by raising the proxy timeout.', TAGS, 'demo', self.root, type='bug')
        self.resolve(old)
        capture('Zebra gateway timeout again', 'ERR_ZEBRA_GATEWAY returns when the proxy timeout is low.', TAGS, 'demo', self.root, type='bug')
        lines = [l for l in self.prompt('ERR_ZEBRA_GATEWAY zebra gateway timeout').splitlines() if 'Zebra gateway' in l]
        self.assertEqual(len(lines), 2)
        self.assertIn('again', lines[0])
        self.assertIn('[resolved] ', lines[1])

    def test_a_follow_up_finds_the_resolved_note(self):
        from core.search import note_hits
        bug = capture('Zebra gateway timeout', 'ERR_ZEBRA_GATEWAY fixed by raising the proxy timeout.', TAGS, 'demo', self.root, type='bug')
        self.resolve(bug)
        hits = note_hits(['demo:' + bug['id']], self.root, 'why')
        self.assertEqual([(h['id'], h['status']) for h in hits], [(bug['id'], 'resolved')])

    def test_file_hint_shows_a_resolved_bug_and_stop_owes_nothing(self):
        (self.base / 'project' / 'core').mkdir(parents=True)
        bug = capture('Parser crash on empty input', 'Fixed in the loop.', TAGS, 'demo', self.root, type='bug', files=['core/parser.py'])
        self.resolve(bug)
        payload = {'cwd': str(self.base / 'project'), 'session_id': 'f1', 'prompt': 'go', 'scratchpad_dir': str(self.base / 'scratch')}
        runtime.process('claude', 'user-prompt', payload, self.root)
        hint = runtime.process('claude', 'pre-tool-use', {**payload, 'tool_name': 'Edit', 'tool_input': {'file_path': 'core/parser.py'}}, self.root)
        line = next(l for l in hint['context'].splitlines() if 'Parser crash' in l)
        self.assertIn('[resolved] ', line)
        self.assertEqual(runtime.process('claude', 'stop', payload, self.root), {})   # a resolved note is not an owed update


class SiblingNotes(StoreFixture):
    """UX-C7: when this project answers a prompt weakly, one strong portable note of another bound project is offered as a pointer."""
    def setUp(self):
        super().setUp()
        init_domain('a', [str(self.base / 'a')], self.root)
        (self.root / 'tag_taxonomy.json').write_text(json.dumps({'tags': ['subject/project', 'concern/architecture', 'concern/decision', 'project/alpha']}))
        self.fix = capture('Zebra proxy timeout', 'Raise the zebra proxy timeout to stop dropped uploads.', TAGS, 'a', self.root, type='knowledge')
        self.weak = capture('Gateway notes', 'The zebra proxy sits behind the gateway.', TAGS, 'demo', self.root, type='knowledge')

    def prompt(self, text, session='s'):
        payload = {'cwd': str(self.base / 'project'), 'session_id': session, 'prompt': text}
        return runtime.process('claude', 'user-prompt', payload, self.root)['context']

    def test_a_weak_local_hit_gets_one_pointer_from_a_sibling_project(self):
        context = self.prompt('zebra proxy timeout')
        lines = [l for l in context.splitlines() if l.startswith('- ')]
        self.assertEqual(len(lines), 2, context)
        self.assertIn('Gateway notes', lines[0])
        self.assertIn('[from a] ', lines[1])
        self.assertIn('Zebra proxy timeout', lines[1])
        self.assertNotIn('§', lines[1])   # a pointer, not evidence

    def test_the_sibling_pointer_is_among_the_traced_candidates(self):
        from core import settings, traces
        settings.set_(self.root, 'retrieval_traces', 'true')
        self.prompt('zebra proxy timeout')
        [row] = traces.rows(self.root, days=1)
        ref = f"a:{self.fix['id']}"
        self.assertIn(ref, row['injected'])
        self.assertIn(ref, [c['ref'] for c in row['candidates']])   # so a draft fixture can show its title and verdict

    def test_only_portable_notes_cross_projects(self):
        capture('Zebra proxy decision', 'Zebra proxy timeout is a decision for project a.', TAGS, 'a', self.root, type='decision', allow_similar=True)
        capture('Zebra proxy timeout alpha', 'Zebra proxy timeout in alpha.', TAGS + ['project/alpha'], 'a', self.root, type='knowledge', allow_similar=True)
        context = self.prompt('zebra proxy timeout')
        self.assertIn('[from a] ', context)
        self.assertNotIn('Zebra proxy decision', context)
        self.assertNotIn('alpha', context)

    def test_a_decision_or_a_project_tagged_note_alone_never_crosses(self):
        capture('Quokka burrow depth', 'Quokka burrow depth is decided per project.', TAGS, 'a', self.root, type='decision')
        capture('Quokka burrow notes', 'Quokka burrow depth in alpha.', TAGS + ['project/alpha'], 'a', self.root, type='knowledge', allow_similar=True)
        context = self.prompt('quokka burrow depth') or ''
        self.assertNotIn('[from a]', context)
        self.assertNotIn('Quokka', context)

    def test_a_one_word_prompt_never_crosses_projects(self):
        capture('Wombat', 'Wombat feeding schedule for the shared stables.', TAGS, 'a', self.root, type='knowledge')
        self.assertNotIn('[from a]', self.prompt('wombat') or '')

    def test_a_strong_local_hit_suppresses_the_lookup(self):
        capture('Zebra proxy timeout local', 'Local timeout notes.', TAGS, 'demo', self.root, type='knowledge', allow_similar=True)
        self.assertNotIn('[from a]', self.prompt('zebra proxy timeout'))

    def test_cross_project_false_turns_it_off(self):
        path = self.root / 'bindings.json'
        bindings = json.loads(path.read_text())
        path.write_text(json.dumps({**bindings, 'cross_project': False}))
        self.assertNotIn('[from a]', self.prompt('zebra proxy timeout'))

    def test_the_line_per_note_delivery_adds_the_pointer_too(self):
        with patch.object(runtime, 'DELIVERY', False):
            lines = [l for l in self.prompt('zebra proxy timeout').splitlines() if l.startswith('- ')]
        self.assertEqual(len(lines), 2)
        self.assertIn('[from a] ', lines[1])

    def test_the_sibling_pointer_is_in_the_usage_diary(self):
        from core import usage
        self.prompt('zebra proxy timeout')
        refs = {r['ref'] for r in usage.events(self.root) if r['e'] == 'inject' and r.get('k') == 'prompt'}
        self.assertIn('a:' + self.fix['id'], refs)

class SiblingAndResolvedHits(StoreFixture):
    """Review fixes for UX-C6 and UX-C7."""
    def prompt(self, text, session='s'):
        payload = {'cwd': str(self.base / 'project'), 'session_id': session, 'prompt': text}
        return runtime.process('claude', 'user-prompt', payload, self.root)['context']

    def test_a_follow_up_keeps_the_sibling_label_and_stays_a_pointer(self):
        init_domain('a', [str(self.base / 'a')], self.root)
        capture('Zebra proxy timeout', 'Raise the zebra proxy timeout to stop dropped uploads.\n\n## Why\n\nA low zebra proxy timeout cuts long uploads off, so every large upload failed.',
                TAGS, 'a', self.root, type='knowledge')
        capture('Gateway notes', 'The zebra proxy sits behind the gateway.', TAGS, 'demo', self.root, type='knowledge')
        self.assertIn('[from a] ', self.prompt('zebra proxy timeout'))
        context = self.prompt('why is that? repeat that')
        line = next((l for l in (context or '').splitlines() if 'Zebra proxy timeout' in l), '')
        self.assertIn('[from a] ', line)
        self.assertNotIn('§', line)

    def test_many_resolved_bugs_do_not_push_out_an_active_match(self):
        for i in range(24):
            self.resolve(capture(f'Quokka burrow collapse {i}', f'Quokka burrow collapse number {i}: burrow depth fixed.', TAGS, 'demo', self.root, type='bug', allow_similar=True))
        active = capture('Burrow depth guide', 'Measure quokka depth with the probe.', TAGS, 'demo', self.root, type='knowledge', allow_similar=True)
        hits = search_domains('quokka burrow collapse depth', ['demo'], 20, self.root, resolved=True)
        self.assertIn(active['id'], [h['id'] for h in hits])

    def test_an_aliased_foreign_domain_is_not_treated_as_a_sibling(self):
        import json
        init_domain('shared', [str(self.base / 'shared')], self.root)
        config = json.loads((self.root / 'bindings.json').read_text(encoding='utf-8'))
        config.setdefault('domain_aliases', {})['legacy'] = 'shared'; config['search_scope']['foreign_domains'] = ['legacy']
        (self.root / 'bindings.json').write_text(json.dumps(config), encoding='utf-8')
        capture('Zebra proxy timeout', 'Raise the zebra proxy timeout to stop dropped uploads.\n\n## Why\n\nA low zebra proxy timeout cuts long uploads off.',
                TAGS, 'shared', self.root, type='knowledge')
        first = self.prompt('zebra proxy timeout')
        self.assertIn('Zebra proxy timeout', first or ''); self.assertNotIn('[from shared] ', first or '')
        self.assertNotIn('[from shared] ', self.prompt('why is that? repeat that') or '')

    def resolve(self, note):
        from core.notes import change
        change(note['id'], 'demo', 'resolve', self.root)

    def test_a_sibling_hypothesis_keeps_its_unconfirmed_mark(self):
        init_domain('a', [str(self.base / 'a')], self.root)
        capture('Zebra proxy timeout', 'Hypothesis: the zebra proxy timeout is too low for dropped uploads.', TAGS, 'a', self.root, type='knowledge')
        capture('Gateway notes', 'The zebra proxy sits behind the gateway.', TAGS, 'demo', self.root, type='knowledge')
        line = next(l for l in self.prompt('zebra proxy timeout').splitlines() if '[from a] ' in l)
        self.assertIn('UNCONFIRMED (as of', line)

    def test_a_childs_active_hint_is_not_crowded_out_by_resolved_ones(self):
        init_domain('child', [str(self.base / 'project' / 'child')], self.root)
        capture('Child parser note', 'Parser keeps order.', TAGS, 'child', self.root, type='knowledge', files=['core/x.py'])
        for i in range(2):
            self.resolve(capture(f'Parser crash {i}', f'Crash {i} fixed.', TAGS, 'demo', self.root, type='bug', files=['child/core/x.py'], allow_similar=True))
        hits = runtime.scoped_file_hits(['child/core/x.py'], 'demo', runtime.load_bindings(self.root), self.root, 2, True)['child/core/x.py']
        self.assertIn('Child parser note', [h['title'] for h in hits])


class GateMeaning(StoreFixture):
    """EVAL-1: with a semantic model, body coverage needs a meaning score near the threshold, and a meaning-only keep needs a clear margin."""
    QUERY = 'how do I reverse a list in python?'

    def verdict(self, threshold=0.45, **hit):
        hit = {'id': 'x', 'domain': 'demo', 'queryTerms': 3, 'titleOverlap': 0, 'titleTerms': 8, 'coverage': 0.0, **hit}
        with patch('core.semantic.threshold', return_value=threshold):
            relevance_gate(self.QUERY, self.root)([hit])
        return hit['gate']

    def test_coverage_far_from_the_meaning_is_dropped(self):
        self.assertEqual(self.verdict(coverage=1.0, similarity=0.30, similarityScored=True), 'dropped:off_meaning')
        self.assertEqual(self.verdict(coverage=1.0, similarity=0.42, similarityScored=True), 'kept:coverage')

    def test_a_note_the_model_never_scored_keeps_the_word_test(self):
        self.assertEqual(self.verdict(coverage=1.0, similarity=0.0, similarityScored=False), 'kept:coverage')
        self.assertEqual(self.verdict(coverage=1.0, similarity=0.0), 'kept:coverage')

    def test_a_title_match_survives_the_meaning_floor(self):
        self.assertEqual(self.verdict(coverage=1.0, titleOverlap=3, similarity=0.10, similarityScored=True), 'kept:title')
        self.assertEqual(self.verdict(coverage=1.0, titleOverlap=2, titleTerms=4, similarity=0.10, similarityScored=True), 'kept:title')   # half its title

    def test_two_shared_title_words_need_a_meaning_score(self):
        # TITLE-PAIR-1: "upgrade the Oracle database" shares "steps" and "upgrade" with an unrelated decision's long title
        self.assertEqual(self.verdict(titleOverlap=2, similarity=0.30, similarityScored=True), 'dropped:weak')
        self.assertEqual(self.verdict(coverage=1.0, titleOverlap=2, similarity=0.30, similarityScored=True), 'dropped:off_meaning')
        self.assertEqual(self.verdict(titleOverlap=2, similarity=0.40, similarityScored=True), 'kept:title')
        self.assertEqual(self.verdict(titleOverlap=2, similarity=0.0, similarityScored=False), 'kept:title')   # never scored: the word test
        self.assertEqual(self.verdict(threshold=None, titleOverlap=2, similarity=0.10, similarityScored=True), 'kept:title')   # no model
        with patch('core.search.TITLE_PAIR_SIMILARITY', 0):
            self.assertEqual(self.verdict(titleOverlap=2, similarity=0.30, similarityScored=True), 'kept:title')   # 0 turns it off

    def test_a_meaning_only_match_needs_a_clear_margin(self):
        self.assertEqual(self.verdict(similarity=0.50, similarityScored=True), 'dropped:weak')
        self.assertEqual(self.verdict(similarity=0.56, similarityScored=True), 'kept:semantic')

    def test_without_a_model_the_word_tests_are_unchanged(self):
        self.assertEqual(self.verdict(threshold=None, coverage=1.0, similarity=0.10, similarityScored=True), 'kept:coverage')
        self.assertEqual(self.verdict(threshold=None, similarity=0.99, similarityScored=True), 'dropped:weak')

    def test_search_marks_which_hits_the_model_scored(self):
        note = capture('Reverse a list', 'Use reversed() or slicing in python.', ['subject/project', 'concern/decision'], 'demo', self.root)
        with patch('core.search._semantic', return_value=({note['id']: 0.7}, {}, {'backend': 'native'})):
            hits = search_domain(self.QUERY, 'demo', 5, self.root)
        self.assertTrue(hits and hits[0]['similarityScored'])
        with patch('core.search._semantic', return_value=({}, {}, {'backend': 'native'})):
            hits = search_domain(self.QUERY, 'demo', 5, self.root)
        self.assertTrue(hits)
        self.assertFalse(hits[0]['similarityScored'])


if __name__ == '__main__':
    import unittest
    unittest.main()
