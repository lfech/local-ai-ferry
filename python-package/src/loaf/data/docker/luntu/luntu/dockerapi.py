"""A small client of the Docker Engine API over its unix socket (API 1.45, the oldest supported Engine's), no docker CLI."""

import json
import struct
from typing import Any
from urllib.parse import quote

from aiohttp import ClientSession, ClientTimeout, UnixConnector

API = "http://docker/v1.45"
SOCKET = "/var/run/docker.sock"


class DockerError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(f"Docker answered {status}: {message}")
        self.status = status


def demux(data: bytes) -> tuple[str, str]:
    """The standard output and error text of a non-TTY log stream: frames of an 8-byte header and the payload."""
    out: list[bytes] = []
    err: list[bytes] = []
    position = 0
    while position + 8 <= len(data):
        stream, size = struct.unpack(">BxxxI", data[position:position + 8])
        payload = data[position + 8:position + 8 + size]
        (err if stream == 2 else out).append(payload)
        position += 8 + size
    return b"".join(out).decode("utf-8", "replace"), b"".join(err).decode("utf-8", "replace")


class Docker:
    def __init__(self, socket: str = SOCKET, timeout: float = 60):
        self.session = ClientSession(connector=UnixConnector(path=socket), timeout=ClientTimeout(total=timeout))

    async def close(self):
        await self.session.close()

    # `timeout` is the whole request's limit in seconds; None keeps the session's, 0 waits without a limit.
    async def request(self, method: str, path: str, *, body=None, params=None, raw=False, timeout=None):
        options: dict[str, Any] = {"timeout": ClientTimeout(total=timeout or None)} if timeout is not None else {}
        async with self.session.request(method, API + path, json=body, params=params, **options) as response:
            data = await response.read()
            if response.status >= 400:
                message = data.decode("utf-8", "replace")
                try:
                    message = json.loads(message).get("message", message)
                except ValueError:
                    pass
                raise DockerError(response.status, message.strip())
            if raw or not data:
                return data
            return json.loads(data)

    async def image_id(self, image: str) -> str:
        return (await self.request("GET", f"/images/{quote(image, safe='')}/json"))["Id"]

    async def create(self, name: str, body: dict) -> str:
        return (await self.request("POST", "/containers/create", body=body, params={"name": name}))["Id"]

    async def start(self, container: str):
        await self.request("POST", f"/containers/{container}/start")

    async def wait(self, container: str) -> int:
        return (await self.request("POST", f"/containers/{container}/wait", timeout=0))["StatusCode"]

    async def stop(self, container: str, seconds: int = 20):
        try:
            await self.request("POST", f"/containers/{container}/stop", params={"t": seconds}, timeout=seconds + 30)
        except DockerError as exc:
            if exc.status not in (304, 404):
                raise

    async def inspect(self, container: str) -> dict:
        return await self.request("GET", f"/containers/{container}/json")

    async def logs(self, container: str, tail: int | str = 400) -> tuple[str, str]:
        return demux(await self.request("GET", f"/containers/{container}/logs", raw=True,
                                        params={"stdout": 1, "stderr": 1, "tail": tail}))

    async def remove(self, container: str):
        try:
            await self.request("DELETE", f"/containers/{container}", params={"force": 1, "v": 1})
        except DockerError as exc:
            if exc.status != 404:
                raise

    # Containers that carry every one of the labels (`KEY` or `KEY=VALUE`).
    async def list(self, *labels: str) -> list[dict]:
        return await self.request("GET", "/containers/json", params={"all": 1, "filters": json.dumps({"label": list(labels)})})
