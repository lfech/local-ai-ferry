# Images and licenses

[Project overview](../../README.md) · [Configuration: pinned images](configuration.md#pin-image-versions) ·
[Commercial use](commercial-use.md) · [Third-party notices](../../THIRD_PARTY_NOTICES.txt) ·
[Upstream dependencies](../issues/dependencies.md)

Which upstream images loaf builds on, what it patches in them, what it builds itself, and how their licenses travel
with the images. The pins follow PKG-6 (latest official release, holds in `scripts/upstream-holds.json`); the
shipped defaults are in [`config.py`](../../python-package/src/loaf/config.py) and `[images]` of the settings.

## 1. Upstream base images

| Upstream image (pinned by digest) | Used by loaf image / stage | How it is used |
| --- | --- | --- |
| `ollama/ollama:0.40.26` | `loaf/ollama` | Runtime files copied out (binary, libraries, CUDA/ROCm folders) into a Debian image; `full` mode uses it directly |
| `debian:13-slim` | `loaf/ollama` (cpu, cuda, rocm variants) | Base of the compact Ollama variants |
| `ghcr.io/open-webui/open-webui:v0.14.3-slim` | `loaf/open-webui` | Base, used as is |
| `ghcr.io/open-webui/open-terminal:0.19.5-slim` | `loaf/terminal-server` | Base, used as is |
| `searxng/searxng:2027.1.1-d2cb973ba` | `loaf/searxng` | Base; Python patched (see 2) |
| `ghcr.io/openlit/openlit:2.3.0` | `loaf/insight-openlit` app | Base; Node, receiver and packages patched (see 2) |
| `clickhouse/clickhouse-server:26.12.14.7` | `loaf/insight-openlit` ClickHouse | Base, used as is |
| `otel/opentelemetry-collector:0.167.0` | `loaf/telemetry` | Only the `otelcol` binary copied out |
| `python:3.15-slim-trixie` | `loaf/luntu`, `loaf/mcpo`, `loaf/telemetry` | Base |
| `python:3.13-slim-trixie` (hold: Data-Juicer 1.6.5 pins dill 0.3.8, [D32](../issues/dependencies.md#d32-dataprep-image)) | `loaf/dataprep` | Base |
| `python:3.14-slim-trixie` (hold: vLLM 0.36.0 needs Python < 3.15) | `loaf/swift` cpu and cuda-slim, `cpu-wheels`, `nltk-data` stages | Base |
| `vllm/vllm-openai:v0.36.0` | `loaf/swift` cuda | Base, used as is |
| `node:26.15.1-trixie-slim` | `loaf/luntu` (web build stage), `loaf/mcpo`, OpenLIT patch | Build stage; Node binary and npm copied out |
| `ghcr.io/astral-sh/uv:0.14.0` | `loaf/mcpo`, `loaf/dataprep` | Only the `uv` binary copied out |
| `golang:1.27.5-alpine3.25` | OpenLIT patch | Build stage only (OTLP receiver) |
| `alpine/git:2.56.1` | OpenLIT patch, `loaf/swift` | Build stage only (source checkout of OpenLIT, llama.cpp) |
| `ubuntu:26.10` | `loaf/swift` | Build stage only (`llama-quantize`) |

## 2. What loaf patches, and where

A patch is a change to what the upstream image itself ships; each one needs the author's approval
([passive rules](../specification/development.md#passive-rules)). **Recipe** is loaf's file that applies it, **Source**
the source of what goes in.

| Image | Patch | Recipe | Source | Approval | Applies when |
| --- | --- | --- | --- | --- | --- |
| OpenLIT 2.3.0 | Node.js 20 replaced by Node 26.15.1 from the pinned Node image | [insight-openlit-app/Dockerfile](../../python-package/src/loaf/data/docker/insight-openlit-app/Dockerfile) | [Node.js v26.15.1](https://github.com/nodejs/node/tree/v26.15.1) | 2026-12-28 (then Node 24.24.0) | only OpenLIT 2.3.0 (`/app/client` version) |
| OpenLIT 2.3.0 | OTLP receiver rebuilt from the release's source with fixed brotli and x/net | [insight-openlit-app/Dockerfile](../../python-package/src/loaf/data/docker/insight-openlit-app/Dockerfile) | [openlit@572d2371](https://github.com/openlit/openlit/tree/572d2371d9dbe4e22c9d46eaec03cfb027915c8b) | 2026-12-28 | only 2.3.0 |
| OpenLIT | `libgnutls30` and `perl-base` upgraded from Debian | [insight-openlit-app/Dockerfile](../../python-package/src/loaf/data/docker/insight-openlit-app/Dockerfile) | [gnutls28](https://snapshot.debian.org/package/gnutls28/), [perl](https://snapshot.debian.org/package/perl/) | 2026-12-28 | always |
| OpenLIT | npm, corepack and yarn removed | [insight-openlit-app/Dockerfile](../../python-package/src/loaf/data/docker/insight-openlit-app/Dockerfile) | — | 2026-12-28 | always |
| OpenLIT | `libatomic1` installed from Debian (Node 26 links it) | [insight-openlit-app/Dockerfile](../../python-package/src/loaf/data/docker/insight-openlit-app/Dockerfile) | [gcc-14](https://snapshot.debian.org/package/gcc-14/) | 2027-01-01 | always |
| SearXNG | Python 3.14 below 3.14.11 replaced by 3.14.11 of python-build-standalone (SHA-256 pinned) | [searxng/Dockerfile](../../python-package/src/loaf/data/docker/searxng/Dockerfile), [patch_python.py](../../python-package/src/loaf/data/docker/searxng/patch_python.py) | [python-build-standalone 20261215](https://github.com/astral-sh/python-build-standalone/releases/tag/20261215), [CPython v3.14.11](https://github.com/python/cpython/tree/v3.14.11) | 2026-12-28 | only Python 3.14 below 3.14.11 (the pinned image has 3.14.10) |
| Terminal server | Open Terminal's `create_runner` replaced at run time (command time limit) | [runner.py](../../python-package/src/loaf/data/docker/terminal-server/runner.py) | [Open Terminal v0.19.5](https://github.com/open-webui/open-terminal/tree/v0.19.5) | part of the recipe ([D17](../issues/dependencies.md#d17-open-terminal-internals)) | always |

Not patches (configuration, or loaf's own files added): Open WebUI's environment settings, start script and trace
filter; the ClickHouse configuration files; Ollama's wrapper scripts; the terminal's APT sources and provisioner;
`libatomic1` from Debian in loaf's own MCPO image (approved 2027-01-01 with the OpenLIT one).

## 3. What loaf builds itself

| loaf image | Built from | loaf's own content |
| --- | --- | --- |
| `loaf/luntu` | `python:3.15-slim-trixie` + web stage on Node 26 | Luntu backend, runner, gate, guard (Python), SvelteKit frontend; Docker CLI, Compose, Buildx and git from Debian; aiohttp and PyNaCl hash-locked |
| `loaf/mcpo` | `python:3.15-slim-trixie` | MCPO 0.0.21 (hash-locked), Node 26 + npm, uv, `libatomic1` from Debian, `runtime.py` |
| `loaf/telemetry` | `python:3.15-slim-trixie` | `otelcol` binary, `collector.py` |
| `loaf/ollama` (cpu, cuda12, cuda13, rocm) | `debian:13-slim` + files from Ollama | compact runtime, model import, version guard, offline start with GPU kernel cache |
| `loaf/swift` cpu / cuda-slim | `python:3.14-slim-trixie` | MS-SWIFT 4.6.2, torch, vLLM wheels (cuda-slim), EvalScope, Liger-Kernel, llama.cpp converter and `llama-quantize` built from source, Lotse |
| `loaf/swift` cuda | `vllm/vllm-openai:v0.36.0` | MS-SWIFT and the packages the vLLM image lacks |
| `loaf/dataprep` | `python:3.13-slim-trixie` | Docling + models, Data-Juicer, gitleaks, LibreOffice from Debian |
| `loaf/open-webui`, `loaf/terminal-server`, `loaf/searxng`, OpenLIT, ClickHouse | their upstream image | settings and glue (see 2) |

## 4. Passing images on: what to do and what to leave out

This is a reading of the licenses and of common practice, not legal advice; the
[verification record](../records/verification.md) names the images and the date of its last check. Have a qualified
person review it before a delivery. [Commercial use](commercial-use.md) covers loaf's own license;
[`THIRD_PARTY_NOTICES.txt`](../../THIRD_PARTY_NOTICES.txt) lists the components.

### 4.1 Who receives the images

| Situation | What the licenses ask |
| --- | --- |
| You hand over only loaf (source, executable, wheel, `.deb`), and the recipient builds or pulls the images | Keep loaf's `LICENSE.txt` and `THIRD_PARTY_NOTICES.txt` with it. The recipient gets every image part from Debian, NVIDIA and the other upstreams directly, so their source and redistribution duties stay with those upstreams. **This is the simplest way to deliver.** |
| Images used inside one company, including an offline export to its own hosts | Nobody else receives a copy, so no source offer is due. Keep the notices in the images, keep Open WebUI's branding (4.4), and follow NVIDIA's and the models' use terms. |
| Images handed to another legal entity: a customer, a contractor's own hosts, a subsidiary or sister company | Everything in 4.2 to 4.4. An export made with `loaf export` counts, whatever the medium. |
| Images pushed to a registry that others can pull | As for another legal entity; GPL-3.0 §6(d) allows the source on another server next to clear directions, GPL-2.0 does not for commercial distribution. |

Whether the images are modified does not matter: passing on an unmodified GPL binary is still distribution.

### 4.2 Before handing images to another company

1. **Leave out what cannot go** (4.3), or get the rights for it in writing.
2. **Add the license texts that the images lack.** The images keep the Debian copyright files
   (`/usr/share/doc/*/copyright`) and most upstream LICENSE files, but these are missing:

   | Image | Missing license text |
   | --- | --- |
   | `loaf/open-webui` | Open WebUI's `LICENSE` (clause 2 asks for its copyright notice with every copy) |
   | `loaf/searxng` | The AGPL-3.0 text |
   | `loaf/mcpo` | Node.js `LICENSE`, uv's license |
   | `loaf/telemetry` | The OpenTelemetry Collector's Apache-2.0 `LICENSE` |
   | `loaf/luntu` | The MIT texts of Svelte and SvelteKit, whose runtime is bundled into the web interface |
   | `loaf/ollama` compact (cpu, cuda12, cuda13) | Ollama's own MIT `LICENSE`; in the CUDA variants also NVIDIA's CUDA license |
   | `loaf/swift` (all) | llama.cpp's MIT `LICENSE` for the converter, gguf-py and `llama-quantize` |
   | `loaf/dataprep` | Gitleaks' MIT `LICENSE`; the CDLA-Permissive-2.0 text for the docling-models and CodeFormulaV2 models |
   | OpenLIT app | OpenLIT's Apache-2.0 text; Node 26.15.1's `LICENSE` (the image has an older Node license text) |

   Until the recipes add them, put the texts next to the export, one folder per image, taken from the upstream tags
   in [1](#1-upstream-base-images) and the links in `THIRD_PARTY_NOTICES.txt`.
3. **Add a package list per image**, with name, exact version, license and where the source is. For the Debian part:

   ```sh
   docker run --rm --entrypoint dpkg-query IMAGE -W -f '${source:Package} ${source:Version} ${Package}\n'
   ```

   The source of each line is at `https://snapshot.debian.org/package/<source>/<version>/`. Add the Python packages
   (`pip list --format=freeze` in each virtual environment of the image, or the lock files under
   `python-package/src/loaf/data/docker/`) and the upstream tags of section 1.
4. **Add a written offer** for the source of the GPL, LGPL, AGPL and MPL parts: Debian's packages (git, glibc,
   libatomic1, LibreOffice and others), SearXNG, the ROCm variant's libnuma and libelf. The offer must stay valid for
   at least three years and name who to ask. Instead of the offer you can put the source archives on the medium. A
   wording that is common practice:

   > For three years from delivery, [company] will provide, on request to [address], the complete corresponding
   > source code of the GPL-, LGPL-, AGPL- and MPL-licensed components in these images, on a medium customarily used
   > for software interchange, for no more than the cost of physically performing the distribution. The package
   > list beside each image names every component, its version and its public source.

5. **Keep Open WebUI's branding** and its copyright notice (4.4).
6. **Pass each model's license on with its weights**, with its NOTICE if it has one, and follow its use restrictions.
   The default models are Apache-2.0.
7. **Put NVIDIA's conditions into your terms with the recipient** if the delivery contains NVIDIA parts that may go
   (4.3): the recipient may use them only on NVIDIA GPUs and under terms at least as protective as NVIDIA's.
8. **Check from the recipient's copy**: unpack the export and confirm that the texts, lists and the offer are there.

`loaf export` does not yet add items 2 to 4 itself; [todo](../specification/todo.md) plans it.

### 4.3 What to leave out, or clear first

| Part | Why | What to do instead |
| --- | --- | --- |
| Open WebUI Tether | Its license forbids passing it on | The recipient gets it from Open WebUI under its own license |
| `loaf/swift` cuda (vLLM base) | The NVIDIA Deep Learning Container License allows passing it on only as a derived image that contains the whole container, under terms at least as protective as NVIDIA's | Let the recipient build it (they pull the vLLM image from upstream themselves), or use the `cuda-slim` variant with the terms below |
| `loaf/swift` cuda-slim, `loaf/dataprep` | They carry NVIDIA's pip packages (cuBLAS, cuDNN, NCCL and others) under NVIDIA's proprietary terms | Let the recipient build them, or confirm from each package's license that it may be passed on and add those terms to yours |
| `loaf/ollama` cuda13 | `libnvfatbin.so` is not on the list of files that NVIDIA's CUDA license lets you pass on (Attachment A), as far as checked | Use the cuda12 variant or let the recipient build it, until the exact CUDA 13.0 license confirms it |
| `loaf/ollama` cuda12 | The CUDA runtime libraries are distributable under NVIDIA's CUDA license with conditions | Keep them, add the CUDA license text and its conditions to your terms (item 7) |
| NLTK punkt_tab data in `loaf/swift` | NLTK's data index states no license for it | Let the recipient build `loaf/swift`, or clear the data's license first |
| The `installers` archive type | The cached Python Build Standalone download still contains Berkeley DB (`_dbm`), whose Sleepycat license asks for its source and that of the software using it; loaf's own executable leaves it out | Leave `installers` out, or add the Berkeley DB, CPython and Python Build Standalone source archives to the medium |
| Models without a license that allows passing them on | Their terms govern | Let the recipient download them |
| `loaf/ollama` in `full` mode, the ROCm variant | Not checked | Check them as above before handing them over |

Building on the recipient's side avoids every item of this table and most of 4.2: hand over loaf itself, or an export
of the [archive types](transfer.md#select-archive-types) `source` and `config` only, and let the recipient build the
images with internet access.

### 4.4 Open WebUI branding

Open WebUI's license (v0.14.3) lets you use and pass on `loaf/open-webui`, with its copyright notice, as long as its
name, logo and other branding stay visible. Changing them needs at most 50 users in any rolling 30 days, written
permission from Open WebUI, or an enterprise license. loaf's recipe keeps the branding.
