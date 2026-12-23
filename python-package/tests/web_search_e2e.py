"""End-to-end check: Open WebUI web search through loaf's SearXNG service.

Builds the SearXNG image, starts Open WebUI and SearXNG from the packaged
Compose file without Ollama, signs up the first admin, and asks Open WebUI's
authenticated web-search endpoint to query SearXNG. The test disables the web
loader and embeddings so it checks the WebUI -> SearXNG path only.

Run while connected, from the checkout:
    data/.venv/bin/python python-package/tests/web_search_e2e.py
"""

from contextlib import closing
import json
import os
from pathlib import Path
import socket
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python-package"))

from loaf import cli, config, websearch  # noqa: E402
from tests import DATA  # noqa: E402
from tests.docker_support import command, compose_command  # noqa: E402
from tests.webui_chat import WebUIChat  # noqa: E402


# Grab an unused loopback port so the WebUI binding cannot collide.
def free_port():
    with closing(socket.socket()) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


# Drive Open WebUI's web-search endpoint against loaf's SearXNG service.
def main():
    namespace = f"loaf-websearch-{uuid4().hex[:8]}"
    tag = config.namespace_name(namespace) or "latest"
    webui_image = f"loaf/open-webui:{tag}"
    search_image = f"{websearch.IMAGE}:{tag}"
    base_image = os.environ.get("LOAF_WEB_SEARCH_IMAGE", config.image_reference(config.WEB_SEARCH_IMAGE,
                                                                                config.WEB_SEARCH_IMAGE_HASH))
    settings = config.Settings(web_search_enabled=True, port=free_port())
    command(["docker", "tag", "loaf/open-webui:latest", webui_image])
    command(["docker", "build", "-t", search_image, "--build-arg", f"SEARXNG_IMAGE={base_image}",
             str(DATA / "docker/searxng")])

    with TemporaryDirectory(prefix="loaf-websearch-e2e-") as folder:
        project = Path(folder)
        override = project / "bypass-web-loader.yml"
        override.write_text(json.dumps({"services": {
            "open-webui": {"environment": {
                "BYPASS_WEB_SEARCH_WEB_LOADER": "true",
                "BYPASS_WEB_SEARCH_EMBEDDING_AND_RETRIEVAL": "true",
            }},
        }}))
        compose = cli.Compose(project, files=(DATA / "compose.yml", override),
                              namespace=namespace, settings=settings)
        start = cli.Step(("offline", "web-search"), (
            "up", "-d", "--no-deps", "--no-build", "--pull", "never", "--wait", "--wait-timeout", "180",
            "open-webui", "searxng",
        ))
        down = cli.Step(("offline", "web-search"), ("down", "-v", "--remove-orphans"))
        try:
            compose_command(compose, start, timeout=300)
            webui = WebUIChat(f"http://127.0.0.1:{settings.port}")
            webui.require_sign_in()
            webui.sign_up({"email": "websearch@example.invalid", "password": uuid4().hex})
            result = webui.request("/api/v1/retrieval/process/web/search", {"queries": ["wikipedia"]})
            links = [item.get("link") for item in result.get("items", []) if isinstance(item, dict)]
            if result.get("status") is not True or not links:
                raise SystemExit(f"Open WebUI web search returned no results: {result}")
            print(f"OK Open WebUI web search returned {len(links)} results")
            for link in links[:3]:
                print("  " + link)
        finally:
            try:
                compose_command(compose, down, timeout=120)
            finally:
                for image in (search_image, webui_image):
                    command(["docker", "image", "rm", image], timeout=60)


# Standalone entry point for the connected end-to-end check.
if __name__ == "__main__":
    main()
