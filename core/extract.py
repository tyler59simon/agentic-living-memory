"""Text of the PDF and Word files of document folders (DOCF-1 stage F), for `doc read --file` and the df- source index.

PDF text comes from pypdf, an optional extra (`pip install pypdf`, or `install.py --pdf`): it is probed with find_spec and imported
only inside _pdf, never by a hook or a module a hook imports. Without it PDF text is off and every PDF reads `pdf_off`. Word text
(.docx) uses only zipfile and xml.etree and comes out as Markdown (headings, list items, pipe tables) so the md chunker finds its
headings. text() raises ValueError whose message starts with a code: `pdf_off:`, `encrypted:`, `damaged:` or `too_large:`.
A file over the store's document_max_mb setting (default 50 MB) is not read, and neither is a Word part that unpacks to more:
the text of a huge or hostile file is never held in memory."""
from __future__ import annotations
import importlib.util,io,os,re,sys

PDF_REQUIREMENT='pypdf>=6,<8'
MAX_MB=50   # settings.DEFAULTS['document_max_mb']
SUPPORTED=((6,),(8,))   # pypdf versions read: at least the first, below the second
_found={}

def pdf_hint():
    """How to turn PDF text on, for a reason or a doctor row."""
    lead='py -3' if os.name=='nt' else 'python3'
    return f'turn it on with `{lead} install.py --pdf` from the ALM checkout, or `"{sys.executable}" -m pip install "{PDF_REQUIREMENT}"`'

def _version():
    """The installed pypdf version from its metadata, without importing it; None when it cannot be read."""
    try:
        from importlib.metadata import PackageNotFoundError,version
        try:return version('pypdf')
        except PackageNotFoundError:return None
    except ImportError:return None

def _parse(value):
    try:return tuple(int(p) for p in re.match(r'\d+(?:\.\d+)*',str(value))[0].split('.'))
    except (TypeError,ValueError):return None

def _pdf_state(fresh=False):
    """(enabled, version or None, reason or None), probed once per process (fresh: again, after an install): find_spec finds the
    package without importing it."""
    if fresh:
        importlib.invalidate_caches()
        _found.clear()
    if 'pdf' not in _found:
        try:spec=importlib.util.find_spec('pypdf')
        except (ImportError,ValueError):spec=None
        version=_version() if spec else None
        parsed=_parse(version)
        if not spec:state=(False,None,'the optional pypdf package is not installed')
        elif parsed and not SUPPORTED[0]<=parsed<SUPPORTED[1]:state=(False,version,f'pypdf {version} is installed; ALM reads PDF text with {PDF_REQUIREMENT}')
        else:state=(True,version,None)
        _found['pdf']=state
    return _found['pdf']

def pdf_available():
    """Whether PDF text can be read here: pypdf is installed in a supported version and did not fail to import (cached)."""
    return _pdf_state()[0]

def pdf_off():
    """The `pdf_off:` message of a PDF whose text is not read here."""
    return f'pdf_off: PDF text is off: {_pdf_state()[2]}; {pdf_hint()}'

def _load():
    """(pypdf, DependencyError, FileNotDecryptedError), imported here and only here. A failed import (a partial install, a module
    shadowing it) turns PDF text off for this process with the reason, and raises the pdf_off ValueError."""
    try:
        import pypdf
        from pypdf.errors import DependencyError,FileNotDecryptedError
        return pypdf,DependencyError,FileNotDecryptedError
    except Exception as exc:
        _found['pdf']=(False,_pdf_state()[1],f'pypdf is installed but cannot be imported ({type(exc).__name__}: {str(exc)[:200]})')
        raise ValueError(pdf_off()) from None

def probe(fresh=False,load=False):
    """{'pdf': {'enabled', 'version'?, 'reason'?}, 'docx': {'enabled': True}} for doctor, version, source-sync and install.py. With
    load (doctor, install.py; never a hook) an installed pypdf is also imported, so a broken one reads as off with the reason."""
    if load and _pdf_state(fresh)[0]:
        try:_load()
        except ValueError:pass
        fresh=False
    on,version,reason=_pdf_state(fresh)
    pdf={'enabled':on,**({'version':version} if version else {})}
    if not on:pdf['reason']=f'PDF text is off: {reason}; {pdf_hint()}'
    return {'pdf':pdf,'docx':{'enabled':True}}

def max_bytes(root):
    """The store's document_max_mb setting in bytes; the default when it is unset or bindings.json cannot be read."""
    try:
        from .common import load_bindings
        value=load_bindings(root).get('document_max_mb')
    except (OSError,ValueError):value=None
    return (value if isinstance(value,int) and not isinstance(value,bool) and value>0 else MAX_MB)*1024*1024

def too_large(size,limit,what='the file is'):
    """The too_large reason for a document over the limit (bytes)."""
    return (f'too_large: {what} {size/1048576:.0f} MB, over the {limit//1048576} MB limit for PDF and Word documents; '
            'alm config set document_max_mb N raises it')

def text(name,data,limit=MAX_MB*1024*1024):
    """The text of a PDF (pages joined by a form feed and a newline) or a Word document (Markdown), by its extension.
    limit: the largest file, and the largest unpacked Word part, read (bytes)."""
    ext=os.path.splitext(str(name))[1].casefold()
    if len(data)>limit:raise ValueError(too_large(len(data),limit))
    if ext=='.pdf':return _pdf(data)
    if ext=='.docx':return _docx(data,limit)
    raise ValueError(f'damaged: {name} is neither a PDF nor a Word document')

# ---- PDF ----------------------------------------------------------------------------------------------------------------
def _pdf(data):
    if not pdf_available():raise ValueError(pdf_off())
    import logging
    pypdf,DependencyError,FileNotDecryptedError=_load()
    log=logging.getLogger('pypdf')
    level=log.level
    log.setLevel(logging.ERROR)   # pypdf warns about every repaired xref on stderr
    reader=None
    try:
        reader=pypdf.PdfReader(io.BytesIO(data))   # an encrypted file is tried with the empty password here
        if reader.is_encrypted and not reader.decrypt(''):raise ValueError('encrypted: the PDF needs a password to open, so its text cannot be read')
        pages=[page.extract_text() or '' for page in reader.pages]
    except ValueError as exc:
        if str(exc).startswith('encrypted:'):raise
        raise ValueError(f'damaged: the PDF cannot be read ({type(exc).__name__}: {str(exc)[:200]})') from None
    except FileNotDecryptedError:raise ValueError('encrypted: the PDF needs a password to open, so its text cannot be read') from None
    except DependencyError as exc:   # AES without the cryptography package (not installed, by decision), or a missing stream filter
        if 'AES' in str(exc) or 'cryptography' in str(exc) or (reader is not None and reader.is_encrypted):
            raise ValueError('encrypted: the PDF is AES-encrypted, which ALM does not decrypt, so its text cannot be read') from None
        raise ValueError(f'damaged: the PDF needs a decoder that is not installed ({str(exc)[:200]})') from None
    except Exception as exc:raise ValueError(f'damaged: the PDF cannot be read ({type(exc).__name__}: {str(exc)[:200]})') from None
    finally:log.setLevel(level)
    return '\f\n'.join(pages)

# ---- Word ---------------------------------------------------------------------------------------------------------------
W='{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'   # Transitional OOXML, what Word writes by default
STRICT='{http://purl.oclc.org/ooxml/wordprocessingml/main}'   # Strict OOXML: read as Transitional
FALLBACK='{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback'
SKIP={W+'del',W+'moveFrom',W+'instrText',W+'delInstrText',FALLBACK,W+'pPr',W+'rPr'}   # deleted text, field codes, the duplicate of new content, properties

def _decoded(name,data):
    """The text of an XML part, by its byte order mark, else its first bytes (UTF-16 without one), else its declaration (UTF-8)."""
    if data.startswith(b'\xef\xbb\xbf'):encoding='utf-8-sig'
    elif data.startswith((b'\xff\xfe',b'\xfe\xff')):encoding='utf-16'
    elif data.startswith(b'<\0'):encoding='utf-16-le'
    elif data.startswith(b'\0<'):encoding='utf-16-be'
    else:
        m=re.match(rb'<\?xml[^>]*?encoding\s*=\s*["\']([A-Za-z0-9._-]+)["\']',data)
        declared=m[1].decode('ascii').casefold().replace('_','-') if m else 'utf-8'
        if declared not in ('utf-8','utf8'):raise ValueError(f'damaged: {name} declares the encoding {declared}, which a Word document never uses')
        encoding='utf-8'
    try:return data.decode(encoding)
    except UnicodeDecodeError:raise ValueError(f'damaged: {name} is not valid {encoding.upper()} XML') from None

def _xml(zf,name,limit=MAX_MB*1024*1024):
    """A part of the package parsed, refusing a DTD (checked on the decoded text): no entity can expand, and no external one is
    fetched. Strict OOXML names are read as Transitional ones. A part that unpacks past `limit` bytes is refused unread (zipfile
    stops at the size the archive declares, so the check holds)."""
    import xml.etree.ElementTree as ET
    size=zf.getinfo(name).file_size
    if size>limit:raise ValueError(too_large(size,limit,f'{name} unpacks to'))
    text=_decoded(name,zf.read(name))
    if '\0' in text or '<!DOCTYPE' in text:raise ValueError(f'damaged: {name} holds a document type declaration or a NUL character, which a Word document never does')
    root=ET.fromstring(text)
    for el in root.iter():
        if el.tag.startswith(STRICT):el.tag=W+el.tag[len(STRICT):]
        if any(k.startswith(STRICT) for k in el.attrib):el.attrib={(W+k[len(STRICT):] if k.startswith(STRICT) else k):v for k,v in el.attrib.items()}
    return root

def _styles(zf,limit=MAX_MB*1024*1024):
    """{style id: heading level} from word/styles.xml: Title is 1, `heading N` is N. A missing or unreadable part gives {}."""
    try:root=_xml(zf,'word/styles.xml',limit)
    except (KeyError,SyntaxError):return {}   # SyntaxError: ElementTree's ParseError
    out={}
    for style in root.iter(W+'style'):
        name=style.find(W+'name')
        level=_level(name.get(W+'val','') if name is not None else '')
        if level:out[style.get(W+'styleId','')]=level
    return out

def _level(name):
    m=re.fullmatch(r'heading\s*([1-9])',name.strip(),re.I)
    return int(m[1]) if m else 1 if name.strip().casefold()=='title' else 0

def _runs(node,out):
    """The text of a paragraph's runs in order: a tab is a tab, a break or carriage return a newline."""
    for child in node:
        tag=child.tag
        if tag in SKIP:continue
        if tag==W+'t':out.append(child.text or '')
        elif tag==W+'tab':out.append('\t')
        elif tag in (W+'br',W+'cr'):out.append('\n')
        elif tag==W+'noBreakHyphen':out.append('-')
        else:_runs(child,out)
    return out

def _paragraph(p,styles):
    """One paragraph as Markdown: ('heading'|'item'|'text', text)."""
    words=''.join(_runs(p,[]))
    props=p.find(W+'pPr')
    style=props.find(W+'pStyle') if props is not None else None
    sid=style.get(W+'val','') if style is not None else ''
    level=styles.get(sid) or _level(re.sub(r'(?i)^heading(\d)$',r'heading \1',sid))
    if level and words.strip():return 'heading','#'*level+' '+' '.join(words.split())
    num=props.find(W+'numPr') if props is not None else None
    if num is not None and (num.find(W+'numId') is None or num.find(W+'numId').get(W+'val')!='0'):
        ilvl=num.find(W+'ilvl')
        try:depth=int(ilvl.get(W+'val','0')) if ilvl is not None else 0
        except ValueError:depth=0
        return 'item','  '*max(0,min(depth,8))+'- '+words.replace('\n',' ')
    return 'text',words

def _cell(tc):
    words=[]
    for p in tc.iter(W+'p'):
        line=' '.join(''.join(_runs(p,[])).split())
        if line:words.append(line)
    return ' '.join(words).replace('|','\\|')

def _kids(node,tag):
    """The rows of a table or cells of a row, those inside content controls (w:sdt) included."""
    for child in node:
        if child.tag==tag:yield child
        elif child.tag in (W+'sdt',W+'sdtContent',W+'customXml'):yield from _kids(child,tag)

def _table(tbl):
    rows=[]
    for tr in _kids(tbl,W+'tr'):
        cells=[_cell(tc) for tc in _kids(tr,W+'tc')]
        if cells:rows.append('| '+' | '.join(cells)+' |')
        if len(rows)==1 and cells:rows.append('|'+'---|'*len(cells))
    return '\n'.join(rows)

def _blocks(node,styles,out):
    for child in node:
        if child.tag==W+'p':out.append(_paragraph(child,styles))
        elif child.tag==W+'tbl':out.append(('table',_table(child)))
        elif child.tag in (W+'sdt',W+'sdtContent',W+'customXml'):_blocks(child,styles,out)   # content controls hold paragraphs and tables
    return out

def _docx(data,limit=MAX_MB*1024*1024):
    import zipfile
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            try:document=_xml(zf,'word/document.xml',limit)
            except KeyError:raise ValueError('damaged: the Word document has no word/document.xml') from None
            styles=_styles(zf,limit)
    except ValueError as exc:
        if str(exc).startswith(('damaged:','too_large:')):raise
        raise ValueError(f'damaged: the Word document cannot be read ({type(exc).__name__}: {str(exc)[:200]})') from None
    except zipfile.BadZipFile:raise ValueError('damaged: the Word document is not a zip package') from None
    except Exception as exc:raise ValueError(f'damaged: the Word document cannot be read ({type(exc).__name__}: {str(exc)[:200]})') from None
    body=document.find(W+'body')
    if body is None:raise ValueError('damaged: the Word document has no WordprocessingML body (Transitional or Strict); its format is not supported')
    blocks=_blocks(body,styles,[])
    lines=[]
    last=None
    for kind,value in blocks:
        if kind=='text' and not value.strip():continue
        if lines and not (kind=='item' and last=='item'):lines.append('')
        lines.append(value)
        last=kind
    return '\n'.join(lines)+'\n' if lines else ''
