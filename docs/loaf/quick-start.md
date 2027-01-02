# Quick start

[Project overview](../../README.md) · [Installation](installation.md) · [Command reference](cli-help.md)

This guide takes a connected Debian host from nothing to a tested chat and an export folder that you can carry to an
offline host. Pick a **path** and an **install channel**, open its section and follow the steps in order. Steps
marked *Optional* can be skipped. The other guides explain each step in full; the links lead there.

> ℹ️ Always install a release. Never use the head of the main branch: it might be very buggy.

| Path | You work in | Pick it when |
| --- | --- | --- |
| [CLI](#cli-path) | The terminal, with `loaf` commands | You script the deployment or prefer the shell |
| [Luntu](#luntu-path) | Luntu, the web UI at `http://localhost:3002/luntu/` | You prefer buttons; a few terminal commands start it |

| Channel | What you get | Pick it when |
| --- | --- | --- |
| **Debian package** (recommended) | `loaf` as a system application, settings in `/etc/loaf`, data in `/var/lib/loaf` | Debian 12 or 13 |
| **Source checkout** | The Git checkout with the launcher in `data/.venv` | You develop loaf or want the sources beside the deployment |
| **Standalone executable** | One `loaf` file with its own Python, in a deployment folder of your choice | No Debian package can be installed |

Both paths end in the same deployment: whatever you do in one, the other sees. [Installation channels](installation.md)

## Before you start

- **Host**: Debian 12 or 13 on amd64, or Debian in WSL2 with systemd enabled ([WSL2 setup](debian.md#debian-in-wsl2)),
  a login with `sudo`, and internet access for the preparation. Disk and memory needs are in the
  [system requirements](system-requirements.md).
- **GPU** (skip for CPU serving): the default Ollama build (`[images] ollama_mode = cuda13`) needs NVIDIA driver 580 or
  newer; `nvidia-smi` must list the GPU. For drivers 550 to 579, such as Debian 13's own package, select
  `ollama_mode = cuda12` before the build. [Driver setup](debian.md#prepare-debian-before-disconnecting-it) ·
  [Build recipes](configuration.md#select-an-ollama-build-recipe)
- **Docker**: `loaf setup` installs Docker Engine, Compose and Buildx on Debian 12 or 13 when they are missing. To install
  them yourself, see [Docker from Docker's repository](debian.md#install-docker-from-dockers-repository).
- **Release**: the commands below set `VERSION` to the release that you install; change it to the one that you chose on
  the [releases page](https://github.com/lfech/local-ai-ferry/releases).

## CLI path

<details>
<summary><b>Debian package</b> (recommended)</summary>

**1. Prerequisites.** On Debian 12, add Docker's repository first, because the package needs Engine 26 or newer and
Compose 2.26.1 or newer, which Debian 12 does not ship ([commands](debian.md#install-docker-from-dockers-repository)).
Debian 13 provides them from its own archive.

**2. Install.** Download the package and the checksums, check them and install:

```bash
VERSION=0.19.0
BASE=https://github.com/lfech/local-ai-ferry/releases/download/v$VERSION
curl -fL -O "$BASE/loaf_${VERSION}_all.deb" -O "$BASE/SHA256SUMS"
sha256sum --check --ignore-missing SHA256SUMS
sudo apt install ./loaf_${VERSION}_all.deb
loaf version
```

Give your login Docker access, then log out and back in; `id -nG` must list `docker`. Members of that group control the
whole host. [Docker access](debian.md#docker-access)

```bash
sudo usermod -aG docker "$USER"
```

**3. Set up.** The Debian launcher works on the system deployment from any directory. Setup caches and installs the
NVIDIA Container Toolkit and the test packages; sudo asks for its password. On a GPU host whose Docker has never used the
toolkit, register the NVIDIA runtime while no container needs to keep running.

```bash
loaf setup
sudo nvidia-ctk runtime configure --runtime=docker
sudo systemctl restart docker
```

**4. First run.** Build the images, download the selected models and start offline serving. The first run creates the
settings, every secret and the Luntu account `admin`, and prints its password.

```bash
loaf build
loaf download
loaf run offline
```

**5. Test a chat.** Open the printed Open WebUI address, by default **http://localhost:3000**, create the first
administrator account and send a message to **Granite-4.0-H-350M**. `loaf status` checks the deployment.

**6. Export.** Save the deployment as an export folder in `/var/lib/loaf/exports/`. Export shows what it saves and asks
`Proceed? [y/N]`; it prints the folder, the SHA-256 values to record and the command that resumes serving. Check the
copy with `--verify` before you carry it.

```bash
loaf export
loaf export --verify --archive /var/lib/loaf/exports/YYYYMMDD-HHMM_local-ai-ferry
```

On the offline host, install the same package and import the folder as the
[Debian import](transfer.md#debian-import) shows.

*Optional for this channel:*

- *Start at boot.* After the images are built, `sudo systemctl enable --now loaf.service` repeats the most recent
  `loaf run` with names on every boot. On a host without NVIDIA GPU access, replace the unit with a CPU one first:
  `loaf integration systemd --cpu | sudo tee /etc/systemd/system/loaf.service`.
  [systemd integration](integrations.md#systemd)
- *Read the guides offline* with `loaf docs` and `man loaf`. [Debian package](installation.md#debian-package)

</details>

<details>
<summary><b>Source checkout</b></summary>

**1. Prerequisites.** Python 3.10 or newer, Git and a login with `sudo`. Setup installs Docker and the venv support of the
host Python when they are missing.

**2. Install.** Check out the release tag and install the launcher into `data/.venv`; the setup runs every part that a
checkout uses ([setup parts](cli-help.md#setup)). Run it as the checkout's owner.

```bash
VERSION=0.19.0
git clone --branch "v$VERSION" https://github.com/lfech/local-ai-ferry.git
cd local-ai-ferry
PYTHONPATH=python-package/src python3 -m loaf setup
source data/.venv/bin/activate
loaf --help
```

In a new shell, activate the virtualenv again from the checkout root, or call `data/.venv/bin/loaf`.

**3. Set up.** The setup of step 2 also installed Docker and the NVIDIA Container Toolkit when they were missing. Give
your login Docker access, then log out and back in; `id -nG` must list `docker`. On a GPU host whose Docker has never used
the toolkit, register the NVIDIA runtime. [Docker access](debian.md#docker-access)

```bash
sudo usermod -aG docker "$USER"
sudo nvidia-ctk runtime configure --runtime=docker
sudo systemctl restart docker
```

**4. First run.** From the checkout root:

```bash
loaf build
loaf download
loaf run offline
```

The first run creates the settings, every secret and the Luntu account `admin`, and prints its password.

**5. Test a chat.** Open **http://localhost:3000**, create the first administrator account and send a message to
**Granite-4.0-H-350M**.

**6. Export.** The export folder lands in `data/exports/`. Export asks `Proceed? [y/N]` and prints the command that
resumes serving.

```bash
loaf export
loaf export --verify --archive data/exports/YYYYMMDD-HHMM_local-ai-ferry
```

Add `source` to the types to carry the checkout itself, for example `loaf export backup source`.
[Archive types](transfer.md#select-archive-types) · [Import on the offline host](transfer.md#debian-import)

*Optional for this channel:*

- *Run the tests.* `loaf test` runs the baseline; `loaf status` lists which other test parts this host can run.
  [Test command](cli-help.md#test)
- *Upgrade the checkout* to a later release as [Upgrade a source checkout](upgrade.md#upgrade-a-source-checkout) shows.

</details>

<details>
<summary><b>Standalone executable</b></summary>

**1. Prerequisites.** OpenSSL 3, which Debian 12 and 13 have. The executable brings its own Python.

**2. Install.** Create a deployment folder, download the executable, its license and the checksums, check them and make
the file executable. [Standalone executable](installation.md#standalone-executable)

```bash
VERSION=0.19.0
BASE=https://github.com/lfech/local-ai-ferry/releases/download/v$VERSION
mkdir -p ~/loaf && cd ~/loaf
curl -fL -O "$BASE/loaf" -O "$BASE/LICENSE.txt" -O "$BASE/SHA256SUMS"
sha256sum --check --ignore-missing SHA256SUMS
chmod +x loaf
./loaf version
```

**3. Set up.** In the deployment folder, setup creates the model list and the guides in `docs/` and installs Docker and
the NVIDIA Container Toolkit when they are missing. Then give your login Docker access, log out and back in, and on a
GPU host register the NVIDIA runtime.

```bash
./loaf setup
sudo usermod -aG docker "$USER"
sudo nvidia-ctk runtime configure --runtime=docker
sudo systemctl restart docker
```

**4. First run.** From the deployment folder:

```bash
./loaf build
./loaf download
./loaf run offline
```

The first run creates the settings, every secret and the Luntu account `admin`, and prints its password.

**5. Test a chat.** Open **http://localhost:3000**, create the first administrator account and send a message to
**Granite-4.0-H-350M**.

**6. Export.** The export folder lands in `data/exports/` and carries the executable, so the offline host needs nothing
else installed.

```bash
./loaf export
./loaf export --verify --archive data/exports/YYYYMMDD-HHMM_local-ai-ferry
```

On the offline host, copy the folder and run its `loaf` as
[Fallback without the Debian package](transfer.md#fallback-without-the-debian-package) shows.

*Optional for this channel:*

- *Print the bundled license notices* with `./loaf --license`. [Standalone license](releases.md#standalone-license)

</details>

### Optional steps on the CLI path

These apply to every channel. With the standalone executable, write `./loaf` in place of `loaf`. Settings change only in
Luntu's Configuration page (System → Configuration); there is no settings file to edit after the first run.
[Project configuration](configuration.md#project-configuration)

<details>
<summary><i>Optional:</i> serve on CPU, or switch between GPU and CPU</summary>

On a preparation host without NVIDIA GPU access, add `--cpu`; `restart` keeps the processor of the last start, and
`loaf run ollama` without `--cpu` returns to the GPU. Test on CPU and export the same deployment for the GPU target. For a
CPU-only image, set `[images] ollama_mode = cpu` and build again.

```bash
loaf run offline --cpu
loaf status --cpu
```

[CPU serving](launcher.md#serve-on-cpu) · [AMD ROCm, experimental](launcher.md#serve-on-amd-gpus)

</details>

<details>
<summary><i>Optional:</i> other models and a larger context</summary>

The default model list holds IBM's Granite 4.0 H 350M, a 223 MB chat model that can call tools. The server's context
defaults to 16384 tokens. Example lists for 6 to 80 GB of VRAM are in `docs/examples/models/` of the checkout; pass one
for a single download, or set `[launcher] models_file` in Luntu for a lasting selection. Offline, `loaf model import`
adds a GGUF file of your own ([model commands](cli-help.md#model)).

```bash
loaf download models --models-file docs/examples/models/16gb.ini
loaf model list
```

[Model selection](launcher.md#select-models) · [Example lists](models.md) · [Context limits](open-webui.md#context-limits)

</details>

<details>
<summary><i>Optional:</i> a terminal for models in chat (Open Terminal)</summary>

Open Terminal is off by default (`[open_terminal] enabled = false`). Switch it on in Luntu's Configuration page, then
build its image, add the APT test repository for chat terminals while still connected, and start serving again.

```bash
loaf build
loaf setup apt-repository
loaf run offline
```

[Enable and connect](terminal-server.md#enable-and-connect) · [APT file repository test](terminal-server.md#apt-file-repository-test)

</details>

<details>
<summary><i>Optional:</i> open Open WebUI from other devices on the local network</summary>

Set `[openwebui] bind_address` to the host's LAN address in Luntu's Configuration page, keep sign-in on, and run the
serving command again. WSL2 needs a port proxy or mirrored networking as well.

[LAN access for Debian and WSL2](local-network.md) · [SSH forwarding](open-webui.md#ssh-forwarding)

</details>

<details>
<summary><i>Optional:</i> search documents in chat, web search and tools</summary>

- **Documents and knowledge search** need extra setup: the default slim Open WebUI image has no local embeddings, so
  knowledge search needs external embeddings and PostgreSQL with pgvector, or the standard image selected before the
  build. [Select the WebUI image](open-webui.md#select-the-webui-image)
- **Web search** through SearXNG, while online. [Web search](web-search.md)
- **MCPO tools**, prepared on the connected host with `loaf download mcpo`. [MCPO tool server](mcpo.md)

</details>

<details>
<summary><i>Optional:</i> train models with Luntu</summary>

Research is off by default. Set `[luntu] enabled = true` in Luntu's Configuration page, build the worker image and download
the research models of the list:

```bash
loaf build
loaf download models
loaf research list
```

Train in Luntu, then export a checkpoint as a chat model with `loaf research export --as NAME`.
[Research](../luntu/research.md#the-workflow-in-short)

</details>

## Luntu path

Luntu is where the deployment is operated from the browser: images, models, services, settings, backups and training.
A few terminal commands install loaf and start Luntu; the rest happens in the web UI.

<details>
<summary><b>Debian package</b> (recommended)</summary>

Follow steps 1 to 3 of the CLI path's **Debian package** section (prerequisites, install, set up), in short:

```bash
VERSION=0.19.0
BASE=https://github.com/lfech/local-ai-ferry/releases/download/v$VERSION
curl -fL -O "$BASE/loaf_${VERSION}_all.deb" -O "$BASE/SHA256SUMS"
sha256sum --check --ignore-missing SHA256SUMS
sudo apt install ./loaf_${VERSION}_all.deb
sudo usermod -aG docker "$USER"
```

Log out and back in, then build Luntu's image and start it:

```bash
loaf setup
loaf build luntu
loaf run
```

Continue with [the steps in Luntu](#steps-in-luntu). Optional: `sudo systemctl enable --now loaf.service` starts
Luntu, and the services of the last named run, at boot.

</details>

<details>
<summary><b>Source checkout</b></summary>

Follow steps 1 to 3 of the CLI path's **Source checkout** section, in short:

```bash
VERSION=0.19.0
git clone --branch "v$VERSION" https://github.com/lfech/local-ai-ferry.git
cd local-ai-ferry
PYTHONPATH=python-package/src python3 -m loaf setup
source data/.venv/bin/activate
```

With Docker access for your login, build Luntu's image and start it from the checkout root:

```bash
loaf build luntu
loaf run
```

Continue with [the steps in Luntu](#steps-in-luntu).

</details>

<details>
<summary><b>Standalone executable</b></summary>

Follow steps 1 to 3 of the CLI path's **Standalone executable** section, in short:

```bash
VERSION=0.19.0
BASE=https://github.com/lfech/local-ai-ferry/releases/download/v$VERSION
mkdir -p ~/loaf && cd ~/loaf
curl -fL -O "$BASE/loaf" -O "$BASE/LICENSE.txt" -O "$BASE/SHA256SUMS"
sha256sum --check --ignore-missing SHA256SUMS
chmod +x loaf
./loaf setup
```

With Docker access for your login, build Luntu's image and start it from the deployment folder:

```bash
./loaf build luntu
./loaf run
```

Continue with [the steps in Luntu](#steps-in-luntu).

</details>

### Steps in Luntu

1. **Sign in.** Open **http://localhost:3002/luntu/** and sign in as `admin` with the password that the first
   `loaf run` printed; `loaf secrets -v` shows it again until you change it. Luntu asks you to write the password down
   and enter it once more, which encrypts the deployment's secrets with it. [Accounts](../luntu/research.md#accounts)
2. **Build the images.** A new deployment starts online. On System → Overview, the card *Some services have no image yet*
   shows the next step: press **Build … images**. Activity shows the progress.
3. **Download the models.** On System → Models, press **Restore default models** to download the default chat model, or
   enter another repository such as `hf.co/OWNER/NAME:Q4_K_M`.
4. **Start chat.** Back on Overview, press **Start all services**. To test offline, switch the mode to **Offline** on
   Overview.
5. **Test a chat.** Open **http://localhost:3000**, create the first Open WebUI administrator account and send a message
   to **Granite-4.0-H-350M**.
6. **Export.** On System → Backups, press **New export**, choose a purpose (*Transfer*, *Local data* or *Full backup*) and
   export. **Verify** in the export's info checks the folder. [Backups in Luntu](transfer.md#backups-in-luntu)

Press **?** at the top right of any Luntu page and click an element to have it explained.
[Find your way in Luntu](../luntu/research.md#find-your-way-in-luntu)

### Optional steps on the Luntu path

<details>
<summary><i>Optional:</i> serve on CPU, or switch between GPU and CPU</summary>

System → Overview → **Serving device** switches Ollama between GPU and CPU. For a CPU-only image, set
`[images] ollama_mode = cpu` on the Configuration page and build again. [System pages](../luntu/research.md#system-pages)

</details>

<details>
<summary><i>Optional:</i> a terminal for models in chat (Open Terminal)</summary>

Open Terminal is off by default. On System → Configuration, set `[open_terminal] enabled = true` and save, then build its
image on the Overview card. For package installs in chat terminals, run `loaf setup apt-repository` on the host while
still connected. [Enable and connect](terminal-server.md#enable-and-connect)

</details>

<details>
<summary><i>Optional:</i> LAN access, documents in chat and other services</summary>

- **LAN access**: set `[openwebui] bind_address` on the Configuration page. [LAN access](local-network.md)
- **Documents in chat** need extra setup on the default slim WebUI image.
  [Select the WebUI image](open-webui.md#select-the-webui-image)
- **Web search, MCPO tools and insight** are switched on on the Configuration page.
  [Web search](web-search.md) · [MCPO](mcpo.md) · [Insight](insight.md)

</details>

<details>
<summary><i>Optional:</i> train models (Luntu research)</summary>

Set `[luntu] enabled = true` on the Configuration page and build the worker image. On System → Models, choose
**Research** and download a safetensors model, then create a training with **New project**, add a dataset and start a
step. The Release stage exports a checkpoint as a chat model for Open WebUI.
[The workflow in short](../luntu/research.md#the-workflow-in-short) · [Research models by GPU memory](models.md#research-models-by-gpu-memory)

</details>

## If a command fails

Fix the reported issue and retry the command that failed; Docker and Ollama reuse completed layers and model files.
`loaf -v run offline` also prints the exact Compose commands.

| Failure | Where to check |
| --- | --- |
| Docker socket or Compose error | `docker version` and `docker compose version`. [Docker access](debian.md#docker-access) |
| Python, toolkit or build error | The host prerequisites and Buildx. [Debian host setup](debian.md) |
| Model download or export fails | Network access and the selected model list. [Model troubleshooting](troubleshooting.md#downloads-and-selection-files) |
| Offline services fail to start | `loaf status`, [GPU access](troubleshooting.md#gpu-access) and [import logs](troubleshooting.md#imports-and-startup) |
| WebUI is unreachable | The printed address and the configured port. [Browser connection](open-webui.md#browser-connection) |
| Luntu password lost | [Lost Luntu administrator password](troubleshooting.md#lost-luntu-administrator-password) |

## Next steps

[Move to an offline host](transfer.md#debian-import) · [Disconnected installation](installation.md#disconnected-debian-installation) ·
[Serving modes](launcher.md#modes) · [Configuration](configuration.md) · [Upgrade](upgrade.md) ·
[Troubleshooting](troubleshooting.md)
