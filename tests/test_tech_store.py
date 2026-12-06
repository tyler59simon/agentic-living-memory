"""evaluation/tech_store.py, on corpora of one backend service and one web package."""
import importlib.util,json,os,shutil,tempfile,unittest
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
def _load(name):
    spec=importlib.util.spec_from_file_location(name,ROOT/'evaluation'/f'{name}.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module
TECH=_load('tech_store')
ONE=['documents','editor']

class Generator(unittest.TestCase):
    def tmp(self):
        tmp=tempfile.TemporaryDirectory(ignore_cleanup_errors=True);self.addCleanup(tmp.cleanup);return Path(tmp.name)

    def data(self,facts=(),ask=None):
        """A copy of the tech data folder with these facts (and question fixture) in place of the shipped ones."""
        folder=self.tmp()/'tech';folder.mkdir()
        for name in ('model.json','lexicon.json'):shutil.copy(TECH.DATA/name,folder/name)
        (folder/'facts.jsonl').write_text(''.join(json.dumps(f)+'\n' for f in facts),encoding='utf-8')
        if ask is not None:(folder/'ask-tech.json').write_text(json.dumps(ask),encoding='utf-8')
        return folder

    def test_the_same_seed_gives_the_same_bytes_and_another_seed_does_not(self):
        data=self.data()
        first=TECH.manifest(TECH.corpus(1,0.02,data,ONE)[1])
        self.assertEqual(first,TECH.manifest(TECH.corpus(1,0.02,data,ONE)[1]))
        self.assertNotEqual(first,TECH.manifest(TECH.corpus(2,0.02,data,ONE)[1]))

    def test_repos_hold_the_file_kinds_the_bank_lacks(self):
        files=TECH.corpus(1,0.02,self.data(),ONE)[1]
        for part in ('documents/internal/sharelink/service.go','documents/proto/kp/documents/v1/share_link.proto','documents/api/openapi.yaml','documents/config/flags.yaml',
                     'documents/.github/workflows/deploy.yml','web/packages/editor/src/slash-menu/SlashMenu.tsx','web/packages/editor/src/slash-menu/queries.graphql',
                     'infra/modules/documents/main.tf'):
            self.assertIn(part,files)
        self.assertTrue(any(k.startswith('documents/migrations/') and k.endswith('.up.sql') for k in files))
        self.assertTrue(any(k.startswith('handbook/postmortems/') for k in files))

    def test_no_generated_file_trips_the_credential_scanner(self):
        from core.repository import find_secrets
        files=TECH.corpus(1,0.05,self.data(),ONE+['identity','ingest-pipeline'])[1]
        self.assertEqual([k for k,v in files.items() if find_secrets(v)],[])

    def test_facts_land_in_the_new_file_kinds_before_the_first_definition(self):
        cases={'web/packages/editor/src/slash-menu/SlashMenu.tsx':'export function SlashMenu','documents/proto/kp/documents/v1/share_link.proto':'message ShareLink {',
               'infra/modules/documents/main.tf':'resource "kubernetes_deployment"','web/packages/editor/src/slash-menu/queries.graphql':'query SlashMenuList'}
        facts=[{'id':f'T-{i}','service':'editor' if 'web/' in p else 'documents','path':p,'passage':f'Planted passage number {i} with marker zq{i}x.','anchor':f'marker zq{i}x'} for i,p in enumerate(cases)]
        files=TECH.corpus(1,0.02,self.data(facts),ONE)[1]
        for f in facts:
            rows=files[f['path']].split('\n');at=next(i for i,l in enumerate(rows) if f['anchor'] in l)
            self.assertLess(at,next(i for i,l in enumerate(rows) if l.startswith(cases[f['path']])),f['path'])
            self.assertTrue(rows[at].startswith(('//','#')),rows[at])

    def test_check_reports_a_duplicate_anchor_a_leaky_paraphrase_and_a_split_crossing(self):
        fact={'id':'T-9','service':'documents','path':'documents/README.md','heading':'Export window','passage':'Bulk exports run only between 01:10 and 03:40 UTC to spare the replicas.','anchor':'01:10 and 03:40 UTC'}
        dup={'id':'T-10','service':'documents','path':'documents/README.md','heading':'Owner','passage':'Documents is the store.','anchor':'Documents'}
        ask={'domain':'tech','cases':[
            {'fact':'T-9','kind':'paraphrase','split':'dev','question':'When do bulk exports run to spare the replicas?','expect':[{'source':'documents','path':'README.md','anchor':'01:10 and 03:40 UTC'}]},
            {'fact':'T-9','kind':'paraphrase','split':'holdout','question':'At what hours may a big download job start?','expect':[{'source':'documents','path':'README.md','anchor':'01:10 and 03:40 UTC'}]},
            {'kind':'negative','split':'dev','question':'What is KP_DOCUMENTS_FAX_RETRY?','absent':['FAX_RETRY'],'expect':[]}]}
        problems=TECH.check(data=self.data([fact,dup],ask),only=ONE)
        self.assertTrue(any('T-10' in p and 'occurs' in p for p in problems),problems)
        self.assertTrue(any('shares' in p and 'bulk' in p for p in problems),problems)
        self.assertTrue(any('both splits' in p for p in problems),problems)
        self.assertFalse(any('FAX_RETRY' in p for p in problems),problems)

    def test_notes_have_unique_titles_known_types_and_chains_that_end_at_the_current_setting(self):
        c=TECH.Company();specs=TECH.note_specs(c);titles={n['title'] for n in specs}
        self.assertEqual(len(titles),len(specs));self.assertGreater(len(specs),2000)
        self.assertTrue(all(n['type'] in TECH.TYPE_TAG for n in specs))
        chained=[n for n in specs if n.get('supersedes')]
        self.assertGreater(len(chained),40);self.assertTrue(all(n['supersedes'] in titles for n in chained))
        replaced={n['supersedes'] for n in chained}
        heads=[n for n in chained if n['title'] not in replaced]   # the newest note of each chain
        for n in heads:
            s=next(x for x in c.services if n['title'].startswith(x['name']+': '))
            self.assertTrue(any(n['title'].endswith(' is '+p['value']) for e in s['entities'] for p in s['detail'][e]['params']),n['title'])

    def test_sentences_raise_a_first_letter_but_not_an_identifier(self):
        self.assertEqual(TECH.cap('the queue drains'),'The queue drains')
        for text in ('kp_documents_errors_total climbs','documents_attachment_saturation fires','`kpctl deploy` fails','mergeSlashMenu is public'):
            self.assertEqual(TECH.cap(text),text)

    def test_build_and_generate_refuse_a_folder_that_overlaps_a_store_or_the_repository(self):
        out=self.tmp()
        from core import storage
        with patch.object(storage,'_configured',return_value=(out/'store').resolve()):
            with self.assertRaisesRegex(SystemExit,'refusing'):TECH.build(out)
        with self.assertRaisesRegex(SystemExit,'refusing'):TECH.generate(ROOT/'evaluation'/'local-tech',1,0.02,self.data(),ONE)
        self.assertFalse((out/'store').exists());self.assertFalse((ROOT/'evaluation'/'local-tech').exists())

    def test_a_build_writes_the_tech_domain(self):
        out=self.tmp();data=self.data();real=TECH.corpus
        from core import sources
        with patch.object(TECH,'corpus',lambda *a,**k:real(1,0.02,data,ONE)),patch.object(TECH,'write_notes',return_value={}),patch.object(sources,'sync',return_value={'files':3,'chunks':9}):
            timings=TECH.build(out)
        self.assertGreater(timings['generate']['files'],200)
        self.assertIn('tech',json.loads((out/'store'/'bindings.json').read_text(encoding='utf-8'))['domains'])
        self.assertIn('concern/preference',(out/'store'/'tag_taxonomy.json').read_text(encoding='utf-8'))

if __name__=='__main__':unittest.main()
