# Roadmap

Milestones M1–M5 are implemented on the development branch and pass 116 tests on Windows Python 3.11 and 3.14. M4 and M6 still need live interoperability and hosted-CI evidence before this is called stable. Each gate below is what remains to verify before advertising the corresponding capability; the names are proposed GitHub milestone labels.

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
| Sources and state | arXiv, OpenAlex, Crossref, identifier normalization, conservative title matching, SQLite success tracking | Hosted CI evidence; OpenAlex keyed paging exercised only offline |
| Scoring and briefs | Three-axis scoring, strict validation, backoff/`Retry-After`, cache invalidation, Chinese briefs | Small human-labelled evaluation of recommendation quality |
| Zotero | Read, preview, explicit apply, collections/tags/notes, linked and restricted stored PDFs | Real desktop interaction with the official authorization flow on a dedicated test library |
| CLI and config | `radar run`, `fetch` compatibility, configurable research interests, two example profiles, unique snapshots, scoped state | External first-run trial with users outside the audio field |
| Release | Wheels and sdist, CI workflow, changelog, community files | Hosted CI run, tagged release, citation metadata |

Later v0.3+ candidates include the built-in Zotero authorization flow, a re-triage command that reuses stored scores, vector retrieval, topic clustering, Obsidian export, and a stable plugin interface.
