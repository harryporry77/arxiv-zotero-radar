# Roadmap

Milestones M1–M5 are implemented. The current worktree passes 294 tests locally on Windows with Python 3.11 and 3.14; the last recorded hosted-CI run passed 265 tests on Windows and Linux and predates the authorization and notes changes. Zotero persistent authorization, linked and stored PDFs, real writes, and repeat-run idempotence have now been live-verified. M6 (release) still needs hosted CI for the final commit and a tagged release. Each gate below is what remains to verify before advertising the corresponding capability.

| Milestone | Acceptance gate |
| --- | --- |
| M1 · Engineering foundation | Linux and Windows CI on Python 3.11 and 3.14 runs offline tests and Ruff, builds both artifacts, and installs each in an isolated environment. Both READMEs show the same verified commands and feature status. Public examples contain only shareable configuration and data. |
| M2 · Sources and state | OpenAlex and Crossref join arXiv behind configuration. Verify each provider's current access and rate-limit policy. Normalize DOI, arXiv versions and provider IDs before considering title similarity. Test cross-source duplicates, short or missing titles, repeat runs, recovery, timeouts, rate limits and records with missing abstracts or PDFs. |
| M3 · Scoring and briefs | Score relevance, method transferability, and novelty on a 0–10 scale. Validate JSON and numeric fields, retain reasons, and invalidate cached scores when content or scoring settings change. Distinguish unscored papers, request failures, and genuine zeroes. Produce reproducible Chinese Markdown and JSON briefs with all candidates by default and optional keyword filtering. |
| M4 · Zotero | Verify local HTTP API reads and deduplication, then preview and apply for records, collections or tags, notes, and PDF attachments. Use server IDs, local bearer credentials, and object versions. Default to dry-run and require explicit CLI apply for writes. Distinguish missing PDFs, retryable downloads, files stored locally, and linked URLs. Keep Zotero running and use its API for writes. |
| M5 · CLI integration | Integrate discovery, run, brief, and Zotero workflows through shared configuration with actionable errors. Preserve both existing fetch invocations. Offline end-to-end tests cover repeat runs without duplicate writes, dry-run without state or library writes, recovery after partial failures, and unscored briefs when scoring is unavailable. Run a live arXiv smoke test and record which other integrations were verified with available access. |
| M6 · Release readiness | Install the wheel and sdist in clean environments, verify documented commands and metadata, update the changelog, and review artifacts using the release checklist. |

## Design choices

- Keep the core usable without model credentials. Parsing stays independently testable with local fixtures, and optional model scoring accepts a user-supplied OpenAI-compatible endpoint. The ECNU example uses `ecnu-max` with user-provided credentials. Access and free quotas depend on the account and service policy.
- Prioritize stable identifiers for deduplication. Similar titles are candidate evidence because distinct papers can share short or generic titles. Persist state so reruns can recover without discarding papers.
- Treat model output as untrusted data and scores as model-dependent judgments. The proposed configurable composite is `max(relevance, 0.8 * transferability) * (0.5 + 0.05 * novelty)`. Proposed tiers are [8, 10] for library entry with notes, [6, 8) for library entry flagged for review, [4, 6) for briefs only, and [0, 4) for omission from library actions. Keep unscored candidates in the review queue.
- Preview library changes before applying them. Use object versions to detect stale updates and preserve the ability to retry partial failures.

## Status on the development branch

| Area | Implemented | Still required |
| --- | --- | --- |
| Sources and state | arXiv, OpenAlex, Crossref, DOAJ, identifier normalization, conservative title matching, SQLite success tracking that only archives papers which reached the library | OpenAlex keyed paging exercised only offline |
| Scoring and briefs | Two scoring backends (chat and structured decision), strict validation, cache invalidation, tier thresholds, borderline flagging, decision reasoning, optional library context, Chinese briefs and terminal summary | Small human-labelled evaluation of recommendation quality |
| Zotero | Read, preview, explicit apply, collections/tags/notes, linked and stored PDFs; real writes, link-to-stored conversion, repeat-run idempotence, and official desktop authorization with owner-only persistent credential storage verified | External multi-user trials and broader desktop/version coverage |
| CLI and config | `run`, `fetch`, `doctor`, `--reconsider`, `--library-context`, configurable interests, three example profiles, snapshot retention, scoped state | External first-run trial with users outside the audio field |
| Release | Wheels and sdist, hosted CI on Windows and Linux, changelog, community files, CITATION | Tagged release |

Later v0.3+ candidates include the built-in Zotero authorization flow, a re-triage command that reuses stored scores, vector retrieval, topic clustering, Obsidian export, and a stable plugin interface.
