# Install Agentic Living Memory on Windows.
#
#   irm https://raw.githubusercontent.com/tyler59simon/agentic-living-memory/main/install.ps1 | iex
#
# Unattended, with install.py options:
#   & ([scriptblock]::Create((irm https://raw.githubusercontent.com/tyler59simon/agentic-living-memory/main/install.ps1))) --location C:\LivingMemory --no-bind --no-pdf
#
# It checks for git and Python and only says how to get them; it installs neither. It clones the repository into
# %LOCALAPPDATA%\agentic-living-memory-src (ALM_SOURCE_DIR overrides; ALM_REPO overrides the repository), or updates that
# clone, and runs its install.py, which asks for the memory folder, wires the agents it finds and offers to bind a project.
# It installs the latest branch (the newest release; the newest v1.2.3 tag when the repository has no latest branch), and
# `alm upgrade` later follows latest. ALM_REF names a branch or tag to install instead. Runs on Windows PowerShell 5.1 and
# PowerShell 7.

$almState = @{ code = 0 }   # the inner block sets it: its output stays on screen, never captured
& {
    $repo = 'https://github.com/tyler59simon/agentic-living-memory.git'
    if ($env:ALM_REPO) { $repo = $env:ALM_REPO }
    $src = Join-Path $env:LOCALAPPDATA 'agentic-living-memory-src'
    if ($env:ALM_SOURCE_DIR) { $src = $env:ALM_SOURCE_DIR }

    if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
        Write-Host 'Living Memory needs git. Install it with:  winget install -e --id Git.Git'
        Write-Host 'Then open a new PowerShell window and run this installer again.'
        $almState.code = 1; return
    }

    # The py launcher picks the newest Python 3; install.py offers another one if that cannot run Living Memory.
    # `python` alone may be the Microsoft Store alias, which fails when run, so it is tried before it is used.
    $python = $null
    if (Get-Command py -ErrorAction SilentlyContinue) {
        $python = @('py', '-3')
    } elseif (Get-Command python -ErrorAction SilentlyContinue) {
        & python -c 'import sys' 2>$null
        if ($LASTEXITCODE -eq 0) { $python = @('python') }
    }
    if (-not $python) {
        Write-Host 'Living Memory needs Python 3.11 or later. Install it with:  winget install -e --id Python.Python.3.13'
        Write-Host 'Then open a new PowerShell window and run this installer again.'
        $almState.code = 1; return
    }

    $fresh = $false
    if (Test-Path -LiteralPath (Join-Path $src '.git')) {
        Write-Host "Updating $src"
        $null = & git -C $src symbolic-ref -q HEAD
        if ($LASTEXITCODE -eq 0) {
            & git -C $src pull --ff-only
            if ($LASTEXITCODE -ne 0) {
                Write-Host "git pull failed in $src. Fix that clone (or set ALM_SOURCE_DIR to another folder) and run this installer again."
                $almState.code = 1; return
            }
        } else {
            & git -C $src fetch --tags
            if ($LASTEXITCODE -ne 0) { Write-Host "git fetch failed in $src."; $almState.code = 1; return }
        }
    } else {
        if ((Test-Path -LiteralPath $src) -and (Get-ChildItem -LiteralPath $src -Force | Select-Object -First 1)) {
            Write-Host "$src exists and is not a git clone. Move it away (or set ALM_SOURCE_DIR to another folder) and run this installer again."
            $almState.code = 1; return
        }
        Write-Host "Downloading Living Memory into $src"
        & git clone $repo $src
        if ($LASTEXITCODE -ne 0) {
            Write-Host "git clone $repo failed."
            $almState.code = 1; return
        }
        $fresh = $true
    }

    # The version to install: ALM_REF when set; else, for a new clone or one detached at a release (installed before 2026-12-12),
    # the latest branch, which alm upgrade then follows; a repository without it gives the newest release tag.
    $ref = $null
    if ($env:ALM_REF) {
        $ref = $env:ALM_REF
    } else {
        $null = & git -C $src symbolic-ref -q HEAD
        if ($fresh -or $LASTEXITCODE -ne 0) {
            $null = & git -C $src rev-parse -q --verify refs/remotes/origin/latest
            if ($LASTEXITCODE -eq 0) {
                Write-Host 'Installing the latest release'
                & git -C $src checkout -q -B latest --track origin/latest
                if ($LASTEXITCODE -ne 0) { Write-Host "git checkout latest failed in $src."; $almState.code = 1; return }
            } else {
                $ref = & git -C $src tag --list 'v*' --sort=-v:refname | Where-Object { $_ -match '^v\d+(\.\d+)*$' } | Select-Object -First 1
                if ($ref) { Write-Host "Installing release $ref" }
            }
        }
    }
    if ($ref) {
        & git -C $src -c advice.detachedHead=false checkout -q $ref
        if ($LASTEXITCODE -ne 0) { Write-Host "git checkout $ref failed in $src."; $almState.code = 1; return }
    }

    $exe = $python[0]
    $argv = @($python | Select-Object -Skip 1) + @((Join-Path $src 'install.py'), '--wire-all') + @($args)
    if ([Console]::IsInputRedirected) {
        & $exe @argv   # scripted: keep install.py's JSON result on stdout
    } else {
        $null = & $exe @argv   # a person: install.py prints its summary and questions on stderr; its JSON result is not for them
    }
    $almState.code = $LASTEXITCODE
} @args

$global:LASTEXITCODE = $almState.code
if ($almState.code -ne 0) { Write-Host "Living Memory was not installed (exit $($almState.code))." }
if ($PSCommandPath) { exit $global:LASTEXITCODE }   # run as a file (powershell -File install.ps1): pass the exit code on
