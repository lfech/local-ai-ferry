# Development resolutions

[Development workflow](../specification/development.md) · [Active issues](issues.md) · [Development record](../records/development.md)

## Problem fix decisions

## 2026-12-02 — Static analysis warnings from `findings.json`

+ The author dismisses all 11 GitHub Code Scanning alerts (#1–#11). Each code
  site now has a rationale comment so a reviewer can dismiss with the same
  reason.
+ **#6** `py/clear-text-storage-sensitive-data` in `transfer.py` is
  disregarded: the terminal connection and WebUI data are internal and the
  backup must carry them. The archive is owner/group-readable.
+ **#10** `py/bind-socket-all-network-interfaces` was evaluated: probing a
  wildcard bind on loopback does not affect the readiness test (which uses
  `127.0.0.1`) and still detects a process holding `0.0.0.0`/`::`. Implemented
  with `readiness.probe_address`.
+ **#11** `py/incomplete-url-substring-sanitization` was hardened by parsing
  the URI host of APT `.list` and deb822 `.sources` entries.
+ **#1–#5** test-only fixture secrets and **#7–#9** diagnostic logging are
  annotated and dismissed with those reasons.
+ General hardening: the standalone test target is cleared before installing,
  a stale test-wheel cache is reported before backup, and the static SearXNG
  key and fixed egress are documented.