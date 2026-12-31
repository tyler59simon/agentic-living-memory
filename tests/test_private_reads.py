"""PRIV-1 read guard: the PreToolUse hook refuses agent tools that reach into a hidden document folder (core/private_reach.py): reads of its
files, searches and listings whose root holds it, and shell commands that name its paths or search over it. Living Memory's own
commands are left to their own refusal."""
import hashlib,json,os,subprocess,sys,unittest
from pathlib import Path
from unittest.mock import patch
from test_core import StoreFixture
from docfixture import junction
from core import runtime,hookfast,read_hints
from core.common import load_bindings
from hooks import antigravity_hooks as agy

SECRET='the diary text agents never see'


class PrivateReads(StoreFixture):
    def setUp(self):
        super().setUp()
        self.repo=self.base/'project';self.repo.mkdir(exist_ok=True);(self.repo/'.git').mkdir(exist_ok=True)
        self.diary=self.repo/'diary';(self.diary/'deep').mkdir(parents=True);(self.diary/'a.md').write_text(SECRET,encoding='utf-8')
        (self.repo/'src').mkdir();(self.repo/'src'/'b.py').write_text('print(1)\n',encoding='utf-8')
        self.register()
        env=patch.dict(os.environ,{'LIVING_MEMORY_ROOT':str(self.root),'LIVING_MEMORY_NO_BACKGROUND':'1'});env.start();self.addCleanup(env.stop)
    def register(self,**more):
        entry={'path':str(self.diary.resolve()),'domain':'demo','visibility':'private','title':'Diary',**more}
        (self.root/'document-folders.json').write_text(json.dumps({'version':2,'folders':[entry]}),encoding='utf-8')
    def hook(self,tool,args,harness='claude',cwd=None,**extra):
        payload={'cwd':str(cwd or self.repo),'session_id':'s1','tool_name':tool,'tool_input':args,**extra}
        return runtime.process(harness,'pre-tool-use',payload,self.root)
    def denied(self,result):
        deny=result.get('deny')
        self.assertTrue(deny,result);self.assertIn('"Diary"',deny);self.assertNotIn(SECRET,deny)
        return deny
    def shell(self,command,tool='Bash',**kw):return self.hook(tool,{'command':command},**kw)

    def test_reading_a_private_file_is_refused_and_a_sibling_is_not(self):
        page=str(self.diary/'a.md')
        for harness in ('claude','codex','factory'):
            with self.subTest(harness=harness):
                deny=self.denied(self.hook('Read',{'file_path':page},harness))
                self.assertIn('agents may not read',deny);self.assertIn(page,deny)
                self.assertNotIn('deny',self.hook('Read',{'file_path':str(self.repo/'src'/'b.py')},harness))
        copilot={'cwd':str(self.repo),'sessionId':'s1','toolName':'view','toolArgs':json.dumps({'path':page})}
        self.denied(runtime.process('copilot','pre-tool-use',copilot,self.root))
        self.denied(self.hook('Read',{'file_path':str(self.diary/'deep'/'new.md')}))   # a file that does not exist yet, in a subfolder
        self.denied(self.hook('Read',{'file_path':str(self.diary/'.env')}))             # dot files too

    def test_a_search_tool_that_reads_a_pipe_is_not_a_search_of_the_folder(self):
        self.assertNotIn('deny',self.shell('cat src/b.py | rg print'))
        for command in ('rg print','cat src/b.py || rg print','cat src/b.py | rg --files','cat src/b.py | rg print .'):
            with self.subTest(command=command):self.denied(self.shell(command))

    def test_notes_made_from_a_hidden_page_stay_out_of_every_command(self):
        from cli_case import JsonCli
        from core import wiki
        from core.notes import capture
        self.register(visibility='searchable')
        capture('Dana settlement terms','The settlement with Dana is agreed.',['subject/project','concern/architecture'],'demo',self.root,files=['diary/a.md'])
        run=lambda *argv:json.dumps(JsonCli.cli(self,*argv)[1])
        self.assertIn('Dana',run('log'));self.assertIn('dana-settlement',run('history'))
        ref=json.loads(run('search','settlement'))['results'][0]['id']
        self.register(visibility='hidden')
        for argv in (('log',),('recap',),('timeline',),('history',),('restructure','--dry-run'),('wiki','--format','json','--out',str(self.base/'w.json'))):
            with self.subTest(argv=argv):self.assertNotIn('dana',run(*argv).casefold())
        self.assertEqual(wiki.wiki_model('demo',self.root)['notes'],[])
        self.assertNotIn('dana-settlement',run('history',ref))
        from core import wiki_agent
        from core.notes import change
        change(ref,'demo','archive',self.root);self.assertEqual({i[:8] for i in wiki_agent.gather('demo',self.root)[0]['withheld']},{ref[-36:][:8]})   # archived, then hidden: still withheld
        change(ref,'demo','restore',self.root)
        self.register(visibility='searchable');self.assertIn('Dana',run('log'))   # shown again with the folder

    def test_a_withheld_note_stays_out_of_reviews_open_work_links_and_model_packets(self):
        from cli_case import JsonCli
        from core import maintenance,session_start
        from core.notes import capture
        self.register(visibility='searchable')
        tags=['subject/project','concern/architecture']
        capture('Dana settlement terms','Agreed with Dana.\n\n## Action items\n- [ ] Pay Dana the settlement',tags,'demo',self.root,files=['diary/a.md'],type='bug')
        capture('Dana invoice crash','The Dana invoice page crashes.',tags,'demo',self.root,files=['diary/a.md'],type='bug')
        capture('Parser release','Ship the parser. See [[Dana settlement terms]].',tags,'demo',self.root)
        ref=json.loads(json.dumps(JsonCli.cli(self,'search','settlement')[1]))['results'][0]['id'];JsonCli.cli(self,'read',ref)
        (self.diary/'a.md').write_text('changed',encoding='utf-8')
        titles=('dana settlement terms','dana invoice crash','pay dana')
        def outputs():
            for argv in (('review',),('open',),('stats',),('maintenance','preview')):yield argv[0],json.dumps(JsonCli.cli(self,*argv)[1])
            yield 'links',json.dumps(JsonCli.cli(self,'search','--links')[1])
            yield 'start',session_start.build_context(str(self.repo),self.root)[0]
            found=maintenance.candidates(self.root,{'domains':['demo']},{},limit=20)
            yield 'packet',maintenance.packet(self.root,[c for c in found if c['title']!='Parser release'],'r1')[0]
        for name,text in outputs():
            with self.subTest(name=name,visibility='searchable'):self.assertTrue(any(t in text.casefold() for t in titles),text)
        self.register(visibility='hidden')
        for name,text in outputs():
            with self.subTest(name=name,visibility='hidden'):self.assertFalse([t for t in titles if t in text.casefold()],text)
        self.assertIn('Withheld note',json.dumps(JsonCli.cli(self,'review')[1]))   # the user still sees that a note waits for a review
        self.assertEqual(JsonCli.cli(self,'stats')[1]['notes'],0)
        with patch('core.logs.swallowed') as swallowed:JsonCli.cli(self,'review')
        self.assertEqual(swallowed.call_args_list,[])

    def test_a_withheld_note_stays_out_of_the_handoff_rules_maps_and_auto_resolve(self):
        from core import session_start,maps,clock
        from core.common import load_bindings
        from core.notes import capture,find_note
        from datetime import timedelta
        self.register(visibility='searchable')
        tags=['subject/project','concern/architecture']
        rule=capture('Dana review rule','Ask Dana first.',tags,'demo',self.root,files=['diary/a.md'],type='policy',rule=True)
        done=capture('Dana refund bug','Fixed.\n\n## Action items\n- [x] Refund Dana',tags,'demo',self.root,files=['diary/a.md'],type='bug')
        capture('Dana codebase map','The map.',tags,'demo',self.root,files=['.'],type='map',sources=[{'path':'diary/a.md','sha256':'0'*64}])
        refs=['demo:'+n['id'] for n in (rule,done)];bindings=load_bindings(self.root)
        def outputs():
            yield 'handoff',runtime.handoff(self.root,'demo','s1',{'saved':refs,'surfaced':[]},'claude')
            yield 'steering',runtime.steering(self.root,{'saved':refs},'demo',bindings)
            yield 'map',str(maps.find_map(self.repo,self.root,bindings))
        for name,text in outputs():
            with self.subTest(name=name,visibility='searchable'):self.assertIn('Dana',text)
        self.register(visibility='hidden')
        for name,text in outputs():
            with self.subTest(name=name,visibility='hidden'):self.assertNotIn('Dana',text)
        later=clock.now()+timedelta(days=30)
        with patch('core.clock.now',lambda *a:later):self.assertEqual(runtime.auto_resolve(self.root,'demo',bindings),[])
        self.assertEqual(find_note(done['id'],'demo',self.root)[1]['status'],'active')

    def test_a_link_into_the_private_folder_is_refused(self):
        link=self.base/'shortcut';junction(link,self.diary,self)
        self.denied(self.hook('Read',{'file_path':str(link/'a.md')}))
        self.denied(self.shell(f'cat "{link/"a.md"}"'))

    def test_a_search_over_a_root_that_holds_the_folder_asks_to_narrow_it(self):
        deny=self.denied(self.hook('Grep',{'pattern':'x'}))
        self.assertIn('narrower path',deny);self.assertIn('diary under',deny)
        self.denied(self.hook('Grep',{'pattern':'x','path':str(self.repo)}))
        self.assertNotIn('deny',self.hook('Grep',{'pattern':'x','path':str(self.repo/'src')}))
        self.assertNotIn('deny',self.hook('Grep',{'pattern':'x','path':str(self.repo/'src'/'b.py')}))
        self.denied(self.hook('Grep',{'pattern':'x','path':str(self.diary/'a.md')}))
        self.denied(self.hook('Glob',{'pattern':'**/*.md'}))
        self.denied(self.hook('Glob',{'pattern':'diary/*.md'}))
        self.denied(self.hook('Glob',{'pattern':str(self.diary/'*.md')}))
        self.assertNotIn('deny',self.hook('Glob',{'pattern':'src/**/*.py'}))
        self.assertNotIn('deny',self.hook('Glob',{'pattern':'**/*.py','path':str(self.repo/'src')}))
        self.denied(self.hook('Grep',{'pattern':'x'},agent_id='a1'))   # subagents too

    def test_shell_reads_name_the_folder(self):
        page=str(self.diary/'a.md')
        for tool,command in (('Bash',f'cat "{page}"'),('Bash','cat diary/a.md'),('Bash','head -5 ./diary/a.md | wc -l'),('PowerShell','Get-Content diary\\a.md'),
                             ('PowerShell',f'type "{page}"'),('Bash','echo ok && cat diary/a.md'),('Bash','echo "$(cat diary/a.md)"'),('Bash','bash -c "cat diary/a.md"'),
                             ('Bash','cd diary && cat a.md'),('Bash','cat diary')):
            with self.subTest(command=command):self.assertIn('agents may not read',self.denied(self.shell(command,tool)))
        self.denied(self.shell('cat a.md',cwd=self.diary))   # relative to the working folder
        self.denied(self.hook('shell',{'command':['bash','-lc','cat a.md'],'workdir':str(self.diary)},'codex'))
        # PRIVC-E2: Codex runs bash -lc SCRIPT on macOS and Linux; the script is POSIX, so a ( ) subshell's cd ends with it.
        self.denied(self.hook('shell',{'command':['bash','-lc','(cd src); cat diary/a.md'],'workdir':str(self.repo)},'codex'))
        for command in ('cat src/b.py','cd src && cat b.py','git status','echo diary is private'):
            with self.subTest(command=command):self.assertNotIn('deny',self.shell(command))

    def test_recursive_searches_and_listings_from_the_root_are_refused(self):
        for tool,command in (('Bash','rg foo'),('Bash','grep -rn foo .'),('Bash','git grep foo'),('Bash','ls -R'),('PowerShell','Get-ChildItem -Recurse'),
                             ('PowerShell','gci -r -Filter *.md'),('Bash','find . -name "*.md"'),('PowerShell','findstr /s foo *.md'),('PowerShell','dir /s'),
                             ('Bash','tree'),('Bash','cp -r . /tmp/copy'),('Bash','fd md'),('Bash','git -C .. grep foo')):
            with self.subTest(command=command):self.assertIn('narrower path',self.denied(self.shell(command,tool,cwd=self.repo/'src' if '-C ..' in command else None)))
        for tool,command in (('Bash','rg foo src/'),('Bash','grep -rn foo src'),('Bash','git grep foo -- src'),('Bash','ls'),('Bash','ls -la'),
                             ('PowerShell','Get-ChildItem'),('PowerShell','Get-ChildItem -Recurse src'),('Bash','find src -name x'),('Bash','cd src && rg foo'),
                             ('Bash','grep foo src/b.py')):
            with self.subTest(command=command):self.assertNotIn('deny',self.shell(command,tool))
        self.assertNotIn('deny',self.shell('rg foo | head',cwd=self.repo/'src'))

    def test_living_memory_commands_are_left_to_their_own_refusal(self):
        page=str(self.diary/'a.md')
        alm=f'"{sys.executable}" "{runtime.SCRIPT}" --root "{self.root}" --domain demo'
        for command in (f'{alm} doc read --file "{page}"',f'alm doc read --file "{page}"','alm search diary --pages'):
            with self.subTest(command=command):self.assertNotIn('deny',self.shell(command))
        self.denied(self.shell(f'alm doc read --file "{page}"; cat "{page}"'))

    def test_other_harness_tool_shapes(self):
        page=str(self.diary/'a.md')
        base={'conversationId':'agy-1','cwd':str(self.repo),'artifactDirectoryPath':str(self.base/'antigravity-cli'/'brain'/'agy-1')}
        tool=lambda name,args:agy.handle('PreToolUse',{**base,'hookEventName':'PreToolUse','toolCall':{'name':name,'args':args}})
        for name,args in (('view_file',{'AbsolutePath':page}),('read_file',{'Path':page}),('list_dir',{'DirectoryPath':str(self.diary)}),
                          ('grep_search',{'SearchPath':str(self.repo),'Query':'x'}),('find_by_name',{'SearchDirectory':str(self.repo),'Pattern':'*.md'}),
                          ('run_command',{'CommandLine':'rg foo','Cwd':str(self.repo)})):
            with self.subTest(name=name):
                result=tool(name,args);self.assertEqual(result['decision'],'deny',result);self.assertIn('"Diary"',result['reason'])
        for name,args in (('list_dir',{'DirectoryPath':str(self.repo)}),('view_file',{'AbsolutePath':str(self.repo/'src'/'b.py')}),
                          ('run_command',{'CommandLine':'rg foo','Cwd':str(self.repo/'src')})):
            with self.subTest(name=name):self.assertNotEqual(tool(name,args)['decision'],'deny')
        copilot={'cwd':str(self.repo),'sessionId':'s1','toolName':'grep','toolArgs':json.dumps({'pattern':'x'})}
        self.denied(runtime.process('copilot','pre-tool-use',copilot,self.root))

    def test_memory_off_does_not_lift_the_rule(self):
        with patch.dict(os.environ,{'LIVING_MEMORY_OFF':'1'}):
            self.denied(self.hook('Read',{'file_path':str(self.diary/'a.md')}))
            self.denied(self.shell('rg foo'))
        self.denied(self.hook('Read',{'file_path':str(self.diary/'a.md')},cwd=self.base))   # an unbound folder

    def test_levels_tombstones_and_a_damaged_registry(self):
        page=str(self.diary/'a.md')
        for visibility in ('searchable','injectable'):
            self.register(visibility=visibility)
            with self.subTest(visibility=visibility):self.assertNotIn('deny',self.hook('Read',{'file_path':page}))
        self.register(visibility='hidden');self.denied(self.hook('Read',{'file_path':page}))   # the shape before PRIV-1
        self.register(removed=True);self.denied(self.hook('Read',{'file_path':page}))   # unset while private: a tombstone keeps it private
        (self.root/'document-folders.json').write_text('{damaged',encoding='utf-8')
        self.assertNotIn('deny',self.hook('Read',{'file_path':page}))   # fails open; doctor warns
        self.assertIsNone(hookfast.quick(self.fast_payload(page)))   # but the fast path hands the call to the full hook

    def test_an_edit_still_names_the_folder_private(self):
        deny=self.hook('Edit',{'file_path':str(self.diary/'a.md')})['deny']
        self.assertIn('hidden document folder',deny);self.assertIn('Tell the user',deny)

    def fast_payload(self,path,tool='Read'):
        read_hints.build(self.root,load_bindings(self.root))   # the full hook writes this list on its first call
        state=self.root/'.turns';state.mkdir(exist_ok=True)
        (state/(hashlib.sha256(b's1').hexdigest()+'.current.json')).write_text(json.dumps({'repos':{self.repo.resolve().as_posix():{'done':['*']}}}))
        return {'tool_name':tool,'session_id':'s1','cwd':str(self.repo),'tool_input':{'file_path':path} if tool=='Read' else {'pattern':'x'}}

    def test_the_fast_path_hands_private_reads_to_the_full_hook(self):
        from core.folder_policy import REGISTRY
        self.assertEqual(hookfast.REGISTRY,REGISTRY)
        self.assertIsNone(hookfast.quick(self.fast_payload(str(self.diary/'a.md'))))
        self.assertIsNone(hookfast.quick(self.fast_payload('',tool='Grep')))
        self.assertEqual(hookfast.quick(self.fast_payload(str(self.repo/'src'/'b.py'))),{})
        self.register(visibility='searchable')
        self.assertEqual(hookfast.quick(self.fast_payload(str(self.diary/'a.md'))),{})
        self.assertEqual(hookfast.quick(self.fast_payload('',tool='Grep')),{})

    def test_without_a_private_folder_the_fast_path_never_loads_the_runtime(self):
        self.register(visibility='searchable')
        payload=self.fast_payload(str(self.diary/'a.md'))
        code=('import json,sys; from core.hookfast import quick; '
              f'assert quick(json.loads({json.dumps(json.dumps(payload))}))=={{}}; '
              "assert 'core.runtime' not in sys.modules and 'core.shell_guard' not in sys.modules, 'the runtime was imported'")
        env={**os.environ,'LIVING_MEMORY_ROOT':str(self.root)}
        res=subprocess.run([sys.executable,'-c',code],cwd=Path(__file__).resolve().parents[1],capture_output=True,text=True,env=env)
        self.assertEqual(res.returncode,0,res.stderr)

    def test_a_redirection_target_is_no_search_root(self):
        for tool,command in (('Bash','rg foo > out.txt'),('Bash','rg foo >out.txt'),('Bash','rg foo >> log.txt'),('Bash','rg foo 2> err.txt'),
                             ('PowerShell','Get-ChildItem -Recurse *> list.txt'),('Bash','grep -rn foo > hits.txt')):
            with self.subTest(command=command):self.assertIn('narrower path',self.denied(self.shell(command,tool)))
        for command in ('rg foo src > out.txt','rg foo src 2>&1 | head'):
            with self.subTest(command=command):self.assertNotIn('deny',self.shell(command))
        self.assertIn('agents may not read',self.denied(self.shell('echo x > diary/out.txt')))   # the target is still a path the command names

    def test_git_grep_of_a_revision_searches_the_whole_tree(self):
        self.denied(self.shell('git grep foo HEAD'))
        for command in ('git grep foo HEAD -- src','git grep foo src','git grep foo main src'):
            with self.subTest(command=command):self.assertNotIn('deny',self.shell(command))

    def test_every_element_of_a_powershell_path_array_is_a_root(self):
        for command in ('Get-ChildItem -Recurse -Path src, .','Get-ChildItem -Recurse -Path src ,.','Get-ChildItem src, . -Recurse'):
            with self.subTest(command=command):self.denied(self.shell(command,'PowerShell'))
        self.assertNotIn('deny',self.shell('Get-ChildItem -Recurse -Path src, src','PowerShell'))

    def test_ag_and_ack_value_options_do_not_hide_the_root(self):
        for command in ('ag -G md foo','ag --depth 3 foo','ack --type python foo','ack -g md'):
            with self.subTest(command=command):self.denied(self.shell(command))
        for command in ('ag -G md foo src','ack --type python foo src'):
            with self.subTest(command=command):self.assertNotIn('deny',self.shell(command))

    def test_cmd_c_keeps_its_quoted_arguments(self):
        self.assertNotIn('deny',self.shell('cmd /c dir /s "src"','PowerShell'))
        for command in ('cmd /c dir /s','cmd /c "dir /s"','cmd /c dir /s "."'):
            with self.subTest(command=command):self.denied(self.shell(command,'PowerShell'))

    def test_a_cd_in_a_subshell_ends_with_it_and_a_substitution_runs_after_earlier_cds(self):   # PRIVC-D1
        for command in ('(cd src); rg foo','(cd src); (rg foo)'):
            with self.subTest(command=command):self.assertIn('narrower path',self.denied(self.shell(command)))
        for command in ('cd src && echo "$(rg foo)"','(cd src && rg foo)'):
            with self.subTest(command=command):self.assertNotIn('deny',self.shell(command))
        self.assertIn('narrower path',self.denied(self.shell('cd .. && echo "$(rg foo)"',cwd=self.repo/'src')))
        self.assertNotIn('deny',self.shell('(cd ..); rg foo',cwd=self.repo/'src'))

    @unittest.skipIf(os.name=='nt','Windows applies .. before it resolves links')
    def test_a_parent_step_after_a_link_is_taken_from_the_link_target(self):   # PRIVC-D2
        os.symlink(self.diary/'deep',self.base/'hop',target_is_directory=True)
        os.symlink(self.repo/'src',self.base/'safe',target_is_directory=True)
        self.assertIn('agents may not read',self.denied(self.shell('cat hop/../a.md',cwd=self.base)))
        self.denied(self.hook('Read',{'file_path':str(self.base/'hop'/'..'/'a.md')},cwd=self.base))
        self.assertNotIn('deny',self.shell('cat safe/../b.py',cwd=self.base))
        self.assertNotIn('deny',self.shell('cd hop/.. && pwd',cwd=self.base))   # a logical cd stays beside the link
        self.denied(self.shell('cd -P hop/.. && pwd',cwd=self.base))

    def test_a_search_path_with_bracket_characters_that_exists_is_taken_whole(self):   # PRIVC-D3
        old=self.repo/'src[old]';old.mkdir();(old/'c.py').write_text('print(2)\n',encoding='utf-8')
        for args in ({'pattern':'x','path':'src[old]'},{'pattern':'x','path':str(old)}):
            with self.subTest(args=args):self.assertNotIn('deny',self.hook('Grep',args))
        self.assertNotIn('deny',self.shell("rg foo 'src[old]'"))
        self.denied(self.hook('Glob',{'pattern':'diary/*.md'}))
        (self.repo/'[d]iary').mkdir()   # unquoted, Bash expands [d]iary to the private diary although the literal folder exists
        self.assertNotIn('deny',self.shell("rg foo '[d]iary'"))
        self.assertIn('narrower path',self.denied(self.shell('rg foo [d]iary')))
        self.denied(self.shell("Get-ChildItem -Recurse '[d]iary'",'PowerShell'))   # PowerShell -Path expands [ ] even when quoted

    def test_findstr_d_searches_its_listed_folders_not_the_working_folder(self):   # PRIVC-D4
        self.assertNotIn('deny',self.shell('findstr /s /d:src foo *.py','PowerShell'))
        for command in ('findstr /s /d:. foo *.md','findstr /s "/d:src;." foo *.md','findstr /s /d:diary foo *.md','findstr /s foo *.md'):
            with self.subTest(command=command):self.denied(self.shell(command,'PowerShell'))

    def test_folders_that_are_not_private_are_never_resolved(self):
        from core import private_reach
        self.register(visibility='searchable')
        with patch('core.folder_policy.real',side_effect=AssertionError('resolved a folder that is not private')):
            self.assertEqual(private_reach.folders(self.root),[])


if __name__=='__main__':unittest.main()
