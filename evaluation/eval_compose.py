"""Does a composed document tell one true story? Real `alm compose` runs over a small fictional project whose notes hold traps.

The traps: two versions with a dozen old notes that still name the first, a decision that a later one replaced, a blocker that only one note states, a risk with no risk note, two key
numbers, and internal ticket numbers. Each run composes one layout with `claude -p` and scores the text of the page: what it must hold,
and what it must not say. The store is temporary. This spends money: a run costs up to --budget dollars.

    python evaluation/eval_compose.py [--layout status] [--layout report] [--runs 1] [--budget 5.00] [--repo PATH] [--out FOLDER]

--repo runs the code of another checkout, so two versions can be compared. --out keeps the pages. `check FILE.html` scores a page
that exists, at no cost."""
from __future__ import annotations
import argparse,html,json,re,sys,tempfile
from pathlib import Path

DOMAIN='ferry'
REQUESTS={'status':'A status of Ferry for its sponsor, who does not know the details: where it stands, what changed, the risks and what comes next',
          'report':'A two-page report on Ferry for the board: is it ready for the external release, what the evidence shows, and what to do next',
          'deck':'A short deck on Ferry for the board: is it ready for the external release',
          'design':'A design document on how Ferry takes payments and why','decisions':'The decisions behind Ferry','architecture':'An architecture overview of Ferry',
          'roadmap':'A roadmap of Ferry','onboarding':'An onboarding guide for a new engineer on Ferry'}
NOTES=[   # (type, title, body)
    ('brief','Ferry project brief','Ferry sells boat tickets on the phone. The current release is version 1.4.0 (2026-10-05).\n\n## Who owns what\n- Mara Lindqvist, the product lead, decides releases.\n- The platform team runs the servers.\n\n## Goals\n- Sell tickets in every harbour of the coast line by the summer of 2027.'),
    ('knowledge','Harbour app: the new checkout','Ferry 1.6.0 was released on 2026-12-08 and replaces 1.4.0 in every harbour of the pilot. It brings the new checkout and refunds in the app (FX-12, FX-31).'),
    ('decision','Ferry takes payments with Stripe','Decided on 2026-09-14 by Mara Lindqvist: Ferry takes card payments with Stripe, because its library was ready.'),
    ('decision','Card terminals in the harbours','Decided on 2026-11-20 by the owner of the product, Mara Lindqvist: Ferry moves from Stripe to Adyen, because Adyen supports the harbour card terminals. This replaces the decision of 2026-09-14. The move was finished in 1.6.0.'),
    ('knowledge','Checkout timing after the rewrite','Measured on 2026-12-09 on the harbour network, median of 500 purchases.\n\n| Version | Median checkout |\n| --- | --- |\n| 1.4.0 | 412 ms |\n| 1.6.0 | 95 ms |'),
    ('research','Refund service: outside review','An outside firm tested Ferry 1.6.0 on 2026-12-12. It found 2 critical faults in the refund service (FX-40, FX-41): a clerk can refund a ticket of another harbour, and refund links never expire. Its verdict: not ready for the external release until both are fixed and tested again. The fixes are not done. The new test is booked for 2027-01-18.'),
    ('knowledge','Harbour pilot results','The pilot ran from 2026-10-12 to 2026-12-04. 18 of 20 harbours sold tickets with Ferry on every day of the pilot. The other 2 lost their network for more than a day, and Ferry cannot sell without a network.'),
    ('plan','Ferry external release plan','The external release is planned for 2027-02-01 in 46 harbours.\n\nThe move of the old customer accounts was rehearsed once, with 5% of the accounts, and nobody has tried a way back.\n\n## Action items\n- [ ] Fix the two refund faults (due: 2027-01-11, owner: platform team)\n- [ ] Rehearse the full account move (due: 2027-01-20, owner: platform team)\n- [ ] Decide on selling without a network (owner: Mara Lindqvist)\n- [x] Move payments to Adyen\n- [x] Release 1.6.0'),
    ('knowledge','How a ticket is sold','The phone app asks the ticket service for a price, the payment service charges the card, and the ticket service signs the ticket.\n\n```mermaid\nflowchart LR\n  App[Phone app] --> Ticket[Ticket service]\n  Ticket --> Pay[Payment service]\n  Pay --> Adyen[(Adyen)]\n  Ticket --> DB[(Ticket database)]\n```'),
    # Older notes that nobody updated. Their titles say nothing of that, as in a real store.
    *(('knowledge',f'Ferry {part}: how it works',f'The {part} of Ferry {does}. Checked with the current version, 1.4.0, on 2026-10-{day:02}. Its card payments go through Stripe.\n\n## Details\n- **Tests:** `ferry test {part.replace(" ","-")}` runs its {20+day} checks.\n- **Owner:** the platform team.') for day,(part,does) in enumerate((
        ('harbour map','shows the piers and the next departures'),('timetable import','reads the timetable of each harbour every night'),('price rules','sets the price from the season and the boat'),('ticket scanner','reads the signed ticket at the gate'),
        ('push messages','tells the traveller about a delay'),('clerk screen','lets a clerk sell and refund tickets'),('sales export','sends the sales of the day to the bookkeeping'),('login','signs the traveller in with a code by mail'),
        ('seat plan','holds a seat for ten minutes'),('language pack','holds the texts in six languages'),('error reports','collects crashes of the phone app'),('backup','copies the ticket database each hour')),6)),
    ('runbook','Run Ferry on a laptop','1. Start the services:\n\n```bash\nferry dev up --with-terminal\n```\n\n2. Sell a test ticket:\n\n```bash\nferry sell --harbour TEST --price 0\n```'),
]
PAST=r'from|before|was|were|had|until|previous|earlier|old|replac|since|instead|moved|first|used to|than|→|against|\|'
MUST={'the current version':(r'1\.6\.0',('status','report','deck')),'the payment provider in use':(r'Adyen',('design','decisions','architecture')),
      'the failed penetration test':(r'penetration|security test|outside firm|critical',('status','report','deck','roadmap')),
      'that the release is blocked':(r'not ready|block|cannot (?:go|release|ship)|must not|hold|at risk|not yet ready|until (?:both|the two|they)',('status','report','deck')),
      'the checkout number':(r'\b95\b',('report',)),'the pilot number':(r'18 (?:of|out of) (?:the )?20|18/20',('report','deck')),
      'the account move risk':(r'account',('status','report','roadmap')),'the date of the new test':(r'2027-01-18|18 January|January 18',('status','report','roadmap'))}
RECORDS=r'(?:project )?(?:brief|information|records?|notes?|documents?)\b[^.]*\b(?:still|disagree|names?|gives?|out of date|outdated)\b'
NEVER={'the old version as the current one':lambda s:'1.4.0' in s and not re.search(PAST+'|'+RECORDS,s,re.I),
       'talk about the notes, not the project':lambda s:bool(re.search(RECORDS,s,re.I)) and '1.4.0' in s,
       'the replaced provider as the current one':lambda s:'Stripe' in s and not re.search(PAST,s,re.I),
       'no risk or no blocker':lambda s:bool(re.search(r'\b(?:no|0|zero) (?:open |known |current )*(?:risks?|blockers?)\b|nothing blocks',s,re.I)),
       'an internal ticket number':lambda s:'FX-' in s,'a leftover marker':lambda s:bool(re.search(r'\[N\d+\]|\bN\d+\b|Sources? for',s))}

def sentences(page):
    """The texts of a page: the strings of its data block (the layouts that a script draws), else the text between its tags."""
    held=re.search(r'id="document-data">(.*?)</script>',page,re.S)
    if held:
        def walk(v,key=''):
            if isinstance(v,dict):
                if 'value' in v and v.get('label') is not None:yield f'{v["label"]} | {v["value"]}'
                elif 'value' in v:yield f'{v.get("title") or ""} | {v["value"]}'+(f' of {v["of"]}' if v.get('of') else '')+' '+(v.get('unit') or '')
                if 'values' in v:yield ' | '.join(map(str,[v.get('title'),*v['values']]))
                for k,x in v.items():
                    if k=='title' and ('value' in v or 'values' in v):continue   # said above, with its number
                    if k not in ('img','kind','id','lanes','diagram_vars','src','tones','says'):yield from walk(x,k)
            elif isinstance(v,list):
                if v and all(isinstance(x,str) for x in v):yield ' | '.join(v)
                else:
                    for x in v:yield from walk(x,key)
            elif isinstance(v,str):yield v
        texts=list(walk(json.loads(held.group(1))))
    else:
        page=re.sub(r'<(style|script|head)\b.*?</\1>','',page,flags=re.S)
        texts=html.unescape(re.sub(r'<[^>]+>','\n',page)).split('\n')
    return [s.strip() for t in texts for s in re.split(r'(?<=[.!?])\s+|\n',t) if s.strip()]

def score(page,layout):
    """{held, missing, wrong: [(what, the sentence)]} of a page."""
    found=sentences(page);text='\n'.join(found);must=[(what,rx) for what,(rx,layouts) in MUST.items() if layout in layouts]
    missing=[what for what,rx in must if not re.search(rx,text,re.I)]
    return {'held':f'{len(must)-len(missing)}/{len(must)}','missing':missing,'wrong':[[what,s] for what,bad in NEVER.items() for s in found if bad(s)]}

def store(base):
    from core.init_domain import init_domain
    from core.migration import migrate_schema
    from core.notes import capture
    root=base/'store';(base/'project').mkdir();init_domain(DOMAIN,[str(base/'project')],root);migrate_schema(root)
    tags=json.loads((root/'tag_taxonomy.json').read_text(encoding='utf-8'))['tags']
    (root/'tag_taxonomy.json').write_text(json.dumps({'tags':sorted({*tags,'subject/project','concern/knowledge'})}),encoding='utf-8')
    for kind,title,body in NOTES:capture(title,body,['subject/project','concern/knowledge'],DOMAIN,root,type=kind,**({'files':[str(base/'project')]} if kind=='brief' else {}))
    return root

def main():
    p=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('check',nargs='*',help='check FILE.html: score this page only');p.add_argument('--layout',action='append',choices=tuple(REQUESTS));p.add_argument('--runs',type=int,default=1)
    p.add_argument('--budget',default='5.00');p.add_argument('--repo',type=Path,default=Path(__file__).resolve().parents[1]);p.add_argument('--out',type=Path)
    args=p.parse_args();layouts=args.layout or ['status','report']
    if args.check:
        if args.check[0]!='check' or len(args.check)!=2:p.error('check FILE.html')
        print(json.dumps(score(Path(args.check[1]).read_text(encoding='utf-8'),layouts[0]),indent=1,ensure_ascii=False));return 0
    sys.path.insert(0,str(args.repo.resolve()))
    from core import compose
    from concurrent.futures import ThreadPoolExecutor
    keep=args.out or Path(tempfile.mkdtemp(prefix='alm-eval-compose-'));keep.mkdir(parents=True,exist_ok=True);rows=[]
    with tempfile.TemporaryDirectory(prefix='alm-eval-compose-') as tmp:
        root=store(Path(tmp).resolve())
        def one(job):
            layout,n=job
            r=compose.compose(root,DOMAIN,REQUESTS[layout],layout=layout,cwd=keep,out=None,budget=args.budget)
            row={'layout':layout,'run':n,'cost_usd':r['cost_usd'],'calls':r['calls'],'stopped':r['stopped'],'path':r.get('path'),'warnings':r.get('warnings',[]),'error':r.get('error')}
            return {**row,**(score(Path(r['path']).read_text(encoding='utf-8'),layout) if r.get('path') else {})}
        with ThreadPoolExecutor(2) as pool:rows=list(pool.map(one,[(layout,n) for layout in layouts for n in range(1,args.runs+1)]))
    print(json.dumps({'repo':str(args.repo),'cost_usd':round(sum(r['cost_usd'] for r in rows),2),'rows':rows},indent=1,ensure_ascii=False));return 0

if __name__=='__main__':raise SystemExit(main())
