# Installation

[Project overview](../../README.md)

Three channels deliver the same `loaf` launcher: a source checkout for
development, the standalone executable for portable deployment directories,
and the Debian package for the system deployment. Each runs Docker Compose
with the deployment files of its own installation. Prepare the host first:
Docker, Docker access for your login and, for GPU inference, the NVIDIA
driver.

[Debian host setup](debian.md)

After the first start, create the Open WebUI administrator and add accounts within each
application. For a deployment upgrading from the retired login service, back up and
stop it with the previous release before installing the new one.
[Open WebUI accounts](open-webui.md#accounts-and-private-chats) ·
[OpenLIT administrator access](insight.md#openlit) ·
[Upgrade existing accounts](upgrade.md#switch-to-native-application-accounts)

## Source checkout

The installable project is [python-package](../../python-package/pyproject.toml),
with Python source under `python-package/src/loaf`. Its distribution name is
`local-ai-ferry`, and its console command is `loaf`. The package ships
the Compose project and configuration defaults. The test suite lives in
`python-package/tests/` in the checkout.

```bash
PYTHONPATH=python-package/src python3 -m loaf install
source data/.venv/bin/activate
loaf --help
```

After source setup, run `source data/.venv/bin/activate` or call `data/.venv/bin/loaf`
directly. Source setup runs
under the checkout lock; run it as the checkout's owner, because the APT
steps use `sudo`.

The runtime has no third-party dependencies. Setuptools is a build dependency.
An [editable pip install](https://pip.pypa.io/en/stable/topics/local-project-installs/#editable-installs)
links to the source directory; reinstall after moving the checkout or changing
package metadata. The `loaf` command and `python -m loaf` call the same launcher,
registered through a [console entry point](https://setuptools.pypa.io/en/latest/userguide/entry_point.html#console-scripts).

`loaf --help` lists commands and global flags. Use `loaf COMMAND --help` for
command flags. On Debian, use `loaf` with a login that has
Docker access.

[What setup prepares](cli-help.md#setup) · [Command reference](cli-help.md) ·
[Docker access](debian.md#docker-access)

### Prepare Python installation offline

On Debian, `loaf setup` or `loaf install` prepares the checkout's Python in
three parts. `venv` creates `data/.venv` and caches the Debian packages that give
the host Python its venv support in `data/install-cache/deb/python/`.
`wheels` caches the launcher wheel and its declared build and runtime
requirements in `data/install-cache/wheels/`. `editable` installs the
checkout in editable mode from that wheel directory only. The bootstrap,
setup and export reuse the wheel cache when it matches the checkout and
Python environment. Setup tries local wheels first and fetches missing
requirements through pip's configured sources. Older caches without a cache
record are refreshed once.

Repeat setup reuses a working editable installation with current package
metadata. Python preparation prints short status messages and shows pip's
output when the step fails. Export bundles the wheels, their cache record and
the venv packages for recovery.

After recovering a Debian checkout, run the same bootstrap command. On a host
without venv support, setup installs the cached venv packages of the same
Debian release first. A complete wheel directory for the selected Python lets
pip work offline.

```bash
PYTHONPATH=python-package/src python3 -m loaf install
source data/.venv/bin/activate
loaf --help
```

The launcher and its build backend use pure-Python wheels. The destination
Python must meet the packages' version requirements. To install the recovered
launcher wheel into an existing virtualenv, activate that environment and run:

```bash
python -m pip install --no-index --find-links data/install-cache/wheels local-ai-ferry
```

Outside a source checkout, `loaf setup` from a wheel installation prepares a
deployment like the standalone executable. The release wheel carries the
standalone executable that exports include; a wheel built from the checkout
does not. Use the source checkout for host setup when installing from a wheel.

[Export and import](transfer.md) · [Release executable setup](#standalone-executable)

### Test packages

The terminal server API tests need `aiohttp`, `httpx` and Open Terminal. The
default setup prepares them with its `test-packages` part. Run
`loaf setup test-packages` to refresh them alone: in a checkout it installs
into the virtualenv that runs `loaf`, else into `data/.venv`.
`/usr/bin/loaf setup venv test-packages` prepares the bundled Debian suite from
any directory in the user's test virtualenv `/var/lib/loaf/.test-venv-UID`.
Both require Python 3.11 or newer. The Debian launcher first tries to install
`python3-aiohttp`, `python3-httpx` and `python3-yarl` through APT. This may
prompt for `sudo`. Run setup as the same user who runs the tests so the suite
can use that user's virtualenv. It sees the system packages and uses wheels
for missing packages or versions that differ from the pins. Setup continues
with the wheel cache if APT fails.

Setup caches the pinned packages from
[`tests/requirements.txt`](../../python-package/tests/requirements.txt) and
their requirements as wheels in the installer cache, with a separate
cache record. In a checkout the cache is `data/install-cache/wheels/`.
The system deployment uses `dist/install-cache/wheels/` under its data directory.
Setup installs test packages from that cache.

```bash
loaf setup test-packages
```

Repeat runs reuse the cache when the pins and Python are unchanged. Setup
tries local wheels first and fetches missing packages through pip's
configured sources. A default `loaf export` includes the `installers`
type, which carries the cached test wheels, their record and the pinned
requirements. Use `loaf export installers` to save just the installer cache.
A recovered checkout or deployment with the same Python version and
platform can install them offline. Some wheels are platform-specific.
`loaf clean --full` asks before it removes them with the rest of the install cache.

### Checked installers

Setup installs a cached package only when its SHA-256 matches the one in `install-cache.json` beside the cache. loaf on the
host writes that record when it downloads, builds or imports an installer. It installs from a private copy, so a file that is
exchanged afterwards has no effect. The host's own copy of loaf keeps the record; Luntu can read it, not change it.

A package without a matching record is not used: setup names it and, while online, fetches it again. These have no record at first:

- The cache of a release before v0.17.0. The first `loaf setup` online fetches it again.
- Installers that Luntu restored from an export. `loaf import installers` on the host records them right away.
- Debian packages that already had no record on the host that made the export. The import names their number.

On a host without internet, compare the packages with a trusted copy and accept them:

```bash
loaf setup --accept-cache
```

[pip local install reference](https://pip.pypa.io/en/stable/cli/pip_install/#examples)

## Standalone executable

Use the Linux amd64 launcher in a transferred export when the Debian
package is unavailable. The release executable is also available from
Releases with `LICENSE.txt` and `SHA256SUMS` for verifying the binary.

```bash
sha256sum --check --ignore-missing SHA256SUMS
```

The executable supplies CPython, the launcher, deployment assets, and
the Python build requirements. It unpacks its runtime on first use under
`${XDG_DATA_HOME:-$HOME/.local/share}/loaf/runtime/`. The executable
recreates the runtime after `loaf clean` and uses `flock` to coordinate
cleanup with other invocations. Generated systemd units refer to the
original executable.

In a new deployment directory, `loaf setup` creates the model list and guides
and prepares Docker, the NVIDIA toolkit and, with test
requirements from an imported export, the test packages.
Import the export using the [Debian import guide](transfer.md#debian-import).

[Python Build Standalone release](https://github.com/astral-sh/python-build-standalone/releases/tag/20261110) ·
[What setup prepares](cli-help.md#setup) · [Debian setup](debian.md)

Both the Debian package and the standalone executable require OpenSSL 3
on the launch host. [Release signatures](releases.md#release-signatures)

## Debian package

On Debian 12 or 13, install the release's `loaf_<version>_all.deb` with apt.
It uses the system Python and installs `loaf` as a normal Debian
application. Debian 13 provides Docker from its archive. Debian 12 needs
Docker's repository for Engine 26 or newer and Compose 2.26.1 or newer.

```bash
sha256sum --check --ignore-missing SHA256SUMS
sudo apt install ./loaf_<version>_all.deb
loaf version
```

To build the package from a source checkout, run `loaf package debian`.
The paths below are the defaults for the Debian package. Select custom
paths before building it. [Debian build settings](configuration.md#debian-package-build-settings)

The Debian launcher defaults to the system deployment regardless of the
current directory. It keeps its settings in
`/etc/loaf` and its data, exports and lock in
`/var/lib/loaf`. Root, members of the `docker` group and the `loaf` systemd
service can operate it. Its exports in `/var/lib/loaf/exports` are readable by that
group, so any member can import them. The package carries the standalone executable that each export folder
includes. The deployment's [secrets](configuration.md#secrets) are created by
Luntu's first start, not by the package. Select a portable deployment directory with
`loaf --project-dir PATH`. A portable deployment inherits `/etc/loaf` unless
its own `config/cli.ini` selects or skips the system layer. In the system deployment, `loaf setup` prepares
Docker and the NVIDIA toolkit, the user's test virtualenv with the test
packages and, once the terminal image is built, the APT test repository under
`/var/lib/loaf/dist/install-cache/`. From an activated virtualenv, use `/usr/bin/loaf`
to invoke the Debian launcher. `/usr/bin/loaf test` runs the bundled suite
from any directory. [Test command](cli-help.md#test)

To import a copied export into the system deployment, run
`sudo /usr/bin/loaf --system import --archive PATH` with the export folder. Settings in
`/etc/loaf` need root. Imported settings and installers stay readable by the
`docker` group.
Start the deployment at
boot after building or restoring the images:

```bash
sudo systemctl enable --now loaf.service
```

Each boot repeats the most recent `loaf run` with names, such as `loaf run offline`, or starts
Luntu alone when there was none.
Start offline chat serving from Luntu, or with `loaf --system run offline`.

`man loaf` and `loaf docs` show the documentation for the installed release.
The package also installs Bash completion for `loaf`, which bash-completion
loads in new shells.
Purging the package removes the lock file and empty directories. Exports, settings files that you
added and the Docker volumes with models, chats, settings and secrets remain. To
remove the deployment's containers, volumes and images too, run
`loaf --system docker rm all` before you purge the package.

[Docker installation](debian.md#install-docker-from-dockers-repository) ·
[Local builds](releases.md#build-and-check-locally) ·
[Settings layers](configuration.md#project-configuration) ·
[Import behavior](transfer.md#import-behavior) · [Bash completion](launcher.md#bash-completion)

## Disconnected Debian installation

A new deployment starts online. On a host without internet, start it with `loaf run offline` once; the mode stays
until you change it. An import that includes the settings brings the mode of the exporting host.

Copy the trusted export folder to the destination and import it there, as
[Debian import](transfer.md#debian-import) shows. The folder's fallback
launcher brings its own Python. For a fresh deployment, use the
[Debian package](#debian-package).

The destination needs Docker access for your login and, for GPU inference, a
compatible NVIDIA driver. On Debian 12 or 13 without the Loaf Debian package,
`./loaf setup` uses the export's fallback launcher to install Docker, the
NVIDIA Toolkit and the test packages from the export's installers for the
same release and architecture. It skips a part whose installers the export
lacks. After a fresh Docker install, enable it and register the NVIDIA
runtime when it is safe to restart Docker.

```bash
sudo systemctl enable --now docker
sudo nvidia-ctk runtime configure --runtime=docker
sudo systemctl restart docker
```

[Docker access](debian.md#docker-access) ·
[Source installation](#prepare-python-installation-offline)
