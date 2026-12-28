# Development resolutions

[Development workflow](../specification/development.md) · [Active issues](issues.md) · [Development record](../records/development.md)

## Problem fix decisions

- **Luntu's own image** (2026-12-27): The command guard keeps building and upgrading `loaf/luntu` from the Images page. That a taken-over guard could replace the image of its own proxy is accepted.
- **MS-SWIFT worker image** (2026-12-27): loaf uses upstream images wherever possible, but about 26 GB is too much for MS-SWIFT. Its worker may be a custom image: `cuda-slim`, on the Python image with pinned packages, is the default, and `cuda` on the upstream vLLM image stays selectable.
- **Issue 34** (2026-12-23): Only the `admin` account sees the typed name of a failed sign-in that matched no account name; for everyone else it is redacted.
- **Issue 33** (2026-12-23): Add a permission to read all accounts' research (read-only) and one to also change it (write).
- **Issue 32** (2026-12-23): Put a Docker socket proxy in front of the Docker daemon.
- **Issue 31** (2026-12-23, replaced 2026-12-27): An import never changes an existing Luntu administrator. Other accounts are merged from the export.
