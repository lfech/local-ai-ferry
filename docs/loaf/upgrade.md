# Upgrade

[Project overview](../../README.md)

A new release brings its own deployment files. Settings stay in the project or
in `/etc/loaf`, and models, accounts and terminal folders stay in the Docker
volumes. Each upgrade ends with new images: build them while connected, or
load them from an export made with the new release.

Compose no longer reads a `.env` file in the project unless `[launcher]
docker_env_enable = true`. Move its variables into the deployment settings in
Luntu's Configuration page, or enable the setting. `loaf setup --force` now
needs the parts to replace, such as `loaf setup docs --force`.

The model downloader's Compose service is now `ollama-download`; its image stays `loaf/ollama-online`. Run `loaf stop`
before upgrading so that no downloader container keeps the old name `NAMESPACE-ollama-online-1`. To remove
one left over, run `docker stop NAMESPACE-ollama-online-1` and `docker rm NAMESPACE-ollama-online-1`.

The settings database holds the secrets and the Luntu accounts. This release does not read the secret files of loaf 0.12
or older. To keep their secrets and accounts, upgrade such a deployment to loaf 0.13 first, start it once with `loaf run`
as its upgrade guide describes, and then upgrade to this release. Otherwise the deployment starts with new secrets and only the account `admin`. The old
files stay where they are, unused and in plain text: delete them. The `secret_file` and `accounts_file` settings are no
longer read. [OpenLIT sign-in](insight.md#openlit)

## Export before you upgrade

Before every upgrade, save the deployment **with the release that you have now**:

```bash
loaf export backup
```

The Debian system deployment takes `loaf --system export backup`, the standalone executable `./loaf export backup`.
Keep the export folder until the new release works. It also holds the `loaf` executable of the release that made it.

**The way back:** install the earlier release again, as the section of your channel below describes, and import that
export with it:

```bash
loaf import --replace --archive data/exports/YYYYMMDD-HHMM_local-ai-ferry
```

`--replace` puts the export's data in place of the current data of its parts. Chat models, research models and
downloaded datasets are only added, and accounts are merged. [Import options](cli-help.md#import)

What cannot go back: some services convert their data at the first start of a new version, such as the chat database of
Open WebUI and the ClickHouse database of OpenLIT. The earlier release gets their state from the export, so whatever was
added after the export is lost.

## Upgrade to v0.18

The settings database keeps the image versions that its first start stored (`[images]` `*_image`, `*_image_hash` and
`*_version`), so after an upgrade the deployment would go on building on the bases of the earlier release. Adopt the new
versions before you build:

1. Install the new release and run `loaf build luntu`, then `loaf run`.
2. Sign in to Luntu. It asks which image versions of this release the deployment does not use yet, on the sign-in and on
   the Images and Configuration pages: **Adopt and rebuild** saves them, applies them and rebuilds those images; **Keep
   current** leaves yours until a release ships other ones. [New image versions after an upgrade](configuration.md#new-image-versions-after-an-upgrade)
3. Then build the rest with `loaf build`.

`loaf config list` and `loaf status` name the versions that differ, and `loaf build` notes each one that it still builds
on. A base image whose Python does not fit the packaged hash lock, such as a stored `swift_image = python:3.12` for the
MS-SWIFT worker, is refused by the setting's name before anything is built. [loaf build](cli-help.md#build)

## Test parts instead of the test switches

`loaf test` selects optional tests with words instead of the `[tests] run_*_tests` settings and the `RUN_*_TESTS`
variables, which are gone: `loaf test docker`, `loaf test cpu gpu`, `loaf test all -power-loss`. Remove the
`run_*_tests` lines from the `[tests]` section of `cli.ini`, because loaf refuses unknown settings. `loaf test --cpu`
is now `loaf test cpu`. Without words `loaf test` runs the baseline, which now includes the research and training
tests. The part `slow`, the host's tests over 0.5 s, is now `extended`: `loaf test
baseline extended`, and its badge file is `docs/badges/extended.svg`. [loaf test](cli-help.md#test)

## Upgrade to v0.17

**Export before you upgrade, with the old release:** `loaf export backup`. Open WebUI 0.14 converts the chat database at its
first start and cannot go back. To return to loaf 0.16, install it again and import that export.

```bash
loaf export backup   # with the old release
loaf build           # with the new release, or import its images
loaf run
```

- **Exports of loaf 0.16 and earlier** have an older format, which this release refuses. Each export folder carries the launcher
  that imports it: import there, then upgrade.
- **Installers:** `loaf setup` now installs only packages whose hash it recorded. The first setup online fetches the cache
  again; offline, `loaf setup --accept-cache` accepts it. [Checked installers](installation.md#checked-installers)
- **Archive types:** `research-datasets` is `datasets-hub` (downloaded) and `datasets-own`; `luntu` is `accounts` and `projects`.
  Scripts that name the old types need the new names. [Archive types](transfer.md#select-archive-types)
- **Import adds** research models and downloaded datasets to volumes with data, also with `--replace`. It no longer replaces them.
- **Settings:** `[transfer] default_export` takes the place of `default_volumes_included` and `default_optional_parts`, and goes on
  with their stored values. `[openwebui] subagents_background` is gone, because Open WebUI always offers background
  subagents; `subagents_max_background` limits them.

## Upgrade from loaf 0.12 or 0.13

Stop every running `loaf` command, and `loaf stop` the deployment, before you install the new release: the two releases
neither see each other's lock nor read each other's lock file. A loaf 0.12 deployment is upgraded through 0.13 first (see above).

Build the new images while connected, or load them from an export of this release, then start as before:

```bash
loaf build luntu
loaf build openlit   # only with [openlit] enabled
loaf build           # also the research worker image, 9.3 GB with cuda-slim
loaf run
```

The worker image `loaf/swift` is rebuilt because QLoRA needs bitsandbytes in it. Until you do, Luntu lists the QLoRA
recipes as unavailable. Until the other images are rebuilt, loaf refuses what an older image cannot do.
[Image missing or older than loaf](troubleshooting.md#image-missing-or-older-than-loaf)

- Luntu now asks its administrator to confirm the password, which [encrypts the secrets](configuration.md#encrypt-the-secrets).
- OpenLIT users are signed out once. At its start, OpenLIT takes over the `openlit-password` secret as the password of
  its administrator, and updates its stored ClickHouse connection to the current `openlit-clickhouse` secret. [OpenLIT](insight.md#openlit)
- Two of Luntu's containers have new names: `NAMESPACE-research-ui-1` is `NAMESPACE-luntu-ui-1` and
  `NAMESPACE-research-ui-gate-1` is `NAMESPACE-luntu-gate-1`. `loaf run` removes the old ones. Their volumes and networks
  keep their names.
- The example model lists lost the `models.` in front: `model-examples/models.8gb.ini` is `model-examples/8gb.ini` now.
  Change `[launcher] models_file` when it names one of them.
- `models.local.ini` is no longer read. Move its entries into the `models.ini` beside it, then delete the file.
- `config/secrets/` is no longer read. The secrets are in Luntu's settings database; `loaf secrets` lists them. Delete the
  folder when you have taken over what you need: its files are in plain text. While it exists in the project or the
  system configuration folder, `loaf run`, `loaf status` and `loaf secrets` warn about it; loaf never reads or deletes it.
- Generated files moved into the data folder: [Move generated files to the data folder](#move-generated-files-to-the-data-folder).
  `loaf setup` names the old `.venv`, `exports`, `dist` and `.run.lock` that it finds; loaf does not move them.
- If you renewed the OpenLIT password with an earlier release and have not started the new image since, run
  `loaf secrets renew openlit-password` once more, so that OpenLIT takes it over.
- Settings that loaf 0.12 stored under the earlier section names are not read. `loaf run` and `loaf restart` name a
  value that differs from the one in force, once for each difference, after the services have started. `loaf config
  list` shows the former names in a section of their own at any time. Set the values that you want to keep under the
  [current names](#rename-configuration-sections) in Luntu's Configuration page.
- A leftover `config.ini` or `config.local.ini` has no effect and gets a warning. When it selects another namespace
  than the one in force, loaf stops; set `[launcher] namespace` in `config/cli.ini`.
- Exports of loaf 0.12 that hold settings: `loaf import` refuses their `config` type before it changes anything.
  `loaf import -config` imports the rest; set the settings in Luntu. The launcher in the export folder still imports
  all of it.
- `loaf docker prune` removes the untagged images that the new builds leave behind.

## Rename configuration sections

This release renames sections in `luntu.ini`, and `[research.ui] port` in `cli.ini`, without changing what the keys
mean. Settings live in Luntu's settings database, so set the renamed keys there, or in a system or project INI that
seeds it.

| Previous | Current |
| --- | --- |
| `[webui]` | `[openwebui]` |
| `[terminal_server]` | `[open_terminal]` |
| `[web_search]` | `[searxng]` |
| `[research.training] enabled` and the `[research.ui]` keys | `[luntu]`: `enabled` is the training switch, besides `sources_dir`, `prepare` and `gpus` |
| `[research.ui] port` in `cli.ini` | `[luntu] port` in `cli.ini`, default 3002 |
| `[insight.openlit]` and `[insight.telemetry]` | `[openlit]`: `enabled`, `port`, `bind_address` and `url`, besides `telemetry_enabled` and `telemetry_retry_seconds` |

Environment variables and Python setting names keep their old names, such as `LOAF_RESEARCH_UI_PORT` and
`settings.insight_openlit_port`. Compose service names are unchanged. [Configuration](configuration.md)

Run `loaf build`, `loaf download mcpo` and `loaf restart` after upgrading to a release with these changes:

- Settings now live only in Luntu's settings database. The user-facing `config.ini`, `config.local.ini`,
  `config.local.ui` and `.loaf-settings.ini` files are gone, and `loaf config` only lists. If a deployment still
  has settings only in those files, set them in Luntu's Configuration page before upgrading; `loaf setup config` now
  creates only the model list.
- MCPO's prepared tools are bound to the image's content instead of its Docker ID.
- OpenLIT runs behind a sign-in gate. [OpenLIT sign-in](insight.md#openlit)
- Ollama is the only chat engine. Remove the `[vllm]` section from the deployment settings; vLLM serving, `loaf download vllm`,
  `loaf setup inference-key` and the `vllm` export type are gone, and archives with `vllm` are refused.
- In `models.ini`, `model` is now `model_gguf` and `base_model` is `model_safetensors`. The sections are
  `[models.chat.NAME]` with `model_gguf` and `revision_gguf`, and `[models.research.NAME]` with
  `model_safetensors` and `revision_safetensors`; either takes `path` instead.
  Run `loaf download models` to import again. [Select models](launcher.md#select-models)

## Move data to the renamed volumes

The release renames its Docker volumes and archive types after their function. Each name keeps the namespace
prefix, so the default deployment's `loaf-ollama` is now `loaf-models`:

| Previous volume (archive type) | New volume and archive type |
| --- | --- |
| `ollama` (`models`) | `models` |
| `research-models` | `models-research` |
| `open-webui` (`webui`) | `chats` |
| `terminal-users` (`terminal`) | `terminals` |
| `mcpo` | `tools` |
| `research-training` | `models-training` |
| `openlit-clickhouse`, `openlit-data` (`insight-openlit`) | `telemetry`, `telemetry-dashboard` (type `telemetry`) |

Nothing is migrated: the new release ignores the old volumes, and it does not import archives of the previous
release, whose type names it does not know. Stop the deployment, then copy each old volume that holds data into its
new name in a container without network, which keeps owners and permissions:

```bash
loaf stop
copy() { docker volume create --label com.docker.compose.project=loaf --label com.docker.compose.volume=$3 $2
         docker run --rm --network none -v $1:/from:ro -v $2:/to --entrypoint sh loaf/ollama-offline:latest \
             -c 'cp -a /from/. /to/'; }
copy loaf-ollama loaf-models models
copy loaf-open-webui loaf-chats chats
copy loaf-mcpo loaf-tools tools
loaf run offline
```

Replace `loaf` with `loaf-NAME` for a separate namespace and add the other volumes that hold data. The terminal
user volume keeps its own labels instead: `docker volume create --label loaf.terminal.project=loaf --label
loaf.terminal.users=true loaf-terminals`, then copy it the same way. Remove the old volumes with `docker volume rm`
once the deployment works.

Remove `[transfer] export_models` and `import_models`, and every `include_in_backup`
key, from the active settings. `[transfer] default_volumes_included`,
`default_images_included` and `default_optional_parts` replace them; see
[Default selection](transfer.md#default-selection). To move one model instead of the
deployment, use [`loaf model export` and `loaf model import`](transfer.md#move-a-local-model).

Rename `[transfer] export_dir` to `backup_dir`. `backup_version_min` is `archive_version_min` in current releases.
The default is still `exports`, but a relative folder now starts at the [data folder](configuration.md#data-folder).
The option is `--backup-dir`; `--export-dir` is refused with a message that names it.

## Move generated files to the data folder

Everything that loaf generates is now in the [data folder](configuration.md#data-folder) of the deployment. In a source
checkout and in the project of the standalone executable that is `data/`; the Debian system deployment keeps its
folders in `/var/lib/loaf`. loaf neither moves nor removes the files at the old places. `loaf setup` names those it finds:

| Before | Now |
| --- | --- |
| `exports/` | `data/exports/` |
| `.venv/` of a checkout | `data/.venv/` |
| `dist/` with the installer cache, logs and test results | `data/install-cache/`, `data/logs/`, `data/tests/` and `data/dist/` for builds |
| `.run.lock` | `data/.run.lock` |

1. Let every running loaf command finish before you start the new release: the two releases do not see each other's lock.
2. In a source checkout, run `python3 -m loaf install` as for a [new installation](installation.md#source-checkout) and activate `data/.venv`.
3. Move the exports that import should find: `mkdir -p data && mv exports data/exports`. Or name the old folder with
   `loaf import --backup-dir exports`.
4. Remove the other old files when nothing uses them any more. Without the old installer cache, a connected
   `loaf setup` downloads the packages again.

## Switch to native application accounts

Use the previous release for the export and stop commands. Keep the existing deployment namespace and data volumes
for the cutover.

1. In the previous deployment, verify which people own the existing Open WebUI accounts and confirm an authorized
   administrator has an existing WebUI administrator record. Record the expected native roles for those accounts.
2. With the previous release, export the deployment (`loaf backup`), including `webui`, the enabled `insight-openlit` type, and
   the legacy `login` type when enabled. Select the latter explicitly if the old
   configuration excludes it from default exports. Keep the previous launcher and its settings for recovery, then
   run `loaf stop` with that release so the old services release their ports and volumes.
   Keep the WebUI stopped for 30 minutes before starting the new image so all
   legacy Open WebUI sessions expire.
3. Remove the `[login]` section from active settings, including any overrides. Keep the archived configuration with the recovery export. Remove the former login hostname from
   the reverse proxy and regenerate the WebUI and OpenLIT sites if you use a proxy. Drop SSH forwarding for the
   former login account port.
4. Install and build the new release. Set `[openwebui] api_keys_enable = false` for the cutover so keys
   created before shared sign-in stay inactive. Start the new WebUI with access
   limited to the administrators doing the cutover.
5. Sign in with an existing WebUI administrator password. If necessary, recover the verified existing administrator
   account using Open WebUI's password-reset procedure for the deployment database. In **Admin Panel → Users**,
   edit each verified existing account and use **New Password** to enable native sign-in on that record. This
   keeps its WebUI account ID and the chats attached to it. Resolve ambiguous ownership before resetting a
   password. Review roles and revoke any old API keys before enabling that setting
   again. Create fresh accounts only for people without an existing account.

   [Open WebUI administrator recovery](https://docs.openwebui.com/troubleshooting/password-reset/) ·
   [Open WebUI v0.14.3 account update source](https://github.com/open-webui/open-webui/blob/v0.14.3/backend/open_webui/routers/users.py#L1145)

Set up OpenLIT access separately through its local administration workflow. Verify that people can sign in
and reach their own existing data before retiring the recovery deployment. Keep the old login data and credentials
for as long as recovery is required.
[OpenLIT sign-in](insight.md#openlit) · [Recover a legacy archive](transfer.md#select-archive-types)

## Upgrade a source checkout

First [export](#export-before-you-upgrade) with `loaf export backup`. After updating an older checkout, run the source setup command to install
`loaf`. To go back, check out the earlier release's tag, run the source setup command again and
import the export. Deployments created before v1.0.0 are not migrated, so no
`docker-project` link or old `[launcher] version` name is read.

## Upgrade the standalone executable

First [export](#export-before-you-upgrade) with `./loaf export backup`. To go back, put the earlier `loaf` file in place
again (the export folder holds a copy) and import the export.

Replace the `loaf` file, then run `./loaf setup docs --force` in the
deployment to replace the exported guides with those of the new release.
Setup keeps your settings, and the new `loaf` brings its own deployment files.
Build the images while connected with `./loaf build`, or load newer images
from an export. `./loaf version` shows the release in use.

## Upgrade the Debian package

First [export](#export-before-you-upgrade) with `loaf --system export backup`. To go back, install the earlier package with
`sudo apt install --allow-downgrades ./loaf_<version>_all.deb` and run
`sudo /usr/bin/loaf --system import --replace --archive PATH` with the export folder.

Install the new release's package with apt, as for the
[first installation](installation.md#debian-package). The package no longer
ships a `/etc/loaf/config.ini` conffile, so dpkg has no settings file to
replace; deployment settings live in Luntu's database. Build the images while connected with
`/usr/bin/loaf --system build`, or load newer images from an export.

OpenLIT and the telemetry collector are the insight services now: rename their sections from
`[research.openlit]` and `[research.telemetry]` to `[openlit]` with `telemetry_enabled` and `telemetry_retry_seconds`. Their
sections follow only their own settings. `loaf run luntu` starts only Luntu, the research web UI, and the archive
type `insight-openlit` is now `telemetry`.
Run `loaf --system build` before starting the upgraded
deployment; the next `loaf run` removes the containers that still carry the old service names, so that they
release the kept volumes. [Insight](insight.md)

## Remove the research controller

The live research controller is removed, with its research key, the staged recipes and its `research` and
`research-runs` export types. MS-SWIFT stays as the training tool, and Luntu is the research web UI: `loaf research`,
Luntu always runs, and `[luntu] enabled` is its training switch. Its `research-models` and `research-training` types are now `models-research` and `models-training`.
Before starting the new release:

1. With the previous release, export the deployment (`loaf backup`), including the `research` and `research-runs` types. Keep that
   archive with its launcher: those types import only with the release that created them. Run `loaf stop` with that
   release.
2. Remove the `[research] enabled`, `secret_file` and `recipes` settings, the
   `[research.controller]` section and `[tests] run_research_tests` from active settings.
3. After the export is verified, delete the `NAMESPACE-research` and `NAMESPACE-research-runs` volumes and
   `config/research.key`. Remove them with `docker volume rm`.

[Research](../luntu/research.md) · [Archive types](transfer.md#select-archive-types)

## Upgrade an existing terminal deployment

Rebuild with `loaf build`, then run `loaf run online` or `loaf run offline`.
Use `[open_terminal]` in the INI (called `[terminal_server]` before this release) and `http://terminal-server:8000` for the
saved connection in Open WebUI.

Choose `isolated`, `host` or `local` for `[open_terminal] network`.
Loaf reads a saved `internet` value as `local`. If your configuration
still says `connected`, change it to `local` for outbound access.
Set `apt_keep_default_sources = true` to retain the image's Debian sources.
A change to mounts or network policy can replace a chat's
container and its `/home/chat` files and installed packages.
[Terminal network modes](terminal-server.md#network-access)

From the release that adds `root`, commands in chat
containers run as a user named after the Open WebUI account, with `sudo` for
the APT tools, and each account runs at most
`max_workspaces_per_account` containers. The changed mode replaces existing
chat containers at their next start: their `/home/chat` files and installed
packages go, `/home/user` stays and passes to the account's user. Set
`[open_terminal] root = true` to keep root commands.
[Install packages in a chat](terminal-server.md#install-packages-in-a-chat)

Releases before v1.0.0 do not migrate terminal data. This release ignores the
per-account volumes, per-chat volumes and chat package images of earlier
releases. Copy the files you need from them, then remove them. Move the user
volume of release 0.4.0 with export and import as described in
[Upgrade from the local-inference names](#upgrade-from-the-local-inference-names).
List the older resources with:

```bash
docker volume ls --filter label=loaf.tool-server.workspace
docker volume ls --filter label=loaf.terminal.chat-project
docker image ls local/loaf-terminal-chat
```

## Upgrade from the local-inference names

Releases up to 0.4.0 named the default deployment `local-inference`. Its
images were `local/NAME:latest`, its volumes `ollama` and `open-webui`, and
the terminal user volume `loaf-tools-HASH-users`. Every name now starts with
the deployment namespace `loaf`, or `loaf-NAME` for a separate namespace.
Docker cannot rename volumes or images, so the new release starts with empty
volumes until you move the data.

1. Before you replace `loaf`, save the volumes with the old release and stop
   the old deployment:

   ```bash
   loaf backup volumes
   loaf stop
   ```

2. Import the `models` type with the new release, which creates the
   `loaf-models` volume. The release 0.4.0 archive cannot import `images`,
   because its image tags use the old names. Its `webui` and `terminal`
   volumes move with the copy commands below.

   ```bash
   loaf import models --archive /media/transfer/YYYYMMDD-HHMM_local-ai-ferry
   ```

3. Build the images while connected with `loaf build`, or tag the existing
   images with the new names on an offline host. Skip `open-terminal` if the
   terminal server is not in use.

   ```bash
   for image in ollama-online ollama-offline open-webui open-terminal; do
       docker image tag "local/$image:latest" "loaf/$image:latest"
   done
   ```

4. Start the deployment and check your models, accounts and terminal files.
   Then remove the old chat containers, networks, volumes and image tags.
   `loaf docker` covers only the new names. Images tagged in step 3 keep
   their new tags.

   ```bash
   old=label=loaf.tool-server.project=local-inference
   docker container ls -aq --filter "$old" | xargs -r docker container rm
   docker network ls -q --filter "$old" | xargs -r docker network rm
   docker network ls -q --filter label=com.docker.compose.project=local-inference | xargs -r docker network rm
   docker volume ls -q --filter "$old" | xargs -r docker volume rm
   docker volume rm ollama open-webui
   docker image rm local/ollama-online:latest local/ollama-offline:latest local/open-webui:latest local/open-terminal:latest
   ```

Without the old release or its images, copy the volumes directly instead of
steps 1 and 2. Build the new images first, keep the old deployment stopped,
and replace `HASH` with the one in the old terminal volume's name. Each target
volume must be new; it gets the labels that Compose and the terminal server
expect.

```bash
loaf build
copy_volume() {
    docker volume create "${@:3}" "$2"
    docker run --rm --network none --mount "source=$1,target=/from,readonly" --mount "source=$2,target=/to" \
        --entrypoint cp loaf/ollama-online:latest -a /from/. /to/
}
copy_volume ollama loaf-models --label com.docker.compose.project=loaf --label com.docker.compose.volume=models
copy_volume open-webui loaf-chats --label com.docker.compose.project=loaf --label com.docker.compose.volume=chats
copy_volume loaf-tools-HASH-users loaf-terminals --label loaf.terminal.project=loaf --label loaf.terminal.users=true
```

Deployments created before v1.0.0 are not migrated. Select a namespace
explicitly with `--namespace NAME` for a new deployment.

[Docker names](cli-help.md#docker)
