"""Shared themes, inline font/emblem assets, the vendored Mermaid bundle, JSON script escaping, and output-path guards for views,
wiki and pdf (REL-D2)."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
from pathlib import Path

from .paths import is_within

# Emerald Enterprise dark theme tokens (sage surfaces, emerald accent, mint completion).
DARK = (
    'color-scheme:dark;--bg:#002d2a;--bg-alt:#0c3835;--bg-hover:#194441;--fg:#f5f5f5;--muted:#a7b9b7;'
    '--border:#1b4340;--accent:#7ecf1c;--accent-soft:#23462b;--error:#ff8f8f;--mark:#5a4a14;'
    '--bg-sidebar:#002420;--bg-topbar:#002926;--bg-input:#002522;--bg-code:#001f1c;--bg-active:#214846;'
    '--border-soft:#103532;--border-strong:#426461;--border-lilac:#a7b9b7;--accent-strong:#3b6a12;'
    '--primary:#7ecf1c;--done:#62d6a2;--success:#62d6a2;--success-soft:#0e4436;--warn:#f2b54a;'
    '--warn-fg:#f7d65e;--warn-bg:#3a3218;--warn-border:#a88b2a;--sub:#c8d2d2;--chip-bg:#123d3a;'
    '--p3-bg:#0c3835;--ok-bg:#1b3a1c;--ok-border:#4f8a1a;--ok-fg:#b1ee2c;--next-bg:#214846;'
    '--next-border:#6f908d;--next-fg:#e3ecea;'
)

# Emerald Enterprise light theme tokens mapped to the same CSS custom properties.
LIGHT = (
    'color-scheme:light;--bg:#f5f5f5;--bg-alt:#ffffff;--bg-hover:#e9ecec;--fg:#002d2a;--muted:#426461;'
    '--border:#c8d2d2;--accent:#3b6a12;--accent-soft:#e3f2cf;--error:#b3261e;--mark:#fbe7a1;'
    '--bg-sidebar:#002d2a;--bg-topbar:#ffffff;--bg-input:#ffffff;--bg-code:#e9ecec;--bg-active:#dfe8e6;'
    '--border-soft:#dde4e4;--border-strong:#5e7f7c;--border-lilac:#426461;--accent-strong:#7ecf1c;'
    '--primary:#7ecf1c;--done:#16794c;--success:#16794c;--success-soft:#dcf3e8;--warn:#8a5700;'
    '--warn-fg:#6b4a00;--warn-bg:#fdf3d6;--warn-border:#d9a92e;--sub:#2b4a47;--chip-bg:#e9ecec;'
    '--p3-bg:#ffffff;--ok-bg:#e8f6d6;--ok-border:#7ecf1c;--ok-fg:#2f5a0c;--next-bg:#e9ecec;'
    '--next-border:#a7b9b7;--next-fg:#2b4a47;'
)

# Standalone Living Memory emblem (base64 SVG data URI: zero external URLs in rendered HTML).
_ALM_LOGO_BYTES = (
    b"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 36 36' fill='none'>"
    b"<rect x='2' y='2' width='32' height='32' rx='8' fill='#0c3835' stroke='#7ecf1c' stroke-width='2'/>"
    b"<path d='M11 12h14M11 18h10M11 24h7' stroke='#f5f5f5' stroke-width='2.2' stroke-linecap='round'/>"
    b"<circle cx='25' cy='24' r='3' fill='#7ecf1c'/></svg>"
)
ALM_LOGO_SVG = 'data:image/svg+xml;base64,' + base64.b64encode(_ALM_LOGO_BYTES).decode('ascii')

_ASSETS = {}


def asset(name):
    """Read and cache a vendored base64 asset from assets/<name>."""
    if name not in _ASSETS:
        _ASSETS[name] = (Path(__file__).resolve().parent.parent / 'assets' / name).read_text(encoding='ascii').strip()
    return _ASSETS[name]


_TEXT = {}


def text_asset(name):
    """Read and cache a vendored text asset from assets/<name> as UTF-8, byte for byte (no newline translation)."""
    if name not in _TEXT:
        _TEXT[name] = (Path(__file__).resolve().parent.parent / 'assets' / name).read_bytes().decode('utf-8')
    return _TEXT[name]


# Mermaid draws ```mermaid fences in the wiki and pdf pages. The bundle is the unmodified dist/mermaid.min.js of the npm
# package (NOTICE); a page inlines it in its own <script>, so it must hash to the pin and hold no script tag.
MERMAID_VERSION = '12.3.0'
MERMAID_SHA256 = '336df803d87a38b70a01e736e666c8f7601d2ce42f5e47c8fafe5d721074b9a3'


def mermaid_script():
    """The Mermaid bundle text, checked against MERMAID_SHA256 and for any <script or </script (ValueError)."""
    text = text_asset(f'mermaid-{MERMAID_VERSION}.min.js')
    if hashlib.sha256(text.encode('utf-8')).hexdigest() != MERMAID_SHA256:
        raise ValueError(f'assets/mermaid-{MERMAID_VERSION}.min.js does not match its SHA-256 pin')
    if re.search(r'</?script', text, re.I):
        raise ValueError(f'assets/mermaid-{MERMAID_VERSION}.min.js holds a script tag and cannot be inlined')
    return text


# A fence line whose info string is mermaid: three or more backticks, after any indentation and quote markers (the page draws
# fences inside quotes too). \s here is wider than JavaScript's (it has U+0085), so a doubtful line counts: a false positive
# only inlines the bundle. Tilde fences are not counted because the page's renderer does not draw them as code.
_MERMAID_FENCE = re.compile(r'[\s>﻿]*(?:`{3,}|~{3,})[\s﻿]*mermaid[\s﻿]*')


def has_mermaid(text):
    """True when Markdown `text` has a ```mermaid fence, so the page that draws it needs the Mermaid bundle."""
    return any(_MERMAID_FENCE.fullmatch(line) for line in str(text or '').replace('\r', '').split('\n'))


# The page script placed after the bundle. almDiagrams(root, theme) draws, one at a time, every figure.diagram under root not yet
# drawn in `theme` (data-drawn holds the theme it was drawn in, so a theme change redraws). The source stays in
# pre.diagram-src, hidden while a drawing shows, so a redraw can read it again. Mermaid runs in strict mode with SVG text labels
# (its HTML labels need foreignObject, which the cleaning removes), and its `secure` list stops a diagram's frontmatter or init
# directive from turning HTML labels back on or changing the security level or theme. The SVG is parsed off the page, cleaned of
# script, foreignObject, on* attributes and links that leave the page, and imported; when the cleaning removed a foreignObject the
# source stays in view under the drawing. A diagram that fails keeps its source and gets a note. When every figure has settled, data-alm-ready="1" goes on <html>; without the bundle that is at once.
MERMAID_RUNTIME_JS = r"""(function(){
'use strict';
var chain=Promise.resolve(),last=null,seq=0;
function ready(){document.documentElement.dataset.almReady='1'}
// secure: keys a diagram's frontmatter or %%{init}%% directive may not set, at any depth (Mermaid deletes them from the directive and
// merges this list with its own: secure, securityLevel, startOnLoad, maxTextSize, suppressErrorRendering, maxEdges).
var SECURE=['htmlLabels','securityLevel','theme','themeVariables','themeCSS','darkMode'];
function config(theme,vars){var c={startOnLoad:false,securityLevel:'strict',theme:theme,htmlLabels:false,flowchart:{htmlLabels:false},suppressErrorRendering:true,secure:SECURE};if(vars)c.themeVariables=vars;return c}
if(window.mermaid)window.mermaid.initialize(config('default'));
function each(list,fn){Array.prototype.slice.call(list).forEach(fn)}
function clean(svg){
  var doc=new DOMParser().parseFromString(svg,'image/svg+xml'),top=doc.documentElement;
  // Mermaid serialises its SVG as HTML, which may hold entities (&nbsp;) that XML refuses; the HTML parser reads those.
  if(!top||top.localName!=='svg'||doc.getElementsByTagName('parsererror').length)top=new DOMParser().parseFromString(svg,'text/html').querySelector('svg');
  if(!top)throw new Error('no svg');
  var lossy=false;
  each(top.getElementsByTagName('*'),function(n){var k=n.localName.toLowerCase();if(k==='script'||k==='foreignobject'){n.setAttribute('data-alm-drop','');if(k==='foreignobject')lossy=true}});
  each(top.querySelectorAll('[data-alm-drop]'),function(n){n.remove()});
  [top].concat(Array.prototype.slice.call(top.getElementsByTagName('*'))).forEach(function(n){
    each(n.attributes,function(a){if(/^on/i.test(a.name)||/(^|:)href$/i.test(a.name)&&a.value.trim().charAt(0)!=='#')n.removeAttribute(a.name)})});
  return {svg:document.importNode(top,true),lossy:lossy};
}
function clear(fig){each(fig.querySelectorAll(':scope>.diagram-view,:scope>.diagram-error'),function(n){n.remove()})}
// fit (the PDF page only): the space a diagram has on a portrait page (w, h) and a landscape one (lw, lh), in CSS pixels. A
// diagram that would print below min (0.7) of its size is drawn again top to bottom when it is a left-to-right flowchart, and one
// still too small goes on a landscape page (data-fit turned or landscape).
var LR=/^(\s*)(flowchart|graph)\s+(?:LR|RL)\b/m;
function size(svg){var b=String(svg.getAttribute('viewBox')||'').trim().split(/[\s,]+/).map(Number);return b.length===4&&b[2]>0&&b[3]>0?{w:b[2],h:b[3]}:null}
function scale(s,w,h){return Math.min(1,w/s.w,h/s.h)}
function fitted(c,text,once,id,f){
  var s=size(c.svg),min=f.min||0.7;
  if(!s||scale(s,f.w,f.h)>=min)return c;
  var turned=LR.test(text)?once(id+'-td',text.replace(LR,'$1$2 TD')).then(null,function(){return null}):Promise.resolve(null);
  return turned.then(function(t){
    var ts=t&&size(t.svg);
    if(ts&&scale(ts,f.w,f.h)>=min){t.place='turned';return t}
    var best=ts&&scale(ts,f.lw,f.lh)>scale(s,f.lw,f.lh)?t:c;best.place='landscape';return best});
}
function draw(fig,theme,opts){
  var M=window.mermaid,src=fig.querySelector(':scope>pre.diagram-src'),id='alm-diagram-'+(++seq);
  if(!src){fig.dataset.drawn=theme;return Promise.resolve()}
  if(last!==theme){M.initialize(config(theme,opts.vars));last=theme}
  function gone(key){var t=document.getElementById('d'+key);if(t)t.remove()}
  function once(key,text){return Promise.resolve().then(function(){return M.render(key,text)}).then(function(r){gone(key);return clean(r.svg)},function(e){gone(key);throw e})}
  var text=src.textContent;
  return once(id,text).then(function(c){return opts.fit?fitted(c,text,once,id,opts.fit):c}).then(function(c){
    // A drawing that lost label content to the cleaning keeps its source in view, so no text is lost.
    var view=document.createElement('div');view.className='diagram-view';view.appendChild(c.svg);clear(fig);fig.appendChild(view);
    src.hidden=!c.lossy;src.style.display=c.lossy?'':'none';
    if(c.place){fig.dataset.fit=c.place;if(c.place==='landscape')fig.className+=' landscape'}
  },function(){
    var p=document.createElement('p');p.className='diagram-error';p.textContent='Diagram could not be drawn';clear(fig);src.hidden=false;src.style.display='';fig.appendChild(p);
  }).then(function(){fig.dataset.drawn=theme});
}
function run(root,theme,opts){
  var figs=Array.prototype.slice.call((root||document).querySelectorAll('figure.diagram')).filter(function(f){return f.dataset.drawn!==theme});
  return figs.reduce(function(p,f){return p.then(function(){return draw(f,theme,opts)})},Promise.resolve()).then(ready);
}
window.almDiagrams=function(root,theme,opts){
  if(!window.mermaid){ready();return Promise.resolve()}
  var p=chain.then(function(){return run(root,theme||'default',opts||{})});chain=p.catch(function(){});return p;
};
})();
"""


def font_face():
    """Inline @font-face rule for Plus Jakarta Sans Variable."""
    return (
        '@font-face{font-family:"Plus Jakarta Sans Variable";font-style:normal;font-display:swap;font-weight:200 800;'
        'src:url(data:font/woff2;base64,' + asset('plus-jakarta-sans-latin-wght-normal.woff2.b64') + ') format("woff2")}'
    )


def mono_font_face():
    """Inline @font-face rule for JetBrains Mono Variable (Latin), the code font of the PDF page."""
    return (
        '@font-face{font-family:"JetBrains Mono Variable";font-style:normal;font-display:swap;font-weight:100 800;'
        'src:url(data:font/woff2;base64,' + asset('jetbrains-mono-latin-wght-normal.woff2.b64') + ') format("woff2")}'
    )


def script_json(model):
    """Serialize `model` safely for embedding inside a <script type="application/json"> tag."""
    return (
        json.dumps(model, ensure_ascii=False)
        .replace('<', '\\u003c')
        .replace('>', '\\u003e')
        .replace('&', '\\u0026')
        .replace('\u2028', '\\u2028')
        .replace('\u2029', '\\u2029')
    )


def out_path(root, out):
    """Resolve an explicit --out path; refuse writing inside the store except under .views/, and refuse the saved agent documents
    (.views/<domain>/agent-pdf/, agent-wiki/ and agent-view/) and any lock file, which an export must not overwrite."""
    path = Path(out).resolve()
    root_resolved = Path(root).resolve()
    views = root_resolved / '.views'
    if is_within(path, root_resolved) and not is_within(path, views):
        raise ValueError('--out must be outside the memory store (or under its .views folder)')
    if path.name.lower().endswith('.lock'):
        raise ValueError('--out must not be a .lock file')
    if is_within(path, views):
        parts = Path(os.path.relpath(path, views)).parts
        if len(parts) > 1 and parts[1].lower() in {'agent-pdf', 'agent-wiki', 'agent-view'}:
            raise ValueError(f'--out must not be inside .views/{parts[0]}/{parts[1]}, where the saved agent documents are')
    return path
