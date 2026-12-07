"""Score the source excerpts `ask` returns against a fixture of questions and where their answers are.

Calls core.sources.search, the function behind the excerpts of `ask` and the alm-read MCP tool, on a real store. It reads the
domain's knowledge-base index only: no CLI command runs, so nothing is added to the usage diary or the retrieval traces.

A fixture holds {"domain": D, "cases": [...]}. Each case has a "question", a "kind" (any label; "negative" for questions no source
answers), "expect": a list of {"source", "path", "anchor"}, and optionally a "split" ("dev" or "holdout": --split scores one). Any listed location counts. The anchor is a literal string; its
first line in the file as it is on disk now is the answer line, so the fixture survives line drift after a source sync.

Variants:
  F  the default: word-match excerpts in lexical order, with meaning-channel excerpts only when word matches run out
  L  lexical only (core.semantic.USE_SEMANTIC off): a store with no model installed
  V  the meaning channel alone (sources._semantic_rows), a diagnostic; whole chunks, no document-folder filter
  H  the prompt hook's excerpt channel (runtime.prompt_sources, a fresh session each question): at most SOURCE_EXCERPTS excerpts
     behind its word and meaning gates. file_hit@k is the share whose expected file was injected, negatives_with_excerpts the false
     injection. The real hook asks this channel only when fewer than two notes match the prompt; H asks it every time

Metrics per variant, overall and per kind:
  file_hit@k  an excerpt from an expected file in the first k
  span_hit@k  an excerpt whose line range covers an expected anchor line in the first k
  near_hit@k  an excerpt within NEAR lines of an expected anchor line in the first k
  mrr         1 / rank of the first file hit
  precision   share of returned excerpts that come from an expected file
  negatives_with_excerpts  negative questions that got any excerpt
  chars       excerpt characters returned per question (tokens about chars/4), and p50/p95 latency

Each positive case also gets "shared": the share of its question's words found in the indexed chunk that holds the expected
anchor line (best over its expected locations). Cases that share no word get a second row, "KIND (no shared word)": the word
index cannot find those and the meaning channel rarely does, so the row shows how much of a kind's score is out of reach.

    python evaluation/eval_ask.py --fixture ~/LivingMemory/.eval/ask-sandbox.json [--root STORE] [--variant F,L,V,H] [--limit 5] [--split dev|holdout] [--json]
"""
from __future__ import annotations
import argparse,json,re,sqlite3,sys,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
sys.path.insert(0,str(Path(__file__).resolve().parent))
from core import runtime,semantic,sources
from core.search import stem,terms
from core.storage import resolve_root
from eval_retrieval import _pct,_ratio

VARIANTS=('F','L','V','H')
DEFAULT=('F','L','V')   # H is asked for by name
NEAR=25   # near_hit: an excerpt within this many lines of the anchor line. Excerpts are 1 to 5 lines, so an exact span is a strict test

def _anchor_line(file,anchor,cache):
    """The 1-based line of the anchor's first occurrence in the file, or None (file missing or anchor gone)."""
    if file not in cache:
        try:cache[file]=Path(file).read_text(encoding='utf-8',errors='replace').replace('\r\n','\n').split('\n')
        except OSError:cache[file]=None
    lines=cache[file]
    if lines is None:return None
    return next((i for i,line in enumerate(lines,1) if anchor in line),None)

def _targets(case,roots,cache):
    """[(source, path, anchor line or None)] for a case's expected locations. A broken anchor is reported, not scored as a span."""
    out=[]
    for e in case['expect']:
        root=roots.get(e['source'])
        line=_anchor_line(str(Path(root)/e['path']),e['anchor'],cache) if root else None
        out.append((e['source'],e['path'],line))
    return out

def _shared(db,question,targets):
    """Share of the question's stemmed words that the chunk holding an anchor line contains (best over targets), or None."""
    asked=list(dict.fromkeys(stem(t) for t in terms(sources.split_camel(question))))
    best=None
    for source,path,line in targets:
        if line is None or not asked:continue
        row=db.execute('SELECT c.symbol,c.path,f.text FROM chunk c JOIN chunk_fts f ON f.rowid=c.id WHERE c.source=? AND c.path=? '
                       'AND c.line_start<=? AND c.line_end>=? ORDER BY c.line_end-c.line_start LIMIT 1',(source,path,line,line)).fetchone()
        if row is None:continue
        have=sources._stems(row[0] or '',row[1],row[2])
        share=sum(1 for w in asked if sources._covers(have,w))/len(asked)
        best=share if best is None else max(best,share)
    return None if best is None else round(best,3)

def _meaning_only(root,domain,question,limit):
    """Variant V: the meaning channel's chunks, at most two per file, as excerpt-shaped rows."""
    db=sources._readonly(root,domain)
    if db is None:return []
    try:rows=sources._semantic_rows(db,root,question,sources.SEMANTIC_TOP)
    finally:db.close()
    out=[];per={}
    for cid,source,path,kind,symbol,start,end,text,score,url,title in rows:
        if per.get((source,path),0)>=2:continue
        per[(source,path)]=per.get((source,path),0)+1
        out.append({'source':source,'path':path,'line_start':start,'line_end':end,'snippet':text})
        if len(out)>=limit:break
    return out

CITED=re.compile(r':(\d+)-(\d+)')

def _hook(root,domain,question):
    """Variant H: the excerpts the prompt hook injects, as excerpt-shaped rows. The state is a bound session's (domain pinned, nothing shown
    yet), so the hint and the excerpt width are a fresh session's. Each key is SOURCE:PATH:LINE (a path may hold a colon); its block line, in
    the same order, gives the cited line range and the snippet. A page cited by its address has no range: its first line stands for it."""
    text,keys=runtime.prompt_sources(question,root,domain,{'domain':domain},{})
    out=[]
    for key,line in zip(keys,(text or '').split('\n')[1:]):
        head,first=key.rsplit(':',1);source,path=head.split(':',1)
        label,_,snippet=line.partition(' — ')
        at=label.find(path+':')   # the range follows the path; a symbol after it may hold digits too
        cited=CITED.match(label,at+len(path)) if at>=0 else None
        start,end=map(int,cited.groups()) if cited else (int(first),int(first))
        out.append({'source':source,'path':path,'line_start':start,'line_end':end,'snippet':snippet})
    return out

def _search(variant,root,domain,question,limit):
    if variant=='V':return _meaning_only(root,domain,question,limit)
    if variant=='H':return _hook(root,domain,question)
    saved=semantic.USE_SEMANTIC
    semantic.USE_SEMANTIC=variant!='L'
    try:return sources.search(root,domain,question,limit)
    finally:semantic.USE_SEMANTIC=saved

def score_case(hits,targets):
    files={(s,p) for s,p,_ in targets}
    first_file=next((i for i,h in enumerate(hits,1) if (h['source'],h['path']) in files),None)
    def first(slack):
        return next((i for i,h in enumerate(hits,1) if any(h['source']==s and h['path']==p and line is not None
                                                            and h['line_start']-slack<=line<=h['line_end']+slack for s,p,line in targets)),None)
    return {'first_file':first_file,'first_span':first(0),'first_near':first(NEAR),'in_file':sum((h['source'],h['path']) in files for h in hits)}

def _summary(rows,limit):
    positive=[r for r in rows if r['expect']];negative=[r for r in rows if not r['expect']]
    def at(key,k):return _ratio(sum(1 for r in positive if r[key] and r[key]<=k),len(positive))
    returned=sum(r['returned'] for r in positive)
    out={'cases':len(rows),'positive':len(positive),'negative':len(negative)}
    for k in (1,3,limit):out[f'file_hit@{k}']=at('first_file',k)
    for k in (1,3,limit):out[f'span_hit@{k}']=at('first_span',k)
    out[f'near_hit@{limit}']=at('first_near',limit)
    out['mrr']=round(sum(1/r['first_file'] for r in positive if r['first_file'])/len(positive),3) if positive else None
    out['precision']=_ratio(sum(r['in_file'] for r in positive),returned)
    out['negatives_with_excerpts']=_ratio(sum(1 for r in negative if r['returned']),len(negative))
    out['chars_per_question']=round(sum(r['chars'] for r in rows)/len(rows)) if rows else None
    out['p50_ms']=_pct([r['ms'] for r in rows],.5);out['p95_ms']=_pct([r['ms'] for r in rows],.95)
    return out

def run(fixture_path,root=None,variants=DEFAULT,limit=5,domain=None,split=None):
    fixture=json.loads(Path(fixture_path).expanduser().read_text(encoding='utf-8-sig'))
    root=resolve_root(root)[0]
    domain=domain or fixture['domain']
    path=sources.db_path(root,domain)
    if not path.is_file():raise SystemExit(f'no knowledge-base index for {domain}: run source-sync first')
    cases=[c for c in fixture['cases'] if not split or c.get('split')==split]
    if not cases:raise SystemExit(f'no cases in split {split!r}' if split else 'the fixture has no cases')
    cache={}
    db=sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)
    try:
        roots=dict(db.execute('SELECT name,root FROM source'))
        shared=[_shared(db,c['question'],_targets(c,roots,cache)) for c in cases]
    finally:db.close()
    broken=[{'question':c['question'],'source':e['source'],'path':e['path'],'anchor':e['anchor']}
            for c in cases for e,t in zip(c['expect'],_targets(c,roots,cache)) if t[2] is None]
    report={'fixture':str(fixture_path),'domain':domain,'limit':limit,'split':split,'model':semantic.installed(root),'broken_anchors':broken,'variants':{}}
    for variant in variants:
        rows=[]
        for case,share in zip(cases,shared):
            targets=_targets(case,roots,cache)
            started=time.perf_counter()
            hits=_search(variant,root,domain,case['question'],limit)
            ms=(time.perf_counter()-started)*1000
            row={'kind':case.get('kind'),'question':case['question'],'expect':[f'{s}:{p}' for s,p,_ in targets],'returned':len(hits),
                 'chars':sum(len(h.get('snippet') or '') for h in hits),'ms':ms,
                 'shared':share,'got':[f"{h['source']}:{h['path']}:{h['line_start']}-{h['line_end']}" for h in hits]}
            row.update(score_case(hits,targets) if targets else {'first_file':None,'first_span':None,'first_near':None,'in_file':0})
            rows.append(row)
        kinds={}
        for r in rows:
            kinds.setdefault(r['kind'],[]).append(r)
            if r['shared']==0:kinds.setdefault(f"{r['kind']} (no shared word)",[]).append(r)
        report['variants'][variant]={'overall':_summary(rows,limit),
                                     'by_kind':{k:_summary(v,limit) for k,v in sorted(kinds.items(),key=lambda kv:str(kv[0]))},
                                     'misses':[{'kind':r['kind'],'question':r['question'],'expect':r['expect'],'got':r['got']} for r in rows if r['expect'] and not r['first_file']],
                                     'file_not_span':[{'question':r['question'],'got':r['got']} for r in rows if r['expect'] and r['first_file'] and not r['first_span']],
                                     'negatives':[{'question':r['question'],'got':r['got']} for r in rows if not r['expect'] and r['returned']],
                                     'cases':rows}
    return report

def _table(report):
    keys=[k for k in next(iter(report['variants'].values()))['overall'] if k not in ('cases',)]
    lines=[f"domain {report['domain']}  model {report['model']}  limit {report['limit']}"+(f"  split {report['split']}" if report.get('split') else '')]
    if report['broken_anchors']:lines.append(f"broken anchors: {len(report['broken_anchors'])} (see --json)")
    lines.append('variant  '+'  '.join(keys))
    for name,v in report['variants'].items():lines.append(f'{name:<8} '+'  '.join(str(v['overall'][k]) for k in keys))
    for name,v in report['variants'].items():
        n=report['limit']
        lines.append(f'\n{name} by kind: kind  positive  file_hit@1  file_hit@{n}  near_hit@{n}  span_hit@{n}  mrr')
        for kind,s in v['by_kind'].items():
            if s['positive']:lines.append(f"  {kind:<11} {s['positive']:>3}  {s['file_hit@1']}  {s[f'file_hit@{n}']}  {s[f'near_hit@{n}']}  {s[f'span_hit@{n}']}  {s['mrr']}")
        lines.append(f"  misses {len(v['misses'])}, file without span {len(v['file_not_span'])}, negatives with excerpts {len(v['negatives'])}")
    return '\n'.join(lines)

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--fixture',required=True);parser.add_argument('--root');parser.add_argument('--domain')
    parser.add_argument('--variant',default=','.join(DEFAULT),help='Comma-separated: F fused (default ask), L lexical only, V meaning only, H the prompt hook')
    parser.add_argument('--limit',type=int,default=5,help='Excerpts per question, as ask --limit (default 5)')
    parser.add_argument('--split',choices=('dev','holdout'),help='Score only the cases with this split label')
    parser.add_argument('--json',action='store_true')
    args=parser.parse_args(argv)
    variants=[v.strip().upper() for v in args.variant.split(',') if v.strip()]
    if not variants or any(v not in VARIANTS for v in variants):parser.error(f'--variant takes {",".join(VARIANTS)}')
    if not 1<=args.limit<=20:parser.error('--limit must be from 1 to 20')
    report=run(args.fixture,args.root,variants,args.limit,args.domain,args.split)
    print(json.dumps(report,indent=2,ensure_ascii=False) if args.json else _table(report))
    return 0

if __name__=='__main__':sys.exit(main())
