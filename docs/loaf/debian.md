# Debian Linux setup

[Project overview](../../README.md)

Run commands from the project directory unless a step says otherwise.

Use Debian 12 or 13, amd64, with Python 3.10 or newer. The default serving
mode requires a compatible NVIDIA GPU. A preparation host can serve on CPU
with `loaf run online --cpu` or `loaf run offline --cpu`.
These steps use the native, system-wide Docker Engine. Use `sudo` for package
installation, runtime configuration and service administration. Debian 12
ships Docker 20.10 and Compose 1.29, so it needs Docker's repository. The
`loaf` Debian package is an alternative to the source and standalone
installations.

[CPU serving](launcher.md#serve-on-cpu) · [Debian package](installation.md#debian-package)

## Debian in WSL2

On Windows, use a Debian WSL2 distribution with systemd enabled. For GPU
inference, install an NVIDIA Windows driver from the 580 branch or newer with
WSL2 support, then run
`nvidia-smi` inside Debian to check GPU passthrough. Install Docker Engine
inside that distribution. The native Debian GPU driver installation below
applies to a bare-metal Debian host.

[Microsoft WSL systemd guide](https://learn.microsoft.com/en-us/windows/wsl/systemd) ·
[NVIDIA CUDA on WSL](https://docs.nvidia.com/cuda/wsl-user-guide/index.html)

## Prepare Debian before disconnecting it

The CUDA 13 Ollama build (`[images] ollama_mode = cuda13`), which the packaged settings select, needs NVIDIA
driver 580 or newer, and the CUDA 12 build (`cuda12`) needs 550 or newer. Debian 13's own driver package, version
550, works only with the CUDA 12 build: set `ollama_mode = cuda12` with it, or install a newer driver from NVIDIA's
repository. Debian 12's package, version 535, is older than Ollama supports, so use NVIDIA's repository there.

For GPU inference on native Debian, first install the driver using the
[NVIDIA Debian driver guide](https://docs.nvidia.com/datacenter/tesla/driver-installation-guide/latest/debian.html),
reboot, and confirm that this command lists the GPU and driver version:

```bash
nvidia-smi
```

On Debian 12 or 13, [install Docker with loaf](#install-docker-and-cache-its-packages).

[Ollama build selection](configuration.md#select-an-ollama-build-recipe)

### Install Docker from Docker's repository

The manual commands below use Docker's repository and apply to Debian 12 or
13. If Docker already works, check its Compose version and skip reinstalling
it. For package conflicts, follow the
[official Debian installation guide](https://docs.docker.com/engine/install/debian/).

```bash
sudo apt update
sudo apt install -y ca-certificates curl gnupg python3 python3-venv
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
sudo tee /etc/apt/sources.list.d/docker.sources >/dev/null <<EOF
Types: deb
URIs: https://download.docker.com/linux/debian
Suites: $(. /etc/os-release && echo "$VERSION_CODENAME")
Components: stable
Architectures: $(dpkg --print-architecture)
Signed-By: /etc/apt/keyrings/docker.asc
EOF
sudo apt update
sudo apt install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo systemctl enable --now docker
```

Every Compose release from **2.26.1** on requests the GPUs with an NVIDIA device
reservation. The documented Compose 2.40.3 build
run used Buildx 0.20.1. Complete Docker and driver setup before disconnecting.

[Compose GPU reservations](https://docs.docker.com/compose/how-tos/gpu-support/) ·
[Verification record](../records/verification.md)

## Docker access

The project commands below assume that your login can access the Docker Engine
socket. If your account was just added to the `docker` group, log out and back
in so the next shell inherits the membership. Check the current shell with
`id -nG`. The group grants root-level control of the host.

The system deployment writes its exports to `/var/lib/loaf/exports`, the default `[transfer] backup_dir`;
`loaf --system export` and `loaf --system import` use that folder ([Debian export](transfer.md#debian-export)).

loaf shares its files through the same group, as Docker shares its socket:
the system deployment's directories in `/var/lib/loaf`
belong to `docker` with the setgid bit, and the lock file `.run.lock` in the data folder belongs to `docker`
with mode 0660, so its members and root can take it in turn. Linux groups
cannot contain other groups, and every loaf user needs the `docker` group
anyway, so a separate `loaf` group would add no protection. Run loaf as the
project's owner: as root in another user's project, commands that write to
it refuse to run without `--allow-root`.

Once your session has Docker access, check the client, daemon and Compose versions:

```bash
docker version
docker compose version
```

[Docker Engine post-installation guide](https://docs.docker.com/engine/install/linux-postinstall/#manage-docker-as-a-non-root-user)

## Install the loaf command

From the project root, run the installer with the Python you want to use.
This works before the `loaf` console command is installed.

```bash
PYTHONPATH=python-package/src python3 -m loaf setup
source data/.venv/bin/activate
loaf --help
```

If you select Python with pyenv, run the first command with that interpreter.
Setup runs every part that a checkout uses, in this order: it caches and, if
missing, installs Docker and the NVIDIA Container Toolkit, creates `data/.venv`,
caches the launcher wheel in `data/install-cache/wheels/`, installs the
editable launcher from those wheels, and caches and installs the test
packages. Then it creates the model list and, once
the terminal image is built, the APT test repository. The installers land in
`data/install-cache/` so that an export carries them. The bootstrap uses APT
for missing venv support only when APT owns that Python, and caches those
Debian packages in `data/install-cache/deb/python/` for an offline copy of
the checkout. It ends with the command that activates the virtualenv,
`source data/.venv/bin/activate`; afterwards `loaf` works in that shell.
`data/.venv/bin/loaf` also works from the checkout root. Setup uses a complete
local set for the host architecture or fetches the missing installers on a
connected host. Leave out parts with `-PART`, for example
`loaf setup -toolkit` on a host that never serves on an NVIDIA GPU. The
`toolkit` part downloads the packages from NVIDIA's repository like the
`docker` part does from Docker's: it checks NVIDIA's signing key against a
pinned SHA-256 and uses a private APT state, so the host's sources and
keyrings stay unchanged. Set up
the runtime on a GPU serving host if its Docker daemon has never been
configured for the toolkit.

```bash
sudo nvidia-ctk runtime configure --runtime=docker
sudo systemctl restart docker
```

Restart Docker when no containers need to remain running. Run ordinary
launcher commands as your regular user with [Docker access](#docker-access).
For offline recovery, see [Disconnected installation](installation.md#disconnected-debian-installation).

[Python wheel preparation](installation.md#prepare-python-installation-offline) ·
[NVIDIA installation guide](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/install-guide.html)

### Install Docker and cache its packages

On a connected Debian 12 or 13 host, the default setup includes the `docker`
part. Run it alone before the rest of the installation:

```bash
PYTHONPATH=python-package/src python3 -m loaf setup docker
```

On other distributions, the default setup skips it.

Setup caches the Docker packages that the host has installed, in the same
versions, so that the destination runs the Docker that you tested. Update
Docker on the connected host and run the part again to refresh the cache. When
the repositories no longer have the installed version, update Docker first.
A disconnected host keeps its cached packages. Without Docker on the host, setup
caches the newest packages:

On Debian 13, setup caches Debian's `docker.io`, `docker-cli`,
`docker-compose`, `docker-buildx`, and their required packages. Debian 12's
own Docker is too old, so setup caches `docker-ce`, `docker-ce-cli`,
`containerd.io`, `docker-compose-plugin` and `docker-buildx-plugin` from
Docker's repository. It checks Docker's signing key against a pinned SHA-256
and resolves the packages with a private APT state, without changing the
host's sources. A checkout and a portable project cache them in `data/install-cache/deb/docker/<release>-<architecture>/`, the system deployment in
`/var/lib/loaf/dist/install-cache/`.
Setup installs Docker from that cache when the Engine, CLI, Compose, or
Buildx is missing. Use the same Debian release and package architecture on
the target. The download needs `ca-certificates`.
After installation, enable Docker with `sudo systemctl enable --now docker`
and give your login [Docker access](#docker-access).

[Debian Docker packages](https://packages.debian.org/trixie/docker.io) ·
[Docker's Debian repository](https://docs.docker.com/engine/install/debian/) ·
[Offline installation](installation.md#disconnected-debian-installation)

## Verify the deployment

Run the [Debian smoke checks](../specification/testing.md#debian-smoke-checks).
Then [open Open WebUI](open-webui.md#webui-settings) from the host or
[forward its browser port over SSH](open-webui.md#ssh-forwarding) from another
computer. On a fresh deployment, create the first Open WebUI administrator in the browser.
Create further accounts in each application using its own administration interface.
[Open WebUI accounts](open-webui.md#accounts-and-private-chats) ·
[OpenLIT administrator access](insight.md#openlit)
