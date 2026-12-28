"""A small client of the Docker Engine API, for the questions that Luntu's pages ask every few seconds.

Commands that change something go through the docker command line, so that the Activity page can show them.
"""

from __future__ import annotations

from collections import defaultdict
from contextlib import closing
import http.client
import json
import os
import socket
from threading import Lock
from time import monotonic
from urllib.parse import quote, urlencode

SOCKET = "/var/run/docker.sock"


# The socket that the docker command line uses too: in the command guard, the one of its proxy.
def socket_path(env=os.environ) -> str:
    host = env.get("DOCKER_HOST", "")
    return host.removeprefix("unix://") if host.startswith("unix://") else SOCKET


class EngineError(RuntimeError):
    """The Docker daemon cannot be reached or refused a question."""


class _Connection(http.client.HTTPConnection):
    def __init__(self, path: str, timeout: float):
        super().__init__("docker", timeout=timeout)
        self.path = path

    def connect(self) -> None:
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.path)


class Engine:
    """Answers are kept for a moment, so that several open pages cost one question."""

    def __init__(self, path: str | None = None):
        self.path = path or socket_path()
        self.answers: dict[str, tuple[float, object]] = {}
        # One lock for each question: a slow one, such as the sizes of the volumes, does not hold up the others.
        self.locks: defaultdict[str, Lock] = defaultdict(Lock)

    def get(self, path: str, *, keep: float = 0, timeout: float = 60, **query):
        target = path + ("?" + urlencode({key: value if isinstance(value, str) else json.dumps(value)
                                          for key, value in query.items()}) if query else "")
        if not keep:
            return self._ask(target, timeout)
        with self.locks[target]:
            known = self.answers.get(target)
            if known and monotonic() - known[0] < keep:
                return known[1]
            answer = self._ask(target, timeout)
            self.answers[target] = (monotonic(), answer)
            return answer

    def _ask(self, target: str, timeout: float):
        try:
            with closing(_Connection(self.path, timeout)) as connection:
                connection.request("GET", target)
                response = connection.getresponse()
                content = response.read()
        except (OSError, http.client.HTTPException) as exc:
            raise EngineError(f"Docker does not answer: {exc}") from exc
        try:
            answer = json.loads(content or b"null")
        except ValueError:
            raise EngineError("Docker gave an unreadable answer.") from None
        if response.status >= 400:
            message = answer.get("message") if isinstance(answer, dict) else None
            raise EngineError(str(message or f"Docker answered {response.status}."))
        return answer

    # Ask again after a command has changed something.
    def forget(self) -> None:
        self.answers = {}

    # --- The questions ---
    def containers(self) -> list[dict]:
        return self.get("/containers/json", keep=1, all="true")

    def image(self, name: str) -> dict | None:
        try:
            return self.get(f"/images/{quote(name, safe=':/@')}/json", keep=3)
        except EngineError as exc:
            if "no such image" in str(exc).lower():
                return None
            raise

    def dangling_images(self, project: str) -> list[dict]:
        return self.get("/images/json", keep=5, filters={"dangling": ["true"],
                                                         "label": [f"com.docker.compose.project={project}"]})

    def all_images(self) -> list[dict]:
        return self.get("/images/json", keep=5)

    # The layers of an image, oldest first, with the disk space of each. An image never changes under its identifier.
    def layers(self, identifier: str) -> dict[str, int]:
        found = self.get(f"/images/{quote(identifier, safe=':')}/json", keep=3600)
        digests = (found.get("RootFS") or {}).get("Layers") or []
        # The history lists the steps newest first; the steps that add no layer are empty.
        sizes = [step["Size"] for step in reversed(self.get(f"/images/{quote(identifier, safe=':')}/history", keep=3600))
                 if step.get("Size")]
        if len(sizes) != len(digests):
            # Docker does not tell which step made which layer: share the image's size among the layers.
            sizes = [found.get("Size", 0) // len(digests)] * len(digests) if digests else []
        return dict(zip(digests, sizes))

    def volumes(self) -> list[dict]:
        return self.get("/system/df", keep=20, type="volume")["Volumes"] or []

    def build_cache(self) -> list[dict]:
        return self.get("/system/df", keep=20, type="build-cache")["BuildCache"] or []

    # The digest that a registry serves for an image reference now.
    def digest(self, reference: str) -> str:
        return self.get(f"/distribution/{quote(reference, safe=':/')}/json", timeout=30)["Descriptor"]["digest"]
