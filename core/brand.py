"""The brand a generated page shows in its sidebar header: a name and a logo, in place of "Living Memory" and its emblem.

A project may carry a brand (the `brand` field of its projects.json entry, set with `project update`), and the store may
carry a default brand (the `brand` setting in bindings.json, set with `config set brand`). A page scoped to one project
shows that project's brand; any other page, or a project without a brand, shows the default brand, else Living Memory.
A project brand without a name shows the project's name, and one without a logo falls back to the default logo, else
the emblem.

A brand of false turns the brand off: the page shows no brand row, neither name nor logo. A project with brand false
hides it even when the store has a default brand, a project with its own brand shows it even when the default is off,
and a project with no brand follows the default, on or off. `alm pdf --no-brand` turns it off for one export.

A brand may also carry colors, {"primary", "accent", "background"} as #rrggbb. Documents that `alm compose` writes use them: the
project's, else the default brand's, else emerald, also when the brand row is off. The other pages keep their own themes.

The logo is copied into the store when the brand is set, as a text file `brand/<owner>.logo` that holds the image as a
data URI, so it is written, journaled and undone like any other store file and the page inlines it with no network."""
from __future__ import annotations
import base64,hashlib,re
from pathlib import Path

MAX_LOGO=256*1024
NAME_MAX=60
DEFAULT_NAME='Living Memory'
_SVG=re.compile(r'<svg[\s>]',re.I)
# What a stored logo file must hold (stripped): anything else, such as a hand-edited or restored file, falls back to the emblem.
DATA_URI=re.compile(r'data:image/(?:png|jpeg|gif|webp|svg\+xml);base64,[A-Za-z0-9+/]*={0,2}')
# The only files under brand/: one per owner.
FILE=re.compile(r'brand/(?:default|project-[a-z0-9][a-z0-9-]{0,39})\.logo')

COLOR_KEYS=('primary','accent','background')
MIN_CONTRAST=4.5   # WCAG AA for text

def _light(color):
    part=lambda v:v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4
    r,g,b=(part(int(color[i:i+2],16)/255) for i in (1,3,5))
    return .2126*r+.7152*g+.0722*b

def contrast(a,b):
    """The WCAG contrast ratio of two #rrggbb colors, 1 to 21."""
    high,low=sorted((_light(a),_light(b)),reverse=True)
    return (high+.05)/(low+.05)

def mix(a,b,share):
    """Color a with `share` (0 to 1) of color b in it."""
    return '#'+''.join(f'{round(int(a[i:i+2],16)*(1-share)+int(b[i:i+2],16)*share):02x}' for i in (1,3,5))

def best(ground):
    """Black or white, whichever reads better on the ground color."""
    return max(('#ffffff','#000000'),key=lambda c:contrast(c,ground))

def readable(color,ground,ratio):
    """The color, moved toward black or white only as far as it needs to reach the contrast ratio on the ground (or as near as it can)."""
    for step in range(21):
        found=mix(color,best(ground),step/20)
        if contrast(found,ground)>=ratio:break
    return found

def clean_colors(value):
    """The three colors in lower case; ValueError when one is missing, not #rrggbb, or the primary cannot be read on the background."""
    if not isinstance(value,dict) or set(value)!=set(COLOR_KEYS) or any(not isinstance(v,str) or not re.fullmatch(r'#[0-9a-fA-F]{6}',v) for v in value.values()):
        raise ValueError('invalid_value: brand.colors takes primary, accent and background, each as #rrggbb')
    colors={k:value[k].lower() for k in COLOR_KEYS}
    ratio=contrast(colors['primary'],colors['background'])
    if ratio<MIN_CONTRAST:
        raise ValueError(f'invalid_value: brand.colors: primary on background has a contrast of {ratio:.1f}, and headings need {MIN_CONTRAST} or more; choose a darker or lighter one')
    return colors

def _sniff(data):
    """The image type of the bytes (png, jpeg, gif, webp or svg+xml), else None."""
    if data.startswith(b'\x89PNG\r\n\x1a\n'):return 'png'
    if data.startswith(b'\xff\xd8\xff'):return 'jpeg'
    if data[:6] in (b'GIF87a',b'GIF89a'):return 'gif'
    if data[:4]==b'RIFF' and data[8:12]==b'WEBP':return 'webp'
    try:text=data.decode('utf-8-sig').lstrip()
    except UnicodeDecodeError:return None
    return 'svg+xml' if text.startswith('<') and _SVG.search(text[:4096]) else None

def logo_uri(source):
    """The logo file at `source` as a data URI; ValueError (invalid_logo) when it is missing, too large or not an image."""
    path=Path(str(source)).expanduser()
    if not path.is_file():raise ValueError(f'invalid_logo: {source} is not a file')
    with open(path,'rb') as f:data=f.read(MAX_LOGO+1)   # one read, capped: a file that grows after the check cannot get past the limit
    if len(data)>MAX_LOGO:raise ValueError(f'invalid_logo: {source} is larger than {MAX_LOGO//1024} KB')
    kind=_sniff(data)
    if not kind:raise ValueError(f'invalid_logo: {source} is not a PNG, JPEG, GIF, WebP or SVG image')
    return f'data:image/{kind};base64,'+base64.b64encode(data).decode('ascii')

def logo_path(owner):return f'brand/{owner}.logo'

def clean(value,old,owner,name_required):
    """(record, file changes) for a brand value from a payload or setting. value None removes the brand and False turns
    it off (both drop a stored logo); {"name": N, "logo": PATH} sets it, where a missing logo keeps the stored one and
    "logo": null removes it; colors work the same way. old is the stored record."""
    rel=logo_path(owner)
    had=bool(isinstance(old,dict) and old.get('logo'))
    if value is None or value is False:return value,({rel:None} if had else {})
    if not isinstance(value,dict) or set(value)-{'name','logo','colors'}:raise ValueError('invalid_value: brand takes name, logo and colors, for example {"name": "Acme Docs", "logo": "C:/path/logo.svg", "colors": {"primary": "#123456", "accent": "#e07a1f", "background": "#ffffff"}}, or false for no brand')
    record={}
    name=value.get('name')
    if name is not None:
        if not isinstance(name,str) or not 1<=len(name.strip())<=NAME_MAX:raise ValueError(f'invalid_value: brand.name must be 1..{NAME_MAX} characters')
        from .repository import find_secrets
        if find_secrets(name):raise ValueError('Potential credential detected in brand.name; remove it')
        record['name']=name.strip()
    elif name_required:raise ValueError('invalid_value: the default brand needs a name')
    colors=value.get('colors',old.get('colors') if isinstance(old,dict) else None)
    if colors is not None:record['colors']=clean_colors(colors)
    changes={}
    if 'logo' not in value:
        if had:record['logo']=rel
    elif value['logo'] is None:
        if had:changes[rel]=None
    else:
        if not isinstance(value['logo'],str) or not value['logo'].strip():raise ValueError('invalid_value: brand.logo is the path of an image file, or null')
        changes[rel]=logo_uri(value['logo'].strip())+'\n'
        record['logo']=rel
    return record,changes

def _stored_logo(root,record,owner):
    """The owner's stored logo as a data URI, or None. Only brand/<owner>.logo is read, whatever path the record names."""
    if not isinstance(record,dict) or not record.get('logo'):return None
    from .repository import confined
    try:text=confined(root,logo_path(owner)).read_text(encoding='utf-8').strip()
    except (OSError,ValueError):return None
    return text if DATA_URI.fullmatch(text) else None

def state(root):
    """The stored brand records: {'default': record, False or None, 'projects': {slug: (project name, record, False or None)}}."""
    from .common import load_bindings
    from . import projects
    default=load_bindings(root).get('brand')
    try:entries=projects.load(root)['projects']
    except ValueError:entries=[]
    kept=lambda v:v if isinstance(v,dict) or v is False else None
    return {'default':kept(default),'projects':{p['slug']:(p.get('name') or p['slug'],kept(p.get('brand'))) for p in entries}}

def resolve(root,project=None,known=None):
    """{name, logo, off, key, colors} for a page: project is the slug the page is scoped to (None: several or none). logo is a data
    URI, or None for the Living Memory emblem; off means the page shows no brand row; key changes whenever what the page
    shows changes. colors is the project's or the default brand's palette, or None. known: a state() result."""
    known=known or state(root)
    default=known['default']
    name,logo,off=DEFAULT_NAME,None,default is False
    if default:
        name,logo=default.get('name') or DEFAULT_NAME,_stored_logo(root,default,'default')
    if project in known['projects']:
        project_name,record=known['projects'][project]
        if record is False:off=True
        elif record is not None:
            name,off=record.get('name') or project_name,False
            logo=_stored_logo(root,record,f'project-{project}') or logo
    if off:name,logo=DEFAULT_NAME,None
    key=hashlib.sha256(('off' if off else f'{name}\n{logo or ""}').encode('utf-8')).hexdigest()[:16]
    palette=None
    for record in (known['projects'].get(project,(None,None))[1],default):
        if palette is None and isinstance(record,dict) and record.get('colors'):
            try:palette=clean_colors(record['colors'])
            except ValueError:pass   # a hand-edited record: the page falls back, as it does for a damaged logo
    return {'name':name,'logo':logo,'off':off,'key':key,'colors':palette}

def note_project(note,known):
    """The registered project a note belongs to when it carries exactly one registered project/<slug> tag, else None."""
    slugs=[t[8:] for t in note.get('tags') or [] if isinstance(t,str) and t.startswith('project/') and t[8:] in known['projects']]
    return slugs[0] if len(slugs)==1 else None

def refresh_views(root):
    """Re-render the local dashboard pages after a brand change (their cache records the brand they show). It never raises."""
    from . import views
    try:domains=sorted({v['domain'] for v in views.rows(root)})
    except Exception:return
    for domain in domains:views.refresh(domain,root)
