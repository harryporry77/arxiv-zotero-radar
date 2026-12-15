# arxiv-zotero-radar

[简体中文](README.md)

A local literature radar with configurable research interests: discover papers, deduplicate them, optionally score them, produce Chinese briefs, and incrementally organize them in Zotero. Audio research is the default example; the pipeline is not restricted to a discipline.

**Status: alpha.** The features below are implemented and verified locally and in hosted CI (Windows and Linux, Python 3.11 and 3.14). Live results still depend on network, proxy, and account quotas.

| Feature | Current scope |
| --- | --- |
| arXiv, OpenAlex, Crossref, DOAJ | Configurable sources, usable in combination; only arXiv enabled by default |
| Deduplication and state | Identifier-first matching, conservative title matching; only work that reached the library is archived |
| Three-axis scoring | Relevance, method transferability, novelty; two backends; opt in with `--score` |
| Decision reasoning | Explains how the composite was reached, which dimension led, and which tier it fell into |
| Library-aware scoring | Optionally sends a summary of the local library to tell continuation from a new direction; off by default |
| JSON and Chinese Markdown | Offline operation, visible unscored candidates and errors |
| AI Markdown notes | Per-paper research question, method, findings, contributions, limitations, and takeaways; abstract-only, no PDF reading; can sync as Zotero child notes |
| Zotero | Preview by default; explicit apply; parents, tags, analysis notes, AI reading child notes, and PDF attachments |
| PDF attachments | Linked URL by default; stored downloads currently limited to direct arXiv PDFs |
| Environment check | `radar doctor` checks proxy, sources, Zotero, and the model endpoint in one pass |

## Install and try offline

Requires Git, [uv](https://docs.astral.sh/uv/), and Python 3.11+. In PowerShell or Bash:

```sh
git clone https://github.com/harryporry77/arxiv-zotero-radar.git
cd arxiv-zotero-radar
uv venv
uv pip install -e .
uv run --no-project radar run --offline tests/fixtures/arxiv_sample.xml
```

The sample produces JSON and Chinese Markdown for two papers without model or Zotero calls. Installation may download build dependencies. Outputs are in `data/runs/`; `data/latest.json` and `data/latest.md` are convenience pointers updated separately. Use matching filenames in `runs/` for paired snapshots.

For live discovery, run `uv run --no-project radar run`. The existing `radar fetch` command still fetches arXiv and exports JSON only.

## Configure research interests

Set `scoring.focus` in `config.local.toml`:

```toml
[scoring]
focus = "Speech enhancement, real-time denoising, and audio language models; prioritize transferable methods"
```

**Scoring interests and retrieval scope are separate.** Set arXiv categories and lookback in `[search]`, and query/date settings for OpenAlex or Crossref. Changing focus alone does not search a new field. Complete examples: [audio research](examples/audio.toml), [generative modelling and interpretability](examples/methods.toml), and [molecular machine learning](examples/molecular-ml.toml).

After installing from the checkout with `uv pip install -e .` (example configs are not packaged in the wheel), run from the repository root:

```sh
uv run --no-project radar --config examples/audio.toml run
```

Example output paths are relative to their config files and resolve beneath the repository's `data/` directory. Default loading overlays `config.local.toml` on `config.toml`; explicit `--config` reads only the selected file plus code defaults, resolved from the current working directory.

## Optional scoring and Zotero

```sh
# Set ECNU_API_KEY before requesting scores
uv run --no-project radar run --score

# Read the local Zotero library and preview actions
uv run --no-project radar run --score --zotero

# Authorize through Zotero's desktop dialog (choose Always Allow)
uv run --no-project radar zotero-auth

# Generate a structured Chinese Markdown reading note per paper (no PDF reading)
uv run --no-project radar run --notes --apply

# After authorization, apply writes and record completion
uv run --no-project radar run --score --zotero --apply

# Also attach AI reading notes as Zotero child notes when papers are added
uv run --no-project radar run --score --notes --zotero --apply

# Optional: enrich notes with affiliations from PDF first pages (sent to the model)
uv run --no-project radar run --score --notes --affiliations --zotero --apply
```

Scoring uses an OpenAI-compatible Chat Completions endpoint; the default example is ECNU `ecnu-max`. Availability, account eligibility, and free quotas depend on the service. OpenAlex anonymous access has a finite budget and this client conservatively processes one anonymous page; optional credentials use `OPENALEX_API_KEY`.

Zotero writes require Zotero 10+. Run `radar zotero-auth` and choose **Always Allow** in Zotero's official dialog; the key is saved in `data/credentials/zotero.json` with owner-only permissions on Windows. `--apply` uses `ZOTERO_LOCAL_API_KEY` first, then this saved key. Local and Web API keys are different. Start with a dedicated test library. Preview does not write to the library or completion state.

Without `--score`, Zotero candidates are marked for review. For report-only workflows, `--apply` also enables completion-state and successful-score-cache writes. Reports retain every candidate, including low scores and failures. Existing radar-tagged analysis notes are currently preserved rather than refreshed.

See the [usage manual](docs/usage.md) (Chinese) for configuration, exit codes, retries, state isolation, and limitations.

## Development and validation

```sh
uv pip install -e ".[dev]"
uv run --no-project python -m pytest
uv run --no-project ruff check .
uv build
```

Validation passed 294 tests on each of Windows Python 3.11 and 3.14, plus offline CLI runs outside the repository from installed wheel and source distributions. The 2026-12-15 checks covered small arXiv/OpenAlex/Crossref/DOAJ fetches, real model scoring and Markdown notes, Zotero desktop persistent authorization, real writes, link-to-stored PDF conversion, forced-rerun idempotence, and `radar doctor`. DOAJ returned 502 on that network; records without abstracts remain pending by design. See the [release validation record](docs/release-validation-2026-12-15.md). Local results do not establish hosted CI for the latest commit, and Linux is still untested on real hardware.

[Contributing](CONTRIBUTING.md) · [Usage](docs/usage.md) · [Alpha acceptance](docs/alpha-acceptance.md) · [Roadmap](docs/roadmap.md) · [Changelog](CHANGELOG.md) · [MIT license](LICENSE)
