# Contributing

Reports and pull requests are welcome in English or Chinese. Use the [issue chooser](https://github.com/harryporry77/arxiv-zotero-radar/issues/new/choose) for reproducible bugs and proposals. For sensitive reports, follow the [security policy](SECURITY.md). The [code of conduct](CODE_OF_CONDUCT.md) applies to project spaces.

From a checkout with Python 3.11+ and uv:

```sh
uv venv
uv pip install -e ".[dev]"
uv run --no-project python -m pytest
uv run --no-project ruff check .
uv run --no-project radar fetch --offline tests/fixtures/arxiv_sample.xml
```

Keep changes focused and document any CLI or configuration change in both READMEs. Use small public or synthetic fixtures for regression tests and keep the automated suite independent of live services. For live integration evidence, record the source, command, and observed outcome with sensitive data removed. Keep credentials, personal paths, library identifiers, and private exports out of commits and issue attachments.

See the [roadmap](docs/roadmap.md) for acceptance gates and the [release checklist](docs/release.md) for artifact verification.
