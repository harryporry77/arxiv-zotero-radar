# arxiv-zotero-radar

[简体中文](README.md)

A local literature radar with configurable research interests: discover papers, deduplicate them, optionally score them, produce Chinese briefs, and incrementally organize them in Zotero. Audio research is the default example; the pipeline is not restricted to a discipline.

**Status: alpha.** The features below are implemented and verified locally. Linux and hosted CI have not run on real hardware, and live results depend on network and account access.

| Feature | Current scope |
| --- | --- |
| arXiv, OpenAlex, Crossref, DOAJ | Configurable sources, usable in combination; only arXiv enabled by default |
| Deduplication and state | Identifier-first matching, conservative title matching; only work that reached the library is archived |
| Three-axis scoring | Relevance, method transferability, novelty; two backends; opt in with `--score` |
| Decision reasoning | Explains how the composite was reached, which dimension led, and which tier it fell into |
| Library-aware scoring | Optionally sends a summary of the local library to tell continuation from a new direction; off by default |
| JSON and Chinese Markdown | Offline operation, visible unscored candidates and errors |
| Zotero | Preview by default; explicit apply; parents, tags, analysis notes, and PDF attachments |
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

# After authorization, apply writes and record completion
uv run --no-project radar run --score --zotero --apply
```

Scoring uses an OpenAI-compatible Chat Completions endpoint; the default example is ECNU `ecnu-max`. Availability, account eligibility, and free quotas depend on the service. OpenAlex anonymous access has a finite budget and this client conservatively processes one anonymous page; optional credentials use `OPENALEX_API_KEY`.

Zotero writes require Zotero 10+ and a reusable local key in `ZOTERO_LOCAL_API_KEY`, obtained through the [official local authorization flow](https://www.zotero.org/support/dev/web_api/v3/local_api). The CLI does not yet provide an authorization wizard. Local and Web API keys are different. Start with a dedicated test library. Preview does not write to the library or completion state.

Without `--score`, Zotero candidates are marked for review. For report-only workflows, `--apply` also enables completion-state and successful-score-cache writes. Reports retain every candidate, including low scores and failures. Existing radar-tagged analysis notes are currently preserved rather than refreshed.

See the [usage manual](docs/usage.md) (Chinese) for configuration, exit codes, retries, state isolation, and limitations.

## Development and validation

```sh
uv pip install -e ".[dev]"
uv run --no-project python -m pytest
uv run --no-project ruff check .
uv build
```

Validation passed 236 tests on each of Windows Python 3.11 and 3.14, plus offline CLI runs outside the repository from installed wheel and source distributions. Live checks covered OpenAlex and DOAJ fetches, real model scoring through both the chat and decision backends, real Zotero writes with repeat-run idempotence, read-only preview, and the `radar doctor` self-check. arXiv returned 403 to this network during validation, so that day's fetch was not exercised. See the [system check record](docs/system-check-2026-11-29.md) (Chinese). These results do not establish hosted CI, and Linux is still untested on real hardware.

[Contributing](CONTRIBUTING.md) · [Usage](docs/usage.md) · [Alpha acceptance](docs/alpha-acceptance.md) · [Roadmap](docs/roadmap.md) · [Changelog](CHANGELOG.md) · [MIT license](LICENSE)
