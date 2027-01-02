"""What the terminal server and the command guard may ask Docker for, through their socket proxies (dockerproxy.py).

Both policies list the allowed calls and check every container body key by key: a key that no rule names must be empty.
Resources belong to a deployment by the names and labels that loaf gives them; other deployments' containers, volumes and
networks are refused. The values that decide about host paths come from the proxy's own environment, which the host's
loaf sets, never from the client.

The guard's policy is narrower than the raw socket, not a complete boundary: the guard may build and load images, also
the one that the proxies run, and writes the project folder. docs/loaf/threat-model.md names what remains.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import os
import re
from urllib.parse import unquote

from .deployment import PROXY_SERVICES
from .dockerproxy import LISTEN, Refused, UPSTREAM, load_json, only, split_target, strings

COMPOSE_PROJECT, COMPOSE_SERVICE = "com.docker.compose.project", "com.docker.compose.service"
TERMINAL_PROJECT, TERMINAL_HELPER = "loaf.terminal.project", "loaf.terminal.helper"
TERMINAL_OWNER = "loaf.terminal.workspace"
TERMINAL_SERVICE = "terminal-server"
KEY = r"[0-9a-f]{64}"
NAME = r"[A-Za-z0-9][A-Za-z0-9_.-]{0,254}"
# The volumes and Compose networks of a deployment, without the namespace that starts each name (compose.yml).
RUNNER_SOCKET_VOLUME, TERMINAL_SOCKET_VOLUME = "luntu-runner-docker", "terminal-server-docker"
VOLUMES = ("models", "models-research", "research-datasets", "models-training", "chats", "tools", "telemetry",
           "telemetry-dashboard", "luntu", "research-ui-gate", "terminals", RUNNER_SOCKET_VOLUME, TERMINAL_SOCKET_VOLUME,
           "luntu-guard-docker")
NETWORKS = ("default", "download", "connected", "web", "terminal-control", "mcpo-control", "search-control", "telemetry",
            "insight-openlit", "insight-ui", "research-ui", "research-ui-backend", "luntu-runner", "luntu-guard",
            "research-llm", "inference", "research-online")
# The capabilities of chat containers (provisioner.py ROOT_CAPABILITIES) and of loaf's helper containers.
CHAT_CAPABILITIES = frozenset({"CHOWN", "DAC_OVERRIDE", "FOWNER", "FSETID", "KILL", "SETGID", "SETUID", "SETFCAP",
                               "AUDIT_WRITE"})
HELPER_CAPABILITIES = frozenset({"CHOWN", "DAC_OVERRIDE", "DAC_READ_SEARCH", "FOWNER", "FSETID"})
# The GPU devices of the ROCm and WSL overlays (acceleration.py).
DEVICES = frozenset({"/dev/kfd", "/dev/dri", "/dev/dxg"})
NO_PRIVILEGES = ("no-new-privileges", "no-new-privileges:true")


# Every key of the nested objects that a rule reads. Docker ignores the case of keys, so an unknown spelling is refused.
LOG_KEYS = {"Type", "Config"}
MOUNT_KEYS = {"Type", "Source", "Target", "ReadOnly", "Consistency", "BindOptions", "VolumeOptions", "TmpfsOptions"}
BIND_KEYS = {"Propagation", "NonRecursive", "CreateMountpoint", "ReadOnlyNonRecursive", "ReadOnlyForceRecursive"}
VOLUME_KEYS = {"NoCopy", "Labels", "DriverConfig", "Subpath"}
DEVICE_KEYS = {"PathOnHost", "PathInContainer", "CgroupPermissions"}
GPU_KEYS = {"Driver", "Count", "DeviceIDs", "Capabilities", "Options"}


def refuse(condition: bool, reason: str) -> None:
    if condition:
        raise Refused(reason)


def empty(value) -> bool:
    return value in (None, False, 0, "") or value == [] or value == {} or value == [0, 0]


def labels_of(info: dict | None) -> dict:
    found = info or {}
    return (found.get("Config") or {}).get("Labels") or found.get("Labels") or {}


# Whether a container has the host's Docker socket: a command or a new network there would reach Docker without a policy.
def holds_socket(info: dict) -> bool:
    host = info.get("HostConfig") or {}
    sources = [str(bind).split(":")[0] for bind in host.get("Binds") or ()]
    sources += [mount.get("Source") for mount in (*(host.get("Mounts") or ()), *(info.get("Mounts") or ()))]
    return labels_of(info).get(COMPOSE_SERVICE) in PROXY_SERVICES or not set(SOCKETS).isdisjoint(sources)


# A container by ID or name, a network or an image, as Docker describes it; 404 when there is none.
def existing(inspect, kind: str, name: str) -> dict:
    info = inspect(f"/{kind}/{name}" + ("/json" if kind == "containers" else ""))
    if info is None:
        raise Refused(f"No such {kind[:-1]}: {name}", 404)
    return info


# The container that a request connects to a network or disconnects from it.
def container_name(body: dict) -> str:
    name = body.get("Container")
    if not isinstance(name, str) or not re.fullmatch(NAME, name):
        raise Refused("body.Container is not a name")
    return name


def plain_subpath(options: dict) -> str:
    subpath = options.get("Subpath", "")
    refuse(not isinstance(subpath, str) or subpath.startswith("/") or "\0" in subpath or ("Subpath" in options and any(
        part in ("", ".", "..") for part in subpath.split("/"))), f"the subpath {str(subpath)[:80]!r} is not a plain folder")
    return subpath


def match_route(routes, method: str, target: str):
    path, query = split_target(target, repeated=True)
    for known, pattern, check in routes:
        if known == method and (match := re.fullmatch(pattern, path)):
            return check, match, query
    raise Refused(f"{method} {path[:120]} is not among the calls that this client may make")


# --- The terminal server ---
# The calls of docker/terminal-server/provisioner.py.
TERMINAL_ROUTES = (
    ("GET", "/_ping", None), ("GET", "/version", None),
    ("GET", "/containers/json", "listed"),
    ("POST", "/containers/create", "create"),
    ("GET", f"/containers/({NAME})/json", "container"),
    ("GET", f"/containers/({NAME})/(?:top|logs)", "container"),
    ("POST", f"/containers/({NAME})/(?:start|wait|stop)", "workspace"),
    ("DELETE", f"/containers/({NAME})", "workspace"),
    # The list shows which address ranges are taken, also by other deployments.
    ("GET", "/networks", None),
    ("GET", f"/networks/({NAME})", "network-name"),
    ("POST", "/networks/create", "network-create"),
    ("POST", f"/networks/({NAME})/(connect|disconnect)", "network-member"),
    ("DELETE", f"/networks/({NAME})", "network"),
    ("POST", "/volumes/create", "volume-create"),
)
NETWORK_KEYS = {"Name", "Driver", "Internal", "EnableIPv6", "Options", "Labels", "IPAM"}
BRIDGE = "com.docker.network.bridge."
BRIDGE_OPTIONS = {f"{BRIDGE}gateway_mode_ipv4": {"isolated"}, f"{BRIDGE}inhibit_ipv4": {"true"},
                  f"{BRIDGE}enable_icc": {"false"}}
TERMINAL_KEYS = {"Image", "User", "Labels", "Entrypoint", "Cmd", "Healthcheck", "WorkingDir", "Env", "HostConfig"}
TERMINAL_HOST_KEYS = {"Init", "NetworkMode", "SecurityOpt", "CapDrop", "CapAdd", "PidsLimit", "NanoCpus", "Memory",
                      "MemorySwap", "Sysctls", "Tmpfs", "Mounts", "LogConfig", "Dns", "ExtraHosts"}
WORKSPACE_LIMITS = ("PidsLimit", "NanoCpus", "Memory", "MemorySwap")


@dataclass(frozen=True)
class TerminalPolicy:
    """Chat containers and short-lived helpers of one deployment, their bridges and the one volume of user folders."""
    namespace: str
    image: str
    volume_driver: str = "local"
    volume_options: dict = field(default_factory=dict)
    memory: int = 0
    cpus: int = 0
    # Read-only binds of a chat container: the target and the only source allowed there.
    binds: dict = field(default_factory=dict)

    @classmethod
    def from_env(cls, env=os.environ) -> "TerminalPolicy":
        namespace = env.get("LOAF_NAMESPACE") or "loaf"
        options = json.loads(env.get("LOAF_TERMINAL_VOLUME_OPTIONS") or "{}")
        binds = {}
        if source := env.get("LOAF_TERMINAL_APT_SOURCE_FILE"):
            for suffix in ("list", "sources"):
                binds[f"/etc/apt/sources.list.d/apt_source_file.{suffix}"] = source
        if source := env.get("LOAF_TERMINAL_APT_REPOSITORY_FILE"):
            binds["/etc/apt/sources.list.d/apt_repository_dir.list"] = source
        if source := env.get("LOAF_TERMINAL_APT_REPOSITORY_DIR"):
            binds["/run/loaf-apt/repository"] = source
        return cls(namespace, env.get("LOAF_TERMINAL_IMAGE") or "loaf/open-terminal:latest",
                   env.get("LOAF_TERMINAL_VOLUME_DRIVER") or "local", options,
                   int(env.get("LOAF_TERMINAL_MEMORY_MIB") or 0) << 20, int(env.get("LOAF_TERMINAL_CPUS") or 0), binds)

    def describe(self) -> str:
        return f"image {self.image}, workspaces of {self.namespace}, binds {sorted(set(self.binds.values()))}"

    def uploads(self, method: str, target: str) -> bool:
        return False

    @property
    def users(self) -> str:
        return f"{self.namespace}-terminals"

    def decide(self, method: str, target: str, body: bytes, inspect, *, upgrade: bool = False) -> None:
        refuse(upgrade, "the terminal server never switches protocols")
        check, match, query = match_route(TERMINAL_ROUTES, method, target)
        refuse(bool(body) and check not in ("create", "network-create", "network-member", "volume-create"),
               f"{method} {match.string} takes no body")
        if check == "listed":
            check_filter(query, (f"{TERMINAL_PROJECT}={self.namespace}", f"{TERMINAL_HELPER}={self.namespace}"))
        elif check == "create":
            self.check_create(query, load_json(body), inspect)
        elif check == "container" and self.own_name(match[1]) and inspect(f"/containers/{match[1]}/json") is None:
            raise Refused(f"No such container: {match[1]}", 404)
        elif check == "container":
            self.member(existing(inspect, "containers", match[1]))
        elif check == "workspace":
            self.workspace(existing(inspect, "containers", match[1]))
        elif check == "network-name":
            refuse(not self.own_name(match[1]), f"the network {match[1][:80]} does not belong to the terminal server")
        elif check == "network-create":
            self.check_network(load_json(body))
        elif check == "network":
            self.own_network(inspect, match[1])
        elif check == "network-member":
            self.own_network(inspect, match[1])
            allowed = {"Container"} if match[2] == "connect" else {"Container", "Force"}
            container = container_name(only(load_json(body), allowed, "body"))
            self.member(existing(inspect, "containers", container))
        elif check == "volume-create":
            expected = {"Name": self.users, "Driver": self.volume_driver, "DriverOpts": self.volume_options,
                        "Labels": {TERMINAL_PROJECT: self.namespace, "loaf.terminal.users": "true"}}
            refuse(load_json(body) != expected, f"the terminal server creates only the volume {self.users}, with the "
                                                "storage settings of the last start")

    # The names that the provisioner gives: a workspace, its helper, or an access bridge.
    def own_name(self, name: str) -> bool:
        return bool(re.fullmatch(re.escape(self.namespace) + rf"-terminal-(?:{KEY}(?:-folder)?|connected|host)", name))

    def workspace(self, info: dict) -> None:
        labels = labels_of(info)
        name = str(info.get("Name", "")).lstrip("/")
        chat = (labels.get(TERMINAL_PROJECT) == self.namespace
                and name == f"{self.namespace}-terminal-{labels.get(TERMINAL_OWNER)}")
        refuse(not chat and labels.get(TERMINAL_HELPER) != self.namespace,
               f"the container {name[:80]} is not a chat container of {self.namespace}")

    # A workspace, or the terminal server itself.
    def member(self, info: dict) -> None:
        labels = labels_of(info)
        if labels.get(COMPOSE_PROJECT) != self.namespace or labels.get(COMPOSE_SERVICE) != TERMINAL_SERVICE \
                or TERMINAL_OWNER in labels:
            self.workspace(info)

    def own_network(self, inspect, name: str) -> None:
        info = existing(inspect, "networks", name)
        refuse(not self.own_name(str(info.get("Name"))) or labels_of(info).get(TERMINAL_PROJECT) != self.namespace,
               f"the network {name[:80]} does not belong to the terminal server")

    def check_network(self, spec: dict) -> None:
        only(spec, NETWORK_KEYS, "body")
        refuse(not isinstance(spec.get("Name"), str) or not self.own_name(spec["Name"]),
               "a network of the terminal server has the name of a workspace or an access bridge")
        labels = spec.get("Labels")
        refuse(not isinstance(labels, dict) or labels.get(TERMINAL_PROJECT) != self.namespace
               or not set(labels) <= {TERMINAL_PROJECT, TERMINAL_OWNER, "loaf.terminal.connected"},
               "a network of the terminal server carries its labels and no others")
        refuse(spec.get("Driver") != "bridge" or spec.get("EnableIPv6") is not False, "only IPv4 bridges are allowed")
        # Only the access bridge of `network = local` has a route out.
        refuse(spec.get("Internal") is not True and not spec["Name"].endswith("-terminal-connected"),
               "a workspace network is internal")
        options = spec.get("Options") or {}
        refuse(not isinstance(options, dict) or any(value not in BRIDGE_OPTIONS.get(key, ()) for key, value in options.items()),
               "only the isolation options of a bridge are allowed")
        ipam = only(spec.get("IPAM"), {"Config"}, "IPAM")
        refuse(not isinstance(ipam.get("Config"), list), "IPAM.Config must be a list")
        for entry in ipam["Config"]:
            only(entry, {"Subnet", "Gateway"}, "IPAM.Config")

    def check_create(self, query: dict, spec: dict, inspect) -> None:
        name = query.get("name", [""])[0]
        refuse(set(query) - {"name"} != set() or (bool(name) and not self.own_name(name)),
               f"a chat container has the name of its workspace, not {name[:80]!r}")
        only(spec, TERMINAL_KEYS, "body")
        labels = spec.get("Labels")
        if not isinstance(labels, dict) or not all(isinstance(value, str) for value in labels.values()):
            raise Refused("body.Labels must map strings to strings")
        helper = labels == {TERMINAL_HELPER: self.namespace}
        refuse(not helper and (labels.get(TERMINAL_PROJECT) != self.namespace or any(
            not key.startswith("loaf.terminal.") or key == TERMINAL_HELPER for key in labels)
            or name != f"{self.namespace}-terminal-{labels.get(TERMINAL_OWNER)}"),
            "a chat container carries the labels of its workspace")
        self.check_image(spec.get("Image"), inspect)
        for key in ("Entrypoint", "Cmd", "Env"):
            strings(spec.get(key, []), f"body.{key}")
        host = only(spec.get("HostConfig"), TERMINAL_HOST_KEYS, "HostConfig")
        refuse(host.get("CapDrop") != ["ALL"], "a chat container drops all capabilities first")
        strings(host.get("CapAdd", []), "HostConfig.CapAdd")
        added = set(host.get("CapAdd", []))
        security = host.get("SecurityOpt", [])
        network = host.get("NetworkMode")
        if helper:
            refuse(not added <= {"DAC_OVERRIDE", "FOWNER"}, "a terminal helper adds no such capability")
            refuse(network != "none" or security != ["no-new-privileges:true"], "a terminal helper has no network and no "
                                                                                "new privileges")
        else:
            refuse(not added <= CHAT_CAPABILITIES, "a chat container adds no such capability")
            refuse(network != name, "a chat container starts on the network of its workspace")
            # sudo is setuid: a container whose account installs packages runs without no-new-privileges.
            refuse(security not in ([], ["no-new-privileges:true"]), "a chat container has no other security option")
            for key in WORKSPACE_LIMITS:
                value, limit = host.get(key), {"NanoCpus": self.cpus * 10 ** 9, "PidsLimit": 512}.get(key, self.memory)
                refuse(isinstance(value, bool) or not isinstance(value, int) or value < 1 or bool(limit) and value > limit,
                       f"HostConfig.{key} is missing or above the limit of the settings")
        refuse(not set(host.get("Sysctls") or {}) <= {"net.ipv6.conf.all.disable_ipv6", "net.ipv6.conf.default.disable_ipv6"},
               "a chat container only turns IPv6 off")
        refuse(only(host.get("LogConfig"), LOG_KEYS, "LogConfig").get("Type") != "local", "a chat container logs to Docker's local driver")
        mounts = host.get("Mounts", [])
        refuse(not isinstance(mounts, list) or len(mounts) > 64, "HostConfig.Mounts must be a short list")
        for mount in mounts:
            self.check_mount(mount, labels, helper)

    # The image of this deployment, or the one that the terminal server still runs on after a new build.
    def check_image(self, image, inspect) -> None:
        if image == self.image:
            return
        if isinstance(image, str) and re.fullmatch(r"sha256:[0-9a-f]{64}", image):
            if self.image in ((inspect(f"/images/{image}/json") or {}).get("RepoTags") or ()):
                return
            server = inspect(f"/containers/{self.namespace}-{TERMINAL_SERVICE}-1/json")
            if server and server.get("Image") == image and labels_of(server).get(COMPOSE_PROJECT) == self.namespace:
                return
        raise Refused(f"the image {str(image)[:80]} is not the terminal image")

    def check_mount(self, mount, labels: dict, helper: bool) -> None:
        only(mount, {"Type", "Source", "Target", "ReadOnly", "VolumeOptions"}, "Mount")
        if mount.get("Type") == "volume":
            refuse(mount.get("Source") != self.users, f"the volume {str(mount.get('Source'))[:80]!r} is not {self.users}")
            subpath = plain_subpath(only(mount.get("VolumeOptions", {}), {"Subpath"}, "VolumeOptions"))
            owner = labels.get("loaf.terminal.chat-owner") or labels.get(TERMINAL_OWNER)
            refuse(not helper and subpath != owner, "a chat container sees only the folder of its account")
            return
        source, target = mount.get("Source"), mount.get("Target")
        hides = source == "/dev/null" and isinstance(target, str) and target.startswith("/etc/apt/")
        refuse(mount.get("Type") != "bind" or helper or mount.get("ReadOnly") is not True or "VolumeOptions" in mount
               or not (hides or (target in self.binds and self.binds[target] == source)),
               f"the bind of {str(source)[:80]!r} is not an APT setting of the terminal server")


def check_filter(query: dict, allowed: tuple[str, ...]) -> None:
    try:
        labels = json.loads(query.get("filters", [""])[0])["label"]
    except (ValueError, KeyError, TypeError):
        labels = None
    refuse(not isinstance(labels, list) or not set(allowed) & set(labels), f"a list needs the filter {allowed[0]}")


# --- The command guard ---
# What the docker command line, Compose, Buildx and loaf's own client (engine.py) call for the guard's typed commands.
GUARD_ROUTES = (
    ("GET", "/_ping", None), ("HEAD", "/_ping", None), ("GET", "/version", None), ("GET", "/info", None),
    ("GET", "/events", None), ("GET", "/system/df", None),
    ("GET", "/containers/json", None),
    ("POST", "/containers/create", "create"),
    ("GET", f"/containers/({NAME})/(?:json|logs|top|stats)", "container"),
    ("POST", f"/containers/({NAME})/(?:start|stop|kill|restart|wait|resize)", "container"),
    ("POST", f"/containers/({NAME})/rename", "rename"),
    ("POST", f"/containers/({NAME})/attach", "attach"),
    ("POST", f"/containers/({NAME})/exec", "exec-create"),
    ("DELETE", f"/containers/({NAME})", "container"),
    ("POST", f"/exec/({KEY})/start", "exec-start"),
    ("POST", f"/exec/({KEY})/resize", "exec"),
    ("GET", f"/exec/({KEY})/json", "exec"),
    ("GET", "/networks", None), ("GET", f"/networks/({NAME})", None),
    ("POST", "/networks/create", "network-create"),
    ("POST", f"/networks/({NAME})/(?:connect|disconnect)", "network-member"),
    ("DELETE", f"/networks/({NAME})", "network"),
    ("GET", "/volumes", None), ("GET", f"/volumes/({NAME})", None),
    ("POST", "/volumes/create", "volume-create"),
    ("DELETE", f"/volumes/({NAME})", "volume"),
    ("GET", "/images/json", None), ("GET", "/images/get", "image-save"),
    ("GET", "/images/(.+)/(?:json|history)", None), ("GET", "/distribution/(.+)/json", None),
    ("POST", "/images/load", None), ("POST", "/images/create", "image-pull"), ("POST", "/images/prune", "image-prune"),
    ("POST", "/images/(.+)/tag", "image-tag"), ("DELETE", "/images/(.+)", "image"),
    # BuildKit: Buildx speaks gRPC on a switched connection. Docker itself refuses privileged build steps.
    ("POST", "/session", "stream"), ("POST", "/grpc", "stream"), ("POST", "/build/prune", None),
)
WITH_BODY = {"create", "exec-create", "exec-start", "network-create", "network-member", "volume-create"}
# Keys of a container body whose value needs no check.
FREE_KEYS = {
    "Hostname", "User", "AttachStdin", "AttachStdout", "AttachStderr", "ExposedPorts", "Tty", "OpenStdin", "StdinOnce",
    "Env", "Cmd", "Healthcheck", "Volumes", "WorkingDir", "Entrypoint", "NetworkDisabled", "Labels", "StopSignal",
    "StopTimeout", "Image", "HostConfig", "NetworkingConfig"}
FREE_HOST_KEYS = {
    "AutoRemove", "Init", "ReadonlyRootfs", "RestartPolicy", "PortBindings", "PublishAllPorts", "ShmSize", "Tmpfs", "Dns",
    "DnsOptions", "DnsSearch", "ExtraHosts", "Memory", "MemorySwap", "MemoryReservation", "MemorySwappiness", "NanoCpus",
    "CpuShares", "CpuPeriod", "CpuQuota", "CpusetCpus", "PidsLimit", "Ulimits", "GroupAdd", "CapDrop", "ConsoleSize",
    "OomScoreAdj", "BlkioWeight"}
CHECKED_HOST_KEYS = {"NetworkMode", "Binds", "Mounts", "CapAdd", "SecurityOpt", "Sysctls", "Devices", "DeviceRequests",
                     "LogConfig", "Runtime", "IpcMode", "CgroupnsMode"}
SOCKETS = (UPSTREAM, "/run/docker.sock")
# What compose.yml sets for a socket proxy, and what Docker's command line adds.
PROXY_FOLDER = "/opt/loaf"
PROXY_KEYS = {"Hostname", "User", "AttachStdout", "AttachStderr", "Env", "Cmd", "Healthcheck", "WorkingDir", "Labels", "Image",
              "HostConfig", "NetworkingConfig", "Entrypoint"}
PROXY_HOST_KEYS = {"Binds", "Mounts", "NetworkMode", "RestartPolicy", "CapDrop", "CapAdd", "ReadonlyRootfs", "SecurityOpt",
                   "PidsLimit", "Memory", "MemorySwap", "Init", "LogConfig", "IpcMode", "CgroupnsMode", "Runtime", "ShmSize",
                   "ConsoleSize"}
# The folders of the deployment that the guard and its containers write.
GUARD_WRITES = ("LOAF_GUARD_CONFIG", "LOAF_GUARD_BACKUPS", "LOAF_GUARD_STATE", "LOAF_GUARD_MODELS", "LOAF_GUARD_LOGS",
                "LOAF_GUARD_CACHE", "LOAF_GUARD_BUILD")
# The environment of the runner's and the terminal server's proxies, which the guard starts with their services.
PROXY_ENV = re.compile(r"LOAF_(?:NAMESPACE|DOCKER_PROXY_SOCKET|RESEARCH_[A-Z_]+|LUNTU_[A-Z_]+|TERMINAL_[A-Z_]+)")


@dataclass(frozen=True)
class GuardPolicy:
    """Everything of one deployment, and only of it: its services, helpers, volumes, networks and images."""
    namespace: str
    tag: str
    # The host folders below which a container may bind paths; the proxy sees them read-only at the same path.
    folders: tuple[str, ...] = ()
    # The ones that a container may write; the rest, with the code that the owner runs, it only reads.
    writable: tuple[str, ...] = ()
    # The library files of the ROCm overlay for WSL, read-only.
    files: frozenset = frozenset()
    sources: str = ""
    volume_driver: str = "local"
    volume_options: dict = field(default_factory=dict)

    @classmethod
    def from_env(cls, env=os.environ) -> "GuardPolicy":
        namespace = env.get("LOAF_NAMESPACE") or "loaf"
        sources = env.get("LOAF_GUARD_SOURCES", "")
        def named(*names: str) -> tuple[str, ...]:
            values = (env.get(name, "") for name in names)
            return tuple(dict.fromkeys(folder for folder in values if folder and not folder.startswith("/nonexistent")))

        writable = named(*GUARD_WRITES)
        folders = tuple(dict.fromkeys((*named("LOAF_GUARD_PROJECT", "LOAF_GUARD_SYSTEM", "LOAF_GUARD_SOURCES"), *writable)))
        for folder in folders:
            if not folder.startswith("/") or os.path.normpath(folder) != folder or folder == "/":
                raise ValueError(f"the guard's folders must be plain absolute paths, not {folder!r}")
        rocdxg = env.get("LOAF_ROCDXG_DIR") or "/opt/rocm"
        return cls(namespace, namespace.removeprefix("loaf-") if namespace != "loaf" else "latest", folders, writable,
                   frozenset({"/usr/lib/wsl/lib/libdxcore.so", f"{rocdxg}/lib/librocdxg.so",
                              f"{rocdxg}/share/rocdxg/dids.conf"}), sources,
                   env.get("LOAF_TERMINAL_VOLUME_DRIVER") or "local",
                   json.loads(env.get("LOAF_TERMINAL_VOLUME_OPTIONS") or "{}"))

    def describe(self) -> str:
        return f"deployment {self.namespace}, folders {list(self.folders)}, writable {list(self.writable)}"

    # docker image load; its tar goes through unread.
    def uploads(self, method: str, target: str) -> bool:
        try:
            return method == "POST" and split_target(target, repeated=True)[0] == "/images/load"
        except Refused:
            return False

    @property
    def volumes(self) -> set[str]:
        return {f"{self.namespace}-{key}" for key in VOLUMES}

    @property
    def networks(self) -> set[str]:
        return {f"{self.namespace}_{key}" for key in NETWORKS}

    def own_image(self, name: str) -> bool:
        return bool(re.fullmatch(r"loaf/[a-z0-9][a-z0-9-]*:" + re.escape(self.tag), name))

    def decide(self, method: str, target: str, body: bytes, inspect, *, upgrade: bool = False) -> None:
        check, match, query = match_route(GUARD_ROUTES, method, target)
        refuse(upgrade and check not in ("attach", "exec-start", "stream"), f"{method} {match.string} cannot switch protocols")
        refuse(bool(body) and body.strip() not in (b"{}", b"null") and check not in WITH_BODY, f"{method} {match.string} takes no body")
        if check == "create":
            self.check_create(load_json(body), inspect)
        elif check in ("container", "rename"):
            self.own_container(inspect, match[1])
        elif check == "attach":
            self.own_container(inspect, match[1], inside=True)
        elif check == "exec-create":
            self.own_container(inspect, match[1], inside=True)
            refuse(not empty(load_json(body).get("Privileged")) or any(
                key.lower() == "privileged" and key != "Privileged" for key in load_json(body)), "a privileged command")
        elif check in ("exec", "exec-start"):
            info = inspect(f"/exec/{match[1]}/json")
            refuse(info is None, "No such command")
            self.own_container(inspect, str(info.get("ContainerID")), inside=True)
        elif check == "network-create":
            self.check_network(load_json(body))
        elif check in ("network", "network-member"):
            self.own_network(existing(inspect, "networks", match[1]))
            if check == "network-member":
                container = container_name(only(load_json(body), {"Container", "EndpointConfig", "Force"}, "body"))
                self.own_container(inspect, container, inside=True)
        elif check == "volume-create":
            self.check_volume(load_json(body))
        elif check == "volume":
            refuse(match[1] not in self.volumes, f"the volume {match[1][:80]} is not one of {self.namespace}")
        elif check == "image-save":
            names = query.get("names", [])
            refuse(not names or not all(self.own_image(name) for name in names), f"only images of {self.namespace} are saved")
        elif check == "image-pull":
            # The base images of a build, by digest: never another image under a name of loaf, nor an import.
            refuse(not set(query) <= {"fromImage", "tag", "platform"} or any(len(values) != 1 for values in query.values()),
                   "only an image of a registry is pulled")
            refuse(not re.fullmatch(r"sha256:[0-9a-f]{64}", query.get("tag", [""])[0]), "an image is pulled by its digest")
        elif check == "image-tag":
            # A switch of the worker's variant: loaf/swift becomes a name of another image of the same family.
            named = f"{''.join(query.get('repo', []))}:{''.join(query.get('tag', []))}"
            refuse(named != f"loaf/swift:{self.tag}" or not set(query) <= {"repo", "tag"}
                   or not self.own_image(unquote(match[1])) or not match[1].startswith("loaf/swift-"),
                   "only a variant of the worker image gets another name")
        elif check == "image":
            refuse(not self.own_image(unquote(match[1])), f"the image {match[1][:80]} is not one of {self.namespace}")
        elif check == "image-prune":
            check_filter({"filters": [normal_filters(query)]}, (f"{COMPOSE_PROJECT}={self.namespace}",))

    # A container of a service, a chat, a helper or a training of this deployment; inside: the call gets into it.
    def own_container(self, inspect, name: str, *, inside: bool = False) -> None:
        info = existing(inspect, "containers", name)
        refuse(inside and holds_socket(info), "nothing gets into a socket proxy")
        labels = labels_of(info)
        ours = self.namespace in (labels.get(COMPOSE_PROJECT), labels.get(TERMINAL_PROJECT), labels.get(TERMINAL_HELPER),
                                  labels.get("loaf.luntu.namespace"))
        # Images from before a Compose release that labels them: the image's name decides for helpers.
        helper = COMPOSE_PROJECT not in labels and self.own_image(str((info.get("Config") or {}).get("Image")))
        refuse(not ours and not helper, f"the container {name[:80]} does not belong to {self.namespace}")

    def own_network(self, info: dict) -> None:
        labels = labels_of(info)
        refuse(self.namespace not in (labels.get(COMPOSE_PROJECT), labels.get(TERMINAL_PROJECT)),
               f"the network {str(info.get('Name'))[:80]} does not belong to {self.namespace}")

    def check_network(self, spec: dict) -> None:
        refuse(spec.get("Name") not in self.networks or (spec.get("Labels") or {}).get(COMPOSE_PROJECT) != self.namespace,
               f"the network {str(spec.get('Name'))[:80]} is not one of {self.namespace}")
        known = {"Name", "Labels", "Driver", "Options", "Internal", "EnableIPv6", "EnableIPv4", "IPAM", "CheckDuplicate",
                 "Attachable", "Scope"}
        for key, value in spec.items():
            refuse(key not in known and not empty(value), f"body.{key} is not allowed for a network")
        options = spec.get("Options") or {}
        refuse(spec.get("Driver") not in (None, "", "bridge") or not isinstance(options, dict) or not set(options) <= {
            f"{BRIDGE}inhibit_ipv4", f"{BRIDGE}enable_ip_masquerade"}, "a network of loaf is a plain bridge")

    def check_volume(self, spec: dict) -> None:
        name, labels = spec.get("Name"), spec.get("Labels") or {}
        refuse(name not in self.volumes, f"the volume {str(name)[:80]} is not one of {self.namespace}")
        users = name == f"{self.namespace}-terminals"
        refuse(self.namespace not in (labels.get(COMPOSE_PROJECT), labels.get(TERMINAL_PROJECT)),
               f"a volume of {self.namespace} carries its label")
        # Driver options can point a volume at any host path: only the storage settings of the last host start count.
        driver, options = (self.volume_driver, self.volume_options) if users else ("local", {})
        refuse((spec.get("Driver") or "local") != driver or (spec.get("DriverOpts") or {}) != options,
               "the storage of a volume differs from the settings of the last start on the host. Run 'loaf run luntu' there")
        for key, value in spec.items():
            refuse(key not in ("Name", "Labels", "Driver", "DriverOpts") and not empty(value), f"body.{key} is not allowed")

    def check_create(self, spec: dict, inspect) -> None:
        for key, value in spec.items():
            refuse(key not in FREE_KEYS and not empty(value), f"body.{key} is not allowed")
        labels = spec.get("Labels") or {}
        refuse(not isinstance(labels, dict) or labels.get(COMPOSE_PROJECT, self.namespace) != self.namespace,
               "a container carries the label of another deployment")
        self.check_image(spec.get("Image"), inspect)
        host = spec.get("HostConfig") or {}
        refuse(not isinstance(host, dict), "HostConfig must be an object")
        for key, value in host.items():
            refuse(key not in FREE_HOST_KEYS | CHECKED_HOST_KEYS and (not empty(value) or (
                key in ("MaskedPaths", "ReadonlyPaths") and value is not None)), f"HostConfig.{key} is not allowed")
        refuse(host.get("IpcMode") not in (None, "", "private", "none"), "a host namespace")
        refuse(host.get("CgroupnsMode") not in (None, "", "private"), "a host namespace")
        refuse(host.get("Runtime") not in (None, "", "runc", "nvidia"), "another runtime")
        refuse(not set(host.get("Sysctls") or {}) <= {"net.ipv4.ip_forward"}, "kernel settings")
        refuse(not set(host.get("SecurityOpt") or []) <= set(NO_PRIVILEGES), "another security option")
        refuse(not {str(item).removeprefix("CAP_") for item in host.get("CapAdd") or []} <= HELPER_CAPABILITIES,
               "an added capability")
        refuse(only(host.get("LogConfig") or {}, LOG_KEYS, "LogConfig").get("Type") not in (None, "", "json-file", "local", "none"),
               "another log driver")
        self.check_network_mode(host.get("NetworkMode"))
        endpoints = only(spec.get("NetworkingConfig") or {}, {"EndpointsConfig"}, "NetworkingConfig").get("EndpointsConfig") or {}
        for name in endpoints:
            self.check_network_mode(name)
        for device in host.get("Devices") or []:
            refuse(only(device, DEVICE_KEYS, "Device").get("PathOnHost") not in DEVICES, "a device other than the GPU")
        for request in host.get("DeviceRequests") or []:
            refuse(only(request, GPU_KEYS, "DeviceRequest").get("Driver") not in (None, "", "nvidia") or request.get("Capabilities") != [["gpu"]]
                   or not empty(request.get("Options")), "a device other than the GPU")
        mounts = [self.parse_bind(bind) for bind in host.get("Binds") or []]
        mounts += [only(mount, MOUNT_KEYS, "Mount") for mount in host.get("Mounts") or []]
        if any(mount.get("Source") in SOCKETS for mount in mounts):
            self.check_proxy(spec, host, mounts)
            return
        for mount in mounts:
            self.check_mount(mount)

    def check_image(self, image, inspect) -> None:
        if isinstance(image, str) and self.own_image(image):
            return
        info = inspect(f"/images/{image}/json") if isinstance(image, str) and re.fullmatch(
            r"(?:sha256:)?[0-9a-f]{12,64}", image) else None
        refuse(info is None or not (any(self.own_image(tag) for tag in info.get("RepoTags") or ())
                                    or labels_of(info).get(COMPOSE_PROJECT) == self.namespace),
               f"the image {str(image)[:80]} is not one of {self.namespace}")

    def check_network_mode(self, name) -> None:
        refuse(name not in (None, "", "none", "default", "bridge") and name not in self.networks,
               f"the network {str(name)[:80]!r} is not one of {self.namespace}")

    # SOURCE:TARGET[:OPTIONS] of docker run --volume and of Compose.
    @staticmethod
    def parse_bind(bind) -> dict:
        parts = bind.split(":") if isinstance(bind, str) else []
        refuse(len(parts) not in (2, 3), f"the bind {str(bind)[:80]!r} cannot be read")
        options = set(parts[2].split(",")) if len(parts) == 3 else set()
        refuse(not options <= {"ro", "rw", "z", "Z", "nocopy", "rprivate", "volume-nocopy"}, "another bind option")
        return {"Type": "bind" if parts[0].startswith("/") else "volume", "Source": parts[0], "Target": parts[1],
                "ReadOnly": "ro" in options}

    def check_mount(self, mount) -> None:
        kind, source = mount.get("Type"), mount.get("Source")
        refuse(kind not in ("volume", "bind", "tmpfs"), f"a mount of type {str(kind)[:20]!r}")
        if kind == "tmpfs":
            return
        if kind == "volume":
            options = only(mount.get("VolumeOptions") or {}, VOLUME_KEYS, "VolumeOptions")
            plain_subpath(options)
            # A volume that Docker would create for the mount takes its driver from here.
            refuse(not empty(options.get("DriverConfig")), "the storage of a volume")
            refuse(source not in self.volumes, f"the volume {str(source)[:80]!r} is not one of {self.namespace}")
            return
        propagation = only(mount.get("BindOptions") or {}, BIND_KEYS, "BindOptions").get("Propagation")
        refuse(propagation not in (None, "", "private", "rprivate"), "a shared mount")
        if source in self.files and mount.get("ReadOnly") is True:
            return
        self.check_path(source, write=mount.get("ReadOnly") is not True)

    def check_path(self, path, *, write: bool = False) -> None:
        refuse(not isinstance(path, str) or "\0" in path or os.path.normpath(path) != path
               or not any(path == folder or path.startswith(folder + "/") for folder in self.folders),
               f"the host path {str(path)[:120]!r} is outside the folders of {self.namespace}. After a change of a folder "
               "setting, run 'loaf run luntu' on the host")
        # A link in a folder that the guard writes must not lead out of the folders.
        real = os.path.realpath(path)
        roots = [os.path.realpath(folder) for folder in self.folders]
        refuse(not os.path.lexists(path) or not any(real == root or real.startswith(root + "/") for root in roots),
               f"the host path {path[:120]!r} is missing or leads out of the folders of {self.namespace}")
        kept = [os.path.realpath(folder) for folder in self.writable]
        refuse(write and not any(real == root or real.startswith(root + "/") for root in kept),
               f"the host path {path[:120]!r} is mounted read-only")

    # The socket itself goes only to the proxy of the runner or the terminal server, exactly as compose.yml starts it.
    def check_proxy(self, spec: dict, host: dict, mounts: list) -> None:
        command = spec.get("Cmd") or []
        client = command[-1] if command[:4] == ["python3", "-m", "loaf.dockerproxy", "--client"] and len(command) == 5 else ""
        volume = {"runner": RUNNER_SOCKET_VOLUME, "terminal": TERMINAL_SOCKET_VOLUME}.get(client)
        refuse(volume is None, "only a socket proxy gets the Docker socket, and the host's loaf starts the command guard's own: "
                               "run 'loaf run luntu' there")
        refuse(spec.get("Image") != f"loaf/luntu:{self.tag}" or not empty(spec.get("Entrypoint"))
               or spec.get("User") != "0:1000" or host.get("NetworkMode") != "none" or host.get("ReadonlyRootfs") is not True
               or host.get("CapDrop") != ["ALL"] or not empty(host.get("CapAdd")) or not empty(host.get("Devices"))
               or not set(host.get("SecurityOpt") or []) & set(NO_PRIVILEGES) or not empty(host.get("Tmpfs")),
               "a socket proxy runs exactly as compose.yml describes it")
        # What runs in the container, or where Python looks for its modules, is code beside the socket.
        for where, value, known in (("body", spec, PROXY_KEYS), ("HostConfig", host, PROXY_HOST_KEYS)):
            for key, item in value.items():
                refuse(key not in known and not empty(item), f"{where}.{key} is not part of a socket proxy")
        refuse(spec.get("WorkingDir") != PROXY_FOLDER, f"a socket proxy runs in {PROXY_FOLDER}")
        test = (spec.get("Healthcheck") or {}).get("Test")
        refuse(test not in (None, [], ["CMD", "python3", "-m", "loaf.dockerproxy", "--ping"]),
               "the health check of a socket proxy only pings")
        for mount in mounts:
            socket = mount.get("Source") == UPSTREAM and mount.get("Target") == UPSTREAM
            own = (mount.get("Type") == "volume" and mount.get("Source") == f"{self.namespace}-{volume}"
                   and mount.get("Target") == os.path.dirname(LISTEN))
            sources = (client == "runner" and bool(self.sources) and mount.get("Source") == mount.get("Target") == self.sources
                       and mount.get("ReadOnly") is True)
            refuse(not (socket or own or sources), "a socket proxy has no other mount")
        self.check_proxy_env(client, dict(item.partition("=")[::2] for item in spec.get("Env") or []))

    # The values that decide what the proxy allows are the ones that this proxy knows from the host.
    def check_proxy_env(self, client: str, env: dict) -> None:
        for name in env:
            refuse(not PROXY_ENV.fullmatch(name), f"the variable {name[:60]} is not part of a socket proxy")
        ns, value = self.namespace, env.get
        fixed = {"LOAF_NAMESPACE": {ns}, "LOAF_DOCKER_PROXY_SOCKET": {LISTEN}, "LOAF_LUNTU_DOCKER_SOCKET": {LISTEN},
                 "LOAF_LUNTU_WORKER_IMAGE": {f"loaf/swift:{self.tag}"}, "LOAF_LUNTU_PREPARE_IMAGE": {f"loaf/dataprep:{self.tag}"},
                 "LOAF_LUNTU_MODELS_VOLUME": {f"{ns}-models-research"}, "LOAF_LUNTU_TRAINING_VOLUME": {f"{ns}-models-training"},
                 "LOAF_LUNTU_DATASETS_VOLUME": {f"{ns}-research-datasets"}, "LOAF_LUNTU_LLM_NETWORK": {f"{ns}_research-llm"},
                 "LOAF_RESEARCH_ONLINE_NETWORK": {f"{ns}_research-online"}, "LOAF_LUNTU_SOURCES_HOST": {self.sources},
                 "LOAF_TERMINAL_IMAGE": {f"loaf/open-terminal:{self.tag}"}, "LOAF_TERMINAL_VOLUME_DRIVER": {self.volume_driver},
                 "LOAF_LUNTU_WORKERS_DIR": set(), "LOAF_LUNTU_WORKER_MEMORY": set(), "LOAF_LUNTU_WORKER_CPUS": set()}
        for name, allowed in fixed.items():
            refuse(value(name) not in {None, ""} | allowed, f"{name} of a socket proxy differs from the last start on the host. "
                                                            "Run 'loaf run luntu' there")
        refuse(value("LOAF_NAMESPACE") != ns, "a socket proxy serves its own deployment")
        if client == "terminal":
            for name in ("LOAF_TERMINAL_CPUS", "LOAF_TERMINAL_MEMORY_MIB"):
                refuse(not re.fullmatch(r"[1-9][0-9]{0,7}", value(name) or ""), f"{name} of a socket proxy must be a limit")
            refuse(json.loads(value("LOAF_TERMINAL_VOLUME_OPTIONS") or "{}") != self.volume_options,
                   "the storage of the terminal user folders differs from the last start on the host. Run 'loaf run luntu' there")
            for name in ("LOAF_TERMINAL_APT_SOURCE_FILE", "LOAF_TERMINAL_APT_REPOSITORY_FILE", "LOAF_TERMINAL_APT_REPOSITORY_DIR"):
                if value(name):
                    self.check_path(value(name))


# Docker's command line writes filters as {"label": {"x": true}}, its API also takes lists.
def normal_filters(query: dict) -> str:
    try:
        filters = json.loads(query.get("filters", ["{}"])[0])
        return json.dumps({key: list(value) for key, value in filters.items()})
    except (ValueError, TypeError, AttributeError):
        raise Refused("the filters cannot be read") from None
