# Changelog

## Unreleased

- Add OpenAlex and Crossref sources, normalized identifiers, conservative deduplication, and explicit success tracking.
- Add configurable research interests, optional three-axis model scoring, validated caching, and Chinese Markdown briefs.
- Add local Zotero preview and explicit apply, collection/tag/note handling, linked PDFs, and restricted arXiv PDF storage.
- Integrate `radar run`, unique report snapshots, partial-failure reporting, and workflow/desktop-instance state isolation.
- Provide audio and molecular-machine-learning example profiles; retain `radar fetch` compatibility.
- Validate the integrated CLI on Windows Python 3.11 and 3.14 with the full offline suite; live Zotero/model interoperability and hosted CI remain unverified.
- Fix Markdown briefs escaping ordinary punctuation into HTML entities; format composite and dimension scores to one decimal.
- Smoke-tested live arXiv retrieval with real model scoring through a local OpenAI-compatible gateway, and read-only Zotero preview against a real library (no writes).
- Fix duplicate PDF attachment when switching from link to stored mode; reuse and convert the radar's own attachment.
- Treat malformed or corrupt completion state and Zotero tag data as explicit errors instead of crashes.
- Normalize DOIs that carry trailing punctuation or tracking parameters so duplicates still match.
- Document the alpha feature status, contribution process, roadmap, and release checks.
- Add Linux and Windows CI for Python 3.11 and 3.14, with tests, lint, and package installation smoke checks.

## 0.1.0 development baseline

- Fetch arXiv Atom metadata or parse the local sample via `radar fetch`.
- Write timestamped JSON snapshots and update `data/latest.json`.
- Load search and output settings from TOML with optional local overrides.
