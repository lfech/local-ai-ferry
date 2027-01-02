# Export and import

[Project overview](../../README.md)

Run `loaf export` on the source and copy the entire dated export folder to the
destination. The folder holds the archive and a standalone Linux amd64
fallback launcher. The installed Debian launcher can import directly from
the copied folder or its original media.

Treat the export folder as sensitive: it contains WebUI data and can contain credentials that applications keep in
their own data. The deployment's [secrets](configuration.md#secrets) are not in it, unless you add
[passwords and secrets](#passwords-and-secrets) to an encrypted export. Export also leaves out the terminal key that Open WebUI saves in its database, OpenLIT's session key, its database
password and the hash of its administrator's password, and ClickHouse's preprocessed configuration files, which hold the database password; the importing deployment writes its own.
Restrict access to it and use an encrypted channel when transferring it, or [encrypt the export](#encrypted-exports).
`loaf export` prints the same reminder before its next-step suggestions.

Before it changes anything, `export` and `import` print a table of each part
and ask `Proceed? [y/N]`. Without a terminal they refuse unless you add
`--yes`. `--dry-run` prints the table and stops. An export compares each part
with the newest earlier export of the namespace in the export directory; an
import compares it with this host and with the archive.

[Backups in Luntu](#backups-in-luntu) · [Debian import](#debian-import)

## Backups in Luntu

Luntu's System → Backups page does the same from the browser for accounts with the permission *Back up and restore*
(`x.backups`); every account that sees the system sees the list. It lists the export folders of `[transfer] backup_dir`
with date, size and contents; the command guard mounts that folder at its host path, also when it lies outside the
project. *New export* and *Restore* open the same dialog, described below. The red trash can deletes a folder. Each is a typed command with its plan, shown in Activity, and only one runs at a time.
Opening an export's info refreshes its manifest through the guard's inspect endpoint and falls back to the listed
details when inspection fails; its Verify button checks every archive member hash and image platform without Docker,
between Close and Restore. A verified export shows a green *verified* beside its name, and its info says when it was checked.
A padlock stands before the name of each encrypted export: green and open when one of the saved
[export passwords](#export-passwords) opens it, closed when none does. Point at it to see which one. Verify asks for the
password of an export with a closed padlock.
Luntu does not restore *Source checkout*: run `loaf import source` on the host, because Luntu cannot write the project's code
([why](threat-model.md#what-a-taken-over-command-guard-can-still-do)).
`loaf export --verify` sets the mark too. It holds for this host and this archive: a changed archive or a copy on another host
has none, and a failed check removes it.

**What is it for?** Three purposes choose the parts; afterwards you can check and clear single ones:

| Purpose | Holds |
| --- | --- |
| **Transfer** | What was downloaded or built: Docker images, installers, source, models, downloaded datasets |
| **Local data** | What was made here: settings, accounts, projects, chats, terminal files, tools, trainings, own datasets, traces |
| **Full backup** | Both |

No purpose holds *Dataset sources*, which can be large, and *Passwords and secrets*. Check them yourself.

- *Only* beside a part or section clears everything else. A part that needs another one, such as `terminals` with `chats`,
  checks it too.
- An export starts from the [default selection](#default-selection), a restore from everything that the export holds. A part
  that is missing in the export stays visible and says so. Images are restored only as a whole.
- The last lines say what the choice means: the size, whether chat stops, what is left out that exists only here, and the
  same transfer as a command.
- An [encrypted export](#encrypted-exports) is set up in the same dialog, with the saved password or one for this export.
- Trained models that were published to Chat are part of the chat models. Local data holds their training files, so publish
  them again after such an import.

What happens then:

- Saving `chats`, `terminals`, `tools` or `telemetry` stops the services and starts again those that ran; so does replacing
  them, the models or the research data. Luntu keeps running.
- Replacing a volume moves its current contents aside into a hidden folder of the same volume before writing the
  archive, which takes no extra space and is instant. A restore that fails puts the moved contents back and removes
  what the failed restore wrote; a successful restore deletes the hidden folder. A folder that a service mounts as a
  subpath keeps its inode.
- Only importing Luntu's own accounts, projects or secrets pauses Luntu, and only for that step: it finishes the requests in flight,
  closes its ledger and shows the restore's progress, then reopens, re-reads the restored volumes and loads the page
  again. Saving backups keeps Luntu serving. While other research data is restored, Luntu shows its pages but refuses every
  change to them, such as an upload, a download or a training, so that nothing gets lost. Restoring `config` and `accounts`
  writes the archived settings into the live settings database and merges the accounts under the guard's write lock.
  The secrets of the running deployment stay, except those of an export with [passwords and secrets](#passwords-and-secrets).
- Restoring `accounts`, also as part of `projects` or `secrets`, needs the permission *Manage users*, too: an export can give
  accounts permissions back that were taken away since.
- A restore adds the chat models, research models, downloaded datasets and dataset sources of the export and keeps the
  others, also those that exist only here.
- Every backup made in Luntu carries the standalone launcher, which the Luntu image bundles; it can be imported with
  `loaf` from the command line, and Luntu restores backups that `loaf` made. `source` is offered when the mounted
  project is a source checkout, using the `git` in the guard's image.
- A backup reports its stages (project files, images, volumes, export archive) with the percentage of each stage's
  data size processed and the overall percentage; the total ETA comes from the rates that earlier exports and imports
  measured for each stage's kind of transfer ([runtimes file](configuration.md#runtimes-file)), or, while one is
  missing, from a small probe backup and extract that measures this host's speed before the backup starts.


## Encrypted exports

`loaf export --encrypt` encrypts an export with the deployment's export password. `[transfer] encrypt_exports` on Luntu's
Configuration page makes that the default, also in Luntu's dialog; `--no-encrypt` leaves one export plain.

One export can have a password of its own instead: choose *Another password, for this export only* in Luntu, or run
`loaf export --password-stdin`, which asks for it in a terminal and reads it from standard input in a script. The rule is
that of a Luntu password: 12 to 256 characters, with at least three of lower-case letters, upper-case letters, digits and
symbols. loaf does not keep this password.

**Keep the export password outside the deployment.** Without it nobody can open the export, not even you, and the only copy
is in the deployment that you are saving. Luntu therefore shows it once, right after the export starts: write it down then.
It asks for what the Secrets page asks for, too, and Activity notes that it was shown. `loaf export` never prints it and names
the command that does, `loaf secrets -v`. Luntu's Secrets page shows it at any time. A generated one looks like
`Loaf-7kq2m-x9wtr-...`, without letters and digits that look alike.

An import tries every [export password](#export-passwords) of its own deployment. If none opens the export, loaf asks for the password
before it changes anything; scripts add `--password-stdin`. Luntu asks for it in the dialog of *Restore*, where
*Check password* tries it without restoring anything. `loaf export --verify` and
`loaf setup --archive` need the password, too.

### Export passwords

A deployment has one current export password, for new exports, and keeps the former ones, because the exports made with them
still need them. A renewed, derived or imported password makes the previous one a former one.

- *Export passwords* on Luntu's Secrets page and `loaf secrets` list them with the day of their creation, newest first.
- An export with [passwords and secrets](#passwords-and-secrets) takes all of them along, with their days.
- Remove a former one with the trash can on the Secrets page or `loaf secrets remove NAME` when its exports are gone. loaf
  keeps no copy; an export that still needs it then opens only for somebody who enters it.

### Use the Luntu password

*Use Luntu password* on the Secrets page, or `loaf secrets derive`, makes the export password from the password of a Luntu
administrator, and changes it whenever that Luntu password changes.

- **Both administrators need the same password.** The other deployment opens the exports without asking only when its
  administrator has the same Luntu password and uses it for exports as well.
- Otherwise the import asks. It accepts the password that the export showed (`luntu:...`) and the administrator's Luntu
  password of the exporting deployment. Only the shown one still opens the export when nobody knows that Luntu password any more.
- Whoever gets the export can try passwords on it, so the Luntu password must be a strong one.

### What stays readable

`loaf.json` stays readable, so that you can see what an export holds without its password: the names, sizes, dates and
SHA-256 of its parts, the image names, the namespace and the loaf release. The launcher in the folder is not encrypted either.
The automatic copies in `settings-and-accounts/` are no exports and stay plain; they hold no password.

The key comes from the export password, saved or entered, and the SHA-256 of `loaf.json` through scrypt. Letters that systems
write in different ways, such as an *ü*, count as the same. `loaf.json` holds a random value, so
every export has a key of its own, and an export whose `loaf.json` was changed does not open. The parts are compressed, then
encrypted with AES-256-CTR in blocks of 1 MiB that HMAC-SHA256 protects, so loaf notices every change. loaf uses the program
`openssl` for it. An encrypted export has archive format 8, which releases before v0.17.0 refuse.

### Passwords and secrets

The type `secrets` takes passwords along, so that people sign in on the other deployment as before. It is in no purpose and
no default: add it by name, or check *Passwords and secrets* in Luntu. It turns encryption on, and loaf refuses it in an
export that is not encrypted.

```bash
loaf export backup secrets
```

| In the export | What the import does |
| --- | --- |
| The password hash of each Luntu account that is not blocked, and the first password of `admin` | An account that the import adds gets it and is not blocked. An account that exists keeps its password |
| The administrator password of OpenLIT | It replaces the one of the importing deployment |
| The [export passwords](#export-passwords), current and former | The current one becomes the current one here. All others stay or arrive as former ones, also the one that was current here |
| The keys and tokens between loaf's services, session keys, API keys | Never in an export; every deployment has its own |

- In Luntu, only an account that manages users can export or restore them, because an import can bring administrators.
- When the Luntu password of an administrator [encrypts the secrets](configuration.md#secrets), the export still holds the
  passwords in the table, protected by the password of the export.
- Whoever opens such an export can sign in as every account in it. Choose a strong password for it, and delete the
  export when the move is done.
- While an export or import with this type runs, the passwords lie unencrypted in its temporary folder, which only your user
  can read. After a kill they stay there until your next export or import.

## Accounts in an import

An import merges Luntu's accounts; it never replaces the list:

| Account | What the import does |
| --- | --- |
| An administrator that exists here (an account that manages users) | Nothing: name, password and permissions stay |
| Another account that exists here with the same ID | It keeps its name, password and block, and gets the permissions of the export. It never becomes an administrator this way |
| An account that exists only here | It stays |
| An account that exists only in the export | It is added, blocked, until an administrator gives it a password; with [passwords and secrets](#passwords-and-secrets) it keeps its password. When its name is taken, it is named `NAME.imported` |

The IDs own the research data, so a user finds their datasets and models again after an import. Without
[passwords and secrets](#passwords-and-secrets), exports hold no password.

## Automatic copies of settings and accounts

loaf writes two small files to the folder `settings-and-accounts` in the backup folder, one with the settings and one with
the accounts and their permissions:

- `NAMESPACE_DATE-TIME_settings.ini`
- `NAMESPACE_DATE-TIME_accounts.json`

It does so when Luntu starts, after a change of settings or accounts, at every export and before every import, and only
when the content changed. The newest 50 of each kind stay. They hold no password and no secret, so they do not replace
an [export](#debian-export).

- **Settings:** open Configuration in Luntu, choose **Load a settings file**, check the changes and save them. **Export
  settings** on the same page, or `loaf config export settings.ini`, writes the current settings to one file.
- **Accounts:** `loaf config import FILE.json` merges them by the rules above.

## Debian export

```bash
/usr/bin/loaf --system export
/usr/bin/loaf --system run
```

Use the account that created the export when copying it. New exports are
readable and writable by their owner on filesystems that enforce Unix permissions.

## Debian import

Use the installed Debian launcher to import the complete trusted export.
Check the copy's hashes and use a login with Docker access.
[Check a copied export](#check-a-copied-export)

```bash
sudo /usr/bin/loaf --system import --archive /media/transfer/YYYYMMDD-HHMM_local-ai-ferry
/usr/bin/loaf --system run
```

[Import into the current directory with `--with-project`](cli-help.md#import)

### Fallback without the Debian package

On Debian 12 or 13, the first setup command also installs Docker, the NVIDIA
toolkit and the test packages from the export's matching installer cache when
they are missing. It skips a part whose installers the export lacks.

```bash
cp -r /media/transfer/YYYYMMDD-HHMM_local-ai-ferry ~/loaf
cd ~/loaf
./loaf setup
./loaf import
./loaf run
```

The first setup or import in an export folder makes it the project. It moves
the archive and the launcher unchanged to
`data/exports/YYYYMMDD-HHMM_local-ai-ferry/` and keeps a copy of `loaf` in the
folder. The archive's name gives the directory name, even if you renamed the
folder. Imports find the newest export of the namespace in the settings.
Setup and import end with the command to run next. After setup, it includes
`--archive` when the export belongs to another namespace.

Other commands, or `./loaf` without a command, do not run in an export
folder. They list the typical next steps, the alternative of running the
export's `loaf` from a new project directory, and `./loaf docs` for the
guides.

To leave the export on its media, create the project directory and run the
export's `loaf` by its full path from there:

```bash
mkdir -p ~/loaf && cd ~/loaf
/media/transfer/YYYYMMDD-HHMM_local-ai-ferry/loaf setup
/media/transfer/YYYYMMDD-HHMM_local-ai-ferry/loaf import
./loaf run
```

To recover a source checkout, import `source`, or everything. Import writes
the archived files, including `python-package/`, `docs/` and the Git
history, over existing files in the project and keeps files that the
archive lacks. Local changes to archived files are lost. A file where the
archive has a directory, or the reverse, stops the import before any
change. If moving the files into place fails, import puts back the files
it replaced. Exports leave the host-specific virtualenv behind. Run
`PYTHONPATH=python-package/src python3 -m loaf setup` in the project to
rebuild `data/.venv` from the restored wheels when you develop there.

```bash
loaf import --project-dir ~/src/local-ai-ferry
```

[Docker access](debian.md#docker-access) ·
[Disconnected Debian installation](installation.md#disconnected-debian-installation) ·
[Debian package](installation.md#debian-package)

## Verify an export

```bash
loaf export --verify --archive /media/transfer/YYYYMMDD-HHMM_local-ai-ferry
```

Verification checks every member against `loaf.json` and runs the same
content checks as import: paths and links, model manifests and their blobs,
volume payloads and image tags. It lists the types and their
sizes and reports the operating system and architecture of any saved images.
For an export folder, it reports whether the launcher matches the hash that
`loaf.json` records. It performs no Docker operations and needs no temporary disk
space: it reads the archive once as a stream and keeps only small manifest
files in memory. Without `--archive`, it checks the newest export in the
configured directory. Select the export's namespace with `--namespace` when
applicable.

### Check a copied export

`loaf.json` and the hashes it records travel with the archive. They reveal a
damaged or truncated copy, but not a deliberate change: whoever can change the
transfer media can replace the archive, `loaf.json` and the launcher together.
The **SHA-256 checksums** section shows the archive and launcher hashes
in the format of `sha256sum`. Record these lines apart from the media, for
example on paper or in a separate message, and compare them on the destination
before the first import. `export --verify` prints the same lines.

```bash
cd /media/transfer/YYYYMMDD-HHMM_local-ai-ferry
sha256sum loaf YYYYMMDD-HHMM_local-ai-ferry.tar.gz
```

Or let import compare the archive's hash with the recorded value. It reads
the whole archive before the first change, so another archive changes
nothing:

```bash
loaf import --archive /media/transfer/YYYYMMDD-HHMM_local-ai-ferry --sha256 RECORDED_ARCHIVE_HASH
```

Import and verification also read an archive from a pipe, for example
straight from the host that keeps the export. A pipe has no export folder, so
it brings no fallback launcher:

```bash
ssh backup-host cat /srv/loaf/YYYYMMDD-HHMM_local-ai-ferry/YYYYMMDD-HHMM_local-ai-ferry.tar.gz \
    | loaf import --archive - --sha256 RECORDED_ARCHIVE_HASH
```

Check a release executable or package against the release's `SHA256SUMS` in
the same way.

Inspect an export folder or its archive file without hashing or Docker to see
its creation time, archive size, launcher and parts:

```bash
loaf inspect /media/transfer/YYYYMMDD-HHMM_local-ai-ferry
```

`loaf inspect` without a path lists the exports in the export directory. `loaf export --remove --archive NAME`
deletes one of them. [Command reference](cli-help.md#export)

The same inspection is available in Luntu's System API through the command
guard. `loaf backup` runs `loaf export`, and `loaf restore` runs `loaf import`.

[Release downloads](installation.md#standalone-executable)

## What to take from the data folder

An offline host needs no copy of the data folder (`data/` of a checkout or project, `/var/lib/loaf` of the Debian system
deployment). Export with `loaf export transfer`, or `loaf export backup` to move the deployment. Models, chats, datasets and
trainings are in Docker volumes, not in this folder, so a copy of it would miss them.

| In the data folder | Take it along? |
| --- | --- |
| `install-cache/` (Debian: `dist/install-cache/`) | The `installers` type holds it: Docker, NVIDIA and Python packages and wheels |
| `datasets/`, or the folder in `[luntu] sources_dir` | Only if you want to prepare datasets from these sources again: add the type `datasets-sources`. Datasets that Luntu already prepared are in `datasets-own`. |
| `exports/` | Only the export that you want to import |
| `exports/settings-and-accounts/` | Not needed: `config` and `accounts` hold the same. The files help without an export. |
| `model-exports/` | Only a model that you exported as files in Luntu and want to [move](#move-a-local-model) |
| `.venv/`, `dist/`, `luntu-package/`, `logs/`, `state/`, `tests/`, `runtimes.json`, lock and counter files | No: they belong to this host, and loaf makes them again |

Run `loaf setup` while online before the export, so that the install cache is complete.

## Select archive types

Name the types to export or import. Without names, export saves the
[default selection](#default-selection) and import recovers everything in the
archive.

| Type | Contents | Imported to |
| --- | --- | --- |
| `source` | Git history and working files of a source checkout, without settings, generated files, exports or untracked files in the export folder | The project directory, replacing existing files with the archived ones |
| `config` | Settings, saved Modelfiles and APT source files from `config/`, with links to other files there | The configuration directory |
| `installers` | Cached Python wheels, NVIDIA and Docker Debian packages, the standalone Python runtime downloads and the optional APT test repository | `data/install-cache/`, or `dist/install-cache/` in the Debian system deployment |
| `images` | The core Ollama and Open WebUI images, plus the Open Terminal, MCPO, SearXNG, MS-SWIFT worker (with the `loaf/dataprep` image while `[luntu] prepare = true`) and OpenLIT images when available locally | The Docker image store |
| `models` | Ollama blobs, manifests and saved Modelfiles, without the host's [GPU kernel cache](configuration.md#gpu-kernel-cache) | The `models` volume, merged |
| `models-research` | The safetensors research models with their `loaf-model.json` manifests | The `models-research` volume, also in another namespace. What is missing is added |
| `datasets-hub` | The datasets that Luntu downloaded | `hub/` of the `research-datasets` volume, also in another namespace. What is missing is added |
| `datasets-own` | The datasets that Luntu's accounts uploaded, imported or prepared | `accounts/` of the `research-datasets` volume, new or empty, also in another namespace |
| `datasets-sources` | The files of the sources folder, `[luntu] sources_dir` or `datasets/` in the data folder. Only by name | The sources folder; files that exist stay |
| `chats` | The Open WebUI volume with accounts, chats, settings, [saved functions](open-webui.md#move-installed-functions) and terminal connections | A new or empty `chats` volume |
| `terminals` | The user volume with each account's `/home/user` folder | A new or empty `terminals` volume |
| `tools` | The selected definition, prepared npm and Python tools, tool state and bearer key | A new or empty `tools` volume and `mcpo.json` in the selected configuration directory |
| `models-training` | Luntu's runs (`ui/`) and the exports of the worker | A new or empty `models-training` volume, also in another namespace |
| `accounts` | The names, IDs and permissions of Luntu's accounts | The settings database of the same deployment, [merged](#accounts-in-an-import) |
| `projects` | Luntu's ledger of projects, datasets and runs. Brings `accounts` | A `luntu` volume of the same deployment without a ledger. Luntu creates one on its first start, so import before that, or add `--replace` |
| `secrets` | [Passwords](#passwords-and-secrets), only by name and in an encrypted export. Brings `accounts` | The settings database of the same deployment |
| `telemetry` | OpenLIT's ClickHouse data, accounts and dashboard layouts | New or empty `telemetry` and `telemetry-dashboard` volumes |

| Alias | Types |
| --- | --- |
| `project` | `config`, `installers` |
| `volumes` | `models`, `models-research`, `datasets-hub`, `datasets-own`, `chats`, `terminals`, `tools`, `models-training`, `accounts` and `projects` |
| `transfer` | What was downloaded or built: `source`, `installers`, `images`, `models`, `models-research`, `datasets-hub` |
| `local` | What was made here: `config`, `datasets-own`, `chats`, `terminals`, `tools`, `models-training`, `accounts`, `projects`, `telemetry` |
| `backup` | Both: every type but `datasets-sources` and `secrets` |

An alias leaves out what the deployment does not have; an import selects the types that the archive contains.

`source` exists only in a source checkout. `terminals` always brings `chats`,
which owns the accounts that the folders belong to. Open WebUI saves its
terminal connection with the bearer key in `chats`; export leaves the key out of
that copy, and Open WebUI fills in the importing deployment's key when it starts. Chat containers,
with their `/home/chat` folders and installed packages, stay on the source
host.

The `chats`, `terminals`, `tools` and `telemetry` types stop the deployment's services before
saving their volumes. The research types (`models-research`, the datasets, `models-training`, `accounts` and `projects`) stop nothing: the export
refuses, before it asks, while Luntu uses them; run `loaf stop luntu` first. Telemetry archives hold OpenLIT's own
accounts, without loaf's secrets. [Insight exports](insight.md#export-and-import)
When a volume of these types fails to import, import removes the volumes of
those types it created in that run, so a retry finds them new again. A volume
that existed before the import stays; import names it, because it can hold
part of the archive and needs `loaf docker rm NAME` before the next attempt.
[Research exports](../luntu/research.md#export-and-import) · [Insight exports](insight.md#export-and-import)

Import refuses the retired types of earlier releases: `login`, `vllm`, and the
`research` and `research-runs` types of the removed live research controller.
Use the release that created such an archive, or its bundled launcher. For
the `login` service, use the source namespace on an isolated recovery host and
set up accounts manually. [Upgrade](upgrade.md#remove-the-research-controller)

## Default selection

Without type names, `loaf export` takes what the `[transfer]` lists select in
the Luntu settings database:

- `default_export` names one or more purposes (`transfer`, `local`, `backup`) or types. The shipped value is `backup`.
  `models-training` grows with every training; to leave it out, name the types that you want instead
  ([settings](configuration.md#project-configuration)).
- `default_images_included` names the image groups. The shipped value takes
  every group. The largest is `swift`: the MS-SWIFT worker image and, with `[luntu] prepare`, the data-preparation image.

The lists `default_volumes_included` and `default_optional_parts` of an earlier release go on as `default_export` until you
change that setting.

An item is taken only when the deployment has it. `source` needs a checkout;
`terminals` needs the terminal server; `tools` needs MCPO; `telemetry` needs
the insight services; the datasets and `models-training` need the training services. The
Ollama and Open WebUI images are taken whenever their group is listed. Other
image groups need an enabled service and a local image. Any image may be left
out. Name types on the command line to take exactly those; `images` then saves
every image group. [Select parts](cli-help.md#select-command-parts)

- `--no-terminal-server` leaves out the Open Terminal image and the
  `terminals` type with its user volume and bearer key. Import sets
  `[open_terminal] enabled = false` in the restored settings and removes
  loaf's saved terminal connection from the restored WebUI data, so Open WebUI
  starts without a terminal. The removal runs Python in a network-disabled
  container from the local `loaf/open-webui` image; import `images` too where it is
  missing.
- `--no-mcpo` leaves out the MCPO image and the `tools` type. Import disables
  MCPO and removes its saved WebUI connections.
  [MCPO transfer](mcpo.md#transfer-the-tools)
- `--no-web-search` leaves out the `loaf/searxng` image. Import disables web
  search in the restored settings. [Web search](web-search.md#transfer)

```bash
loaf export project images
loaf import config --archive /media/transfer/YYYYMMDD-HHMM_local-ai-ferry
```

Import verifies every member before it changes anything and reports a named
type that the archive lacks. An alias imports the types of its group that the
archive contains. An export that includes `chats` or `terminals` stops the
project services. An export of `models` alone stops only the downloader.
Importing Docker types without `images` requires the matching local
`loaf/ollama-online` helper image.

Import adds to filled volumes what the types `models`, `models-research`, `datasets-hub` and `datasets-sources` hold and they
lack, so that `transfer` can supply a host again and again. A research model or dataset with the same name stays as it is;
delete it first to get the one of the export. An interrupted import leaves none of them half written. To add research models,
downloaded datasets or accounts, the import stops the services that run, Luntu too, and starts them again afterwards.

Most other data needs new or empty volumes. `loaf import --replace` instead replaces
the current data of the other types, stops the services that run for that and starts them again, and puts the
earlier data back if the import fails or is interrupted. While it runs, a note file `state/.loaf-import-NAMESPACE.json` in the data folder
names the volumes it changes; after a power failure or a kill the next `import`, `run`, `restart` or `export`, or the next
start of Luntu, uses it to put the data back. `source`, `config`, `installers` and image tags are replaced directly
and do not come back. What import adds, it adds in either case; only `--delete` removes chat models that the archive lacks. [Interrupted import](troubleshooting.md#interrupted-import) · [Command reference](cli-help.md#import)

A `tools` export can include prepared tools even when the default leaves it
out. Importing `tools` enables the recovered definition. Import `chats` as
well to recover saved MCPO access grants. The regular `config` type can
still carry the selected definition when it is inside the configuration
directory.

Web search is included by default through the `web-search` image group when
`[searxng] enabled` is true. The service has no volume.

## Transfer models between existing deployments

Select the `models` type on the source and destination.

```bash
loaf export models
loaf import models --archive /media/transfer/YYYYMMDD-HHMM_local-ai-ferry
```

The model store is portable across deployment namespaces: import `models` with
another `--namespace` than the export's. The same holds for `source` and
`installers`. Export stops the selected deployment's downloader. The online
or offline serving profile can stay running if its Ollama container is the
only running consumer of the volume.

Import supports both legacy manifests and Ollama's `manifests-v2`
registrations. V2 tags can be relative links to content-addressed manifest
blobs. The archive check verifies those links, the manifest blobs' SHA-256
hashes, and the presence and sizes of referenced model blobs before import
changes the destination volume.

Layer checks use the stored filename and size. Import reuses existing blobs
with matching names. A same-size damaged layer can pass these checks and
fail inference. Use a clean model store when recovering from suspected
blob damage.

Both directions run in a disposable container from the downloader image
without networking. Export streams the store with `tar`, reading the manifests
and saved Modelfiles before the immutable blobs they name; it copies nothing
first. Import unpacks the archive into a scratch directory inside the model
volume and moves new blobs into place by renaming them, so the volume needs
room for the new blobs only once. `rsync` then updates manifests and
Modelfiles; build or upgrade the downloader image while connected to obtain
it. Keep the model catalog stable during transfer by avoiding model pulls,
creation and deletion through the Ollama API.

Import moves missing blobs first and updates matching manifests and
Modelfiles. It preserves destination-only data by default. Add `--delete`
to remove blobs, manifests and Modelfiles absent from the archive. This can
remove models currently in use. Use `--dry-run` to check which deployment
and archive you selected. To avoid interrupting requests for removed models,
stop inference before mirroring a store. Start the same serving profile
again after the copy.

[Ollama manifest storage](https://github.com/ollama/ollama/blob/v0.40.18/manifest/manifest.go#L1168)

## Move a local model

`loaf model import PATH --as NAME` adds a GGUF file, a folder that `loaf model
export` wrote, or a safetensors folder that you already have, without network
access. `loaf model export NAME --to DIR` writes a chat model out for another
host: its `Modelfile` and every file that it names, as one folder. A chat import
stops the serving profile that runs and starts it again. `loaf run offline`
applies the saved Modelfiles afterwards.
Luntu's Models page does both, too; it exports only to a folder below `data/model-exports`.
The command options are in the [command reference](cli-help.md#model), and
the model list workflow is in [Download and import models](launcher.md#download-and-import-models).

## Transfers between namespaces

Use the same `--namespace` for export and import.

```bash
loaf --namespace v1-2-3 export
loaf --namespace v1-2-3 import --backup-dir /media/transfer
```

The folder name is `YYYYMMDD-HHMM_v1-2-3_local-ai-ferry`.
Import selects the newest export for the requested namespace when searching
an export directory. Inside a specific folder, it uses the saved namespace. It
checks the saved image tags before loading images or extracting volumes. Only
`source`, `installers`, `models`, `models-research`, `datasets-hub`, `datasets-own`, `datasets-sources` and `models-training`
import into another namespace; the others belong to their deployment.

[Separate namespaces](launcher.md#run-a-separate-namespace)

## Check saved Modelfiles during export

An export with `models` checks each saved Modelfile against Ollama's current
definition for the same model. It uses the offline Ollama image in a
network-disabled container with the model volume mounted read-only. Export
warns about differing definitions, missing referenced blobs, and definitions
it cannot check. A difference names `loaf model export NAME --to DIR`, which
writes the model out with its current Modelfile. Export writes the archive
with the captured files.

The normal offline transfer sequence is `loaf export`, `loaf import`,
then `loaf run offline`. Offline startup applies saved Modelfiles, so a
reported difference can affect the model that starts on the destination.

## Import behavior

Import first checks the Docker preconditions that `loaf.json` determines,
so that a large archive is not read in vain: the helper image, and that an
existing `chats` or `terminals` volume is unused and empty. The emptiness
check runs the local downloader image without network; import `images` first
where it is missing. Then it checks every member's hash and content, and the
user volume's ownership labels and storage settings against the settings in
effect after the import. It warns when neither the archive nor this host has
the Ollama or Open WebUI image. Nothing changes before all checks pass. Import
applies the selected types in this order: `source`, `config`, `installers`,
`datasets-sources`, `images`, `models`, `models-research`, `datasets-hub`, `datasets-own`, `chats`,
`terminals`, `tools`, `models-training`, `accounts`, `projects`, `secrets`, `telemetry`. Importing `config` keeps the export's
namespace and saves the archived settings into Luntu's database. When the
database does not exist, it writes them as the initial `config/luntu.ini` seed;
an archived `cli.ini`, when present, supplies the file-only bootstrap settings. Importing
`models` or `chats` creates a missing volume with the
labels that Compose gives its own volumes, so Compose later uses it without a
warning. Importing `terminals` creates the user volume with its ownership
labels. Imported settings and installers have owner-only permissions
in a project.

In the system deployment, imported settings in `/etc/loaf` and installers
in `/var/lib/loaf` are readable by the group of those directories, which is
the `docker` group, and new directories are open to that group. Writing `/etc/loaf` needs root, so run
the system import with `sudo`. A system import uses the
package's selected configuration and data paths. Cached installers and
the optional test APT repository go under the system data directory.

Import starts no service. A project without settings gets the model list in
effect, as from `loaf setup config`. Importing `source`
into a project whose `docs/` holds the guides that standalone setup exported
replaces them with the checkout's guides as a whole. On a recovered host, run the
printed next command, normally `loaf run`, which starts Luntu; start serving
with `loaf run offline` or `loaf run online` to replay the saved Modelfiles.
Open the printed address to sign in or create the first account. An export without
`secrets` carries none: a new deployment creates its own on its first `loaf run`, and an existing one keeps its own. An
imported `apt_repository_dir` setting needs its repository directory. Copy it
to the configured path, or use `loaf setup apt-repository` to create a test
repository and apply the settings it prints.

Importing `models` refuses an archive whose Ollama store a newer Ollama used
than the one in this deployment's image.
[Pin image versions](configuration.md#pin-image-versions)

Keep model files in Linux named volumes. Paths can include colons.

## What a failure leaves

An export or import can end early: a full or read-only disk, a read or write error, a stopped Docker daemon, a signal or
a power failure.

| Phase | What stays as it was | What can be left over |
| --- | --- | --- |
| Export, any phase | Every earlier export and the data in the volumes. No folder with the new export's name appears before it is complete. | Services that the export stopped stay stopped: start them with `loaf run`. After a kill, `.loaf-backup-*` in the backup folder, which `loaf clean` removes, and `loaf-backup-*` in the temporary folder, which the next export removes. |
| Import: unpack and check | Project, images and volumes | Nothing. After a kill, the unpacked export as `loaf-restore-*` in the temporary folder, which the next import removes |
| Import: project files | `source` changes as a whole or not at all. Settings and installers change one file at a time, each as a whole. | Files before the failure are new, later ones old. They do not come back when a later phase fails. |
| Import: images | Volumes | Images that were loaded before the failure |
| Import: new volumes | Every volume that existed | Nothing: the import removes the volumes that it created. An existing empty volume is emptied again. |
| Import with `--replace` | The earlier data: it moves aside first, and goes back after a failure. Added `models` and dataset sources stay; research models and downloaded datasets are added as a whole or not at all. | Nothing, unless putting it back fails too |

When putting the data back fails as well, for example because Docker stopped, the message names the hidden folder in the
volume that holds the earlier data, and the note file stays. Start Docker and run any of the commands that use the note:
it puts the data back and removes the volumes of the failed import.
[Interrupted import](troubleshooting.md#interrupted-import)

A finished export is on its disk, also on a USB stick. If you pull the stick while the export runs, the earlier exports
stay whole and the new one is missing; delete the hidden `.loaf-backup-*` folder on the stick.

## Archive contents

Each export is a folder named `YYYYMMDD-HHMM_local-ai-ferry`. Use
`--archive PATH` to select a specific export folder or archive file.

```text
data/exports/YYYYMMDD-HHMM_local-ai-ferry/
  loaf
  YYYYMMDD-HHMM_local-ai-ferry.tar.gz
```

The archive's first member, `loaf.json`, records the size and SHA-256 hash of
every member and of the launcher. Verify and import check the members against
it; a launcher with another hash only gets a warning, because the running loaf
imports the archive. An export folder from a release before 0.5.0 also holds
a `SHA256SUMS` file, which loaf moves with the folder and no longer reads; a
release download keeps its own `SHA256SUMS` for the release files.

In a source checkout, export builds `data/dist/loaf` from the current working
files before accessing Docker. The first build needs a connected machine;
later builds reuse the downloads cached in `data/install-cache/python/`.

`loaf.json` also lists the archive's types. loaf reads it
before any payload, so it can refuse an unsupported archive or a missing type
without unpacking the rest. Then each type has one plain tar member.
`terminals` has two: `terminals/users.tar` with the user volume, absent before
any account used the terminal. An export
made with `--no-terminal-server` adds `"skip_terminal_server": true`.

```json
{
  "format": "loaf-archive",
  "version": 7,
  "created": "2026-12-14T18:30:00+01:00",
  "loaf": "0.18.0",
  "deployment": "",
  "launcher": {"size": 22501263, "sha256": "…"},
  "items": [
    {"type": "config", "members": [{"path": "config.tar", "size": 20480, "sha256": "…"}]},
    {"type": "images", "images": ["loaf/ollama-online:latest", "…"],
     "members": [{"path": "images.tar", "size": 7516192768, "sha256": "…"}]}
  ]
}
```

`deployment` is the export's namespace name, `[launcher] namespace`. Import accepts archive format 7, which loaf 0.17
and newer write, format 8 for encrypted exports, and records file counts, sizes and image identities for the export and import tables. Import an older
format with the launcher in its export folder. Settings that loaf 0.12 saved are not read:
[Exports of loaf 0.12](upgrade.md#upgrade-from-loaf-012-or-013).

Exports are readable only by their owner. In a setgid directory, such as the
system deployment's `/var/lib/loaf/exports`, they are also readable by the
directory's group.

The default directory is `exports` in the [data folder](configuration.md#data-folder): `data/exports/` of a source checkout or
`<project>/data/exports/` of the standalone executable, and `/var/lib/loaf/exports` of the Debian package. Set `[transfer]`
`backup_dir` in Luntu's Configuration page for a persistent choice; a relative path there starts at the data folder too. Or pass
`--backup-dir PATH` to either command. An explicit relative path resolves
from the shell's current directory. Export names use local time.
Import uses the folder it is run from or the folder containing the
executable. It can also select the latest export from the configured
directory for the requested namespace. Git ignores the
`data/` folder of a checkout.

Keep the transfer folder private. The archive contains WebUI data and may
include Git history. `config` carries the model list, MCPO definition, internal
bootstrap files and the settings snapshot `config/settings.ini`, not secrets;
keep credentials in the applications or host settings that own them. The
release executable supplies the packaged defaults and
Docker files. Compose reads a project `.env` only with `[launcher]
docker_env_enable = true`; copy such a file and other external data
separately. A
link in `config/` stays a link when it points, relatively, to another
configuration file there; export refuses any other link and names it. Open
WebUI's saved connection and its credential are part of `chats`.

Source checkout exports prepare the launcher wheel, dependency wheels and wheel
cache record for `installers`. Export reuses a current cache and refreshes it
with package indexes disabled when the package source or Python environment
changes. Run `loaf install` while connected to populate the cache before your
first export from Debian. Building `data/dist/loaf` caches its checked standalone
Python downloads in `data/install-cache/python/`, so later builds and exports from
the checkout work offline; `installers` carries them.

On Debian, run `loaf setup` in the checkout while connected to fill `data/install-cache/deb/nvidia/`.
Export includes packages matching the installed NVIDIA toolkit or a complete
prepared set for the host architecture. Without them, export warns that the
destination needs the toolkit for GPU inference and names the command that
caches its packages for each installation type. On Debian 12 or 13, the
default `loaf setup` also caches Docker's `.deb` files and local APT index
under the installer cache's `deb/docker/`, the Debian packages for Python's
venv support under `deb/python/`, the test package wheels and, once the
terminal image is built, the APT test repository under `deb/test-repository/`.
Export carries all of them in the `installers` type. Use compatible wheels and
Debian packages on the destination.

Export stages each member, records its size and SHA-256 hash, and publishes
the folder only after the archive is complete. More than one export in a
minute gets numbered suffixes such as `-2`. Archives use gzip level 4 by
default. Set `compression_level` under `[transfer]` in Luntu's Configuration
page to choose a level from 0 through 9. Export and import stage uncompressed
members in `/var/tmp` when it is available; the guard stages in its backup folder because its `/tmp` is a small
tmpfs. Set `TMPDIR` to use a different temporary filesystem with enough free space. Allow additional space for the
compressed archive at the export destination and for new blobs in the model
volume. Publishing files and rolling back a source import can require
short-lived staging on the destination filesystem.

Both commands report per-member progress on standard error. Interactive
terminals show a live bar and ETA when the total is known. For the first
seconds, the ETA comes from the rate of earlier transfers of the same kind and
is marked `~` ([runtimes file](configuration.md#runtimes-file)). Docker exports
show bytes transferred, rate, and elapsed time while they stream. Redirected
logs get periodic updates and a final line for each stage. While Docker prepares
an image export or pauses its stream, the meter shows `waiting for Docker`.

[Which executable an export carries](cli-help.md#export) ·
[Local binary build](releases.md#build-and-check-locally) ·
[Terminal server transfer](terminal-server.md#offline-transfer-and-shutdown) ·
[Python wheel preparation](installation.md#prepare-python-installation-offline) ·
[Disconnected installation](installation.md#disconnected-debian-installation)
