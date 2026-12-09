# Backup and transfer

[Project overview](../README.md)

Run `loaf backup` on the source and copy the entire dated backup folder to the
destination. The folder holds the archive and a standalone Linux amd64
fallback launcher. The installed Debian launcher can restore directly from
the copied folder or its original media.

Treat the backup folder as sensitive: it contains credentials and WebUI data.
Restrict access to it and use an encrypted channel when transferring it.
`loaf backup` prints the same reminder before its next-step suggestions.

[Debian restore](#debian-restore)

## Debian backup

```bash
/usr/bin/loaf --system backup
/usr/bin/loaf --system run offline
```

Use the account that created the backup when copying it. New backups are
readable and writable by their owner on filesystems that enforce Unix permissions.

## Debian restore

Use the installed Debian launcher to restore the complete trusted backup.
Check the copy's hashes and use a login with Docker access.
[Check a copied backup](#check-a-copied-backup)

```bash
sudo /usr/bin/loaf --system restore --archive /media/transfer/YYYYMMDD-HHMM_local-ai-ferry
/usr/bin/loaf --system run offline
```

[Restore into the current directory with `--with-project`](cli-help.md#restore)

### Fallback without the Debian package

On Debian 12 or 13, the first setup command also installs Docker, the NVIDIA
toolkit and the test packages from the backup's matching installer cache when
they are missing. It skips a part whose installers the backup lacks.

```bash
cp -r /media/transfer/YYYYMMDD-HHMM_local-ai-ferry ~/loaf
cd ~/loaf
./loaf setup
./loaf restore
./loaf run offline
```

The first setup or restore in a backup folder makes it the project. It moves
the archive and the launcher unchanged to
`backup/YYYYMMDD-HHMM_local-ai-ferry/` and keeps a copy of `loaf` in the
folder. The archive's name gives the directory name, even if you renamed the
folder. Restores find the newest backup of the namespace in the settings.
Setup and restore end with the command to run next. After setup, it includes
`--archive` when the backup belongs to another namespace.

Other commands, or `./loaf` without a command, do not run in a backup
folder. They list the typical next steps, the alternative of running the
backup's `loaf` from a new project directory, and `./loaf docs` for the
guides.

To leave the backup on its media, create the project directory and run the
backup's `loaf` by its full path from there:

```bash
mkdir -p ~/loaf && cd ~/loaf
/media/transfer/YYYYMMDD-HHMM_local-ai-ferry/loaf setup
/media/transfer/YYYYMMDD-HHMM_local-ai-ferry/loaf restore
./loaf run offline
```

To recover a source checkout, restore `source`, or everything. Restore
writes the archived files, including `python-package/`, `docs/` and the Git
history, over existing files in the project and keeps files that the
archive lacks. Local changes to archived files are lost. A file where the
archive has a directory, or the reverse, stops the restore before any
change. If moving the files into place fails, restore puts back the files
it replaced. Backups leave the host-specific virtualenv behind. Run
`PYTHONPATH=python-package/src python3 -m loaf setup` in the project to
rebuild `.venv` from the restored wheels when you develop there.

```bash
loaf restore --project-dir ~/src/local-ai-ferry
```

[Docker access](debian.md#docker-access) ·
[Disconnected Debian installation](installation.md#disconnected-debian-installation) ·
[Debian package](installation.md#debian-package)

## Verify a backup

```bash
loaf backup --verify --archive /media/transfer/YYYYMMDD-HHMM_local-ai-ferry
```

Verification checks every member against `loaf.json` and runs the same
content checks as restore: paths and links, model manifests and their blobs,
volume payloads, image tags and the bearer key. It lists the types and their
sizes and reports the operating system and architecture of any saved images.
For a backup folder, it reports whether the launcher matches the hash that
`loaf.json` records. It performs no Docker operations and needs no temporary disk
space: it reads the archive once as a stream and keeps only small manifest
files in memory. Without `--archive`, it checks the newest backup in the
configured directory. Select the backup's namespace with `--namespace` when
applicable.

### Check a copied backup

`loaf.json` and the hashes it records travel with the archive. They reveal a
damaged or truncated copy, but not a deliberate change: whoever can change the
transfer media can replace the archive, `loaf.json` and the launcher together.
The **SHA-256 checksums** section shows the archive and launcher hashes
in the format of `sha256sum`. Record these lines apart from the media, for
example on paper or in a separate message, and compare them on the destination
before the first restore. `backup --verify` prints the same lines.

```bash
cd /media/transfer/YYYYMMDD-HHMM_local-ai-ferry
sha256sum loaf YYYYMMDD-HHMM_local-ai-ferry.tar.gz
```

Or let restore compare the archive's hash with the recorded value. It reads
the whole archive before the first change, so another archive changes
nothing:

```bash
loaf restore --archive /media/transfer/YYYYMMDD-HHMM_local-ai-ferry --sha256 RECORDED_ARCHIVE_HASH
```

Restore and verification also read an archive from a pipe, for example
straight from the host that keeps the backup. A pipe has no backup folder,
so it brings no fallback launcher:

```bash
ssh backup-host cat /srv/loaf/YYYYMMDD-HHMM_local-ai-ferry/YYYYMMDD-HHMM_local-ai-ferry.tar.gz \
    | loaf restore --archive - --sha256 RECORDED_ARCHIVE_HASH
```

Check a release executable or package against the release's `SHA256SUMS` in
the same way.

[Release downloads](installation.md#standalone-executable)

## Select archive types

Name the types to save or restore. Without names, backup saves every
available type and restore recovers everything in the archive.

| Type | Contents | Restored to |
| --- | --- | --- |
| `source` | Git history and working files of a source checkout, without settings, installer caches or the virtualenv | The project directory, replacing existing files with the archived ones |
| `config` | Settings, saved Modelfiles and APT source files from `config/`, with links to other files there | The configuration directory |
| `installers` | Cached Python wheels, NVIDIA and Docker Debian packages, the standalone Python runtime downloads and the optional APT test repository | `data/install-cache/` in a checkout or `dist/install-cache/` in another deployment. |
| `images` | The three core images, plus the selected Open Terminal, MCPO, SearXNG, research, insight and login images when available locally, and the vLLM image when the backup also has `vllm` | The Docker image store |
| `models` | Ollama blobs, manifests and saved Modelfiles | The Ollama volume, merged |
| `webui` | The Open WebUI volume with accounts, chats, settings, [saved functions](open-webui.md#move-installed-functions) and terminal connections | A new or empty volume |
| `terminal` | The user volume with each account's `/home/user` folder, and the terminal bearer key | A new or empty user volume and the configured key file |
| `mcpo` | The selected definition, prepared npm and Python tools, tool state and bearer key | A new or empty MCPO volume and `mcpo.json` in the selected configuration directory |
| `research` | Staged recipes, adapters, experiment manifests and runner hooks | A new or empty research configuration volume |
| `research-runs` | Research run records and raw runner responses | A new or empty runs volume |
| `insight-openlit` | OpenLIT's ClickHouse data, accounts, dashboard layouts and credentials | New or empty OpenLIT volumes and the configured credentials file |
| `login` | The login service's accounts, roles and passkeys, and its secrets and certificates | A new or empty login volume and `[login] secret_file` |
| `vllm` | The vLLM checkpoint and adapters that `loaf download vllm` fetched | A new or empty vllm volume, also in another namespace |

| Alias | Types |
| --- | --- |
| `project` | `config`, `installers` |
| `volumes` | `models`, `webui`, and the optional `terminal`, `mcpo`, staged `research`, `login` and `vllm` volumes when enabled. Restore selects the types the archive contains. |

`source` exists only in a source checkout. Backups without names include
`terminal` when the terminal server is enabled and `[terminal_server]
include_in_backup` is true, the default. Open WebUI saves its terminal
connection with the bearer key in `webui`, so a restored WebUI needs the same
key. The archive then contains the key in plaintext. `terminal` always brings
`webui`, which owns the accounts that the folders belong to. Chat containers,
with their `/home/chat` folders and installed packages, stay on the source
host.

When restoring `config` into a project, the archived `[launcher] system_config`
selects the system settings layer used for preflight as well as for subsequent
commands. A system deployment keeps its configured terminal key path.

The `research-runs` and insight types stop the deployment before saving their volumes.
Insight archives carry credentials in plaintext, like the terminal key. Restore
keeps matching credentials or installs the archived file.
When a research or insight volume fails to restore, restore removes the volumes of those types it created in
that run, so a retry finds them new again. A volume that existed before the restore stays; restore names it,
because it can hold part of the archive and needs `docker volume rm` before the next attempt.
[Research backups](research.md#backups) · [Insight backups](insight.md#backups)

Backups without names include `login` when `[login] enabled` and `[login] include_in_backup`
are true. The login type stops the deployment while it saves its volume and carries the
login service's keys and certificate authority in plaintext. Restore keeps a matching secret
file or installs the archived one; the restored certificate names the source's `[login] tls_host`.
[Login service](open-webui.md#one-sign-in-through-the-login-service)

Backups without names include `vllm` when `[vllm] enabled` and `[vllm] include_in_backup` are
true. The type stops the deployment while it saves the volume. With `images`, it also brings the
vLLM image, about 26 GB, so the destination serves without a download; name the types, such as
`loaf backup -images`, to leave the image out. [vLLM](launcher.md#vllm)

MCPO is included by default when both `[mcpo] enabled` and
`include_in_backup` are true. Prepare the selected tools before backing
them up. An explicit `mcpo` type can include prepared tools when the
backup default is off. `--no-mcpo` excludes the image and state. The
regular `config` type can still carry the selected definition when it
is inside the configuration directory. Restoring the `mcpo` type enables the recovered
definition. Restore `webui` as well to recover saved MCPO access grants.
[MCPO setup](mcpo.md)

Web search is included by default when `[web_search] enabled` and
`include_in_backup` are true: the `images` type carries the local
`loaf/searxng` image when it exists. The service has no volume. `--no-web-search`
leaves out the image and restore sets `[web_search] enabled = false` in the
restored settings. [Web search](web-search.md#transfer)

`loaf backup --no-terminal-server` leaves out the terminal server: the Open
Terminal image and the `terminal` type with the user volume and key.
`loaf.json` records it. A restore of such a backup sets `[terminal_server]
enabled = false` in the restored settings and removes loaf's saved terminal
connection from the restored WebUI data, so Open WebUI starts without a
terminal. The removal runs Python in a network-disabled container from the
local `loaf/open-webui` image; restore `images` too where it is missing.

```bash
loaf backup project images
loaf restore config --archive /media/transfer/YYYYMMDD-HHMM_local-ai-ferry
```

Restore verifies every member before it changes anything and reports a
named type that the archive lacks. An alias restores the types of its group
that the archive contains. A backup that includes `webui` or
`terminal` stops the project services. A backup of `models` alone stops only
the downloader. Restoring Docker types without `images` requires the matching
local `loaf/ollama-online` helper image.

## Transfer models between existing deployments

Select the `models` type on the source and destination.

```bash
loaf backup models
loaf restore models --archive /media/transfer/YYYYMMDD-HHMM_local-ai-ferry
```

The model store is portable across deployment namespaces: restore `models`
with another `--namespace` than the backup's. The same holds for `source` and
`installers`. Backup stops the selected deployment's downloader. The online
or offline serving profile can stay running if its Ollama container is the
only running consumer of the volume.

Restore supports both legacy manifests and Ollama's `manifests-v2`
registrations. V2 tags can be relative links to content-addressed manifest
blobs. The archive check verifies those links, the manifest blobs' SHA-256
hashes, and the presence and sizes of referenced model blobs before restore
changes the destination volume.

Layer checks use the stored filename and size. Restore reuses existing blobs
with matching names. A same-size damaged layer can pass these checks and
fail inference. Use a clean model store when recovering from suspected
blob damage.

Both directions run in a disposable container from the downloader image
without networking. Backup streams the store with `tar`, reading the manifests
and saved Modelfiles before the immutable blobs they name; it copies nothing
first. Restore unpacks the archive into a scratch directory inside the model
volume and moves new blobs into place by renaming them, so the volume needs
room for the new blobs only once. `rsync` then updates manifests and
Modelfiles; build or upgrade the downloader image while connected to obtain
it. Keep the model catalog stable during transfer by avoiding model pulls,
creation and deletion through the Ollama API.

Restore moves missing blobs first and updates matching manifests and
Modelfiles. It preserves destination-only data by default. Add `--delete`
to remove blobs, manifests and Modelfiles absent from the archive. This can
remove models currently in use. Use `--dry-run` to check which deployment
and archive you selected. To avoid interrupting requests for removed models,
stop inference before mirroring a store. Start the same serving profile
again after the copy.

[Ollama manifest storage](https://github.com/ollama/ollama/blob/v0.40.17/manifest/manifest.go#L1169)

## Transfers between namespaces

Use the same `--namespace` for backup and restore.

```bash
loaf --namespace v1-2-3 backup
loaf --namespace v1-2-3 restore --backup-dir /media/transfer
```

The folder name is `YYYYMMDD-HHMM_v1-2-3_local-ai-ferry`.
Restore selects the newest backup for the requested namespace when searching
a backup directory. Inside a specific folder, it uses the saved namespace. It
checks the saved image tags before loading images or extracting volumes. Only
`source`, `installers`, `models`, `research` and `vllm` restore into another namespace.

[Separate namespaces](launcher.md#run-a-separate-namespace)

## Export cached models during backup

Use `loaf backup --export` to refresh the selected cached Modelfiles before
saving `models`. It uses the same model selection as `loaf download`.
Pass `--models-file PATH` to choose a different INI. All selected models must
already be cached under their selected names, which `loaf download` creates.
Sources that another entry also selects without a name are copied to their
names again first. If export fails,
no new backup is published. Set `export_models = true` under `[transfer]`
to enable the step by default. `--no-export` skips the configured refresh
and still checks the saved definitions.

## Check saved Modelfiles during backup

A backup with `models` checks each saved Modelfile against Ollama's current
definition for the same model. It uses the offline Ollama image in a
network-disabled container with the model volume mounted read-only. Backup
warns about differing definitions, missing referenced blobs, and
definitions it cannot check. It writes the archive with the captured files.

The normal offline transfer sequence is `loaf backup`, `loaf restore`,
then `loaf run offline`. Offline startup applies saved Modelfiles, so a
reported difference can affect the model that starts on the destination.

## Restore behavior

Restore first checks the Docker preconditions that `loaf.json` determines,
so that a large archive is not read in vain: the helper image, and that an
existing WebUI or terminal user volume is unused and empty. The emptiness
check runs the local downloader image without network; restore `images` first
where it is missing. Then it checks every member's hash and content, and the
user volume's ownership labels and storage settings against the settings in
effect after the restore. Nothing changes before all checks pass. Restore applies the
selected types in this order: `source`, `config`, `installers`, `images`,
`models`, `webui`, `terminal`, `mcpo`. Restoring `config` keeps the backup's
namespace and changes only the lines it needs in `config.ini`, so comments
and other settings stay. Restoring `models` or `webui` creates a missing volume with the
labels that Compose gives its own volumes, so Compose later uses it without a
warning. Restoring `terminal` creates the user volume with its ownership
labels and installs the backup's bearer key. A virtualenv restore that
replaces the configured key saves the previous value beside it as
`terminal-server.key.old`. A standalone executable requires a missing or
matching key. Restored settings and installers have owner-only permissions
in a project.

In the system deployment, restored settings in `/etc/loaf` and installers
in `/var/lib/loaf` are readable by the group of those directories, which is
the `docker` group, and new directories are open to that group. The bearer
key keeps its own rule: like the key from `loaf --system setup`, it is
readable by root and the `docker` group and never by others. Restoring
`config` keeps the key at `/etc/loaf/terminal-server.key`, even when the
backup's settings name another path. Writing `/etc/loaf` needs root, so run
the system restore with `sudo`. A successful replacement saves the old key
as `terminal-server.key.old` in the system configuration directory, with
the same restricted access as the active key. A system restore uses the
package's selected configuration and data paths. Cached installers and
the optional test APT repository go under the system data directory. Restore
refuses archived files at the key's path.

Restore starts services only when Modelfile replay is enabled. A project
without settings gets the default `config.ini` and model list, as from
`loaf setup config`. Restoring `source` into a project whose `docs/` holds
the guides that standalone setup exported replaces them with the checkout's
guides as a whole. On a recovered host, run the
printed next command, normally `loaf run offline`, and open the printed address
to sign in or create the first account. When the restored settings enable the
terminal server but its key is missing, the next command is
`loaf setup terminal-server-key`. A restored `apt_repository_dir` setting
needs its repository directory. Copy it to the configured path, or use
`loaf setup apt-repository` to create a test repository and apply
the settings it prints.

Add `--import` or set `import_models = true` under `[transfer]` to start offline
Ollama and import all saved Modelfiles after restoring `models`.
The default uses NVIDIA container access. Add `--cpu` to run the import on CPU.
This step leaves WebUI stopped. Run
`loaf run offline` to start WebUI. If import fails, the restored data remains in
place. Fix the problem and start the desired serving mode. Use `--no-import`
to skip a configured import.

Restoring `models` refuses an archive whose Ollama store a newer Ollama used than the one in this deployment's image.
[Pin image versions](configuration.md#pin-image-versions)

Keep model files in Linux named volumes. Paths can include colons.

## Archive contents

Each backup is a folder named `YYYYMMDD-HHMM_local-ai-ferry`. Use
`--archive PATH` to select a specific backup folder or archive file.

```text
backup/YYYYMMDD-HHMM_local-ai-ferry/
  loaf
  YYYYMMDD-HHMM_local-ai-ferry.tar.gz
```

The archive's first member, `loaf.json`, records the size and SHA-256 hash of
every member and of the launcher. Verify and restore check the members against
it; a launcher with another hash only gets a warning, because the running loaf
restores the archive. A backup folder from a release before 0.5.0 also holds
a `SHA256SUMS` file, which loaf moves with the folder and no longer reads; a
release download keeps its own `SHA256SUMS` for the release files.

In a source checkout, backup builds `data/dist/loaf` from the current working
files before accessing Docker. The first build needs a connected machine;
later builds reuse the downloads cached in `data/install-cache/python/`.

`loaf.json` also lists the archive's types. loaf reads it
before any payload, so it can refuse an unsupported archive or a missing type
without unpacking the rest. Then each type has one plain tar member.
`terminal` has two: `terminal/users.tar` with the user volume, absent before
any account used the terminal, and `terminal/terminal-server.key`. A backup
made with `--no-terminal-server` adds `"skip_terminal_server": true`.

```json
{
  "format": "loaf-archive",
  "version": 3,
  "created": "2026-11-26T18:30:00+01:00",
  "loaf": "0.5.0",
  "deployment": "",
  "launcher": {"size": 22501263, "sha256": "…"},
  "items": [
    {"type": "config", "members": [{"path": "config.tar", "size": 20480, "sha256": "…"}]},
    {"type": "images", "images": ["loaf/ollama-online:latest", "…"],
     "members": [{"path": "images.tar", "size": 7516192768, "sha256": "…"}]}
  ]
}
```

`deployment` is the backup's namespace name, `[launcher] namespace`. The bearer key stays
out of `loaf.json`. Restore accepts archive format 3, which stores the
terminal type as one user volume. `[transfer] backup_version_min` names the
oldest accepted format. Releases before v1.0.0 read only their own format.
Restore an older backup with the launcher in its folder.

Backups are readable only by their owner. In a setgid directory, such as the
system deployment's `/var/lib/loaf/backup`, they are also readable by the
directory's group.

The default directory is `backup/` in the project. Set `[transfer]`
`backup_dir` in `config.ini` for a persistent choice or pass
`--backup-dir PATH` to either command. An explicit relative path resolves
from the shell's current directory. Backup names use local time.
Restore uses the folder it is run from or the folder containing the
executable. It can also select the latest backup from the configured
directory for the requested namespace. Git ignores the default `backup/`
directory and the generated names.

Keep the transfer folder private. The archive contains WebUI data and may
include Git history. `config` carries `config.ini`, so keep credentials in
the applications or host settings that own them. The release executable supplies the packaged defaults and
Docker files. Compose reads a project `.env` only with `[launcher]
docker_env_enable = true`; copy such a file and other external data
separately. The `config` type excludes the configured terminal key file. A
link in `config/` stays a link when it points, relatively, to another
configuration file there; backup refuses any other link and names it. Open
WebUI's saved connection and its credential are part of `webui`. Restore
`terminal` with `webui`, or update the saved connection to the destination's key.

Source checkout backups prepare the launcher wheel, dependency wheels and wheel
cache record for `installers`. Backup reuses a current cache and refreshes it
with package indexes disabled when the package source or Python environment
changes. Run `loaf install` while connected to populate the cache before your
first backup from Debian. Building `data/dist/loaf` caches its checked standalone
Python downloads in `data/install-cache/python/`, so later builds and backups from
the checkout work offline; `installers` carries them.

On Debian, run `loaf setup` in the checkout while connected to fill `data/install-cache/deb/nvidia/`.
Backup includes packages matching the installed NVIDIA toolkit or a complete
prepared set for the host architecture. Without them, backup warns that the
destination needs the toolkit for GPU inference and names the command that
caches its packages for each installation type. On Debian 12 or 13, the
default `loaf setup` also caches Docker's `.deb` files and local APT index
under the installer cache's `deb/docker/`, the Debian packages for Python's
venv support under `deb/python/`, the test package wheels and, once the
terminal image is built, the APT test repository under `deb/test-repository/`.
Backup carries all of them in the `installers` type. Use compatible wheels and
Debian packages on the destination.

Backup stages each member, records its size and SHA-256 hash, and publishes
the folder only after the archive is complete. More than one backup in a
minute gets numbered suffixes such as `-2`. Archives use gzip level 4 by
default. Set `compression_level` under `[transfer]` in `config/config.ini` to
choose a level from 0 through 9. Backup and restore stage uncompressed
members in `/var/tmp` when it is available. Set `TMPDIR` to use a different
temporary filesystem with enough free space. Allow additional space for the
compressed archive at the backup destination and for new blobs in the model
volume. Publishing files and rolling back a source restore can require
short-lived staging on the destination filesystem.

Both commands report per-member progress on standard error. Interactive
terminals show a live bar and ETA when the total is known. Docker exports
show bytes transferred, rate, and elapsed time while they stream. Redirected
logs get periodic updates and a final line for each stage. While Docker prepares
an image export or pauses its stream, the meter shows `waiting for Docker`.

[Which executable a backup carries](cli-help.md#backup) ·
[Local binary build](releases.md#build-and-check-locally) ·
[Terminal server transfer](terminal-server.md#offline-transfer-and-shutdown) ·
[Python wheel preparation](installation.md#prepare-python-installation-offline) ·
[Disconnected installation](installation.md#disconnected-debian-installation)
