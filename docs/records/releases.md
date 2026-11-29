# Releases of Local AI Ferry

## 2026-11-28 19:04 CET — Local AI Ferry v0.6.0

Improved small-model tool calling, terminal output streaming, four network modes, offline APT, CPU-only restarts and deployment validation. Replaces `connected` with `internet` (default); forced setup requires explicit parts. Standalone executable reduced by 21.4%.

## 2026-11-28 12:51 CET — Local AI Ferry v0.5.0

Per-chat root-capable terminal containers, automatic provisioning, granular lifecycle/setup commands, Bash completion and validated format-3 backups. Renamed CLI commands and Docker namespaces; legacy terminal workspaces are not migrated. Executable reduced to 22.5 MB and bundled in `.deb` and `.whl` packages.

## 2026-11-26 21:15 CET — Local AI Ferry v0.4.0

Typed, selective backups with offline recovery, isolated terminal workspaces, chat-specific APT, expanded lifecycle commands and deployment verification. Introduced backup format 2 and `loaf restore`.

## 2026-11-26 18:03 CET — Local AI Ferry v0.3.0

Native Debian 12/13 packaging, system-wide deployments, layered configuration, bundled documentation, portable backups and offline-capable testing. Compact CUDA 13 Ollama and Open WebUI slim defaults. Added `.deb` release artifact.

## 2026-11-26 00:38 CET — Local AI Ferry v0.2.2

Selective backups, model synchronization, mandatory SHA-256 verification, isolated chat-specific APT environments, compact CPU/CUDA builds and disconnected deployment tests. Removed legacy compatibility fallbacks.

## 2026-11-23 23:06 CET — Local AI Ferry v0.1.0

Initial `loaf` CLI for connected and air-gapped Ollama/Open WebUI deployments on Debian/WSL2, CPU/NVIDIA inference, checksummed transfers and optional terminal workspaces. Initial artifacts: `loaf`, `.whl`, source archive, `LICENSE.txt`, `SHA256SUMS` and GitHub-generated source archives.
