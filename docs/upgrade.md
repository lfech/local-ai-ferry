# Upgrade

[Project overview](../README.md)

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

Secret files moved into one folder, `config/secrets/`, with names that follow their part and the suffix `.secret`. Move
`config/terminal-server.key` to `config/secrets/terminal-server.secret`, `config/insight-openlit.env` to
`config/secrets/insight-openlit.secret` and `config/research-ui.accounts` to `config/secrets/research-ui-accounts.secret`,
with `research-ui.accounts.passwords` as `research-ui-passwords.secret`, `research-ui.signing.key` as
`research-ui-signing.secret` and `luntu-runner.key` as `research-ui-runner.secret`. Make the folder owner-only (`chmod 700`)
and adjust the `secret_file` and `accounts_file` settings if you set them. In the system deployment, create
`/etc/loaf/secrets` (`sudo install -d -m 2770 -g docker /etc/loaf/secrets`) and move `/etc/loaf/terminal-server.key`
into it as `terminal-server.secret`; the package does this for new installations only.

Run `loaf setup insight-key` and `loaf restart` to replace OpenLIT's published default password in an existing
deployment. [OpenLIT sign-in](insight.md#openlit)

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
  creates only the model list and `models.local.ini`.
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
The default backup folder remains `exports/` in the project and `/var/lib/loaf/exports` for the system deployment.
The option is `--backup-dir`; `--export-dir` is refused with a message that names it.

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
   [Open WebUI v0.13.4 account update source](https://github.com/open-webui/open-webui/blob/v0.13.4/backend/open_webui/routers/users.py#L878-L950)

Set up OpenLIT access separately through its local administration workflow. Verify that people can sign in
and reach their own existing data before retiring the recovery deployment. Keep the old login data and credentials
for as long as recovery is required.
[OpenLIT sign-in](insight.md#openlit) · [Recover a legacy archive](transfer.md#select-archive-types)

## Upgrade a source checkout

After updating an older checkout, run the source setup command to install
`loaf`. Deployments created before v1.0.0 are not migrated, so no
`docker-project` link or old `[launcher] version` name is read.

## Upgrade the standalone executable

Replace the `loaf` file, then run `./loaf setup docs --force` in the
deployment to replace the exported guides with those of the new release.
Setup keeps your settings, and the new `loaf` brings its own deployment files.
Build the images while connected with `./loaf build`, or load newer images
from an export. `./loaf version` shows the release in use.

## Upgrade the Debian package

Install the new release's package with apt, as for the
[first installation](installation.md#debian-package). The package no longer
ships a `/etc/loaf/config.ini` conffile, so dpkg has no settings file to
replace; deployment settings live in Luntu's database. The package keeps an
existing terminal server key. Build the images while connected with
`/usr/bin/loaf --system build`, or load newer images from an export.

OpenLIT and the telemetry collector are the insight services now: rename their sections from
`[research.openlit]` and `[research.telemetry]` to `[openlit]` with `telemetry_enabled` and `telemetry_retry_seconds`; rename the secret
file from `research-openlit.env` to `config/secrets/insight-openlit.secret`, so that OpenLIT's database keeps its passwords. Their
sections follow only their own settings. `loaf run research` starts only Luntu, the research web UI, and the archive
type `insight-openlit` is now `telemetry`.
Run `loaf --system setup insight-key` and `loaf --system build` before starting the upgraded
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

[Research](research.md) · [Archive types](transfer.md#select-archive-types)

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
