"""The Docker socket proxies: one for each service that needs Docker (RUI-10, Issue 32).

A service of the Luntu image without a network holds the host's Docker socket and listens on a unix socket in a volume
that only its one client mounts: Luntu's job runner, the command guard or the terminal server. It reads the head of
every request (method, target, headers and a body of at most 1 MiB), asks the client's policy whether it may make it,
and forwards the bytes as they came; the answer goes back untouched. A refused request gets 403 and a JSON message, is
logged, and ends the connection. Anything it cannot parse fails closed: bare line ends, oversized bodies, chunked ones
outside the policy's uploads, unknown container keys, an unreachable Docker. A request that switches protocols (attach,
exec, BuildKit) gets a connection of its own, and its raw bytes flow only after Docker has switched.

The runner's policy allows exactly the calls of luntu/dockerapi.py and, on container create, only bodies of its worker
template (luntu/template.py): non-root, read-only root, no capabilities, `no-new-privileges`, no host namespace, the
GPU as the only device, volumes of this deployment and at most one read-only bind of a `sources_dir` subfolder.
The policies of the guard and the terminal server are in proxypolicies.py.
Run: `python3 -m loaf.dockerproxy --client runner`; `--ping` checks the proxy from inside its container.
"""

from __future__ import annotations

import argparse
import asyncio
from dataclasses import dataclass, field
import http.client
import json
import logging
import os
import re
import socket
import stat
import sys
from typing import Any, Callable
from urllib.parse import parse_qsl, unquote

UPSTREAM = "/var/run/docker.sock"
LISTEN = "/run/docker-proxy/docker.sock"
MAX_HEAD = 64 * 1024
MAX_BODY = 1 << 20
# The labels that luntu/template.py puts on every worker.
LABEL_WORKER = "loaf.research.worker"
LABEL_NAMESPACE = "loaf.luntu.namespace"
LABEL_PREFIXES = ("loaf.luntu.", "loaf.research.")
LOG = logging.getLogger("loaf.dockerproxy")

TOKEN = re.compile(rb"[!#$%&'*+.^_`|~0-9A-Za-z-]+")
VERSION = re.compile(r"/v1\.[0-9]{1,3}(?=/)")
ID = r"[0-9a-f]{64}"
IMAGE_ID = re.compile(r"sha256:[0-9a-f]{64}")
USER = re.compile(r"[1-9][0-9]{0,9}:[1-9][0-9]{0,9}")
# The fixed limits of luntu/template.py: processes, shared memory and the largest scratch space in memory.
MAX_PIDS = 4096
MAX_SHM = 2 << 30
MAX_TMPFS = 8 << 30
TMPFS_SIZE = re.compile(r"size=([0-9]{1,12})([kmg]?)")

# The keys of a worker's create body (luntu/template.py container_body); every other key is refused, also in another
# case, which Docker's JSON decoder would accept.
TOP_KEYS = {"Image", "User", "Entrypoint", "Cmd", "WorkingDir", "Env", "Labels", "HostConfig", "NetworkDisabled"}
HOST_KEYS = {"ReadonlyRootfs", "CapDrop", "SecurityOpt", "NetworkMode", "Tmpfs", "ShmSize", "PidsLimit", "Mounts",
             "AutoRemove", "Memory", "NanoCpus", "DeviceRequests"}
MOUNT_KEYS = {"Type", "Source", "Target", "ReadOnly", "VolumeOptions", "BindOptions"}
DEVICE_KEYS = {"Driver", "Capabilities", "Count", "DeviceIDs"}
# Why a known dangerous key is refused, for the message.
NAMED = {"Privileged": "a privileged container", "PidMode": "a host namespace", "IpcMode": "a host namespace",
         "UTSMode": "a host namespace", "UsernsMode": "a host namespace", "CgroupnsMode": "a host namespace",
         "CapAdd": "an added capability", "Devices": "a device other than the GPU", "Binds": "a bind mount",
         "VolumesFrom": "another container's volumes", "Sysctls": "kernel settings", "Runtime": "another runtime",
         "Volumes": "an anonymous volume", "NetworkingConfig": "another network"}


class Refused(Exception):
    """A request that the proxy does not forward: the HTTP status and the reason for the client and the log."""

    def __init__(self, reason: str, status: int = 403):
        super().__init__(reason)
        self.reason, self.status = reason, status


@dataclass(frozen=True)
class Route:
    method: str
    pattern: str
    query: tuple[str, ...] = ()
    # None, "owned" (a container of this deployment's workers), "create" (the worker template), "image" (an allowed
    # image) or "listed" (a list filtered to this deployment's workers).
    check: str | None = None
    # Whether the request may switch the connection to a raw stream (attach); the runner never does.
    upgrade: bool = False


# The calls of luntu/dockerapi.py and nothing else.
RUNNER_ROUTES = (
    Route("GET", "/_ping"), Route("HEAD", "/_ping"), Route("GET", "/version"),
    Route("GET", "/images/([^/]+)/json", check="image"),
    Route("GET", "/containers/json", ("all", "filters"), check="listed"),
    Route("POST", "/containers/create", ("name",), check="create"),
    Route("POST", f"/containers/({ID})/start", check="owned"),
    Route("POST", f"/containers/({ID})/wait", check="owned"),
    Route("POST", f"/containers/({ID})/stop", ("t",), check="owned"),
    Route("GET", f"/containers/({ID})/json", check="owned"),
    Route("GET", f"/containers/({ID})/logs", ("stdout", "stderr", "tail"), check="owned"),
    Route("DELETE", f"/containers/({ID})", ("force", "v"), check="owned"),
)


@dataclass(frozen=True)
class Policy:
    """What one client may do. The host's loaf sets the values in the proxy's environment, never the client."""
    namespace: str
    images: frozenset[str]
    volumes: frozenset[str]
    networks: frozenset[str]
    # The host path of the dataset sources, whose direct subfolders a worker may bind read-only; empty for none. The
    # proxy sees the folder read-only at the same path, to refuse a subfolder that is a link.
    sources: str = ""
    routes: tuple[Route, ...] = RUNNER_ROUTES
    # Where a worker may write: (volume, subpath pattern), "" for the whole volume. Read-only mounts may use any folder.
    writes: tuple[tuple[str, str], ...] = ()
    # The worker's memory in bytes and CPUs, as luntu/template.py sets them; 0 for no limit, which then is not required.
    memory: int = 0
    cpus: float = 0.0
    # The models volume, and the only scripts that may write all of it: a rename and a promotion move folders at its top.
    # Each maps the exact script text to its one variable.
    models: str = ""
    scripts: dict[str, str] = field(default_factory=dict)

    def decide(self, method: str, target: str, body: bytes, inspect, *, upgrade: bool = False) -> None:
        decide(self, method, target, body, inspect, upgrade=upgrade)

    # Whether a request may send a chunked body, which goes through unread; the runner's never do.
    def uploads(self, method: str, target: str) -> bool:
        return False

    def describe(self) -> str:
        return (f"images {sorted(self.images)}, volumes {sorted(self.volumes)}, networks {sorted(self.networks)}, "
                f"sources {self.sources or '-'}")

    @classmethod
    def runner(cls, env=os.environ) -> "Policy":
        """The runner's policy from the same variables as luntu/template.py Config.from_env."""
        namespace = env.get("LOAF_NAMESPACE", "loaf")
        images = {env.get("LOAF_LUNTU_WORKER_IMAGE", f"loaf/swift:{namespace}"), env.get("LOAF_LUNTU_PREPARE_IMAGE", "")}
        volumes = {env.get("LOAF_LUNTU_MODELS_VOLUME", f"{namespace}-models-research"),
                   env.get("LOAF_LUNTU_TRAINING_VOLUME", f"{namespace}-models-training"),
                   env.get("LOAF_LUNTU_DATASETS_VOLUME", f"{namespace}-research-datasets")}
        networks = {"none", env.get("LOAF_LUNTU_LLM_NETWORK", f"{namespace}_research-llm"),
                    env.get("LOAF_RESEARCH_ONLINE_NETWORK", "")}
        sources = env.get("LOAF_LUNTU_SOURCES_HOST", "").rstrip("/")
        if sources and (not sources.startswith("/") or os.path.normpath(sources) != sources):
            raise ValueError(f"LOAF_LUNTU_SOURCES_HOST must be a plain absolute path, not {sources!r}")
        models, training, datasets = (env.get("LOAF_LUNTU_MODELS_VOLUME", f"{namespace}-models-research"),
                                      env.get("LOAF_LUNTU_TRAINING_VOLUME", f"{namespace}-models-training"),
                                      env.get("LOAF_LUNTU_DATASETS_VOLUME", f"{namespace}-research-datasets"))
        # Exactly the writable mounts of luntu/template.py and runner.py: hub/ of the models and promotion staging; hub/
        # and one dataset of an account; a folder below ui/, exports/ and one pending export. The whole models volume
        # goes only to the two scripts of `scripts`.
        writes = ((models, "hub"), (models, r"\.promote-[^/]+"), (datasets, "hub"),
                  (datasets, "accounts/[^/]+/[^/]+"), (training, "ui/.+"), (training, "exports"),
                  (training, r"exports/\.pending-[^/]+"))
        memory = int(env.get("LOAF_LUNTU_WORKER_MEMORY") or default_memory())
        cpus = float(env.get("LOAF_LUNTU_WORKER_CPUS") or max(1, (os.cpu_count() or 2) - 1))
        return cls(namespace, frozenset(images - {""}), frozenset(volumes - {""}), frozenset(networks - {""}), sources,
                   writes=writes, memory=memory, cpus=cpus, models=models, scripts=model_scripts(env))


def default_memory() -> int:
    """Four fifths of the host's memory, as luntu/template.py default_memory."""
    try:
        with open("/proc/meminfo", encoding="ascii") as meminfo:
            for line in meminfo:
                if line.startswith("MemTotal:"):
                    return int(line.split()[1]) * 1024 * 8 // 10
    except (OSError, ValueError):
        pass
    return 0


# The scripts of the Luntu image that rename and promote models, as the image has them; none is allowed without the files.
def model_scripts(env) -> dict[str, str]:
    folder = env.get("LOAF_LUNTU_WORKERS_DIR") or "/opt/luntu/luntu/workers"
    found = {}
    for name, variable in (("models", "LOAF_LUNTU_MODELS"), ("promote", "LOAF_LUNTU_PROMOTE")):
        try:
            with open(f"{folder}/{name}.py", encoding="utf-8") as script:
                found[script.read()] = variable
        except FileNotFoundError:
            LOG.warning("%s/%s.py is missing: its job is refused", folder, name)
    return found


# The policy of a client, by its name on the command line.
def client_policy(client: str):
    if client == "runner":
        return Policy.runner()
    from . import proxypolicies

    return proxypolicies.GuardPolicy.from_env() if client == "guard" else proxypolicies.TerminalPolicy.from_env()


CLIENTS = ("guard", "runner", "terminal")


# --- The decision ---
def decide(policy: Policy, method: str, target: str, body: bytes = b"", inspect: Callable[[str], dict | None] | None = None,
           *, upgrade: bool = False) -> Route:
    """The route that allows this request, or Refused. `inspect(path)` answers a GET of the real Docker API: the JSON,
    or None for 404; it looks up the labels of a container and the tags of an image ID."""
    path, query = split_target(target)
    for route in policy.routes:
        match = re.fullmatch(route.pattern, path)
        if route.method == method and match:
            break
    else:
        raise Refused(f"{method} {path} is not among the calls that this client may make")
    if set(query) - set(route.query):
        raise Refused(f"{method} {path} does not take {', '.join(sorted(set(query) - set(route.query)))}")
    if upgrade and not route.upgrade:
        raise Refused(f"{method} {path} cannot switch protocols")
    if body and route.check != "create":
        raise Refused(f"{method} {path} takes no body")
    if route.check == "owned":
        owned(policy, match.group(1), inspect)
    elif route.check == "image":
        if unquote(match.group(1)) not in policy.images:
            raise Refused(f"the image {unquote(match.group(1))} is not a worker image")
    elif route.check == "listed":
        try:
            filters = json.loads(query.get("filters", ""))
        except ValueError:
            filters = None
        labels = filters.get("label") if isinstance(filters, dict) and set(filters) == {"label"} else None
        if not isinstance(labels, list) or f"{LABEL_NAMESPACE}={policy.namespace}" not in labels:
            raise Refused(f"a list names only the workers of {policy.namespace}: filter by {LABEL_NAMESPACE}")
    elif route.check == "create":
        name = query.get("name", "")
        if not re.fullmatch(re.escape(policy.namespace) + r"-luntu-[A-Za-z0-9][A-Za-z0-9_.-]*", name):
            raise Refused(f"a worker's name starts with {policy.namespace}-luntu-, not {name!r}")
        check_create(policy, load_json(body), inspect)
    return route


def split_target(target: str, *, repeated: bool = False) -> tuple[str, dict]:
    """The path without the API version, and the query; a path in any other than its plain form is refused. With repeated,
    a query parameter may appear again, and each maps to the list of its values."""
    if not target.startswith("/") or "#" in target:
        raise Refused(f"the target {target[:80]!r} is not a plain path")
    path, _, raw = target.partition("?")
    path = VERSION.sub("", path, count=1) if VERSION.match(path) else path
    if any(segment in ("", ".", "..") for segment in path[1:].split("/")) or "\\" in path:
        raise Refused(f"the path {path[:80]!r} is not in its plain form")
    try:
        pairs = parse_qsl(raw, keep_blank_values=True, strict_parsing=True) if raw else []
    except ValueError:
        raise Refused("the query cannot be parsed") from None
    if repeated:
        return path, {key: [value for name, value in pairs if name == key] for key, _ in pairs}
    query = dict(pairs)
    if len(query) != len(pairs):
        raise Refused("a query parameter appears twice")
    return path, query


def owned(policy: Policy, container: str, inspect) -> None:
    """Refuse a container that is not a worker of this deployment: the runner never touches another one."""
    info = inspect(f"/containers/{container}/json")
    if info is None:
        raise Refused(f"No such container: {container}", 404)
    labels = (info.get("Config") or {}).get("Labels") or {}
    if labels.get(LABEL_WORKER) != "1" or labels.get(LABEL_NAMESPACE) != policy.namespace:
        raise Refused(f"the container {container[:12]} is not a worker of {policy.namespace}")


# Docker ignores the case of keys and takes the last of two: a check of the first would miss the one that counts.
def load_json(body: bytes) -> dict:
    def pairs(items):
        if len({key.casefold() for key, _ in items}) != len(items):
            raise Refused("a key appears twice in the body")
        return dict(items)

    def constant(name):
        raise Refused(f"{name} is not JSON")

    try:
        data = json.loads(body.decode("utf-8"), object_pairs_hook=pairs, parse_constant=constant)
    except (UnicodeDecodeError, ValueError):
        raise Refused("the body is not valid JSON") from None
    if not isinstance(data, dict):
        raise Refused("the body is not a JSON object")
    return data


def only(value, allowed: set[str], where: str) -> dict:
    if not isinstance(value, dict):
        raise Refused(f"{where} must be an object")
    for key in value:
        if key not in allowed:
            raise Refused(f"{where}.{key} is not allowed" + (f": {NAMED[key]}" if key in NAMED else ""))
    return value


def strings(value, where: str) -> None:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise Refused(f"{where} must be a list of strings")


def number(value, where: str, *, minimum: int = 0) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise Refused(f"{where} must be a number of at least {minimum}")


# RUI-10: the fixed worker template and nothing outside it.
def check_create(policy: Policy, spec: dict, inspect) -> None:
    only(spec, TOP_KEYS, "body")
    for key in ("Image", "User", "Labels", "HostConfig"):
        if key not in spec:
            raise Refused(f"body.{key} is missing")
    check_image(policy, spec["Image"], inspect)
    if not isinstance(spec["User"], str) or not USER.fullmatch(spec["User"]):
        raise Refused(f"a worker runs as a user and group other than root, not {spec['User']!r}")
    for key in ("Entrypoint", "Cmd", "Env"):
        if key in spec:
            strings(spec[key], f"body.{key}")
    if not isinstance(spec.get("WorkingDir", ""), str) or not isinstance(spec.get("NetworkDisabled", False), bool):
        raise Refused("body.WorkingDir must be a string and body.NetworkDisabled a boolean")
    labels = spec["Labels"]
    if not isinstance(labels, dict) or not all(isinstance(key, str) and isinstance(value, str)
                                               for key, value in labels.items()):
        raise Refused("body.Labels must map strings to strings")
    if labels.get(LABEL_WORKER) != "1" or labels.get(LABEL_NAMESPACE) != policy.namespace:
        raise Refused(f"a worker carries the labels {LABEL_WORKER}=1 and {LABEL_NAMESPACE}={policy.namespace}")
    if any(not key.startswith(LABEL_PREFIXES) for key in labels):
        raise Refused("a worker carries only labels of Luntu")
    check_host(policy, only(spec["HostConfig"], HOST_KEYS, "HostConfig"), whole=moves_models(policy, spec))


# Whether the body is a rename or promotion exactly as Luntu's image has it: the fixed script, isolated from the
# environment, without a network, and with the models volume as its only mount.
def moves_models(policy: Policy, spec: dict) -> bool:
    command, host = spec.get("Cmd") or [], spec["HostConfig"]
    if spec.get("Entrypoint") != ["python3"] or len(command) != 3 or command[:2] != ["-I", "-c"]:
        return False
    variable = policy.scripts.get(command[2])
    mounts = host.get("Mounts")
    return (variable is not None and {item.partition("=")[0] for item in spec.get("Env") or []} <= {"HOME", variable}
            and host.get("NetworkMode") == "none" and isinstance(mounts, list) and len(mounts) == 1
            and isinstance(mounts[0], dict) and mounts[0].get("Target") == "/models")


def check_image(policy: Policy, image, inspect) -> None:
    if image in policy.images:
        return
    if isinstance(image, str) and IMAGE_ID.fullmatch(image):
        info = inspect(f"/images/{image}/json")
        if info is not None and set(info.get("RepoTags") or ()) & policy.images:
            return
    raise Refused(f"the image {str(image)[:80]} is not a worker image")


def check_host(policy: Policy, host: dict, *, whole: bool = False) -> None:
    for key in ("ReadonlyRootfs", "CapDrop", "SecurityOpt", "NetworkMode"):
        if key not in host:
            raise Refused(f"HostConfig.{key} is missing")
    if host["ReadonlyRootfs"] is not True:
        raise Refused("a worker has a read-only root")
    if host["CapDrop"] != ["ALL"]:
        raise Refused("a worker drops all capabilities")
    if host["SecurityOpt"] != ["no-new-privileges:true"]:
        raise Refused("a worker keeps no-new-privileges and no other security option")
    if host["NetworkMode"] not in policy.networks:
        raise Refused(f"the network {str(host['NetworkMode'])[:80]!r} is not a worker network")
    check_limits(policy, host)
    if not isinstance(host.get("AutoRemove", False), bool):
        raise Refused("HostConfig.AutoRemove must be a boolean")
    mounts = host.get("Mounts", [])
    if not isinstance(mounts, list) or len(mounts) > 16:
        raise Refused("HostConfig.Mounts must be a short list")
    binds = 0
    for mount in mounts:
        binds += check_mount(policy, only(mount, MOUNT_KEYS, "Mount"), whole=whole)
    if binds > 1:
        raise Refused("a worker binds at most one folder of the dataset sources")
    requests = host.get("DeviceRequests", [])
    if not isinstance(requests, list) or len(requests) > 1:
        raise Refused("HostConfig.DeviceRequests holds at most the GPU request")
    for request in requests:
        check_gpu(only(request, DEVICE_KEYS, "DeviceRequest"))


def check_limits(policy: Policy, host: dict) -> None:
    """The limits of the template are required and capped: memory and CPUs from the runner's settings, processes,
    shared memory and the size of every scratch space in memory from the template's constants."""
    required = {"PidsLimit": MAX_PIDS, "ShmSize": MAX_SHM}
    if policy.memory:
        required["Memory"] = policy.memory
    if policy.cpus:
        required["NanoCpus"] = int(policy.cpus * 1e9)
    for key in ("PidsLimit", "ShmSize", "Memory", "NanoCpus"):
        if key in host or key in required:
            if key not in host:
                raise Refused(f"HostConfig.{key} is missing: a worker has limits")
            number(host[key], f"HostConfig.{key}", minimum=1)
            if key in required and host[key] > required[key]:
                raise Refused(f"HostConfig.{key} is above the worker's limit {required[key]}")
    tmpfs = host.get("Tmpfs", {})
    if not isinstance(tmpfs, dict):
        raise Refused("HostConfig.Tmpfs must map paths to options")
    for path, value in tmpfs.items():
        options = value.split(",") if isinstance(value, str) else []
        sizes = [found for option in options if (found := TMPFS_SIZE.fullmatch(option))]
        if not isinstance(path, str) or not path.startswith("/") or len(sizes) != 1:
            raise Refused("HostConfig.Tmpfs maps a path to options with one size")
        size = int(sizes[0].group(1)) << {"": 0, "k": 10, "m": 20, "g": 30}[sizes[0].group(2)]
        if not 0 < size <= MAX_TMPFS:
            raise Refused(f"the scratch space {path[:40]} is larger than {MAX_TMPFS >> 30} GiB")


def check_mount(policy: Policy, mount: dict, *, whole: bool = False) -> int:
    """1 for the allowed bind of a sources subfolder, 0 for an allowed volume; anything else is refused."""
    target = mount.get("Target")
    if not isinstance(target, str) or not target.startswith("/") or target == "/" or "\0" in target:
        raise Refused(f"the mount target {str(target)[:80]!r} is not a folder path")
    if not isinstance(mount.get("ReadOnly", False), bool):
        raise Refused("Mount.ReadOnly must be a boolean")
    if mount.get("Type") == "volume":
        if mount.get("Source") not in policy.volumes:
            raise Refused(f"the volume {str(mount.get('Source'))[:80]!r} is not a research volume of {policy.namespace}")
        if "BindOptions" in mount:
            raise Refused("a volume mount has no bind options")
        options = only(mount.get("VolumeOptions", {}), {"Subpath"}, "VolumeOptions")
        subpath = options.get("Subpath", "")
        if "Subpath" in options and (not isinstance(subpath, str) or subpath.startswith("/") or "\0" in subpath
                                     or any(part in ("", ".", "..") for part in subpath.split("/"))):
            raise Refused(f"the subpath {str(subpath)[:80]!r} is not a plain folder of the volume")
        if mount.get("ReadOnly") is not True and not (whole and mount["Source"] == policy.models and not subpath) and not any(
                volume == mount["Source"] and re.fullmatch(pattern, subpath) for volume, pattern in policy.writes):
            raise Refused(f"a worker does not write {mount['Source']}{'/' + subpath if subpath else ''}")
        return 0
    if mount.get("Type") == "bind":
        source = mount.get("Source")
        name = source[len(policy.sources) + 1:] if isinstance(source, str) and policy.sources else ""
        if (not policy.sources or source != f"{policy.sources}/{name}" or name in ("", ".", "..") or "/" in name
                or "\0" in name):
            raise Refused(f"the bind of {str(source)[:80]!r} is not a folder of the dataset sources")
        if mount.get("ReadOnly") is not True:
            raise Refused("the dataset sources are bound read-only")
        # The proxy sees the sources at the same path: a subfolder must be a real folder in them, not a link out.
        try:
            real = os.path.realpath(policy.sources)
            if (not stat.S_ISDIR(os.lstat(source).st_mode)
                    or os.path.realpath(source) != os.path.join(real, name) or not os.path.isdir(real)):
                raise Refused(f"the source {name[:80]!r} is not a folder in the dataset sources")
        except OSError:
            raise Refused(f"the source {name[:80]!r} cannot be checked in the dataset sources") from None
        if "VolumeOptions" in mount or only(mount.get("BindOptions", {}), {"CreateMountpoint"}, "BindOptions").get(
                "CreateMountpoint", False) is not False:
            raise Refused("the bind of the dataset sources takes no other options")
        return 1
    raise Refused(f"a mount of type {str(mount.get('Type'))[:20]!r} is not part of the worker template")


def check_gpu(request: dict) -> None:
    if request.get("Driver") != "nvidia" or request.get("Capabilities") != [["gpu"]]:
        raise Refused("the only device request is the NVIDIA GPU")
    if "Count" in request and request["Count"] != -1:
        raise Refused("a GPU request asks for all GPUs or for listed ones")
    if "DeviceIDs" in request:
        strings(request["DeviceIDs"], "DeviceRequest.DeviceIDs")
        if not all(item.isascii() and item.isdigit() for item in request["DeviceIDs"]):
            raise Refused("GPU device IDs are indices")


# --- The request head ---
@dataclass(frozen=True)
class Request:
    method: str
    target: str
    headers: dict[str, str]
    head: bytes
    body: bytes
    # A chunked upload that the policy allows: its body is still in the reader.
    chunked: bool = False

    @property
    def upgrade(self) -> bool:
        return "upgrade" in self.headers or "upgrade" in self.headers.get("connection", "").lower()


async def read_request(reader: asyncio.StreamReader, uploads: Callable[[str, str], bool] | None = None) -> Request | None:
    """The next request, None when the client ends the connection between requests, or Refused (status 400, 413)."""
    try:
        head = await reader.readuntil(b"\r\n\r\n")
    except asyncio.IncompleteReadError as exc:
        if not exc.partial:
            return None
        raise Refused("the connection ends inside a request head", 400) from None
    except asyncio.LimitOverrunError:
        raise Refused("the request head is too long", 431) from None
    lines = head[:-4].split(b"\r\n")
    if any(b"\r" in line or b"\n" in line or b"\0" in line for line in lines):
        raise Refused("a bare line end or NUL in the request head", 400)
    parts = lines[0].split(b" ")
    if len(parts) != 3 or parts[2] != b"HTTP/1.1" or not TOKEN.fullmatch(parts[0]) or not parts[1].isascii():
        raise Refused("the request line is not HTTP/1.1", 400)
    headers: dict[str, str] = {}
    for line in lines[1:]:
        name, colon, value = line.partition(b":")
        if not colon or not TOKEN.fullmatch(name):
            raise Refused("a header line cannot be parsed", 400)
        key = name.decode("ascii").lower()
        # Buildx lists the methods of its session in one header each; no other header may repeat.
        if key in headers and key != "x-docker-expose-session-grpc-method":
            raise Refused(f"the header {key} appears twice", 400)
        headers[key] = value.strip(b" \t").decode("latin-1")
    if (uploads is not None and headers.get("transfer-encoding") == "chunked" and "content-length" not in headers
            and "expect" not in headers and "upgrade" not in headers
            and uploads(parts[0].decode("ascii"), parts[1].decode("ascii"))):
        return Request(parts[0].decode("ascii"), parts[1].decode("ascii"), headers, head, b"", chunked=True)
    if "transfer-encoding" in headers or "expect" in headers:
        raise Refused("only bodies with a Content-Length are accepted", 400)
    length = headers.get("content-length", "0")
    if not re.fullmatch(r"[0-9]{1,9}", length):
        raise Refused("the Content-Length is not a number", 400)
    if int(length) > MAX_BODY:
        raise Refused("the request body is larger than 1 MiB", 413)
    try:
        body = await reader.readexactly(int(length))
    except asyncio.IncompleteReadError:
        raise Refused("the connection ends inside a request body", 400) from None
    return Request(parts[0].decode("ascii"), parts[1].decode("ascii"), headers, head, body)


async def forward_chunks(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    """Copy one chunked body and not a byte more, so that nothing after it passes unread."""
    while True:
        line = await reader.readuntil(b"\r\n")
        if not re.fullmatch(rb"[0-9A-Fa-f]{1,8}\r\n", line):
            raise Refused("a chunk size cannot be parsed", 400)
        writer.write(line)
        left = int(line, 16) + 2
        last = left == 2
        while left:
            data = await reader.read(min(left, 65536))
            if not data:
                raise Refused("the connection ends inside a chunked body", 400)
            left -= len(data)
            # Trailers would follow the last chunk: only the empty line that ends the body is accepted.
            if last and not b"\r\n".startswith(data) and data != b"\n":
                raise Refused("trailers after a chunked body are not accepted", 400)
            writer.write(data)
            await writer.drain()
        if last:
            return


# --- The proxy ---
class _UnixConnection(http.client.HTTPConnection):
    def __init__(self, path: str, timeout: float):
        super().__init__("docker", timeout=timeout)
        self.unix_path = path

    def connect(self) -> None:
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.unix_path)


def answer(status: int, message: str) -> bytes:
    body = json.dumps({"message": f"loaf docker proxy: {message}"}).encode()
    reason = http.client.responses.get(status, "Refused")
    return (f"HTTP/1.1 {status} {reason}\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\n"
            "Connection: close\r\n\r\n").encode() + body


async def copy(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    except (ConnectionError, OSError):
        pass


async def pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    """Copy until the reader ends, then half-close the writer: the other direction keeps flowing (probe finding: closing
    both sides at a client's end of input lost the container's output)."""
    try:
        await copy(reader, writer)
    finally:
        half_close(writer)


def half_close(writer: asyncio.StreamWriter) -> None:
    try:
        if writer.can_write_eof():
            writer.write_eof()
        else:
            writer.close()
    except (ConnectionError, OSError, RuntimeError):
        pass


class Proxy:
    def __init__(self, policy: Policy, upstream: str = UPSTREAM, *, name: str = "runner"):
        self.policy, self.upstream, self.name = policy, upstream, name
        # The event loop refers to its tasks only weakly. Once a client half-closed, nothing else keeps its connection's
        # task: the garbage collector ended it before Docker's answer arrived.
        self.connections: set[asyncio.Task] = set()

    # A GET of the real API for decide(): the JSON, None for 404; any other answer refuses the request.
    def inspect(self, path: str) -> dict | None:
        connection = _UnixConnection(self.upstream, 30)
        try:
            connection.request("GET", path)
            response = connection.getresponse()
            data = response.read()
        except OSError as exc:
            raise Refused(f"Docker cannot be reached: {exc}", 502) from None
        finally:
            connection.close()
        if response.status == 404:
            return None
        if response.status != 200:
            raise Refused(f"Docker answered {response.status} to a check", 502)
        try:
            return json.loads(data)
        except ValueError:
            raise Refused("Docker's answer to a check is not JSON", 502) from None

    # The policy's decision; a request that it cannot read, such as a list where Docker takes an object, is refused.
    def decide(self, request: Request) -> None:
        try:
            self.policy.decide(request.method, request.target, request.body, self.inspect, upgrade=request.upgrade)
        except (AttributeError, KeyError, IndexError, TypeError, ValueError) as exc:
            LOG.warning("the check of a request failed: %s: %s", type(exc).__name__, exc)
            raise Refused("the request cannot be checked") from None

    async def handle(self, client_reader: asyncio.StreamReader, client_writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        if task is not None:
            self.connections.add(task)
            task.add_done_callback(self.connections.discard)
        upstream_writer: Any = None
        relay, exclusive = None, asyncio.Event()

        # Docker's answers; its end ends the client's side too, unless a request on a connection of its own follows.
        async def answers(reader: asyncio.StreamReader) -> None:
            await copy(reader, client_writer)
            if not exclusive.is_set():
                half_close(client_writer)

        try:
            while True:
                request = None
                try:
                    request = await read_request(client_reader, self.policy.uploads)
                    if request is None:
                        break
                    # Set before the decision takes its time: Docker can end the earlier connection meanwhile.
                    if request.upgrade or request.chunked:
                        exclusive.set()
                    await asyncio.to_thread(self.decide, request)
                    if request.upgrade or request.chunked:
                        # Answers to earlier requests come first; then this request has Docker for itself, and the
                        # client's connection ends with it.
                        if relay is not None:
                            half_close(upstream_writer)
                            await relay
                        await self.exclusive(request, client_reader, client_writer)
                        return
                except Refused as refused:
                    LOG.warning("refused %s %s %s: %s", self.name, request.method if request else "-",
                                request.target[:200] if request else "-", refused.reason)
                    if relay is not None:
                        relay.cancel()
                    client_writer.write(answer(refused.status, refused.reason))
                    await client_writer.drain()
                    return
                if relay is None or relay.done():
                    if upstream_writer is not None:
                        upstream_writer.close()
                    upstream_reader, upstream_writer = await self.connect(client_writer)
                    if upstream_writer is None:
                        return
                    relay = asyncio.ensure_future(answers(upstream_reader))
                upstream_writer.write(request.head + request.body)
                await upstream_writer.drain()
            # The client sent all it will: Docker still answers what it has, then closes.
            if relay is not None:
                half_close(upstream_writer)
                await relay
        except (ConnectionError, OSError, asyncio.IncompleteReadError):
            pass
        finally:
            if relay is not None and not relay.done():
                relay.cancel()
            for writer in (upstream_writer, client_writer):
                if writer is not None:
                    writer.close()

    # A connection to Docker, or (None, None) after telling the client that there is none.
    async def connect(self, client_writer: asyncio.StreamWriter):
        try:
            return await asyncio.open_unix_connection(self.upstream)
        except OSError as exc:
            LOG.error("Docker cannot be reached at %s: %s", self.upstream, exc)
            client_writer.write(answer(502, "Docker cannot be reached"))
            await client_writer.drain()
            return None, None

    # One request with a Docker connection of its own: a chunked upload, or a switch to a raw stream. The client's raw
    # bytes flow only after Docker answered 101; after any other answer they could be requests that nobody checked.
    async def exclusive(self, request: Request, client_reader: asyncio.StreamReader,
                        client_writer: asyncio.StreamWriter) -> None:
        upstream_reader, upstream_writer = await self.connect(client_writer)
        if upstream_writer is None:
            return
        relay = None
        try:
            upstream_writer.write(request.head + request.body)
            await upstream_writer.drain()
            if request.chunked:
                relay = asyncio.ensure_future(copy(upstream_reader, client_writer))
                await forward_chunks(client_reader, upstream_writer)
                half_close(upstream_writer)
                await relay
                return
            try:
                head = await upstream_reader.readuntil(b"\r\n\r\n")
            except (asyncio.IncompleteReadError, asyncio.LimitOverrunError):
                client_writer.write(answer(502, "Docker gave no answer"))
                await client_writer.drain()
                return
            client_writer.write(head)
            await client_writer.drain()
            relay = asyncio.ensure_future(pipe(upstream_reader, client_writer))
            if re.match(rb"HTTP/1\.[01] 101 ", head):
                # The client's end of input only half-closes: the container's output still arrives.
                await pipe(client_reader, upstream_writer)
            else:
                half_close(upstream_writer)
            await relay
        finally:
            if relay is not None and not relay.done():
                relay.cancel()
            upstream_writer.close()

async def serve(proxy: Proxy, listen: str) -> None:
    try:
        if stat.S_ISSOCK(os.lstat(listen).st_mode):
            os.unlink(listen)
    except FileNotFoundError:
        pass
    # Owner and group only: the proxy runs with the group of its one client, which is the only other user to connect.
    previous = os.umask(0o117)
    try:
        server = await asyncio.start_unix_server(proxy.handle, listen, limit=MAX_HEAD)
    finally:
        os.umask(previous)
    LOG.info("forwarding %s calls from %s to %s; %s", proxy.name, listen, proxy.upstream, proxy.policy.describe())
    async with server:
        await server.serve_forever()


def ping(listen: str) -> int:
    connection = _UnixConnection(listen, 5)
    try:
        connection.request("GET", "/_ping")
        return 0 if connection.getresponse().status == 200 else 1
    except OSError:
        return 1
    finally:
        connection.close()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m loaf.dockerproxy", description=__doc__.split("\n", 1)[0])
    parser.add_argument("--client", choices=CLIENTS, default="runner")
    parser.add_argument("--listen", default=os.environ.get("LOAF_DOCKER_PROXY_SOCKET", LISTEN))
    parser.add_argument("--upstream", default=os.environ.get("LOAF_DOCKER_PROXY_UPSTREAM", UPSTREAM))
    parser.add_argument("--ping", action="store_true", help="check the proxy socket and exit")
    args = parser.parse_args(argv)
    if args.ping:
        return ping(args.listen)
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="%(asctime)s %(levelname)s %(message)s")
    proxy = Proxy(client_policy(args.client), args.upstream, name=args.client)
    asyncio.run(serve(proxy, args.listen))
    return 0


if __name__ == "__main__":
    # The policies import this module by its name: with the classes of a second copy, no refusal would be recognized.
    from loaf.dockerproxy import main as start

    sys.exit(start())
