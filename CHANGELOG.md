# Changelog

## 0.2.0a1 — unreleased

- Add OpenAlex and Crossref sources, normalized identifiers, conservative deduplication, and explicit success tracking.
- Add configurable research interests, optional three-axis model scoring, validated caching, and Chinese Markdown briefs.
- Add local Zotero preview and explicit apply, collection/tag/note handling, linked PDFs, and restricted arXiv PDF storage.
- Integrate `radar run`, unique report snapshots, partial-failure reporting, and workflow/desktop-instance state isolation.
- Provide audio, generative-modelling/interpretability, and molecular-machine-learning example profiles; retain `radar fetch` compatibility.
- Validate the integrated CLI on Windows Python 3.11 and 3.14 with the full offline suite; live Zotero/model interoperability and hosted CI remain unverified.
- Fix Markdown briefs escaping ordinary punctuation into HTML entities; format composite scores to two decimals and dimension scores to one decimal.
- Smoke-tested live arXiv retrieval with real model scoring through a local OpenAI-compatible gateway, and read-only Zotero preview against a real library (no writes).
- Fix duplicate PDF attachment when switching from link to stored mode; reuse and convert the radar's own attachment.
- Treat malformed or corrupt completion state and Zotero tag data as explicit errors instead of crashes.
- Share DOI normalization between deduplication and Zotero: strip URL query/fragment decorations while preserving raw DOI suffix punctuation and avoiding repeated percent-decoding.
- Handle absent abstracts throughout reporting, reject invalid completion-state field types, tolerate oversized Crossref date integers, and percent-encode DOI suffix characters in generated Crossref fallback URLs.
- Verify 260 tests on Windows Python 3.11 and 3.14, installed wheel/sdist offline runs, live arXiv/Crossref/OpenAlex discovery, and read-only desktop Zotero preview.
- Add `scoring.samples`, `scoring.temperature`, and `scoring.decision_margin` after live runs showed repeated scoring crossing a tier boundary; borderline scores are flagged but decisions are unchanged.
- Retry transient arXiv failures (5xx, 429, dropped TLS) instead of failing the whole run, and explain HTTP 429 as a sampling/rate-limit issue.
- Add `scoring.min_interval` pacing and a 15-second floor for rate limits without `Retry-After`; raise the default scoring timeout to 60s after real responses took ~20s.
- Verified both interest profiles end to end against live arXiv and a real model: 6/6 candidates scored with two-sample medians and no pending items.
- Name the configured proxy when a connection is refused, so a stale `HTTPS_PROXY` port is obvious; credentials in the proxy URL are never echoed.
- Add `radar doctor` to check proxy ports, data-source reachability, local Zotero, and the model endpoint in one read-only pass.
- Add a DOAJ source for open-access journal articles, with full abstracts and DOI-based cross-source deduplication.
- Add a `decision` scoring backend using the structured SystemOne endpoint; it returns identical results across repeated calls and reports per-level confidence.
- Make tier thresholds configurable via `note_threshold`, `review_threshold`, and `brief_threshold`.
- Archive only scores that reached the library, so brief and ignored papers stay eligible after thresholds or focus change; add `--reconsider`.
- Cache successful scores in preview runs as well, so reruns reuse them instead of paying twice.
- Cap retained run snapshots with `project.keep_reports` (default 200).
- Print a readable run summary to the terminal: tier counts, per-paper score and outcome, and paths to the full artifacts.
- Document the alpha feature status, contribution process, roadmap, and release checks.
- Add Linux and Windows CI for Python 3.11 and 3.14, with tests, lint, and package installation smoke checks.
- Add `radar zotero-auth` for official desktop authorization and owner-only persistent credential storage; `run --apply` falls back to the saved local key.
- Add `radar run --notes` to generate cached, structured Chinese Markdown reading notes per paper from abstracts and metadata only; note failures do not block briefs or Zotero sync.
- Attach generated reading notes to qualifying Zotero items with `--notes --zotero --apply`, tagged `paper-radar:reading-note`; reruns do not duplicate them.
- Add optional `run --affiliations` enrichment from PDF first pages with strict author matching, metadata fallback, and author/institution counts in reports and reading notes; legacy Zotero notes gain a missing affiliation section without replacing existing sections.
- Remove bibliographic rows duplicated by the Zotero parent item from reading-note headers and compact legacy notes during synchronization.

## 0.1.0 development baseline

- Fetch arXiv Atom metadata or parse the local sample via `radar fetch`.
- Write timestamped JSON snapshots and update `data/latest.json`.
- Load search and output settings from TOML with optional local overrides.
