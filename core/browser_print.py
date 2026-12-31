"""Print an HTML page to PDF with an installed Chromium browser (Edge, Chrome or Chromium) in headless mode.

find_browser() locates the browser: LIVING_MEMORY_BROWSER first, then the usual install places of the operating system. print_pdf()
writes the page to a private temp folder, runs the browser there with its own profile and no network name resolution, checks the
output is a PDF and moves it to the requested path atomically. A page with diagrams goes through the browser twice: --dump-dom lets
its script draw them, and the drawn page, with its scripts removed, is what gets printed. The browser runs under the same kill guarantees as the maintenance
reviewer (a Windows job object or a process group, and a timeout); its output is kept but never ends the run early.
"""
from __future__ import annotations
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from . import maintenance_agent as agent
from .repository import redact

BASE_TIMEOUT = 60
BUDGET_BASE_MS, BUDGET_PER_DIAGRAM_MS, BUDGET_MAX_MS = 15000, 1000, 60000
OUTPUT_KEEP = 16 * 1024   # bytes of stdout and stderr kept (the last ones); a noisy browser is not killed for it
EXCERPT = 500
MAC_ROOTS = ('/Applications',)
MAC_APPS = (('edge', 'Microsoft Edge.app/Contents/MacOS/Microsoft Edge'), ('chrome', 'Google Chrome.app/Contents/MacOS/Google Chrome'),
            ('chromium', 'Chromium.app/Contents/MacOS/Chromium'))
LINUX_NAMES = (('edge', 'microsoft-edge'), ('edge', 'microsoft-edge-stable'), ('chrome', 'google-chrome'), ('chrome', 'google-chrome-stable'),
               ('chromium', 'chromium'), ('chromium', 'chromium-browser'))
WIN_ROOTS = ('ProgramFiles(x86)', 'ProgramFiles', 'LOCALAPPDATA')
WIN_EDGE, WIN_CHROME = 'Microsoft/Edge/Application/msedge.exe', 'Google/Chrome/Application/chrome.exe'
APP_PATHS = r'SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths'
PAGE_RE = re.compile(rb'/Type\s*/Page(?![A-Za-z])')
DOM_KEEP = 64 * 1024 * 1024   # stdout kept from --dump-dom: the drawn page inlines Mermaid, a few MB
READY_RE = re.compile(r'<html\b[^>]*\bdata-alm-ready="1"', re.I)
SCRIPT_RE = re.compile(r'<script\b[^>]*>.*?</script\s*>', re.I | re.S)
CSP_SCRIPTS = "script-src 'unsafe-inline'"
SLOT_RE = re.compile(r'<span class="pg"></span>')   # an empty contents page-number slot of the PDF page
CONTENTS_LINK_RE = re.compile(r'<a\b[^>]*?\shref="#([A-Za-z0-9_-]+)"[^>]*>(?:(?!</a>).)*?<span class="pg"></span>', re.S)
_XREF_ROW = re.compile(rb'(\d{10}) (\d{5}) ([nf])\s*')
POLICY_RE = re.compile(r'HeadlessModeEnabled|headless mode is disabled|headless.{0,40}polic', re.I)


class PrintError(Exception):
    def __init__(self, reason_code, detail=''):
        super().__init__(f'{reason_code}: {detail}' if detail else reason_code)
        self.reason_code, self.detail = reason_code, detail


def _system():
    return 'windows' if sys.platform == 'win32' else 'mac' if sys.platform == 'darwin' else 'linux'


def _name(path):
    """edge, chrome or chromium from an executable's file name; custom otherwise."""
    base = os.path.basename(str(path)).lower()
    return 'edge' if 'edge' in base else 'chromium' if 'chromium' in base else 'chrome' if 'chrome' in base else 'custom'


def _join(root, rel):
    return os.path.join(root, *rel.split('/'))


def _registry(exe):
    """The App Paths entries for exe (HKLM, then HKCU) that name an existing file."""
    try:
        import winreg
    except ImportError:
        return []
    found = []
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(hive, APP_PATHS + '\\' + exe) as key:
                value = winreg.QueryValueEx(key, '')[0]
        except OSError:
            continue
        value = os.path.expandvars(str(value).strip().strip('"'))
        if value and os.path.isabs(value) and os.path.isfile(value):
            found.append(value)
    return found


def _candidates(system, env):
    """(name, path, source) in the order they are tried; paths may not exist."""
    if system == 'windows':
        roots = [env.get(k, '').strip() for k in WIN_ROOTS]
        roots = [r for r in roots if r and os.path.isabs(r)]
        yield from (('edge', _join(r, WIN_EDGE), 'default') for r in roots)
        for name, exe in (('edge', 'msedge.exe'), ('chrome', 'chrome.exe')):
            yield from ((name, p, 'registry') for p in _registry(exe))
        yield from (('chrome', _join(r, WIN_CHROME), 'default') for r in roots)
    elif system == 'mac':
        home = env.get('HOME', '').strip()
        roots = [*MAC_ROOTS, *([os.path.join(home, 'Applications')] if home and os.path.isabs(home) else [])]
        for name, app in MAC_APPS:
            yield from ((name, _join(r, app), 'default') for r in roots)
    else:
        for name, cmd in LINUX_NAMES:
            found = shutil.which(cmd, path=env.get('PATH'))
            if found:
                yield name, found, 'path'


def find_browser(env=None):
    """{ok, path, name, source} for the browser to print with, or {ok: False, reason_code, detail}. LIVING_MEMORY_BROWSER (the absolute
    path of the browser executable) wins; a .cmd or .bat shim is refused because cmd.exe would reinterpret the argument text."""
    env = os.environ if env is None else env
    chosen = env.get('LIVING_MEMORY_BROWSER', '').strip()
    if chosen:
        if not os.path.isabs(chosen) or not os.path.isfile(chosen):
            return {'ok': False, 'reason_code': 'browser_unavailable', 'detail': 'LIVING_MEMORY_BROWSER is not the absolute path of an existing file'}
        if chosen.lower().endswith(('.cmd', '.bat')):
            return {'ok': False, 'reason_code': 'browser_unsupported', 'detail': 'LIVING_MEMORY_BROWSER is a script shim; a browser executable is required'}
        return {'ok': True, 'path': chosen, 'name': _name(chosen), 'source': 'env'}
    # Every source gets the same checks: an absolute path (a relative PATH entry would run whatever the working folder holds) and no
    # script shim (an App Paths entry may name one).
    shim = None
    for name, path, source in _candidates(_system(), env):
        if not os.path.isabs(path) or not os.path.isfile(path):
            continue
        if path.lower().endswith(('.cmd', '.bat')):
            shim = shim or path
            continue
        return {'ok': True, 'path': path, 'name': name, 'source': source}
    if shim:
        return {'ok': False, 'reason_code': 'browser_unsupported', 'detail': f'{shim} is a script shim; set LIVING_MEMORY_BROWSER to a browser executable'}
    return {'ok': False, 'reason_code': 'browser_unavailable',
            'detail': 'no Microsoft Edge, Google Chrome or Chromium found; set LIVING_MEMORY_BROWSER to the absolute path of one'}


def budget_ms(diagrams):
    return min(BUDGET_MAX_MS, BUDGET_BASE_MS + BUDGET_PER_DIAGRAM_MS * diagrams) if diagrams > 0 else 0


def _common(prefix, folder):
    return [*prefix, '--headless', '--no-first-run', '--no-default-browser-check', '--disable-extensions', '--disable-background-networking',
            '--disable-sync', '--disable-component-update', '--host-resolver-rules=MAP * ~NOTFOUND', f'--user-data-dir={Path(folder) / "profile"}']


def build_argv(prefix, folder, page):
    """The print pass: the page as it is, to out.pdf in folder, with h1 to h6 as bookmarks."""
    return [*_common(prefix, folder), '--no-pdf-header-footer', '--generate-pdf-document-outline', f'--print-to-pdf={Path(folder) / "out.pdf"}',
            Path(page).resolve().as_uri()]


def dump_argv(prefix, folder, page, budget):
    """The drawing pass: the page's DOM on stdout once its scripts have run for `budget` ms of virtual time."""
    return [*_common(prefix, folder), '--dump-dom', f'--virtual-time-budget={budget}', Path(page).resolve().as_uri()]


def _resolve(browser):
    """(argv prefix, {name, path}) for print_pdf's browser argument: None (find_browser), a path, or an argv list (tests)."""
    if browser is None:
        found = find_browser()
        if not found['ok']:
            raise PrintError(found['reason_code'], found.get('detail', ''))
        return [found['path']], {'name': found['name'], 'path': found['path']}
    if isinstance(browser, (list, tuple)):
        if not browser:
            raise PrintError('browser_unavailable', 'empty browser command')
        return [str(a) for a in browser], {'name': 'custom', 'path': str(browser[0])}
    path = str(browser)
    if not os.path.isfile(path):
        raise PrintError('browser_unavailable', f'browser not found: {path}')
    if path.lower().endswith(('.cmd', '.bat')):
        raise PrintError('browser_unsupported', 'the browser is a script shim; a browser executable is required')
    return [path], {'name': _name(path), 'path': path}


def _run(argv, cwd, timeout, keep=OUTPUT_KEEP):
    """(returncode, stdout bytes, stderr bytes, timed_out). The child and everything it starts are killed on timeout, as in
    maintenance_agent._spawn; unlike there, stdout past `keep` bytes (stderr past OUTPUT_KEEP) drops its oldest bytes instead of
    killing the browser."""
    kwargs = {'creationflags': getattr(subprocess, 'CREATE_NO_WINDOW', 0)} if os.name == 'nt' else {'start_new_session': True}
    process = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=cwd, **kwargs)
    job, threads, timed_out = None, [], False
    buffers = {'out': bytearray(), 'err': bytearray()}
    limit = {'out': keep, 'err': OUTPUT_KEEP}

    def drain(stream, key):
        try:
            while True:
                block = stream.read1(8192) if hasattr(stream, 'read1') else stream.read(8192)
                if not block:
                    return
                buffers[key] += block
                if len(buffers[key]) > 2 * limit[key]:
                    del buffers[key][:-limit[key]]
        except (OSError, ValueError):
            return
    # Cleanup runs whatever happens after the start (a failed job assignment, an interrupt), and every step of it is bounded.
    try:
        job = agent._Job(process) if os.name == 'nt' else None
        threads = [(threading.Thread(target=drain, args=(process.stdout, 'out'), daemon=True), process.stdout),
                   (threading.Thread(target=drain, args=(process.stderr, 'err'), daemon=True), process.stderr)]
        for t, _ in threads:
            t.start()
        try:
            process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
    finally:
        _stop(process, job)   # also after a normal exit: helpers the browser left behind would keep the profile folder open
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            pass
        for t, stream in threads:
            t.join(timeout=5)
            if not t.is_alive():   # closing a pipe that a reader thread still blocks on can block too; a daemon thread ends with the process
                try:
                    stream.close()
                except OSError:
                    pass
        if job is not None:
            job.close()
    return process.returncode, bytes(buffers['out'][-keep:]), bytes(buffers['err'][-OUTPUT_KEEP:]), timed_out


def _stop(process, job):
    """Kill the browser and everything it started: the job object, else the process tree (taskkill, bounded) or the process group."""
    try:
        if job is not None and job.handle:
            job.kill()
        elif os.name == 'nt':
            subprocess.run(['taskkill', '/T', '/F', '/PID', str(process.pid)], stdin=subprocess.DEVNULL, capture_output=True, timeout=10,
                           creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        else:
            os.killpg(process.pid, 9)
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        process.kill()
    except OSError:
        pass


def _excerpt(raw):
    text = raw.decode('utf-8', 'replace')
    text = ' '.join(''.join(c if ord(c) >= 32 else ' ' for c in text).split())
    return redact(text)[0][-EXCERPT:]


def _remove(folder):
    """Remove the temp folder; the browser can hold profile files for a moment after it exits on Windows."""
    for wait in (0, 0.2, 0.5, 1.0, 2.0):
        time.sleep(wait)
        shutil.rmtree(folder, ignore_errors=True)
        if not os.path.exists(folder):
            return


def page_count(data):
    return len(PAGE_RE.findall(data))


def dump_dom(prefix, folder, page, diagrams, timeout=None):
    """The page's DOM once its script has drawn every diagram (data-alm-ready="1" on <html>). A page not ready within the budget
    is tried once more with twice the budget; then PrintError diagrams_unsettled."""
    budget = budget_ms(diagrams) or BUDGET_BASE_MS   # a page without diagrams still runs its script (the contents)
    for _ in range(2):
        wait = BASE_TIMEOUT + budget / 1000 if timeout is None else timeout
        try:
            code, stdout, stderr, timed_out = _run(dump_argv(prefix, folder, page, budget), folder, wait, keep=DOM_KEEP)
        except OSError as exc:
            raise PrintError('browser_unavailable', _excerpt(str(exc).encode())) from None
        if timed_out:
            raise PrintError('browser_timeout', f'the browser did not finish within {wait:g} s')
        if POLICY_RE.search(stderr.decode('utf-8', 'replace')):
            raise PrintError('browser_failed', 'the HeadlessModeEnabled policy blocks headless mode in this browser: ' + _excerpt(stderr))
        if code != 0:   # the browser failed: retrying with more page time would not help
            said = _excerpt(stderr) or _excerpt(stdout)
            raise PrintError('browser_failed', f'exit code {code}' + (': ' + said if said else ''))
        dom = stdout.decode('utf-8', 'replace')
        if READY_RE.search(dom[:4096]):
            return dom
        budget *= 2
    raise PrintError('diagrams_unsettled', f'the diagrams were not drawn within {budget // 2000} s of page time')


def static_page(dom):
    """The drawn page with its scripts removed and refused by its policy, so the print pass runs nothing and shows what pass
    one drew."""
    text = SCRIPT_RE.sub('', dom).replace(CSP_SCRIPTS, "script-src 'none'", 1).lstrip()
    return text if text[:9].lower() == '<!doctype' else '<!doctype html>\n' + text


def diagram_report(dom):
    """How the diagrams of a drawn page came out: drawn, failed, turned top to bottom, and moved to a landscape page."""
    return {'drawn': dom.count('class="diagram-view"'), 'failed': dom.count('class="diagram-error"'),
            'turned': dom.count('data-fit="turned"'), 'landscape': dom.count('data-fit="landscape"')}


VIEWPORT_H = 800            # CSS pixels: the screen height a page is laid out for when it is measured or captured
SLIDE = (1280, 720)
SHOT_WIDTH, SHOT_MAX = 1280, 16000   # a taller page comes out blank below the browser's texture limit
_VH = re.compile(r'(?<=[\s:(,])(\d*\.?\d+)[dsl]?vh(?=[\s;,)}"\'!])')   # as a CSS value, so never inside the base64 of a font
MEASURE_JS = r"""
(function(){
var out=document.getElementById('out'),frames=Array.prototype.slice.call(document.querySelectorAll('iframe')),left=frames.length,rows=[];
function scrolls(e){for(;e&&e.nodeType===1;e=e.parentElement){var o=e.ownerDocument.defaultView.getComputedStyle(e);if(o.overflowX!=='visible'&&e!==e.ownerDocument.body&&e!==e.ownerDocument.documentElement)return true}return false}
function read(f,k){
  var d=f.contentDocument,h=d.documentElement,w=h.clientWidth,wide=[],cut=[],small=[],view=f.contentWindow;
  function name(e){return '"'+((e.closest('.slide')||e.closest('figure,.sec')||e).textContent||'').trim().replace(/\s+/g,' ').slice(0,40)+'"'}
  function note(list,e){var n=name(e);if(list.length<3&&list.indexOf(n)<0)list.push(n)}
  Array.prototype.forEach.call(d.body.querySelectorAll('*'),function(e){
    var r=e.getBoundingClientRect();
    if(wide.length<3&&r.width&&r.right>w+1&&!scrolls(e.parentElement))wide.push(e.tagName.toLowerCase()+(e.getAttribute('class')?'.'+e.getAttribute('class').split(/\s+/)[0]:'')+' "'+(e.textContent||'').trim().slice(0,40)+'"')});
  Array.prototype.forEach.call(d.body.querySelectorAll('*'),function(e){
    var s=view.getComputedStyle(e),zoom=e.currentCSSZoom||1;
    if((s.overflowY==='hidden'||e.classList.contains('draw'))&&e.clientHeight>20&&e.scrollHeight>e.clientHeight+4||e.classList.contains('slide')&&w>=900&&e.offsetHeight>view.innerHeight+4)note(cut,e);
    if(e.tagName==='IMG'&&e.naturalWidth&&e.getClientRects().length&&e.closest('.drawing')){if(e.getBoundingClientRect().width/e.naturalWidth*@@DRAWN@@<@@SMALL_DRAWN@@)note(small,e)}
    else if(!e.closest('svg')&&parseFloat(s.fontSize)*zoom<@@SMALL@@&&e.getClientRects().length&&Array.prototype.some.call(e.childNodes,function(n){return n.nodeType===3&&n.data.trim()}))note(small,e)});
  rows[k]={cut:cut,small:small,width:f.width|0,height:Math.max(h.scrollHeight,d.body.scrollHeight),over:Math.max(0,Math.max(h.scrollWidth,d.body.scrollWidth)-w),wide:wide};
}
function done(f,k){f.contentDocument.fonts.ready.then(function(){read(f,k);if(!--left){out.textContent=JSON.stringify(rows);document.documentElement.setAttribute('data-alm-ready','1')}})}
frames.forEach(function(f,k){f.addEventListener('load',function(){done(f,k)});f.srcdoc=document.getElementById('page').value});
})();
"""


SMALL, DRAWN, SMALL_DRAWN = 11, 15, 9


def measure(page_text, widths, browser=None, height=VIEWPORT_H):
    """[{width, height, over, wide, cut, small}] of a page laid out at each width: its full height, by how many pixels it is wider than the
    screen, and up to three elements that stick out; then the parts whose words are cut off, or smaller than SMALL pixels (in a Mermaid
    drawing, whose words are DRAWN pixels at full size, SMALL_DRAWN). The page runs in frames of one sheet, under its own policy."""
    return _framed(page_text, ''.join(f'<iframe width="{w}" height="{height}" style="border:0"></iframe>' for w in widths),
                   MEASURE_JS.replace('@@DRAWN@@', str(DRAWN)).replace('@@SMALL_DRAWN@@', str(SMALL_DRAWN)).replace('@@SMALL@@', str(SMALL)), browser)


FIT_JS = r"""
(function(){
var f=document.querySelector('iframe'),out=document.getElementById('out');
f.addEventListener('load',function(){f.contentDocument.fonts.ready.then(function(){
  var found={};
  Array.prototype.forEach.call(f.contentDocument.querySelectorAll('.slide'),function(s){s.style.height=s.style.minHeight=f.contentWindow.innerHeight+'px'});   // on a screen a slide may grow
  Array.prototype.forEach.call(f.contentDocument.querySelectorAll('.fit'),function(box){
    var room=box.parentElement,style=f.contentWindow.getComputedStyle(room),high=room.clientHeight-parseFloat(style.paddingTop)-parseFloat(style.paddingBottom),wide=room.clientWidth,k;
    for(k=@@MOST@@;k>@@LEAST@@;k-=.05){box.style.setProperty('--k',k);if(box.getBoundingClientRect().height<=high+1&&box.scrollWidth<=box.clientWidth+1&&room.scrollWidth<=wide+1)break}
    found[box.closest('.slide').id]=Math.max(@@LEAST@@,Math.round(k*100)/100)});
  out.textContent=JSON.stringify(found);document.documentElement.setAttribute('data-alm-ready','1')})});
f.srcdoc=document.getElementById('page').value;
})();
"""
FIT_MOST, FIT_LEAST = 1.35, .5


TILES_JS = r'''
(function(){var f=document.querySelector('iframe'),out=document.getElementById('out');
f.addEventListener('load',function(){f.contentDocument.fonts.ready.then(function(){
  var sizes={};
  Array.prototype.forEach.call(f.contentDocument.querySelectorAll('[data-m]'),function(e){
    var t=e.firstElementChild,edge=e.getBoundingClientRect().right+1,wide=0;
    if(t)Array.prototype.forEach.call(t.querySelectorAll('table,h2,h3,h4,td,p,li'),function(x){if(x.clientWidth&&x.scrollWidth>x.clientWidth+1||x.getBoundingClientRect().right>edge)wide=1});
    sizes[e.getAttribute('data-m')]=[t?Math.ceil(e.getBoundingClientRect().height):0,wide]});
  out.textContent=JSON.stringify(sizes);document.documentElement.setAttribute('data-alm-ready','1')})});
f.srcdoc=document.getElementById('page').value})();
'''


def tiles(page_text, width, browser=None):
    """{name: [height, whether something in it is too wide]} of the boxes of a page that have a data-m name, in a frame of this width."""
    return _framed(page_text, f'<iframe width="{width}" height="900" style="border:0"></iframe>', TILES_JS, browser)


def _framed(page_text, frames, script, browser):
    """The JSON that `script` leaves in the sheet around a page. The page is in frames of the sheet, under its own policy."""
    import html
    import json
    prefix, _ = _resolve(browser)
    folder = tempfile.mkdtemp(prefix='alm-measure-')
    try:
        page = Path(folder) / 'sheet.html'
        _write_page(page, f'<!doctype html><html><head><meta charset="utf-8"></head><body><textarea id="page" hidden>\n{html.escape(page_text)}</textarea>'
                          f'<pre id="out"></pre>{frames}<script>{script}</script></body></html>')
        dom = dump_dom(prefix, folder, page, 0)
    finally:
        _remove(folder)
    found = re.search(r'<pre id="out">(.*?)</pre>', dom, re.S)
    try:
        return json.loads(html.unescape(found.group(1)))
    except (AttributeError, ValueError):
        raise PrintError('browser_failed', 'the page could not be measured') from None


def fit(page_text, browser=None):
    """{slide id: zoom} of a deck: the largest size, from FIT_LEAST to FIT_MOST, at which the drawing of each slide stays in its place."""
    return _framed(page_text, f'<iframe width="{SLIDE[0]}" height="{SLIDE[1]}" style="border:0"></iframe>', FIT_JS.replace('@@MOST@@', str(FIT_MOST)).replace('@@LEAST@@', str(FIT_LEAST)), browser)


def fixed_height(page_text):
    """The page with the vh lengths of its CSS as pixels of a VIEWPORT_H screen, so a window as tall as the page does not stretch it."""
    pixels = lambda css: _VH.sub(lambda m: f'{float(m.group(1)) * VIEWPORT_H / 100:g}px', css.group(0))
    return re.sub(r'(?s)<style\b[^>]*>.*?</style>|(?<=\s)style="[^"]*"', pixels, page_text)


def screenshot(page_text, out_path, width=SHOT_WIDTH, browser=None):
    """One PNG of the whole page at `width` CSS pixels, at twice the pixels when it is short enough. Returns {path, width, height}."""
    page_text = fixed_height(page_text)
    height = measure(page_text, [width], browser)[0]['height']
    if height > SHOT_MAX:
        raise PrintError('page_too_tall', f'the page is {height} pixels tall, and one image holds {SHOT_MAX}: use html or pdf')
    scale = 2 if height * 2 <= SHOT_MAX else 1
    prefix, _ = _resolve(browser)
    folder = tempfile.mkdtemp(prefix='alm-shot-')
    try:
        page, made = Path(folder) / 'page.html', Path(folder) / 'out.png'
        _write_page(page, page_text)
        argv = [*_common(prefix, folder), '--hide-scrollbars', f'--force-device-scale-factor={scale}', f'--window-size={width},{height}',
                f'--screenshot={made}', page.resolve().as_uri()]
        try:
            code, stdout, stderr, timed_out = _run(argv, folder, BASE_TIMEOUT)
        except OSError as exc:
            raise PrintError('browser_unavailable', _excerpt(str(exc).encode())) from None
        data = made.read_bytes() if made.is_file() else b''
        if timed_out or code != 0 or not data.startswith(b'\x89PNG'):
            raise PrintError('browser_timeout' if timed_out else 'browser_failed', _excerpt(stderr) or 'no image written')
        Path(out_path).write_bytes(data)
    finally:
        _remove(folder)
    return {'path': str(out_path), 'width': width * scale, 'height': height * scale}


def _objects(data):
    """Object number -> byte offset, from the PDF's cross-reference tables (the last one and those it points back to)."""
    found = {}
    at = data.rfind(b'startxref')
    m = re.match(rb'startxref\s+(\d+)', data[at:]) if at >= 0 else None
    seen = set()
    offset = int(m[1]) if m else None
    while offset is not None and offset not in seen and 0 <= offset < len(data):
        seen.add(offset)
        head = re.match(rb'xref\s+', data[offset:offset + 16])
        if not head:
            break
        at = offset + head.end()
        while True:
            sub = re.match(rb'(\d+)\s+(\d+)\s*\r?\n', data[at:at + 40])
            if not sub:
                break
            first, count = int(sub[1]), int(sub[2])
            at += sub.end()
            for k in range(count):
                row = _XREF_ROW.match(data, at)
                if not row:
                    break
                if row[3] == b'n':
                    found.setdefault(first + k, int(row[1]))
                at = row.end()
        trailer = re.match(rb'\s*trailer\s*<<(.*?)>>\s*startxref', data[at:at + 4096], re.S)
        prev = trailer and re.search(rb'/Prev\s+(\d+)', trailer[1])
        offset = int(prev[1]) if prev else None
    return found


def _dict(data, offsets, number, limit=65536):
    """The text of object `number` up to its stream or endobj, or b''. A stream starts after the dictionary's closing >>, so the
    word stream inside a string (a bookmark titled "Data stream overview") does not end the object."""
    at = offsets.get(number)
    if at is None:
        return b''
    m = re.match(rb'\s*\d+\s+\d+\s+obj\b(.*?)(?:>>\s*stream\r?\n|\bendobj\b)', data[at:at + limit], re.S)
    return m[1] if m else b''


def _ref(text, key):
    m = re.search(rb'/' + key + rb'\s+(\d+)\s+\d+\s+R', text)
    return int(m[1]) if m else None


def destinations(data):
    """The PDF's named destinations as {name: page number from 1}: the catalog's /Dests dictionary, which Chromium writes for
    every element id a link points to. {} when the PDF has none or cannot be read."""
    offsets = _objects(data)
    trailers = re.findall(rb'trailer\s*<<(.*?)>>\s*startxref', data, re.S)
    root = _dict(data, offsets, _ref(trailers[-1], b'Root')) if trailers else b''
    pages, todo, seen = [], [_ref(root, b'Pages')], set()
    while todo:   # the page tree, depth first in Kids order; a node seen twice (a malformed, cyclic tree) is skipped
        node = todo.pop()
        if node is None or node in seen:
            continue
        seen.add(node)
        text = _dict(data, offsets, node)
        kids = re.search(rb'/Kids\s*\[(.*?)\]', text, re.S)
        if kids:
            todo += reversed([int(k) for k in re.findall(rb'(\d+)\s+\d+\s+R', kids[1])])
        elif text:
            pages.append(node)
    number = {p: i + 1 for i, p in enumerate(pages)}
    inline = re.search(rb'/Dests\s*<<(.*?)>>', root, re.S)
    dests = inline[1] if inline else _dict(data, offsets, _ref(root, b'Dests'), 16 * 1024 * 1024)
    return {name.decode('ascii'): number[int(page)] for name, page in re.findall(rb'/([A-Za-z0-9_-]+)\s*\[\s*(\d+)\s+\d+\s+R', dests)
            if int(page) in number}


def contents_anchors(page):
    """The anchors the contents entries link to, in the order of their page-number slots."""
    return CONTENTS_LINK_RE.findall(page)


def fill_contents(page, numbers):
    """The page with its empty contents slots (<span class="pg"></span>, in order) holding the page numbers."""
    numbers = iter(numbers)
    return SLOT_RE.sub(lambda m: '<span class="pg">' + str(next(numbers, None) or '') + '</span>', page)


def _write_page(page, text):
    with open(page, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)


def _print_once(prefix, folder, page, wait):
    """One print pass of page.html: the PDF bytes; PrintError when the browser fails or writes no complete PDF."""
    try:
        code, stdout, stderr, timed_out = _run(build_argv(prefix, folder, page), folder, wait)
    except OSError as exc:
        raise PrintError('browser_unavailable', _excerpt(str(exc).encode())) from None
    if timed_out:
        raise PrintError('browser_timeout', f'the browser did not finish within {wait:g} s')
    said = _excerpt(stderr) or _excerpt(stdout)
    if POLICY_RE.search(stderr.decode('utf-8', 'replace')):
        raise PrintError('browser_failed', 'the HeadlessModeEnabled policy blocks headless mode in this browser: ' + said)
    made = Path(folder) / 'out.pdf'
    data = made.read_bytes() if made.is_file() else b''
    try:
        made.unlink()
    except OSError:
        pass
    if code != 0 or not data.startswith(b'%PDF-') or b'%%EOF' not in data[-1024:]:
        why = f'exit code {code}' if code != 0 else 'no PDF written' if not data else 'the output is not a complete PDF'
        raise PrintError('browser_failed', why + (': ' + said if said else ''))
    return data


def print_pdf(html_text, out_path, diagrams=0, paper=None, browser=None, timeout=None, contents=False):
    """Print html_text to out_path. paper is informational: the page's own @page rule sets the size. browser is None (find_browser),
    the path of a browser executable, or an argv prefix.

    A page with diagrams, or with contents (a contents page whose entries link to anchors and end in empty page-number slots), is
    printed from its drawn DOM: dump_dom lets its script run, and the page without scripts is printed. With contents, that print's
    named destinations give each entry the page of its anchor, the numbers go into the slots, and the page is printed again; if
    the destinations cannot be read, or the numbers change the page count, the first print is kept without numbers.
    Returns {ok, path, pages, bytes, browser: {name, path}}, plus diagrams ({drawn, failed, turned,
    landscape}) when there are any and contents_numbered when contents were asked for; raises PrintError."""
    prefix, info = _resolve(browser)
    diagrams = max(0, int(diagrams or 0))
    out = Path(out_path)
    folder = tempfile.mkdtemp(prefix='alm-pdf-')
    extra = {}
    try:
        page = Path(folder) / 'page.html'
        _write_page(page, html_text)
        wait = BASE_TIMEOUT if timeout is None else timeout
        static = None
        if diagrams or contents:
            dom = dump_dom(prefix, folder, page, diagrams, timeout)
            if diagrams:
                extra['diagrams'] = diagram_report(dom)
            static = static_page(dom)
            _write_page(page, static)
        data = _print_once(prefix, folder, page, wait)
        if contents:
            try:
                found = destinations(data)
            except Exception:   # an unreadable PDF structure costs the numbers, never the export
                found = {}
            numbers = [found.get(a) for a in contents_anchors(static)]
            extra['contents_numbered'] = False
            if any(numbers):
                _write_page(page, fill_contents(static, numbers))
                again = _print_once(prefix, folder, page, wait)
                if page_count(again) == page_count(data):
                    data, extra['contents_numbered'] = again, True
        out.parent.mkdir(parents=True, exist_ok=True)
        # mkstemp makes the file private to the user (0600 on POSIX) and never opens an existing one, so the PDF is not readable by
        # others while it is written, nor after (os.replace keeps the temp file's mode).
        fd, temp = tempfile.mkstemp(prefix=f'.{out.name}.', suffix='.tmp', dir=out.parent)
        temp = Path(temp)
        try:
            with os.fdopen(fd, 'wb') as f:
                f.write(data)
            os.replace(temp, out)
        except BaseException:
            try:
                temp.unlink()
            except OSError:
                pass
            raise
        return {'ok': True, 'path': str(out), 'pages': page_count(data), 'bytes': len(data), 'browser': info, **extra}
    finally:
        _remove(folder)
