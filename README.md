# Instagram SDK

OpenPing's client for Instagram messaging (Meta's Instagram API with Unified Login), in two
languages with the same endpoints and behaviour.

| Folder | Package | Status |
| --- | --- | --- |
| [`python/`](python/) | `openping-instagram` on PyPI | Not published yet |
| [`rust/`](rust/) | `openping-instagram` crate | Not published yet |

Version 0.1 has not been run against a live Instagram account. The
[coverage table](python/README.md#coverage) shows which calls Meta documents for Unified Login.

## Releasing (Python)

First release only: add this repository and workflow as a trusted publisher on PyPI, and create a
`pypi` environment in the GitHub repository settings.

1. Bump `version` in `python/pyproject.toml` and push to `main`.
2. Actions → **Release to PyPI & GitHub** → Run workflow. It tests, builds, publishes to PyPI,
   tags `python-vX.Y.Z`, and creates a GitHub release.

## License

Apache-2.0
