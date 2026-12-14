"""Route one Open Terminal connection to a Docker container per chat and per account draft."""

import asyncio
from contextlib import asynccontextmanager, closing, suppress
from dataclasses import dataclass, field
import hashlib
import ipaddress
import json
import logging
import os
from pathlib import Path
import re
import secrets
import signal
import sqlite3
from time import monotonic
import unicodedata
from urllib.parse import quote

from aiohttp import ClientError, ClientSession, ClientTimeout, DummyCookieJar, TraceConfig, UnixConnector, WSMsgType, web
from multidict import MultiDict
from yarl import URL


# This module runs in the terminal-server container and drives Docker over its socket.
LOG = logging.getLogger(__name__)
# Ownership is persisted in Docker labels.
PROJECT = "loaf.terminal.project"
OWNER = "loaf.terminal.workspace"
CHAT_ID = "loaf.terminal.chat-id"
CHAT_OWNER = "loaf.terminal.chat-owner"
# The configuration a chat container was created with: runtime mounts, local repository and network access.
REVISION = "loaf.terminal.revision"
USERS = "loaf.terminal.users"
CONNECTED = "loaf.terminal.connected"
HELPER = "loaf.terminal.helper"
# The Docker Engine API version this provisioner is written for: the oldest supported Engine, 26, implements it. Without
# a version in the path, an Engine would answer with its newest API instead.
DOCKER_API = "http://docker/v1.45"
NETWORK_MODES = ("isolated", "host", "local")
HOST_ALIAS = "host.docker.internal"
APT_REPOSITORY = "/run/loaf-apt/repository"
# Commands run as root, or as the account's user with sudo for APT. These are the capabilities apt, dpkg and sudo
# need; the runner also needs SETUID and SETGID to drop to the account's user.
ROOT_CAPABILITIES = ("CHOWN", "DAC_OVERRIDE", "FOWNER", "FSETID", "KILL", "SETGID", "SETUID", "SETFCAP", "AUDIT_WRITE")
# A workspace bridge holds its chat container, the provisioner and, unless it is isolated, the host's gateway address.
WORKSPACE_PREFIX = 29
GATEWAY = "com.docker.network.bridge.gateway_mode_ipv4"
INHIBIT_IPV4 = "com.docker.network.bridge.inhibit_ipv4"
BRIDGE_NAME = "com.docker.network.bridge.name"
# Chat containers on a shared access bridge cannot reach each other.
INTER_CONTAINER = "com.docker.network.bridge.enable_icc"

# Container-local secrets and the read-only Open WebUI database.
KEY_FILE = Path("/run/secrets/terminal-server-key")
CHAT_DB = Path("/var/lib/loaf-webui/webui.db")
# APT files of [terminal_server] settings have reserved names.
APT_SOURCES = "/etc/apt/sources.list.d"
SETTING_SOURCES = ("apt_source_file.", "apt_repository_dir.")
REPOSITORY_SOURCE = APT_SOURCES + "/apt_repository_dir.list"

# Workspace paths inside chat containers and the shared user volume.
WORKSPACE_ROOT = "/home"
WORKSPACE_HOME = "/home/user"
CHAT_HOME = "/home/chat"

# Pre-seeded folder-history records let Open WebUI offer the two known homes.
WORKING_DIRECTORY_RECORDS = {
    hashlib.sha256(path.encode()).hexdigest() + ".json": json.dumps({"path": path})
    for path in (WORKSPACE_HOME, CHAT_HOME)
}
FOLDER_HISTORY_MAX_BYTES = 1024 * 1024
NON_SAVED_PREFIXES = ("temporary:", "local:", "channel:")
PORT = 8000
PROXY_ROOTS = {"api", "events", "execute", "files", "git", "info", "skills", "system"}

# The reduced palette exposes only the tools needed to run commands and inspect files.
REDUCED_MODEL_TOOLS = {
    "/execute": "post",
    "/execute/{process_id}/status": "get",
    "/files/display": "get",
    "/api/terminals/user/output": "get",
    "/api/terminals/user/input": "post",
}
REQUEST_HEADERS = ("Accept", "Content-Type", "If-Modified-Since", "If-None-Match", "Range", "X-Session-Id")
RESPONSE_HEADERS = (
    "Accept-Ranges", "Cache-Control", "Content-Disposition", "Content-Encoding", "Content-Length",
    "Content-Range", "Content-Type", "ETag", "Last-Modified",
)

# Workspace keys are SHA-256 hex strings; labels carry them verbatim.
WORKSPACE_KEY = re.compile(r"[0-9a-f]{64}")
# Open WebUI's terminal proxy gives a request 300 seconds; the default wait leaves time for the rest.
COMMAND_WAIT_MAX = 240
PROCESS_STATUS = re.compile(r"/execute/[^/]+/status")
# Responses of these types are passive in a browser. Every other type gets a sandbox policy, so that a workspace file
# such as XML with XHTML scripts cannot run in Open WebUI's origin.
PASSIVE_TYPES = {
    "application/json", "application/octet-stream", "application/pdf", "text/csv", "text/markdown", "text/plain",
    "image/avif", "image/bmp", "image/gif", "image/jpeg", "image/png", "image/webp",
}
PASSIVE_PREFIXES = ("audio/", "video/")
SANDBOX_POLICY = "sandbox; default-src 'none'"
# The account's user in chat containers without root; the image's own account has this name and UID.
DEFAULT_ACCOUNT_USER = "user"
ACCOUNT_USER = re.compile(r"[a-z_][a-z0-9_-]{0,31}")
# Hourly: the user folders of deleted Open WebUI accounts need a helper container to list.
ACCOUNT_SWEEP_SECONDS = 3600


# A Docker API status code, with the operation that failed but no private body.
class DockerError(RuntimeError):
    # Keep the status and a body-free operation name for logging.
    def __init__(self, status, operation):
        super().__init__(f"Docker {operation} returned HTTP {status}")
        self.status = status


# Thin async wrapper around Docker's HTTP API over the mounted socket.
class Docker:

    # Keep the shared aiohttp session; every call gets its own timeout.
    def __init__(self, session):
        self.session = session

    # Call Docker, treating 304 and optional 404 as success and hiding error bodies.
    async def call(self, method, path, *, body=None, params=None, missing=False, timeout=None, text=False):
        options = {} if timeout is None else {"timeout": ClientTimeout(total=timeout)}

        async with self.session.request(method, DOCKER_API + path, json=body, params=params, **options) as response:
            if response.status == 404 and missing:
                return None

            # Starting a running or stopping a stopped container changes nothing.
            if response.status == 304:
                return None

            if response.status >= 300:
                # Docker's error body can contain private configuration.
                parts = path.split("/")
                operation = f"{method} {parts[1]}" + (f" {parts[-1]}" if len(parts) > 3 else "")
                raise DockerError(response.status, operation)

            if text:
                return (await response.content.read(8192)).decode(errors="replace").strip()

            payload = await response.read()
            if payload:
                return json.loads(payload)


# Look up saved chats and accounts in the read-only SQLite mount.
class Chats:
    """Look up saved chats in the deployment's read-only SQLite mount."""

    # Open the chat database read-only; it is written by Open WebUI.
    def __init__(self, path):
        self.uri = path.as_uri() + "?mode=ro"

    # Return the account id of each existing chat, asynchronously.
    async def owners(self, chat_ids):
        return await asyncio.to_thread(self.read_owners, chat_ids)

    # Read chat owners in one transaction so a deleted chat is simply absent.
    def read_owners(self, chat_ids):
        with closing(sqlite3.connect(self.uri, uri=True, timeout=1)) as database:
            database.execute("BEGIN")
            owners = {}

            for chat in chat_ids:
                row = database.execute("SELECT user_id FROM chat WHERE id = ?", (chat,)).fetchone()
                if row is not None:
                    owners[chat] = row[0]

            return owners

    # The workspace keys of every account, or None while WebUI has none.
    async def accounts(self):
        """The workspace keys of every Open WebUI account, or None while WebUI has none."""
        return await asyncio.to_thread(self.read_accounts)

    # Read account ids once and hash them into workspace keys.
    def read_accounts(self):
        with closing(sqlite3.connect(self.uri, uri=True, timeout=1)) as database:
            identities = [row[0] for row in database.execute("SELECT id FROM user")]

        return {account_key(identity) for identity in identities} if identities else None

    # Return the Linux account name for an Open WebUI user, with a safe default.
    async def account_name(self, user):
        try:
            return await asyncio.to_thread(self.read_account_name, user)
        except sqlite3.Error:
            return DEFAULT_ACCOUNT_USER

    # Read the account row and derive a Linux name from it.
    def read_account_name(self, user):
        with closing(sqlite3.connect(self.uri, uri=True, timeout=1)) as database:
            row = database.execute("SELECT username, name, email FROM user WHERE id = ?", (user,)).fetchone()
        return linux_user_name(*(row or ()))


# Normalize an Open WebUI name or email into a valid Linux account name.
def linux_user_name(*candidates):
    """A Linux account name from the Open WebUI username, display name or email, else the image's user."""
    for candidate in candidates:
        if not isinstance(candidate, str) or not candidate.strip():
            continue
        text = unicodedata.normalize("NFKD", candidate.split("@", 1)[0]).encode("ascii", "ignore").decode().lower()
        name = re.sub(r"[^a-z0-9_-]+", "-", text).strip("-_")
        name = re.sub(r"^[^a-z_]+", "", name)[:32].rstrip("-")
        if ACCOUNT_USER.fullmatch(name):
            return name

    return DEFAULT_ACCOUNT_USER


# A chat gets its own workspace key; drafts share the account key.
def workspace_key(owner_key, session):
    return hashlib.sha256(f"{owner_key}/{session}".encode()).hexdigest() if session else owner_key


# Hash an account id into the key used for its shared folder.
def account_key(user):
    return hashlib.sha256(user.encode()).hexdigest()


# A saved chat's workspace key combines the account and the chat session.
def account_workspace_key(user, session):
    return workspace_key(account_key(user), session)


# Sessions are short, printable identifiers so they can be labels and headers.
def valid_session(value):
    return isinstance(value, str) and re.fullmatch(r"[!-~]{1,128}", value) is not None


# Temporary chats have no saved database row and vanish with their workspace.
def saved_chat(session):
    return bool(session) and not session.startswith(NON_SAVED_PREFIXES)


# A chat container's owner label is the account key; drafts fall back to the request key.
def container_owner(key, container):
    """The account's workspace key: a chat container's owner label, or the key of an account's draft."""
    return (container["Config"]["Labels"] or {}).get(CHAT_OWNER) or key


# Docker log streams are framed; strip the eight-byte frame headers.
def demultiplex(payload):
    """The text of Docker's multiplexed log stream of a container without a TTY."""
    output = bytearray()

    while len(payload) >= 8:
        size = int.from_bytes(payload[4:8], "big")
        output += payload[8:8 + size]
        payload = payload[8 + size:]

    return output.decode(errors="replace")


# Older images used a different runner path and need explicit migration.
def legacy_runner(container):
    return "/run/loaf-terminal/runner.py" in (container["Config"].get("Entrypoint") or ())


# Validated limits and container settings, built once from the environment.
@dataclass(frozen=True)
class Policy:
    project: str
    cpus: int
    memory_mib: int
    maximum: int
    idle_seconds: int
    command_seconds: int
    volume_driver: str
    volume_options: dict
    network: str = "local"
    bridge_options: dict[str, str] = field(default_factory=lambda: {GATEWAY: "isolated"})
    # Seconds that run_command and get_process_status wait for a command when the call names no wait.
    command_wait: int = 0
    apt_keep_default_sources: bool = False
    tool_palette: str = "standard"
    # Running containers of one account; the total is maximum.
    per_account: int = 3
    # Whether commands run as root; otherwise as the account's user with sudo for APT.
    root: bool = False
    # Every workspace's bridge takes its own small part of this range, so Docker's address pools do not limit their number.
    subnet: ipaddress.IPv4Network = ipaddress.IPv4Network("198.19.0.0/20")

    # Parse and validate the terminal server's Compose settings.
    @classmethod
    def load(cls, project, env, *, bridge_options):
        numbers = [
            int(env["LOAF_TERMINAL_" + name]) for name in
            ("CPUS", "MEMORY_MIB", "MAX_WORKSPACES", "IDLE_SECONDS", "COMMAND_SECONDS")
        ]
        if min(numbers) < 1:
            raise ValueError("Terminal server limits must be positive.")

        command_wait = int(env.get("LOAF_TERMINAL_COMMAND_WAIT_SECONDS") or 0)
        if not 0 <= command_wait <= COMMAND_WAIT_MAX:
            raise ValueError(f"The command wait must be 0 to {COMMAND_WAIT_MAX} seconds.")

        options = json.loads(env.get("LOAF_TERMINAL_VOLUME_OPTIONS") or "{}")
        if not isinstance(options, dict) or any(not isinstance(value, str) for value in options.values()):
            raise ValueError("Terminal server volume options must be an object of strings.")

        network = env.get("LOAF_TERMINAL_NETWORK") or "local"
        if network not in NETWORK_MODES:
            raise ValueError("The terminal server network must be isolated, host or local.")

        keep_default_sources = env.get("LOAF_TERMINAL_APT_KEEP_DEFAULT_SOURCES", "false").lower()
        if keep_default_sources not in ("true", "false"):
            raise ValueError("LOAF_TERMINAL_APT_KEEP_DEFAULT_SOURCES must be true or false.")

        tool_palette = env.get("LOAF_TERMINAL_TOOL_PALETTE", "standard")
        if tool_palette not in ("standard", "reduced"):
            raise ValueError("LOAF_TERMINAL_TOOL_PALETTE must be standard or reduced.")

        per_account = int(env.get("LOAF_TERMINAL_MAX_WORKSPACES_PER_ACCOUNT") or 3)
        if per_account < 1:
            raise ValueError("Terminal server limits must be positive.")

        root = env.get("LOAF_TERMINAL_ROOT", "false").lower()
        if root not in ("true", "false"):
            raise ValueError("LOAF_TERMINAL_ROOT must be true or false.")

        subnet = ipaddress.IPv4Network(env.get("LOAF_TERMINAL_SUBNET") or "198.19.0.0/20")

        return cls(project, *numbers, env["LOAF_TERMINAL_VOLUME_DRIVER"], options, network=network,
                   bridge_options=bridge_options, command_wait=command_wait,
                   apt_keep_default_sources=keep_default_sources == "true", tool_palette=tool_palette,
                   per_account=per_account, root=root == "true", subnet=subnet)

    # Only local networks allow outbound traffic through the access bridge.
    @property
    def outbound(self):
        return self.network == "local"

    # Prefix every asset with the Compose project, so deployments can coexist.
    def asset_name(self, key):
        """Containers, networks and the user volume start with the deployment's Compose project."""
        return f"{self.project}-terminal-{key}"

    # Labels identify a workspace's container, network and ownership.
    def labels(self, key):
        return {PROJECT: self.project, OWNER: key}

    # The one volume that holds every account's folder.
    @property
    def users_volume(self):
        return f"{self.project}-terminals"

    # Labels mark the shared user volume as this deployment's.
    @property
    def users_labels(self):
        return {PROJECT: self.project, USERS: "true"}

    # The bridge that gives chat containers outbound access, if any.
    @property
    def access_network(self):
        if self.network == "host":
            return self.asset_name("host")
        return self.asset_name("connected") if self.outbound else None

    # Labels mark the access bridge as this deployment's.
    @property
    def access_labels(self):
        return {PROJECT: self.project, CONNECTED: "true"}

    # The parts of the range that can hold the access bridge with every running container, from the range's end, so
    # that they stay clear of the workspace bridges.
    def access_subnets(self):
        prefix = 32 - (self.maximum + 2).bit_length()
        if prefix <= self.subnet.prefixlen:
            raise ValueError(f"[terminal_server] subnet {self.subnet} is too small for max_workspaces.")

        return reversed(list(self.subnet.subnets(new_prefix=prefix)))

    # Labels record ownership, revision and, for chats, the chat and account.
    def container_labels(self, key, owner_key, session, revision):
        labels = {**self.labels(key), REVISION: revision}
        if session:
            labels.update({CHAT_ID: session, CHAT_OWNER: owner_key})
        return labels

    # Recognize an owned container by labels and name, and validate its chat linkage.
    def container_identity(self, labels, names):
        """Return the workspace key and chat of a container this deployment owns, or None."""
        key = labels.get(OWNER, "")

        if labels.get(PROJECT) != self.project or not WORKSPACE_KEY.fullmatch(key):
            return None
        if "/" + self.asset_name(key) not in names:
            return None

        session, owner_key = labels.get(CHAT_ID, ""), labels.get(CHAT_OWNER, "")
        if session and not (valid_session(session) and WORKSPACE_KEY.fullmatch(owner_key)
                            and workspace_key(owner_key, session) == key):
            return None

        return key, session

    # Only a network with exactly its workspace labels and name is ours to remove.
    def network_owned(self, labels, name):
        key = labels.get(OWNER, "")
        return bool(WORKSPACE_KEY.fullmatch(key)) and labels == self.labels(key) and name == self.asset_name(key)


# A running workspace's endpoint and credential, with its last lease state.
@dataclass
class Workspace:
    container: str
    network: str
    address: str
    credential: str
    active: int = 0
    used: float = 0
    # The working directory as last applied to this container.
    directory: str | None = None
    # The Open WebUI account and chat of the last lease; unknown for a container recovered after a restart.
    user: str | None = None
    session: str = ""
    # The workspace key of the account that owns the container.
    owner_key: str = ""

    # Build the runner URL for this container's internal address.
    def url(self, path, query=None):
        return URL.build(scheme="http", host=self.address, port=PORT, path=path, query=query)

    # Forward only safe request headers and add the user and credential headers.
    def headers(self, user, headers):
        forwarded = {name: headers[name] for name in REQUEST_HEADERS if name in headers}
        return {**forwarded, "X-User-Id": user, "Authorization": "Bearer " + self.credential}


# One container per chat and one per account draft, kept while the chat exists.
class Workspaces:
    """One container per chat and one per account draft, kept while the chat exists.

    A container's own filesystem holds /home/chat and the packages installed with apt. /home/user is the
    account's folder in the shared user volume. Idle containers stop and give up their network.
    """

    # Set up the shared volume, networks and in-memory workspace indexes.
    def __init__(self, policy, docker, client, provisioner, image_id, chats, *, apt_mounts=(),
                 repository=None, configured_apt_source=False):
        self.policy = policy
        self.docker = docker
        self.client = client
        self.provisioner = provisioner
        self.image_id = image_id
        self.chats = chats
        self.apt_mounts = apt_mounts
        self.repository = repository
        self.host_gateway = None
        self.package_source = (repository is not None or (policy.outbound and policy.apt_keep_default_sources)
                               or (policy.network != "isolated" and configured_apt_source))
        self.command_wait = policy.command_wait
        self.tool_palette = policy.tool_palette
        self.root = policy.root
        # Running containers by workspace key. Each occupies one of the policy's slots.
        self.active = {}
        # Temporary chats by key with their last use. Their containers end when idle and at shutdown.
        self.temporary = {}
        # The working directory selected for each workspace.
        self.directories = {}
        # Accounts whose folder exists in the user volume.
        self.user_folders = set()
        self.lock = asyncio.Lock()

    # The revision invalidates containers when mounts, network or privileges change.
    @property
    def revision(self):
        apt_revision = None
        if self.apt_mounts:
            apt_revision = hashlib.sha256(json.dumps(self.apt_mounts).encode()).hexdigest()

        mounted = [apt_revision, self.repository, self.policy.network]
        if not self.policy.root:
            # Containers of the other mode run with other privileges, so a mode change replaces them.
            mounted.append("account-user")
        if self.host_gateway:
            mounted.append(self.host_gateway)

        return hashlib.sha256(json.dumps(mounted).encode()).hexdigest()

    # Count how many running workspaces an account owns.
    def account_slots(self, owner_key):
        return sum(workspace.owner_key == owner_key for workspace in self.active.values())

    # A workspace fits if it exists or if both global and per-account slots remain.
    def has_slot(self, key, owner_key):
        return key in self.active or (len(self.active) < self.policy.maximum
                                      and self.account_slots(owner_key) < self.policy.per_account)

    # List this deployment's containers that pass ownership validation.
    async def owned_containers(self):
        filters = json.dumps({"label": [f"{PROJECT}={self.policy.project}"]})
        records = await self.docker.call("GET", "/containers/json", params={"all": "true", "filters": filters})

        owned = []
        for record in records:
            identity = self.policy.container_identity(record["Labels"] or {}, record["Names"])
            if identity is not None:
                owned.append((*identity, record["Id"]))

        return owned

    # Reconcile owned containers and networks after a restart.
    async def initialize(self):
        await self.ensure_users_volume()
        if self.policy.access_network:
            await self.ensure_access_network()

        helpers = json.dumps({"label": [f"{HELPER}={self.policy.project}"]})
        for record in await self.docker.call("GET", "/containers/json", params={"all": "true", "filters": helpers}):
            await self.docker.call("DELETE", f"/containers/{record['Id']}", params={"force": "true"}, missing=True)

        for key, session, container_id in await self.owned_containers():
            container = await self.docker.call("GET", f"/containers/{container_id}/json")
            temporary = bool(session) and not saved_chat(session)
            if not temporary and legacy_runner(container):
                # Keep the writable layer available to the administrator during the image transition.
                await self.park(key, container_id)
                LOG.warning("Preserved older terminal workspace %s. See 'loaf docs upgrade'.",
                            self.policy.asset_name(key))
            elif temporary or container["Config"]["Labels"].get(REVISION) != self.revision:
                # Temporary chats end with the provisioner. Changed mounts or network access need a new container.
                await self.remove(container_id, key)
            elif container["State"]["Running"] and self.has_slot(key, container_owner(key, container)):
                self.active[key] = await self.recover(key, container)
            else:
                await self.park(key, container_id)

        filters = json.dumps({"label": [f"{PROJECT}={self.policy.project}"]})
        for network in await self.docker.call("GET", "/networks", params={"filters": filters}):
            labels = network["Labels"] or {}
            if self.policy.network_owned(labels, network["Name"]) and labels[OWNER] not in self.active:
                await self.remove_network(labels[OWNER])

    # Create the shared user volume and verify its ownership and storage policy.
    async def ensure_users_volume(self):
        volume = await self.docker.call("POST", "/volumes/create", body={
            "Name": self.policy.users_volume, "Labels": self.policy.users_labels,
            "Driver": self.policy.volume_driver, "DriverOpts": self.policy.volume_options,
        })

        if (volume["Labels"] != self.policy.users_labels or volume["Driver"] != self.policy.volume_driver
                or (volume["Options"] or {}) != self.policy.volume_options):
            raise RuntimeError("Terminal user volume ownership or storage policy mismatch")

    # Create or verify the access bridge that chat containers share.
    async def ensure_access_network(self):
        name, labels = self.policy.access_network, self.policy.access_labels
        internal = self.policy.network == "host"
        network = await self.docker.call("GET", f"/networks/{name}", missing=True)

        if network is None:
            await self.create_network(self.policy.access_subnets(), {
                "Name": name, "Driver": "bridge", "Internal": internal, "EnableIPv6": False, "Labels": labels,
                "Options": {INTER_CONTAINER: "false"},
            })
            network = await self.docker.call("GET", f"/networks/{name}")

        options = network["Options"] or {}

        if (network["Labels"] != labels or network["Driver"] != "bridge" or network["Internal"] != internal
                or network["EnableIPv6"] or options.get(INTER_CONTAINER) != "false"):
            raise RuntimeError("Terminal access network ownership or isolation mismatch")

        # Host networking needs the Docker host's IPv4 gateway exposed as an alias.
        if internal:
            if options.get(GATEWAY, "nat") != "nat" or options.get(INHIBIT_IPV4) == "true":
                raise RuntimeError("The terminal host network needs an IPv4 gateway on the Docker host.")
            gateway = next((entry.get("Gateway") for entry in network["IPAM"]["Config"] if entry.get("Gateway")), None)
            self.host_gateway = str(ipaddress.IPv4Address(gateway))

    # Create the account's folder in the user volume with a throwaway container.
    async def ensure_user_folder(self, owner_key):
        if owner_key in self.user_folders:
            return

        # Docker refuses a missing volume subpath, so a short-lived container creates the account's folder.
        created = await self.docker.call("POST", "/containers/create", params={
            "name": self.policy.asset_name(owner_key) + "-folder",
        }, body={
            "Image": self.image_id, "User": "0:0", "Labels": {HELPER: self.policy.project},
            "Entrypoint": ["install", "-d", "-m", "0700", f"/users/{owner_key}"], "Cmd": [],
            "Healthcheck": {"Test": ["NONE"]},
            "HostConfig": {
                "NetworkMode": "none", "CapDrop": ["ALL"], "SecurityOpt": ["no-new-privileges:true"], "PidsLimit": 16,
                "Mounts": [{"Type": "volume", "Source": self.policy.users_volume, "Target": "/users"}],
                "LogConfig": {"Type": "local", "Config": {"max-size": "64k", "max-file": "2"}},
            },
        })
        path = f"/containers/{created['Id']}"

        try:
            await self.docker.call("POST", f"{path}/start")
            result = await self.docker.call("POST", f"{path}/wait", timeout=30)
            if result["StatusCode"]:
                raise RuntimeError("Could not create the account's terminal folder")
        finally:
            await self.docker.call("DELETE", path, params={"force": "true"}, missing=True)

        self.user_folders.add(owner_key)

    # Verify a workspace bridge and attach the provisioner to it.
    async def connect(self, network, labels):
        details = await self.docker.call("GET", f"/networks/{network}")
        if details["Labels"] != labels:
            raise RuntimeError("Workspace network ownership mismatch")

        options = details["Options"] or {}

        if (
            details["Driver"] != "bridge" or not details["Internal"] or details["EnableIPv6"]
            or options.get(BRIDGE_NAME)
            or any(options.get(key) != value for key, value in self.policy.bridge_options.items())
        ):
            raise RuntimeError("Workspace network lacks the required isolation")

        if self.provisioner not in details.get("Containers", {}):
            await self.docker.call("POST", f"/networks/{network}/connect", body={"Container": self.provisioner})

        return details

    # Create the per-workspace internal bridge shared only with the provisioner.
    async def ensure_network(self, key):
        """Create the container's internal API bridge, shared only with the provisioner."""
        name, labels = self.policy.asset_name(key), self.policy.labels(key)
        network = await self.docker.call("GET", f"/networks/{name}", missing=True)

        if network and network["Labels"] != labels:
            raise RuntimeError("Workspace network ownership mismatch")
        if not network:
            await self.create_network(self.policy.subnet.subnets(new_prefix=WORKSPACE_PREFIX), {
                "Name": name, "Driver": "bridge", "Internal": True, "EnableIPv6": False,
                "Options": self.policy.bridge_options, "Labels": labels,
            })

        await self.connect(name, labels)

        return name

    # The subnets that Docker's networks already use, of this and every other deployment.
    async def used_subnets(self):
        networks = await self.docker.call("GET", "/networks")
        configured = [entry.get("Subnet") for network in networks
                      for entry in (network.get("IPAM") or {}).get("Config") or ()]

        return [ipaddress.ip_network(subnet, strict=False) for subnet in configured if subnet]

    # Create a bridge on the first free one of the candidate subnets.
    async def create_network(self, candidates, network):
        used = await self.used_subnets()

        for subnet in candidates:
            if any(subnet.overlaps(other) for other in used if other.version == 4):
                continue

            try:
                # An isolated bridge has no gateway on the host and leaves this address unused.
                await self.docker.call("POST", "/networks/create", body={
                    **network, "IPAM": {"Config": [{"Subnet": str(subnet), "Gateway": str(subnet[1])}]}})
                return
            except DockerError:
                # Another deployment may have taken the subnet since the list; any other failure is real.
                used = await self.used_subnets()
                if not any(subnet.overlaps(other) for other in used if other.version == 4):
                    raise

        raise RuntimeError(f"No free subnet for the terminal server in {self.policy.subnet}")

    # A workspace may also join the shared access bridge.
    def expected_networks(self, network):
        return {network, self.policy.access_network} if self.policy.access_network else {network}

    # Recover a running container's address and credential from Docker.
    def workspace(self, key, container):
        network = self.policy.asset_name(key)
        endpoints = container["NetworkSettings"]["Networks"]

        if set(endpoints) != self.expected_networks(network):
            raise RuntimeError("Workspace is attached to another network")

        credential = next(value.split("=", 1)[1] for value in container["Config"]["Env"]
                          if value.startswith("OPEN_TERMINAL_API_KEY="))

        return Workspace(container["Id"], network, str(ipaddress.IPv4Address(endpoints[network]["IPAddress"])),
                         credential, used=monotonic(), owner_key=container_owner(key, container))

    # Reattach an existing container to its bridge after a provisioner restart.
    async def recover(self, key, container):
        await self.connect(self.policy.asset_name(key), self.policy.labels(key))

        return self.workspace(key, container)

    # Start an existing container or create it on first use.
    async def open(self, key, owner_key, session, user=None):
        """Start the workspace's container, or create it on first use."""
        existing = await self.docker.call("GET", f"/containers/{self.policy.asset_name(key)}/json", missing=True)

        if existing is not None:
            identity = self.policy.container_identity(existing["Config"]["Labels"] or {}, [existing["Name"]])
            if identity != (key, session):
                raise RuntimeError("Workspace container ownership mismatch")
            if legacy_runner(existing):
                raise web.HTTPServiceUnavailable(text="This workspace uses the previous terminal runtime. "
                                                      "Ask the administrator to migrate it using 'loaf docs upgrade'.")
            if existing["Config"]["Labels"].get(REVISION) == self.revision:
                return await self.resume(key, existing)
            await self.remove(existing["Id"], key)

        if session and not saved_chat(session):
            self.temporary[key] = monotonic()

        return await self.create(key, owner_key, session, user)

    # Reconnect and start a stopped container, then rebuild its workspace view.
    async def resume(self, key, container):
        network = await self.ensure_network(key)

        if network not in container["NetworkSettings"]["Networks"]:
            await self.docker.call("POST", f"/networks/{network}/connect", body={"Container": container["Id"]})
        await self.docker.call("POST", f"/containers/{container['Id']}/start")

        return self.workspace(key, await self.docker.call("GET", f"/containers/{container['Id']}/json"))

    # Create a container, its networks and folder, cleaning up on any failure.
    async def create(self, key, owner_key, session, user=None):
        await self.ensure_user_folder(owner_key)
        account = None if self.policy.root else await self.chats.account_name(user) if user else DEFAULT_ACCOUNT_USER

        container = None

        try:
            network = await self.ensure_network(key)
            labels = self.policy.container_labels(key, owner_key, session, self.revision)
            created = await self.docker.call(
                "POST", "/containers/create", params={"name": network},
                body=self.container_spec(network, labels, secrets.token_urlsafe(32), owner_key, session, account),
            )

            container = created["Id"]

            if self.policy.access_network:
                await self.docker.call("POST", f"/networks/{self.policy.access_network}/connect",
                                       body={"Container": container})

            await self.docker.call("POST", f"/containers/{container}/start")

            return self.workspace(key, await self.docker.call("GET", f"/containers/{container}/json"))
        except (Exception, asyncio.CancelledError):
            await self.remove(container, key)
            raise

    # Describe the chat container: mounts, isolation, capabilities and environment.
    def container_spec(self, network, labels, credential, owner_key, session, account=None):
        # Only the account's own folder of the shared user volume is visible.
        mounts = [{"Type": "volume", "Source": self.policy.users_volume, "Target": WORKSPACE_HOME,
                   "VolumeOptions": {"Subpath": owner_key}}]
        mounts.extend(self.apt_mounts)
        if self.repository:
            mounts.append({"Type": "bind", "Source": self.repository, "Target": APT_REPOSITORY, "ReadOnly": True})

        host = {
            "Init": True, "NetworkMode": network,
            # sudo is setuid, so the account's user can reach APT only without no-new-privileges. The capability
            # set bounds root in either mode.
            "SecurityOpt": ["no-new-privileges:true"] if account is None else [],
            "CapDrop": ["ALL"], "CapAdd": list(ROOT_CAPABILITIES),
            "PidsLimit": 512,
            "NanoCpus": self.policy.cpus * 1_000_000_000,
            "Memory": self.policy.memory_mib * 1024 * 1024,
            "MemorySwap": self.policy.memory_mib * 1024 * 1024,
            # Docker's network flag controls IPv6 allocation. Also suppress kernel link-local addresses.
            "Sysctls": {"net.ipv6.conf.all.disable_ipv6": "1", "net.ipv6.conf.default.disable_ipv6": "1"}
            if Path("/proc/sys/net/ipv6/conf/all/disable_ipv6").is_file() else {},
            "Tmpfs": {"/tmp": "rw,nosuid,nodev,mode=1777,size=256m"}, "Mounts": mounts,
            "LogConfig": {"Type": "local", "Config": {"max-size": "5m", "max-file": "2"}},
        }

        # Containers without outbound access must not inherit a working DNS resolver.
        if not self.policy.outbound:
            host["Dns"] = ["127.0.0.1"]

        # Host mode reaches services on the Docker host through an alias.
        if self.policy.network == "host":
            host["ExtraHosts"] = [f"{HOST_ALIAS}:{self.host_gateway}"]

        return {
            # Open Terminal uses the process working directory as its single-user home. The account's folder keeps
            # dotfiles across chats; lease() starts a chat in /home/chat.
            "Image": self.image_id, "Labels": labels, "User": "0:0", "WorkingDir": WORKSPACE_HOME,
            "Entrypoint": ["/usr/local/bin/python", "/opt/loaf-terminal/runner.py"], "Cmd": [],
            "Env": [
                f"HOME={WORKSPACE_HOME}", f"OPEN_TERMINAL_START_DIR={WORKSPACE_HOME}",
                f"OPEN_TERMINAL_FILE_BROWSER_ROOT={WORKSPACE_ROOT}", "OPEN_TERMINAL_API_KEY=" + credential,
                f"OPEN_TERMINAL_COMMAND_SECONDS={self.policy.command_seconds}",
                "OPEN_TERMINAL_MAX_LOG_SIZE=4194304", "DEBIAN_FRONTEND=noninteractive",
                *([] if account is None else [f"LOAF_TERMINAL_USER={account}"]),
            ],
            "HostConfig": host,
        }

    # Remove a workspace bridge after disconnecting its container and the provisioner.
    async def remove_network(self, key, container=None):
        name = self.policy.asset_name(key)
        details = await self.docker.call("GET", f"/networks/{name}", missing=True)

        if details is None:
            return

        if not self.policy.network_owned(details["Labels"] or {}, name):
            raise RuntimeError("Workspace network ownership mismatch")

        if container:
            # A stopped container keeps its endpoint configuration until it is disconnected.
            with suppress(DockerError):
                await self.docker.call("POST", f"/networks/{name}/disconnect",
                                       body={"Container": container, "Force": True})

        if self.provisioner in details.get("Containers", {}):
            await self.docker.call("POST", f"/networks/{name}/disconnect", body={"Container": self.provisioner})
        await self.docker.call("DELETE", f"/networks/{name}", missing=True)

    # Stop an idle container and free its network while keeping its files.
    async def park(self, key, container):
        """Stop an idle container. Its files and packages stay; its network is freed until the next use."""
        await self.docker.call("POST", f"/containers/{container}/stop", params={"t": "5"}, missing=True, timeout=30)
        await self.remove_network(key, container)

    # Force-remove a container and its network.
    async def remove(self, container, key):
        if container:
            await self.docker.call("DELETE", f"/containers/{container}", params={"force": "true"}, missing=True)
        await self.remove_network(key)

    # Remove a temporary workspace and forget its directory.
    async def discard(self, key, container):
        await self.remove(container, key)
        self.temporary.pop(key, None)
        self.directories.pop(key, None)

    # Refuse a saved chat that does not belong to the requesting account.
    async def check_chat(self, user, session):
        if saved_chat(session) and (await self.chats.owners((session,))).get(session) != user:
            raise web.HTTPNotFound(text="Chat not found.")

    # Remember the working directory chosen for this account and chat.
    def record_directory(self, user, session, workspace, directory):
        self.directories[account_workspace_key(user, session)] = workspace.directory = directory

    # Apply a remembered directory to a running container once.
    async def apply_directory(self, key, workspace, user, session):
        # Open Terminal changes a session's directory only through this request.
        directory = self.directories.get(key)

        if directory is None or workspace.directory == directory:
            return

        workspace.directory = directory

        headers = workspace.headers(user, {"X-Session-Id": session})
        with suppress(ClientError, TimeoutError):
            async with self.client.post(workspace.url("/files/cwd"), headers=headers, json={"path": directory},
                                        timeout=ClientTimeout(total=3), allow_redirects=False):
                pass

    # Lease a workspace for one request, starting or reclaiming containers as needed.
    @asynccontextmanager
    async def lease(self, user, session=""):
        owner_key = account_key(user)
        key = workspace_key(owner_key, session)

        async with self.lock:
            await self.check_chat(user, session)
            workspace = self.active.get(key)
            if workspace is None:
                if not self.has_slot(key, owner_key):
                    # An account at its own limit gives up its least recently used container without running
                    # work at once, so that its draft or another chat can start; otherwise Open WebUI's folder
                    # menu fails with a generic message. Other accounts' containers keep idle_seconds.
                    full = self.account_slots(owner_key) >= self.policy.per_account
                    await self.reclaim_idle(one=True, owner_key=owner_key if full else None,
                                            minimum=0 if full else None)
                if not self.has_slot(key, owner_key):
                    if self.account_slots(owner_key) >= self.policy.per_account:
                        raise web.HTTPServiceUnavailable(
                            text=f"This account already uses {self.policy.per_account} terminal workspaces. "
                                 "Finish or close a chat that uses the terminal, then try again.")
                    raise web.HTTPServiceUnavailable(text="All terminal workspace slots are in use. Try again later.")
                workspace = self.active[key] = await self.open(key, owner_key, session, user)
                if session:
                    # A chat starts in its own folder unless the account selected another one.
                    self.directories.setdefault(key, CHAT_HOME)

            workspace.active += 1
            workspace.user, workspace.session = user, session

        # Wait for a freshly started container's health before serving the request.
        ready = False

        try:
            deadline = monotonic() + 30
            while monotonic() < deadline:
                try:
                    async with self.client.get(workspace.url("/health"), timeout=ClientTimeout(total=1),
                                               allow_redirects=False) as health:
                        if health.status == 200:
                            ready = True
                            break
                except (ClientError, TimeoutError):
                    pass
                await asyncio.sleep(0.25)
            else:
                raise web.HTTPServiceUnavailable(text="Workspace is unavailable. Try again.")
            await self.apply_directory(key, workspace, user, session)
            yield workspace
        finally:
            workspace.active -= 1
            workspace.used = monotonic()
            if key in self.temporary:
                self.temporary[key] = workspace.used

            if not ready and not workspace.active:
                async with self.lock:
                    if not workspace.active and self.active.get(key) is workspace:
                        del self.active[key]
                        await self.park(key, workspace.container)

    # A container is idle when no lease, stream or process holds it.
    async def idle(self, workspace, minimum=None):
        """Whether a container has no request, stream or process, and has been unused for minimum seconds."""
        seconds = self.policy.idle_seconds if minimum is None else minimum

        if workspace.active or monotonic() - workspace.used < seconds:
            return False

        await self.close_terminals(workspace)
        processes = await self.docker.call("GET", f"/containers/{workspace.container}/top",
                                           params={"ps_args": "-eo pid"}, missing=True)

        # The init process and Open Terminal itself are the only idle processes.
        return not (processes and len(processes["Processes"] or []) > 2)

    # Close leftover shells in an unleased workspace before stopping it.
    async def close_terminals(self, workspace):
        """Close the account's terminal shells in an unleased workspace.

        Open Terminal keeps a shell running after its browser tab disconnects. A terminal stream holds a
        lease while it is attached, so without one every listed shell is disconnected. Open Terminal lists
        only the shells of the account and chat in the request headers.
        """

        if workspace.user is None:
            return

        headers = {"X-User-Id": workspace.user, "Authorization": "Bearer " + workspace.credential}
        if workspace.session:
            headers["X-Session-Id"] = workspace.session
        options = {"headers": headers, "timeout": ClientTimeout(total=5), "allow_redirects": False}

        try:
            async with self.client.get(workspace.url("/api/terminals"), **options) as response:
                shells = await response.json() if response.status == 200 else []
            for shell in shells if isinstance(shells, list) else ():
                terminal = shell.get("id") if isinstance(shell, dict) else None
                if isinstance(terminal, str) and re.fullmatch(r"[0-9A-Za-z-]{1,64}", terminal):
                    async with self.client.delete(workspace.url(f"/api/terminals/{terminal}"), **options):
                        pass
        except (ClientError, TimeoutError, ValueError):
            LOG.warning("Could not close the disconnected terminals of an idle workspace")

    # Stop least recently used idle workspaces, optionally only one account's.
    async def reclaim_idle(self, *, one=False, owner_key=None, minimum=None):
        # The caller holds the lock so a container cannot be leased while it stops. Least recently used first.
        for key, workspace in sorted(self.active.items(), key=lambda item: item[1].used):
            if owner_key is not None and workspace.owner_key != owner_key:
                continue

            if not await self.idle(workspace, minimum):
                continue

            del self.active[key]
            if key in self.temporary:
                await self.discard(key, workspace.container)
            else:
                await self.park(key, workspace.container)

            if one:
                return

    # Periodic idle reclamation entry point.
    async def reap_idle(self):
        async with self.lock:
            await self.reclaim_idle()

    # Remove containers of chats that Open WebUI deleted.
    async def reap_deleted_chats(self):
        async with self.lock:
            chats = {session: (key, container) for key, session, container in await self.owned_containers()
                     if saved_chat(session)}

            if not chats:
                return

            owners = await self.chats.owners(set(chats))

            for session, (key, container) in chats.items():
                if session in owners:
                    continue

                try:
                    self.active.pop(key, None)
                    await self.discard(key, container)
                except (RuntimeError, ClientError, TimeoutError):
                    LOG.warning("Could not remove a deleted chat's terminal container")

    # Remove draft containers and user folders of deleted accounts.
    async def reap_deleted_accounts(self):
        """Remove the draft containers and user folders of accounts that Open WebUI no longer has.

        Chat containers go with their chats. Nothing is removed while WebUI's account list is empty or unreadable.
        """

        accounts = await self.chats.accounts()
        if not accounts:
            return

        async with self.lock:
            for key, session, container in await self.owned_containers():
                if not session and key not in accounts:
                    self.active.pop(key, None)
                    await self.discard(key, container)

        for folder in await self.user_folder_keys():
            if folder not in accounts:
                await self.run_helper("rm", "-rf", "--one-file-system", "--", f"/users/{folder}")
                self.user_folders.discard(folder)
                LOG.info("Removed the terminal folder of a deleted Open WebUI account")

    # List account folder names in the shared user volume.
    async def user_folder_keys(self):
        output = await self.run_helper("find", "/users", "-mindepth", "1", "-maxdepth", "1", "-printf", "%f\\n",
                                       logs=True)
        return {name for name in output.splitlines() if WORKSPACE_KEY.fullmatch(name)}

    # Run a short-lived, network-less container with the user volume.
    async def run_helper(self, *command, logs=False):
        """Run a short-lived, network-less container with the user volume, and return its output."""
        created = await self.docker.call("POST", "/containers/create", body={
            "Image": self.image_id, "User": "0:0", "Labels": {HELPER: self.policy.project},
            "Entrypoint": list(command), "Cmd": [], "Healthcheck": {"Test": ["NONE"]},
            "HostConfig": {
                "NetworkMode": "none", "CapDrop": ["ALL"], "CapAdd": ["DAC_OVERRIDE", "FOWNER"],
                "SecurityOpt": ["no-new-privileges:true"], "PidsLimit": 16,
                "Mounts": [{"Type": "volume", "Source": self.policy.users_volume, "Target": "/users"}],
                "LogConfig": {"Type": "local", "Config": {"max-size": "1m", "max-file": "1"}},
            },
        })
        path = f"/containers/{created['Id']}"

        try:
            await self.docker.call("POST", f"{path}/start")
            result = await self.docker.call("POST", f"{path}/wait", timeout=120)

            if result["StatusCode"]:
                raise RuntimeError(f"The terminal helper {command[0]} failed")

            if not logs:
                return ""
            async with self.docker.session.get(f"{DOCKER_API}{path}/logs",
                                               params={"stdout": "true", "stderr": "false"}) as response:
                return demultiplex(await response.read())
        finally:
            await self.docker.call("DELETE", path, params={"force": "true"}, missing=True)

    # Background loop: reclaim idle workspaces and sweep deleted accounts and chats.
    async def sweep(self):

        # Sweep deleted accounts less often than idle workspaces.
        accounts_checked = -ACCOUNT_SWEEP_SECONDS
        while True:
            await asyncio.sleep(min(5, self.policy.idle_seconds))

            if monotonic() - accounts_checked >= ACCOUNT_SWEEP_SECONDS:
                accounts_checked = monotonic()
                try:
                    await self.reap_deleted_accounts()
                except (DockerError, RuntimeError, ClientError, TimeoutError, sqlite3.Error):
                    LOG.warning("Could not check for deleted Open WebUI accounts")

            try:
                await self.reap_idle()
            except (RuntimeError, ClientError, TimeoutError):
                LOG.warning("Could not stop idle terminal containers")

            try:
                await self.reap_deleted_chats()
            except (DockerError, ClientError, TimeoutError, sqlite3.Error):
                LOG.warning("Could not check for deleted Open WebUI chats")

    # Cancel-free shutdown: park or discard every active workspace.
    async def close(self):
        # Saved chats and drafts keep their stopped containers. Temporary chats end with the provisioner.
        results = await asyncio.gather(*(
            self.discard(key, workspace.container) if key in self.temporary else self.park(key, workspace.container)
            for key, workspace in self.active.items()
        ), return_exceptions=True)

        if any(isinstance(result, BaseException) for result in results):
            LOG.warning("Some terminal containers will need reconciliation after restart")


# Constant-time comparison of a received header value with a secret.
def same_secret(received, secret):
    return isinstance(received, str) and secrets.compare_digest(received.encode(), secret.encode())


# Require exactly one validated X-User-Id header from Open WebUI.
def owner(request):
    user = request.headers.get("X-User-Id", "")

    if len(request.headers.getall("X-User-Id", [])) != 1 or not re.fullmatch(r"[!-~]{1,128}", user):
        raise web.HTTPForbidden(text="A verified Open WebUI account is required.")
    return user


# Require at most one valid X-Session-Id header.
def terminal_session(request):
    sessions = request.headers.getall("X-Session-Id", [])

    if len(sessions) > 1 or (sessions and sessions[0] and not valid_session(sessions[0])):
        raise web.HTTPBadRequest(text="Invalid terminal session.")
    return sessions[0] if sessions else ""


# Require the terminal server's bearer key on HTTP requests.
def authenticate_http(request, secret):
    headers = request.headers.getall("Authorization", [])

    if len(headers) != 1 or not same_secret(headers[0], "Bearer " + secret):
        raise web.HTTPUnauthorized()


# Allow only the proxy roots, and under /api only terminal endpoints.
def permitted_path(path):
    parts = path.split("/")[1:]

    if any(part in (".", "..") for part in parts) or "\\" in path or "%" in path:
        return False
    if not parts or parts[0] not in PROXY_ROOTS:
        return False
    return parts[0] != "api" or path == "/api/terminals" or path.startswith("/api/terminals/")


# Instructions prepended to every terminal chat's system prompt.
def system_prompt(package_source, *, palette="standard", root=True):
    """Instructions for the model, which Open WebUI adds to the system prompt of every chat with the terminal.

    Short and explicit, so that small models act with the tools instead of describing what to do.
    """

    apt = "apt" if root else "sudo apt"
    install = (f"Install packages with {apt} update, then {apt} install PACKAGE." if package_source
               else "No package source is reachable; use the installed programs.")

    if palette == "reduced":
        actions = ("When the user asks you to run, check, install, build, create, read or change something on the "
                   "computer, do it yourself with the terminal tools instead of describing it or asking the user to do it: "
                   "run_command runs shell commands for file work, searches and checks.")
    else:
        actions = ("Do the requested work with the terminal tools. Use list_files for folders, glob_search for names, "
                   "and grep_search for text. Use read_file to inspect a file, write_file for new files or full rewrites, "
                   "and replace_file_content for targeted edits. Use run_command for builds, tests, and other shell work.")
    identity = "where you are root" if root else "where you are a user who can run apt, apt-get, apt-cache and dpkg with sudo"

    return (f"You have a Linux terminal: this chat's own Debian container, {identity}. "
            f"{actions} Use get_process_status for a running command and display_file to show an artifact. "
            "Answer from the tool results. "
            f"{install} /home/chat is deleted with the chat; keep lasting files in /home/user. "
            "Answer general questions directly.")


# Description of run_command, including the configured wait behavior.
def command_description(wait, root=True):
    """The description of run_command. Open Terminal's own describes the image build host and a background start."""

    if wait:
        result = (f"Without wait, a command still running after {wait} seconds returns status running and its id: "
                  "call get_process_status with the id to wait for the rest.")
    else:
        result = "It returns at once with the command's id: call get_process_status with the id and a wait in seconds."

    user = "as root" if root else "as the account's user, with sudo for APT"

    return (f"Run a shell command in this chat's Debian container, {user}, and return its output and exit code. "
            f"{result} Run commands yourself; never ask the user to run them.")


# Publish only the model-facing tool operations, keeping vendor extensions hidden.
def tool_schema(paths, wait, *, palette, root=True):
    """Publish the model tools while leaving the authenticated workspace APIs available to Open WebUI."""

    if palette == "reduced":
        tools = {path: {method: paths[path][method]} for path, method in REDUCED_MODEL_TOOLS.items()
                 if method in paths.get(path, {})}
    else:
        tools = {path: methods for path, methods in paths.items() if permitted_path(path)}

    run = tools.get("/execute", {}).get("post")
    if isinstance(run, dict):
        run["description"] = command_description(wait, root)

    for operation in (run, tools.get("/execute/{process_id}/status", {}).get("get")):
        for parameter in operation.get("parameters", ()) if isinstance(operation, dict) else ():
            if isinstance(parameter, dict) and parameter.get("name") == "wait" and wait:
                text = f"Seconds to wait for the command to finish, at most {COMMAND_WAIT_MAX}. Leave it out to wait {wait}."
                parameter["description"] = text
                if isinstance(parameter.get("schema"), dict):
                    parameter["schema"]["description"] = text

    return tools


# Add the configured wait to command requests that omit one.
def default_wait(method, path, query, wait):
    """Add the configured wait to a command request without one, like Open Terminal's execute_timeout setting.

    The terminal server applies it, so that a change reaches existing chat containers without replacing them.
    """

    command = (method == "POST" and path == "/execute") or (method == "GET" and PROCESS_STATUS.fullmatch(path))
    if not wait or not command or "wait" in query:
        return query

    query = MultiDict(query)
    query["wait"] = str(wait)

    return query


# Return a folder listing with the two workspace choices pinned first.
async def working_directory_listing(response, directory):
    if response.status == 404:
        listing = {"dir": directory, "writable": True, "entries": []}
    elif (response.status == 200 and response.content_type == "application/json"
          and response.content_length is not None and response.content_length <= FOLDER_HISTORY_MAX_BYTES):
        listing = await response.json()
    else:
        return None

    entries = listing["entries"]
    # WebUI takes the eight newest records. Keep the workspace choices first.
    newest = max((entry.get("modified") or 0 for entry in entries), default=0)
    choices = [
        {"name": name, "type": "file", "size": len(content), "modified": newest}
        for name, content in WORKING_DIRECTORY_RECORDS.items()
    ]
    listing["entries"] = choices + [entry for entry in entries if entry["name"] not in WORKING_DIRECTORY_RECORDS]

    return web.json_response(listing)


# Forward one HTTP request to the leased workspace and stream the response.
async def proxy_http(request, workspace, user, client, path, command_wait=0):
    # Open WebUI reads the picker options as per-user, path-hashed history files.
    account = quote(user, safe="!~*'()")
    history = f"{WORKSPACE_HOME}/.open-webui/users/{account}/folders"
    history_request = request.method == "GET" and len(request.query) == 1

    if history_request and path == "/files/read":
        target = request.query.get("path", "")
        directory, _, name = target.rpartition("/")
        if directory == history and name in WORKING_DIRECTORY_RECORDS:
            return web.json_response({"path": target, "content": WORKING_DIRECTORY_RECORDS[name], "total_lines": 1})

    upstream = workspace.url(path, default_wait(request.method, path, request.query, command_wait))
    data = request.content if request.can_read_body else None

    async with client.request(
        request.method, upstream, headers=workspace.headers(user, request.headers), data=data, allow_redirects=False,
    ) as response:
        if history_request and path == "/files/list" and request.query.get("directory") == history:
            listing = await working_directory_listing(response, history)
            if listing is not None:
                return listing

        headers = browser_headers(response)
        outgoing = web.StreamResponse(status=response.status, headers=headers)
        await outgoing.prepare(request)

        async for chunk in response.content.iter_chunked(64 * 1024):
            await outgoing.write(chunk)

        return outgoing


# Forward a safe header set and sandbox active content types.
def browser_headers(response):
    """The forwarded response headers: a sandbox for every active type, and no content sniffing."""
    headers = {name: response.headers[name] for name in RESPONSE_HEADERS if name in response.headers}
    content_type = response.content_type

    if "Content-Type" not in headers:
        headers["Content-Type"] = "application/octet-stream"

    if content_type not in PASSIVE_TYPES and not content_type.startswith(PASSIVE_PREFIXES):
        headers["Content-Security-Policy"] = SANDBOX_POLICY

    headers["X-Content-Type-Options"] = "nosniff"

    return headers


# Forward a directory change and remember it for the container's next start.
async def proxy_directory(request, workspace, user, session, workspaces):
    """Forward a working directory change and remember it for the container's next start."""
    headers = {**workspace.headers(user, request.headers), "Accept-Encoding": "identity"}

    async with workspaces.client.request(
        request.method, workspace.url("/files/cwd", request.query), headers=headers,
        data=request.content if request.can_read_body else None, allow_redirects=False,
    ) as response:
        payload = await response.read()
        result = None

        if response.status == 200 and response.content_type == "application/json":
            with suppress(ValueError):
                result = json.loads(payload)

        if isinstance(result, dict) and isinstance(result.get("cwd"), str):
            workspaces.record_directory(user, session, workspace, result["cwd"])

        forwarded = {name: value for name, value in browser_headers(response).items() if name != "Content-Length"}

        return web.Response(body=payload, status=response.status, headers=forwarded)


# Relay WebSocket messages in one direction until either side ends.
async def relay(source, destination):
    async for message in source:
        if message.type == WSMsgType.TEXT:
            await destination.send_str(message.data)
        elif message.type == WSMsgType.BINARY:
            await destination.send_bytes(message.data)
        elif message.type == WSMsgType.ERROR:
            break


# Authenticate the client WebSocket, then bridge it to the workspace socket.
async def proxy_socket(request, downstream, workspaces, secret):
    payload = await downstream.receive_json(timeout=10)

    if (not isinstance(payload, dict) or payload.get("type") != "auth"
            or not same_secret(payload.get("token"), secret)):
        await downstream.close(code=4001)
        return

    user = owner(request)
    session = terminal_session(request)

    async with workspaces.lease(user, session) as workspace:
        headers = workspace.headers(user, request.headers)

        async with workspaces.client.ws_connect(
            workspace.url(request.path, request.query), headers=headers, max_msg_size=4 * 1024 * 1024,
        ) as upstream:
            await upstream.send_json({"type": "auth", "token": workspace.credential, "chat_id": session})

            tasks = [asyncio.create_task(relay(downstream, upstream)), asyncio.create_task(relay(upstream, downstream))]
            try:
                await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
            await downstream.close(code=upstream.close_code or 1000)


# Build the aiohttp application and wire the catch-all dispatcher.
def application(workspaces, secret, metadata, control_network=None):
    config = metadata["config"]
    # The terminal server answers /system itself, so Open WebUI gets the prompt without waiting for a container.
    config["features"].update(agents=False, system=True)

    schema = metadata["schema"]
    root = workspaces.root
    schema["paths"] = tool_schema(schema["paths"], workspaces.command_wait, palette=workspaces.tool_palette, root=root)
    prompt = {"prompt": system_prompt(workspaces.package_source, palette=workspaces.tool_palette, root=root)}

    # Authorize and route one request, or upgrade it to a WebSocket.
    async def dispatch(request):

        # Only the terminal control network may call this API.
        if control_network is not None and (
            request.remote is None or ipaddress.IPv4Address(request.remote) not in control_network
        ):
            raise web.HTTPForbidden()

        path = request.path
        if request.method == "GET" and path == "/health":
            return web.json_response({"status": "ok"})

        if request.method == "GET" and path in ("/api/config", "/openapi.json", "/system"):
            authenticate_http(request, secret)
            return web.json_response({"/api/config": config, "/openapi.json": schema, "/system": prompt}[path])

        if not permitted_path(path):
            raise web.HTTPNotFound()

        # WebSocket upgrades bypass the HTTP forwarding path.
        downstream = web.WebSocketResponse(heartbeat=30, max_msg_size=4 * 1024 * 1024)
        if downstream.can_prepare(request).ok:
            await downstream.prepare(request)
            try:
                await proxy_socket(request, downstream, workspaces, secret)
            except (ValueError, TypeError, web.HTTPBadRequest, web.HTTPForbidden, web.HTTPNotFound):
                await downstream.close(code=4001)
            except (ClientError, DockerError, RuntimeError, TimeoutError, sqlite3.Error, web.HTTPServiceUnavailable):
                await downstream.close(code=1013)
            return downstream

        # HTTP requests need the container's bearer key in addition to the user header.
        authenticate_http(request, secret)
        user = owner(request)
        session = terminal_session(request)

        try:
            async with workspaces.lease(user, session) as workspace:

                # Directory changes need bookkeeping so a restarted container resumes there.
                if request.method == "POST" and path == "/files/cwd":
                    return await proxy_directory(request, workspace, user, session, workspaces)
                return await proxy_http(request, workspace, user, workspaces.client, path, workspaces.command_wait)
        except (ClientError, DockerError, RuntimeError, TimeoutError, sqlite3.Error) as error:
            # A Docker error names the request and status; its response body stays private.
            LOG.warning("Terminal workspace request failed (%s)",
                        error if isinstance(error, (DockerError, RuntimeError)) else type(error).__name__)
            raise web.HTTPServiceUnavailable(text="Tool workspace is unavailable.") from error

    # One catch-all route dispatches every proxied path.
    app = web.Application()
    app.router.add_route("*", "/{path:.*}", dispatch)

    # Run the sweeper for the application's lifetime and close workspaces on exit.
    async def lifecycle(_):
        sweeper = asyncio.create_task(workspaces.sweep())

        try:
            yield
        finally:
            sweeper.cancel()
            with suppress(asyncio.CancelledError):
                await sweeper
            await workspaces.close()

    app.cleanup_ctx.append(lifecycle)
    return app


# List the image's own APT sources, excluding files from loaf settings.
def inherited_apt_sources(etc=Path("/etc/apt")):
    """The image's own APT sources, without the files of the [terminal_server] settings. Chat containers run this
    image, too."""

    candidates = [etc / "sources.list", *sorted((etc / "sources.list.d").glob("*.list")),
                  *sorted((etc / "sources.list.d").glob("*.sources"))]

    return [str(path) for path in candidates if path.is_file() and not path.name.startswith(SETTING_SOURCES)]


# Bind configured APT sources read-only and mask inherited files.
def workspace_apt_mounts(container, source_format, *, repository=False, hide_inherited=True):
    """Bind the configured sources read-only and mask inherited files with /dev/null."""

    if source_format not in (None, "list", "sources"):
        raise ValueError("Use a .list or .sources file for the runtime APT source.")

    mounts = []
    targets = []

    if source_format is not None:
        targets.append(f"{APT_SOURCES}/apt_source_file.{source_format}")
    if repository:
        targets.append(REPOSITORY_SOURCE)

    for target in targets:
        mount = next((item for item in container["Mounts"] if item["Destination"] == target), {})
        source = mount.get("Source", "")
        if mount.get("Type") != "bind" or mount.get("RW") is not False or not Path(source).is_absolute():
            raise ValueError(f"Expected a read-only runtime bind mount at {target}.")
        mounts.append({"Type": "bind", "Source": source, "Target": target, "ReadOnly": True})

    if hide_inherited:
        mounts.extend({"Type": "bind", "Source": "/dev/null", "Target": target, "ReadOnly": True}
                      for target in inherited_apt_sources())

    return mounts


# Read the terminal bearer key and require a printable length.
def read_terminal_key(path):
    with path.open("rb") as source:
        key = source.read(515)

    if not re.fullmatch(rb"[!-~]{32,512}(?:\r?\n)?", key):
        raise ValueError("The terminal server secret must be 32–512 printable ASCII characters without spaces.")

    return key.rstrip(b"\r\n").decode("ascii")


# Start the provisioner: read settings, authenticate Docker and serve the API.
async def serve(*, allow_legacy_bridge=False):
    secret = read_terminal_key(KEY_FILE)
    source_format = os.environ.get("LOAF_TERMINAL_RUNTIME_APT_SOURCE_FORMAT") or None
    metadata = json.loads(Path("/opt/loaf-terminal/metadata.json").read_text())

    # Refuse redirects from workspace runners, which could leak credentials.
    async def reject_redirect(*_):
        raise ClientError("Workspace redirects are disabled")

    trace = TraceConfig()
    trace.on_request_redirect.append(reject_redirect)

    # Two clients: Docker over the socket, runner APIs over HTTP.
    async with (
        ClientSession(connector=UnixConnector(path="/var/run/docker.sock"), timeout=ClientTimeout(total=15)) as engine,
        ClientSession(auto_decompress=False, timeout=ClientTimeout(total=320, connect=5),
                      cookie_jar=DummyCookieJar(), trace_configs=[trace]) as runners,
    ):
        docker = Docker(engine)
        version = (await docker.call("GET", "/version"))["Version"]
        match = re.match(r"(\d+)\.", version)

        if not match:
            raise ValueError(f"Cannot determine Docker Engine version from {version!r}.")
        major = int(match[1])
        if major < 26:
            raise ValueError("The terminal server requires Docker Engine 26 or newer.")

        if major >= 28:
            bridge_options = {GATEWAY: "isolated"}
        elif allow_legacy_bridge:
            bridge_options = {}
        else:
            bridge_options = {INHIBIT_IPV4: "true"}

        control = await docker.call("GET", f"/containers/{os.environ['HOSTNAME']}/json")
        project = control["Config"]["Labels"]["com.docker.compose.project"]
        endpoint = control["NetworkSettings"]["Networks"][project + "_terminal-control"]
        address = ipaddress.IPv4Address(endpoint["IPAddress"])
        network = ipaddress.IPv4Network((address, endpoint["IPPrefixLen"]), strict=False)
        policy = Policy.load(project, os.environ, bridge_options=bridge_options)
        repository = os.environ.get("LOAF_TERMINAL_APT_REPOSITORY_DIR") or None
        mounts = workspace_apt_mounts(control, source_format, repository=repository is not None,
                                      hide_inherited=not policy.apt_keep_default_sources)
        workspaces = Workspaces(policy, docker, runners, control["Id"], control["Image"], Chats(CHAT_DB),
                                apt_mounts=mounts, repository=repository,
                                configured_apt_source=source_format is not None)

        await workspaces.initialize()

        runner = web.AppRunner(application(workspaces, secret, metadata, network), access_log=None, shutdown_timeout=5)
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, stop.set)

        await runner.setup()

        try:
            await web.TCPSite(runner, str(address), PORT).start()

            await stop.wait()
        finally:
            await runner.cleanup()


# Container entry point: log startup failures and exit nonzero.
if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)

    try:
        asyncio.run(serve())
    except (KeyError, OSError, ValueError, RuntimeError, ClientError, TimeoutError) as error:
        LOG.error("Terminal server startup failed: %s", error)
        raise SystemExit(1)
