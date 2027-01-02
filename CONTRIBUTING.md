# Contributing

## Set up

Python 3.13 to 3.15 with SQLite FTS5. There are no required runtime dependencies. `sqlite-vec` is optional (`pip install sqlite-vec==0.1.9`), and so is `pypdf` for PDF text in document folders (`pip install "pypdf>=6,<8"`, the `pdf` extra). Tests that need pypdf are skipped without it.

## Dependencies

Hooks and the core store use the standard library only. A hook starts a Python process on every event, and every third-party import measured for this rule added 45 to 920 ms to that start.

A feature outside the hook path may use an optional extra (a `[project.optional-dependencies]` entry in `pyproject.toml`). An extra must:

- be imported lazily, inside the function that needs it, never at module level;
- be probed first with `importlib.util.find_spec`, without importing it;
- fall back cleanly when it is missing, and report why its feature is off (in the command's result and in `alm doctor`);
- never be imported by a hook.

`core/vectors.py` shows the probe and fallback: it finds `sqlite-vec` with `find_spec` and reports why native search is off (`vectors.probe()`, `search --explain`). It is also the one exception to the hook rule: the prompt hook may load sqlite-vec's native SQLite extension (`vec0`) from the path `find_spec` gives, but it never imports the `sqlite_vec` Python package. A new extra gets no such exception. `core/extract.py` follows the same pattern for `pypdf` (`pdf_available`, `probe`), and a test checks that no hook module imports it.

Run from the checkout with `py -3 living_memory.py ...` (Windows) or `python3 living_memory.py ...`. `install.py` installs the copy that the agents' hooks use; see [INSTALLATION.md](docs/INSTALLATION.md). `pip install -e .` puts an `alm` command on PATH that runs this checkout, which is handy for development but does not wire any hooks.

## Tests

The suite uses the standard library's `unittest`. Run it from the repository root with the parallel runner:

```
python scripts/run_tests.py
```

It runs the same tests as `python -m unittest discover -s tests`, split across worker processes (`-j N`, default 8). One file or class: `python scripts/run_tests.py test_delivery` or `test_delivery.Delivery`; `--durations 20` lists the slowest tests, and `--record` (whole suite only) refreshes `tests/timings.json`, which the runner uses to balance the workers. Tests use temporary stores and never read your configured store. [VALIDATION.md](docs/VALIDATION.md) covers the benchmarks, the retrieval evaluation and the functionality simulator (`scripts/simulate.py`), which drives scripted sessions through the real hook adapters.

## Writing

Docs, comments, commit messages and notes follow [WRITING.md](docs/WRITING.md): plain verbs, no filler or significance claims, exact commands and paths.

Mermaid flowcharts on the documentation site use the shared node classes in [architecture/README.md](architecture/README.md#diagram-style), so ALM's parts, files on disk and outside systems look the same in each one. Architecture Suite draws the images in `architecture/` from `architecture/plan.md`. When the code's structure changes, update the plan and render the images again as that page describes.

## Compatibility

[Versions and compatibility](docs/INSTALLATION.md#versions-and-compatibility) lists what 2.x keeps stable: notes, store configuration, command names and options, documented `--json` fields, error codes and exit codes, `alm version` and the MCP tools. A change that breaks one of those waits for 3.0.0 and comes with a migration or export steps. A change to something on its other list, such as hook wiring, needs a `CHANGELOG.md` entry.

## Releasing

Set `__version__` in `core/__init__.py`, date the version's `CHANGELOG.md` entry, and optionally write the release page text in `.github/release-notes/vX.Y.Z.md`. Then push a `vX.Y.Z` tag on a commit of `main`. `.github/workflows/release.yml` runs the test matrix on Windows and Linux, then creates the `agentic-living-memory-X.Y.Z` branch, the GitHub release and moves `latest` to the release, and deploys the documentation site from the tag. macOS runs alongside without blocking publishing, because hosted macOS runners are often unavailable; check its result before calling the release done. Tags with a suffix, such as `v1.1.0-rc1`, start no release.

## Pull request checklist

- The full test suite passes on your platform.
- New behavior has a test; a bug fix has a test that failed before the fix.
- No new required dependency; an optional extra follows the rules under [Dependencies](#dependencies).
- Docs that describe the changed behavior are updated, and `CHANGELOG.md` has an entry under the unreleased version.

By contributing, you agree that your contribution is licensed under the Apache License 2.0 (see [LICENSE](LICENSE)).
