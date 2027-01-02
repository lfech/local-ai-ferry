# AMD GPU acceleration support

**Architecture proposal · Native Debian & WSL 2 Debian**

| | |
|---|---|
| Project | [Local AI Ferry (LoAF)](https://github.com/lfech/local-ai-ferry) |
| Status | Partly implemented on 2026-12-02 (ROCm native and WSL2, experimental) — pending hardware validation. See [Implementation status](#implementation-status) |
| Scope | Python orchestration, Docker Compose, Ollama images, setup, diagnostics, offline transfer |
| Target | Debian 12/13 on amd64, native and WSL 2 |
| Date | 2026-12-02 |

> [!IMPORTANT]
> **Recommendation:** Keep Ollama as the inference engine. Introduce a small hardware acceleration resolver, platform-specific Compose overlays and pinned ROCm image recipes. Target native ROCm and ROCDXG under WSL 2 first; consider Vulkan as a secondary backend.
>
> Debian Radeon support, particularly on WSL 2, is an engineering target, not a claim of official AMD support or demonstrated LoAF compatibility.

## Contents

1. [Objectives and constraints](#1-objectives-and-constraints)
2. [System architecture](#2-system-architecture)
3. [AMD GPU runtime architecture](#3-amd-gpu-runtime-architecture)
4. [Python backend abstraction](#4-python-backend-abstraction)
5. [Configuration and CLI](#5-configuration-and-cli)
6. [Docker Compose integration](#6-docker-compose-integration)
7. [Ollama image build strategy](#7-ollama-image-build-strategy)
8. [GPU detection and diagnostics](#8-gpu-detection-and-diagnostics)
9. [Offline deployment and portable backups](#9-offline-deployment-and-portable-backups)
10. [ROCm versus Vulkan](#10-rocm-versus-vulkan)
11. [Verification strategy](#11-verification-strategy)
12. [Development roadmap](#12-development-roadmap)
13. [Architectural decisions](#13-architectural-decisions)
14. [Risks and open questions](#14-risks-and-open-questions)
15. [References](#15-references)

---

## 1. Objectives and constraints

LoAF orchestrates container-based AI services on connected machines and transfers them to disconnected systems. Its existing design already separates model acquisition from serving, provides layered INI configuration, supports configurable Ollama images and preserves application data through backup and restore. AMD GPU support should extend these mechanisms rather than introduce a parallel deployment architecture. [1–4]

### Goals

- Enable AMD GPU inference on native Debian and WSL 2 Debian.
- Preserve CPU and NVIDIA CUDA operation, including existing CUDA 12/13 recipes.
- Keep online/offline serving, model acquisition and hardware acceleration independent.
- Allow a CPU-only preparation host to build and export AMD runtime images.
- Preserve shared model storage, WebUI data, network isolation, lifecycle semantics and offline restoration.
- Detect runtime incompatibilities before normal serving; verify actual GPU model offloading.
- Avoid requiring users to understand native versus WSL-specific device passthrough in normal operation.

### Non-goals

No replacement of Ollama, introduction of a second inference engine, new model format, general-purpose plugin framework, mandatory Docker Desktop installation or immediate ROCm image minimisation. Vulkan and multi-runtime bundles are optional extensions, not first-release prerequisites.

### Existing mechanisms to retain

| Mechanism | Required behaviour |
|---|---|
| Python launcher | Standard-library implementation, packaged resources and layered configuration |
| Compose | Shared application topology, mutually exclusive serving profiles and locally available images |
| Lifecycle | Per-directory lock, validation before service changes, stop competing profiles before shared-volume transitions |
| Diagnostics | Disposable, network-disabled probe containers |
| CLI | Dry-run, verbose output, readiness timeout, error handling and existing CPU-mode behaviour |
| Backup/restore | Portable models, data, configuration, images and installer cache; archive verification without Docker |
| Applications | Ollama, Open WebUI, optional MCPO, Open Terminal and SearXNG |

## 2. System architecture

The primary design principle is to separate three orthogonal concerns: **serving mode**, **compute backend** and **host platform**.

```mermaid
flowchart TD
    CLI["LoAF CLI / INI configuration"] --> R["Backend resolver<br/>Host detection · GPU probe · image selection"]
    R --> CPU[CPU]
    R --> CUDA[CUDA]
    R --> ROCM[ROCm]
    R -.-> VK[Vulkan]
    CPU --> P["Platform-specific deployment plan"]
    CUDA --> P
    ROCM --> P
    VK -.-> P
    P --> N["Native Debian<br/>KFD / DRM / native driver"]
    P --> W["WSL 2 Debian<br/>DXG / Windows GPU driver"]
    N --> C["Common Compose topology<br/>Ollama · WebUI · optional services"]
    W --> C
    C --> D[("Shared models · volumes · backup / restore")]
    classDef control fill:#2563eb,color:#fff,stroke:#1d4ed8;
    classDef cpu fill:#475569,color:#fff,stroke:#334155;
    classDef nvidia fill:#4d7c0f,color:#fff,stroke:#365314;
    classDef amd fill:#b91c1c,color:#fff,stroke:#991b1b;
    classDef future fill:#7c3aed,color:#fff,stroke:#6d28d9,stroke-dasharray: 4 3;
    classDef data fill:#0f766e,color:#fff,stroke:#115e59;
    class R,P control;
    class CPU cpu;
    class CUDA nvidia;
    class ROCM amd;
    class VK future;
    class C,D data;
```

| Dimension | Values | Responsibility |
|---|---|---|
| Serving mode | `online`, `offline`; separate download profile | Network and service topology |
| Compute backend | `cpu`, `cuda`, `rocm`, later `vulkan` | Inference runtime and image |
| Platform | `native`, `wsl2` | Driver interface, device mapping and host prerequisites |

These dimensions are resolved independently; for example, `offline + rocm + wsl2` is a valid target. A Compose profile should describe service behaviour, not every possible hardware combination. This avoids a proliferation of profiles such as `offline-amd-wsl` and `online-amd-native`.

## 3. AMD GPU runtime architecture

### Native Debian versus WSL 2

Native Linux exposes AMD hardware through the kernel's `amdgpu` driver, Kernel Fusion Driver (KFD) and DRM render nodes. WSL 2 exposes a virtualised GPU interface backed by the Windows driver. The ROCm userspace runtime must use the appropriate transport. [5–8]

```mermaid
flowchart TB
    subgraph Native[Native Debian]
        direction TB
        A[Ollama / HIP] --> B[ROCm runtime]
        B --> C["/dev/kfd + /dev/dri"]
        C --> D[Linux amdgpu driver]
        D --> E[AMD GPU]
    end
    subgraph WSL[WSL 2 Debian]
        direction TB
        F[Ollama / HIP] --> G["ROCm + librocdxg"]
        G --> H["/dev/dxg + DXCore"]
        H --> I[Windows AMD driver / WDDM]
        I --> J[AMD GPU]
    end
    classDef runtime fill:#2563eb,color:#fff,stroke:#1d4ed8;
    classDef gpu fill:#b91c1c,color:#fff,stroke:#991b1b;
    class A,B,F,G runtime;
    class E,J gpu;
```

| Characteristic | Native Debian | WSL 2 Debian |
|---|---|---|
| Kernel/driver path | Linux `amdgpu`, KFD, DRM | Windows WDDM and Linux DXG interface |
| Compute runtime | ROCm / HIP | ROCm / HIP with ROCDXG |
| Device passthrough | `/dev/kfd`, `/dev/dri` | `/dev/dxg` |
| Additional libraries | ROCm userspace | `librocdxg`, `libdxcore`, ROCDXG device-ID configuration |
| Host prerequisites | Supported kernel, firmware, device access | Compatible Windows AMD driver, WSL kernel, DXCore |
| Linux AMD kernel module installation | Required driver support, normally from the Linux kernel | Do not install a native AMD kernel driver inside WSL |
| Standard Ollama ROCm image | Documented upstream deployment pattern | Requires integration and compatibility testing |

### Why ROCDXG?

AMD introduced production support for its open-source ROCDXG solution with Adrenalin 26.2.2 and ROCm 7.2.1. ROCDXG bridges ROCm to the Windows GPU driver via DXCore, avoiding the legacy Linux Radeon driver packaging requirement for WSL compute. [5, 6]

For a new LoAF feature, target ROCDXG rather than the older roc4wsl mechanism. These release numbers describe the introduction of the technology; they are not a recommendation to pin those exact versions. Select an internally consistent, tested combination of Ollama, ROCm, ROCDXG and Windows driver.

> [!WARNING]
> AMD's published WSL support matrices list supported Ubuntu releases, not Debian. Several native Radeon configurations also exclude Debian from their supported operating systems, even when certain Instinct devices have Debian support. [7–9] An Ubuntu-based ROCm container on a Debian host may avoid userspace distribution incompatibilities, but does not guarantee kernel, driver, runtime or GPU compatibility. Validate each target independently.

## 4. Python backend abstraction

Use a small strategy-based implementation with dataclasses and ordinary functions. Avoid scattering GPU-specific branches through `cli.py` or introducing an elaborate class hierarchy.

### Proposed package structure

```text
python-package/src/loaf/
├── cli.py                         # Integrate resolver and existing lifecycle
├── acceleration/                  # NEW
│   ├── __init__.py                # Public interface
│   ├── detect.py                  # Host, platform and candidate detection
│   ├── resolve.py                 # Selection, validation, deployment plan
│   ├── cpu.py                     # CPU backend
│   ├── cuda.py                    # Extract existing NVIDIA handling
│   ├── rocm.py                    # Native and WSL-specific AMD handling
│   └── vulkan.py                  # Optional later backend
└── data/
    ├── docker/
    │   └── ollama/
    │       └── Dockerfile          # Extend existing image recipes
    └── acceleration/              # NEW: packaged Compose overlays
        ├── cpu.yaml
        ├── cuda.yaml
        ├── rocm-native.yaml
        ├── rocm-wsl.yaml
        └── vulkan-native.yaml     # Optional later backend
```

File and module names are proposed; adapt to existing source conventions during implementation. Bundle overlay resources in the wheel and source distribution alongside the existing Compose resources.

### Common backend contract

```python
from dataclasses import dataclass
from enum import Enum


class Backend(str, Enum):
    CPU = "cpu"
    CUDA = "cuda"
    ROCM = "rocm"
    VULKAN = "vulkan"


class Platform(str, Enum):
    NATIVE = "native"
    WSL2 = "wsl2"


@dataclass(frozen=True)
class AccelerationPlan:
    backend: Backend
    platform: Platform
    image: str
    compose_overlays: tuple[str, ...]
    environment: tuple[tuple[str, str], ...]
```

This is an illustrative minimal contract. A build/transfer target can use the same backend identity and image-selection rules without requiring local hardware probes. A serving plan additionally requires host capability validation. Do not make a CPU-only preparation host resolve an AMD deployment against its own GPU.

```mermaid
flowchart LR
    A["Config + CLI overrides"] --> B["Resolve target backend / image"]
    B --> C["Build / export plan"]
    B --> D["Serving plan"]
    E["Local platform + runtime probes"] --> D
    C --> F["Existing build / backup lifecycle"]
    D --> G["Existing Compose lifecycle"]
    classDef blue fill:#2563eb,color:#fff,stroke:#1d4ed8;
    class B,D blue;
```

| Existing workflow | Integration |
|---|---|
| `run` | Resolve requested backend, validate local runtime, select overlay and start serving |
| `restart` | Retain resolved active backend and platform; inspect Docker under the existing lock |
| `status` | Report requested and active backend, runtime and GPU offload evidence |
| `build` | Resolve target image without local GPU requirement |
| `setup` | Install/cache target-specific prerequisites where applicable |
| `backup` / `restore` | Preserve selected runtime assets; re-resolve host-specific details if temporary serving is necessary |
| `download` | Retain hardware-independent model acquisition |

Keep the existing per-directory lock across backend and profile transitions. Use the same Compose project identity and named volumes for all hardware variants. Persist or label the resolved deployment identity so that `restart`, `stop` and `status` can reconstruct the active configuration instead of trusting a changed INI file.

## 5. Configuration and CLI

Extend the existing configuration sections and override mechanism rather than create another user-managed configuration file.

### Proposed INI extension

```ini
[ollama]
backend = auto
platform = auto

context_length = 16384
startup_timeout = 60

cuda_visible_devices =
rocr_visible_devices =
vulkan_visible_devices =

[images]
ollama_image = auto
```

The context length and startup timeout are illustrative settings from the initial proposal, not new required defaults. Preserve existing settings and actual readiness-timeout semantics; the documented CLI `--wait-timeout` currently defaults to 300 seconds. [2]

| Key | Accepted values / meaning |
|---|---|
| `backend` | `auto`, `cpu`, `cuda`, `rocm`, `vulkan` |
| `platform` | `auto`, `native`, `wsl2`; normally detected |
| `ollama_image` | `auto`, existing image recipes, compatible external images |
| `cuda_visible_devices` | NVIDIA indices or UUIDs, mapped to existing CUDA selection mechanism |
| `rocr_visible_devices` | AMD device IDs/indices or UUIDs, where the runtime supports them |
| `vulkan_visible_devices` | Vulkan indices; mapped to `GGML_VK_VISIBLE_DEVICES` |

**Important:** Empty visibility configuration means unrestricted selection; omit the environment variable entirely when unset. An empty visibility variable can hide GPUs. Validate conflicting explicit backend and image selections rather than silently reinterpret them.

The existing compact CPU, CUDA 12 and CUDA 13 recipes and explicit external image references remain supported. The earlier repository review identified a possible CUDA 12 versus CUDA 13 default discrepancy between documentation and shipped configuration; verify against the implementation checkout and reconcile during migration, without changing defaults accidentally.

### Proposed CLI

```bash
# Explicit AMD GPU serving
loaf run offline --backend rocm

# Select a validated local backend
loaf run offline --backend auto

# Explicit NVIDIA GPU serving
loaf run offline --backend cuda

# CPU-only serving
loaf run offline --backend cpu

# Backward-compatible existing shorthand
loaf run offline --cpu

# Optional backend diagnostics
loaf status --backend rocm
```

All `--backend`, `--backends` and platform override examples in this proposal are proposed interfaces, not guaranteed existing commands. Define and document exact argument placement in the implementation.

### Selection and fallback policy

```mermaid
flowchart TD
    A["Resolve CLI / INI / legacy defaults"] --> B{"Explicit backend?"}
    B -- Yes --> C["Select requested backend"]
    B -- No / auto --> D["Detect platform and available GPU candidates"]
    D --> Q{"GPU candidates present?"}
    Q -- Yes --> E["Choose candidate deterministically"]
    Q -- No --> CPU["Select CPU and report selection"]
    CPU --> F
    E --> F["Validate image + device access + runtime"]
    C --> F
    F --> G{"Probe successful?"}
    G -- Yes --> H["Start selected deployment"]
    G -- No --> I{"Auto and another GPU candidate?"}
    I -- Yes --> E
    I -- No --> J["Fail with diagnostics<br/>Offer explicit CPU alternative"]
    H --> K{"GPU requested?"}
    K -- No --> L["CPU serving ready"]
    K -- Yes --> M["Verify actual GPU model offloading"]
    M --> N{"GPU offload confirmed?"}
    N -- Yes --> O["GPU serving ready"]
    N -- No --> J
    classDef ok fill:#166534,color:#fff,stroke:#14532d;
    classDef error fill:#b91c1c,color:#fff,stroke:#991b1b;
    class L,O ok;
    class J error;
```

Proposed defaults and migration rules:

- Explicit backend selection overrides auto detection. A legacy `--cpu` remains an alias for explicit CPU selection; reject contradictory CLI flags.
- Existing configurations without the new key retain their historical CUDA behaviour initially. New installations can adopt `auto` after verification.
- Auto mode uses a documented deterministic candidate order (e.g. CUDA, ROCm, then optional Vulkan). Mixed-vendor selection can be overridden explicitly. Do not infer the fastest backend from vendor name alone.
- In auto mode, a host with no GPU candidates may select CPU with an explicit informational message. A GPU candidate that fails validation must not silently degrade to CPU. Explicit GPU requests fail clearly if GPU inference is unavailable.
- Missing offline images are errors, never triggers for automatic pulling. A GPU selection must not implicitly change network topology.
- Restart reuses the active resolved backend. Changing backend requires an explicit lifecycle transition.

## 6. Docker Compose integration

Retain one common Compose topology and select a mutually exclusive hardware overlay at runtime. Move GPU device reservations, backend-specific environment settings and device mappings out of the common serving definition. Preserve CPU operation without inherited GPU requirements.

### Existing profile topology (unchanged)

| Profile | Services | Network purpose |
|---|---|---|
| `download` | `ollama-online` | Outbound model acquisition |
| `online` | `ollama-connected`, `open-webui-online` | Connected serving |
| `offline` | `ollama-offline`, `open-webui` | Internal inference network; retain existing WebUI access design |
| `terminal` | `terminal-server` | Optional terminal control |
| `mcpo` | `mcpo` | Optional internal MCP control |
| `web-search` | `searxng` | Optional search service; outbound access where enabled |

The downloader remains hardware-independent. It should not inherit serving GPU requirements. Preserve existing optional-service controls and dependency ordering. Offline inference isolation is not equivalent to every optional WebUI service being disconnected; retain the project's existing network policy. [2]

### Native ROCm overlay

`acceleration/rocm-native.yaml`

```yaml
x-rocm: &rocm
  devices:
    - /dev/kfd:/dev/kfd
    - /dev/dri:/dev/dri
  environment:
    OLLAMA_VULKAN: "0"

services:
  ollama-connected:
    <<: *rocm

  ollama-offline:
    <<: *rocm
```

This follows Ollama's documented native AMD Docker deployment pattern. [10] Standard Linux device passthrough is sufficient in principle; an NVIDIA-style container runtime is not required for this basic path. If the container runs as non-root, derive supplementary group IDs from the target host's actual device ownership and add them to the overlay. Do not use blanket privileged mode. A narrower render-node mapping can be considered after compatibility validation.

### WSL 2 ROCm overlay

`acceleration/rocm-wsl.yaml`

```yaml
x-rocm-wsl: &rocm-wsl
  devices:
    - /dev/dxg:/dev/dxg
  volumes:
    - /usr/lib/wsl/lib/libdxcore.so:/usr/lib/libdxcore.so:ro
    - /opt/rocm/lib/librocdxg.so:/usr/lib/librocdxg.so:ro
    - /opt/rocm/share/rocdxg/dids.conf:/usr/share/rocdxg/dids.conf:ro
  environment:
    HSA_ENABLE_DXG_DETECTION: "1"
    OLLAMA_VULKAN: "0"

services:
  ollama-connected:
    <<: *rocm-wsl

  ollama-offline:
    <<: *rocm-wsl
```

These mappings follow AMD's ROCDXG container integration example. ROCm releases before 7.13 require explicit DXG detection enablement. [5] Treat the paths and environment settings as version-dependent: preflight source existence, library SONAME resolution, architecture and runtime ABI compatibility. Prefer long-form bind definitions with `create_host_path: false` in the final overlay to prevent missing library files from becoming directories.

Longer term, bundle the pinned ROCDXG library and its device-ID configuration in the WSL-specific image where packaging and compatibility permit. DXCore remains supplied by the WSL host. Preserve proper loader search paths; do not overwrite incompatible bundled libraries indiscriminately.

> [!NOTE]
> Both overlays are illustrative, untested snippets. Image references and optional device visibility variables are injected by the resolver; they are intentionally not hardcoded here. The exact upstream Vulkan-disable semantics must be checked against the pinned Ollama release. The common Compose file must be free of inherited CUDA reservations for these overlays to work.

### Resulting Compose command

The launcher would assemble the equivalent of:

```bash
docker compose \
    -f compose.yaml \
    -f acceleration/rocm-wsl.yaml \
    --profile offline \
    up -d --no-build --pull never
```

Before `up`, validate the final merged configuration with `docker compose config`. Use the same ordered file set, environment, profiles, project name and project directory for all subsequent lifecycle commands. Compose resolves relative paths against the base project context; package overlay files accordingly. Preserve readiness waits and existing service-transition semantics.

### Host setup responsibilities

| Target | Required action |
|---|---|
| Native Debian | Verify `amdgpu`, supported firmware/kernel, KFD and render nodes, device permissions; cache required Debian-compatible packages if necessary |
| WSL 2 Debian | Verify WSL 2, Windows AMD driver, `/dev/dxg`, DXCore and pinned ROCDXG components; do not install native Linux AMD kernel drivers |
| Container image | Provide compatible ROCm userspace and Ollama GPU runner; include or mount matched ROCDXG on WSL |
| Docker Engine | Retain native Docker Engine in Debian/WSL and validate actual daemon device access; do not assume Docker Desktop paths are equivalent |

## 7. Ollama image build strategy

The existing LoAF Ollama Dockerfile already selects CPU, CUDA 12 and CUDA 13 build variants using shared layers. Extend that mechanism with pinned upstream ROCm images. [3]

```mermaid
flowchart TD
    A["Pinned Ollama release / runtime sources"] --> B["Existing compact base"]
    A --> C["Upstream full ROCm image"]
    B --> D[loaf-ollama-cpu]
    B --> E[loaf-ollama-cuda12]
    B --> F[loaf-ollama-cuda13]
    C --> G[loaf-ollama-rocm]
    G --> H["Native overlay<br/>KFD / DRM"]
    G --> I["WSL overlay<br/>DXG / host libraries"]
    G -.->|If separate packaging required| J[loaf-ollama-rocm-wsl]
    J --> I
    B -.->|Later| K[loaf-ollama-vulkan]
    classDef amd fill:#b91c1c,color:#fff,stroke:#991b1b;
    classDef nv fill:#4d7c0f,color:#fff,stroke:#365314;
    classDef future fill:#7c3aed,color:#fff,stroke:#6d28d9,stroke-dasharray: 4 3;
    class C,G,J amd;
    class E,F nv;
    class K future;
```

| Recipe (proposed local names) | Purpose | Priority |
|---|---|---|
| `loaf-ollama-cpu` | Existing CPU inference | Retain |
| `loaf-ollama-cuda12` | Existing NVIDIA runtime | Retain |
| `loaf-ollama-cuda13` | Existing NVIDIA runtime | Retain |
| `loaf-ollama-rocm` | Native ROCm and potentially WSL with host-mounted ROCDXG | P1 |
| `loaf-ollama-rocm-wsl` | WSL-specific ROCm packaging if required | P1, conditional |
| `loaf-ollama-vulkan` | Broader hardware compatibility | P2, conditional |

Initially derive from a full upstream Ollama ROCm image pinned by immutable digest, rather than manually extracting individual GPU libraries. Only minimise image size after inference and offline restore are validated. A single ROCm image plus two platform overlays is preferred if the binary compatibility is demonstrated; a separate WSL image is a justified fallback.

Keep build inputs and resulting image IDs/digests in the transfer manifest. A build must not execute a required GPU test on the preparation machine. A ROCm image's CPU path may be used for preparation only after testing; otherwise include the existing CPU recipe as a separate image.

### Feasibility commands (outside LoAF)

Example for native Linux after downloading a pinned upstream image and preparing a local test model. Substitute the verified digest and model name; use a scratch volume, not live LoAF volumes.

```bash
IMAGE='ollama/ollama@sha256:<verified-rocm-image-digest>'
docker run -d --name loaf-rocm-probe --network none \
  --device /dev/kfd --device /dev/dri \
  -v loaf-probe-models:/root/.ollama \
  "$IMAGE"

MODEL='<local-test-model>'
docker exec loaf-rocm-probe ollama run "$MODEL" 'Reply with OK.'
docker exec loaf-rocm-probe ollama ps
docker logs loaf-rocm-probe
docker rm -f loaf-rocm-probe
```

Prepare the scratch model volume separately while connected, then perform the test with no network. Repeat on WSL using `/dev/dxg`, the ROCDXG/DXCore mounts and version-dependent settings from Section 6, without the native KFD/DRM mappings. This is a feasibility gate, not a verified installation script.

## 8. GPU detection and diagnostics

**Device presence is not evidence of working GPU inference.** In particular, `/dev/dxg` does not identify the GPU vendor and an operational Ollama API can still be serving entirely on the CPU.

Extend the existing disposable network-disabled diagnostic container mechanism, keeping host dependencies minimal. [2]

| Stage | Native AMD | WSL 2 AMD |
|---|---|---|
| 1. Platform | Kernel and OS information | WSL kernel identification, confirm WSL 2 |
| 2. Device | KFD and DRM nodes | DXG node and required libraries |
| 3. Vendor | PCI/sysfs where available | Runtime enumeration, not DXG alone |
| 4. Runtime | HIP/HSA enumeration | HIP/HSA enumeration via ROCDXG |
| 5. Ollama | ROCm runner discovery | ROCm runner discovery with compatible DXG runtime |
| 6. Inference | GPU layer offloading | GPU layer offloading |
| 7. Offline readiness | Images, assets and model available locally | Images, assets and model available locally |

```mermaid
flowchart LR
    A[Platform] --> B[Devices]
    B --> C[Runtime probe]
    C --> D[Ollama discovery]
    D --> E[Model inference]
    E --> F[Verify VRAM / offload]
    F --> G[Ready]
    classDef ok fill:#166534,color:#fff,stroke:#14532d;
    class G ok;
```

Run the probe with the selected image or a matched diagnostic image, the same device mappings and library mounts, and no outbound network. Inspect the actual Docker daemon's view of devices; host-only checks are insufficient if the daemon runs in a different environment.

### Illustrative `loaf status` output

```text
$ loaf status

Host platform                  WSL 2
Distribution                   Debian 13 (amd64)
Requested backend              auto
Resolved backend               ROCm
Compute device                 AMD Radeon RX 7900 XTX
GPU architecture               gfx1100
VRAM                           24 GiB
Runtime transport              ROCDXG
Serving mode                   offline

Device passthrough             PASS
ROCm runtime initialization    PASS
Ollama GPU discovery           PASS
GPU model offloading           PASS
Offline image availability     PASS
```

The hardware and PASS results above are examples, not measured results. Record actual detected GPU, runtime versions and errors. If no model is loaded, report offload verification as `NOT TESTED`, not `PASS`; a deliberate diagnostic inference can establish proof without making routine status checks expensive or disruptive.

For acceptance testing, use the existing lightweight Granite 350M model if available (or another explicitly staged small model). Send a deterministic short inference request, inspect `ollama ps` and Ollama logs for GPU placement, and inspect `/api/ps` for nonzero `size_vram`. [11, 12] The presence of VRAM usage alone is not proof of full GPU offloading. Record the expected offload level and confirm the selected device/backend, not just some GPU on a mixed-vendor system.

Example diagnostic queries from an appropriate existing local access path:

```bash
# Illustrative only: run from the serving container or a permitted client.
ollama ps
```

```http
GET /api/ps
```

```json
{
  "models": [
    {
      "name": "<staged-test-model>",
      "size_vram": 123456789
    }
  ]
}
```

The numeric field value is illustrative. Do not expose a new host port just for diagnostics. Define a clear failure for GPU initialization or actual offloading failures, preserve logs and provide actionable remediation such as selecting `--backend cpu` explicitly.

## 9. Offline deployment and portable backups

A backup prepared on NVIDIA hardware — or on a CPU-only host — should be deployable to an AMD destination without downloading anything, provided the target runtime, prerequisites and model data were included in the preparation process.

```mermaid
flowchart TD
    A["Connected preparation host<br/>CPU / NVIDIA / AMD"] --> B["Build target runtime and acquire models"]
    B --> Z["LoAF transfer archive"]
    Z --- M[(Model blobs and manifests)]
    Z --- U[(WebUI data and configuration)]
    Z --- I[Common application images]
    Z --- R[Target ROCm / CUDA / CPU images]
    Z --- P[Target installer assets and manifest]
    Z --> N["Native Debian destination<br/>ROCm / KFD"]
    Z --> W["WSL 2 Debian destination<br/>ROCm / DXG"]
    N --> V[Resolve destination hardware and validate]
    W --> V
    V --> O[Offline inference]
    classDef archive fill:#0f766e,color:#fff,stroke:#115e59;
    classDef amd fill:#b91c1c,color:#fff,stroke:#991b1b;
    class Z,M,U,I,R,P archive;
    class N,W amd;
```

LoAF already supports backup of Docker images, installer assets, models and application state, including Docker and NVIDIA prerequisites in its installer cache. Extend the existing transfer format instead of creating an AMD-specific archive. [1, 2, 4]

| Asset | Portability requirement |
|---|---|
| Model blobs and manifests | Shared between CPU, CUDA and ROCm; no duplication by vendor |
| Modelfiles and model definitions | Preserve offline replay and restoration |
| WebUI data and config | Restore unchanged except host-specific acceleration settings |
| Common images | Include all required service images |
| Runtime images | Include the chosen target image and CPU image if independently needed |
| Target installers | Cache required distribution/architecture-specific assets and pinned ROCDXG packages if host installation is used |
| Windows-side requirements | Document compatible Windows driver and WSL prerequisites; these are not installed by a Debian package manager |
| Archive metadata | Record runtime identity, platform qualification, architecture, version/digest and prerequisites |

### Proposed preparation workflow

```bash
loaf setup
loaf build --backend rocm
loaf download
loaf run offline --cpu
loaf backup
```

These are conceptual commands. `setup` and `backup` must operate on the selected **target** assets rather than infer them solely from the current host or running CPU image. Confirm the archive includes the ROCm runtime after CPU serving. Build or include the CPU variant separately if the ROCm image cannot supply a tested CPU path.

For the first implementation, one prepared GPU runtime per archive is sufficient, plus CPU runtime where needed. A later extension can prepare multiple backends:

```bash
loaf build --backends cpu,cuda,rocm
loaf backup
```

### Illustrative manifest extension

```json
{
  "runtime_variants": [
    {
      "backend": "rocm",
      "platforms": ["native", "wsl2"],
      "architecture": "amd64",
      "ollama_version": "<validated-version>",
      "rocm_version": "<validated-version>",
      "image_digest": "sha256:<validated-digest>"
    }
  ]
}
```

This is not a proposed breaking archive format migration; extend or version the actual schema according to existing compatibility rules. A platform declaration must reflect demonstrated compatibility. A native-only image must not be declared WSL-compatible until tested. Record ROCDXG version and Windows driver compatibility for WSL-qualified variants, and the required CPU image if applicable.

### Destination resolution

The destination must independently resolve local device paths, supplementary group IDs, runtime availability, GPU visibility and driver interfaces. Do not blindly restore the preparation host's hardware-specific values. Keep portable user intent separate from detected host state. A restored explicit backend policy that conflicts with destination hardware should produce a useful error or require an explicit override.

The archive cannot repair unsupported firmware, an incompatible kernel or an unprepared Windows GPU driver. Establish these host prerequisites before disconnecting. Verify archive integrity and asset completeness before changing the destination deployment.

## 10. ROCm versus Vulkan

Vulkan is a useful candidate for a secondary backend because official ROCm support depends on the exact GPU, operating system, driver and kernel. Native Debian may support a GPU through Mesa/RADV even where its particular Radeon/ROCm combination is not officially qualified. [7–9, 13]

| Criterion | Native ROCm | WSL 2 ROCm | Native Vulkan |
|---|---|---|---|
| AMD compute-specific optimisation | Strong | Strong in principle | General-purpose GPU compute |
| GPU compatibility | Version/GPU-dependent | Additional Windows/WSL restrictions | Potentially broader |
| Host integration | Moderate | Higher | Potentially simpler |
| Runtime payload | Typically large | Typically large | Potentially smaller |
| Debian Radeon support | LoAF validation needed | LoAF validation needed | Promising alternative, validation needed |
| Development priority | P1 | P1 | P2 |

### Qualitative priority chart

```mermaid
flowchart LR
    subgraph P1["P1 — Primary delivery"]
        A[Native ROCm]
        B[WSL 2 ROCm / ROCDXG]
    end
    subgraph P2["P2 — Compatibility extension"]
        C[Native Vulkan]
    end
    subgraph Research["Separate feasibility work"]
        D[WSL Vulkan]
    end
    A --> C
    B -.-> D
    classDef primary fill:#b91c1c,color:#fff,stroke:#991b1b;
    classDef secondary fill:#7c3aed,color:#fff,stroke:#6d28d9;
    class A,B primary;
    class C,D secondary;
```

Ollama provides Vulkan GPU support and `GGML_VK_VISIBLE_DEVICES` for device selection. [10, 13] The precise enablement and packaging behaviour depends on the pinned Ollama release. Native Vulkan may use appropriate DRM render nodes and driver userspace; WSL Vulkan requires separate validation of the virtual graphics stack. Do not assume the native Vulkan overlay works under WSL or that Vulkan outperforms ROCm.

The comparison is qualitative, not a measured benchmark. Collect actual image size, prompt processing throughput, generation throughput, peak VRAM use and load time after both primary backends work. Use the same model, quantisation, prompt, context length, GPU, offload target and software versions wherever comparable.

## 11. Verification strategy

### Acceptance matrix

| ID | Test case | Expected result |
|---|---|---|
| T01 | Native Debian 12 + NVIDIA | Existing CUDA behaviour retained |
| T02 | Native Debian 13 + NVIDIA | Existing CUDA behaviour retained |
| T03 | WSL 2 Debian + NVIDIA | Existing CUDA behaviour retained |
| T04 | Native Debian 12/13 + AMD | Actual GPU inference on each qualified configuration |
| T05 | WSL 2 Debian 12/13 + AMD | Actual GPU inference via ROCDXG on each qualified configuration |
| T06 | CPU-only preparation host | AMD runtime builds and exports without a GPU |
| T07 | GPU missing / device inaccessible | Actionable diagnostic failure for explicit GPU request |
| T08 | Explicit CPU mode | No GPU dependency or inherited device mappings |
| T09 | Incompatible ROCm/ROCDXG | Detected before declaring GPU serving ready |
| T10 | Backup/restore to AMD destination | No image pulls, downloads or undeclared dependencies |
| T11 | Backend switch | Models and WebUI data retained; competing services stopped |
| T12 | Restart | Active backend and platform retained |
| T13 | Offline network isolation | Existing inference and optional-service policy unchanged |
| T14 | Offline restore and Modelfile replay | Successful without network access |
| T15 | GPU visibility unset/set | Default unrestricted selection or requested device selection |
| T16 | Missing offline image or library | Clear failure without automatic download |
| T17 | Mixed GPU / ambiguous DXG vendor | Deterministic candidate selection and override |
| T18 | Legacy CLI, INI and archives | Existing behaviour and compatibility preserved |

### Verification layers

```mermaid
flowchart TD
    U["Unit tests<br/>Detection · resolution · CLI/config migration"] --> C["Compose contract tests<br/>Merged configuration · profiles · image selection"]
    C --> I["Hardware-independent integration<br/>Build · archive · restore · failure paths"]
    I --> H["Hardware qualification<br/>Native AMD · WSL AMD · NVIDIA regressions"]
    H --> O["Disconnected end-to-end acceptance"]
    classDef hw fill:#b91c1c,color:#fff,stroke:#991b1b;
    class H,O hw;
```

Hardware-independent tests belong in the existing CI infrastructure. GPU qualification requires physical machines or suitably GPU-enabled runners. Mocked hardware detection is useful for unit testing but cannot establish GPU inference support. Test both a fresh installation and an upgrade from an existing LoAF environment.

For each real GPU run, record the GPU model/architecture, Debian version, kernel, Windows driver and WSL version where applicable, Ollama version, ROCm/ROCDXG versions, image ID, model identifier and proof of actual offloading. Record failures as well as successes. Publish only tested combinations as LoAF-qualified.

### Release checklist

- [ ] Native AMD feasibility test succeeds on a declared Debian/GPU combination.
- [ ] WSL 2 AMD feasibility test succeeds on a declared Debian/GPU/Windows-driver combination.
- [ ] Legacy CPU and NVIDIA tests pass.
- [ ] No explicit GPU request silently falls back to CPU.
- [ ] Offline archive contains all selected runtime assets and prerequisites.
- [ ] Restore and real GPU inference succeed without network access.
- [ ] Restart, backend switching and shared-volume behaviour are verified.
- [ ] Supported combinations, limitations and diagnostics are documented.

## 12. Development roadmap

Five implementation iterations, ordered by technical dependency rather than speculative time estimates.

```mermaid
flowchart TD
    A["1 · AMD feasibility prototype"] --> B["2 · Backend abstraction"]
    B --> C["3 · AMD integration"]
    C --> D["4 · Offline deployment verification"]
    D --> E["5 · Optimisation and Vulkan"]
    classDef primary fill:#2563eb,color:#fff,stroke:#1d4ed8;
    classDef later fill:#7c3aed,color:#fff,stroke:#6d28d9;
    class A,B,C,D primary;
    class E later;
```

| Iteration | Scope | Exit criterion |
|---|---|---|
| **1. Feasibility** | Run pinned upstream ROCm Ollama image independently of LoAF on both platforms. Establish matched ROCm/ROCDXG/driver combination. | Reproducible GPU inference on both targets, with actual offload evidence |
| **2. Abstraction** | Extract NVIDIA-specific configuration, implement resolver, hardware overlays and legacy CLI compatibility. | Existing CPU/CUDA tests pass; Compose topology unchanged |
| **3. AMD integration** | Add ROCm image recipes, native and WSL mappings, setup dependencies and diagnostic probes. | LoAF serves models using AMD acceleration on both qualified platforms |
| **4. Offline verification** | Extend installer caching and transfer manifest; validate backend switching, image transfer and disconnected recovery. | Successful disconnected restore and AMD GPU inference |
| **5. Optimisation** | Reduce runtime size, extend tested GPU coverage, evaluate Vulkan and optional multi-backend archives. | Broader compatibility without unnecessary mandatory dependencies |

> [!TIP]
> Treat the feasibility prototype as a go/no-go gate. If upstream Ollama's WSL ROCm runner fails, resolve that integration problem before expanding the LoAF orchestration or declaring WSL support.

## 13. Architectural decisions

All decisions below are proposed ADRs and require maintainer approval before normative specification changes.

| ID | Decision | Rationale |
|---|---|---|
| ADR-01 | Retain Ollama as the sole inference engine. | Avoid changes to model storage, APIs and dependent services. |
| ADR-02 | Separate serving mode, compute backend and host platform. | Prevent combinations of hardware and service profiles from multiplying. |
| ADR-03 | Target ROCDXG for AMD under WSL 2. | Use the modern AMD GPU transport rather than legacy WSL packaging. |
| ADR-04 | Use one common Compose file with mutually exclusive hardware overlays. | Preserve lifecycle and network topology while isolating device configuration. |
| ADR-05 | Keep models and application data hardware-independent. | Enable cross-vendor transfer and backend switching without duplicated model blobs. |
| ADR-06 | Prohibit silent CPU fallback when GPU execution is requested. | Distinguish successful API startup from successful GPU inference. |
| ADR-07 | Retain native Docker Engine inside Debian WSL 2. | Avoid introducing a new mandatory Windows/Docker Desktop deployment model. |
| ADR-08 | Resolve hardware configuration on the destination. | Device paths and permissions are not portable across hosts. |
| ADR-09 | Pin runtime versions and record image identity. | Enable reproducible offline deployment and diagnosis of ABI incompatibilities. |
| ADR-10 | Introduce Vulkan as an optional secondary backend. | Extend GPU coverage without blocking initial ROCm support. |

## 14. Risks and open questions

| Risk / question | Assessment | Mitigation / decision gate |
|---|---|---|
| Ollama ROCm runner and ROCDXG ABI compatibility | High; primary technical blocker | Prototype pinned upstream image; validate actual offload, loader paths, SONAME and symbols before integration. Upstream WSL detection issues demonstrate that installation and inference must be tested separately. [14] |
| Debian WSL outside documented AMD distribution matrix | High | Qualify Debian host with compatible container userspace; document as LoAF-tested, not AMD-certified. |
| Native Debian Radeon OS/kernel combinations | High for unqualified combinations | Establish a tested GPU/kernel/firmware matrix; evaluate native Vulkan where ROCm is unsuitable. |
| ROCm runtime image size | Medium | Start with complete upstream image; minimise only after correctness. |
| Host installation and offline asset completeness | High | Pin and cache exact assets; document Windows-side and native kernel prerequisites before disconnecting. |
| CPU fallback hiding failures | High | Explicit backend policy, runtime probe and actual inference validation. |
| GPU detection on mixed-vendor WSL systems | Medium | Enumerate with the runtime; DXG existence alone is insufficient; offer explicit overrides. |
| Compose overlay merge and lifecycle regressions | Medium | Hardware-neutral base, deterministic ordered file list, config validation, regression tests. |
| Cross-host configuration and archive compatibility | Medium | Preserve portable intent, re-resolve host-specific details, version metadata compatibly. |
| Separate WSL image necessary? | Open | Prefer common ROCm image only if proven; separate image where ABI or packaging requires it. |
| Which GPUs and driver/kernel versions to support first? | Open | Maintainer selects actual available hardware, then pins verified combinations. |

### Scope and limitations of this proposal

This proposal is based on the public LoAF repository documentation, architecture specification, shipped INI configuration and Ollama Dockerfile, supplemented by upstream AMD and Ollama documentation. The complete Python source tree was not reviewed and no physical GPU tests were performed. The module tree, new CLI/INI keys, Compose overlays, image names, diagnostic output and archive extension are designs, not verified patches or claims of existing functionality. No specific Ollama or ROCm image version has been qualified here.

The proposal uses Mermaid to keep all diagrams editable and self-contained in Markdown. The matrices are qualitative; no fabricated benchmark numbers or implementation dates are presented. GitHub renders Mermaid fenced blocks; plain-text Markdown viewers may show the diagram source instead. The examples require adaptation to the selected versions and actual repository conventions.

LoAF's `AGENTS.md` reserves specification changes for author approval. [15] Keep this proposal separate from normative requirements until approved. A suggested location is `docs/proposals/amd-gpu-architecture.md` (new path, subject to maintainer preference).

**Final recommendation:** implement the smallest backend resolver that can correctly select native and WSL ROCm execution, while retaining the existing CPU/CUDA deployment paths. Prioritise a real WSL feasibility test and disconnected end-to-end qualification over image optimisation or new inference engines.

---

## Implementation status

Implemented on 2026-12-02 without AMD hardware, as the smallest variant of sections 4 to 8. The user guide is
[Serve on AMD GPUs](../../loaf/launcher.md#serve-on-amd-gpus).

| Proposal element | Implemented as | Deviation |
|---|---|---|
| Backend resolver (§4) | One module, `acceleration.py`: platform detection, recipe check, overlay selection, host check, discovery check | No `acceleration/` package and no `AccelerationPlan` class; `--cpu` remains the CPU selection |
| INI keys (§5) | `[ollama] gpu_backend = cuda\|rocm`, `gpu_platform = auto\|native\|wsl2`, `rocr_visible_devices`, `rocdxg_dir` | No `auto` backend and no automatic vendor choice; the default stays CUDA |
| Overlays (§6) | `compose.rocm.yml` (`/dev/kfd`, `/dev/dri`) and `compose.rocm-wsl.yml` (`/dev/dxg`, DXCore, ROCDXG with `create_host_path: false`) | NVIDIA reservations stay in the base file; the overlays reset them like `compose.cpu.yml` |
| Image (§7) | Recipe `loaf-ollama-rocm`: Ollama 0.40.18's ROCm build (ROCm 7.2) on `debian:13-slim`, 2.97 GB instead of 3.3 GB | ROCDXG stays host-mounted; no separate WSL image |
| Diagnostics (§8) | `loaf status` runs Ollama's discovery in a network-disabled probe; `run` and `restart` fail when Ollama found no ROCm GPU | No model offload check; that needs a loaded model |
| Offline transfer (§9) | Backups carry the built image like the other recipes | No runtime manifest in `loaf.json` |
| Vulkan (§10) | Not implemented | Effort estimate in the development record |

Not yet done: qualification on AMD hardware (T04, T05, T09, T10 of §11), the archive runtime manifest, the
Radeon-only rocBLAS pruning (Instinct kernels take about 476 MB) and Vulkan.

## 15. References

Repository and existing architecture:

1. [Local AI Ferry — repository and README](https://github.com/lfech/local-ai-ferry)
2. [LoAF architecture specification](https://github.com/lfech/local-ai-ferry/blob/main/docs/specification/architecture.md)
3. [LoAF Ollama Dockerfile](https://github.com/lfech/local-ai-ferry/blob/main/python-package/src/loaf/data/docker/ollama/Dockerfile)
4. [LoAF shipped INI configuration](https://github.com/lfech/local-ai-ferry/blob/main/config/config.ini)

AMD and Ollama upstream:

5. [AMD ROCDXG source repository and container integration](https://github.com/ROCm/librocdxg)
6. [AMD ROCm 7.2.1 WSL guide — ROCDXG introduction](https://rocm.docs.amd.com/projects/radeon-ryzen/en/docs-7.2.1/docs/install/installrad/wsl/howto_wsl.html)
7. [AMD WSL support matrices](https://rocm.docs.amd.com/projects/radeon-ryzen/en/latest/docs/compatibility/compatibilityryz/wsl/wsl_compatibility.html)
8. [AMD ROCm Linux system requirements](https://rocm.docs.amd.com/projects/install-on-linux/en/develop/reference/system-requirements.html)
9. [AMD ROCm 7.14.1 release notes](https://rocm.docs.amd.com/en/docs-7.14.1/about/release-notes.html)
10. [Ollama Docker deployment — CPU, CUDA, ROCm and Vulkan](https://github.com/ollama/ollama/blob/main/docs/docker.mdx)
11. [Ollama API — list running models](https://docs.ollama.com/api/ps)
12. [Ollama troubleshooting and GPU diagnostics](https://github.com/ollama/ollama/blob/main/docs/troubleshooting.mdx)
13. [Ollama GPU support and device selection](https://github.com/ollama/ollama/blob/main/docs/gpu.mdx)
14. [Ollama upstream WSL 2 ROCDXG detection issue #16551](https://github.com/ollama/ollama/issues/16551)
15. [LoAF contributor/agent instructions](https://github.com/lfech/local-ai-ferry/blob/main/AGENTS.md)

Links to moving branches and latest documentation may change. Pin source revisions and runtime release documentation when implementing the approved proposal.
