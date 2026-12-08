"""Build the documentation site (GitHub Pages) with Zensical.

    python scripts/build_docs.py              # build/website/docs/, then build/website/site/
    python scripts/build_docs.py --no-build   # write build/website/docs/ only

website/ holds the hand-written guide, the site config and the theme. The reference docs at the
repository root are copied in under reference/ as they are. Every relative link is resolved against
the file it came from: a target that is part of the site stays a relative link, an image it points
at is copied in, and anything else becomes a GitHub URL at the release tag (GITHUB_REF_NAME on a tag
run, otherwise main). `zensical build --strict` then fails on any broken link.

Zensical is a docs-only dependency (website/requirements.txt); the store and hooks never import it.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path, PurePosixPath
import posixpath
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
WEBSITE = ROOT / "website"
SOURCE = ROOT / "build" / "website"
DOCS = SOURCE / "docs"
REPO_URL = "https://github.com/tyler59simon/agentic-living-memory"
IMAGE_SUFFIXES = {".png", ".svg", ".jpg", ".jpeg", ".gif", ".webp"}

# Reference docs copied onto the site: repository file -> site page under reference/.
REFERENCE = {
    "docs/SCRIPT_REFERENCE.md": "command-line.md",
    "docs/PROTOCOL.md": "protocol.md",
    "docs/NOTE_TYPES.md": "note-types.md",
    "docs/WRITING.md": "writing.md",
    "docs/TAGGING.md": "tagging.md",
    "docs/INSTALLATION.md": "installation.md",
    "docs/INTEGRATION.md": "integration.md",
    "docs/ARCHITECTURE.md": "architecture.md",
    "docs/DOCUMENT_FOLDERS.md": "document-folders.md",
    "docs/OBSIDIAN.md": "obsidian.md",
    "docs/MAINTENANCE.md": "maintenance.md",
    "docs/NOTE_MAINTENANCE.md": "note-maintenance.md",
    "docs/RECOVERY.md": "recovery.md",
    "docs/VALIDATION.md": "validation.md",
    "SECURITY.md": "security.md",
    "CONTRIBUTING.md": "contributing.md",
    "CHANGELOG.md": "changelog.md",
}
# Files the site serves besides the pages: website folder -> site folder.
STATIC = ("stylesheets", "fonts", "javascripts", "images")
# ALM's own copy of Mermaid, so diagrams render without a request to a CDN.
MERMAID = (("assets/mermaid-12.3.0.min.js", "javascripts/mermaid.min.js"),
           ("assets/LICENSE-mermaid.txt", "javascripts/LICENSE-mermaid.txt"))

LINK = re.compile(r"(\]\()(<[^>]+>|[^)\s]+)")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")


def git_ref() -> str:
    """The tag a release run builds from, otherwise main."""
    if os.environ.get("GITHUB_REF_TYPE") == "tag" and os.environ.get("GITHUB_REF_NAME"):
        return os.environ["GITHUB_REF_NAME"]
    return "main"


class Site:
    """Pages and copied files, keyed by site path, with the repository path each came from."""

    def __init__(self, ref: str):
        self.ref = ref
        self.pages: dict[str, tuple[str, str]] = {}  # site path -> (repo path, text)
        self.by_repo: dict[str, str] = {}  # repo path -> site path
        self.assets: dict[str, Path] = {}  # site path -> file to copy

    def page(self, site_path: str, text: str, repo_path: str) -> None:
        self.pages[site_path] = (repo_path, text)
        self.by_repo[repo_path] = site_path

    def github(self, repo_path: str) -> str:
        kind = "tree" if (ROOT / repo_path).is_dir() else "blob"
        return f"{REPO_URL}/{kind}/{self.ref}/{repo_path}"

    def on_site(self, resolved: str) -> str | None:
        """The site path of a repository file, copying an image in when a page links to it;
        None when the file is not part of the site."""
        found = self.by_repo.get(resolved)
        if found is None and (ROOT / resolved).is_file() and PurePosixPath(resolved).suffix.lower() in IMAGE_SUFFIXES:
            found = "images/" + resolved.replace("/", "-")
            self.assets[found] = ROOT / resolved
        return found

    def resolve(self, target: str, repo_path: str, site_path: str) -> str:
        """The link to write for `target`, found in `repo_path`, on page `site_path`."""
        bare = target[1:-1] if target.startswith("<") else target
        here = posixpath.dirname(site_path) or "."
        # A link to this repository's main branch opens the site's copy when there is one.
        for prefix in (f"{REPO_URL}/blob/main/", f"{REPO_URL}/tree/main/"):
            if bare.startswith(prefix):
                path, _, anchor = bare[len(prefix):].partition("#")
                path = path.rstrip("/")
                anchor = f"#{anchor}" if anchor else ""
                found = self.on_site(path)
                if found is not None:
                    return posixpath.relpath(found, here) + anchor
                return self.github(path) + anchor if (ROOT / path).exists() else target
        if re.match(r"^[a-z][a-z0-9+.-]*:", bare) or bare.startswith(("#", "/")):
            return target
        path, _, anchor = bare.partition("#")
        anchor = f"#{anchor}" if anchor else ""
        if not path:
            return target
        resolved = posixpath.normpath(posixpath.join(posixpath.dirname(repo_path), path))
        if resolved.startswith("../"):
            return target
        found = self.on_site(resolved)
        if found is not None:
            return posixpath.relpath(found, here) + anchor
        if (ROOT / resolved).exists():
            return self.github(resolved) + anchor
        return target  # broken in the repository too; strict mode reports it

    def rewrite(self, text: str, repo_path: str, site_path: str) -> str:
        """`text` with every Markdown link outside code fences resolved."""
        out, fence = [], None
        for line in text.splitlines(keepends=True):
            opener = FENCE.match(line)
            if fence:
                if opener and opener.group(1)[0] == fence[0] and len(opener.group(1)) >= len(fence):
                    fence = None
            elif opener:
                fence = opener.group(1)
            else:
                line = LINK.sub(lambda m: m.group(1) + self.resolve(m.group(2), repo_path, site_path), line)
            out.append(line)
        return "".join(out)


def guide_pages() -> list[Path]:
    """The hand-written pages under website/."""
    return sorted(path for path in WEBSITE.rglob("*.md") if path.relative_to(WEBSITE).parts[0] not in STATIC)


def assemble(site: Site) -> None:
    for repo_name, page in REFERENCE.items():
        site.page(f"reference/{page}", (ROOT / repo_name).read_text(encoding="utf-8"), repo_name)
    for path in guide_pages():
        site_path = path.relative_to(WEBSITE).as_posix()
        site.page(site_path, path.read_text(encoding="utf-8"), path.relative_to(ROOT).as_posix())
    # Guide pages link to the reference as website/reference/<page>, the path it has on the site.
    for page in REFERENCE.values():
        site.by_repo[f"website/reference/{page}"] = f"reference/{page}"


def write(site: Site) -> None:
    if SOURCE.exists():
        shutil.rmtree(SOURCE)
    DOCS.mkdir(parents=True)
    shutil.copy(WEBSITE / "zensical.toml", SOURCE / "zensical.toml")
    for folder in STATIC:
        if (WEBSITE / folder).is_dir():
            shutil.copytree(WEBSITE / folder, DOCS / folder)
    for source, target in MERMAID:
        (DOCS / target).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / source, DOCS / target)
    for site_path, (repo_path, text) in sorted(site.pages.items()):
        target = DOCS / site_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(site.rewrite(text, repo_path, site_path).encode("utf-8"))
    for site_path, source in sorted(site.assets.items()):
        target = DOCS / site_path
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--no-build", action="store_true", help="write build/website/docs/ and stop")
    args = parser.parse_args(argv)
    site = Site(git_ref())
    assemble(site)
    write(site)
    print(f"{len(site.pages)} pages and {len(site.assets)} images in {DOCS}", flush=True)
    if args.no_build:
        return 0
    zensical = shutil.which("zensical", path=str(Path(sys.executable).parent)) or "zensical"
    return subprocess.run(
        [zensical, "build", "--config-file", str(SOURCE / "zensical.toml"), "--clean", "--strict"],
        cwd=SOURCE,
    ).returncode


if __name__ == "__main__":
    raise SystemExit(main())
