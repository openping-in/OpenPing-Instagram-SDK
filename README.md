# Instagram SDK

OpenPing's client for Instagram messaging (the Instagram API with Instagram Login).

| Folder | Package | Status |
| --- | --- | --- |
| [`python/`](python/) | `openping-instagram` | Not on PyPI yet |

## Releasing (Python)

1. Bump `version` in `python/pyproject.toml` and push to `main`.
2. Actions → **Release to PyPI & GitHub** → Run workflow. It tests, builds, publishes to PyPI,
   tags `python-vX.Y.Z`, and creates a GitHub release.

Before the first release, add this repository on PyPI as a pending trusted publisher for
`openping-instagram` (workflow `release.yml`, environment `pypi`).

## License

Apache-2.0
