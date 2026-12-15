# GitHub Actions

## CI (`ci.yml`)

Runs on every pull request and on every push to `main`:

- **lint**: `ruff check` and `ruff format --check`, with the settings in `pyproject.toml`
- **test**: `pytest` with the packages in `requirements_test.txt`

## Release (`release.yml`)

Runs when a version tag such as `v0.5.0` is pushed.

1. **validate**: checks that the tag matches `version` in `custom_components/aiseg2_bridge/manifest.json`, and runs
   the HACS validation. The `brands` check is skipped: a custom integration is not registered in
   home-assistant/brands, and its icon lives in `custom_components/aiseg2_bridge/brand/` instead.
2. **release**: creates a GitHub release with installation instructions and release notes generated from the merged
   pull requests. It runs only when `validate` passes.

## Making a release

1. Bump `version` in `manifest.json` in a pull request, together with the changes it releases, and merge it.
2. Tag the merge commit on `main` and push the tag:

   ```bash
   git switch main && git pull
   git tag v0.5.0
   git push origin v0.5.0
   ```

If the tag and `manifest.json` disagree, the release fails and nothing is published. Delete the tag, fix the version
in a pull request, and tag again.

No secrets are needed; the workflows use the built-in `GITHUB_TOKEN`.
