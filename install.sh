#!/bin/sh
# Install Agentic Living Memory on macOS or Linux.
#
#   curl -fsSL https://raw.githubusercontent.com/tyler59simon/agentic-living-memory/main/install.sh | sh
#
# Unattended, with install.py options:
#   curl -fsSL https://raw.githubusercontent.com/tyler59simon/agentic-living-memory/main/install.sh | sh -s -- --location ~/LivingMemory --no-bind --no-pdf
#
# It checks for git and Python and only says how to get them; it installs neither. It clones the repository into
# ~/.local/lib/agentic-living-memory-src (ALM_SOURCE_DIR overrides; ALM_REPO overrides the repository), or updates that
# clone, and runs its install.py, which asks for the memory folder, wires the agents it finds and offers to bind a project.
# It installs the latest branch (the newest release; the newest v1.2.3 tag when the repository has no latest branch), and
# `alm upgrade` later follows latest. ALM_REF names a branch or tag to install instead.

repo=${ALM_REPO:-https://github.com/tyler59simon/agentic-living-memory.git}
src=${ALM_SOURCE_DIR:-$HOME/.local/lib/agentic-living-memory-src}

say() { printf '%s\n' "$*" >&2; }
fail() { say "$@"; say "Living Memory was not installed."; exit 1; }

# On macOS /usr/bin/git is a stub until Apple's command line tools are installed; running it offers to install them.
if ! command -v git >/dev/null 2>&1 || ! git --version >/dev/null 2>&1; then
  if [ "$(uname)" = Darwin ]; then
    fail "Living Memory needs git. Install Apple's command line tools with:  xcode-select --install" "Then run this installer again."
  fi
  fail "Living Memory needs git. Install it with your package manager, then run this installer again."
fi

# Versioned names first: macOS keeps Python 3.9 as /usr/bin/python3. install.py offers another Python when the one
# chosen here cannot run Living Memory.
python=
for candidate in python3.15 python3.14 python3.13 /opt/homebrew/bin/python3 /usr/local/bin/python3 python3; do
  if command -v "$candidate" >/dev/null 2>&1 && "$candidate" -c 'import sys' >/dev/null 2>&1; then
    python=$(command -v "$candidate")
    break
  fi
done
if [ -z "$python" ]; then
  if [ "$(uname)" = Darwin ]; then
    fail "Living Memory needs Python 3.13 or later. Install it with:  brew install python@3.13  (or from python.org)" "Then run this installer again."
  fi
  fail "Living Memory needs Python 3.13 or later. Install it with your package manager, from python.org or with:  uv python install 3.13" "Then run this installer again."
fi

fresh=
if [ -d "$src/.git" ]; then
  say "Updating $src"
  if git -C "$src" symbolic-ref -q HEAD >/dev/null; then
    git -C "$src" pull --ff-only || fail "git pull failed in $src. Fix that clone (or set ALM_SOURCE_DIR to another folder) and run this installer again."
  else
    git -C "$src" fetch --tags || fail "git fetch failed in $src."
  fi
else
  if [ -d "$src" ] && [ -n "$(ls -A "$src" 2>/dev/null)" ]; then
    fail "$src exists and is not a git clone. Move it away (or set ALM_SOURCE_DIR to another folder) and run this installer again."
  fi
  say "Downloading Living Memory into $src"
  mkdir -p "$(dirname "$src")" || fail "Cannot create $(dirname "$src")."
  git clone "$repo" "$src" || fail "git clone $repo failed."
  fresh=1
fi

# The version to install: ALM_REF when set; else, for a new clone or one detached at a release (installed before 2026-12-12),
# the latest branch, which alm upgrade then follows; a repository without it gives the newest release tag.
if [ -n "${ALM_REF:-}" ]; then
  git -C "$src" -c advice.detachedHead=false checkout -q "$ALM_REF" || fail "git checkout $ALM_REF failed in $src."
elif [ -n "$fresh" ] || ! git -C "$src" symbolic-ref -q HEAD >/dev/null; then
  if git -C "$src" rev-parse -q --verify refs/remotes/origin/latest >/dev/null; then
    say "Installing the latest release"
    git -C "$src" checkout -q -B latest --track origin/latest || fail "git checkout latest failed in $src."
  else
    tag=$(git -C "$src" tag --list 'v*' --sort=-v:refname | grep -E '^v[0-9]+(\.[0-9]+)*$' | head -n 1)
    if [ -n "$tag" ]; then
      say "Installing release $tag"
      git -C "$src" -c advice.detachedHead=false checkout -q --detach "$tag" || fail "git checkout $tag failed in $src."
    fi
  fi
fi

# Under `curl | sh` stdin is this script, so install.py's questions read the terminal instead. A person gets the plain
# summary on stderr; install.py's JSON result on stdout is kept only for scripted runs.
if [ -t 2 ] && (exec </dev/tty) 2>/dev/null; then
  "$python" "$src/install.py" --wire-all "$@" </dev/tty >/dev/null
else
  "$python" "$src/install.py" --wire-all "$@"
fi
code=$?
[ "$code" -eq 0 ] || say "Living Memory was not installed (exit $code)."
exit "$code"
