# Threat model

What Local AI Ferry protects, against whom, and what it leaves to the host. It covers v0.16.0 and later.
Report a weakness as [SECURITY.md](../../SECURITY.md) describes.

[Architecture](architecture.md) · [Requirements](../specification/requirements.md) · [Secrets](configuration.md#secrets) ·
[Local network access](local-network.md) · [Quality assurance backlog](../records/quality-assurance.md)

## Situations

| | A: local network service | B: local host service |
| --- | --- | --- |
| Who reaches the web pages | Devices of the local network, after the owner set `[openwebui] bind_address` | Programs and accounts of the same host; every page listens on loopback, the default |
| Mode | Online or offline | Online or offline |
| Neighbours | Devices of people who are not attackers | Services and accounts of the host that are not attackers |

In both situations the neighbours mean no harm, but they **may run misconfigured software or malware**. So the model
trusts the people and not their programs: any device in A and any other process in B may send hostile requests.

One installation belongs to **one owner**: a host user and a group, which can be the same. The owner's account runs
`loaf`, owns the project folder and reaches Docker.

### Out of scope

- An attacker who already has root on the host, the owner's account or membership in the `docker` group. Docker access
  equals root, so malware running as the owner owns the deployment. Run untrusted software under another account.
- Physical access, and attacks on the kernel, the hypervisor or the GPU driver.
- Publishing a service on the internet. No situation above includes it.
- Hostile owners or administrators. Accounts of Open WebUI and Luntu are separated from each other, but not from the
  person who runs the host.

## What is protected

| Asset | Where |
| --- | --- |
| The host: root, files outside the deployment, other Docker deployments | Docker daemon, project, settings and backup folders |
| Chats, accounts, chat files | Volumes `chats` and `terminals` |
| Secrets | Settings database in the volume `luntu`; a readable copy in the folder of the service that uses it |
| Models, datasets, trainings | Volumes `models`, `models-research`, `research-datasets`, `models-training` |
| Exports | `[transfer] backup_dir` and every medium that carries a copy |

## Data flow and trust boundaries

Each box is a boundary: what crosses its edge is checked on the inner side.

```mermaid
flowchart LR
  subgraph out[Not trusted: network devices, other host processes]
    BROWSER[Browser]
  end
  subgraph chat[Chat services]
    WEBUI[Open WebUI] --> OLLAMA[Ollama]
    WEBUI --> TOOLS[MCPO, SearXNG]
    WEBUI -->|bearer key| TERM[terminal-server]
    CHATS[Chat containers: model output runs here]
  end
  subgraph research[Luntu]
    GATE[Sign-in gate] --> LUNTU[Luntu]
    LUNTU -->|typed commands, signed account| GUARD[luntu-guard]
    LUNTU -->|typed jobs, signed account| RUNNER[luntu-runner]
    WORKERS[Workers]
  end
  subgraph proxies[Docker socket proxies, without a network]
    PT[terminal-server-proxy]
    PG[luntu-guard-proxy]
    PR[luntu-runner-proxy]
  end
  subgraph host[Host]
    DOCKER[Docker daemon, root]
    FILES[Project, settings, backups]
    LOAF[loaf, owner account]
  end
  BROWSER -->|HTTP, sign-in| WEBUI
  BROWSER -->|HTTP on loopback, sign-in| GATE
  TERM --> PT --> DOCKER
  GUARD --> PG --> DOCKER
  RUNNER --> PR --> DOCKER
  DOCKER -.starts.-> CHATS
  DOCKER -.starts.-> WORKERS
  GUARD --> FILES
  LOAF --> DOCKER
  LOAF --> FILES
  FILES -->|export| MEDIUM[Medium, other host]
```

### Who reaches what

Services that are not named have none of the four.

| Service | Docker | Host files | Secrets | Route out |
| --- | --- | --- | --- | --- |
| `luntu-guard-proxy`, `luntu-runner-proxy`, `terminal-server-proxy` | Raw socket | The guard's proxy: the guard's folders, read-only. The runner's: the sources folder, read-only | None | No network at all |
| `luntu-guard` | Through its proxy | Settings and backup folders and five folders of the data folder, writable; the rest of the project, system settings and sources, read-only | The settings database and three keys | No |
| `luntu-runner` | Through its proxy | None | Two keys | No |
| `terminal-server` | Through its proxy | APT source, read-only | Its key; the chat database, read-only | No |
| Chat containers | No | APT source and repository, read-only | None | `[open_terminal] network`: `local` yes, `host` and `isolated` no |
| `open-webui` | No | No | The keys of the tools it calls | Yes, also in the offline profile, whose published port needs a routed network |
| `ollama-connected`, `ollama-download` | No | No | None | Yes |
| `ollama-offline`, `mcpo` | No | No | MCPO: its key | No |
| `searxng` | No | No | None | Yes |
| `luntu-ui` (Luntu) | No | Sources folder, read-only | Its keys, no account or settings database | No |
| `luntu-gate` | No | No | Its keys and the sessions | No |
| Workers of a download | No | No | None | Yes, only while the deployment is online |
| Other workers | No | One sources folder, read-only, for `prepare` | None | No |

## Threats

Likelihood and impact are for the two situations above, after the listed protection.

| # | Threat | Situation | Likelihood | Impact | Protection | State |
| --- | --- | --- | --- | --- | --- | --- |
| T1 | A program on another device or account signs in, or uses a page without signing in | A, B | Medium | High | Sign-in is on by default (WUI-5); Luntu locks a name after failures; only Open WebUI is meant for the network, the rest listens on loopback (NET-1) | Mitigated. **Never switch off `[openwebui] auth` in A** |
| T2 | A device listens to the traffic and takes passwords or sessions | A | Medium | High | None in loaf: the pages use HTTP | **Accepted** for a trusted network; otherwise put an HTTPS reverse proxy in front |
| T3 | A web page in the user's browser sends requests to Luntu | A, B | Low | High | The gate refuses other origins; sessions are bound to a path and namespace | Mitigated |
| T4 | A model, document or web result makes a chat run hostile commands | A, B | High | Medium | Each chat has its own container without Docker, with limits, dropped capabilities and only its account's folder (TRM-2, TRM-3) | Mitigated for the host. The account's own files stay exposed |
| T5 | A hostile command in a chat attacks the local network or the internet | A, B | Medium | Medium | `network = isolated` or `host`; loaf prints a note for `local` | **Owner's choice**: the shipped `local` has a route out, but the terminal server is off by default and open to administrators only |
| T6 | A taken-over terminal server controls the host | A, B | Low | High | `terminal-server-proxy` allows only chat containers, their networks and one volume | Mitigated |
| T7 | A taken-over runner controls the host | A, B | Low | High | `luntu-runner-proxy` allows only the worker template (RUI-10) | Mitigated |
| T8 | A taken-over command guard controls the host | A, B | Low | Critical | No published port, typed commands, signed accounts (CTL-2); `luntu-guard-proxy` refuses privileged containers, host namespaces, foreign resources, host paths outside its folders and writable mounts of the project's code | **Reduced, not closed**: see [below](#what-a-taken-over-command-guard-can-still-do) |
| T9 | A user of Luntu acts beyond the account's permissions | A, B | Low | High | The guard and the runner check the signed account themselves; an audit trail records it | Mitigated |
| T10 | A hostile model, dataset or package | A, B | Medium | High | Models and tools are pinned to a commit or hash; training and conversion run without a network, as a user without capabilities | Mitigated against changed downloads, not against a source that was hostile when it was pinned |
| T11 | A known vulnerability in a dependency | A, B | High | Medium | Digest-pinned images, Dependabot, the inventory and scan of each release ([Releases](releases.md)) | Mitigated while updates are installed. An offline host stays on its version until the next import |
| T12 | A changed or damaged export replaces data | A, B | Low | High | Import checks every member before any change, and refuses unsafe paths and links | Damage is found. **A deliberate change is found only by comparing the SHA-256 that you recorded apart** ([Transfer](transfer.md)) |
| T13 | A lost medium reveals an export | A, B | Medium | High | Files are readable by the owner and group only; `--encrypt` or `[transfer] encrypt_exports` [encrypts exports](transfer.md#encrypted-exports) | **Accepted**: encryption is off by default, and `loaf.json` stays readable |
| T14 | Another host account reads the project or the lock file | B | Medium | Medium | Files belong to the owner and the `docker` group, not to others | Mitigated |
| T15 | A failure, a full disk or a stopped daemon loses data during export or import | A, B | Medium | High | Staging, rollback and a recovery note; tests of each failure ([Transfer](transfer.md#what-a-failure-leaves)) | Mitigated |
| T16 | One device or chat uses up memory, disk or the GPU | A, B | Medium | Low | Limits on containers and processes; no disk quota without a volume driver that has one | **Accepted** |

### Why each service has its own proxy

The three proxies are one program with three policies. A proxy knows its client without a password: its socket lies in a volume
that only this client mounts. One shared proxy would have to tell its clients apart by tokens. A token can be stolen, logged or
copied, and a mistake in the one process would give the weakest client, the terminal server, the rights of the command guard.
It would also hold the folders of all three, and its failure would stop all three.

### What a taken-over command guard can still do

**Accepted** (author decision, 2026-12-28, formerly Issue 32). The command guard runs typed Compose, export and restore
commands. It needs Docker for them and writable settings and backup folders. So a taken-over guard process, or a fault in one of
its privileged helpers, can still end as root on the host. What reduces this risk:

- Only the three proxies mount the Docker socket, and they have no network. The runner's helpers mount subfolders; its proxy
  accepts the whole models volume writable only for the image's own rename and promote scripts.
- The guard's helpers cannot mount any host folder, and file and inspection paths stay in the configured folders.
- The gate signs the account of each call to the guard and the runner, and an audit trail records it.
- The guard sees the project's code read-only, and `loaf setup` compares the installer cache with hashes that the guard cannot
  change.

The proxy takes away the direct ways to root. The guard's work leaves indirect ones, and a proxy cannot close them:

1. **It builds, pulls and loads images.** It pulls base images only by digest, but it builds every image of the deployment, also `loaf/luntu`, which the proxies run. A changed image takes
   effect when the host next starts those services. **Accepted** (author decision, 2026-12-27).
2. **It writes the installer cache** (`data/install-cache`), because it restores the *Installers* part of an export.
   **Mitigated** since v0.17.0: `loaf setup` installs only packages whose SHA-256 the host recorded, and the guard sees that
   record read-only ([Checked installers](installation.md#checked-installers)). An owner who runs `loaf setup --accept-cache`
   without comparing the hashes gives this protection up.
3. **It writes the settings and the secret folders**, and reads every volume of the deployment. A changed folder setting, such
   as `[transfer] backup_dir`, decides what the guard may write after the next `loaf run luntu` on the host.
4. **It can exchange a folder for a link** between the proxy's check and Docker's start of the container.

It can **not** write the code that the owner runs: a source checkout and its `data/.venv` are read-only to the guard, and its
proxy refuses containers that mount them writable. Of the project it writes only the settings folder, the backup folder and
`state`, `model-exports`, `logs`, `install-cache` and `luntu-package` in the data folder.

So the guard is still a service to protect: nothing but Luntu and the gate reaches it, and it runs no text that either
sends.

## What "offline" means

A new deployment starts in the online mode, because it has to build its images first. Switch to offline in Luntu's
Overview or with `loaf run offline` when everything is prepared.

The offline mode is a **function, not an isolation**. `loaf run offline` starts and serves without the internet:

- loaf downloads nothing, starts only local images and switches off the cloud features and downloads of Ollama and Open
  WebUI. Ollama, Luntu, its workers, MCPO and OpenLIT have no route out.
- Open WebUI and SearXNG keep a routed network, and so do chat containers with `network = local`. If the host can reach
  the internet, these containers can.

A guarantee that nothing leaves the host needs the host: disconnect it, or block forwarded traffic of Docker's bridges.
Docker writes its own firewall rules, so a rule must sit in the chain `DOCKER-USER` to apply to containers.
[Docker and firewalls](https://docs.docker.com/engine/network/packet-filtering-firewalls/)

## What the owner must do

| | Situation A | Situation B |
| --- | --- | --- |
| Sign-in | Keep `[openwebui] auth = true`; create the first account before you publish the page | Keep it on as well: other accounts of the host reach loopback |
| Network | Bind one address, not `0.0.0.0`; allow only the local network in the firewall | Leave every `bind_address` on `127.0.0.1` |
| Terminals | `network = isolated`, or `host` with a mirror | The same, if models read content from outside |
| Docker | Only the owner in the group `docker` | The same |
| Secrets | [Encrypt them](configuration.md#encrypt-the-secrets) after the first sign-in | The same |
| Updates | Import a new release regularly, also offline ([Releases](releases.md)) | The same |

## Tests

| Threats | Tests |
| --- | --- |
| T6, T7, T8 | `test_dockerproxy`, `test_proxypolicies`; `test_terminal_server` runs the real provisioner through its proxy |
| T3, T9 | `test_luntu_gate`, `test_guard`, `test_luntu_runner` |
| T4, T5 | `test_terminal_server` |
| T11 | `test_inventory`, the workflow `upstream-versions.yml`, `scripts/vulnerability-scan.py` and the [security record](../records/security.md) |
| T12, T15 | `test_transfer`, `test_interrupted_import`, `test_transfer_failures` |

Review this model when a service gets a new network, mount or secret, and before each release that adds a service.
