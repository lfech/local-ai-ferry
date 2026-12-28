"""Live check for the SearXNG web search image.

Builds loaf/searxng from the pinned base, starts it with its baked settings and
the tmpfs cache used by Compose, waits for /healthz and requests a JSON search.
Run it while connected: python-package/tests/web_search_live.py
"""

import json
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.error
import urllib.request

DATA = Path(__file__).resolve().parents[1] / "src/loaf/data"
CONTEXT = DATA / "docker/searxng"
IMAGE = "loaf/searxng:live-test"
BASE = os.environ.get("LOAF_WEB_SEARCH_IMAGE", "searxng/searxng:2026.12.26-34c191342@sha256:65fbc80818551d6709ec3e231a4c33fa10fa51102be750fae1cffa0f5d29103b")


# Small wrapper that shells out to the Docker CLI for the live check.
def docker(*arguments, check=True, capture=True):
    return subprocess.run(["docker", *arguments], check=check, text=True,
                          capture_output=capture)


# Poll /healthz until the container is ready or the deadline expires.
def wait_for_health(base_url, seconds=90):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(base_url + "/healthz", timeout=3) as response:
                if response.status == 200:
                    return
        except (urllib.error.URLError, OSError):
            pass
        time.sleep(1)
    raise SystemExit(f"SearXNG did not become healthy within {seconds}s")


# Build, start and query the SearXNG image, then clean up in all cases.
def main():
    docker("build", "-t", IMAGE, "--build-arg", f"SEARXNG_IMAGE={BASE}", str(CONTEXT))
    container = docker(
        "run", "-d", "--rm", "-p", "127.0.0.1::8080",
        "--tmpfs", "/var/cache/searxng",
        IMAGE,
    ).stdout.strip()
    try:
        mapping = docker("port", container, "8080/tcp").stdout.strip()
        port = int(mapping.rsplit(":", 1)[1])
        base_url = f"http://127.0.0.1:{port}"
        wait_for_health(base_url)
        with urllib.request.urlopen(base_url + "/search?format=json&q=wikipedia", timeout=30) as response:
            results = json.load(response)
        if not isinstance(results.get("results"), list):
            raise SystemExit("SearXNG returned no results list")
        print(f"OK healthz and JSON search; {len(results['results'])} results")
        for result in results["results"][:3]:
            print("  " + str(result.get("url", "")))
        if not results["results"]:
            raise SystemExit("SearXNG returned an empty result list")
    finally:
        docker("rm", "-f", container, check=False)
        docker("image", "rm", IMAGE, check=False)


# Standalone entry point for the connected live check.
if __name__ == "__main__":
    main()
