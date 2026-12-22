"""A note body and a JSON payload given to the CLI are stored whole, whatever the flags and the file encoding (the 2026-12-22 review)."""
import contextlib,io,json,unittest
from unittest.mock import patch
from cli_case import Cli
from core import cli as cli_module
from core.render import render
from core.repository import inventory

LONG='The gateway retries with a delay.\n\n- table: dead_letters\n- replay: python tools/replay.py\n\n## Why five retries\nStripe stops after three days.'
SUMMARY='Webhooks retry five times.'

class Bodies(Cli):
    def file(self,name,text,encoding='utf-8'):
        path=self.base/name;path.write_bytes(text.encode(encoding));return str(path)
    def save(self,*argv):return self.body(self.ok('capture','--subject','project','--concern','decision',*argv)['id'])

    def test_a_summary_beside_a_content_file_keeps_the_files_opening_text(self):
        body=self.save('--title','Webhook retries','--summary',SUMMARY,'--content-file',self.file('long.md',LONG))
        self.assertTrue(body.startswith('## Summary\n'+SUMMARY),body)
        for text in ('The gateway retries','- table: dead_letters','- replay: python','## Why five retries'):self.assertIn(text,body)
        plain=self.save('--title','Plain file','--summary',SUMMARY,'--content-file',self.file('plain.md','Only prose, with no heading.'))
        self.assertIn(SUMMARY,plain);self.assertIn('Only prose',plain)

    def test_a_file_with_its_own_or_the_same_summary_gets_one_summary(self):
        own=self.save('--title','Own summary','--summary',SUMMARY,'--content-file',self.file('own.md','## Summary\nOld words.\n\n## Why\nBecause.'))
        self.assertEqual((own.count(SUMMARY),'Old words' in own),(1,False))
        same=self.save('--title','Same summary','--summary',SUMMARY,'--content-file',self.file('same.md',SUMMARY+'\n\nMore text.\n\n## Why\nBecause.'))
        self.assertEqual(same.count(SUMMARY),1);self.assertIn('More text.',same)

    def test_update_with_a_summary_and_a_new_body_keeps_the_opening_text(self):
        note=self.ok('capture','--title','Retries','--summary','Old.','--subject','project','--concern','decision')['id']
        self.ok('update',note,'--summary',SUMMARY,'--body-file',self.file('long.md',LONG))
        self.assertIn('- table: dead_letters',self.body(note));self.assertIn(SUMMARY,self.body(note))
        self.ok('update',note,'--summary','New words.')   # the stored summary is still replaced
        self.assertNotIn(SUMMARY,self.body(note))

    def test_a_content_file_is_read_with_a_positional_title_and_never_ignored(self):
        path=self.file('long.md',LONG)
        self.assertIn('dead_letters',self.save('Positional title','--summary',SUMMARY,'--content-file',path))
        for argv in (('Title','Body text','--content-file',path),('--title','T','--summary','S','--payload-file',path)):
            code,_,err=self.run_cli('capture',*argv);self.assertEqual(code,2,argv);self.assertIn('-file',err['error']['message'])

    def test_files_with_a_bom_and_utf8_on_stdin_are_read_as_utf8(self):
        self.assertNotIn('\ufeff',self.save('--title','Bom','--content-file',self.file('bom.md','## Summary\nFirst.\n\n## Why\nX.','utf-8-sig')))
        data={'title':'Café','body':'Le café coûte 3 €.','tags':['subject/project','concern/decision']}
        self.assertEqual(self.ok('capture','--payload-file',self.file('p.json',json.dumps(data,ensure_ascii=False),'utf-8-sig'))['status'],'created')
        stream=io.TextIOWrapper(io.BytesIO(json.dumps(dict(data,title='Stdin'),ensure_ascii=False).encode()),encoding='cp1252')   # Windows before Python 3.15
        with patch('sys.stdin',stream):self.assertEqual(self.body(self.ok('capture')['id']),'Le café coûte 3 €.')

    def test_a_payload_that_is_not_an_object_is_a_plain_error(self):
        note=self.note()['id'];path=self.file('list.json','[]')
        for command in ('update','archive'):
            code,_,err=self.run_cli(command,note,'--payload-file',path);self.assertEqual(code,2);self.assertIn('JSON object',err['error']['message'])

    def test_read_section_summary(self):
        note=self.ok('capture','--title','Retries','--summary',SUMMARY,'--section','Why','Because.','--subject','project','--concern','decision')['id']
        self.assertEqual(self.ok('read',note,'--section','Summary')['body'],SUMMARY)

class SameOpening(Cli):
    def test_a_file_that_opens_with_the_summary_keeps_the_rest(self):
        path = self.base / 'body.md'
        path.write_text('Same.\n\nMore.\n\n```\n## not a heading\n```\n\nLast line.', encoding='utf-8')
        made = self.ok('capture', '--type', 'knowledge', '--title', 'Opening', '--subject', 'project', '--concern', 'architecture', '--summary', 'Same.', '--content-file', str(path))
        self.assertIn('More.', self.body(made['id']))
        self.assertIn('Last line.', self.ok('read', 'demo:' + made['id'], '--section', 'Summary')['body'])   # a ## in a fence ends nothing


class Batch(Cli):
    def batch(self,*items):return self.run_cli('batch',stdin=json.dumps([{'argv':list(i)} for i in items]))
    CAPTURE=('capture','--title','Saved','--summary','A fact.','--subject','project','--concern','decision')

    def test_an_invalid_item_stops_the_batch_before_the_first_command(self):
        code,_,err=self.batch(self.CAPTURE,('batch',));self.assertEqual(code,2)
        self.assertEqual(len(inventory('demo',self.root)),0)

    def test_every_item_that_ran_has_a_receipt(self):
        code,out,_=self.batch(self.CAPTURE,('capture','--help'),('query','select nope'))
        self.assertEqual(code,0);self.assertEqual([r['exit_code'] for r in out],[0,0,2])
        self.assertEqual(out[0]['result']['status'],'created');self.assertIn('no such column',out[2]['error'])
        with patch.dict(cli_module._COMMAND_HANDLERS,{'read':lambda *a:(_ for _ in ()).throw(RuntimeError('boom'))}):
            code,out,_=self.batch(('search','fact'),('read','x'))
        self.assertEqual([r['exit_code'] for r in out],[0,1]);self.assertIn('boom',out[1]['error'])

    def test_a_query_mistake_is_a_json_error(self):
        for sql in ('select nope','delete from notes'):
            code,_,err=self.run_cli('query',sql);self.assertEqual(code,2);self.assertIn('query: ',err['error']['message'])

class Terminal(unittest.TestCase):
    def test_every_question_of_a_query_is_printed(self):
        row=lambda t:{'title':t,'id':'12345678','domain':'demo'}
        text=render({'ok':True,'results':[row('Queue')],'questions':[{'question':'Cache?','results':[row('Cache eviction')]},{'question':'Queue?','results':[row('Queue')]}]})
        self.assertIn('Question: Cache?',text);self.assertIn('Cache eviction',text)
    def test_a_cut_list_says_so(self):
        self.assertIn('Showing 1 of 9',render({'ok':True,'count':9,'items':[{'title':'A','item':'x'}]}))
        self.assertNotIn('Showing',render({'ok':True,'count':1,'items':[{'title':'A','item':'x'}]}))

if __name__=='__main__':unittest.main()
