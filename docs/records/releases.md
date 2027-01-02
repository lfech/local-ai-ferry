# Releases of Local AI Ferry

## 2027-01-02 — Local AI Ferry v0.18.0

Lotse arrives in Luntu as an optional training backend, off by default: a module panel in the training step and a
"Trained by" row choose MS-SWIFT, TRL or the Lotse engine per step, and checks refuse a step that its backend cannot run.
TRL is shown, not yet built.
Every image moves to its latest official release, among them Ollama 0.40.26, Open Terminal 0.19.5 and ClickHouse 26.12,
and the vulnerability check fails on every finding that an update fixes. After an upgrade, Luntu asks which new image
versions to adopt, at sign-in and on the Images and Configuration pages, and the CLI names them. Ollama keeps its GPU
kernel cache, so the first answer after a restart takes seconds. One runtimes file gives the progress bars their
estimates. `loaf test` selects parts and groups with words, builds the test images in their own step, and runs the
baseline in about 70 s; the power-loss check takes about 3.5 minutes instead of 86. The guides moved to `docs/loaf`,
`docs/luntu` and `docs/lotse`.

Fixed: an evaluation did not start because its model name was refused; the time limit of terminal commands; OpenLIT's
ClickHouse on the image without a shell; the common licenses in the Debian copyright file.

Changed: adopt the new image versions in Luntu before `loaf build`; the `run_*_tests` settings are gone, `loaf test --cpu`
is `loaf test cpu` and the part `slow` is `extended`; Luntu reads Lotse manifests of format 3 only.
[Upgrade](../loaf/upgrade.md)

## 2026-12-28 — Local AI Ferry v0.17.0

An import now adds to a host that already has data: research models and downloaded datasets that the host lacks arrive beside
the present ones, which stay as they are. Own datasets, dataset sources, Luntu's accounts and its projects are parts of their
own. An encrypted export can also carry passwords and secrets, so that everyone signs in on the new host as before; the keys
that only the services use among themselves stay out. `loaf setup` checks its cached installers against recorded hashes. The
measurement of an export scores exact and admittedly unknown answers, and names the questions that the training data also holds.
Open WebUI is updated to v0.14.3, with OpenLIT 2.3.0 and new SearXNG and Node images.
The SearXNG and OpenLIT images also get fixed versions of the parts that had critical vulnerabilities.

A replaced export password stays, because older exports still need it: the Secrets page and `loaf secrets` list the export
passwords with the day of their creation, and an export with passwords takes all of them along. A padlock in the list of the
exports shows which ones a saved password opens. While a restore replaces research data, Luntu refuses changes to it. The
output of an entry in Activity no longer repeats its Docker commands.

Luntu's recipe picker shows the training methods by phase, with the GPU memory from which a model of a chosen size fits, and
the Evaluation page ranks the results per dataset and shows every score. A new Presets page generates good training settings
from a few plain answers or edits every argument, and saves them per account or as a file that the Advanced drawer imports
again. The dataset download takes a Hugging Face link and suggests datasets while typing, and both suggestion lists show
sizes. Datasets that belong together are one line, trainings and evaluations choose them in a picker, one evaluation covers
up to 200 datasets with a score for each, and one training can be shown with a comparison of its steps. System resources
sets how often it updates. A downloaded dataset can be deleted through the command guard, which Activity lists. Pages show
placeholders while they load. Fine-tuning works offline again: the training worker of v0.16 tried to load a kernel from
Hugging Face at the start and failed.

Before the upgrade, export the chats: Open WebUI converts its database at the first start, and v0.16 cannot read it afterwards.

Changed: archives have format 7, encrypted ones 8, and exports of v0.16 import only with the launcher that they carry;
`[transfer] default_export` replaces the lists of default types; the first `loaf setup` after the upgrade downloads the
installers again, or records the present cache with `--accept-cache`; restoring accounts in Luntu, also with projects, needs
the permission *Manage users*.
[Exports and imports](../loaf/transfer.md) · [Upgrade](../loaf/upgrade.md)

## 2026-12-28 — Local AI Ferry v0.16.1

Fixes the system deployment of the Debian package for users without root. *Save and apply* and every other change in Luntu
failed there with "Cannot open the lock file /var/lib/loaf/.run.lock", and Luntu could not write its logs, copy the settings
or rebuild its own image. v0.15.0 has the same fault. Checkouts and portable projects were not affected.

## 2026-12-27 — Local AI Ferry v0.16.0

Exports can be encrypted with an export password (`loaf export --encrypt`); their content list stays readable. An import
never changes an existing Luntu administrator and merges the other accounts. Settings and accounts are copied
automatically, and the settings also export as a single file. The MS-SWIFT worker is about 9 GB instead of 27 GB, with a
switch between its variants on the Images page. New deployments start online, and Luntu leads from missing images to
running services. Luntu's dialog for exports and restores asks what they are for: Transfer, Local data or Full backup, also
as `loaf export transfer`, `local` and `backup`. One export can have a password of its own. Luntu
shows the saved export password once with each export that it encrypts, and `loaf secrets -v` shows it on the host. Luntu's command guard can no longer change the project's code, so a source checkout is restored on the host with `loaf import source`. Only three proxies still reach the Docker socket directly, and a threat model says what they protect.

Changed: a restore in Luntu and `loaf import --replace` add chat models and no longer delete those that the export lacks
(`--delete` does); the default export holds every part, also trainings and the research worker; the containers are `luntu-ui` and `luntu-gate`; the example model lists have no `models.` in their names; a new
host without internet needs `loaf run offline` once. [Encrypted exports](../loaf/transfer.md#encrypted-exports) ·
[Threat model](../loaf/threat-model.md)

## 2026-12-23 — Local AI Ferry v0.15.0

Luntu stays usable with many trainings, checkpoints, models and exports: pages start with what is running and what can be
done, and their lists below have a search and pages. New are the page of all trainings, the three-step Publish to Chat, the
Help tool (`?` or `F1`) that explains the next clicked element, info symbols and a searchable guide. Releases no longer
attach a source archive of their own; GitHub and Gitea offer the one of the tag. [Research guide](../luntu/research.md#find-your-way-in-luntu)

## Unreleased — `llm-research` branch

Adds request-scoped LoRA experiments on Ollama's serving runner and the local
research controller. OpenLIT is the default dashboard, with administrator-only
browser access. Langfuse is off by default and remains available for archive
migration. Research configuration, runs and telemetry stores have separate
backup types. [Research guide](../luntu/research.md) · [Langfuse migration](../loaf/insight.md)

## 2026-12-04 06:53 CET — Local AI Ferry v0.11.0

Added experimental AMD ROCm serving on native Debian and WSL2, with a startup
check for CPU fallback. `loaf setup` now runs the parts applicable to the
installation, and `run` and `restart` synchronize Open WebUI settings by default.
Chat terminals use the account's own user with `sudo` for APT. Restore accepts
backups from standard input and supports checking an expected SHA-256.

The release introduced signing-key pinning with `loaf setup signature-key`.
The published notes list `loaf-signing-key.pem`, but the GitHub release asset
list does not include that file. AMD hardware verification was still pending
at publication. [GitHub release](https://github.com/lfech/local-ai-ferry/releases/tag/v0.11.0)

## 2026-12-02 05:43 CET — Local AI Ferry v0.10.0

Added optional keyless SearXNG web search, made Open Terminal the default
machine with automatic key refresh, added `loaf test --check-deps` and the
status test-suite table, expanded model/MCPO examples and capacity guidance,
and consolidated image pins under `[images]`. Run now uses one Compose `up`,
restart uses `--force-recreate`, and stop uses `down`. Removed pre-1.0
compatibility and revalidated the Verify and Release workflows, including the
offline handoff. Packaged defaults now enable web search and disable MCPO.
[GitHub release](https://github.com/lfech/local-ai-ferry/releases/tag/v0.10.0)

## 2026-11-30 — Local AI Ferry v0.9.0

Debian defaults to the system deployment. Added signed runtimes, Kilo Code
integration, and test progress with detailed logs.

## 2026-11-30 00:23 CET — Local AI Ferry v0.8.1

Fixed Debian deployment selection and restored Open Terminal's full tool palette.

## 2026-11-30 00:17 CET — Local AI Ferry v0.8.0

Shared package defaults for Debian, the wheel, and the standalone executable.
Moved installer caches under `dist/`, grouped backup and restore progress,
and made MCPO downloads continue after reporting individual failures.
Added configurable temporary APT test repositories and restored the LAN guide.
The full GPU-enabled checkout run passed all 376 tests.
[Test run](archive.tar.gz)

## 2026-11-29 — Local AI Ferry v0.7.0

Added offline MCPO tools for Open WebUI with explicit downloads, configurable
display names, and backup and restore support. Open Terminal switched to
scripts bundled in its image. Added combined standalone and Debian builds,
organized third-party licenses for commercial review, and expanded Open
WebUI documentation and function examples.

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
