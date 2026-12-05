"""Render host integration files without changing the deployment."""

from collections.abc import Iterable, Sequence
import json
from pathlib import Path


TETHER_INSTRUCTIONS = """Install Open WebUI Tether

Check the following license information - no warranty!
Running Tether in a company context requires you to posses a
    Open WebUI Enterprise License with Tether access
Personal use has an exception to that rule and is free.

1. On your desktop computer, download the installer for your OS and CPU.
   https://github.com/open-webui/tether/releases
2. On Debian, Ubuntu or Mint, run sudo apt install ./tether_amd64.deb
   (use ./tether_arm64.deb on ARM64). On Windows, run the setup .exe.
   On macOS, open the .dmg and move Open WebUI Tether to Applications.
3. Start your WebUI deployment with loaf run offline or loaf run online. Open Tether,
   enter the WebUI address under Connect to Open WebUI (the local default
   is http://localhost:3000), and sign in. Open Terminal setup is optional.
"""

REVERSE_PROXIES = {
    "nginx": ("""\
# Install under nginx's http context (for example, /etc/nginx/conf.d/loaf.conf).
# {replace}
map $http_upgrade $loaf_webui_connection {
    default upgrade;
    ''      close;
}
""", """
server {
    listen {port} ssl;
    server_name {name};
    ssl_certificate /path/to/fullchain.pem;
    ssl_certificate_key /path/to/privkey.pem;
    client_max_body_size 100m;

    location / {
        proxy_pass {backend};
        proxy_http_version 1.1;
        proxy_set_header Host $http_host;
        proxy_set_header X-Forwarded-Host $http_host;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection $loaf_webui_connection;
        proxy_buffering off;
        proxy_read_timeout 900s;
    }
}
"""),
    "apache2": ("""\
# Install as an Apache 2.4.47+ site with ssl, headers, proxy and proxy_http enabled.
# {replace}
""", """
<VirtualHost *:{port}>
    ServerName {name}
    SSLEngine on
    SSLCertificateFile /path/to/fullchain.pem
    SSLCertificateKeyFile /path/to/privkey.pem

    ProxyRequests Off
    ProxyPreserveHost On
    RequestHeader unset X-Forwarded-For
    RequestHeader unset X-Forwarded-Host
    RequestHeader set X-Forwarded-Proto "https"
    ProxyPass "/" "{backend}/" upgrade=websocket timeout=900
    ProxyPassReverse "/" "{backend}/"
</VirtualHost>
"""),
}
WEBUI_PLACEHOLDER = "webui.example.invalid"


def reverse_proxy_config(server: str, webui_backend: str, *, webui_name: str | None = None, webui_port: int = 443,
                         login_backend: str | None = None, login_name: str | None = None,
                         login_port: int = 443) -> str:
    """One TLS site for Open WebUI, and one for the login service when it runs behind the proxy.

    webui_name is the host name of [login] webui_url; without it, the site keeps a placeholder to replace.
    """
    header, site = REVERSE_PROXIES[server]
    sites = [(webui_name or WEBUI_PLACEHOLDER, webui_backend, webui_port)]
    if login_backend is not None:
        sites.append((login_name, login_backend, login_port))

    replace = ("Replace webui.example.invalid with the public hostname and the TLS paths with your PEM files."
               if webui_name is None else "Replace the TLS paths with the PEM files of each hostname.")

    blocks = [site.replace("{name}", name).replace("{backend}", backend).replace("{port}", str(port))
              for name, backend, port in sites]

    return header.replace("{replace}", replace) + "".join(blocks)


# Render a systemd unit that keeps the offline deployment running attached.
def systemd_unit(project: Path, launcher: Sequence[str], uid: int, *, cpu: bool = False) -> str:
    directory = str(project).replace("%", "%%")

    if "\n" in directory or "\r" in directory:
        raise ValueError("systemd cannot use a working directory containing a line break.")

    # WorkingDirectory reads a raw value. End with a path component if the
    # directory name would otherwise be trimmed or parsed as a continuation.
    if directory.endswith("\\") or directory.rstrip() != directory:
        directory += "/."

    # The colon disables systemd's dollar expansion in the argument list.
    args = (":" + launcher[0], *launcher[1:])
    command = " ".join(json.dumps(arg.replace("%", "%%"), ensure_ascii=False) for arg in args)
    serve = "run offline --cpu" if cpu else "run offline"

    return f"""\
[Unit]
Description=Local AI Ferry offline deployment
Requires=docker.service
After=docker.service network-online.target
Wants=network-online.target

[Service]
Type=exec
User={uid}
WorkingDirectory={directory}
ExecStart={command} {serve} --attach
ExecStop={command} stop
StandardOutput=null
StandardError=journal
Restart=on-failure
RestartSec=5
# The terminal server may take 45 seconds to stop its chat containers.
TimeoutStopSec=90
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
"""


# Normalize each alias and source into a model id and a display name.
def editor_models(models: Iterable[tuple[str, str]]) -> Iterable[tuple[str, str]]:
    for alias, source in models:
        model_id = alias or (source if ":" in source else source + ":latest")

        yield model_id, (alias or source).removesuffix(":latest")


def continue_config(webui_url: str, models: Iterable[tuple[str, str]]) -> str:
    """Render Continue YAML from pairs of Ollama aliases and model references."""
    lines = [
        "# VS Code Continue integration config.",
        "# Generate an Open WebUI API key and replace each apiKey placeholder.",
        "#",
        "# Each model starts with Continue's default roles and its detected capabilities. Before you widen them,",
        "# check the model card:",
        "# - autocomplete needs a code model trained for fill-in-the-middle, such as a Coder model.",
        "# - embed needs an embedding model and rerank a reranker; chat models fill neither role.",
        "# - capabilities replaces Continue's detection: add tool_use only for models with tool calls",
        "#   (Agent mode needs it) and image_input only for models with a vision projector.",
        "name: Local Inference",
        "version: 1.0.0",
        "schema: v1",
        "",
        "models:",
    ]

    api_base = json.dumps(webui_url + "/api")
    for model_id, name in editor_models(models):
        lines.extend([
            f"  - name: {json.dumps(name)}",
            "    provider: openai",
            f"    model: {json.dumps(model_id)}",
            f"    apiBase: {api_base}",
            "    apiKey: REPLACE_WITH_OPEN_WEBUI_API_KEY",
            "    env:",
            "      useLegacyCompletionsEndpoint: false",
            "    roles: [chat, edit, apply, summarize]",
            "    # capabilities: [tool_use, image_input]",
        ])

    lines.extend(["", "context:"])
    for provider in (
        "code", "codebase", "repo-map", "folder", "tree", "file", "currentFile",
        "os", "terminal", "open", "diff", "debugger", "problems", "docs",
        "http"
    ):
        lines.append(f"  - provider: {provider}")

    return "\n".join(lines) + "\n"


def kilo_config(webui_url: str, models: Iterable[tuple[str, str]], context_length: int) -> str:
    """Render Kilo Code JSONC with a provider for Open WebUI chat completions."""
    limit = {"context": context_length, "output": max(1, min(4096, context_length // 4))}
    entries = {model_id: {"name": name, "limit": limit} for model_id, name in editor_models(models)}
    default_model = "loaf/" + next(iter(entries))

    settings = {
        "$schema": "https://app.kilo.ai/config.json",
        "enabled_providers": ["loaf"],
        "model": default_model,
        "small_model": default_model,
        "default_agent": "code",
        "autoupdate": False,
        "permission": {
            "bash": {
                "*": "ask",
                "pwd": "allow",
                "git --no-optional-locks -c core.fsmonitor=false status": "allow",
                "git --no-optional-locks -c core.fsmonitor=false status --short": "allow",
                "git --no-pager diff --no-ext-diff --no-textconv --stat": "allow",
                "git --no-pager diff --no-ext-diff --no-textconv --check": "allow",
            },
        },
        "provider": {
            "loaf": {
                "name": "Local AI Ferry",
                "npm": "@ai-sdk/openai-compatible",
                "options": {"baseURL": webui_url + "/api", "apiKey": "{env:OPEN_WEBUI_API_KEY}"},
                "models": entries,
            },
        },
        "indexing":{
            "enabled": True,
        },
        "reasoning_display": "headline",
        "experimental": {
            "batch_tool": True,
            "continue_loop_on_deny": True,
            "openTelemetry": False
        }
    }

    return (
        "// Create an Open WebUI API key under Settings > Account.\n"
        "// Set OPEN_WEBUI_API_KEY in VS Code's environment.\n"
        "// Merge this file into Kilo Code's Global Config and select a Local AI Ferry model.\n"
        "// The config restricts shell commands; other tool permissions follow Kilo's defaults.\n"
        "// Run loaf docs integrations for setup details.\n"
        + json.dumps(settings, indent=2) + "\n"
    )
