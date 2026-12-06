"""Build the synthetic tech company store: a fictional SaaS company's code and documents (about 5,000 files) and its notes.

The second measurement store beside bank_store.py, built differently on purpose: repos of uneven size (Go gRPC services,
Python data pipelines, a Kotlin Android app, a TypeScript web monorepo with packages, Terraform and a handbook), file kinds
the bank lacks (.tsx, .proto, .graphql, .tf, workflows, flag files), larger template pools, and notes shaped like agent
memory (gotchas that quote a command or an error, preferences, superseded chains). tech/model.json and tech/lexicon.json
drive the generator; tech/facts.jsonl and tech/notes.jsonl hold the model-written passages and notes, and the question
fixtures (tech/ask-tech.json, tech/retrieval-tech.json) name them. Nothing here reads or writes the user's store.

    python evaluation/tech_store.py generate --out ~/LivingMemory-bench/tech [--seed 1] [--scale 1.0]
    python evaluation/tech_store.py build --out ~/LivingMemory-bench/tech --model-from ~/LivingMemory [--skip-generate]
    python evaluation/tech_store.py check --out ~/LivingMemory-bench/tech
    python evaluation/tech_store.py catalog --out ~/LivingMemory-bench/tech   # the generated files per service, for writing facts

build makes OUT/store (domain `tech`, bound to OUT/corpus) the same way bank_store.py does (see store_kit.build).
"""
from __future__ import annotations
import argparse,json,re,sys
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import store_kit as kit
from store_kit import _rng,camel,kebab,pascal,snake,split_camel,upper,words,Unit,render,method,read_jsonl,splice,manifest,NOTE_TAGS,NOTE_TYPE_TAG,_guard
DATA=HERE/'tech'
DOMAIN='tech'
SEED=1
NAMESPACE='kestrelpine:'
TAGS=NOTE_TAGS|{'concern/preference'}
TYPE_TAG={**NOTE_TYPE_TAG,'preference':'concern/preference'}

def cap(text):
    """The sentence with its first letter raised, unless it starts with an identifier (an alert, metric, key or command)."""
    w=text.split(' ',1)[0]
    return text if re.search(r'[_./`]',w) or re.search(r'[A-Z]',w[1:]) else text[:1].upper()+text[1:]

class Company:
    """The seeded derivation of everything the files and notes mention: per-entity settings, codes, errors, alerts,
    commands and topics. A service is a backend repo, the Android app or one package of the web monorepo (its `id`)."""
    def __init__(self,seed=SEED,data=DATA):
        self.seed=seed
        self.model=json.loads((data/'model.json').read_text(encoding='utf-8'))
        self.lex=json.loads((data/'lexicon.json').read_text(encoding='utf-8'))
        self.services=self.model['services']
        for s in self.services:s['id']=s.get('package') or s['repo']
        self.by_id={s['id']:s for s in self.services}
        self.teams={t['id']:t for t in self.model['teams']}
        rng=_rng(seed,'people');names=sorted({f'{f} {l}' for f in self.lex['first_names'] for l in self.lex['last_names']});rng.shuffle(names)
        self.people={t:names[i*6:i*6+6] for i,t in enumerate(sorted(self.teams))}
        prefixes=set()
        for s in self.services:
            parts=s['id'].split('-');p=(parts[0][:2]+parts[-1][0]).upper() if len(parts)>1 else parts[0][:3].upper()
            while p in prefixes:p=p[:-1]+chr(ord(p[-1])+1)
            prefixes.add(p);s['prefix']=p
            s['detail']={e:self._entity(s,e) for e in s['entities']}

    def _entity(self,s,e):
        rng=_rng(self.seed,s['id'],e);lex=self.lex
        fields=list(lex['fields']);rng.shuffle(fields);fields=sorted(fields[:rng.randint(5,9)],key=lambda f:lex['fields'].index(f))
        if ['status','status'] not in fields:fields.insert(0,['status','status'])
        params=[]
        for name,unit,lo,hi in rng.sample(lex['params'],3):
            if s['lang']=='go':key=f"KP_{upper(snake(s['id']))}_{upper(snake(e))}_{upper(name)}"
            elif s['lang']=='python':key=f"{snake(s['id'])}.{snake(e)}.{name.replace(' ','_')}"
            elif s['lang']=='kotlin':key=f"android.{kebab(e)}.{name.replace(' ','-')}"
            else:key=f"{s['id']}.{camel(e)}.{camel(name)}"
            params.append({'name':name,'unit':unit,'value':self._value(rng,unit,lo,hi),'key':key,'const':upper(name),'range':[lo,hi]})
        reasons=rng.sample(lex['reasons'],3);verbs=rng.sample(lex['verbs'],4);events=rng.sample(lex['events'],3)
        d={'fields':fields,'params':params,'codes':[f"{s['prefix']}_{upper(snake(e))}_{r}" for r in reasons],
           'alerts':[f"{snake(s['id'])}_{snake(e)}_{c}" for c in rng.sample(lex['conditions'],2)],'events':events,'verbs':verbs,
           'topics':[f"kp.{s['id']}.{kebab(e)}.{ev}.v1" for ev in events],'table':snake(e)+'s','history':snake(e)+'_events',
           'endpoint':f"/v2/{kebab(e)}s",'rpcs':[pascal(v)+e for v in verbs[:3]],'flag':rng.choice(lex['flags']),
           'dep':rng.choice(s['depends']) if s['depends'] else s['id'],'other':words(rng.choice([x for x in s['entities'] if x!=e])),
           'job':f"{e}{rng.choice(['Compaction','Cleanup','Backfill','Reconcile','Expiry','Rebuild'])}Job",
           'metrics':[f"kp_{snake(s['id'])}_{snake(e)}_{x}" for x in ('requests_total','errors_total','latency_seconds','queue_depth')]}
        slots={'entity':words(e),'kentity':kebab(e),'repo':s['repo'],'table':d['table'],'rpc':d['rpcs'][0],'param':params[0]['name'],'value':params[0]['value']}
        d['errors']=[t.format(**dict(slots,code=c)) for t,c in zip(rng.sample(lex['error_messages'],2),d['codes'][1:])]
        d['cmds']=[t.format(**dict(slots,verb=v,env=rng.choice(lex['envs']))) for t,v in zip(rng.sample(lex['commands'],3),verbs)]
        return d

    @staticmethod
    def _value(rng,unit,lo,hi):
        n=rng.randint(lo,hi)
        if unit in ('ms','rps','MB') and n>=100:n=round(n,-1)
        return f'{n} percent' if unit=='percent' else str(n) if unit=='count' else f'{n} {unit}'

    def ctx(self,s,e,rng,**extra):
        """Slot values for one sentence about entity e of service s."""
        d=s['detail'][e];p=rng.choice(d['params']);k=rng.randrange(len(d['events']));j=rng.randrange(2)
        dep=self.by_id.get(d['dep'],s)
        c={'svc':s['name'],'repo':s['repo'],'purpose':s['purpose'],'entity':words(e),'Entity':e,'kentity':kebab(e),'other':d['other'],'dep':dep['name'],
           'param':p['name'],'key':p['key'],'value':p['value'],'alert':d['alerts'][j],'code':rng.choice(d['codes']),'error':d['errors'][j],
           'topic':d['topics'][k],'job':d['job'],'team':self.teams[s['team']]['name'],'person':rng.choice(self.people[s['team']]),
           'event':d['events'][k],'verb':rng.choice(d['verbs']),'table':d['table'],'flag':d['flag'],'env':rng.choice(self.lex['envs']),
           'rpc':rng.choice(d['rpcs']),'metric':rng.choice(d['metrics']),'cmd':rng.choice(d['cmds'])}
        c.update(extra);return c

    def say(self,kind,s,e,rng,n=1,**extra):
        """n sentences from the lexicon's `kind` templates, about entity e."""
        pool=self.lex[kind]
        return [cap(t.format(**self.ctx(s,e,rng,**extra))) for t in rng.sample(pool,min(n,len(pool)))]

    def para(self,kinds,s,e,rng,n=3,**extra):
        out=[]
        for _ in range(n):out+=self.say(rng.choice(kinds),s,e,rng,**extra)
        return ' '.join(dict.fromkeys(out))

# ---- files of one service --------------------------------------------------------------------------------------------------
SQL={'decimal':'NUMERIC(18,4)','string':'TEXT','status':'TEXT NOT NULL','timestamp':'TIMESTAMPTZ','date':'DATE','id':'UUID','int':'INTEGER'}
PROTO={'decimal':'string','string':'string','status':'string','timestamp':'google.protobuf.Timestamp','date':'string','id':'string','int':'int64'}
TS={'decimal':'number','string':'string','status':'string','timestamp':'string','date':'string','id':'string','int':'number'}

class ServiceWriter:
    def __init__(self,company,s):
        self.c=company;self.s=s;self.lang=s['lang'];self.files={}
        self.root=f"{s['repo']}/packages/{s['package']}" if s.get('package') else s['repo']

    def rng(self,*parts):return _rng(self.c.seed,self.s['id'],*parts)
    def put(self,rel,text):self.files[f'{self.root}/{rel}']=text

    def units(self,e):
        """Backend units per entity (Go and Python): the same responsibilities, named by each language's conventions."""
        c=self.c;s=self.s;d=s['detail'][e];rng=self.rng(e,'units');say=lambda k,n=1:c.say(k,s,e,rng,n)
        fields=[('id','id')]+[tuple(f) for f in d['fields']]
        consts=[(p['const'],p['key'],f"{cap(p['name'])}: {p['value']} by default.") for p in d['params']]
        dep=c.by_id.get(d['dep'],s);depc=pascal(dep['id'])+'Client';limit=d['params'][0]
        U={}
        U['model']=Unit(e,[c.para(['overview'],s,e,rng,2)]+say('rule'),fields=fields)
        U['store']=Unit(f'{e}Store',[f'Postgres storage for {words(e)} rows in {d["table"]}; every change appends to {d["history"]}.']+say('overview'),
            methods=[method('Get',[f'Loads one {words(e)} by id.'],[('ret',f'self.db.queryRow("SELECT * FROM {d["table"]} WHERE id = $1 AND workspace_id = $2", id, workspaceId)')],[('workspaceId','id'),('id','id')],e),
                     method('Insert',[say('comment')[0]],[('do',f'self.db.exec("INSERT INTO {d["history"]} (entity_id, status, at) VALUES ($1, $2, now())", item.id, item.status)'),('do',f'self.db.upsert("{d["table"]}", item)')],[('item',e)]),
                     method('ListStale',[f'{cap(words(e))} rows not touched since the cutoff, oldest first, at most limit rows.'],[('ret',f'self.db.query("SELECT * FROM {d["table"]} WHERE updated_at < $1 ORDER BY updated_at LIMIT $2", cutoff, limit)')],[('cutoff','timestamp'),('limit','int')],'List')])
        ms=[method('Create',[f'Creates a {words(e)} for a workspace.']+say('rule'),[('do','self.validator.Check(req)'),('note',say('comment')[0]),
              ('if',f'self.quota.Remaining(req.workspaceId, "{kebab(e)}") <= 0',[('ret',f'self.fail("{d["codes"][0]}")')]),
              ('do','item = self.mapper.FromRequest(req)'),('do','self.store.Insert(item)'),('do',f'self.events.Publish("{d["topics"][0]}", item.id)'),('ret','item')],[('req',f'{e}Request')],e)]
        for v,rpc in zip(d['verbs'][:3],d['rpcs']):
            ms.append(method(rpc,[f'{cap(v)}s one {words(e)}.']+say('comment',2),
                [('do','item = self.store.Get(workspaceId, id)'),('if','item == null',[('ret',f'self.fail("{d["codes"][1]}")')]),
                 ('if',f'self.flags.Enabled("{d["flag"]}") && item.version < self.minVersion',[('note',say('comment')[0]),('ret',f'self.fail("{d["codes"][2]}")')]),
                 ('do',f'self.{camel(depc)}.{pascal(v)}(item)'),('do',f'item.status = "{rng.choice(c.lex["statuses"])}"'),('do','self.store.Insert(item)'),
                 ('do',f'self.events.Publish("{rng.choice(d["topics"])}", item.id)'),('ret','item')],[('workspaceId','id'),('id','id')],e))
        U['service']=Unit(f'{e}Service',[c.para(['overview','rule'],s,e,rng,3)],consts=consts,methods=ms)
        U['handler']=Unit(f'{e}Handler',[f'Serves the {words(e)} API under {d["endpoint"]} and its gRPC methods.']+say('overview'),
            methods=[method(rpc,[f'{rpc} maps {d["codes"][1]} to NotFound and {d["codes"][2]} to FailedPrecondition.'],[('ret',f'self.service.{rpc}(req.workspaceId, req.id)')],[('req',f'{rpc}Request')],f'{e}Response') for rpc in d['rpcs']])
        checks=[('if','req.workspaceId == null',[('ret',f'self.invalid("{d["codes"][0]}", "workspace id is required")')])]
        for p in d['params'][:2]:checks.append(('if',f'req.size > self.limits.Get("{p["key"]}")',[('note',f'{cap(p["name"])} is {p["value"]}.'),('ret',f'self.invalid("{d["codes"][2]}", "over the {p["name"]}")')]))
        U['validate']=Unit(f'{e}Validator',[f'Checks a {words(e)} request before it reaches the service.']+say('rule'),methods=[method('Check',say('comment'),checks,[('req',f'{e}Request')])])
        U['events']=Unit(f'{e}Event',[f'Published on {", ".join(d["topics"])}.']+say('ops'),fields=[('id','id'),('workspaceId','id'),('status','status'),('version','int'),('occurredAt','timestamp')])
        U['consumer']=Unit(f'{e}Consumer',[f'Consumes {d["topics"][0]} from {dep["name"]}.']+say('ops'),
            methods=[method('Handle',say('comment',2),[('if','self.seen(event.id, event.version)',[('note','Redelivered events are skipped: the version is already applied.'),('ret','null')]),('do','self.service.Apply(event)')],[('event',f'{e}Event')])])
        U['errors']=Unit(f'{e}Error',[f'Errors of the {words(e)} API. Clients see one of these codes.'],consts=[('CODE_'+str(i+1),code,msg) for i,(code,msg) in enumerate(zip(d['codes'],['the workspace quota is used up']+d['errors']))],fields=[('code','string'),('message','string')])
        U['policy']=Unit(f'{e}Policy',[c.para(['rule'],s,e,rng,3)],consts=consts,
            methods=[method(f'Within{pascal(p["name"])}',[f'True when the {words(e)} is within the {p["name"]} ({p["value"]}).'],[('ret',f'item.size <= self.limits.Get("{p["key"]}")')],[('item',e)],'bool') for p in d['params']])
        U['client']=Unit(f'{e}{depc}',[f'Calls {dep["name"]} for {words(e)} work.']+say('comment'),
            methods=[method(pascal(v),[f'Asks {dep["name"]} to {v} the {words(e)}; retried with jitter on Unavailable only.'],[('ret',f'self.conn.invoke("/kp.{snake(dep["id"])}.v1/{pascal(v)}", item)')],[('item',e)],'Response') for v in d['verbs'][:2]])
        U['metrics']=Unit(f'{e}Metrics',[f'Counters and histograms for {words(e)} work; the {d["alerts"][0]} and {d["alerts"][1]} alerts read them.'],
            methods=[method('Observe',['Records one request outcome and its latency.'],[('do',f'self.registry.counter("{d["metrics"][0]}", "outcome", outcome).inc()'),('do',f'self.registry.histogram("{d["metrics"][2]}").observe(seconds)')],[('outcome','string'),('seconds','int')])])
        return U

    GO={'model':'model','store':'store','service':'service','handler':'handler','validate':'validate','events':'events','consumer':'consumer','errors':'errors','policy':'policy','client':'client','metrics':'metrics'}
    PY={'model':'models','store':'store','service':'service','handler':'api','validate':'validation','events':'events','consumer':'consumers','errors':'errors','policy':'policy','client':'clients','metrics':'metrics'}

    def backend(self):
        s=self.s;c=self.c
        for i,e in enumerate(s['entities'],1):
            d=s['detail'][e];U=self.units(e);pkg=snake(e).replace('_','')
            for kind,u in U.items():
                if self.lang=='go':self.put(f'internal/{pkg}/{self.GO[kind]}.go',render(u,'go',pkg))
                else:self.put(f'src/{snake(s["id"])}/{snake(e)}/{self.PY[kind]}.py',render(u,'python',''))
            self.tests(e);self.migration(i,e);self.entity_docs(e)
            if self.lang=='go':self.proto(e)
            else:self.dag(e)
        self.service_docs();self.config();self.workflows()

    def tests(self,e):
        s=self.s;d=s['detail'][e];rng=self.rng(e,'tests')
        for kind in ('service','handler'):
            cases=[(f'{kind} rejects a {words(e)} over the {p["name"]}',[f'set {p["key"]} to its default ({p["value"]})','send a request one over the limit',f'expect {rng.choice(d["codes"])}']) for p in d['params'][:2]]
            cases+=[(f'{kind} {ev} event is published once',[f'{d["rpcs"][0]} twice with the same request id',f'expect one message on kp.{s["id"]}.{kebab(e)}.{ev}.v1']) for ev in d['events'][:2]]
            cases.append((f'{kind} returns {d["codes"][1]} for an unknown id',['call with a random id',f'expect the error line: {d["errors"][0]}']))
            if self.lang=='go':
                body=[f'package {snake(e).replace("_","")}','','import "testing"']
                for t,steps in cases:body+=['',f'func Test{pascal(re.sub(r"[^A-Za-z0-9 ]","",t))}(t *testing.T) {{']+[f'\t// {x}' for x in steps]+['\tt.Skip("fixture pending")','}']
                self.put(f'internal/{snake(e).replace("_","")}/{kind}_test.go','\n'.join(body)+'\n')
            else:
                body=[f'"""Tests for the {words(e)} {kind}."""','import pytest','']
                for t,steps in cases:body+=[f'def test_{snake(pascal(re.sub(r"[^A-Za-z0-9 ]","",t)))}(client):']+[f'    # {x}' for x in steps]+['    assert client is not None','']
                self.put(f'tests/{snake(e)}/test_{kind}.py','\n'.join(body))

    def migration(self,i,e):
        s=self.s;d=s['detail'][e];rng=self.rng(e,'sql')
        cols=['    id UUID PRIMARY KEY','    workspace_id UUID NOT NULL']+[f'    {snake(f)} {SQL[t]}' for f,t in d['fields'] if snake(f) not in ('id','workspace_id')]
        cols+=['    version INTEGER NOT NULL DEFAULT 1','    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()']
        text=f'-- {cap(words(e))} rows owned by {s["name"]}.\n-- {self.c.say("overview",s,e,rng)[0]}\nCREATE TABLE {d["table"]} (\n'+',\n'.join(dict.fromkeys(cols))+'\n);\n\n'
        text+=f'CREATE INDEX {d["table"]}_workspace_updated ON {d["table"]} (workspace_id, updated_at);\n\nCREATE TABLE {d["history"]} (\n    entity_id UUID NOT NULL,\n    status TEXT NOT NULL,\n    at TIMESTAMPTZ NOT NULL\n);\n'
        self.put(f'migrations/{i:04d}_create_{d["table"]}.up.sql',text)

    def proto(self,e):
        s=self.s;d=s['detail'][e];rng=self.rng(e,'proto');pk=snake(s['id'])
        L=[f'// {self.c.say("overview",s,e,rng)[0]}','syntax = "proto3";','',f'package kp.{pk}.v1;','','import "google/protobuf/timestamp.proto";','',f'option go_package = "{self.c.model["host"]}/{s["repo"]}/gen/{pk}v1";','',f'message {e} {{','  string id = 1;','  string workspace_id = 2;']
        L+=[f'  {PROTO[t]} {snake(f)} = {n};' for n,(f,t) in enumerate([x for x in d['fields'] if snake(x[0]) not in ('id','workspace_id')],3)]+['}','']
        L+=[f'service {e}Service {{']
        for rpc in d['rpcs']:L+=[f'  // {self.c.say("comment",s,e,rng)[0]}',f'  rpc {rpc}({rpc}Request) returns ({e});']
        L+=['}','']
        for rpc in d['rpcs']:L+=[f'message {rpc}Request {{','  string workspace_id = 1;','  string id = 2;','}','']
        self.put(f'proto/kp/{pk}/v1/{snake(e)}.proto','\n'.join(L))

    def dag(self,e):
        s=self.s;d=s['detail'][e];rng=self.rng(e,'dag');c=self.c
        L=[f'"""{c.say("ops",s,e,rng)[0]}','',c.para(['overview','rule'],s,e,rng,2),'"""','from datetime import timedelta','from kp_pipelines import Pipeline, task','',
           f'pipeline = Pipeline("{snake(s["id"])}_{snake(e)}", schedule="{rng.choice(["*/15 * * * *","0 * * * *","30 2 * * *","0 */6 * * *"])}", retries={rng.randint(1,5)}, retry_delay=timedelta(minutes={rng.choice([2,5,10])}))','']
        for v in d['verbs'][:3]:L+=['@task(pipeline)',f'def {v}_{snake(e)}(batch):',f'    """{c.say("comment",s,e,rng)[0]}."""',f'    return batch.{v}(table="{d["table"]}")','']
        self.put(f'dags/{snake(e)}_dag.py','\n'.join(L))

    def entity_docs(self,e):
        s=self.s;c=self.c;d=s['detail'][e];team=c.teams[s['team']];r=self.rng(e,'doc')
        page=[f'# {cap(words(e))}','',c.para(['overview'],s,e,r,3),'','## Rules','',c.para(['rule'],s,e,r,4),'','## Settings','','| Setting | Default |','| --- | --- |']
        page+=[f'| `{p["key"]}` | {p["value"]} |' for p in d['params']]+['','## Events','']+[f'- `{t}`' for t in d['topics']]+['','## Errors','']
        page+=[f'- `{code}`' for code in d['codes']]+['','## Operations','',c.para(['ops'],s,e,r,3),'']
        self.put(f'docs/{"features" if self.lang=="kotlin" else "entities"}/{kebab(e)}.md','\n'.join(page))
        for a,err in zip(d['alerts'],d['errors']):
            r=self.rng('runbook',a)
            rb=[f'# Runbook: {a}','',f'Service: {s["name"]}. Owner: {team["name"]}. Dashboard: `{d["metrics"][2]}`.','','## When it fires','',c.say('symptom',s,e,r,alert=a,error=err)[0],'',f'Typical log line: `{err}`','','## Steps','']
            rb+=[f'{i}. {x}' for i,x in enumerate(c.say('step',s,e,r,5,alert=a,error=err),1)]+['','## Roll back','',c.say('rollback',s,e,r,alert=a)[0],'']
            self.put(f'docs/runbooks/{kebab(a)}.md','\n'.join(rb))

    def service_docs(self):
        s=self.s;c=self.c;E=s['entities'];team=c.teams[s['team']];R=lambda *p:self.rng('svcdoc',*p);rng=R('readme');lead=c.people[s['team']][0]
        deps=[c.by_id[x] for x in s['depends'] if x in c.by_id]
        readme=[f'# {s["name"]}','',f'{s["name"]} {s["purpose"]}. Team: {team["name"]}. Technical lead: {lead}.','','## What lives here','']
        readme+=[f'- **{cap(words(e))}**: '+c.say('overview',s,e,R('own',e))[0] for e in E]
        readme+=['','## Depends on','']+[f'- {x["name"]} (`{x["repo"]}`), {rng.choice(["over gRPC","through events","over HTTP","through the warehouse"])}' for x in deps]
        readme+=['','## Local development','']+[f'- `{cmd}`' for cmd in s['detail'][E[0]]['cmds']]+['',c.para(['ops'],s,E[0],rng,2),'']
        self.put('README.md','\n'.join(readme))
        conf=[f'# {s["name"]} configuration','','Defaults below; each environment overrides them in `config/ENV.yaml`.','']
        for e in E:
            conf+=[f'## {cap(words(e))}','','| Key | Default | What it controls |','| --- | --- | --- |']+[f'| `{p["key"]}` | {p["value"]} | The {p["name"]} for {words(e)} requests. |' for p in s['detail'][e]['params']]+['',c.say('rule',s,e,R('conf',e))[0],'']
        self.put('docs/configuration.md','\n'.join(conf))
        errs=[f'# {s["name"]} errors','','| Code | Entity | Example |','| --- | --- | --- |']
        for e in E:
            d=s['detail'][e];errs+=[f'| `{code}` | {words(e)} | {ex} |' for code,ex in zip(d['codes'],['quota used up']+[f'`{x}`' for x in d['errors']])]
        self.put('docs/errors.md','\n'.join(errs)+'\n')
        slo=[f'# {s["name"]} service level objectives','']
        for e in E[:5]:slo+=[f'## {cap(words(e))}','']+[f'- {x}' for x in c.say('slo',s,e,R('slo',e),2)]+['']
        self.put('docs/slo.md','\n'.join(slo))
        for i in range(1,self.rng('nadr').randint(3,7)+1):
            e=E[(i*3)%len(E)];r=R('adr',i)
            adr=[f'# {i:04d}. {c.say("adr_decision",s,e,r)[0].rstrip(".")}','',f'Status: {r.choice(["Accepted","Accepted","Superseded","Proposed","Rejected"])}. Date: 202{r.randint(3,6)}-{r.randint(1,12):02d}-{r.randint(1,28):02d}. Deciders: {", ".join(r.sample(c.people[s["team"]],2))}.','','## Context','',c.para(['adr_context'],s,e,r,2),'','## Decision','',c.para(['adr_decision'],s,e,r,2),'','## Consequences','',c.para(['adr_consequence'],s,e,r,2),'']
            self.put(f'docs/adr/{i:04d}-{kebab(e)}.md','\n'.join(adr))
        for topic in ('architecture','data-model','failure-modes'):
            r=R('design',topic);page=[f'# {s["name"]}: {topic.replace("-"," ")}','']
            for e in r.sample(E,min(4,len(E))):page+=[f'## {cap(words(e))}','',c.para(['overview','rule','ops'],s,e,r,4),'']
            self.put(f'docs/design/{topic}.md','\n'.join(page))
        ch=['# Changelog','']
        for i in range(10,0,-1):
            r=R('changelog',i);e=r.choice(E);ch+=[f'## v{r.randint(1,4)}.{i}.0','',f'- {c.say("adr_decision",s,e,r)[0]}',f'- Fixed: {c.say("incident_cause",s,e,r)[0]}','']
        self.put('CHANGELOG.md','\n'.join(ch))

    def config(self):
        s=self.s;c=self.c
        lines=[f'# {s["name"]} defaults. docs/configuration.md explains each key.',f'service: {s["id"]}']
        for e in s['entities']:lines+=[f'# {words(e)}']+[f'{p["key"]}: "{p["value"]}"' for p in s['detail'][e]['params']]
        self.put('config/default.yaml','\n'.join(lines)+'\n')
        for env in c.lex['envs']:
            rng=self.rng('env',env);L=[f'# {env} overrides. Keys not listed come from default.yaml.']
            for e in rng.sample(s['entities'],min(3,len(s['entities']))):
                p=rng.choice(s['detail'][e]['params']);L.append(f'{p["key"]}: "{c._value(rng,p["unit"],*p["range"])}"')
            L+=[f'replicas: {rng.randint(3,12) if env=="prod" else 1}',f'log_level: {"info" if env in ("prod","canary") else "debug"}']
            self.put(f'config/{env}.yaml','\n'.join(L)+'\n')
        rng=self.rng('flags');F=['# Feature flags read at startup and refreshed every minute.','flags:']
        for e in s['entities']:
            d=s['detail'][e];F+=[f'  {d["flag"]}-{kebab(e)}:',f'    default: {rng.choice(["false","false","true"])}',f'    owner: {rng.choice(c.people[s["team"]])}',f'    # {c.say("comment",s,e,rng)[0]}']
        self.put('config/flags.yaml','\n'.join(F)+'\n')
        if s['lang'] in ('go','python'):
            api=['openapi: 3.0.3','info:',f'  title: {s["name"]} API','  version: "2.0"','paths:']
            for e in s['entities']:
                d=s['detail'][e]
                api+=[f'  {d["endpoint"]}/{{id}}:','    get:',f'      operationId: get{e}',f'      summary: Returns one {words(e)}.','      responses:','        "200":',f'          description: The {words(e)}.','        "404":',f'          description: No {words(e)} has this id ({d["codes"][1]}).']
            self.put('api/openapi.yaml','\n'.join(api)+'\n')

    def workflows(self):
        s=self.s;rng=self.rng('ci');test={'go':'go test ./...','python':'pytest -q','kotlin':'./gradlew testDebugUnitTest','typescript':'pnpm -r test'}[s['lang']]
        self.put('.github/workflows/ci.yml',f'# Runs on every pull request to {s["repo"]}.\nname: ci\non: [pull_request]\njobs:\n  test:\n    runs-on: ubuntu-latest\n    timeout-minutes: {rng.choice([10,15,20,30])}\n    steps:\n      - uses: actions/checkout@v4\n      - run: {test}\n')
        if s['lang'] in ('go','python'):
            self.put('.github/workflows/deploy.yml',f'# Deploys {s["name"]} to staging on merge, then to prod after the canary holds.\nname: deploy\non:\n  push:\n    branches: [main]\njobs:\n  canary:\n    runs-on: ubuntu-latest\n    environment: canary\n    steps:\n      - run: kpctl deploy {s["id"]} --env canary --wait {rng.choice([10,15,30])}m\n  prod:\n    needs: canary\n    environment: prod\n    runs-on: ubuntu-latest\n    steps:\n      - run: kpctl deploy {s["id"]} --env prod\n')

    def android(self):
        s=self.s;c=self.c;base='app/src/main/java/dev/kestrelpine/android'
        for e in s['entities']:
            d=s['detail'][e];rng=self.rng(e,'kt');pkg=snake(e).replace('_','');say=lambda k,n=1:c.say(k,s,e,rng,n)
            consts=[(p['const'],p['key'],f"{cap(p['name'])}: {p['value']} by default.") for p in d['params']]
            vm=Unit(f'{e}ViewModel',[c.para(['overview'],s,e,rng,2)],consts=consts,methods=[method(camel(rpc),[f'Calls {rpc} and updates the screen state.']+say('comment'),
                [('do','state.value = UiState.Loading'),('do',f'result = repository.{camel(rpc)}(id)'),('if','result.isFailure',[('note',say('comment')[0]),('do',f'state.value = UiState.Error("{d["codes"][1]}")')])],[('id','id')]) for rpc in d['rpcs'][:2]])
            repo=Unit(f'{e}Repository',[f'Reads {words(e)} data from the offline cache first, then the gateway.']+say('rule'),methods=[method(camel(rpc),[f'{rpc} through the gateway; queued offline when there is no network.'],[('ret',f'api.{camel(rpc)}(id)')],[('id','id')],'Result') for rpc in d['rpcs'][:2]])
            api=Unit(f'{e}Api',[f'Gateway calls for {words(e)} under {d["endpoint"]}.'],methods=[method(camel(rpc),[say('comment')[0]],[('ret',f'http.post("{d["endpoint"]}/" + id + ":{kebab(rpc)}")')],[('id','id')],'Result') for rpc in d['rpcs'][:2]])
            model=Unit(f'{e}State',[f'What the {words(e)} screen shows.'],fields=[('id','id')]+[tuple(f) for f in d['fields']][:5])
            for u in (vm,repo,api,model):self.put(f'{base}/{pkg}/{u.name}.kt',render(u,'kotlin',f'dev.kestrelpine.android.{pkg}'))
            screen=[f'package dev.kestrelpine.android.{pkg}','','import androidx.compose.runtime.Composable','',f'// {say("overview")[0]}','@Composable',f'fun {e}Route(viewModel: {e}ViewModel) {{',f'    // {say("comment")[0]}',f'    val state = viewModel.state.collectAsState()',f'    {e}Content(state.value, onRetry = {{ viewModel.{camel(d["rpcs"][0])}(state.value.id) }})','}','']
            self.put(f'{base}/{pkg}/{e}Route.kt','\n'.join(screen))
            test=[f'package dev.kestrelpine.android.{pkg}','','import org.junit.Test','',f'class {e}ViewModelTest {{']
            for p in d['params'][:2]:test+=['    @Test',f'    fun respects{pascal(p["name"])}() {{',f'        // {p["key"]} defaults to {p["value"]}','    }','']
            test.append('}');self.put(f'app/src/test/java/dev/kestrelpine/android/{pkg}/{e}ViewModelTest.kt','\n'.join(test)+'\n')
            self.entity_docs(e)
        self.service_docs();self.config();self.workflows()
        r=self.rng('release');self.put('docs/release-process.md','# Android release process\n\n'+'\n'.join(f'{i}. {x}' for i,x in enumerate(c.say('howto_step',s,s['entities'][0],r,6),1))+'\n')

    def web(self):
        s=self.s;c=self.c
        for e in s['entities']:
            d=s['detail'][e];rng=self.rng(e,'tsx');k=kebab(e);say=lambda kind,n=1:c.say(kind,s,e,rng,n);p0=d['params'][0]
            comp=['/**']+[f' * {x}' for x in say('overview')+say('rule')]+[' */',"import { useState } from 'react';",f"import {{ use{e} }} from './use{e}';",f"import type {{ {e}Props }} from './types';",'',
                  f'export function {e}({{ workspaceId, onClose }}: {e}Props) {{',f'  const {{ data, error, isLoading }} = use{e}(workspaceId);','  const [open, setOpen] = useState(false);',f'  // {say("comment")[0]}',
                  f'  if (error) return <ErrorNotice code="{d["codes"][1]}" onRetry={{() => setOpen(false)}} />;','  if (isLoading) return <Spinner />;','  return (',f'    <section aria-label="{words(e)}" data-flag="{d["flag"]}">',
                  f'      {{data.items.map((item) => <{e}Row key={{item.id}} item={{item}} onSelect={{() => setOpen(!open)}} />)}}','      <button onClick={onClose}>Close</button>','    </section>','  );','}','']
            self.put(f'src/{k}/{e}.tsx','\n'.join(comp))
            hook=[f'// {say("comment")[0]}',"import { useQuery } from '@tanstack/react-query';",f"import {{ {e}Client }} from './api';",'']
            hook+=[f'/** {cap(p["name"])}: {p["value"]} by default. */\nexport const {p["const"]} = "{p["key"]}";' for p in d['params']]
            hook+=['',f'export function use{e}(workspaceId: string) {{',f"  return useQuery({{ queryKey: ['{k}', workspaceId], queryFn: () => new {e}Client().list(workspaceId), retry: {rng.randint(0,3)} }});",'}','']
            self.put(f'src/{k}/use{e}.ts','\n'.join(hook))
            client=Unit(f'{e}Client',[f'GraphQL calls for {words(e)} data.']+say('comment'),methods=[method('list',[f'Lists {words(e)} items for a workspace.'],[('ret',f'self.gql.request("{e}List", workspaceId)')],[('workspaceId','id')],'List')]+
                        [method(camel(rpc),[f'Runs the {rpc} mutation; the server answers {d["codes"][2]} when the {p0["name"]} is exceeded.'],[('ret',f'self.gql.request("{rpc}", id)')],[('id','id')],'Result') for rpc in d['rpcs'][:2]])
            self.put(f'src/{k}/api.ts',render(client,'typescript',''))
            self.put(f'src/{k}/types.ts',render(Unit(f'{e}Props',[f'Props of the {words(e)} component.'],fields=[('workspaceId','id'),('onClose','string')]+[tuple(f) for f in d['fields']][:4]),'typescript',''))
            q=[f'# {say("overview")[0]}',f'query {e}List($workspaceId: ID!, $first: Int = {rng.choice([20,25,50,100])}) {{',f'  {camel(e)}s(workspaceId: $workspaceId, first: $first) {{','    id','    status','    updatedAt','  }','}','']
            for rpc in d['rpcs'][:2]:q+=[f'mutation {rpc}($id: ID!) {{',f'  {camel(rpc)}(id: $id) {{','    id','    status','  }','}','']
            self.put(f'src/{k}/queries.graphql','\n'.join(q))
            t=[f"import {{ render, screen }} from '@testing-library/react';",f"import {{ {e} }} from './{e}';",'',f"describe('{e}', () => {{"]
            t+=[f"  it('shows {d['codes'][1]} when the request fails', () => {{",f'    render(<{e} workspaceId="w1" onClose={{() => {{}}}} />);',f"    expect(screen.getByRole('region', {{ name: '{words(e)}' }})).toBeTruthy();",'  });','});','']
            self.put(f'src/{k}/{e}.test.tsx','\n'.join(t))
            st=[f"import type {{ Meta }} from '@storybook/react';",f"import {{ {e} }} from './{e}';",'',f"export default {{ title: '{s['name']}/{e}', component: {e} }} satisfies Meta<typeof {e}>;",'',f"// {say('comment')[0]}",f"export const Default = {{ args: {{ workspaceId: 'demo' }} }};",'']
            self.put(f'src/{k}/{e}.stories.tsx','\n'.join(st))
            if rng.random()<.5:self.entity_docs(e)
        self.service_docs();self.config()

    def all(self):
        if self.lang in ('go','python'):self.backend()
        elif self.lang=='kotlin':self.android()
        else:self.web()
        return self.files

# ---- shared repos -------------------------------------------------------------------------------------------------------------
def web_root(c):
    S=[s for s in c.services if s['repo']=='web'];r=_rng(c.seed,'webroot')
    files={'web/README.md':'# Kestrelpine web\n\nThe browser client, one pnpm workspace. Packages:\n\n'+'\n'.join(f'- `packages/{s["package"]}`: {s["name"]}, which {s["purpose"]}.' for s in S)+'\n\n## Commands\n\n- `pnpm install`\n- `pnpm -r test`\n- `pnpm --filter editor dev`\n',
           'web/.github/workflows/ci.yml':'# Lint, type-check and test every package on pull requests.\nname: ci\non: [pull_request]\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/checkout@v4\n      - run: pnpm install --frozen-lockfile\n      - run: pnpm -r lint\n      - run: pnpm -r test\n'}
    files['web/docs/architecture.md']='# Web client architecture\n\n'+'\n\n'.join(c.para(['overview','ops','rule'],x,x['entities'][0],r,3) for x in S)+'\n'
    return files

def infra(c):
    """infra: Terraform modules and environment stacks, alert rules and platform notes per backend service."""
    files={'infra/README.md':'# Infrastructure\n\nTerraform for every backend service. Plan with `terraform -chdir=envs/staging plan`; apply happens in CI only.\n'}
    for s in c.services:
        if s['lang'] not in ('go','python'):continue
        r=_rng(c.seed,'infra',s['id']);i=s['id'];sn=snake(i);E=s['entities']
        files[f'infra/modules/{i}/main.tf']=f'# {s["name"]}: {s["purpose"]}.\nresource "kubernetes_deployment" "{sn}" {{\n  metadata {{\n    name = "{i}"\n  }}\n  spec {{\n    replicas = var.replicas\n  }}\n}}\n\nresource "aws_db_instance" "{sn}" {{\n  identifier     = "{i}-${{var.env}}"\n  instance_class = var.db_class\n  allocated_storage = {r.choice([50,100,200,500])}\n}}\n'
        files[f'infra/modules/{i}/variables.tf']=f'variable "env" {{\n  type = string\n}}\n\nvariable "replicas" {{\n  type    = number\n  default = {r.randint(2,6)}\n}}\n\nvariable "db_class" {{\n  type        = string\n  default     = "{r.choice(["db.r6g.large","db.r6g.xlarge","db.t4g.medium"])}"\n  description = "{c.say("ops",s,E[0],r)[0].replace(chr(34),chr(39))}"\n}}\n'
        files[f'infra/modules/{i}/outputs.tf']=f'output "db_endpoint" {{\n  value = aws_db_instance.{sn}.endpoint\n}}\n'
        for env in ('staging','prod'):
            files[f'infra/envs/{env}/{i}.tf']=f'# {s["name"]} in {env}.\nmodule "{sn}" {{\n  source   = "../../modules/{i}"\n  env      = "{env}"\n  replicas = {r.randint(4,16) if env=="prod" else 2}\n}}\n'
        rules=[f'# Alert rules for {s["name"]}. Every alert links its runbook in the service repo.','groups:',f'  - name: {i}','    rules:']
        for e in E:
            d=s['detail'][e]
            for a in d['alerts']:rules+=[f'      - alert: {a}',f'        expr: rate({d["metrics"][1]}[5m]) > {r.choice([0.01,0.02,0.05,0.1])}',f'        for: {r.choice([5,10,15])}m','        annotations:',f'          runbook: {s["repo"]}/docs/runbooks/{kebab(a)}.md']
        files[f'infra/alerts/{i}.yaml']='\n'.join(rules)+'\n'
        files[f'infra/docs/{i}.md']=f'# {s["name"]} platform notes\n\n'+c.para(['ops'],s,E[0],r,4)+'\n'
    return files

def handbook(c,scale=1.0):
    """handbook: RFCs, postmortems, design reviews, meeting notes, release notes, product specs, glossary, how-tos,
    onboarding, on-call pages, retros and team and service pages."""
    files={};S=c.services;R=lambda *p:_rng(c.seed,'hb',*p);n=lambda k:max(1,int(k*scale))
    def pick(r):s=r.choice(S);return s,r.choice(s['entities'])
    def date(r,lo=3,hi=6):return f'202{r.randint(lo,hi)}-{r.randint(1,12):02d}-{r.randint(1,28):02d}'
    for i in range(1,n(200)+1):
        r=R('rfc',i);s,e=pick(r)
        files[f'handbook/rfcs/{i:04d}-{s["id"]}-{kebab(e)}.md']='\n'.join([f'# RFC {i}: {words(e)} in {s["name"]}','',f'Author: {r.choice(c.people[s["team"]])}. Status: {r.choice(["Draft","In review","Accepted","Accepted","Withdrawn"])}.','','## Problem','',c.para(['adr_context','ops'],s,e,r,3),'','## Proposal','',c.para(['adr_decision','rule'],s,e,r,4),'','## Rollout','',c.para(['ops'],s,e,r,2),'','## Open questions','',c.say('adr_consequence',s,e,r)[0],''])
    for i in range(1,n(230)+1):
        r=R('pm',i);s,e=pick(r);dt=date(r);d=s['detail'][e];err=r.choice(d['errors'])
        files[f'handbook/postmortems/{dt}-{s["id"]}-{kebab(e)}.md']='\n'.join([f'# Postmortem: {s["name"]} {words(e)} incident, {dt}','',f'Severity: SEV{r.randint(1,3)}. Incident commander: {r.choice(c.people[s["team"]])}.','','## Summary','',c.say('incident_summary',s,e,r,error=err)[0],'','## What users saw','','```',err,'```','','## Timeline (UTC)','']+[f'- {r.randint(0,23):02d}:{r.randint(0,59):02d} {x}' for x in c.say('step',s,e,r,4,error=err)]+['','## Root cause','',c.para(['incident_cause'],s,e,r,2,error=err),'','## Action items','']+[f'- [ ] {x}' for x in c.say('incident_action',s,e,r,3)]+[''])
    for i in range(1,n(110)+1):
        r=R('review',i);s,e=pick(r)
        files[f'handbook/design-reviews/{i:03d}-{s["id"]}.md']='\n'.join([f'# Design review: {s["name"]} {words(e)}','',f'Reviewers: {", ".join(r.sample(c.people[r.choice(sorted(c.teams))],2))}.','','## Summary','',c.para(['overview','rule'],s,e,r,3),'','## Concerns','']+[f'- {x}' for x in c.say('adr_consequence',s,e,r,3)]+['','## Outcome','',c.say('adr_decision',s,e,r)[0],''])
    for i in range(1,n(650)+1):
        r=R('meet',i);s,e=pick(r);topic=r.choice(c.lex['meeting_topics']);dt=date(r,4,6)
        files[f'handbook/meetings/{s["team"]}/{dt}-{topic.replace(" ","-")}-{i}.md']='\n'.join([f'# {c.teams[s["team"]]["name"]} {topic}, {dt}','',f'Present: {", ".join(r.sample(c.people[s["team"]],3))}.','','## Notes','',c.para(['ops','rule','adr_context','product'],s,e,r,3),'','## Decided','',c.say('adr_decision',s,e,r)[0],'','## Follow-ups','']+[f'- {r.choice(c.people[s["team"]])}: {x}' for x in c.say('incident_action',s,e,r,2)]+[''])
    for i in range(1,n(430)+1):
        r=R('rel',i);s,e=pick(r)
        files[f'handbook/release-notes/{s["id"]}/{i:04d}.md']='\n'.join([f'# {s["name"]} {r.randint(1,4)}.{r.randint(0,60)}.{r.randint(0,9)}','','## New','']+[f'- {x}' for x in c.say('product',s,e,r,2)]+['','## Fixed','']+[f'- {x}' for x in c.say('incident_cause',s,e,r,1)]+[''])
    for i in range(1,n(130)+1):
        r=R('spec',i);s,e=pick(r)
        files[f'handbook/product-specs/{i:03d}-{kebab(e)}.md']='\n'.join([f'# Spec: {words(e)} for {s["name"]}','',f'Product owner: {r.choice(c.people[s["team"]])}.','','## User problem','',c.para(['product'],s,e,r,2),'','## Requirements','']+[f'- {x}' for x in c.say('product',s,e,r,4)]+['','## Limits','',c.say('rule',s,e,r)[0],''])
    for s in S:
        for e in s['entities']:
            r=R('gl',s['id'],e)
            if r.random()<.6:
                term=f'{words(e)} {r.choice(["lease","tombstone","fan-out","compaction","shadow write","backfill","grace window","replay"])}'
                files[f'handbook/glossary/{kebab(term)}-{s["prefix"].lower()}.md']=f'# {term}\n\n'+c.say('glossary',s,e,r,term=term,meaning=r.choice(c.lex['meanings']))[0]+'\n'
        files[f'handbook/services/{s["id"]}.md']='\n'.join([f'# {s["name"]}','',f'{s["name"]} {s["purpose"]}.',f'Team: {c.teams[s["team"]]["name"]}. Language: {s["lang"]}. Code: `{s["repo"]}`'+(f' (package `{s["package"]}`).' if s.get('package') else '.'),'','## Parts','']+[f'- {words(e)}' for e in s['entities']]+[''])
        r=R('oncall',s['id']);e=r.choice(s['entities'])
        files[f'handbook/oncall/{s["id"]}.md']='\n'.join([f'# On call for {s["name"]}','',c.para(['ops'],s,e,r,3),'','## First steps','']+[f'{j}. {x}' for j,x in enumerate(c.say('step',s,e,r,4),1)]+[''])
    for t,team in c.teams.items():
        files[f'handbook/teams/{t}.md']=f'# {team["name"]}\n\nMembers: {", ".join(c.people[t])}.\n\nOwns: '+', '.join(s['name'] for s in S if s['team']==t)+'.\n'
    for i in range(1,n(140)+1):
        r=R('howto',i);s,e=pick(r)
        files[f'handbook/howto/{i:03d}-{s["id"]}-{kebab(e)}.md']='\n'.join([f'# How to {r.choice(s["detail"][e]["verbs"])} a {words(e)} in {s["name"]}','']+[f'{j}. {x}' for j,x in enumerate(c.say('howto_step',s,e,r,5),1)]+['',c.say('gotcha',s,e,r)[0],''])
    for i in range(1,n(90)+1):
        r=R('retro',i);s,e=pick(r)
        files[f'handbook/retros/{s["team"]}/{date(r,5,6)}-{i}.md']='\n'.join([f'# {c.teams[s["team"]]["name"]} retro','','## Went well','']+[f'- {x}' for x in c.say('ops',s,e,r,2)]+['','## Did not go well','']+[f'- {x}' for x in c.say('incident_cause',s,e,r,2)]+['','## Try next','']+[f'- {x}' for x in c.say('preference',s,e,r,2)]+[''])
    for i in range(1,n(45)+1):
        r=R('onb',i);s,e=pick(r)
        files[f'handbook/onboarding/{i:02d}-{s["team"]}.md']='\n'.join([f'# Onboarding to {c.teams[s["team"]]["name"]}, day {1+i%5}','',c.para(['overview','ops','preference'],s,e,r,4),''])
    return files

# ---- facts, generate, catalog ------------------------------------------------------------------------------------------------
def corpus(seed=SEED,scale=1.0,data=DATA,only=None):
    """(company, {relative path: text}) for the whole corpus, facts spliced in. only: a list of service ids, for small test corpora."""
    c=Company(seed,data);files={}
    if only:c.services=[s for s in c.services if s['id'] in only]
    for s in c.services:files.update(ServiceWriter(c,s).all())
    if any(s['repo']=='web' for s in c.services):files.update(web_root(c))
    files.update(infra(c));files.update(handbook(c,scale))
    facts=read_jsonl(data/'facts.jsonl')
    if facts and seed!=SEED:raise SystemExit(f'the facts in {data} name files and values of seed {SEED}; another seed needs its own facts and fixtures')
    for fact in facts:
        if only and fact['service'] not in only:continue
        if fact['path'] not in files and (only or scale<1):continue
        if fact['path'] not in files:raise SystemExit(f"fact {fact['id']}: {fact['path']} is not a generated file (run catalog)")
        files[fact['path']]=splice(files[fact['path']],fact['path'],fact)
    return c,files

def generate(out,seed=SEED,scale=1.0,data=DATA,only=None):
    return _write_corpus(_guard(out),seed,scale,data,only)

def _write_corpus(out,seed,scale,data,only):
    c,files=corpus(seed,scale,data,only)
    return kit.write_corpus(out,files,seed=seed,scale=scale,facts=len(read_jsonl(data/'facts.jsonl')))

def catalog(seed=SEED):
    """Per service: its generated files and entity details and the people: what a fact writer needs."""
    c,files=corpus(seed)
    out={}
    for k in sorted(files):
        repo,rel=k.split('/',1);out.setdefault(repo,[]).append(rel)
    keep=('params','codes','errors','alerts','topics','table','endpoint','rpcs','flag','job','cmds','metrics')
    return {'services':{s['id']:{'name':s['name'],'repo':s['repo'],'lang':s['lang'],'team':c.teams[s['team']]['name'],'people':c.people[s['team']],'purpose':s['purpose'],
                                  'entities':{e:{k:v for k,v in s['detail'][e].items() if k in keep} for e in s['entities']}} for s in c.services},'files':out}

# ---- build -------------------------------------------------------------------------------------------------------------------
def build(out,model_from=None,seed=SEED,skip_generate=False,scale=1.0):
    return kit.build(out,DOMAIN,lambda o:_write_corpus(o,seed,scale,DATA,None),lambda store:write_notes(store,seed),model_from,skip_generate,TAGS)

def note_specs(c):
    """The templated notes, per entity and per service, in the shapes agents save: knowledge, decisions per setting (some in
    superseded chains of two or three), runbooks per alert, bugs that quote an error line, gotchas that quote a command,
    preferences, plans, risks, status, research and meeting decisions. Titles are unique."""
    out=[];idx={}
    def add(kind,title,body,status=None,supersedes=None):
        if title in idx:return
        idx[title]=len(out);out.append({'type':kind,'title':title,'body':body,'status':status,**({'supersedes':supersedes} if supersedes else {})})
    for s in c.services:
        people=c.people[s['team']];team=c.teams[s['team']]['name']
        for e in s['entities']:
            d=s['detail'][e];r=_rng(c.seed,'note',s['id'],e)
            add('knowledge',f'{s["name"]}: how {words(e)} works',c.para(['overview'],s,e,r,3)+'\n\n## Details\n'+'\n'.join(f'- **{t}:** {x}' for t,x in zip(('Rule','Events','Operations'),(c.say('rule',s,e,r)[0],', '.join(f'`{t}`' for t in d['topics']),c.say('ops',s,e,r)[0]))))
            for p in d['params']:
                add('decision',f'{s["name"]}: {p["name"]} for {words(e)} is {p["value"]}',f'The {p["name"]} for {words(e)} in {s["name"]} is {p["value"]}, set by `{p["key"]}`.\n\n## Why\n'+c.para(['adr_context'],s,e,r,2)+'\n\n## Alternatives considered\n'+c.say('adr_consequence',s,e,r)[0])
            for a,err in zip(d['alerts'],d['errors']):
                add('runbook',f'{s["name"]}: responding to {a}',c.say('symptom',s,e,r,alert=a,error=err)[0]+'\n\n## Steps\n'+'\n'.join(f'{i}. {x}' for i,x in enumerate(c.say('step',s,e,r,3,alert=a,error=err),1))+'\n\n## Roll back\n'+c.say('rollback',s,e,r,alert=a)[0])
            err=d['errors'][1]
            add('bug',f'{s["name"]}: {d["codes"][2]} from {d["rpcs"][0]}',f'{d["rpcs"][0]} fails with `{err}`. '+c.say('incident_summary',s,e,r,error=err)[0]+'\n\n## Cause\n'+c.say('incident_cause',s,e,r,error=err)[0]+'\n\n## Fix\n'+c.say('incident_action',s,e,r)[0],status='resolved' if r.random()<.5 else None)
            add('context',f'{s["name"]}: who knows {words(e)}',f'{r.choice(people)} built most of the {words(e)} code in {s["name"]}; {r.choice(people)} reviews changes to it.\n\n## Details\n- **Team:** {team}\n- **Alerts:** '+', '.join(f'`{a}`' for a in d['alerts'])+'\n- **Note:** '+c.say('ops',s,e,r)[0])
            if r.random()<.7:
                add('knowledge',f'{s["name"]}: {words(e)} storage',f'{cap(words(e))} rows live in `{d["table"]}`; each change appends to `{d["history"]}`.\n\n## Details\n- **Endpoint:** `{d["endpoint"]}`\n- **Flag:** `{d["flag"]}`\n- **Errors:** '+', '.join(f'`{x}`' for x in d['codes']))
        for i in range(6):
            r=_rng(c.seed,'gotcha',s['id'],i);e=r.choice(s['entities']);d=s['detail'][e];cmd=r.choice(d['cmds']);err=r.choice(d['errors'])
            add('knowledge',f'{s["name"]} gotcha {i+1}: {words(e)} {r.choice(["in staging","after a migration","on a fresh checkout","under load","in CI","with the flag off"])}',c.say('gotcha',s,e,r,cmd=cmd,error=err)[0]+f'\n\n## Details\n- **Command:** `{cmd}`\n- **Error:** `{err}`\n- **Fix:** '+c.say('incident_action',s,e,r)[0])
        for i in range(3):
            r=_rng(c.seed,'pref',s['id'],i);e=r.choice(s['entities'])
            add('preference',f'{team} preference for {s["name"]}: {r.choice(["reviews","tests","naming","rollouts","migrations","logging","docs"])} ({words(e)})',c.say('preference',s,e,r)[0]+'\n\n## Details\n- '+c.say('preference',s,e,r)[0])
        for i in range(6):
            r=_rng(c.seed,'plan',s['id'],i);e=r.choice(s['entities'])
            add('plan',f'{s["name"]} plan {i+1}: {words(e)} {r.choice(["sharding","retry budget","schema v2","cache warmup","read replicas","backpressure"])}',c.say('adr_decision',s,e,r)[0]+'\n\n## Details\n'+'\n'.join(f'- {x}' for x in c.say('incident_action',s,e,r,2)),status='resolved' if i<2 else None)
        for i in range(3):
            r=_rng(c.seed,'risk',s['id'],i);e=r.choice(s['entities'])
            add('risk',f'{s["name"]} risk {i+1}: {words(e)} {r.choice(["hot partition","dependency outage","flag drift","quota exhaustion","schema skew"])}',c.say('incident_summary',s,e,r)[0]+'\n\n## Details\n- '+c.say('incident_action',s,e,r)[0])
        for i in range(5):
            r=_rng(c.seed,'status',s['id'],i);e=r.choice(s['entities'])
            add('status',f'{s["name"]} status, week {i*4+1} of 2026',c.para(['ops','adr_consequence'],s,e,r,3))
        for i in range(5):
            r=_rng(c.seed,'incident',s['id'],i);e=r.choice(s['entities']);err=r.choice(s['detail'][e]['errors'])
            add('bug',f'{s["name"]} incident {i+1}: {words(e)} {r.choice(["timeouts","duplicate events","stuck jobs","stale reads","5xx spike"])}',f'Seen as `{err}`. '+c.say('incident_summary',s,e,r,error=err)[0]+'\n\n## Cause\n'+c.para(['incident_cause'],s,e,r,2,error=err)+'\n\n## Fix\n'+c.say('incident_action',s,e,r)[0],status='resolved' if i%3 else None)
        for i in range(6):
            r=_rng(c.seed,'meeting',s['id'],i);e=r.choice(s['entities']);topic=r.choice(c.lex['meeting_topics'])
            add('decision',f'{s["name"]} {topic} decision {i+1}: {words(e)}',c.say('adr_decision',s,e,r)[0]+f' Agreed at the {topic}.\n\n## Why\n'+c.para(['adr_context'],s,e,r,2)+'\n\n## Alternatives considered\n'+c.say('adr_consequence',s,e,r)[0])
        for i in range(3):
            r=_rng(c.seed,'research',s['id'],i);e=r.choice(s['entities'])
            add('research',f'{s["name"]} research {i+1}: {words(e)} {r.choice(["latency","cost","error budget","storage growth","cache hit rate"])}',f'What {s["name"]} measured about {words(e)}, and what is still open.\n\n## Findings\n'+c.para(['ops','rule','slo'],s,e,r,3)+'\n\n## Open questions\n- '+c.say('adr_context',s,e,r)[0])
        # superseded chains: the current setting's decision note replaces one or two notes that stated earlier values
        r=_rng(c.seed,'chain',s['id'])
        for length in (3,2):
            e=r.choice(s['entities']);p=r.choice(s['detail'][e]['params']);current=f'{s["name"]}: {p["name"]} for {words(e)} is {p["value"]}'
            olds=[]
            while len(olds)<length-1:
                v=c._value(r,p['unit'],*p['range'])
                if v!=p['value'] and v not in olds:olds.append(v)
            prev=None
            for v in olds:
                t=f'{s["name"]}: {p["name"]} for {words(e)} is {v}'
                add('decision',t,f'The {p["name"]} for {words(e)} in {s["name"]} is {v}, set by `{p["key"]}`.\n\n## Why\n'+c.para(['adr_context'],s,e,r,2),supersedes=prev);prev=t
            if current in idx:out[idx[current]]['supersedes']=prev
    return out

def write_notes(store,seed=SEED):
    """Templated notes plus tech/notes.jsonl, written as files and indexed once (see store_kit.write_notes)."""
    c=Company(seed);specs=note_specs(c)+[dict(n,model=True) for n in read_jsonl(DATA/'notes.jsonl')]
    return kit.write_notes(store,DOMAIN,specs,NAMESPACE,TYPE_TAG)

# ---- check -------------------------------------------------------------------------------------------------------------------
def check(out=None,seed=SEED,data=DATA,only=None):
    """Problems with the facts and fixtures, as a list of strings (empty when all pass)."""
    c,files=corpus(seed,data=data,only=only)
    facts={f['id']:f for f in read_jsonl(data/'facts.jsonl') if not only or f['service'] in only}
    return kit.check(files,facts,data,'ask-tech.json','retrieval-tech.json',lambda service:c.by_id[service]['name'])

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    p.add_argument('command',choices=('generate','build','check','catalog'))
    p.add_argument('--out',default='~/LivingMemory-bench/tech');p.add_argument('--seed',type=int,default=SEED)
    p.add_argument('--scale',type=float,default=1.0,help='Shrink the handbook for quick tests (service repos are always whole)')
    p.add_argument('--model-from',help='A store whose .models folder is copied (read only) so the build has the semantic model')
    p.add_argument('--skip-generate',action='store_true')
    a=p.parse_args(argv)
    if a.command=='generate':print(json.dumps(generate(a.out,a.seed,a.scale)))
    elif a.command=='build':print(json.dumps(build(a.out,a.model_from,a.seed,a.skip_generate,a.scale)))
    elif a.command=='catalog':print(json.dumps(catalog(a.seed)))
    else:
        problems=check(a.out,a.seed);print('\n'.join(problems) or 'check passed');return 1 if problems else 0
    return 0

if __name__=='__main__':sys.exit(main())
