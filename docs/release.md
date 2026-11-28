# Release checklist

## Versioning

Use PEP 440 versions in `[project].version` in `pyproject.toml`. Keep the project in the `0.x` series while the CLI, configuration, and stored data formats evolve. Increment the patch for compatible fixes and the minor for features or compatibility breaks. Use an `aN` suffix for prereleases and a matching `v<version>` Git tag for an approved release. Record migration steps for breaking changes.

Before tagging, set the same version in `CITATION.cff` if a `version` field is added there, and confirm the author and repository fields are still accurate. A `CITATION.cff` enables GitHub's "Cite this repository" panel; it does not assign a DOI. Add a DOI only after archiving a release with a service such as Zenodo.

## Verify a candidate

1. Start from a clean candidate checkout. Confirm both READMEs describe the integrated features and the changelog records the candidate version.
2. Verify the Linux and Windows CI matrix. Record Python and uv versions and the source revision. Build in a fresh output directory and install both distributions independently.

   ```powershell
   uv build --no-sources --out-dir dist
   foreach ($pattern in ('*.whl', '*.tar.gz')) {
     $artifact = (Get-Item "dist/$pattern").FullName
     uv run --isolated --no-project --with "$artifact" radar --help
     if ($LASTEXITCODE -ne 0) { throw "Package smoke failed for $artifact" }
     Get-FileHash -Algorithm SHA256 "$artifact"
   }
   ```

3. Run the README offline example in a fresh environment and inspect the JSON output. Inspect both archives for the MIT license, correct version metadata, and any unintended local files. Retain hashes with the candidate test results.
4. Record live integration results and any access limitations against the [roadmap](roadmap.md). Agree on the release channel and credentials, then obtain explicit authorization before pushing tags, creating GitHub Releases, or publishing to PyPI.
