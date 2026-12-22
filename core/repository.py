"""Canonical inventory and recoverable filesystem transactions for script operations."""
from __future__ import annotations

import base64
import getpass
import hashlib
import json
import os
import re
import stat
import threading
import uuid
from contextlib import contextmanager
from datetime import timezone
from pathlib import Path

from . import clock
from .common import atomic_write, file_lock, memory_root, parse_iso, retry_sharing
from .paths import fold, is_os_junk, same_name

STATUSES = {"active", "resolved", "archived", "superseded"}
FACETS = ("subject", "concern", "platform", "technology", "project", "system")
_locks = threading.local()
# Hook processes lower this so they fail fast inside the host's hook timeout.
LOCK_TIMEOUT = 30
_EDGE = r"(?<![A-Za-z0-9])"
SECRET_PATTERNS = [(name, re.compile(pattern, flags)) for name, pattern, flags in (
    ("private key", r"-----BEGIN [A-Z ]*PRIVATE KEY-----", 0),
    ("API key", _EDGE + r"sk-(?:ant-|proj-)?[A-Za-z0-9_-]{20,}", 0),
    ("Stripe key", _EDGE + r"[rs]k_(?:live|test)_[A-Za-z0-9]{16,}", 0),
    ("AWS access key", _EDGE + r"(?:AKIA|ASIA)[A-Z0-9]{16}(?![A-Z0-9])", 0),
    ("GitHub token", _EDGE + r"(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})", 0),
    ("GitLab token", _EDGE + r"glpat-[A-Za-z0-9_-]{20,}", 0),
    ("npm token", _EDGE + r"npm_[A-Za-z0-9]{36}", 0),
    ("Slack token", _EDGE + r"xox[abprs]-[A-Za-z0-9-]{10,}", 0),
    ("Google API key", _EDGE + r"AIza[0-9A-Za-z_-]{35}", 0),
    ("JWT", _EDGE + r"eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}", 0),
    ("bearer token", r"\bBearer\s+[A-Za-z0-9._~+/-]{20,}=*", re.I),
    ("password in URL", r"\b[a-z][a-z0-9+.-]*://[^\s:/@]+:[^\s@/]{3,}@", re.I),
    ("Azure account key", r"\bAccountKey=[A-Za-z0-9+/=]{20,}", re.I),
    ("Hugging Face token", _EDGE + r"hf_[A-Za-z0-9]{30,}", 0),
    ("Docker token", _EDGE + r"dckr_pat_[A-Za-z0-9_-]{20,}", 0),
    ("Linear key", _EDGE + r"lin_api_[A-Za-z0-9]{30,}", 0),
    ("Notion token", _EDGE + r"(?:ntn_[A-Za-z0-9]{40,}|secret_[A-Za-z0-9]{40,})", 0),
    ("SendGrid key", _EDGE + r"SG\.[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{16,}", 0),
    ("DigitalOcean token", _EDGE + r"do[por]_v1_[a-f0-9]{64}", 0),
    ("Shopify token", _EDGE + r"shp(?:at|ca|pa|ss)_[a-fA-F0-9]{32}", 0),
    ("PyPI token", _EDGE + r"pypi-AgE[A-Za-z0-9_-]{50,}", 0),
    ("Databricks token", _EDGE + r"dapi[a-f0-9]{32}", 0),
    ("Vault token", _EDGE + r"hv[sb]\.[A-Za-z0-9_-]{24,}", 0),
    ("Groq key", _EDGE + r"gsk_[A-Za-z0-9]{40,}", 0),
    ("xAI key", _EDGE + r"xai-[A-Za-z0-9]{40,}", 0),
    ("Supabase token", _EDGE + r"sbp_[a-f0-9]{40}", 0),
    ("Sentry token", _EDGE + r"sntry[us]_[A-Za-z0-9_=+/-]{40,}", 0),
    ("Slack webhook", r"hooks\.slack\.com/services/T[A-Z0-9]+/B[A-Z0-9]+/[A-Za-z0-9]{16,}", 0),
    ("Discord webhook", r"discord(?:app)?\.com/api/webhooks/\d+/[A-Za-z0-9_-]{20,}", re.I),
    ("Google OAuth token", _EDGE + r"ya29\.[A-Za-z0-9_-]{20,}", 0),
    ("GitLab token", _EDGE + r"gl(?:dt|rt)-[A-Za-z0-9_-]{20,}", 0),
    # Basic credentials are base64; prose after "Basic" has no digits or symbols.
    ("basic auth credentials", r"\bBasic\s+(?=[A-Za-z0-9+/]*[0-9+/])[A-Za-z0-9+/]{16,}={0,2}", 0),
)]
# key = value assignments: DB_PASSWORD=..., client_secret: ..., api-key=..., aws_secret_access_key = ..., and quoted keys ("password": "...")
ASSIGNMENT = re.compile(
    _EDGE + r"(?:[A-Za-z0-9]+[_.-])*(?:password|passwd|pwd|secret|api[_-]?key|access[_-]?key|auth[_-]?token|token)"
    r"[\"']?\s*[:=]\s*[\"']?([^\s\"',;]{8,})", re.I)
PLACEHOLDER = re.compile(r"^(?:<.*>|\$\{?.*|%.*%|\{\{.*|.*(?:redacted|example|changeme|placeholder|your[_-]).*|\*+|x{6,}|.*os\.environ.*|.*process\.env.*|.*getenv.*)$", re.I)


def find_secret(text):
    """(kind, offset) of the first credential-looking value, else None. Placeholders are fine."""
    for name, pattern in SECRET_PATTERNS:
        match = pattern.search(text)
        if match:
            return name, match.start()
    for match in ASSIGNMENT.finditer(text):
        value = match[1]
        if PLACEHOLDER.match(value):
            continue
        # Prose ("secret: configured in Key Vault") has no digits or symbols; real values do.
        if re.search(r"[0-9]", value) or re.search(r"[^A-Za-z]", value):
            return "credential assignment", match.start()
    return None


PRIVATE_KEY_END = re.compile(r"-----END [A-Z ]*PRIVATE KEY-----")


def find_secrets(text):
    """Every credential-looking span as (kind, start, end), in text order, without overlaps.
    For key = value assignments only the value is covered, so the key name stays readable."""
    spans = []
    for name, pattern in SECRET_PATTERNS:
        for m in pattern.finditer(text):
            end = m.end()
            if name == "private key":
                # The header only marks the block: cover the key material through its END line (or the rest of the text).
                closing = PRIVATE_KEY_END.search(text, m.end())
                end = closing.end() if closing else len(text)
            spans.append((name, m.start(), end))
    for match in ASSIGNMENT.finditer(text):
        value = match[1]
        if not PLACEHOLDER.match(value) and (re.search(r"[0-9]", value) or re.search(r"[^A-Za-z]", value)):
            spans.append(("credential assignment", match.start(1), match.end(1)))
    result = []
    for span in sorted(spans, key=lambda s: (s[1], -s[2])):
        if not result or span[1] >= result[-1][2]:
            result.append(span)
    return result


def redact(text):
    """(text with each credential replaced by <redacted type='KIND'/>, kinds replaced)."""
    spans = find_secrets(text)
    for kind, start, end in reversed(spans):
        text = text[:start] + f"<redacted type='{kind}'/>" + text[end:]
    return text, [kind for kind, _, _ in spans]


def now():
    return clock.now().isoformat(timespec="microseconds")


def digest(data):
    return hashlib.sha256(data).hexdigest() if data is not None else None


def canonical_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def read_json(path, default=None):
    try:
        value = json.loads(retry_sharing(lambda: Path(path).read_text(encoding="utf-8-sig")))
    except FileNotFoundError:
        return default
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Invalid or unreadable configuration preserved: {path}") from exc
    return value


@contextmanager
def store_lock(root, allow_retired=False, timeout=None):
    root = Path(root).resolve()
    key = fold(root)
    held = getattr(_locks, "held", set())
    if key in held:
        yield
        return
    with file_lock(root / ".store.lock", timeout=LOCK_TIMEOUT if timeout is None else timeout):
        from .storage import check_root
        if not allow_retired:
            check_root(root)
        _locks.held = held | {key}
        try:
            yield
        finally:
            _locks.held = held


from .paths import is_link_or_junction


def confined(root, relative):
    root = Path(root).resolve()
    rel = Path(relative)
    if rel.is_absolute() or ".." in rel.parts:
        raise ValueError("Path must be relative and confined to the store")
    path = root / rel
    cursor = path
    while cursor != root:
        if is_link_or_junction(cursor):
            raise ValueError("Symbolic links are not allowed in the store")
        cursor = cursor.parent
    path.resolve().relative_to(root)
    return path


def parse(path):
    try:
        data = retry_sharing(lambda: Path(path).read_bytes())
        raw = data.decode("utf-8-sig")
    except (OSError, UnicodeError):
        return None
    note = parse_text(raw, path)
    if note is not None:
        # Revisions are compared with exact file bytes in transactions, BOM included.
        note["revision"] = digest(data)
    return note


TEXT_KEYS = ("title", "context")


def _scalar(value):
    """Plain YAML scalar: strip one layer of quotes, undoing YAML's '' escape."""
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] == "'":
        return value[1:-1].replace("''", "'")
    if len(value) >= 2 and value[0] == value[-1] == '"':
        return value[1:-1]
    return value


def parse_text(raw, path=""):
    original = raw
    # Editors on Windows (and git autocrlf) may rewrite line endings; the note is the same.
    raw = raw.lstrip("\ufeff").replace("\r\n", "\n")
    match = re.match(r"\A---[ \t]*\n(.*?)\n---[ \t]*\n(.*)\Z", raw, re.S)
    if not match:
        return None
    meta = {}
    block_key = None
    block_keys = set()
    for line in match[1].split('\n'):
        # YAML block lists ("key:" then "  - item") as written by Obsidian's property editor.
        if block_key and line.lstrip().startswith("- "):
            item = line.lstrip()[2:].strip()
            try:meta[block_key].append(json.loads(item) if item[:1] == '"' else _scalar(item))
            except json.JSONDecodeError:meta[block_key].append(_scalar(item))
            continue
        block_key = None
        if line.endswith(":") and " " not in line.strip():
            block_key = line.strip()[:-1]
            block_keys.add(block_key)
            meta[block_key] = []
            continue
        if ": " not in line:
            continue
        key, value = line.split(": ", 1)
        try:
            meta[key] = json.loads(value)
        except json.JSONDecodeError:
            # Accept the scalar/list subset used in note frontmatter.
            value = value.strip()
            if value.startswith("[") and value.endswith("]"):
                meta[key] = [_scalar(x) for x in value[1:-1].split(",") if x.strip()]
            else:
                meta[key] = _scalar(value)
        if key in TEXT_KEYS and meta[key] is not None and not isinstance(meta[key], str):
            # "title: 2024" or "title: true" is still a title.
            meta[key] = value.strip()
    for key in block_keys:
        if meta.get(key) == [] and key != "tags":
            meta[key] = ""
    if not isinstance(meta.get("title"), str):
        return None
    if meta.get('schema_version', 1) == 3:
        # Prefix is a derived read/search field, never a second canonical value.
        if 'prefix' in meta:
            return None
        from .note_types import prefix_for
        try:meta['prefix'] = prefix_for(meta.get('type'), legacy=True, root='any')
        except ValueError:return None
    from .note_format import strip_title
    # The "# Title" heading (earlier "# 🎯 Title") is derived from the title property; it is never part of the body.
    body = strip_title(match[2], heading=True)
    meta.update(body=body, path=str(path), digest=digest(body.encode()), revision=digest(original.encode()))
    return meta


# Frontmatter order: the properties a person reads first, then bookkeeping.
FRONT_KEYS = ("title", "type", "status", "tags", "context", "files", "commands", "sources")
SYSTEM_KEYS = ("id", "domain", "created", "updated", "review_by", "confirmed", "supersedes", "superseded_by", "schema_version", "capture_key", "origin", "repo", "branch", "file_hashes", "checked", "pinned", "rule", "distinct_from", "last_retirement")
MAX_FILES = 30
# A rule (`rule: true`) is a policy or preference note that every SessionStart shows in full.
RULE_TYPES = ("policy", "preference")


def rule_type_error(note_type):
    """The refusal for `rule` on another type; the `rule_type:` prefix gives cli.next_step its hint."""
    return f"rule_type: only policy and preference notes can be rules, and this note is {note_type or 'knowledge'}"


def clean_files(value):
    """The `files` property as a list of forward-slash paths (Obsidian may store one path as text)."""
    if value in (None, ""):
        return []
    items = [value] if isinstance(value, str) else value
    if not isinstance(items, list):
        raise ValueError("files must be a list of paths")
    result = []
    for item in items:
        text = str(item).strip().replace("\\", "/")
        if text.startswith("./"):
            text = text[2:]
        if not text:
            continue
        if len(text) > 300 or "\n" in text:
            raise ValueError("files entries must be single paths of at most 300 characters")
        result.append(text)
    return list(dict.fromkeys(result))[:MAX_FILES]


def clean_commands(value):
    """The `commands` property as a list of single-line command strings, at most MAX_COMMANDS of MAX_CHARS each."""
    from .commands import MAX_COMMANDS, MAX_CHARS
    if value in (None, ""):
        return []
    items = [value] if isinstance(value, str) else value
    if not isinstance(items, list) or any(not isinstance(item, str) for item in items):
        raise ValueError("commands must be a list of strings")
    result = list(dict.fromkeys(" ".join(item.split()) for item in items if item.strip()))
    if len(result) > MAX_COMMANDS or any(len(item) > MAX_CHARS for item in result):
        raise ValueError(f"commands holds at most {MAX_COMMANDS} commands of {MAX_CHARS} characters each")
    return result


MAX_SOURCES = 20
SHA256 = re.compile(r"[0-9a-f]{64}")


def check_sources(value, limit=MAX_SOURCES, name="sources"):
    """The `sources` property (or `file_hashes`, which has the same shape) must be a list of at most `limit` {path, sha256} objects (path text of at most 300 characters, sha256 64 hex digits)."""
    if not isinstance(value, list) or len(value) > limit:
        raise ValueError(f"{name} must be a list of at most {limit} {{path, sha256}} objects")
    for item in value:
        if (not isinstance(item, dict) or set(item) != {"path", "sha256"} or not isinstance(item["path"], str) or not item["path"].strip()
                or len(item["path"]) > 300 or "\n" in item["path"] or not isinstance(item["sha256"], str) or not SHA256.fullmatch(item["sha256"])):
            raise ValueError(f"{name} entries are {{path (text of at most 300 characters), sha256 (64 hex digits)}}")


RETIREMENT_ACTIONS = ("archive", "supersede", "resolve")
RETIREMENT_ACTORS = ("agent", "plan", "vault", "auto_resolve", "maintenance")


def check_retirement(value):
    """The system-managed `last_retirement` object: the most recent retirement of the note, kept after a restore."""
    if not isinstance(value, dict) or value.get("version") != 1 or type(value.get("version")) is not int:
        raise ValueError("last_retirement must be an object with version 1")
    if value.get("action") not in RETIREMENT_ACTIONS or value.get("actor") not in RETIREMENT_ACTORS:
        raise ValueError(f"last_retirement action is one of {', '.join(RETIREMENT_ACTIONS)} and actor one of {', '.join(RETIREMENT_ACTORS)}")
    known = {"version", "at", "action", "actor", "rule", "reason", "run_id", "operation_id", "successor", "evidence", "restored_at", "restored_by"}
    if set(value) - known:
        raise ValueError("last_retirement has unknown fields: " + ", ".join(sorted(set(value) - known)))
    for key in ("at", "restored_at"):
        if key == "at" or value.get(key) is not None:
            try:
                parse_iso(value[key])
            except (KeyError, TypeError, ValueError):
                raise ValueError(f"last_retirement {key} must be an ISO timestamp") from None
    for key in ("rule", "run_id", "operation_id", "successor", "restored_by"):
        if value.get(key) is not None and (not isinstance(value[key], str) or len(value[key]) > 200):
            raise ValueError(f"last_retirement {key} must be text of at most 200 characters")
    if value.get("reason") is not None and (not isinstance(value["reason"], str) or len(value["reason"]) > 500):
        raise ValueError("last_retirement reason must be text of at most 500 characters")
    evidence = value.get("evidence") or []
    if not isinstance(evidence, list) or len(evidence) > 8:
        raise ValueError("last_retirement evidence is a list of at most 8 entries")
    for item in evidence:
        shape = {"note": ("ref", "revision"), "file": ("path", "sha256")}.get(item.get("kind") if isinstance(item, dict) else None)
        if not shape or set(item) != {"kind", *shape} or not isinstance(item[shape[0]], str) or not item[shape[0]].strip() or len(item[shape[0]]) > 300 or not isinstance(item[shape[1]], str) or not SHA256.fullmatch(item[shape[1]]):
            raise ValueError("last_retirement evidence entries are {kind note, ref, revision} or {kind file, path, sha256} with a 64-digit hash")


DISTINCT_MAX = 20
DISTINCT_BY = ("maintenance", "user")


def check_distinct(value):
    """The `distinct_from` property: at most DISTINCT_MAX {ref (domain:full-id), why (8-200 characters), by (maintenance or user), at} pairs the note was judged not to replace."""
    if not isinstance(value, list) or len(value) > DISTINCT_MAX:
        raise ValueError(f"distinct_from must be a list of at most {DISTINCT_MAX} {{ref, why, by, at}} objects")
    for item in value:
        if (not isinstance(item, dict) or set(item) != {"ref", "why", "by", "at"} or not isinstance(item["ref"], str) or not re.fullmatch(r"[^:\s]+:[^:\s]+", item["ref"])
                or not isinstance(item["why"], str) or not 8 <= len(item["why"].strip()) <= 200 or "\n" in item["why"] or item["by"] not in DISTINCT_BY):
            raise ValueError("distinct_from entries are {ref domain:<full note id>, why (one line of 8 to 200 characters), by maintenance or user, at ISO timestamp}")
        try:
            parse_iso(item["at"])
        except (TypeError, ValueError):
            raise ValueError("distinct_from at must be an ISO timestamp") from None


def clean_sources(value):
    """The `sources` property as a validated list, one entry per path (a later entry replaces an earlier one), forward slashes."""
    if value in (None, ""):
        return []
    if isinstance(value, list):
        value = [dict(item, path=item["path"].strip().replace("\\", "/")) if isinstance(item, dict) and isinstance(item.get("path"), str) else item for item in value]
    check_sources(value)
    return list({item["path"]: {"path": item["path"], "sha256": item["sha256"]} for item in value}.values())


def serialize(note):
    from .note_format import format_body, TITLE_MARK
    meta = {k: v for k, v in note.items() if k not in {"body", "path", "digest", "revision"}}
    meta["schema_version"] = note.get('schema_version', 2)
    if meta['schema_version'] == 3:
        from .note_types import prefix_for
        prefix_for(meta.get('type'), legacy=True, root='any')
        meta.pop('prefix', None)
    body = format_body(note["body"])
    meta.pop("sha256", None)
    ordered = {k: meta.pop(k) for k in FRONT_KEYS + SYSTEM_KEYS if k in meta}
    ordered.update(meta)
    ordered["sha256"] = digest(body.encode())
    title = " ".join(str(note.get("title", "")).split())
    front = "\n".join(f"{k}: {json.dumps(v, ensure_ascii=False)}" for k, v in ordered.items())
    return "---\n" + front + "\n---\n\n" + TITLE_MARK + title + "\n\n" + body + "\n"


# Parsed notes this process has already read, per canonical directory: {directory: {path: (mtime_ns, size, note)}}.
# One command scans a domain several times (search, duplicate checks, the index rebuild, session context), and
# the long-lived MCP server scans it on every call; re-reading and re-hashing every file each time made
# latency grow with the store. A file is re-read whenever its size or modification time differs.
_PARSED = {}
# A file changed this recently is not remembered: where timestamps are coarse, a second change could look the same.
SETTLE_NS = 2_000_000_000


def _note_files(root, directory):
    """[(path, stat)] for the Markdown files under a canonical directory, in path order.

    Every directory is checked with confined() and every entry for being a symbolic link, which keeps what
    confined() guaranteed per file (no link anywhere between the store root and the note) at one check per
    directory, using the listing's own data for each file."""
    found = []
    pending = [directory]
    while pending:
        current = pending.pop()
        confined(root, current.relative_to(root))
        with os.scandir(current) as entries:
            for entry in entries:
                if entry.is_symlink() or is_link_or_junction(entry.path):
                    raise ValueError("Symbolic links are not allowed in the store")
                if entry.is_dir(follow_symlinks=False):
                    pending.append(Path(entry.path))
                elif os.path.normcase(entry.name).endswith(".md") and not is_os_junk(entry.path):
                    found.append((Path(entry.path), entry.stat(follow_symlinks=False)))
    return sorted(found, key=lambda item: item[0])


def _remembered(directory, files):
    """[(path, note or None)] for these files, parsing only those not already read at this size and time."""
    import copy, time
    known = _PARSED.get(str(directory), {})
    current = {}
    notes = []
    for path, stat in files:
        key = str(path)
        hit = known.get(key)
        if hit and hit[0] == stat.st_mtime_ns and hit[1] == stat.st_size:
            current[key] = hit
            note = hit[2]
        else:
            note = parse(path)
            if time.time_ns() - stat.st_mtime_ns > SETTLE_NS:
                current[key] = (stat.st_mtime_ns, stat.st_size, note)
        # Callers change the notes they are given (including nested sources/file_hashes), so each gets a deep copy.
        notes.append((path, copy.deepcopy(note) if note is not None else None))
    _PARSED[str(directory)] = current
    return notes


def _scan(domain, root=None, retired=False):
    """Notes plus problems. A bad file is reported, never allowed to hide or break the domain."""
    from .common import canonical_domain
    root = Path(root or memory_root()).resolve()
    name = canonical_domain(domain,root)
    result = []
    found = []
    directories = [root / "domains" / name / "notes"]
    if retired:
        directories.append(root / "domains" / name / "archive")
    seen = {}
    for directory in directories:
        if is_link_or_junction(directory):
            raise ValueError("Canonical directory cannot be a symbolic link")
        if not directory.is_dir():
            continue
        # The store-relative path is built only for a problem: one command scans a domain several times (PERF-4).
        rel = lambda p: p.relative_to(root).as_posix()
        for path, note in _remembered(directory, _note_files(root, directory)):
            if note is None:
                found.append({"path": rel(path), "problem": "unreadable frontmatter"})
                continue
            note_id = note.get("id")
            if not isinstance(note_id, str) or not note_id:
                found.append({"path": rel(path), "problem": "missing id"})
                continue
            if note_id in seen:
                found.append({"path": rel(path), "problem": f"duplicate id {note_id} (also {rel(seen[note_id])})"})
                continue
            seen[note_id] = path
            if retired or note.get("status", "active") == "active":
                result.append(note)
    return result, found


def inventory(domain, root=None, retired=False):
    return _scan(domain, root, retired)[0]


def problems(domain, root=None):
    """Canonical files that inventory skipped, for doctor and session start."""
    return _scan(domain, root, True)[1]


def validate(note, domain, root=None, new=False, extra_tags=()):
    if not isinstance(note.get("id"), str) or not note["id"]:
        raise ValueError("Note requires a stable ID")
    if not note.get("title", "").strip() or not note.get("body", "").strip():
        raise ValueError("Note title and body are required")
    if note.get("domain") != domain or not isinstance(note.get("status"), str) or note["status"] not in STATUSES:
        raise ValueError("Invalid domain or lifecycle status")
    if new or note.get('schema_version') == 3:
        from .note_types import prefix_for, takes_actions, check_type
        if new:
            check_type(note.get('type'), Path(root or memory_root()))   # a new note needs a built-in or active custom type
        prefix = prefix_for(note.get('type'), legacy=not new, root=Path(root or memory_root()))
        if note.get('schema_version') != 3 or note.get('prefix') != prefix:
            raise ValueError('Prefix must be derived from type; use capture or migrate --note-types')
        if note.get('status') == 'resolved' and not takes_actions(note['type'], Path(root or memory_root())):
            raise ValueError('Only plan, bug and risk notes, and custom types that take action items, may have resolved status')
        if note.get('path'):
            from .notes import slug
            expected = f"{prefix} - {slug(note['title'])}-{note['id'][:8]}.md"
            if Path(note['path']).name != expected:
                raise ValueError('Filename must match type and title; use update to rename the note')
    from .note_format import check
    check(note["body"], note.get("type", "knowledge"), root)
    tags = note.get("tags", [])
    if not isinstance(tags, list) or any(not isinstance(t, str) for t in tags):
        raise ValueError("Tags must be a string list")
    if "files" in note and (not isinstance(note["files"], list) or any(not isinstance(f, str) for f in note["files"])):
        raise ValueError("files must be a list of paths")
    if "sources" in note:
        check_sources(note["sources"])
    if "file_hashes" in note:
        check_sources(note["file_hashes"], MAX_FILES, "file_hashes")
    if "checked" in note:
        try:
            parse_iso(note["checked"])
        except (TypeError, ValueError):
            raise ValueError("checked must be an ISO timestamp") from None
    if "pinned" in note and not isinstance(note["pinned"], bool):
        raise ValueError("pinned must be true or false")
    if "rule" in note:
        if not isinstance(note["rule"], bool):
            raise ValueError("rule must be true or false")
        if note["rule"] and note.get("type") not in RULE_TYPES:
            raise ValueError(rule_type_error(note.get("type")))
    if "distinct_from" in note:
        check_distinct(note["distinct_from"])
    if "last_retirement" in note:
        check_retirement(note["last_retirement"])
    if "repo" in note and not isinstance(note["repo"], str):
        raise ValueError("repo must be text (the git identity of the folder a map or brief is about)")
    if "branch" in note:
        from .branches import valid_name
        branch = note["branch"]
        if (not isinstance(branch, dict) or set(branch) - {"repo", "name", "head"} or not isinstance(branch.get("repo"), str) or not branch["repo"] or len(branch["repo"]) > 300
                or not valid_name(branch.get("name")) or ("head" in branch and not (isinstance(branch["head"], str) and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", branch["head"])))):
            raise ValueError('branch must be {"repo": identity, "name": branch name, "head": optional commit id}')
    if "commands" in note:
        from .commands import MAX_COMMANDS, MAX_CHARS
        if not isinstance(note["commands"], list) or any(not isinstance(c, str) or not c.strip() or len(c) > MAX_CHARS for c in note["commands"]) or len(note["commands"]) > MAX_COMMANDS:
            raise ValueError(f"commands must be a list of at most {MAX_COMMANDS} strings of {MAX_CHARS} characters each")
    if "confirmed" in note and (not isinstance(note["confirmed"], list) or any(not isinstance(d, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", d) for d in note["confirmed"])):
        raise ValueError("confirmed must be a list of YYYY-MM-DD dates")
    taxonomy = read_json(Path(root or memory_root()) / "tag_taxonomy.json", {"tags": []})
    known = taxonomy.get("tags", []) if isinstance(taxonomy, dict) else taxonomy
    if isinstance(known, dict):
        known = list(known)
    if known and extra_tags:
        known = list(known) + list(extra_tags)
    if new:
        for required in ("subject", "concern"):
            if not any(t.startswith(required + "/") for t in tags):
                options = sorted(t for t in known if t.startswith(required + "/"))
                raise ValueError(f"Capture requires a registered {required}/ tag; pass --{required}" + (" with one of: " + ", ".join(options) if options else ""))
        if any(t.split("/", 1)[0] not in FACETS or "/" not in t for t in tags):
            raise ValueError("Tags must use subject/, concern/, platform/, technology/, project/, or system/ facets")
    if known and set(tags) - set(known):
        raise ValueError("Unknown tags must be added to the taxonomy first (taxonomy add): " + ", ".join(sorted(set(tags) - set(known))))
    if new and not known:
        raise ValueError("Initialize the controlled taxonomy before capturing notes")
    found = find_secret("\n".join([str(note.get(k) or "") for k in ("title", "body", "context")] + [c for c in note.get("commands") or [] if isinstance(c, str)] + [str((note.get("last_retirement") or {}).get("reason") or "")]
                        + [str(e.get("why") or "") for e in note.get("distinct_from") or [] if isinstance(e, dict)]))
    if found:
        raise ValueError(f"Potential credential detected ({found[0]} at character {found[1]}); remove it, replace it with a placeholder such as <REDACTED>, or pass --redact")
    if note.get("status") == "superseded" and not note.get("superseded_by"):
        raise ValueError("Supersession requires a successor note ID")


def _bytes(path):
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def _encode(data):
    return base64.b64encode(data).decode() if data is not None else None


def _decode(data):
    return base64.b64decode(data) if data is not None else None


def _write(path, data):
    if data is None:
        if path.exists():
            retry_sharing(path.unlink)
    else:
        # Canonical/configuration files are UTF-8. Atomic write fsyncs first.
        mode = path.stat().st_mode & 0o777 if path.exists() else 0o600
        atomic_write(path, data.decode("utf-8"))
        os.chmod(path, mode)


def _distinct_entries(root, old, new):
    """True when the two paths differ in a part their folder lists under both spellings: two real entries (Linux hard
    links), not one name spelled two ways, so a rename between them would do nothing."""
    base = Path(root)
    for a, b in zip(Path(old).parts, Path(new).parts):
        if a != b:
            listed = set(os.listdir(base))
            if a in listed and b in listed:
                return True
        base = base / b
    return False


def _fold_case_renames(root, changes, expected):
    """(changes, expected, renames) with each "delete Note.md + write note.md" pair that names ONE file reduced
    to the write. On a case-insensitive filesystem the two spellings are the same file, so writing the new text
    and then deleting the old name would delete the note. renames lists (old, new) so the file can take the new
    spelling; the old name's expected revision carries over to the new one."""
    changes = dict(changes)
    expected = dict(expected) if expected is not None else None
    renames = []
    for old in [rel for rel, content in changes.items() if content is None]:
        for new in [rel for rel, content in changes.items() if content is not None]:
            if str(old) == str(new) or not same_name(old, new):
                continue
            try:
                same = os.path.samefile(root / old, root / new) and not _distinct_entries(root, old, new)
            except OSError:
                same = False
            if same:
                del changes[old]
                renames.append((old, new))
                if expected is not None and str(old) in expected:
                    expected.setdefault(str(new), expected.pop(str(old)))
                break
    return changes, expected, renames


def os_user():
    """The operating system login name of whoever runs this process, or None when it cannot be told. Never an email address or git identity."""
    try:
        return getpass.getuser() or None
    except Exception:
        return None


def transaction(root, changes, kind, expected=None, operation_id=None, skip_unchanged=False, meta=None, modes=None):
    """Durable intent precedes every write. Recovery accepts only known states.

    modes (POSIX): {path: mode} for files this write gives a mode other than the one _write keeps (undo restores a file's
    earlier mode). Each written file's resulting mode is journaled as after_mode, so undo can see a later chmod.

    skip_unchanged (derived files only): leave out files that already hold these exact bytes, and
    write no journal at all when nothing is left, so a sync that changed nothing leaves no trace.
    meta: a small JSON object kept in the journal (document folder operations record their domain and folder id)."""
    root = Path(root).resolve()
    operation_id = operation_id or uuid.uuid4().hex
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", operation_id):
        raise ValueError("Invalid operation ID")
    journal_path = root / ".operations" / operation_id / "journal.json"
    with store_lock(root):
        changes, expected, renames = _fold_case_renames(root, changes, expected)
        if journal_path.exists():
            journal = read_json(journal_path)
            if journal["kind"] != kind:
                raise ValueError("Idempotency identity is already in use")
            requested = {str(Path(k).as_posix()): digest(v.encode() if isinstance(v, str) else v) for k, v in changes.items()}
            if requested != {e["path"]: e["after_hash"] for e in journal["effects"]}:
                raise ValueError("Idempotency payload differs")
            return recover(root, operation_id, "forward")
        rolled = roll_forward_pending(root)
        effects = []
        for rel, content in sorted(changes.items()):
            path = confined(root, rel)
            before = _bytes(path)
            if expected is not None and str(rel) in expected and digest(before) != expected[str(rel)]:
                raise ValueError(f"Stale revision: {rel}")
            after = content.encode() if isinstance(content, str) else content
            if skip_unchanged and before == after:
                continue
            effect = {"path": str(Path(rel).as_posix()), "before": _encode(before), "after": _encode(after),
                      "before_hash": digest(before), "after_hash": digest(after)}
            if before is not None and os.name != "nt":   # undo recreates a removed file with this mode (the installer compares it)
                effect["before_mode"] = stat.S_IMODE(path.stat().st_mode)   # setgid and sticky too, as the installer records them
            if after is not None and os.name != "nt":
                wanted = (modes or {}).get(str(rel))
                effect["after_mode"] = wanted if wanted is not None else (path.stat().st_mode & 0o777 if before is not None else 0o600)
            effects.append(effect)
        if skip_unchanged and not effects:
            return {"ok": True, "operation_id": None, "state": "unchanged", "kind": kind}
        journal = {"schema": 1, "id": operation_id, "kind": kind, "created": now(), "state": "prepared", "effects": effects}
        if meta:
            journal["meta"] = meta
        # canonical_json sorts keys: "os_user" sorts before "state", so a journal still ends with its state (see _TAIL_STATE).
        user = os_user()
        if user:
            journal["os_user"] = user
        # Marker first: a crash between the two writes leaves a marker with no journal, which roll_forward_pending clears.
        atomic_write(_pending_marker(root, operation_id), "pending\n")
        atomic_write(journal_path, canonical_json(journal))
        for old, new in renames:
            # Same file, new spelling: the content is untouched, so an interruption here loses nothing.
            retry_sharing(lambda: os.rename(root / old, root / new))
        result = recover(root, operation_id, "forward")
        done = [r["operation_id"] for r in rolled if r["ok"] and not r.get("idempotent")]
        warnings = [f"operation {r['operation_id']} could not be rolled forward: {r['error']}; run recover {r['operation_id']} or recover {r['operation_id']} --abandon" for r in rolled if not r["ok"]]
        if done:
            result["recovered"] = done
        if warnings:
            result["warnings"] = warnings
        return result


PENDING = "pending"
PENDING_DIR = ".pending"
# Journals of regenerated vault views and sync bookkeeping. Nothing undoes them, so old ones only take space.
# Journals of note edits (including overlay_capture, overlay_auto_update, overlay_delete) are never pruned.
BOOKKEEPING_KINDS = frozenset({"overlay_sync", "overlay_state", "overlay_views"})
IMMEDIATE_PRUNE_KINDS = frozenset({"overlay_state"})


def _pending_marker(root, operation_id):
    return Path(root) / ".operations" / PENDING_DIR / operation_id


def _clear_pending(root, operation_id):
    for marker in (_pending_marker(root, operation_id), Path(root) / ".operations" / operation_id / PENDING):
        if marker.exists():
            retry_sharing(marker.unlink)


FINAL_STATES = frozenset({"committed", "rolled_back", "abandoned"})
# canonical_json sorts keys, and "state" sorts last, so a journal ends with its state.
_TAIL_STATE = re.compile(rb'"state":"([a-z_]+)"\}\s*$')


def journal_state(path):
    """Read a journal's state quickly from its last 64 bytes, falling back to full JSON parsing."""
    with Path(path).open("rb") as handle:
        handle.seek(0, os.SEEK_END)
        handle.seek(max(0, handle.tell() - 64))
        match = _TAIL_STATE.search(handle.read())
    return match[1].decode() if match else read_json(path)["state"]


def unfinished_operations(root):
    """(IDs of operations that never reached a final state, IDs whose journal cannot be read).

    Only the last bytes of each journal are read. A store keeps every note-edit journal, with the notes'
    before and after text inside, so parsing them all made each health check slower with every write."""
    pending, unreadable = [], []
    ops_dir = Path(root) / ".operations"
    if not ops_dir.is_dir():
        return pending, unreadable
    try:
        entries = sorted((e.name, e.path) for e in os.scandir(ops_dir) if e.name != PENDING_DIR and e.is_dir(follow_symlinks=False))
    except OSError:
        return pending, unreadable
    for op_id, folder in entries:
        path = Path(folder) / "journal.json"
        if not path.is_file():
            continue
        try:
            state = journal_state(path)
        except (OSError, ValueError, KeyError, TypeError):
            unreadable.append(op_id)
            continue
        if state not in FINAL_STATES:
            pending.append(op_id)
    return pending, unreadable


def _pruneable_journal(journal_path, cutoff, kinds):
    folder = journal_path.parent
    if (folder / PENDING).exists() or (folder.parent / PENDING_DIR / folder.name).exists():
        return False
    try:
        value = read_json(journal_path, None)
    except ValueError:
        return False
    if not isinstance(value, dict) or value.get("kind") not in kinds or value.get("state") != "committed":
        return False
    if value.get("kind") in IMMEDIATE_PRUNE_KINDS:
        return True
    try:
        created = parse_iso(str(value.get("created")))
    except ValueError:
        return False
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    return created < cutoff


def prune_journals(root, days=14, kinds=BOOKKEEPING_KINDS):
    """Delete committed journals of the given kinds older than `days` (and legacy overlay_state immediately); returns how many were removed."""
    from datetime import timedelta
    import shutil
    root = Path(root).resolve()
    ops_dir = root / ".operations"
    if not ops_dir.is_dir():
        return 0
    cutoff = clock.now() - timedelta(days=days)
    # Scan without store_lock so a large .operations/ folder never stalls hooks; lock only per candidate deletion.
    candidates = []
    try:
        entries = sorted((e.name, e.path) for e in os.scandir(ops_dir) if e.name != PENDING_DIR and e.is_dir(follow_symlinks=False))
    except OSError:
        return 0
    for _, folder in entries:
        journal_path = Path(folder) / "journal.json"
        if journal_path.is_file() and _pruneable_journal(journal_path, cutoff, kinds):
            candidates.append(journal_path)
    removed = 0
    for journal_path in candidates:
        with store_lock(root):
            if not _pruneable_journal(journal_path, cutoff, kinds):
                continue
            shutil.rmtree(journal_path.parent, ignore_errors=True)
            removed += 1
    return removed


def _plan_file(path, require_plan):
    """True for a plan file this package wrote before plans were removed (2026-11-26). require_plan: also check its shape and digest,
    for a folder this store does not own (a harness home)."""
    if not re.fullmatch("[a-f0-9]{32}", path.stem):
        return False
    if not require_plan:
        return True
    try:
        value = read_json(path, None)
        return (isinstance(value, dict) and value.get("id") == path.stem and isinstance(value.get("kind"), str) and isinstance(value.get("changes"), dict)
                and isinstance(value.get("digest"), str)
                and value["digest"] == hashlib.sha256(canonical_json({k: v for k, v in value.items() if k != "digest"}).encode()).hexdigest())
    except (UnicodeEncodeError, TypeError, ValueError, AttributeError):
        return False   # unreadable or an odd value: not a plan we wrote; keep it


def remove_leftover_plans(root, require_plan=False):
    """Delete the plan files (and the attachment folders older plans staged) that releases before 2026-11-26 left in `.plans/`,
    then the folder once it is empty. Nothing reads them any more. Returns the count removed."""
    import shutil
    folder = Path(root).resolve() / ".plans"
    if not folder.is_dir():
        return 0
    removed = 0
    for path in sorted(folder.glob("*.json")):
        if _plan_file(path, require_plan):
            path.unlink(missing_ok=True)
            shutil.rmtree(path.with_suffix(""), ignore_errors=True)
            removed += 1
    try:
        folder.rmdir()
    except OSError:
        pass   # something else is still in it
    return removed


def roll_forward_pending(root):
    """Finish operations a crashed or interrupted process left half-applied.

    Pending markers live in .operations/.pending/<operation_id>, so this is O(pending) instead of
    scanning every historical journal folder. On a store created before .pending/ existed, runs one
    legacy scan of .operations/*/pending and creates .operations/.pending/."""
    root = Path(root)
    ops_dir = root / ".operations"
    if not ops_dir.is_dir():
        return []
    pending_dir = ops_dir / PENDING_DIR
    pending_ids = []
    if pending_dir.is_dir():
        try:
            pending_ids = sorted(e.name for e in os.scandir(pending_dir) if e.is_file(follow_symlinks=False))
        except OSError:
            pending_ids = []
    else:
        # One-time migration from legacy .operations/*/pending layout.
        # Populate a staging directory with all legacy pending markers and rename it into .pending/
        # atomically so a crash or conflict during recovery never hides unrecovered legacy journals.
        try:
            import shutil
            for e in os.scandir(ops_dir):
                if e.name not in (PENDING_DIR, PENDING_DIR + ".migrating") and e.is_dir(follow_symlinks=False) and (Path(e.path) / PENDING).exists():
                    pending_ids.append(e.name)
            pending_ids.sort()
            staging_dir = ops_dir / (PENDING_DIR + ".migrating")
            if staging_dir.exists():
                shutil.rmtree(staging_dir, ignore_errors=True)
            staging_dir.mkdir(exist_ok=True)
            for op_id in pending_ids:
                atomic_write(staging_dir / op_id, "")
            try:
                os.rename(staging_dir, pending_dir)
            except OSError:
                shutil.rmtree(staging_dir, ignore_errors=True)
                if pending_dir.is_dir():
                    for op_id in pending_ids:
                        atomic_write(pending_dir / op_id, "")
        except OSError:
            pass
    results = []
    for operation_id in pending_ids:
        op_dir = ops_dir / operation_id
        journal_path = op_dir / "journal.json"
        try:
            if not journal_path.exists():
                # No journal: nothing was applied. Remove any empty folder and marker.
                import shutil
                _clear_pending(root, operation_id)
                if op_dir.is_dir():
                    shutil.rmtree(op_dir, ignore_errors=True)
                continue
            journal = read_json(journal_path)  # a damaged journal is reported below, not raised: it must not block every write
            if not isinstance(journal, dict) or not isinstance(journal.get("effects"), list) or not isinstance(journal.get("state"), str):
                # A journal that is there but damaged keeps its folder.
                results.append({"ok": False, "operation_id": operation_id, "error": f"corrupt_journal {operation_id}: see docs/RECOVERY.md"})
                continue
            if journal.get("state") in {"rolled_back", "abandoned"}:
                _clear_pending(root, operation_id)  # a reversed journal has nothing to finish
                continue
            results.append(recover(root, operation_id, "forward"))
        except ValueError as exc:
            results.append({"ok": False, "operation_id": operation_id, "error": str(exc)})
    return results


def abandon(root, operation_id):
    """Stop treating an operation as pending without touching any note file."""
    root = Path(root).resolve()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", operation_id):
        raise ValueError("Invalid operation ID")
    journal_path = root / ".operations" / operation_id / "journal.json"
    with store_lock(root):
        journal = read_json(journal_path)
        if not journal:
            raise ValueError("Operation is unavailable")
        if journal["state"] in {"committed", "rolled_back"}:
            raise ValueError(f"Operation is already {journal['state']}")
        journal["state"] = "abandoned"
        journal["completed"] = now()
        atomic_write(journal_path, canonical_json(journal))
        _clear_pending(root, operation_id)
        return {"ok": True, "operation_id": operation_id, "state": "abandoned",
                "files": [effect["path"] for effect in journal["effects"]]}


def journal_problem(journal):
    """Why a journal cannot be replayed (not the shape commit writes, or content that does not match its hash), or None."""
    effects = journal.get("effects") if isinstance(journal, dict) else None
    if not isinstance(effects, list) or not isinstance(journal.get("state"), str) or not isinstance(journal.get("kind"), str):
        return "malformed journal"
    for effect in effects:
        if not isinstance(effect, dict) or not isinstance(effect.get("path"), str) \
                or any(key not in effect for key in ("before", "after", "before_hash", "after_hash")) \
                or any(effect.get(key) is not None and type(effect[key]) is not int for key in ("before_mode", "after_mode")):   # older journals have no modes
            return "malformed journal effect"
        for side in ("before", "after"):
            if effect[side] is not None and not isinstance(effect[side], str):
                return "malformed journal effect"
            try:
                if digest(_decode(effect[side])) != effect[side + "_hash"]:
                    return "journal content failed integrity validation"
            except ValueError:
                return "journal content failed integrity validation"
    return None


def recover(root, operation_id, direction="forward"):
    root = Path(root).resolve()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", operation_id):
        raise ValueError("Invalid operation ID")
    journal_path = root / ".operations" / operation_id / "journal.json"
    with store_lock(root):
        journal = read_json(journal_path)
        if not journal:
            raise ValueError("Operation is unavailable")
        desired = "after" if direction == "forward" else "before"
        final_state = "committed" if direction == "forward" else "rolled_back"
        if isinstance(journal, dict) and journal.get("state") == final_state:   # before the content check: a finished operation replays nothing
            _clear_pending(root, operation_id)
            return {"ok": True, "operation_id": operation_id, "state": final_state, "idempotent": True}
        problem = journal_problem(journal)
        if problem:
            raise ValueError(f"corrupt_journal {operation_id}: {problem}; see docs/RECOVERY.md")
        if journal["state"] == "abandoned":
            raise ValueError("Operation was abandoned")
        if journal["state"] == "committed":
            raise ValueError(f"Operation {operation_id} is committed; reverse it with undo {operation_id}")
        if journal["state"] == "rolled_back":
            raise ValueError(f"Operation {operation_id} was rolled back")
        # Validate ALL resources before changing ANY resource.
        for effect in journal["effects"]:
            path = confined(root, effect["path"])
            current = digest(_bytes(path))
            if current not in {effect["before_hash"], effect["after_hash"]}:
                raise ValueError(f"Recovery conflicts with a user edit: {effect['path']}")
        journal["state"] = "applying" if direction == "forward" else "rolling_back"
        atomic_write(journal_path, canonical_json(journal))
        effects = journal["effects"] if direction == "forward" else list(reversed(journal["effects"]))
        # Write new files before removing old ones: an interrupted rename then leaves a
        # duplicate (reported, recoverable) rather than a note that has vanished.
        effects = sorted(effects, key=lambda effect: effect[desired + "_hash"] is None)
        for effect in effects:
            path = confined(root, effect["path"])
            if digest(_bytes(path)) != effect[desired + "_hash"]:
                _write(path, _decode(effect[desired]))
            # A journaled mode (undo restores a file's earlier one) is applied here too, so a rerun after a stop applies it.
            mode = effect.get(desired + "_mode") if effect[desired] is not None else None
            if mode is not None and stat.S_IMODE(path.stat().st_mode) != mode:
                os.chmod(path, mode)
        from .note_folders import prune
        for effect in effects:   # a note folder this write emptied goes with its last note
            if effect[desired] is None:
                prune(root, effect["path"])
        journal["state"] = final_state
        journal["completed"] = now()
        atomic_write(journal_path, canonical_json(journal))
        _clear_pending(root, operation_id)
        return {"ok": True, "operation_id": operation_id, "state": final_state, "idempotent": False}


def _tag_text(tags):
    """A note's tags for INDEX.md; malformed tags (null, a string, numbers) still list, so one damaged note cannot stop a rebuild."""
    return ', '.join(str(t) for t in tags) if isinstance(tags, list) else str(tags or '')


def reconcile(domain, root=None, sync_overlay=True, skipped=None, full=False):
    """Rebuild a domain's derived state after a write: INDEX.md and ARCHIVE.md, the search index (only the changed notes'
    rows unless full), the Obsidian overlay (in a background worker when background work is allowed) and note views."""
    from .search import rebuild_index, update_index
    root = Path(root or memory_root()).resolve()
    with store_lock(root):
        all_notes = inventory(domain, root, retired=True)
        directory = root / "domains" / domain
        for retired, name in ((False, "INDEX.md"), (True, "ARCHIVE.md")):
            selected = [n for n in all_notes if (n.get("status", "active") != "active") == retired]
            text = f"# {'Retired' if retired else 'Active'} Memory\n\n"
            text += "\n".join(f"- [{n['title']}]({Path(n['path']).relative_to(directory).as_posix()}) — {_tag_text(n.get('tags'))}" for n in selected) + "\n"
            atomic_write(directory / name, text)
        (rebuild_index if full else update_index)(domain, root, skipped)
        atomic_write(directory / ".derived-dirty", "clean\n")
        state = read_json(directory / "sync-state.json", {})
        if sync_overlay and state.get("vault"):
            from .sync import build_overlay, is_managed, schedule_overlay
            if is_managed(state["vault"]) and not schedule_overlay(domain, root):
                build_overlay(domain, Path(state["vault"]), root, trigger="memory change")
        # Note views (HTML dashboards): derived from the notes, so every write path that reconciles keeps them current.
        # refresh never raises, and costs one stat when the store has no views.
        from . import views
        views.refresh(domain, root)
    # Hookless mode's context files (core/hookless.py), outside the lock: rendering reads the store like a session start does.
    # refresh never raises, and costs one stat when hookless mode is off.
    from . import hookless
    hookless.refresh(domain, root)

