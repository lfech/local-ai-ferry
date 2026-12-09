# Open WebUI

[Project overview](../README.md) · [Configure a deployment](configuration.md)

[Sign in and choose a model](#webui-settings) · [Image and features](#image-and-features) ·
[Tools and workspaces](#tools-and-workspaces) · [Install functions](#open-webui-example-functions) ·
[Remote access](#remote-access) · [Local network access](local-network.md) ·
[Desktop and editor integrations](#desktop-and-editor-integrations) · [Troubleshooting](#troubleshooting)

## WebUI settings

Open the address printed by `loaf run online` or `loaf run offline`. The default is
**http://localhost:3000**. With authentication enabled, create the first admin
account or sign in. Check the Ollama connection and select your model.

| Setting | Starting value |
| --- | --- |
| Ollama URL | `http://ollama-offline:11434` |
| Model | Full `hf.co/...` name from your list, or an existing local alias |
| Context length (`num_ctx`) | Explicitly `16384` for the Qwen3 examples |
| Maximum output tokens | Initially `4096`, including reasoning |
| Temperature | Upstream defaults, or `0.6` for Qwen3 / `0.7` for Ministral reasoning |

Connection settings are in the admin area. Model and chat Advanced Params hold
context and sampling settings. Saved WebUI preferences can override environment
defaults.

Ministral without a saved context override uses the configured server context.
Qwen3's published presets request 40960 context tokens and 32768 output tokens;
explicitly override them for the memory estimates in [the model guide](models.md).
See [Open WebUI's context settings](https://docs.openwebui.com/getting-started/quick-start/connect-a-provider/starting-with-ollama/#context-length-num_ctx-and-ollama_context_length).

The WebUI volume holds accounts, chats, settings and the
`.webui_secret_key` used to sign sessions. Open WebUI creates the key on
first start. The same volume is used across restarts and profile switches.
The `webui` backup type carries the key and the account data to another host.

[WebUI data in backups](transfer.md#select-archive-types) ·
[Conversation roles must alternate](#conversation-roles-must-alternate)

### Accounts and private chats

Open WebUI closes sign-up after the first account becomes its administrator. The administrator adds further
accounts under **Admin Panel → Users**. If sign-up is reopened in the admin settings, new accounts wait as
pending until an administrator approves them. With the login service, Rauthy decides who can sign in instead.

Each account's chats stay private in every sign-in mode. Loaf sets `ENABLE_ADMIN_CHAT_ACCESS` and
`ENABLE_ADMIN_EXPORT` to `false`, so WebUI administrators can neither open other accounts' chats nor download
the chat database or all chats. Move WebUI data with the `webui` backup type.
[Open WebUI environment variables](https://docs.openwebui.com/getting-started/env-configuration/)

### API keys

Loaf enables API keys by default in both serving profiles. Set
`[webui] api_keys_enable = false` in `config.ini` and run `loaf run` or
`loaf restart` to disable them. The [settings sync](#settings-sync) applies
the value even when the WebUI database already has a different one saved.
With [Rauthy sign-in](#one-sign-in-through-the-login-service), WebUI requires a Ferry session and rejects API keys.

Create a key in **Settings → Account** under **Secrets**. An administrator
must grant the **API Keys** feature permission before a non-admin account
can create or use a key. [Open WebUI API keys](https://docs.openwebui.com/features/authentication-access/api-keys/)

### Run without signing in

`auth = true` is the default. To run without sign-in, set `auth = false` under
`[webui]` in `config.ini` and run `loaf run offline` or `loaf run online`. This sets
`WEBUI_AUTH=false` when Compose creates the WebUI container.

Choose the authentication mode before creating users in a fresh WebUI volume.
A separate namespace gives you a fresh volume for single-user mode.
Anyone who can reach an instance without sign-in can use it. Keep the default
loopback binding and check the Docker version's loopback behavior before using
this mode on a connected host.

[Open WebUI single-user mode](https://docs.openwebui.com/getting-started/quick-start/#single-user-mode-no-login) ·
[Docker loopback publishing](local-network.md#remove-local-network-publishing)

### One sign-in through the login service

The login service runs Rauthy as the source of accounts for Open WebUI and
OpenLIT. Both applications send their users to Rauthy for sign-in.

1. Set `[login] enabled = true` in `config.ini`. A blank `[login] tls_host`
   is the deployment namespace below `localhost`, `loaf.localhost` or
   `loaf-NAME.localhost`; set a real domain only behind a TLS reverse proxy.
   `[webui] auth` must stay `true`.
2. Run `loaf setup login-key` and `loaf build`. The setup step writes the
   service's secrets, its certificate authority and a certificate for
   `[login] tls_host` to `[login] secret_file`.
3. Leave `[login] url` blank for plain HTTP. The login service then answers at
   `http://login.localhost:PORT` (`http://login.localhost:3100` by default).
   Browsers resolve every name below `localhost` to this machine, so this needs
   neither a hosts entry nor a trusted certificate.
4. To put the login service behind a TLS reverse proxy, set
   `[login] url = https://login.example.org` and
   `[login] tls_host = login.example.org`, run `loaf setup login-key` again to
   issue its certificate, and print the proxy's sites with
   `loaf integration nginx` or `loaf integration apache2`. The proxy forwards
   the login name to `[login] bind_address:[login] port`; the applications
   reach the name on the internal login network.
5. Run `loaf run offline` or `loaf run online`. The ready message names the
   login service's account page.

Sign in as `admin@[login] tls_host` with `ADMIN_PASSWORD` from the secret file
and change the password on the account page. The administrator's own
administration at `/auth/v1/admin` needs no second factor. MFA stays optional:
an account can register a passkey, or email OTP, which Rauthy offers as its
only OTP provider and which needs an SMTP server that loaf does not configure.

The Rauthy administrator manages accounts, passwords and Ferry grants under **Users**. Assign `user` to
anyone who needs WebUI chat, including researchers who chat. Assign both `user` and `admin` to administrators
who need the native WebUI admin panel. Apply these grants to the initial Rauthy account too if it needs WebUI
access. The WebUI grants apply from the first sign-in. `rauthy_admin` grants Rauthy's own administration.
Deleting a role in Rauthy removes that grant from every account, including when another role has the same name.

| Role in the login service | Open WebUI | OpenLIT |
| --- | --- | --- |
| `user` and `admin` | Administrator | Dashboard access |
| `admin` alone | No WebUI grant | Dashboard access |
| `user` | User | No dashboard grant |
| `researcher` alone | No WebUI grant | No dashboard grant |
| none | No WebUI grant | No dashboard grant |

The login service also records each account's consent to training use as a group under **Users**. Only the
Rauthy administrator assigns these groups. Give each account one of them; an account with more than one counts
as not released:

| Group | Chats as training data |
| --- | --- |
| `consent-given` | Released |
| `consent-awaiting` | Not released; the account has not decided yet |
| `consent-denied` | Not released |
| none | Not released, as for `consent-awaiting` |

Change the group whenever the account holder gives or withdraws consent. A change applies to training data
exported afterwards. It does not remove what an earlier export already used: removing that influence needs
a revoked or retrained adapter. Ferry does not export training data yet, so these groups have no effect so far.

Open WebUI uses the linked OIDC subject for sign-in. Existing password accounts with the same email
need an explicit account migration to retain their chats under Rauthy sign-in. Ferry WebUI sessions expire
30 minutes after sign-in. Protected requests also check the session's current grants with Rauthy. Losing
the required grant, losing WebUI admin privileges, revoking the OAuth session or losing contact with Rauthy
ends access through the current session on the next protected request. Rebuild the WebUI image when applying
this policy and sign in again to issue a session under it. Setting `enabled = false`
stops the login service at the next `loaf run` and restores Open WebUI's
password sign-in and sign-up. OpenLIT then asks for its [local password](insight.md#openlit).

With the default `[login] url`, an SSH forward also needs
`-L 3100:127.0.0.1:3100`, and the browser opens `http://login.localhost:3100`.
Behind a reverse proxy, set `[login] webui_url` to the address that users visit,
because the login service accepts sign-ins only for that address.

[Login settings](configuration.md#settings-and-shipped-defaults) ·
[Login data in backups](transfer.md#select-archive-types) ·
[Rauthy documentation](https://sebadob.github.io/rauthy/)

### Ollama access with Rauthy

In login-enabled deployments, the inference router connects Open WebUI to the bundled Ollama service in
both serving profiles. Change the shared model catalogue in the selected `models.ini` and run `loaf run`
for the serving profile to apply it. Open WebUI model access grants still apply to this catalogue. Ollama
downloads, imports and server management use the operator's `loaf` commands. [Model selection](launcher.md#select-models)

### vLLM access

When vLLM is enabled, Ferry's WebUI connection to Ollama lists and serves only
the configured Ollama catalogue, including when the login service is disabled.
[Catalogue and GPU placement](launcher.md#place-ollama-and-vllm)

With `[vllm] enabled = true`, loaf keeps one OpenAI-compatible connection in Open WebUI for the
[vLLM backend](launcher.md#vllm): `http://vllm:8000/v1` without the login service, or the `inference-vllm`
router at `http://inference-vllm:8090/v1` with it. An administrator grants access to each model name in
**Workspace → Models**, as for Ollama's models. WebUI looks up the current grants and signs a 30-second
assertion for the account and deployed pins. The router filters model listings to the signed grants and
requires the exact granted alias on each completion. vLLM accepts these requests only from a router using
the current base and adapter pins. Its adapter-management, tokenizer and metrics routes stay unreachable,
and Open WebUI has no direct route to vLLM with Rauthy. [vLLM API-key scope](https://docs.vllm.ai/en/v0.34.0/usage/security/)

The settings sync replaces only the address that loaf saved, keeps the saved options of loaf's connection and the
administrator's own connections, and removes loaf's connection when vLLM is turned off. When it turns Open WebUI's
OpenAI API on for vLLM, it turns off the connections that the API had kept inactive, such as Open WebUI's default
`https://api.openai.com/v1`, so that none of them starts to answer. The connection follows the deployment also with
`[webui] disable_startup_config_sync = true`.

### Account identity and revocation

Ferry services accept only access tokens that the configured login issuer issued to their own client. Each
service sends the token to Rauthy's user-info endpoint, so Rauthy verifies the signature, expiry and enabled
account and returns the current grants. A missing grant, an unexpected subject or an unreachable login service
denies access. Ferry identifies an account by the issuer and Rauthy subject, never by email.
The research API and model routing derive the same opaque account ID from these values. Keep `[login] tls_host`
and `[login] url` when restoring a deployment so that its accounts keep their resources.

| Service | Grant checked | When a grant is removed or the account is disabled |
| --- | --- | --- |
| Open WebUI | `user`, and `admin` for administration | The next protected request ends the session. Every session ends 30 minutes after sign-in. |
| Model routing | WebUI session | Each request carries a 30-second assertion from the current WebUI session. |
| OpenLIT | `admin` | The next page or API request needs a new sign-in. |
| Research account API | `researcher` | The next request is refused. A queued run fails at its start, and a running run finishes. Its results remain visible after the grant is restored. |

The research controller keeps a submitted token in memory until the run starts and does not refresh it, so a
queued run needs a token that is still valid at its start.

## Image and features

### Select the WebUI image

The default `[images] webui_image` is
`ghcr.io/open-webui/open-webui:v0.13.4-slim`. It supports accounts, Ollama
chat and local file storage with the default SQLite database. Slim omits
the bundled runtimes for embeddings, speech and document extraction. Knowledge
search on slim needs external embeddings and a PostgreSQL server with
pgvector for vector storage. Document extraction and voice likewise need
compatible services for the features you use.

For local processing inside the WebUI container, set `webui_image` to a
standard image such as `ghcr.io/open-webui/open-webui:v0.13.4` and run
`loaf build` on the connected preparation host. The upstream `:main` tag
tracks builds from the main branch. Use a version tag or digest when you
need to reproduce the deployment. Ferry builds the login policy against the pinned authentication code.
A WebUI version that changes those authentication entry points requires an updated Ferry patch.

[Image variants and feature providers](https://docs.openwebui.com/getting-started/quick-start/#image-variants) ·
[Image build](cli-help.md#build) ·
[Open WebUI branding terms](https://github.com/open-webui/open-webui/blob/v0.13.4/LICENSE)

### Prepare optional features offline

Basic chat uses the downloaded Ollama model. Prepare optional embedding or
speech models, tools, function dependencies and document processors while
connected. Test the features you plan to use with the destination's network
access. For image input, test an actual image with the selected model.

[Open WebUI offline guide](https://docs.openwebui.com/tutorials/maintenance/offline-mode/)

### Subagents, Python and media generation

These `[webui]` settings apply to both serving profiles.

| Setting | Default | Effect |
| --- | --- | --- |
| `subagents` | `true` | Enables Open WebUI subagents for models that use native tool calling in saved chats. |
| `subagents_max_concurrent` | `2` | Maximum simultaneous foreground subagents per WebUI worker. |
| `subagents_background` | `false` | Allows the parent chat to continue while a subagent runs. |
| `subagents_max_background` | `1` | Maximum simultaneous background subagents per WebUI worker. |
| `code_execution` | `true` | Enables browser-based Python code execution and the code interpreter with Pyodide. |
| `image_generation` | `false` | Enables image generation. |
| `image_prompt_generation` | `true` | Lets Open WebUI generate an image prompt from the conversation. |
| `video_generation` | `false` | Enables video generation. |
| `video_timeout`, `video_poll_interval` | `900`, `5` | Sets the video job timeout and polling interval in seconds. |
| `disable_startup_config_sync` | `false` | `true` keeps the settings stored in Open WebUI instead of applying these keys on every start, run and restart. [Settings sync](#settings-sync) |

These settings, `api_keys_enable` and the [web search](web-search.md)
settings reach Open WebUI through the [settings sync](#settings-sync). The
video job timeout and poll interval are read each time Open WebUI starts.
Open WebUI applies a changed foreground concurrency limit only after a
restart, so use `loaf restart` for that one.

### Settings sync

Open WebUI keeps most settings in its database. It seeds a missing setting from
its environment, so a changed `config.ini` would otherwise reach only new
WebUI volumes. Loaf therefore writes its WebUI settings into the stored
configuration:

- on every WebUI container start, before Open WebUI starts;
- after `loaf run offline` or `loaf run online` and `loaf restart`. Compose
  keeps an unchanged running container, so loaf then applies the settings to
  the running WebUI, which reads them from its database on each request.

The sync covers the `[webui]` feature settings above, `api_keys_enable`, the
web search switch, engine, language, result count and confirmation, the web
search banner, the model defaults for the terminal and web search
capabilities, and the MCPO tool preselection. Changes made to these in the
admin panel last until the next run or restart.

Set `[webui] disable_startup_config_sync = true` to keep the admin panel's
values instead. Loaf then leaves stored settings alone and Open WebUI only
seeds missing ones. The connections still follow the deployment: loaf's
MCPO connections, the bearer key of its saved terminal connection, because
a stale key breaks those services, and the [vLLM connection](#vllm-access).

Set up image and video connections in **Settings → Images & Videos** in
the admin area. Select the default models and set the image dimensions and
steps for providers that accept them. For offline use, the provider must
be reachable from the offline WebUI container. Pyodide runs in the browser
and loads its runtime from WebUI. With the slim image, the browser can
fetch extra Pyodide packages from jsDelivr. Use the standard Open WebUI
image if you need its bundled Pyodide packages offline.

[Open WebUI configuration in v0.13.4](https://github.com/open-webui/open-webui/blob/v0.13.4/backend/open_webui/config.py) ·
[Subagents](https://github.com/open-webui/docs/blob/main/docs/features/chat-conversations/chat-features/subagents.mdx) ·
[Image connections](https://github.com/open-webui/open-webui/blob/v0.13.4/backend/open_webui/utils/images/connections.py) ·
[Open WebUI slim images](https://github.com/open-webui/docs/blob/main/docs/getting-started/quick-start/tab-docker/ManualDocker.md) ·
[Video connections](https://docs.openwebui.com/features/chat-conversations/image-generation-and-editing/video-generation/)

## Tools and workspaces

Use Open Terminal for commands and files in per-user workspaces, or MCPO to
connect tools supplied by Model Context Protocol servers. These services are
optional and can be prepared on a connected host for offline use.

[Open Terminal setup and access](terminal-server.md#enable-and-connect) ·
[MCPO setup](mcpo.md)

## Open WebUI example functions

These filters ship with the local guides, including the guides exported by
`loaf setup docs`. You can copy the Python source into the editor on a
disconnected deployment. Functions run Python on the Open WebUI server.
Review the entire source before installing one. loaf installs one of them
itself: the [chat trace filter](insight.md#chat-traces) while
`[insight.telemetry]` is enabled.

### Add a function from a local Python file

1. Sign in as an administrator and open **Admin Panel → Functions → Create**.
2. Enter an ID such as `markdown_normalizer` using letters, digits and
   underscores. Enter a display name and a short description.
3. Open the example's `.py` file in a text editor. Replace the sample code
   in the function editor with the entire file and click **Save**. Open
   WebUI identifies the type from the Python class.
4. In **Admin Panel → Functions**, turn on the function. Leave **Global**
   off while testing it on one model.
5. Open **Workspace → Models**, edit the model you use and select the
   function under **Filters**. If there is no workspace model to edit,
   create one and select your downloaded Ollama model as its base. Save
   the model and reload the chat or start a new one with that workspace
   model. If the filter exposes a switch, use the chat input's **+** menu
   to enable it for the conversation. Filters without a switch apply
   whenever the selected model uses them.

On a connected host, **Import from URL** accepts a link to a Python file.
Review the imported code in the editor before saving it.

[Open WebUI function setup](https://docs.openwebui.com/features/extensibility/plugin/functions/) ·
[Workspace models](https://docs.openwebui.com/features/workspace/models/)

### Included filters

- [Markdown Normalizer](examples/functions/markdown_normalizer.py)
  repairs common Markdown formatting in model replies, including headings,
  code fences and tables. [Upstream v1.2.9](https://github.com/Fu-Jie/openwebui-extensions/blob/3c16fbf5effdbdd444b0bb4abd3907fab3c205c2/plugins/filters/markdown_normalizer/markdown_normalizer.py)
- [Metadata ID Debug](examples/functions/metadata_id_debug.py) shows chat
  and message IDs in the browser console when troubleshooting chat or
  workspace selection. [Upstream v0.2.0](https://github.com/Fu-Jie/openwebui-extensions/blob/3c16fbf5effdbdd444b0bb4abd3907fab3c205c2/plugins/filters/metadata-id-debug/main.py)
- [Ollama Tool History Compatibility](examples/functions/ollama_tool_history.py)
  helps strict Ollama templates resume a chat after an interrupted tool
  turn. [Setup for affected models](#conversation-roles-must-alternate)

The downloaded functions carry [Fu-Jie's upstream MIT license](examples/functions/LICENSE.fu-jie.txt).

### Move installed functions

The default SQLite database stores the function source and settings. Back
up and restore the [`webui` archive type](transfer.md#select-archive-types)
to move them with the WebUI data. If a function installs extra Python
dependencies into the running container, prepare those separately for
the destination so they remain available after container replacement.

[Open WebUI function storage](https://github.com/open-webui/open-webui/blob/v0.13.4/backend/open_webui/models/functions.py)

## Remote access

### Network and offline access

The default host binding is `127.0.0.1:3000` and the container port is
`8080`. To use a different host address or port, set `bind_address` and
`port` under `[webui]` in `config/config.ini` and rerun the serving
command. Keep the loopback binding when forwarding the port over SSH or
running a reverse proxy on the same host.

Offline WebUI uses an internal inference network for Ollama and a bridge
named `web` for browser access. The online profile uses the `connected`
bridge. Ollama answers at the same container URL in both profiles.
Both profiles disable the OpenAI API connection by default and opt out of
telemetry.

Open WebUI's offline settings suppress automatic downloads and update
checks. They are enabled in the offline profile. Set `[online]
webui_downloads = false` to enable them for the online profile too.
The WebUI container can still reach external networks through its bridge
while the host is connected. Disconnect the host for an isolated deployment.

### SSH forwarding

From a Debian or WSL2 shell, open an SSH forward to a headless host.

```bash
ssh -N -L 3001:127.0.0.1:3000 user@debian-host
```

Keep that terminal open and browse to **http://localhost:3001**. Use a free local port for the forward.

### Reverse proxy for Open WebUI

Generate a site for the proxy running on the same host as the deployment.
The template fills in the WebUI bind address and port from the selected
configuration. A wildcard address uses the corresponding loopback address,
so WebUI can stay bound to loopback when the proxy accepts remote connections.

```bash
loaf integration nginx > loaf-nginx.conf
loaf integration apache2 > loaf-apache2.conf
```

Choose one template. Replace `webui.example.invalid` with the hostname users
will visit, and replace both TLS paths with the certificate chain and private
key for that hostname. The configuration also has a site for the login service
with an https `[login] url`, and for each enabled insight dashboard with an
https `url` ([OpenLIT behind a reverse proxy](insight.md#dashboards-behind-a-reverse-proxy)). Keep WebUI sign-in enabled when serving other users.
Both configurations forward WebSocket upgrades and allow long-running
responses. The nginx template sets a 100 MiB upload limit.

- For nginx on Debian, install the edited file under `/etc/nginx/conf.d/`.
  Run `sudo nginx -t` before reloading nginx.
- For Apache 2.4.47 or newer on Debian, install the edited file under
  `/etc/apache2/sites-available/`. Enable `ssl`, `headers`, `proxy` and
  `proxy_http` with `a2enmod`, and enable the site with `a2ensite`. Run
  `sudo apache2ctl configtest` before reloading Apache.

[WebUI bind settings](#network-and-offline-access) ·
[nginx WebSocket proxying](https://nginx.org/en/docs/http/websocket.html) ·
[Apache WebSocket upgrades](https://httpd.apache.org/docs/2.4/mod/mod_proxy.html#upgrade)

### Local network access

[Publish Open WebUI on your local network](local-network.md)

## Desktop and editor integrations

[Kilo Code for VS Code](integrations.md#kilo-code-for-vs-code)

### Open WebUI Tether

Tether is a desktop app that connects to a running Open WebUI deployment.
Install it on the computer where you want to use it. For example, if `loaf`
runs in Debian under WSL2, install Tether on Windows.

Tether has its own license. Organizational production use requires an
Enterprise License covering Tether and the applicable number of seats.

[Official Tether downloads](https://github.com/open-webui/tether#download) ·
[Tether license](https://github.com/open-webui/tether/blob/main/LICENSE)

#### Install the desktop app

Run `loaf integration tether` for a short installation guide and the download link.

Use a connected computer to download the installer for your operating system
and processor. For a disconnected desktop, transfer the installer and prepare
any required system packages before disconnecting.

- **Debian, Ubuntu or Linux Mint** — Run `dpkg --print-architecture` and
  download the matching `.deb`. From the download directory install it
  with APT. On `amd64`, use the following command.

  ```bash
  sudo apt install ./tether_amd64.deb
  ```

  On `arm64`, use `./tether_arm64.deb`. Launch **Open WebUI Tether**
  from your desktop application menu.
- **Windows** — Download the x64 or ARM64 setup executable, run it, and
  open **Open WebUI Tether** from the Start menu.
- **macOS** — Download the Apple Silicon or Intel disk image, open it, move
  **Open WebUI Tether** to Applications, and launch it.

[Official release assets](https://github.com/open-webui/tether/releases)

#### Connect to your deployment

1. Start the prepared deployment with `loaf run offline` or
   `loaf run online` and note the printed WebUI address.
2. Open the address in a browser on the Tether computer and confirm you can
   sign in. For a local deployment the default is `http://localhost:3000`.
   From another computer, forward the port using the
   [SSH example](#ssh-forwarding) and use the local end of
   that tunnel in Tether.
3. In Tether, enter that address under **Connect to Open WebUI** and sign
   in with your WebUI account. Choose **Not now** at the optional Open
   Terminal prompt for chat-only use.
4. Select one of the deployment's models and send a short test message.
   If you cannot connect, check the address and run `loaf status`
   on the serving host. If a Tether feature needs a newer WebUI build,
   see [image upgrades](cli-help.md#upgrade) and the publisher's release notes.

[Open WebUI connection walkthrough](https://docs.openwebui.com/ecosystem/tether/#get-started)

#### Optional desktop terminal

To use the desktop computer's own files and commands in WebUI, choose
**Install and connect** at the Open Terminal prompt. Keep Tether running
and select your computer under **Your devices** in the WebUI chat's
terminal menu. Prepare this optional component while connected. On
supported macOS and Windows systems, choose **Restrict file access** under
**Settings → Open Terminal → Sandbox**, select a folder, and choose
**Apply and restart**. Wait for **Sandbox active**. On Linux, use the Compose
deployment's per-account workspaces if you need an isolated terminal.

[Official Tether sandbox documentation](https://docs.openwebui.com/ecosystem/tether/#give-it-a-folder-to-work-in) ·
[Per-account server workspaces](terminal-server.md)

### Continue for VS Code

Generate YAML for the selected model list and WebUI address. Use `--models-file`
to choose another model INI.

```bash
loaf integration continue > continue.yaml
```

Loaf enables API keys by default. Non-admin accounts need the **API Keys**
feature permission. [API key settings](#api-keys)
Under **Settings → Account**, click **Show** next to **Secrets** and create a
key. Replace each `REPLACE_WITH_OPEN_WEBUI_API_KEY` value before merging the
YAML into your Continue configuration. Each model gets Continue's default
roles, `chat`, `edit`, `apply` and `summarize`, and Continue detects its
capabilities. The YAML's opening comment says what to check on the model card
before you widen them: `autocomplete` needs a fill-in-the-middle code model,
`embed` and `rerank` need embedding and reranker models, and the commented
`capabilities` line adds `tool_use` or `image_input` only for models that
support them. Keep the key out of
version control. The generated model IDs use Ollama aliases when configured.
Download those models before using Continue.

WebUI defaults to loopback port 3000. When connecting through an SSH forward,
set `apiBase` to the forwarded address with the `/api` suffix.

[Open WebUI API keys](https://docs.openwebui.com/features/authentication-access/api-keys/) ·
[Continue OpenAI provider](https://docs.continue.dev/customize/model-providers/top-level/openai) ·
[SSH forwarding example](#ssh-forwarding)

## Troubleshooting

### Browser connection

Use the URL printed by the serving command. Run `loaf status` and check the
WebUI container if the page fails to load. On another computer, verify the
[SSH forward](#ssh-forwarding) or [LAN settings](local-network.md).
If the page loads with an empty model list, check that the chosen model
is installed and that the saved Ollama connection uses
`http://ollama-offline:11434`. The saved URL can override the default.

[Inspect containers and logs](launcher.md#inspect-the-containers)

### Context limits

If `hello :)` gives a message such as `7008 tokens exceeds 4096`, the whole
request is larger than the active context. System instructions, tools, history
and attachments count too.

Set the model/chat's `num_ctx` to `16384` in WebUI, or clear a small override
when using a model with no larger preset. Check [context precedence](#webui-settings).
The Qwen3 examples need an explicit 16384 setting to override their 40960 preset.

Inspect the loaded model after making a request:

```bash
docker exec loaf-ollama-offline-1 ollama ps
```

The `CONTEXT` column shows the active context. A larger value uses more memory.

### Reasoning without a final answer

Thinking consumes output tokens too. A small maximum can stop a reasoning model
before its final answer. Start with 4096 output tokens and the recommended
sampling values in [WebUI settings](#webui-settings). A test at
zero temperature with only 1024 output tokens hit that limit; subsequent tests
with temperature 0.7 and a larger allowance completed.

### Conversation roles must alternate

Ollama renders chats using the selected model's template. Some older GGUF
templates, including the cached Ministral 3 3B Reasoning template, require an
assistant reply before the next user turn. A reply can end on a tool result
when Open WebUI stops it to answer a queued follow-up. The strict template
then rejects a new user message before inference. The same failure has been
reported with larger models.

Use the optional Ollama Tool History Compatibility filter for an affected
model. It adds an empty assistant turn to the request when a user follows
tool results from an unfinished turn. It preserves the tool calls and results
and applies the change only to the outgoing request.

Follow the [function setup steps](#add-a-function-from-a-local-python-file)
with the ID `ollama_tool_history`. Assign it to the affected Ollama model
and leave **Global** off. After reloading the chat, enable the filter in
the chat input's **+** menu before retrying. To start new chats with it
enabled for that model, turn on **Start enabled in new chats** in the
model's filter settings. This example uses the v0.13.4 request hook.

[Open WebUI message queue](https://docs.openwebui.com/features/chat-conversations/chat-features/message-queue/)
