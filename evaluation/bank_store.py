"""Build the synthetic banking store: a fictional bank's code and documents (10,000+ files) and its Living Memory notes.

A measurement store whose answers are known by construction. A seeded generator writes the bulk from bank/model.json and
bank/lexicon.json; bank/facts.jsonl holds model-written passages spliced into known files at known lines, and bank/notes.jsonl
the model-written notes. The question fixtures (bank/ask-bank.json for eval_ask.py, bank/retrieval-bank.json for
eval_retrieval.py) name those files and notes. Nothing here reads or writes the user's store.

    python evaluation/bank_store.py generate --out ~/LivingMemory-bench/bank [--seed 1] [--scale 1.0]
    python evaluation/bank_store.py build --out ~/LivingMemory-bench/bank --model-from ~/LivingMemory [--skip-generate]
    python evaluation/bank_store.py check --out ~/LivingMemory-bench/bank
    python evaluation/bank_store.py catalog --out ~/LivingMemory-bench/bank   # the generated files per service, for writing facts

generate writes OUT/corpus (one folder per repo, each with a bare .git folder so the knowledge base discovers it) and prints
the file count and a manifest SHA-256: the same seed and data give the same bytes on any machine. build makes OUT/store
(domain `bank`, bound to OUT/corpus), copies the semantic model from --model-from (read only), indexes the corpus with no
embedding cap, writes the notes and records timings in OUT/build.json.
"""
from __future__ import annotations
import argparse,hashlib,json,os,random,re,shutil,sys,time
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
DATA=HERE/'bank'
DOMAIN='bank'
SEED=1

# ---- names --------------------------------------------------------------------------------------------------------------
def split_camel(name):return re.findall(r'[A-Z]+(?=[A-Z][a-z]|$)|[A-Z]?[a-z]+|\d+',name)
def words(name):return ' '.join(w.lower() if not w.isupper() or len(w)<2 else w for w in split_camel(name))
def snake(name):return '_'.join(w.lower() for w in split_camel(name))
def kebab(name):return '-'.join(w.lower() for w in split_camel(name))
def pascal(text):return ''.join(w[:1].upper()+w[1:] for w in re.split(r'[\s_-]+',text) if w)
def camel(text):p=pascal(text);return p[:1].lower()+p[1:]
def upper(text):return re.sub(r'[\s-]+','_',text).upper()

def _rng(*parts):return random.Random(':'.join(str(p) for p in parts))

class Bank:
    """The seeded derivation of everything the files and notes mention: per-entity fields, settings, codes, alerts and topics."""
    def __init__(self,seed=SEED,data=DATA):
        self.seed=seed
        self.model=json.loads((data/'model.json').read_text(encoding='utf-8'))
        self.lex=json.loads((data/'lexicon.json').read_text(encoding='utf-8'))
        self.services=self.model['services']
        self.by_repo={s['repo']:s for s in self.services}
        self.teams={t['id']:t for t in self.model['teams']}
        rng=_rng(seed,'people');first=self.lex['first_names'][:];last=self.lex['last_names'][:]
        names=sorted({f'{f} {l}' for f in first for l in last});rng.shuffle(names)
        self.people={t:names[i*5:i*5+5] for i,t in enumerate(sorted(self.teams))}
        prefixes=set()
        for s in self.services:
            parts=s['repo'].split('-');p=(parts[0][:2]+parts[-1][0]).upper() if len(parts)>1 else parts[0][:3].upper()
            while p in prefixes:p=p[:-1]+chr(ord(p[-1])+1)
            prefixes.add(p);s['prefix']=p
            s['pkg']=s['repo'].replace('-','')
            s['detail']={e:self._entity(s,e,i) for i,e in enumerate(s['entities'])}

    def _entity(self,s,e,i):
        rng=_rng(self.seed,s['repo'],e);lex=self.lex
        fields=[f for f in lex['fields']];rng.shuffle(fields);fields=sorted(fields[:rng.randint(6,10)],key=lambda f:lex['fields'].index(f))
        if ['status','status'] not in fields:fields.insert(0,['status','status'])
        params=[]
        for name,unit,lo,hi in rng.sample(lex['params'],3):
            value=self._value(rng,unit,lo,hi)
            if s['lang'] in ('java','kotlin'):key=f"harborpoint.{s['repo']}.{kebab(e)}.{name.replace(' ','-')}"
            elif s['lang']=='cobol':key=f"WS-{''.join(w[0] for w in split_camel(e)).upper()}-{upper(name).replace('_','-')}"[:30]
            else:key=f"{upper(s['repo'])}_{upper(snake(e))}_{upper(name)}"
            params.append({'name':name,'unit':unit,'value':value,'key':key,'const':upper(name)})
        codes=[f"{s['prefix']}-{1000+i*40+j*7+rng.randint(0,5)}" for j in range(3)]
        conds=rng.sample(lex['conditions'],2)
        events=rng.sample(lex['events'],3);verbs=rng.sample(lex['verbs'],4)
        return {'fields':fields,'params':params,'codes':codes,'alerts':[f'{e}{c}' for c in conds],'events':events,'verbs':verbs,
                'topics':[f"{s['repo']}.{kebab(e)}.{ev}" for ev in events],'table':snake(e),'history':snake(e)+'_history',
                'endpoint':f"/v1/{kebab(e)}s",'flag':rng.choice(lex['flags']),'dep':rng.choice(s['depends']),'other':words(rng.choice([x for x in s['entities'] if x!=e]))}

    @staticmethod
    def _value(rng,unit,lo,hi):
        if unit=='time':return f'{rng.randint(13,20)}:{rng.choice(["00","15","30","45"])} ET'
        n=rng.randint(lo,hi)
        if unit=='dollars':n=round(n,-2) if n>1000 else n;return f'${n:,}'
        return f'{n} {unit}' if unit not in ('count',) else str(n)

    def ctx(self,s,e,rng,**extra):
        """Slot values for one sentence about entity e of service s."""
        d=s['detail'][e];p=rng.choice(d['params']);team=self.teams[s['team']];k=rng.randrange(len(d['events']))
        dep=self.by_repo.get(d['dep'],s)
        c={'svc':s['name'],'repo':s['repo'],'purpose':s['purpose'],'entity':words(e),'Entity':e,'other':d['other'],'dep':dep['name'],
           'param':p['name'],'key':p['key'],'value':p['value'],'alert':rng.choice(d['alerts']),'code':rng.choice(d['codes']),
           'topic':d['topics'][k],'job':self.job(s,e,rng),'team':team['name'],'person':rng.choice(self.people[s['team']]),
           'event':d['events'][k],'verb':rng.choice(d['verbs']),'table':d['table'],'flag':d['flag'],'env':rng.choice(self.lex['envs'])}
        c.update(extra);return c

    def job(self,s,e,rng):
        return rng.choice(s['jobs']) if s.get('jobs') else f'{e}ReconciliationJob'

    def say(self,kind,s,e,rng,n=1,**extra):
        """n sentences from the lexicon's `kind` templates, about entity e."""
        pool=self.lex[kind];out=[]
        for t in rng.sample(pool,min(n,len(pool))):out.append(t.format(**self.ctx(s,e,rng,**extra)))
        return out

    def para(self,kinds,s,e,rng,n=3,**extra):
        out=[]
        for _ in range(n):out+=self.say(rng.choice(kinds),s,e,rng,**extra)
        text=' '.join(dict.fromkeys(out));return text[:1].upper()+text[1:]

# ---- code rendering -------------------------------------------------------------------------------------------------------
TYPES={'java':{'decimal':'BigDecimal','string':'String','status':'String','timestamp':'Instant','date':'LocalDate','id':'String','int':'int'},
       'kotlin':{'decimal':'BigDecimal','string':'String','status':'String','timestamp':'Instant','date':'LocalDate','id':'String','int':'Int'},
       'go':{'decimal':'decimal.Decimal','string':'string','status':'Status','timestamp':'time.Time','date':'civil.Date','id':'string','int':'int'},
       'python':{'decimal':'Decimal','string':'str','status':'Status','timestamp':'datetime','date':'date','id':'str','int':'int'},
       'typescript':{'decimal':'number','string':'string','status':'Status','timestamp':'string','date':'string','id':'string','int':'number'}}

class Unit:
    """One class or module, in a neutral form each language renders: doc lines, constants, fields and methods.
    A method body is a list of ('do', expr) / ('if', cond, [stmts]) / ('ret', expr) / ('note', comment) statements; expressions
    use `self.` for the receiver and are otherwise written the same in every language."""
    def __init__(self,name,doc,consts=(),fields=(),methods=(),kind='class',base=None):
        self.name=name;self.doc=doc;self.consts=list(consts);self.fields=list(fields);self.methods=list(methods);self.kind=kind;self.base=base

def _expr(x,lang):
    x=x.replace('self.',{'java':'this.','kotlin':'this.','go':'s.','python':'self.','typescript':'this.'}[lang])
    if lang=='go':x=x.replace('null','nil')
    if lang=='python':x=x.replace('null','None').replace('!','not ').replace('&&',' and ').replace('||',' or ')
    if lang=='kotlin':x=x.replace('new ','')
    if lang=='typescript':x=x.replace('null','undefined')
    return x

def _body(stmts,lang,ind):
    out=[];pad=' '*ind;semi=';' if lang in ('java','typescript') else ''
    for st in stmts:
        k=st[0]
        if k=='note':out.append(pad+('# ' if lang=='python' else '// ')+st[1])
        elif k=='do':out.append(pad+_expr(st[1],lang)+semi)
        elif k=='ret':out.append(pad+'return '+_expr(st[1],lang)+semi)
        elif k=='if':
            cond=_expr(st[1],lang)
            if lang=='python':out.append(f'{pad}if {cond}:');out+=_body(st[2],lang,ind+4)
            elif lang=='go':out.append(f'{pad}if {cond} {{');out+=_body(st[2],lang,ind+4);out.append(pad+'}')
            else:out.append(f'{pad}if ({cond}) {{');out+=_body(st[2],lang,ind+4);out.append(pad+'}')
    return out

def render(u,lang,package):
    """Source text for a Unit in java, kotlin, go, python or typescript."""
    T=TYPES[lang];L=[]
    if lang=='java':
        L+=[f'package {package};','','import java.math.BigDecimal;','import java.time.Instant;','import java.time.LocalDate;','import java.util.List;','import java.util.Optional;','','/**']+[f' * {d}' for d in u.doc]+[' */']
        L.append(f"public {'interface' if u.kind=='interface' else 'class'} {u.name}{' extends '+u.base if u.base else ''} {{")
        for n,v,c in u.consts:L+=[f'    /** {c} */',f'    public static final String {n} = "{v}";']
        if u.consts:L.append('')
        for n,t in u.fields:L.append(f'    private {T.get(t,t)} {n};')
        if u.fields:L.append('')
        for m in u.methods:
            L+=['    /**']+[f'     * {d}' for d in m['doc']]+['     */']
            args=', '.join(f'{T.get(t,t)} {n}' for n,t in m['args'])
            L.append(f"    public {T.get(m['ret'],m['ret'])} {m['name']}({args}) {{");L+=_body(m['body'],lang,8);L+=['    }','']
        for n,t in u.fields:
            P=n[:1].upper()+n[1:];L+=[f'    public {T.get(t,t)} get{P}() {{ return {n}; }}',f'    public void set{P}({T.get(t,t)} value) {{ this.{n} = value; }}']
        L.append('}')
    elif lang=='kotlin':
        L+=[f'package {package}','','import java.math.BigDecimal','import java.time.Instant','import java.time.LocalDate','','/**']+[f' * {d}' for d in u.doc]+[' */']
        if u.fields and not u.methods:
            L.append(f'data class {u.name}(');L+=[f'    val {n}: {T.get(t,t)}? = null,' for n,t in u.fields];L.append(')')
        else:
            L.append(f"{'interface' if u.kind=='interface' else 'class'} {u.name}{' : '+u.base+'()' if u.base else ''} {{")
            if u.consts:L.append('    companion object {');L+=[f'        /** {c} */\n        const val {n} = "{v}"' for n,v,c in u.consts];L.append('    }') if u.consts else None
            for n,t in u.fields:L.append(f'    var {n}: {T.get(t,t)}? = null')
            for m in u.methods:
                L+=['','    /**']+[f'     * {d}' for d in m['doc']]+['     */']
                args=', '.join(f'{n}: {T.get(t,t)}' for n,t in m['args'])
                L.append(f"    fun {m['name']}({args}): {T.get(m['ret'],m['ret']).replace('void','Unit')} {{");L+=_body(m['body'],lang,8);L.append('    }')
            L.append('}')
    elif lang=='go':
        L+=[f'// Package {package} {u.doc[0][:1].lower()+u.doc[0][1:]}']+[f'// {d}' for d in u.doc[1:]]+[f'package {package}','','import (','\t"context"','\t"time"',')','']
        for n,v,c in u.consts:L+=[f'// {pascal(n.lower())} {c[:1].lower()+c[1:]}',f'const {pascal(n.lower())} = "{v}"']
        if u.consts:L.append('')
        L.append(f'// {u.name} {u.doc[0][:1].lower()+u.doc[0][1:]}');L.append(f'type {u.name} struct {{')
        for n,t in u.fields:L.append(f'\t{n[:1].upper()+n[1:]} {T.get(t,t)} `json:"{snake(n)}"`')
        L+=['}','']
        for m in u.methods:
            L+=[f"// {m['name']} {m['doc'][0][:1].lower()+m['doc'][0][1:]}"]+[f'// {d}' for d in m['doc'][1:]]
            args=', '.join(['ctx context.Context']+[f'{n} {T.get(t,t)}' for n,t in m['args']]);ret=T.get(m['ret'],m['ret'])
            L.append(f"func (s *{u.name}) {m['name']}({args}) {'error' if ret=='void' else '('+ret+', error)'} {{")
            L+=[l.replace('    ','\t') for l in _body(m['body'],lang,4)];L+=['}','']
    elif lang=='python':
        L+=['"""'+u.doc[0]]+u.doc[1:]+['"""','from __future__ import annotations','from dataclasses import dataclass, field','from datetime import date, datetime','from decimal import Decimal','']
        for n,v,c in u.consts:L+=[f'# {c}',f'{n} = "{v}"']
        if u.consts:L.append('')
        if u.fields and not u.methods:L.append('@dataclass')
        L.append(f'class {u.name}{"(Exception)" if u.base else ""}:');L.append(f'    """{u.doc[0]}"""')
        for n,t in u.fields:L.append(f'    {snake(n)}: {T.get(t,t)} | None = None')
        for m in u.methods:
            args=', '.join(['self']+[f'{snake(n)}: {T.get(t,t)}' for n,t in m['args']])
            L+=['',f"    def {snake(m['name'])}({args}) -> {T.get(m['ret'],m['ret']).replace('void','None')}:",'        """'+m['doc'][0]]+['        '+d for d in m['doc'][1:]]+['        """']
            L+=_body(m['body'],lang,8) or ['        pass']
    else:
        L+=['/**']+[f' * {d}' for d in u.doc]+[' */']
        for n,v,c in u.consts:L+=[f'/** {c} */',f'export const {n} = "{v}";']
        if u.consts:L.append('')
        if u.fields and not u.methods:
            L.append(f'export interface {u.name} {{');L+=[f'  {n}?: {T.get(t,t)};' for n,t in u.fields];L.append('}')
        else:
            L.append(f'export class {u.name}{" extends Error" if u.base else ""} {{')
            for m in u.methods:
                L+=['  /**']+[f'   * {d}' for d in m['doc']]+['   */']
                args=', '.join(f'{n}: {T.get(t,t)}' for n,t in m['args']);ret=T.get(m['ret'],m['ret'])
                L.append(f"  async {m['name']}({args}): Promise<{ret}> {{");L+=_body(m['body'],lang,4);L+=['  }','']
            L.append('}')
    return '\n'.join(x for x in L if x is not None)+'\n'

def method(name,doc,body,args=(),ret='void'):return {'name':name,'doc':doc,'body':body,'args':list(args),'ret':ret}

# ---- files of one service ------------------------------------------------------------------------------------------------
EXT={'java':'.java','kotlin':'.kt','go':'.go','python':'.py','typescript':'.ts'}

class ServiceWriter:
    def __init__(self,bank,s):
        self.b=bank;self.s=s;self.lang=s['lang'];self.files={}

    def rng(self,*parts):return _rng(self.b.seed,self.s['repo'],*parts)
    def put(self,rel,text):self.files[f"{self.s['repo']}/{rel}"]=text

    # Units per entity: the same responsibilities in every language, named by its conventions.
    def units(self,e):
        b=self.b;s=self.s;d=s['detail'][e];rng=self.rng(e,'units');say=lambda k,n=1:b.say(k,s,e,rng,n)
        fields=[('id','id')]+[tuple(f) for f in d['fields']]
        consts=[(p['const'],p['key'],f"{p['name'][:1].upper()+p['name'][1:]}: {p['value']} by default.") for p in d['params']]
        dep=b.by_repo.get(d['dep'],s);depc=pascal(dep['name'].replace('and',''))+'Client'
        limit=d['params'][0];ev=d['events']
        U={}
        U['model']=Unit(e,[b.para(['overview'],s,e,rng,2)]+say('rule'),fields=fields)
        U['repository']=Unit(f'{e}Repository',[f'Storage for {words(e)} records in the {d["table"]} table, with history in {d["history"]}.']+say('overview'),
            methods=[method('findByReference',['Looks up a '+words(e)+' by its reference number.'],[('ret','self.db.queryOne("SELECT * FROM '+d['table']+' WHERE reference_number = ?", reference)')],[('reference','string')],e),
                     method('save',[say('comment')[0]],[('do','self.db.execute("INSERT INTO '+d['history']+' (id, status, changed_at) VALUES (?, ?, now())", entity.id, entity.status)'),('do','self.db.upsert("'+d['table']+'", entity)')],[('entity',e)]),
                     method('findPending',[f'{words(e).capitalize()} records still PENDING, oldest first, at most the batch size.'],[('ret','self.db.query("SELECT * FROM '+d['table']+' WHERE status = \'PENDING\' ORDER BY created_at LIMIT ?", limit)')],[('limit','int')],'List')])
        body_create=[('do',f'self.validator.validate(request)'),('note',say('comment')[0]),('do',f'entity = self.mapper.toEntity(request)'),('do','entity.status = "PENDING"'),
                     ('do','self.repository.save(entity)'),('do',f'self.publisher.publish("{d["topics"][0]}", entity.id)'),('ret','entity')]
        ms=[method('create',[f'Creates a {words(e)} from a request.']+say('rule'),body_create,[('request',f'{e}Request')],e)]
        for v in d['verbs'][:3]:
            ms.append(method(f'{v}{e}',[f'{v.capitalize()}s one {words(e)}.']+say('comment',2),
                [('do',f'entity = self.repository.findByReference(reference)'),('if','entity == null',[('do',f'throw new {e}NotFoundException(reference)')]),
                 ('if',f'entity.amount > self.limits.get({limit["const"]})',[('do','entity.status = "ON_HOLD"'),('do',f'self.alerts.raise("{d["alerts"][0]}", entity.id)'),('ret','entity')]),
                 ('do',f'self.{camel(depc)}.{v}(entity)'),('do',f'entity.status = "{rng.choice(b.lex["statuses"])}"'),('do','self.repository.save(entity)'),
                 ('do',f'self.publisher.publish("{rng.choice(d["topics"])}", entity.id)'),('ret','entity')],[('reference','string')],e))
        U['service']=Unit(f'{e}Service',[b.para(['overview','rule'],s,e,rng,3)],consts=consts,methods=ms)
        U['controller']=Unit(f'{e}Controller',[f'HTTP endpoints for {words(e)} records under {d["endpoint"]}.']+say('overview'),
            methods=[method('get',[f'GET {d["endpoint"]}/{{reference}}: returns 404 with {d["codes"][0]} when no {words(e)} matches.'],[('ret','self.service.find(reference)')],[('reference','string')],f'{e}Response'),
                     method('post',[f'POST {d["endpoint"]}: creates a {words(e)}; a duplicate idempotency key returns the first result.'],[('ret','self.mapper.toResponse(self.service.create(request))')],[('request',f'{e}Request')],f'{e}Response')])
        checks=[('if','request.amount == null',[('do',f'throw new ValidationException("{d["codes"][1]}", "amount is required")')])]
        for p in d['params'][:2]:checks.append(('if',f'request.amount > self.limits.get("{p["key"]}")',[('note',f'{p["name"].capitalize()} is {p["value"]}.'),('do',f'throw new ValidationException("{d["codes"][2]}", "over the {p["name"]}")')]))
        U['validator']=Unit(f'{e}Validator',[f'Checks a {words(e)} request before it reaches the service.']+say('rule'),methods=[method('validate',say('comment'),checks,[('request',f'{e}Request')])])
        U['mapper']=Unit(f'{e}Mapper',[f'Converts {words(e)} records between the API, the database and {dep["name"]}.'],
            methods=[method('toEntity',['Builds the stored record from a request.'],[('ret',f'new {e}(request.id, request.amount, request.currency)')],[('request',f'{e}Request')],e),
                     method('toResponse',['Builds the API response.'],[('ret',f'new {e}Response(entity.id, entity.status)')],[('entity',e)],f'{e}Response')])
        U['request']=Unit(f'{e}Request',[f'The body of POST {d["endpoint"]}.'],fields=fields[1:])
        U['response']=Unit(f'{e}Response',[f'The body returned for a {words(e)}.'],fields=[('id','id'),('status','status'),('updatedAt','timestamp')])
        U['event']=Unit(f'{e}Event',[f'Published on {", ".join(d["topics"])}.']+say('ops'),fields=[('id','id'),('status','status'),('version','int'),('occurredAt','timestamp')])
        U['listener']=Unit(f'{e}Listener',[f'Consumes {d["topics"][0]} events from {dep["name"]}.']+say('ops'),
            methods=[method('onEvent',say('comment',2),[('if','self.seen(event.id, event.version)',[('note','Replays are safe: an event already applied is skipped.'),('ret','null')]),('do','self.service.apply(event)')],[('event',f'{e}Event')])])
        U['errors']=Unit(f'{e}NotFoundException',[f'No {words(e)} has the given reference. Mapped to {d["codes"][0]}.'],base='RuntimeException')
        U['policy']=Unit(f'{e}Policy',[b.para(['rule'],s,e,rng,3)],consts=consts,
            methods=[method(f'isWithin{pascal(p["name"])}',[f'True when the {words(e)} is within the {p["name"]} ({p["value"]}).'],[('ret',f'entity.amount <= self.limits.get({p["const"]})')],[('entity',e)],'boolean') for p in d['params']])
        U['client']=Unit(f'{e}{pascal(dep["repo"])}Client',[f'Calls {dep["name"]} for {words(e)} records.']+say('comment'),
            methods=[method(v,[f'Asks {dep["name"]} to {v} the {words(e)}; retried with backoff on timeouts only.'],[('ret',f'self.http.post("/{dep["repo"]}/v1/{kebab(e)}s/" + entity.id + "/{v}", entity)')],[('entity',e)],'Response') for v in d['verbs'][:2]])
        U['metrics']=Unit(f'{e}Metrics',[f'Counters and timers for {words(e)} processing; {d["alerts"][0]} and {d["alerts"][1]} read them.'],
            methods=[method('record',['Records one outcome and its latency.'],[('do',f'self.registry.counter("{snake(s["repo"])}_{d["table"]}_total", "status", status).inc()')],[('status','string'),('millis','int')])])
        return U

    LAYOUT={'java':{'model':'domain','repository':'repository','service':'service','controller':'api','validator':'validation','mapper':'mapping','request':'api','response':'api','event':'events','listener':'events','errors':'domain','policy':'policy','client':'client','metrics':'metrics'}}

    def code(self):
        s=self.s;lang=self.lang;ext=EXT[lang];tests=[]
        for e in s['entities']:
            U=self.units(e)
            for kind,u in U.items():
                if lang in ('java','kotlin'):
                    sub=self.LAYOUT['java'][kind];pkg=f"com.harborpoint.{s['pkg']}.{sub}"
                    self.put(f"src/main/{'java' if lang=='java' else 'kotlin'}/com/harborpoint/{s['pkg']}/{sub}/{u.name}{ext}",render(u,lang,pkg))
                elif lang=='go':
                    name={'model':'model','repository':'store','service':'service','controller':'handler','validator':'validate','mapper':'mapper','request':'request','response':'response','event':'events','listener':'consumer','errors':'errors','policy':'policy','client':'client','metrics':'metrics'}[kind]
                    self.put(f"internal/{snake(e).replace('_','')}/{name}.go",render(u,lang,snake(e).replace('_','')))
                elif lang=='python':
                    name={'model':'models','repository':'repository','service':'service','controller':'api','validator':'validators','mapper':'mapping','request':'schemas','response':'responses','event':'events','listener':'consumers','errors':'errors','policy':'policy','client':'clients','metrics':'metrics'}[kind]
                    self.put(f"src/{s['pkg'].replace('-','_')}/{snake(e)}/{name}.py",render(u,lang,''))
                else:
                    name={'model':'types','repository':'store','service':'service','controller':'routes','validator':'validation','mapper':'mapper','request':'request','response':'response','event':'events','listener':'subscriber','errors':'errors','policy':'policy','client':'client','metrics':'metrics'}[kind]
                    self.put(f"src/{kebab(e)}/{name}.ts",render(u,lang,''))
            tests+=[(e,k) for k in ('service','controller','validator','policy','mapper')]
        for e,k in tests:self.test(e,k)

    def test(self,e,kind):
        s=self.s;d=s['detail'][e];rng=self.rng(e,kind,'test');lang=self.lang;b=self.b
        cases=[]
        for i,p in enumerate(d['params']):
            cases.append((f'{kind} rejects a {words(e)} over the {p["name"]}',[f'given new{e}(amount: over({p["key"]}))',f'expect {kind}.handle(it) fails with {rng.choice(d["codes"])}']))
        for ev in d['events'][:2]:cases.append((f'{kind} publishes {ev} after a commit',[f'{kind}.handle(new{e}())',f'expect publisher sent {s["repo"]}.{kebab(e)}.{ev}']))
        cases.append((f'{kind} keeps the reference number of a {words(e)}',['given a stored '+words(e),'expect the reference number unchanged after the update']))
        C=pascal(kind);name=f'{e}{C}Test'
        if lang in ('java','kotlin'):
            body=[f'package com.harborpoint.{s["pkg"]};','','import org.junit.jupiter.api.Test;','import static org.assertj.core.api.Assertions.assertThat;','',f'class {name} {{']
            fn='fun' if lang=='kotlin' else 'void'
            for t,steps in cases:body+=['','    @Test',f'    {fn} {camel(re.sub(r"[^A-Za-z ]","",t))}() {{']+[f'        // {x}' for x in steps]+['        assertThat(true).isTrue();','    }']
            body.append('}')
            self.put(f"src/test/{'java' if lang=='java' else 'kotlin'}/com/harborpoint/{s['pkg']}/{name}{EXT[lang]}",'\n'.join(body).replace(';','' if lang=='kotlin' else ';')+'\n')
        elif lang=='go':
            body=[f'package {snake(e).replace("_","")}','','import "testing"']
            for t,steps in cases:body+=['',f'func Test{pascal(re.sub(r"[^A-Za-z ]","",t))}(t *testing.T) {{']+[f'\t// {x}' for x in steps]+['}']
            self.put(f"internal/{snake(e).replace('_','')}/{kind}_test.go",'\n'.join(body)+'\n')
        elif lang=='python':
            body=[f'"""Tests for the {words(e)} {kind}."""','import pytest','']
            for t,steps in cases:body+=[f'def test_{snake(pascal(re.sub(r"[^A-Za-z ]","",t)))}():']+[f'    # {x}' for x in steps]+['    assert True','']
            self.put(f"tests/{snake(e)}/test_{kind}.py",'\n'.join(body)+'\n')
        else:
            body=[f"import {{ describe, it, expect }} from 'vitest';",'',f"describe('{e} {kind}', () => {{"]
            for t,steps in cases:body+=[f"  it('{t}', () => {{"]+[f'    // {x}' for x in steps]+['    expect(true).toBe(true);','  });']
            body.append('});')
            self.put(f"src/{kebab(e)}/{kind}.test.ts",'\n'.join(body)+'\n')

    def sql(self):
        s=self.s;n=1
        for e in s['entities']:
            d=s['detail'][e];rng=self.rng(e,'sql')
            cols=[f'    id VARCHAR(36) PRIMARY KEY']+[f"    {snake(f)} {{'decimal':'NUMERIC(19,4)','string':'VARCHAR(64)','status':'VARCHAR(16) NOT NULL','timestamp':'TIMESTAMP','date':'DATE','id':'VARCHAR(36)','int':'INTEGER'}}[t]" for f,t in d['fields']]
            cols+=['    reference_number VARCHAR(40) NOT NULL UNIQUE','    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP']
            text=f'-- {words(e).capitalize()} records owned by {s["name"]}.\n-- {self.b.say("overview",s,e,rng)[0]}\nCREATE TABLE {d["table"]} (\n'+',\n'.join(dict.fromkeys(cols))+'\n);\n\nCREATE INDEX idx_'+d['table']+'_status ON '+d['table']+' (status, created_at);\n'
            self.put(f'db/migration/V{n}__create_{d["table"]}.sql',text);n+=1
            text=f'-- Append-only history of {words(e)} status changes (see the history ADR).\nCREATE TABLE {d["history"]} (\n    id VARCHAR(36) NOT NULL,\n    status VARCHAR(16) NOT NULL,\n    changed_by VARCHAR(64),\n    changed_at TIMESTAMP NOT NULL\n);\n\nCREATE INDEX idx_{d["history"]}_id ON {d["history"]} (id, changed_at);\n'
            self.put(f'db/migration/V{n}__create_{d["history"]}.sql',text);n+=1

    def config(self):
        s=self.s;b=self.b;lines=[f'# {s["name"]} settings. Keys and defaults are documented in docs/configuration.md.',f'service: {s["repo"]}']
        for e in s['entities']:
            d=s['detail'][e];lines.append(f'# {words(e)}')
            for p in d['params']:lines.append(f'{p["key"]}: "{p["value"]}"')
        self.put('config/application.yaml','\n'.join(lines)+'\n')
        for env in b.lex['envs']:
            rng=self.rng('env',env);L=[f'# Overrides for {env}. Anything not listed comes from application.yaml.']
            for e in rng.sample(s['entities'],4):
                p=rng.choice(s['detail'][e]['params']);L.append(f'{p["key"]}: "{b._value(rng,p["unit"],*next((x[2],x[3]) for x in b.lex["params"] if x[0]==p["name"]))}"')
            L+=[f'replicas: {rng.randint(2,12) if env=="prod" else 1}',f'log_level: {"info" if env in ("prod","staging") else "debug"}']
            self.put(f'config/{env}.yaml','\n'.join(L)+'\n')

    def docs(self):
        s=self.s;b=self.b;R=lambda *p:self.rng('doc',*p);E=s['entities'];team=b.teams[s['team']]
        rng=R('readme');lead=b.people[s['team']][0]
        deps='\n'.join(f'| {b.by_repo[x]["name"]} | `{x}` | {rng.choice(["synchronous HTTP","events","nightly file","gRPC"])} |' for x in s['depends'] if x in b.by_repo)
        readme=[f'# {s["name"]}','',f'{s["name"]} is {s["purpose"]}. It belongs to the {team["name"]} team; {lead} is the technical lead.','','## What it owns','']
        readme+=[f'- **{words(e).capitalize()}**: '+b.say('overview',s,e,R('own',e))[0] for e in E]
        readme+=['','## Dependencies','','| Service | Repo | How |','| --- | --- | --- |',deps,'','## Running locally','',b.para(['ops'],s,E[0],rng,2),'','## Alerts','']
        readme+=[f'- `{a}`: see docs/runbooks/{kebab(a)}.md' for e in E for a in s['detail'][e]['alerts'][:1]]
        self.put('README.md','\n'.join(readme)+'\n')
        conf=[f'# {s["name"]} configuration','','Every setting, its default and what it controls. Change values per environment in `config/ENV.yaml`.','']
        for e in E:
            conf+=[f'## {words(e).capitalize()}','','| Key | Default | Meaning |','| --- | --- | --- |']
            conf+=[f'| `{p["key"]}` | {p["value"]} | The {p["name"]} for {words(e)} processing. |' for p in s['detail'][e]['params']]
            conf+=['',b.say('rule',s,e,R('conf',e))[0],'']
        self.put('docs/configuration.md','\n'.join(conf))
        errs=[f'# {s["name"]} error codes','','| Code | Entity | Meaning |','| --- | --- | --- |']
        for e in E:
            for i,c in enumerate(s['detail'][e]['codes']):errs.append(f'| `{c}` | {words(e)} | {["no record has the reference","the request failed validation","a limit was exceeded"][i]} |')
        self.put('docs/error-codes.md','\n'.join(errs)+'\n')
        for e in E:
            d=s['detail'][e];r=R('entity',e)
            page=[f'# {words(e).capitalize()}','',b.para(['overview'],s,e,r,3),'','## Rules','',b.para(['rule'],s,e,r,4),'','## Events','']
            page+=[f'- `{t}`' for t in d['topics']]+['','## Operations','',b.para(['ops'],s,e,r,3),'']
            self.put(f'docs/entities/{kebab(e)}.md','\n'.join(page))
            api=[f'# {words(e).capitalize()} API','',f'Base path `{d["endpoint"]}`.','',f'## GET {d["endpoint"]}/{{reference}}','',f'Returns one {words(e)}. Unknown references return 404 and `{d["codes"][0]}`.','',f'## POST {d["endpoint"]}','',f'Creates a {words(e)}. Invalid bodies return 422 and `{d["codes"][1]}`; a request over a limit returns 409 and `{d["codes"][2]}`.','','## Fields','']
            api+=[f'- `{f}` ({t})' for f,t in d['fields']]
            self.put(f'docs/api/{kebab(e)}.md','\n'.join(api)+'\n')
            for a in d['alerts']:
                r=R('runbook',a)
                rb=[f'# Runbook: {a}','',f'Service: {s["name"]}. Owner: {team["name"]}.','','## When it fires','',b.say('symptom',s,e,r,alert=a)[0],'','## Steps','']
                rb+=[f'{i}. {x}' for i,x in enumerate(b.say('step',s,e,r,4,alert=a),1)]+['','## Roll back','',b.say('rollback',s,e,r,alert=a)[0],'']
                self.put(f'docs/runbooks/{kebab(a)}.md','\n'.join(rb))
        for i in range(1,11):
            e=E[(i*5)%len(E)];r=R('adr',i)
            adr=[f'# ADR {i:04d}: {b.say("adr_decision",s,e,r)[0].rstrip(".")}','',f'Status: {r.choice(["Accepted","Accepted","Superseded","Proposed"])}. Date: 202{r.randint(2,6)}-{r.randint(1,12):02d}-{r.randint(1,28):02d}. Decided by {r.choice(b.people[s["team"]])}.','','## Context','',b.para(['adr_context'],s,e,r,2),'','## Decision','',b.para(['adr_decision'],s,e,r,2),'','## Consequences','',b.para(['adr_consequence'],s,e,r,2),'']
            self.put(f'docs/adr/{i:04d}-{kebab(e)}-{r.choice(["batching","ownership","config","history","retries"])}.md','\n'.join(adr))
        for topic in ('overview','data-model','events','dependencies','security','capacity'):
            r=R('design',topic);page=[f'# {s["name"]} design: {topic.replace("-"," ")}','']
            for e in r.sample(E,4):page+=[f'## {words(e).capitalize()}','',b.para(['overview','rule','ops'],s,e,r,4),'']
            self.put(f'docs/design/{topic}.md','\n'.join(page))
        ch=[f'# Changelog','']
        for i in range(12,0,-1):
            r=R('changelog',i);e=r.choice(E);ch+=[f'## 3.{i}.0','',f'- {b.say("adr_decision",s,e,r)[0]}',f'- Fixed: {b.say("incident_cause",s,e,r)[0]}','']
        self.put('CHANGELOG.md','\n'.join(ch))

    def cobol(self):
        s=self.s;b=self.b
        for i,e in enumerate(s['entities']):
            d=s['detail'][e];r=self.rng('cbl',e);ab=''.join(w[0] for w in split_camel(e)).upper()[:3]
            prog=e.upper()[:6]+f'{i:02d}'
            fields=[f'           05  {ab}-{upper(snake(f)).replace("_","-")[:20]:<22} PIC {"S9(13)V99 COMP-3" if t=="decimal" else "X(26)" if t in ("timestamp",) else "9(8)" if t=="date" else "X(16)"}.' for f,t in d['fields']]
            cpy=[f'      * {words(e).upper()} RECORD LAYOUT FOR {s["name"].upper()}.',f'      * {b.say("overview",s,e,r)[0]}'[:72],f'       01  {ab}-RECORD.']+fields
            self.put(f'copybooks/{prog}.cpy','\n'.join(cpy)+'\n')
            ws=[f'       01  {p["key"]:<30} PIC X(20) VALUE "{p["value"]}".' for p in d['params']]
            paras=[]
            for v in d['verbs'][:3]:
                paras+=[f'       {v.upper()}-{ab}.',f'      * {b.say("comment",s,e,r)[0]}'[:72],f'           PERFORM READ-{ab}',f'           IF {ab}-AMOUNT > {d["params"][0]["key"]}',f'              MOVE "ON_HOLD" TO {ab}-STATUS',f'              DISPLAY "{d["alerts"][0]}"',f'           END-IF.']
            cbl=[f'       IDENTIFICATION DIVISION.',f'       PROGRAM-ID. {prog}.',f'      * {s["name"].upper()}: {words(e).upper()} PROCESSING.',*(f'      * {x}'[:72] for x in b.say('rule',s,e,r,2)),'       ENVIRONMENT DIVISION.','       DATA DIVISION.','       WORKING-STORAGE SECTION.',*ws,f'       COPY {prog}.','       PROCEDURE DIVISION.','       MAIN-PARA.',*(f'           PERFORM {v.upper()}-{ab}' for v in d['verbs'][:3]),'           STOP RUN.',*paras]
            self.put(f'cobol/{prog}.cbl','\n'.join(cbl)+'\n')
            spec=[f'# {prog}: {words(e)} processing','',b.para(['overview','rule'],s,e,r,4),'','## Test data','',f'Golden files for {prog} live beside the job; each case lists the input {words(e)} record and the expected output.','']
            self.put(f'docs/programs/{prog.lower()}.md','\n'.join(spec))
        for j in s.get('jobs',[]):
            r=self.rng('job',j);e=r.choice(s['entities'])
            doc=[f'# Job {j}','',f'Runs nightly in the core batch window. '+b.para(['ops','rule'],s,e,r,3),'','## Steps','']+[f'{i}. {x}' for i,x in enumerate(b.say('step',s,e,r,3),1)]
            self.put(f'docs/jobs/{j.lower()}.md','\n'.join(doc)+'\n')

    def all(self):
        if self.lang=='cobol':self.cobol()
        else:self.code();self.config()
        self.sql();self.docs()
        return self.files

# ---- shared repos -----------------------------------------------------------------------------------------------------------
def wiki(b,scale=1.0):
    """eng-wiki: ADRs, postmortems, runbooks, RFCs, meeting notes, glossary, onboarding, how-tos, team and service pages."""
    files={};S=b.services;R=lambda *p:_rng(b.seed,'wiki',*p)
    def pick(r):s=r.choice(S);return s,r.choice(s['entities'])
    n=lambda k:max(1,int(k*scale))
    for i in range(1,n(150)+1):
        r=R('adr',i);s,e=pick(r)
        files[f'eng-wiki/adr/{i:04d}-{kebab(e)}.md']='\n'.join([f'# ADR {i:04d}: {b.say("adr_decision",s,e,r)[0].rstrip(".")}','',f'Scope: {s["name"]}. Status: {r.choice(["Accepted","Accepted","Superseded","Rejected"])}.','','## Context','',b.para(['adr_context'],s,e,r,3),'','## Decision','',b.para(['adr_decision'],s,e,r,2),'','## Consequences','',b.para(['adr_consequence'],s,e,r,3),''])
    for i in range(1,n(220)+1):
        r=R('pm',i);s,e=pick(r);date=f'202{r.randint(3,6)}-{r.randint(1,12):02d}-{r.randint(1,28):02d}'
        files[f'eng-wiki/postmortems/{date}-{s["repo"]}-{kebab(e)}.md']='\n'.join([f'# Postmortem: {s["name"]} {words(e)} delays on {date}','',f'Severity {r.randint(1,3)}. Incident lead: {r.choice(b.people[s["team"]])}.','','## Summary','',b.say('incident_summary',s,e,r)[0],'','## Timeline','']+[f'- {r.randint(0,23):02d}:{r.randint(0,59):02d} {x}' for x in b.say('step',s,e,r,4)]+['','## Cause','',b.para(['incident_cause'],s,e,r,2),'','## Actions','']+[f'- {x}' for x in b.say('incident_action',s,e,r,2)]+[''])
    for i in range(1,n(200)+1):
        r=R('rfc',i);s,e=pick(r)
        files[f'eng-wiki/rfcs/{i:04d}-{s["repo"]}-{kebab(e)}.md']='\n'.join([f'# RFC {i:04d}: {words(e)} changes in {s["name"]}','',f'Author: {r.choice(b.people[s["team"]])}.','','## Problem','',b.para(['adr_context','ops'],s,e,r,3),'','## Proposal','',b.para(['adr_decision','rule'],s,e,r,4),'','## Rollout','',b.para(['ops'],s,e,r,2),''])
    for i in range(1,n(420)+1):
        r=R('meet',i);s,e=pick(r);date=f'202{r.randint(4,6)}-{r.randint(1,12):02d}-{r.randint(1,28):02d}';topic=r.choice(b.lex['meeting_topics'])
        files[f'eng-wiki/meetings/{s["team"]}/{date}-{topic.replace(" ","-")}-{i}.md']='\n'.join([f'# {b.teams[s["team"]]["name"]}: {topic}, {date}','',f'Attendees: {", ".join(r.sample(b.people[s["team"]],3))}.','','## Discussed','',b.para(['ops','rule','adr_context'],s,e,r,3),'','## Decided','',b.say('adr_decision',s,e,r)[0],'','## Actions','']+[f'- {r.choice(b.people[s["team"]])}: {x}' for x in b.say('incident_action',s,e,r,2)]+[''])
    for i in range(1,n(330)+1):
        r=R('rel',i);s,e=pick(r)
        files[f'eng-wiki/release-notes/{s["repo"]}/release-{i}.md']='\n'.join([f'# {s["name"]} release {r.randint(1,9)}.{r.randint(0,40)}.{r.randint(0,9)}','','## Changes','']+[f'- {x}' for x in b.say('adr_decision',s,e,r,2)]+['','## Fixes','']+[f'- {x}' for x in b.say('incident_cause',s,e,r,1)]+[''])
    for s in S:
        for e in s['entities']:
            r=R('gl',s['repo'],e);kind=r.choice(["hold","exception","override","repair","shadow","sweep"]);term=f'{words(e)} {kind}'
            files[f'eng-wiki/glossary/{kebab(e)}-{kind}-{s["prefix"].lower()}.md']=f'# {term}\n\n'+b.say('glossary',s,e,r,term=term,meaning=r.choice(b.lex['meanings']))[0]+'\n\n'+b.say('overview',s,e,r)[0]+'\n'
        files[f'eng-wiki/services/{s["repo"]}.md']='\n'.join([f'# {s["name"]}','',f'{s["purpose"][:1].upper()+s["purpose"][1:]}.',f'Team: {b.teams[s["team"]]["name"]}. Language: {s["lang"]}. Repo: `{s["repo"]}`.','','## Entities','']+[f'- {words(e)}' for e in s['entities']]+[''])
    for t,team in b.teams.items():
        files[f'eng-wiki/teams/{t}.md']=f'# {team["name"]}\n\nMembers: {", ".join(b.people[t])}.\n\nServices: '+', '.join(s['name'] for s in S if s['team']==t)+'.\n'
    for i in range(1,n(120)+1):
        r=R('howto',i);s,e=pick(r)
        files[f'eng-wiki/howto/{i:03d}-{s["repo"]}-{kebab(e)}.md']='\n'.join([f'# How to {r.choice(b.lex["verbs"])} a {words(e)} in {s["name"]}','']+[f'{j}. {x}' for j,x in enumerate(b.say('step',s,e,r,4),1)]+['',b.say('rule',s,e,r)[0],''])
    for i in range(1,n(60)+1):
        r=R('onb',i);s,e=pick(r)
        files[f'eng-wiki/onboarding/{i:02d}-{s["team"]}.md']='\n'.join([f'# Onboarding to {b.teams[s["team"]]["name"]}: week {1+i%4}','',b.para(['overview','ops'],s,e,r,4),''])
    return files

def infra(b):
    """platform-infra: Helm values, alert rules, pipelines and scripts per service."""
    files={}
    for s in b.services:
        r=_rng(b.seed,'infra',s['repo'])
        for env in b.lex['envs']:
            files[f'platform-infra/helm/{s["repo"]}/values-{env}.yaml']=f'# {s["name"]} in {env}\nimage: registry.harborpoint.internal/{s["repo"]}\nreplicas: {r.randint(2,10) if env=="prod" else 1}\nresources:\n  cpu: "{r.choice(["250m","500m","1","2"])}"\n  memory: "{r.choice(["512Mi","1Gi","2Gi","4Gi"])}"\nenv:\n'+''.join(f'  - name: {p["key"].upper().replace(".","_").replace("-","_")}\n    value: "{p["value"]}"\n' for e in r.sample(s['entities'],3) for p in s['detail'][e]['params'][:1])
        rules=[f'# Alert rules for {s["name"]}. Each alert links its runbook in the service repo.','groups:',f'  - name: {s["repo"]}','    rules:']
        for e in s['entities']:
            for a in s['detail'][e]['alerts']:rules+=[f'      - alert: {a}',f'        expr: {snake(s["repo"])}_{s["detail"][e]["table"]}_{r.choice(["errors_total","lag_seconds","queue_depth"])} > {r.randint(5,500)}',f'        for: {r.choice([5,10,15])}m',f'        annotations:',f'          runbook: {s["repo"]}/docs/runbooks/{kebab(a)}.md']
        files[f'platform-infra/alerts/{s["repo"]}.yaml']='\n'.join(rules)+'\n'
        files[f'platform-infra/pipelines/{s["repo"]}.yml']=f'# Build and deploy {s["name"]}.\nstages: [test, scan, deploy-staging, deploy-prod]\ndeploy-prod:\n  needs: [deploy-staging]\n  approval: {b.teams[s["team"]]["name"]}\n  window: "{r.choice(["Tue-Thu 10:00-15:00 ET","Mon-Thu 09:00-16:00 ET"])}"\n'
        files[f'platform-infra/scripts/{s["repo"]}-smoke.sh']=f'#!/bin/sh\n# Smoke test for {s["name"]} after a deploy: health, one read, one write in the sandbox tenant.\nset -eu\ncurl -fsS "$BASE_URL/health"\n'+''.join(f'curl -fsS "$BASE_URL{s["detail"][e]["endpoint"]}/smoke-{kebab(e)}"\n' for e in s['entities'][:3])
        files[f'platform-infra/docs/{s["repo"]}.md']=f'# {s["name"]} platform notes\n\n'+b.para(['ops'],s,s['entities'][0],r,4)+'\n'
    return files

# ---- facts, generate, catalog ------------------------------------------------------------------------------------------------
COMMENT={'.java':'//','.kt':'//','.go':'//','.ts':'//','.py':'#','.sql':'--','.yaml':'#','.yml':'#','.sh':'#','.cbl':'      *','.cpy':'      *'}

def read_jsonl(path):
    if not path.is_file():return []
    return [json.loads(l) for l in path.read_text(encoding='utf-8').splitlines() if l.strip()]

def splice(text,path,fact):
    """The file text with a fact's passage inserted at a fixed place: a new section before a Markdown file's second heading
    (or at its end), or a comment block (plus an optional code line) before the first definition of a code file."""
    ext=Path(path).suffix
    if ext=='.md':
        block=f'## {fact["heading"]}\n\n{fact["passage"].strip()}\n'+(f'\n`{fact["code"]}`\n' if fact.get('code') else '')+'\n'
        heads=[m.start() for m in re.finditer(r'^## ',text,re.M)]
        at=heads[1] if len(heads)>1 else len(text)
        return text[:at]+('' if text[:at].endswith('\n\n') else '\n')+block+text[at:]
    c=COMMENT[ext];width=64 if ext in ('.cbl','.cpy') else 100   # COBOL: the text ends by column 72, after the 8-column comment prefix
    lines=[];line='';anchor=fact.get('anchor') or ''
    passage=fact['passage'].strip().replace(anchor,anchor.replace(' ','\0')) if anchor else fact['passage']   # the anchor is never split across lines
    for w in passage.split():
        if line and len(line)+len(w)+1>width:lines.append(line);line=w
        else:line=(line+' '+w).strip()
    lines.append(line);lines=[l.replace('\0',' ') for l in lines]
    pad={'.java':'    ','.kt':'    ','.ts':'  ','.py':'    '}.get(ext,'')
    rows=text.split('\n')
    anchor={'.java':r'^public (class|interface)','.kt':r'^(data )?(class|interface)','.ts':r'^export (class|interface)','.py':r'^class ','.go':r'^type ','.sql':r'^CREATE ','.cbl':r'^       PROCEDURE DIVISION','.cpy':r'^       01 ','.yaml':None,'.yml':None,'.sh':r'^set '}.get(ext)
    idx=next((i for i,l in enumerate(rows) if anchor and re.match(anchor,l)),len(rows)-1)
    # Kotlin const val and TypeScript export const are top-level declarations, so with a code line the block goes above the class
    inside=ext in ('.java','.kt','.ts','.py') and idx<len(rows)-1 and not (fact.get('code') and ext in ('.kt','.ts'))
    block=[f'{pad if inside else ""}{c} {l}'.rstrip() for l in lines]+([f'{pad if inside else ""}{fact["code"]}'] if fact.get('code') else [])
    at=idx+1 if inside or (ext=='.cpy' and fact.get('code')) else idx   # a copybook's level-05 item goes under its 01 record
    return '\n'.join(rows[:at]+block+rows[at:])

def corpus(seed=SEED,scale=1.0,data=DATA,only=None):
    """(bank, {relative path: text}) for the whole corpus, facts spliced in. only: a list of service repos, for small test corpora."""
    b=Bank(seed,data);files={}
    if only:b.services=[s for s in b.services if s['repo'] in only]
    for s in b.services:files.update(ServiceWriter(b,s).all())
    files.update(wiki(b,scale));files.update(infra(b))
    facts=read_jsonl(data/'facts.jsonl')
    if facts and seed!=SEED:raise SystemExit(f'the facts in {data} name files and values of seed {SEED}; another seed needs its own facts and fixtures')
    for fact in facts:
        if only and fact['service'] not in only:continue
        if fact['path'] not in files and (only or scale<1):continue   # a small test corpus lacks some wiki pages
        if fact['path'] not in files:raise SystemExit(f"fact {fact['id']}: {fact['path']} is not a generated file (run catalog)")
        files[fact['path']]=splice(files[fact['path']],fact['path'],fact)
    return b,files

def manifest(files):
    h=hashlib.sha256()
    for k in sorted(files):h.update(k.encode()+b'\0'+hashlib.sha256(files[k].encode()).digest())
    return h.hexdigest()

def generate(out,seed=SEED,scale=1.0,data=DATA,only=None):
    return _write_corpus(_guard(out),seed,scale,data,only)

def _write_corpus(out,seed,scale,data,only):   # OUT already guarded (build guards it before pointing LIVING_MEMORY_ROOT at OUT/store)
    target=out/'corpus'
    b,files=corpus(seed,scale,data,only)
    if target.exists():shutil.rmtree(target)
    for k,v in files.items():
        p=target/k;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(v.encode('utf-8'))
    for repo in {k.split('/',1)[0] for k in files}:(target/repo/'.git').mkdir(exist_ok=True)
    value={'files':len(files),'repos':len({k.split('/',1)[0] for k in files}),'bytes':sum(len(v.encode()) for v in files.values()),'manifest':manifest(files),'seed':seed,'scale':scale,
           'facts':len(read_jsonl(data/'facts.jsonl'))}
    (out/'generate.json').write_text(json.dumps(value,indent=1),encoding='utf-8');return value

def catalog(seed=SEED):
    """Per service: its generated files grouped by kind, the entity details and the people: what a fact writer needs."""
    b,files=corpus(seed)
    out={}
    for k in sorted(files):
        repo,rel=k.split('/',1);out.setdefault(repo,[]).append(rel)
    return {'services':{s['repo']:{'name':s['name'],'lang':s['lang'],'team':b.teams[s['team']]['name'],'people':b.people[s['team']],'purpose':s['purpose'],
                                    'entities':{e:{k:v for k,v in s['detail'][e].items() if k in ('params','codes','alerts','topics','table','endpoint','flag')} for e in s['entities']}}
                        for s in b.services},'files':out}

# ---- build -------------------------------------------------------------------------------------------------------------------
def _protected():
    """Folders the generator and build must never write into or delete: every store Living Memory could be using (the
    environment overrides, the shared configuration's store and the legacy locations), the configuration folder and this
    repository (the installer ships evaluation/ whole)."""
    from core import storage
    found=[HERE.parent,storage.config_path().parent]
    for name in ('LIVING_MEMORY_ROOT','LIVING_MEMORY_HOME'):
        if os.environ.get(name):found.append(Path(os.environ[name]).expanduser())
    try:
        configured=storage._configured()
        if configured:found.append(configured)
    except ValueError:pass
    found+=storage.legacy_roots()
    return [p.resolve() for p in found]

def _guard(out):
    """OUT resolved, or SystemExit when it overlaps a protected folder (either one inside the other)."""
    out=Path(out).expanduser().resolve()
    for p in _protected():
        if out==p or p in out.parents or out in p.parents:raise SystemExit(f'refusing to write to {out}: it overlaps {p}')
    return out

def build(out,model_from=None,seed=SEED,skip_generate=False,scale=1.0):
    out=_guard(out);store=out/'store'
    models=[]
    if model_from:   # checked before anything is removed
        src=Path(model_from).expanduser()/'.models'
        models=[d for d in src.iterdir() if d.is_dir()] if src.is_dir() else []
        if not models:raise SystemExit(f'no model folder in {src}')
    if skip_generate and not ((out/'generate.json').is_file() and (out/'corpus').is_dir()):raise SystemExit(f'--skip-generate: no generated corpus in {out}')
    saved={k:os.environ.get(k) for k in ('LIVING_MEMORY_NO_BACKGROUND','LIVING_MEMORY_ROOT')}
    os.environ['LIVING_MEMORY_NO_BACKGROUND']='1';os.environ['LIVING_MEMORY_ROOT']=str(store)
    try:return _build(out,store,models,seed,skip_generate,scale)
    finally:
        for k,v in saved.items():
            if v is None:os.environ.pop(k,None)
            else:os.environ[k]=v

def _build(out,store,models,seed,skip_generate,scale):
    timings={}
    if not skip_generate:started=time.perf_counter();timings['generate']=_write_corpus(out,seed,scale,DATA,None);timings['generate_s']=round(time.perf_counter()-started,1)
    if store.exists():shutil.rmtree(store)
    from core.init_domain import init_domain
    from core.migration import migrate_schema
    from core.repository import atomic_write,canonical_json
    from core import sources
    init_domain(DOMAIN,[str(out/'corpus')],store);migrate_schema(store)
    from core.migration import DEFAULT_TAGS
    atomic_write(store/'tag_taxonomy.json',canonical_json({'tags':sorted(set(DEFAULT_TAGS)|NOTE_TAGS)}))
    for model in models:   # the model only: no store-specific files such as learned weights
        shutil.copytree(model,store/'.models'/model.name,ignore=shutil.ignore_patterns('tokenizer.marshal'))
    sources.EMBED_MAX=10**9;sources.EMBED_SECONDS=10**9
    started=time.perf_counter();synced=sources.sync(store,DOMAIN);timings['sync_s']=round(time.perf_counter()-started,1)
    timings['sync']={k:v for k,v in synced.items() if k in ('files','chunks','embedded','pending')} if isinstance(synced,dict) else synced
    if not (isinstance(synced,dict) and synced.get('files')):raise SystemExit(f'the sync indexed no files from {out/"corpus"}: {synced}')
    started=time.perf_counter();timings['notes']=write_notes(store,seed);timings['notes_s']=round(time.perf_counter()-started,1)
    db=sources.db_path(store,DOMAIN);timings['sources_db_mb']=round(db.stat().st_size/2**20,1) if db.exists() else None
    (out/'build.json').write_text(json.dumps(timings,indent=1),encoding='utf-8');return timings

NOTE_TAGS={'subject/project','concern/knowledge','concern/decision','concern/workflow','concern/architecture','concern/constraint','concern/bug'}
NOTE_TYPE_TAG={'knowledge':'concern/knowledge','decision':'concern/decision','runbook':'concern/workflow','bug':'concern/bug','plan':'concern/workflow','risk':'concern/constraint','status':'concern/knowledge','research':'concern/knowledge','context':'concern/knowledge'}

def note_specs(b):
    """The templated notes: per entity a lifecycle note, a decision per setting, a runbook per alert and a bug per error code
    pattern, plus team-level plans, risks, status and incident notes. Titles are unique."""
    out=[]
    def add(kind,title,body,status=None):out.append({'type':kind,'title':title,'body':body,'status':status})
    for s in b.services:
        for e in s['entities']:
            d=s['detail'][e];r=_rng(b.seed,'note',s['repo'],e)
            add('knowledge',f'{s["name"]}: {words(e)} lifecycle',b.para(['overview'],s,e,r,3)+'\n\n## Details\n'+'\n'.join(f'- **{t}:** {x}' for t,x in zip(('Rule','Events','Operations'),(b.say('rule',s,e,r)[0],', '.join(d['topics']),b.say('ops',s,e,r)[0]))))
            for p in d['params']:
                add('decision',f'{s["name"]}: {p["name"]} for {words(e)} is {p["value"]}',f'The {p["name"]} for {words(e)} processing in {s["name"]} is {p["value"]}, set by `{p["key"]}`.\n\n## Why\n'+b.para(['adr_context'],s,e,r,2)+'\n\n## Alternatives considered\n'+b.say('adr_decision',s,e,r)[0])
            for a in d['alerts']:
                add('runbook',f'{s["name"]}: handling {a}',b.say('symptom',s,e,r)[0]+'\n\n## Steps\n'+'\n'.join(f'{i}. {x}' for i,x in enumerate(b.say('step',s,e,r,3),1))+'\n\n## Roll back\n'+b.say('rollback',s,e,r)[0])
            code=d['codes'][2]
            add('bug',f'{s["name"]}: {code} on {words(e)} {r.choice(d["verbs"])}',b.say('incident_summary',s,e,r)[0]+'\n\n## Cause\n'+b.say('incident_cause',s,e,r)[0]+'\n\n## Fix\n'+b.say('incident_action',s,e,r)[0],status='resolved' if r.random()<.5 else None)
            people=b.people[s['team']]
            add('context',f'{s["name"]}: who to ask about {words(e)}',f'{r.choice(people)} knows the {words(e)} flow in {s["name"]} best; {r.choice(people)} reviews changes to it.\n\n## Details\n- **Team:** {b.teams[s["team"]]["name"]}\n- **Alerts:** '+', '.join(f'`{a}`' for a in d['alerts'])+'\n- **Note:** '+b.say('ops',s,e,r)[0])
            add('knowledge',f'{s["name"]}: {words(e)} storage and history',f'{words(e).capitalize()} records live in `{d["table"]}`; every status change adds a row to `{d["history"]}`.\n\n## Details\n- **Endpoint:** `{d["endpoint"]}`\n- **Flag:** `{d["flag"]}`\n- **Codes:** '+', '.join(f'`{c}`' for c in d['codes']))
        for dep in s['depends']:
            if dep not in b.by_repo:continue
            e=s['entities'][len(dep)%len(s['entities'])];r=_rng(b.seed,'dep',s['repo'],dep)
            add('knowledge',f'{s["name"]} depends on {b.by_repo[dep]["name"]}',b.para(['overview','ops'],s,e,r,3,dep=b.by_repo[dep]['name']))
        for i in range(10):
            r=_rng(b.seed,'plan',s['repo'],i);e=r.choice(s['entities'])
            add('plan',f'{s["name"]} plan {i+1}: {words(e)} {r.choice(["batching","retries","history table","config move","replica reads"])}',b.say('adr_decision',s,e,r)[0]+'\n\n## Details\n'+'\n'.join(f'- {x}' for x in b.say('incident_action',s,e,r,2)),status='resolved' if i<4 else None)
        for i in range(6):
            r=_rng(b.seed,'risk',s['repo'],i);e=r.choice(s['entities'])
            add('risk',f'{s["name"]} risk {i+1}: {words(e)} {r.choice(["backlog at month end","dependency timeout","config drift","schema change"])}',b.say('incident_summary',s,e,r)[0]+'\n\n## Details\n- '+b.say('incident_action',s,e,r)[0])
        for i in range(12):
            r=_rng(b.seed,'status',s['repo'],i);e=r.choice(s['entities'])
            add('status',f'{s["name"]} status {2026}-{i+1:02d}',b.para(['ops','adr_consequence'],s,e,r,3))
        for i in range(10):
            r=_rng(b.seed,'incident',s['repo'],i);e=r.choice(s['entities'])
            add('bug',f'{s["name"]} incident {i+1}: {words(e)} {r.choice(["delay","duplicate events","stuck PENDING","reconciliation break"])}',b.say('incident_summary',s,e,r)[0]+'\n\n## Cause\n'+b.para(['incident_cause'],s,e,r,2)+'\n\n## Fix\n'+b.say('incident_action',s,e,r)[0],status='resolved' if i%3 else None)
        for i in range(13):
            r=_rng(b.seed,'meeting',s['repo'],i);e=r.choice(s['entities']);topic=r.choice(b.lex['meeting_topics'])
            add('decision',f'{s["name"]} {topic} decision {i+1}: {words(e)}',b.say('adr_decision',s,e,r)[0]+f' Agreed at the {topic} meeting.\n\n## Why\n'+b.para(['adr_context'],s,e,r,2)+'\n\n## Alternatives considered\n'+b.say('adr_consequence',s,e,r)[0])
        for i in range(8):
            r=_rng(b.seed,'research',s['repo'],i);e=r.choice(s['entities'])
            add('research',f'{s["name"]} research {i+1}: {words(e)} {r.choice(["throughput","latency","error budget","storage growth"])}',f'What {s["name"]} measured about {words(e)} processing, and what is still open.\n\n## Findings\n'+b.para(['ops','rule'],s,e,r,3)+'\n\n## Open questions\n- '+b.say('adr_context',s,e,r)[0])
    seen=set();uniq=[]
    for n in out:
        if n['title'] in seen:continue
        seen.add(n['title']);uniq.append(n)
    return uniq

def write_notes(store,seed=SEED):
    """Templated notes plus bank/notes.jsonl, written as files and indexed once (capture one by one is quadratic at this size).
    Resolved and replaced notes are written with that status straight into the archive, as a resolve or supersede leaves
    them, so the build makes no per-note write. Ids derive from the title, so rebuilds give the same ids."""
    import uuid
    from core.notes import build_note,retirement_record
    from core.repository import reconcile,serialize
    b=Bank(seed);specs=note_specs(b)+[dict(n,model=True) for n in read_jsonl(DATA/'notes.jsonl')]
    ids={n['title']:str(uuid.uuid5(uuid.NAMESPACE_URL,'harborpoint:'+n['title'])) for n in specs}
    replaced={n['supersedes']:ids[n['title']] for n in specs if n.get('supersedes') in ids}
    counts={'resolved':0,'superseded':0}
    for n in specs:
        tags=['subject/project',NOTE_TYPE_TAG.get(n['type'],'concern/knowledge')]
        old=[ids[n['supersedes']]] if n.get('supersedes') in ids else ()
        path,note,text=build_note(n['title'],n['body'],tags,DOMAIN,store,note_type=n['type'],note_id=ids[n['title']],supersedes=old)
        status='superseded' if n['title'] in replaced else n.get('status')
        if status:
            note['status']=status
            if status=='superseded':note['superseded_by']=replaced[n['title']]
            note['last_retirement']=retirement_record('supersede' if status=='superseded' else 'resolve','agent',f"{DOMAIN}:{replaced[n['title']]}" if status=='superseded' else None)
            path=path.parent.parent/'archive'/path.name;text=serialize(note);counts[status]+=1
        path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(text.encode('utf-8'))
    reconcile(DOMAIN,store,sync_overlay=False,full=True)
    return {'notes':len(specs),'templated':sum(1 for n in specs if not n.get('model')),**counts}

# ---- check -------------------------------------------------------------------------------------------------------------------
STOP=set('a an and are as at be by can do does for from has have how i if in is it its of on or our should that the their them then this to was what when where which who why will with we you'.split())

def content_words(text):return {w for w in re.findall(r'[a-z0-9]+',text.lower()) if w not in STOP and len(w)>2}

def check(out=None,seed=SEED,data=DATA,only=None):
    """Problems with the facts and fixtures, as a list of strings (empty when all pass)."""
    b,files=corpus(seed,data=data,only=only);problems=[]
    facts={f['id']:f for f in read_jsonl(data/'facts.jsonl') if not only or f['service'] in only}
    from core.repository import find_secrets
    for k,v in files.items():
        if find_secrets(v):problems.append(f'{k}: the credential scanner would redact part of it')
    for fid,f in facts.items():
        n=sum(v.count(f['anchor']) for v in files.values())
        if n!=1:problems.append(f'fact {fid}: anchor {f["anchor"]!r} occurs {n} times in the corpus')
        elif f['anchor'] not in files[f['path']]:problems.append(f'fact {fid}: anchor is not in {f["path"]}')
    ask=data/'ask-bank.json'
    if ask.is_file():
        fixture=json.loads(ask.read_text(encoding='utf-8'));splits={}
        for c in fixture['cases']:
            for e in c['expect']:
                k=f"{e['source']}/{e['path']}"
                if k not in files:problems.append(f'question {c["question"]!r}: {k} is not a generated file')
                elif e['anchor'] not in files[k]:problems.append(f'question {c["question"]!r}: anchor {e["anchor"]!r} not in {k}')
                elif c.get('fact') in facts and (e['anchor']!=facts[c['fact']]['anchor'] or k!=facts[c['fact']]['path']):problems.append(f'question {c["question"]!r}: expects {k} {e["anchor"]!r}, not the anchor of its fact')
                elif '\n' in e['anchor']:problems.append(f'question {c["question"]!r}: its anchor spans lines')
            if c.get('fact'):splits.setdefault(c['fact'],set()).add(c.get('split'))
            if c.get('kind')=='paraphrase' and c.get('fact') in facts:
                f=facts[c['fact']];qw=content_words(c['question'])-content_words(b.by_repo[f['service']]['name'])
                shared=qw&content_words(f['passage']+' '+f.get('code',''))
                if qw and len(shared)/len(qw)>0.34:problems.append(f'paraphrase {c["question"]!r} shares {sorted(shared)} with its passage')
            if c.get('kind')=='negative':
                for term in c.get('absent',[]):
                    if any(term.lower() in v.lower() for v in files.values()):problems.append(f'negative {c["question"]!r}: {term!r} appears in the corpus')
        problems+=[f'fact {k}: questions in both splits' for k,v in splits.items() if len(v)>1]
        retrieval=data/'retrieval-bank.json'
        if retrieval.is_file():   # a source question, or a note stating a fact's rule, has that fact's split
            fixture=json.loads(retrieval.read_text(encoding='utf-8'));notes={n['key']:n for n in read_jsonl(data/'notes.jsonl')}
            pairs=[(c['question'],c.get('fact'),c.get('split')) for c in fixture.get('sources',[])]
            pairs+=[(c['prompt'],notes[c['note']].get('fact'),c.get('split')) for c in fixture.get('retrieval',[]) if c.get('note') in notes]
            for text,fact,split in pairs:
                if fact in splits and splits[fact]!={split}:problems.append(f'{text!r}: split {split}, but the questions about fact {fact} are {sorted(splits[fact])}')
    return problems

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    p.add_argument('command',choices=('generate','build','check','catalog'))
    p.add_argument('--out',default='~/LivingMemory-bench/bank');p.add_argument('--seed',type=int,default=SEED)
    p.add_argument('--scale',type=float,default=1.0,help='Shrink the shared wiki for quick tests (service repos are always whole)')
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
