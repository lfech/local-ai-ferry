# Open WebUI

[Project overview](../README.md) · [Configure a deployment](configuration.md)

[Sign in and choose a model](#webui-settings) · [Image and features](#image-and-features) ·
[Tools and workspaces](#tools-and-workspaces) · [Install functions](#open-webui-example-functions) ·
[Remote access](#remote-access) · [Desktop and editor integrations](#desktop-and-editor-integrations) ·
[Troubleshooting](#troubleshooting)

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
[Docker loopback publishing](#remove-local-network-publishing)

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
need to reproduce the deployment.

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

Open WebUI seeds its database with the subagent, code and media defaults when
their settings are missing. If a deployment already has those settings, use
the Open WebUI admin panel to change them. The video job timeout and poll
interval are read each time Open WebUI starts. Restart WebUI after changing
the foreground concurrency limit in the admin panel.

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
Review the entire source before installing one.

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
key for that hostname. Keep WebUI sign-in enabled when serving other users.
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

Create the first admin account locally and keep Open WebUI sign-in enabled.
The examples use HTTP and are intended for a trusted local network.

Edit the `config/config.ini` for your deployment. To apply changes, rerun the
serving command you normally use, `loaf run offline` or `loaf run online`, with your
usual flags such as `--cpu`.

[Verification coverage and results](specification/testing.md#verification-coverage) ·
[Configuration](configuration.md#applying-changes)

#### Native Debian

Find your Debian host's IPv4 address on its wired or Wi-Fi interface.

```bash
ip -4 -brief address show scope global
```

Under `[webui]`, use the host's LAN address and a free port. Replace the
example address with your own. A specific address limits the binding to
that address. Use `0.0.0.0` to bind to all IPv4 addresses on the host.

```ini
[webui]
bind_address = 192.168.1.20
port = 3000
auth = true
```

Apply the settings and open `http://192.168.1.20:3000` from another LAN device.
If you manage access with a host firewall, permit the published TCP port
from your LAN using rules that apply to Docker traffic.

[Docker port publishing](https://docs.docker.com/engine/network/port-publishing/) ·
[Docker firewall rules](https://docs.docker.com/engine/network/packet-filtering-firewalls/)

#### Debian in Windows WSL 2

In Windows PowerShell, confirm the distribution name and find the Windows
IPv4 address and prefix length for the active Wi-Fi or Ethernet adapter.
The examples use the distribution name `Debian`, the Windows LAN address
`192.168.1.50`, and port `3000`.

```powershell
wsl.exe --list --verbose
Get-NetIPAddress -AddressFamily IPv4 -AddressState Preferred |
    Select-Object InterfaceAlias, IPAddress, PrefixLength
```

For either networking mode, set WebUI to listen on the WSL network interface.
Use the same port in Debian and in the PowerShell commands.

```ini
[webui]
bind_address = 0.0.0.0
port = 3000
auth = true
```

##### NAT with portproxy

Apply the WebUI settings in Debian. In an elevated PowerShell session under
the Windows account that owns the Debian distribution, set your Windows LAN
address and find the IPv4 address of the WSL NAT interface, normally `eth0`.

```powershell
$Distro = 'Debian'
$WindowsIP = '192.168.1.50'
$WebUIPort = 3000
$Interface = wsl.exe --distribution $Distro --exec ip -4 -o address show dev eth0 scope global
$Match = [regex]::Match(($Interface -join ' '), '\binet\s+([0-9.]+)/')
if (-not $Match.Success) {
    throw "No IPv4 address found on eth0 in $Distro."
}
$WslIP = $Match.Groups[1].Value
```

In the same elevated session, forward the Windows TCP port to Debian.
The firewall rule applies to the Private profile and local subnets. Use
`Get-NetConnectionProfile` to check the profile of your trusted LAN.

```powershell
netsh.exe interface portproxy add v4tov4 `
    "listenaddress=$WindowsIP" "listenport=$WebUIPort" `
    "connectaddress=$WslIP" "connectport=$WebUIPort"
if ($LASTEXITCODE -ne 0) {
    throw 'Could not create the port proxy.'
}
New-NetFirewallRule -Name 'LocalAIFerry-WebUI-NAT' `
    -DisplayName 'Local AI Ferry WebUI (WSL NAT)' `
    -Direction Inbound -Action Allow -Protocol TCP `
    -LocalAddress $WindowsIP -LocalPort $WebUIPort `
    -RemoteAddress LocalSubnet -Profile Private
```

Open `http://192.168.1.50:3000` from another LAN device. The WSL IPv4
address can change after WSL restarts. Rerun the address lookup above and
update the proxy from the same elevated PowerShell session.

```powershell
netsh.exe interface portproxy set v4tov4 `
    "listenaddress=$WindowsIP" "listenport=$WebUIPort" `
    "connectaddress=$WslIP" "connectport=$WebUIPort"
```

[WSL NAT networking](https://learn.microsoft.com/en-us/windows/wsl/networking#default-networking-mode-nat) ·
[Windows Firewall rule reference](https://learn.microsoft.com/en-us/powershell/module/netsecurity/new-netfirewallrule) ·
[Windows portproxy reference](https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/netsh-interface#portproxy)

##### Mirrored networking

Mirrored networking is available on Windows 11 22H2 or later. Use WSL
2.0.9 or later for the Hyper-V firewall setup below. If you previously
configured the NAT proxy, remove it before switching modes.

Open your Windows user's `.wslconfig` in PowerShell. Set `networkingMode=mirrored`
under `[wsl2]`, creating the section if needed.
This setting applies to all WSL 2 distributions.

```powershell
notepad.exe (Join-Path $env:USERPROFILE '.wslconfig')
```

```ini
[wsl2]
networkingMode=mirrored
```

Save the file, finish active WSL work, then restart WSL. The shutdown stops
all running WSL distributions. Reopen Debian and apply the WebUI settings.

```powershell
wsl.exe --shutdown
wsl.exe --distribution Debian
```

In elevated PowerShell, allow the WebUI TCP port from your LAN's subnet
through the Hyper-V firewall. Replace `192.168.1.0/24` with your LAN's
actual subnet. Open `http://192.168.1.50:3000` from another LAN device.

```powershell
$WebUIPort = 3000
$LanSubnet = '192.168.1.0/24'
New-NetFirewallHyperVRule -Name 'LocalAIFerry-WebUI-Mirrored' `
    -DisplayName 'Local AI Ferry WebUI (WSL mirrored)' `
    -VMCreatorId '{40E0AC32-46A5-438A-A0B2-2B479E8F2E90}' `
    -Direction Inbound -Action Allow -Protocol TCP `
    -LocalPorts $WebUIPort -RemoteAddresses $LanSubnet
```

[Remove the WSL NAT proxy](#remove-the-wsl-nat-proxy) ·
[WSL mirrored networking](https://learn.microsoft.com/en-us/windows/wsl/networking#mirrored-mode-networking) ·
[WSL configuration settings](https://learn.microsoft.com/en-us/windows/wsl/wsl-config#wslconfig) ·
[Hyper-V firewall for WSL](https://learn.microsoft.com/en-us/windows/security/operating-system-security/network-security/windows-firewall/hyper-v-firewall) ·
[Hyper-V firewall rule reference](https://learn.microsoft.com/en-us/powershell/module/netsecurity/new-netfirewallhypervrule)

#### Remove local network publishing

Under `[webui]` in your deployment's `config/config.ini`, set
`bind_address = 127.0.0.1`. On native Debian, remove any firewall
exception you added for WebUI. For WSL, also follow the matching steps below.
Rerun your serving command after the changes. Open `http://localhost:3000`
locally, using your configured port.

On Docker Engine releases before 28.0.0, devices on the same network segment
may still reach a port published to loopback.

[Docker port publishing](https://docs.docker.com/engine/network/port-publishing/)

##### Remove the WSL NAT proxy

In elevated PowerShell, use the Windows listen address and port you originally
registered. Run `netsh.exe interface portproxy show v4tov4` to look them up.

```powershell
$WindowsIP = '192.168.1.50'
$WebUIPort = 3000
netsh.exe interface portproxy delete v4tov4 `
    "listenaddress=$WindowsIP" "listenport=$WebUIPort"
Remove-NetFirewallRule -Name 'LocalAIFerry-WebUI-NAT'
```

##### Remove mirrored access and return to NAT

Remove the Hyper-V rule in elevated PowerShell.

```powershell
Remove-NetFirewallHyperVRule -Name 'LocalAIFerry-WebUI-Mirrored'
```

To return WSL to NAT, run the following in PowerShell as the Windows
account that owns Debian. It changes the `networkingMode=mirrored` line
added during setup. Finish active WSL work before running it.

```powershell
$WslConfig = Join-Path $env:USERPROFILE '.wslconfig'
$Settings = [IO.File]::ReadAllText($WslConfig)
$NatSettings = $Settings -replace '(?m)^networkingMode=mirrored(?=\r?$)', 'networkingMode=nat'
if ($NatSettings -ceq $Settings) {
    throw 'Set networkingMode=nat under [wsl2] in .wslconfig before restarting WSL.'
}
[IO.File]::WriteAllText($WslConfig, $NatSettings)
wsl.exe --shutdown
wsl.exe --distribution Debian
```

[Remove a Hyper-V firewall rule](https://learn.microsoft.com/en-us/powershell/module/netsecurity/remove-netfirewallhypervrule)

## Desktop and editor integrations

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

1. Start the prepared deployment with `./loaf run offline` or
   `./loaf run online` and note the printed WebUI address.
2. Open the address in a browser on the Tether computer and confirm you can
   sign in. For a local deployment the default is `http://localhost:3000`.
   From another computer, forward the port using the
   [SSH example](#ssh-forwarding) and use the local end of
   that tunnel in Tether.
3. In Tether, enter that address under **Connect to Open WebUI** and sign
   in with your WebUI account. Choose **Not now** at the optional Open
   Terminal prompt for chat-only use.
4. Select one of the deployment's models and send a short test message.
   If you cannot connect, check the address and run `./loaf status`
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
./loaf integration continue > continue.yaml
```

Enable **API Keys** under **Settings → Authentication** in the Open WebUI
admin area. For a non-admin account, grant the **API Keys** feature permission.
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
[SSH forward](#ssh-forwarding) or [LAN settings](#local-network-access).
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
