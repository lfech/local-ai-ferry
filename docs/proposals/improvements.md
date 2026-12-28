# Improvements

What is still open of the steps chosen on 2026-12-27. The threat model, Docker socket isolation, the read-only project folder of the command guard, failure tests,
dependency monitoring, the Debian upgrade test, stricter types and smaller functions are done; the
[development record](../records/development.md) says how. The full backlog is in the
[quality assurance record](../records/quality-assurance.md); its ids are given in parentheses.

| Priority | Step | Done when |
| --- | --- | --- |
| P1 | [Checked installer cache](#1-checked-installer-cache) | `loaf setup` refuses a cached package that differs from its recorded hash |
| P2 | [More power-loss runs](#2-more-power-loss-runs) | The full number of resets passes for import and export |

## 1. Checked installer cache

The command guard sees the project's code read-only since 2026-12-28, but it still writes `data/install-cache`, because
Luntu restores the *Installers* part of an export. `loaf setup` installs Python wheels and Debian packages from there, so a
taken-over guard could still reach the host at the next setup
([threat model](../threat-model.md#what-a-taken-over-command-guard-can-still-do)).

Either setup compares every cached package with a hash that the guard cannot change, or only the host restores
*Installers*, like *Source checkout*. The second one takes a function from Luntu, so it needs the author's decision.

That the guard builds and upgrades `loaf/luntu` stays as it is ([decision](../issues/resolutions.md#problem-fix-decisions)).

## 2. More power-loss runs

`RUN_POWER_LOSS_TESTS=1` resets a virtual machine during a volume import and during an export (P0-03). Its default is 8
resets for each, and one takes some minutes because the processor is emulated. The
[verification record](../records/verification.md) says how many have run so far.
