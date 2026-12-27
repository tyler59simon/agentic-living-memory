"""Plain text for a person at a terminal. Agents, apps and pipes get the JSON result instead (cli._emit)."""
from __future__ import annotations
import json,os,re,textwrap
WIDTH=88
LISTS=('results','notes','items','sources','pages')
TRAILER=('hint','warnings','quality_warnings','rule_warning','pin_warning')

def _s(v):return v if isinstance(v,str) else json.dumps(v,ensure_ascii=False)
# Characters that can move the cursor, recolor or reorder a terminal: C0 controls but tab and line feed, a CR not before LF,
# DEL, C1 controls and bidirectional overrides. _kv shows them escaped (a page edit's diff and body are agent text).
TERMINAL_UNSAFE=re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f‪-‮⁦-⁩]|\r(?!\n)')
def _esc(text):return TERMINAL_UNSAFE.sub(lambda m:m[0].encode('unicode_escape').decode('ascii'),text)
def _wrap(text,indent='   '):return textwrap.wrap(' '.join(str(text).split()),WIDTH,initial_indent=indent,subsequent_indent=indent)
def _ts(value):
    text=str(value or '')
    return text[:16].replace('T',' ') if 'T' in text else text[:10]
def _rev(row):
    rev=str(row.get('revision') or '')
    return f'rev {rev[:12]}' if rev else ''
def _ref(row):
    ref=row.get('short_ref') or row.get('ref') or (f"{row.get('domain') or ''}:{row['id']}" if row.get('id') else '')
    domain,_,note=ref.rpartition(':')
    return f'{domain}:{note[:8]}' if domain else note[:8]

def _row(row,n):
    head=f'{n}. ' if n else '- '
    name=row.get('title') or row.get('path') or row.get('file') or row.get('source') or _ref(row)
    if row.get('label')=='document':name=f"{name}  ({row.get('domain')}/{row.get('folder')}/{row.get('path')}:{row.get('line_start')})"
    meta=', '.join(str(row[k])[:10] if k in ('updated','date') else str(row[k]) for k in ('type','updated','date','status') if row.get(k))
    rev=_rev(row)
    tail='  '.join(p for p in (f'[{meta}]' if meta else '',_ref(row) if row.get('title') and _ref(row) else '',rev) if p)
    lines=[head+str(name or json.dumps(row,ensure_ascii=False))+(f'  {tail}' if tail else '')]
    if row.get('item'):lines+=_wrap(f"#{row['index']} {row['item']}" if 'index' in row else row['item'])   # open: the action item itself
    for key in ('summary','snippet','excerpt','text','reason','action'):
        if row.get(key):lines+=_wrap(row[key])
    if isinstance(row.get('files'),list) and row['files']:lines+=_wrap('files: '+', '.join(map(str,row['files'])))
    if isinstance(row.get('actions'),dict):lines.append(f"   actions: {row['actions'].get('open',0)} open, {row['actions'].get('done',0)} done")
    return lines

def _kv(value,depth=0):
    pad='  '*depth
    out=[]
    if isinstance(value,dict):
        for k,v in value.items():
            if k=='ok' and v is True and not depth:continue
            if isinstance(v,(dict,list)) and v:
                out.append(f'{pad}{k}:')
                out+=_kv(v,depth+1)
            else:out.append(f'{pad}{k}: {_esc(_s(v))}')
    elif isinstance(value,list):
        for v in value:
            if isinstance(v,(dict,list)):
                out.append(pad+'-')
                out+=_kv(v,depth+1)
            else:out.append(f'{pad}- {_esc(_s(v))}')
    else:out.append(pad+_esc(_s(value)))
    return out

def _direct(r):
    rest={k:v for k,v in r.items() if k not in ('ok','operation_id','state','kind','undo','idempotent')+TRAILER}
    return [f"Done ({r.get('kind') or 'change'}), operation {r['operation_id']}"]+_kv(rest,1)

NOTE_HEAD=('ok','title','type','status','updated','tags','id','domain','body','truncated','stale','currency','revision','branch','branch_state','branch_label','folder')
def _read(r):
    parts=[str(r[k]) for k in ('type','status') if r.get(k)]
    if r.get('updated'):parts.append(f"updated {_ts(r['updated'])}")
    if _ref(r):parts.append(_ref(r))
    if _rev(r):parts.append(_rev(r))
    lines=[str(r['title']),'  '+'  '.join(parts)]
    if r.get('tags'):lines.append('  tags: '+', '.join(r['tags']))
    if r.get('folder'):lines.append('  folder: '+r['folder'])
    if r.get('branch_label'):lines.append('  '+str(r['branch_label']))
    elif isinstance(r.get('branch'),dict) and r['branch'].get('name'):lines.append(f"  branch: {r['branch']['name']}")
    if r.get('stale'):lines.append('  '+str(r['stale']))
    elif isinstance(r.get('currency'),dict) and r['currency'].get('state') not in (None,'current'):lines.append(f"  source: {r['currency']['state']}")
    if 'body' not in r:return lines+_kv({k:v for k,v in r.items() if k not in NOTE_HEAD+TRAILER},1)   # read --metadata-only
    return lines+['',str(r['body']).rstrip()]+(['','(truncated)'] if r.get('truncated') else [])

def _receipt(r):
    lines=[f"{r['status']}: {_ref(r)}"]+([f"  folder: {r['folder']}"] if r.get('folder') else [])
    for key in ('similar','related','superseded'):
        for item in r.get(key) or []:lines.append(f'  {key}: '+(f"{item.get('ref','')}  {item.get('title','')}".strip() if isinstance(item,dict) else str(item)))
    return lines

def _replacement(r):
    """`replace` without --apply: every match with its line, then the revision that --apply needs (in `next`)."""
    lines=[f"{r['matches']} match(es) in {len(r['notes'])} note(s) of {r['domain']}"]
    for n in r['notes']:lines+=['',f"{n['title']}  {n['ref']}"]+[f"  line {m['line']}: {m['text']}" for m in n['matches']]
    if r.get('titles'):lines+=['','Titles that hold the text:']+[f"  {t['title']}  {t['ref']}" for t in r['titles']]
    if r.get('links_kept'):lines+=['',f"{r['links_kept']} match(es) inside [[links]] stay as they are."]
    if r.get('withheld'):lines+=['',f"{r['withheld']} withheld note(s) were not searched."]
    return lines+['',r['next']]   # not wrapped: it holds the flags to copy

def _folders(r):
    """`folders`: one line per note folder, indented by level."""
    lines=[]
    for f in r['folders']:
        path=f['folder'] or ''
        lines.append('  '*(path.count('/')+1 if path else 0)+(path.rpartition('/')[2]+'/' if path else f['domain'])+f"  {f['notes']} note(s)"+(f", {f['archived']} archived" if f['archived'] else ''))
    return lines or ['No notes.']

def _sorted(r):
    """`folder sort` without --apply: the notes each folder would get, then the revision that --apply needs (in `next`)."""
    lines=[f"{r['moves']} note(s) of {r['domain']} to move"]
    for f in r['sorted']:lines+=['',f"{f['folder'] or 'the top level'}  {len(f['notes'])} note(s)"]+[f"  {n['title']}  {n['ref']}"+(f"  (from {n['from']})" if n['from'] else '') for n in f['notes']]
    return lines+['',r['next']]

def _unsorted(r):
    """`folders --unsorted`: the notes in no topic folder, by project."""
    lines=[f"{len(r['unsorted'])} note(s) of {r['domain']} in no topic folder"]
    for base in dict.fromkeys(n['project'] for n in r['unsorted']):
        lines+=['',base or 'no single project']+[f"  {n['title']}  {n['ref']}" for n in r['unsorted'] if n['project']==base]
    return lines+['',r['next']]

def _rows(r):
    lines=[]
    for key in LISTS:
        rows=[x for x in r[key] if isinstance(x,dict)] if isinstance(r.get(key),list) else []   # open's `notes` is a count
        if rows:
            lines+=([''] if lines else [])+({'sources':['Sources:'],'pages':['Document folder pages:']}.get(key,[]))
            for n,row in enumerate(rows,1):lines+=_row(row,n if key=='results' or 'rank' in row else 0)
            total=r.get('total') if key=='notes' else r.get('count') if key=='items' else None
            if isinstance(total,int) and total>len(rows):lines+=['',f'Showing {len(rows)} of {total}; pass --limit N for more.']
    for each in r.get('questions') or []:   # a query of several questions: each one's own answers
        if isinstance(each,dict):lines+=['',f"Question: {each.get('question') or each.get('query') or ''}"]+_rows({k:v for k,v in each.items() if k!='questions'})
    return lines or ['No matches.']

def _types(r):
    """`types`: one line per type (name, built-in or custom, retired), then its description and what it writes."""
    lines=[]
    for t in r['types']:
        kind='built-in' if t.get('builtin') else 'custom'+(', retired' if t.get('status')=='retired' else '')
        lines.append(f"{t.get('name')} ({kind})")
        lines+=_wrap(t.get('description',''))
        shape=[('sections: '+', '.join(t['sections'])) if t.get('sections') else ('covers: '+', '.join(t['covers'])) if t.get('covers') else '',
               'action items' if t.get('actions') else '',f"review every {t['review_days']} days" if t.get('review_days') else '',
               t.get('concern') or '']
        if any(shape):lines+=_wrap('; '.join(x for x in shape if x))
    return lines

def _upgrade(r):
    """`upgrade`: what moved, then the wiring commands to run (paste-ready) or that wiring is current."""
    moved=f"{r['from']} to {r['to']}"+(f" ({r['commits']} commits)" if r.get('commits') else '')
    where=r.get('channel') or r.get('branch')
    current=(f"Already current: the installed commit {r['from']} is newer than {where} ({r['to']}) of {r['source']}; upgrade never installs an older commit."
             if r.get('ahead') else f"Already current: {where} of {r['source']} is at the installed commit {r['to']}.")
    head={'current':current,'upgraded':f"Upgraded from {r['source']} ({where}), {moved}: installed {r.get('files')} files."}[r['status']]
    lines=_wrap(head,indent='')  # PowerShell runs a quoted program only after &
    lead='& ' if os.name=='nt' else ''
    if r.get('next_steps'):lines+=['','Rewire these harnesses:']+['  '+lead+step for step in r['next_steps']]
    elif r.get('wiring_current'):lines+=['',f"Harness wiring is current ({', '.join(r['wiring_current'])}); nothing to rerun."]
    if r.get('notice'):lines+=['']+_wrap(r['notice'],indent='')
    pdf=r.get('pdf_text') or {}
    if pdf.get('enabled'):lines+=['','PDF text is on'+(f" (pypdf {pdf['version']})." if pdf.get('version') else '.')]
    elif pdf.get('reason') and pdf['reason'] not in (r.get('warnings') or []):lines+=['']+_wrap(pdf['reason'],indent='')   # a pip failure is a warning, shown below
    if r.get('restart'):lines+=['',r['restart']]
    return lines

def _source_sync(r):
    """`source-sync`: totals, each source's counts and encrypted PDFs, and whether PDF text was on (and how to turn it on)."""
    lines=[f"Source sync of {r.get('domain')}: {r.get('files')} files, {r.get('chunks')} chunks indexed"+(' (rebuilt)' if r.get('rebuilt') else '')+'.']
    for s in r.get('sources') or []:
        if not isinstance(s,dict):continue
        counts=', '.join(f'{s[k]} {k}' for k in ('added','changed','removed','unchanged','skipped') if s.get(k))
        lines.append(f"- {s.get('name')}: {s.get('files')} files, {s.get('chunks')} chunks"+(f' ({counts})' if counts else '')+('; its folder is missing, so what was indexed is kept' if s.get('missing') else ''))
        locked=s.get('encrypted') or []
        if locked:lines+=_wrap(f"{len(locked)} encrypted PDF(s) skipped: "+', '.join(locked[:10])+(f' and {len(locked)-10} more' if len(locked)>10 else ''))
    pdf=r.get('pdf_text') or {}
    lines+=['PDF text: on.'] if pdf.get('enabled') else _wrap(pdf.get('reason') or 'PDF text: off.',indent='')
    return lines

def _review(r):
    counts=', '.join(f'{c} {k}' for k,c in (r.get('counts') or {}).items() if c)
    lines=[f"Review: {r.get('due',0)} note(s) due"+(f' ({counts})' if counts else '')]
    if not r.get('notes'):return lines+['Nothing due for review.']
    for row in r['notes']:
        badges=' '.join(f'[{k}]' for k in row.get('kinds') or [])
        head='  '.join(p for p in (badges,_ref(row),_rev(row),row.get('title')) if p)
        lines.append('- '+head)
        if row.get('reason'):lines+=_wrap(row['reason'])
        if row.get('action'):lines.append(f"   next: {row['action']}")
    return lines

def _doctor(r):
    status='OK' if r.get('ok') else 'ISSUES FOUND'
    lines=[f"Living Memory doctor: {status}"]
    if r.get('warnings'):
        lines.append('Warnings:')
        for w in r['warnings']:lines+=_wrap('- '+str(w),indent='  ')
    lines.append(f"Store: {r.get('root')}  (domain: {r.get('domain') or 'unbound'}, index: {r.get('index')})")
    sem=r.get('semantic') or {}
    lines.append(f"Python: {r.get('python')}  FTS5: {'yes' if r.get('fts5') else 'no'}  Semantic: {sem.get('backend','lexical')}"+(f" ({sem['model']})" if sem.get('model') else ''))
    pdf=r.get('pdf_text') or {}
    if pdf:lines+=['PDF text: on'+(f" (pypdf {pdf['version']})" if pdf.get('version') else '')] if pdf.get('enabled') else _wrap(pdf.get('reason') or 'PDF text: off',indent='')
    folders=r.get('document_folders') or {}
    if folders.get('note'):lines+=_wrap('Document folders: '+folders['note'],indent='')
    if isinstance(r.get('notes'),dict) and r['notes']:
        lines.append('Notes: '+', '.join(f'{d}={c}' for d,c in sorted(r['notes'].items())))
    wiring=(r.get('hooks') or {}).get('wiring') or {}
    if isinstance(wiring,dict) and wiring:
        wired=[f"{h} ({'hookless, ' if v.get('mode')=='hookless' else ''}{'ok' if not v.get('problems') else 'needs attention'})" for h,v in sorted(wiring.items()) if isinstance(v,dict)]
        if wired:lines.append('Hooks: '+', '.join(wired))
    return lines

def _domains(r):
    rows=r.get('domains') or []
    if not rows:return ['No domains bound yet.']
    lines=['Domains:']
    for d in rows:
        state='bound' if d.get('bound') else 'folder only'
        lines.append(f"- {d['name']}  ({state}, {d.get('active',0)} active, {d.get('archived',0)} archived)")
        for p in d.get('prefixes') or []:lines.append(f'   {p}')
        if d.get('include'):lines.append(f"   includes {', '.join(d['include'])}")
    return lines

def _named_list(r,key):
    rows=r.get(key) or []
    if not rows:return [f'No {key}.']
    lines=[f'{key.capitalize()}:']
    for item in rows:
        meta=', '.join(str(item[k]) for k in ('status','domain','kind') if item.get(k))
        label=item.get('slug') or item.get('id') or item.get('title') or ''
        title=item.get('name') or item.get('title') or item.get('path') or ''
        head=f"{label}  {title}" if title and title!=label else str(label or title)
        lines.append(f"- {head}"+(f'  [{meta}]' if meta else ''))
        if item.get('repos'):lines.append('   repos: '+', '.join(map(str,item['repos'])))
    return lines

def _logs(r):
    entries=r.get('entries') or []
    lines=[f"Logs (level={r.get('level_setting')}, matched={r.get('matched',len(entries))}):"]
    if not entries:return lines+['No log entries.']
    for e in entries:
        ts=_ts(e.get('ts') or e.get('at') or e.get('t'))
        lines.append(f"- {(ts+' ') if ts else ''}[{e.get('level','')}] {e.get('kind','')}/{e.get('event','')}"+(f" ({e['ms']}ms)" if e.get('ms') is not None else ''))
    return lines

def _maintenance_status(r):
    state='enabled' if r.get('enabled') else 'disabled'
    limits=r.get('limits') or {}
    acc=r.get('accounting') or {}
    lines=[f"Maintenance: {state}"+(f"  (domains: {', '.join(r.get('domains') or [])})" if r.get('domains') else '')]
    if limits.get('model'):lines.append(f"  model: {limits['model']}  daily budget: ${limits.get('daily_budget_usd','?')}  max notes/day: {limits.get('max_notes_per_day','?')}")
    if acc:lines.append(f"  today ({acc.get('day','?')}): reviewed={acc.get('reviewed',0)}  charged=${acc.get('charged_usd','0.00')}")
    if r.get('last_run'):lines.append(f"  last run: {_ts(r['last_run'])}")
    if r.get('skip_reason'):lines.append(f"  status: {r['skip_reason']}")
    return lines

def render(result):
    """One result as text: by shape (note, receipt, rows), else indented key: value."""
    if isinstance(result,list):
        if result and all(isinstance(x,dict) and 'exit_code' in x for x in result):
            lines=[]
            for x in result:lines+=[f"exit code {x['exit_code']}"]+(render(x['result']).splitlines() if x.get('result') is not None else [])+([x['error']] if x.get('error') else [])
            return '\n'.join(lines)
        if result and all(isinstance(x,dict) and 'event' in x and 'time' in x for x in result):
            return '\n'.join(f"- {_ts(x['time'])} {x['event']}  {_ref(x)}  {x.get('title') or ''}".rstrip()+(f" ({x['actor']})" if x.get('actor') else '') for x in result)
        return '\n'.join(' '.join(f'{k}={_s(v)}' for k,v in x.items() if not isinstance(v,(dict,list))) if isinstance(x,dict) else _s(x) for x in result) or 'Nothing.'
    if not isinstance(result,dict):return _s(result)
    if isinstance(result.get('markdown'),str):lines=[result['markdown'].rstrip()]   # recap, history --markdown: already written for a person
    elif result.get('status') in ('current','upgraded') and 'branch' in result and 'source' in result:lines=_upgrade(result)
    elif 'fts5' in result and 'hooks' in result and 'warnings' in result:lines=_doctor(result)
    elif 'pdf_text' in result and 'rebuilt' in result and isinstance(result.get('sources'),list):lines=_source_sync(result)
    elif 'due' in result and 'counts' in result and isinstance(result.get('notes'),list):lines=_review(result)
    elif 'enabled' in result and 'domains' in result and 'limits' in result and 'accounting' in result:lines=_maintenance_status(result)
    elif isinstance(result.get('domains'),list) and 'aliases' in result:lines=_domains(result)
    elif isinstance(result.get('entries'),list) and 'level_setting' in result:lines=_logs(result)
    elif result.get('applied') is False and isinstance(result.get('notes'),list):lines=_replacement(result)
    elif isinstance(result.get('sorted'),list):lines=_sorted(result)
    elif isinstance(result.get('unsorted'),list):lines=_unsorted(result)
    elif isinstance(result.get('folders'),list) and all('archived' in f for f in result['folders']):lines=_folders(result)
    elif isinstance(result.get('projects'),list):lines=_named_list(result,'projects')
    elif isinstance(result.get('systems'),list):lines=_named_list(result,'systems')
    elif isinstance(result.get('proposals'),list):lines=_named_list(result,'proposals')
    elif result.get('operation_id') and result.get('undo') and isinstance(result.get('summary'),dict):lines=_direct(result)   # a direct write (governance.commit)
    elif 'title' in result and ('body' in result or 'type' in result):lines=_read(result)
    elif result.get('memory') in {'on','off'} and 'session' in result:   # alm off / on / status
        lines=[f"Living Memory is {result['memory']} for this session ({result['session']})"+(': started with LIVING_MEMORY_OFF=1.' if result.get('reason')=='env' else '.')]
        if result.get('known') is False:lines.append('No hook has seen this session yet.')
    elif result.get('status')=='proposed' and result.get('id'):   # propose: the bare ID is what proposals accept takes
        lines=[f"proposed: {result['id']}  {result.get('title','')}".rstrip()]+_wrap(result.get('next',''),indent='  ')
    elif result.get('status') and result.get('id'):lines=_receipt(result)
    elif isinstance(result.get('types'),list) and all(isinstance(t,dict) and 'name' in t for t in result['types']):lines=_types(result)
    elif any(isinstance(result.get(k),list) for k in LISTS):lines=_rows(result)
    else:lines=_kv({k:v for k,v in result.items() if k not in TRAILER})
    if result.get('operation_id') and result.get('undo') and not lines[0].startswith('Done ('):lines+=['',f"Operation {result['operation_id']}. Undo it with: alm {result['undo']}"]
    elif result.get('operation_id') and result.get('undo'):lines+=['',f"Undo it with: alm {result['undo']}"]
    if result.get('pages_stale'):lines+=['','Document folder pages: the index was not fully brought up to date in time; run the command again for complete results.']
    for key in TRAILER:
        if key=='warnings' and 'fts5' in result:continue   # _doctor already rendered warnings at the top
        for item in result.get(key) if isinstance(result.get(key),list) else [result[key]] if result.get(key) else []:lines+=_wrap(f'{key}: {item}',indent='')
    return '\n'.join(lines)
