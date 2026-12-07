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
# `alm upgrade` later pulls the same clone.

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
for candidate in python3.15 python3.14 python3.13 python3.12 python3.11 /opt/homebrew/bin/python3 /usr/local/bin/python3 python3; do
  if command -v "$candidate" >/dev/null 2>&1 && "$candidate" -c 'import sys' >/dev/null 2>&1; then
    python=$(command -v "$candidate")
    break
  fi
done
if [ -z "$python" ]; then
  if [ "$(uname)" = Darwin ]; then
    fail "Living Memory needs Python 3.11 or later. Install it with:  brew install python@3.13  (or from python.org)" "Then run this installer again."
  fi
  fail "Living Memory needs Python 3.11 or later. Install it with your package manager, then run this installer again."
fi

if [ -d "$src/.git" ]; then
  say "Updating $src"
  git -C "$src" pull --ff-only || fail "git pull failed in $src. Fix that clone (or set ALM_SOURCE_DIR to another folder) and run this installer again."
else
  if [ -d "$src" ] && [ -n "$(ls -A "$src" 2>/dev/null)" ]; then
    fail "$src exists and is not a git clone. Move it away (or set ALM_SOURCE_DIR to another folder) and run this installer again."
  fi
  say "Downloading Living Memory into $src"
  mkdir -p "$(dirname "$src")" || fail "Cannot create $(dirname "$src")."
  git clone "$repo" "$src" || fail "git clone $repo failed."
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
