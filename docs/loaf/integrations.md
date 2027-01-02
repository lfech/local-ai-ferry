# Host integrations

[Project overview](../../README.md)

[Integration commands](cli-help.md#integration) ·
[Open WebUI reverse proxy](open-webui.md#reverse-proxy-for-open-webui) ·
[Continue and Tether](open-webui.md#desktop-and-editor-integrations) ·
[Kilo Code](#kilo-code-for-vs-code)

## systemd

Generate the system-wide unit using the installed `loaf` under the account
that will run the service. That account needs Docker access. The unit uses
the selected project, Python environment, override directory and namespace.
Like the Debian package's unit, it requires `docker.service` and starts after
it. `ExecStart` runs `loaf run last --attach`, which repeats the most recent
`loaf run` with names (Luntu alone when none is recorded) and follows its logs in the foreground.
`--mode luntu|chat|all|offline|online` starts that run at boot instead. Start offline
serving with `loaf run offline` or `loaf run online`; generate the unit with
`--cpu` for a host without NVIDIA GPU access. For the Debian package's system deployment on such a host,
install the output of `/usr/bin/loaf --system integration systemd --cpu` as
`/etc/systemd/system/loaf.service`, which replaces the packaged unit. Stopping the unit runs `loaf stop` for the same
deployment and removes its service containers. Both units allow 90 seconds
for that, because the terminal server may take 45 seconds to stop its chat
containers.

```bash
loaf integration systemd > local-ai-ferry.service
systemd-analyze verify ./local-ai-ferry.service
sudo install -m 0644 local-ai-ferry.service /etc/systemd/system/local-ai-ferry.service
sudo systemctl daemon-reload
sudo systemctl enable --now local-ai-ferry.service
```

[Docker access](debian.md#docker-access) ·
[systemd service options](https://www.freedesktop.org/software/systemd/man/latest/systemd.service.html)

### Missing `pkttyagent`

When an unprivileged `systemctl` command starts or enables a system service,
systemd can try to launch the polkit terminal authentication agent. On a
minimal Debian host, `/usr/bin/pkttyagent` may be missing. Start the packaged
offline service with administrator privileges. This also works offline.
[systemd authorization helper](https://github.com/systemd/systemd/blob/v257/src/shared/polkit-agent.c)

```bash
sudo systemctl start loaf.service
```

If the service still fails to start, read its log for this boot.

```bash
sudo journalctl -u loaf.service -b -n 80 --no-pager
```

## Kilo Code for VS Code

Install **Kilo Code** from VS Code's Extensions view. If the extension lacks
**Global Config** in its settings, select **Install Pre-Release Version** in
the installation menu. If the editor is offline, download the matching VSIX
on a connected machine and use **Extensions: Install from VSIX...** in the
target VS Code window. [Kilo installation](https://kilo.ai/docs/code-with-ai/platforms/vscode) ·
[VS Code offline extension installation](https://code.visualstudio.com/docs/remote/faq#_what-are-the-connectivity-requirements-for-vs-code-server)

1. Start your Loaf deployment with the selected models available. Loaf
   enables API keys by default. If the account is a non-admin, grant it the
   **API Keys** feature permission.
   In that account, open **Settings → Account**, click **Show** next to
   **Secrets**, and create a secret key. If endpoint restrictions are enabled,
   allow `/api/models` and `/api/chat/completions`. [Loaf API key settings](open-webui.md#api-keys) ·
   [Open WebUI API endpoints](https://docs.openwebui.com/reference/api-endpoints/)
2. Generate the configuration from the Loaf project. Use `--system` for the
   Debian system deployment or `--models-file PATH` to select another model INI.

   ```bash
   loaf integration kilo > loaf-kilo.jsonc
   ```

3. In the Kilo Code settings header, open **Global Config** and merge the
   generated settings into `~/.config/kilo/kilo.jsonc`. On Windows the file
   is under `%USERPROFILE%\.config\kilo\`. Use the global file so Kilo can
   resolve the reference to `OPEN_WEBUI_API_KEY`. `options.baseURL` defaults
   to `http://localhost:3000/api` with the default Loaf settings. Set it to
   the URL reachable by the extension, including the `/api` suffix. For a
   remote host, use your HTTPS reverse proxy or an SSH forward. [Kilo configuration locations](https://kilo.ai/docs/getting-started/settings#config-file-locations) ·
   [Trusted Kilo configuration](https://kilo.ai/docs/code-with-ai/agents/custom-models#provider-level-options) ·
   [SSH forwarding](open-webui.md#ssh-forwarding)
4. Set `OPEN_WEBUI_API_KEY` in the environment that runs the extension, then
   launch VS Code. For a local VS Code instance from Bash, quit VS Code first,
   then run the commands below. On Windows or in a remote workspace, set the
   variable on the host that runs Kilo Code. Kilo's global config also accepts
   `{file:/absolute/path/to/key}` in `options.apiKey` to read the value from a
   private file on that host. [Kilo API key configuration](https://kilo.ai/docs/code-with-ai/agents/custom-models#provider-level-options)

   ```bash
   read -rsp 'Open WebUI API key: ' OPEN_WEBUI_API_KEY
   printf '\n'
   export OPEN_WEBUI_API_KEY
   code .
   ```

5. In Kilo's model picker, select a model under **Local AI Ferry** and try
   a short chat. The config uses the first selected model for chat and for
   small tasks such as titling. Agent tools need a model that supports tool
   calls. If a model rejects tools, set its `tool_call` field to `false`
   in the Kilo config to use it for chat. The generated context limit comes
   from `[ollama] context_length`. The output cap is one quarter of that
   context, up to 4,096 tokens. Adjust the limits if you serve the model with
   a different context window.
   [Kilo model settings](https://kilo.ai/docs/code-with-ai/agents/custom-models) ·
   [Kilo model routing](https://kilo.ai/docs/code-with-ai/agents/model-selection)

The generated config selects the **Code** agent. It allows a few read-only
shell commands and asks for every other shell command. Permissions for the
other tools, such as edits, new files, patches and paths outside the
workspace, follow Kilo's own defaults; add explicit rules when you need
approval there. When merging permissions into an existing config, keep the
catch-all rule before more specific rules so Kilo evaluates them in the
intended order.
[Kilo permission rules](https://kilo.ai/docs/customize/agent-permissions)

If a model is unavailable, check the exact `id` returned by Open WebUI's
authenticated `/api/models` endpoint. The generated entries use Ollama aliases
when configured. An HTTP `401` or `403` may indicate a missing key or an
account or endpoint permission issue. [Open WebUI API endpoints](https://docs.openwebui.com/reference/api-endpoints/)

For local-only model requests, turn off Kilo's inline suggestions in its
settings because autocomplete uses the Kilo Gateway. VS Code's **Telemetry:
Telemetry Level** setting controls Kilo's telemetry in the editor.
[Kilo autocomplete](https://kilo.ai/docs/code-with-ai/features/autocomplete) ·
[Kilo VS Code telemetry](https://kilo.ai/docs/code-with-ai/platforms/vscode#product-telemetry)
