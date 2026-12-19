"""Validate tool definitions and prepare the MCPO volume before serving."""

from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryFile

from . import config

IMAGE = "loaf/mcpo"
SERVICE = "mcpo"
# Compose's key of the tools volume. Volumes from before its rename carry the service name instead.
VOLUME_KEY = "tools"
VOLUME_LABELS = (VOLUME_KEY, SERVICE)
PROFILE = "mcpo"
DEFINITION = "mcpo.json"
VOLUME = "/srv/mcpo"
LIMIT = 1024 * 1024
ALIAS = re.compile(r"[a-z][a-z0-9_-]{0,47}")
PACKAGE = re.compile(r"(?:@[a-z0-9][a-z0-9._-]*/)?[a-z0-9][a-z0-9._-]*@(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}")
PYTHON_PACKAGE = re.compile(r"[a-zA-Z0-9](?:[a-zA-Z0-9._-]*[a-zA-Z0-9])?==[0-9]+(?:\.[0-9]+)*")
PYTHON_MODULE = re.compile(r"[a-zA-Z_][a-zA-Z0-9_]*(?:\.[a-zA-Z_][a-zA-Z0-9_]*)*")
ENV = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
FILE = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}")


# Tag the shared MCPO image for a deployment namespace.
def image_name(namespace: str) -> str:
    return f"{IMAGE}:{config.namespace_name(namespace) or 'latest'}"


# Name the deployment's MCPO volume.
def volume_name(namespace: str) -> str:
    return f"{namespace}-tools"


# JSON object hook that rejects duplicate keys, which could hide a value.
def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key {key!r}")
        result[key] = value

    return result


# Accept only a list of strings without NUL bytes.
def string_list(value) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) and "\0" not in item for item in value)


# Parse and validate an MCPO definition before it reaches the container.
def parse(data: bytes) -> dict:
    if len(data) > LIMIT:
        raise ValueError("definition exceeds 1 MiB")
    definition = json.loads(data, object_pairs_hook=unique_object)
    json_bytes(definition)  # Reject escaped lone surrogates before sending JSON to the container.
    if not isinstance(definition, dict) or definition.keys() != {"mcpServers"}:
        raise ValueError("expected a JSON object with one mcpServers object")

    servers = definition["mcpServers"]
    if not isinstance(servers, dict) or not 1 <= len(servers) <= 16:
        raise ValueError("mcpServers must contain from 1 to 16 tool servers")

    # Validate each server alias, its allowed fields and its environment mappings.
    for alias, server in servers.items():
        if not ALIAS.fullmatch(alias) or alias in {"docs", "redoc", "openapi", "health"}:
            raise ValueError(f"invalid MCPO server name {alias!r}")
        fields = {"command", "args", "bin", "displayName", "disabledTools", "env", "env_files"}
        if not isinstance(server, dict) or server.keys() - fields:
            raise ValueError(f"{alias}: unsupported MCPO definition fields")
        if "displayName" in server:
            name = server["displayName"]
            if not isinstance(name, str) or not name.strip() or not name.isprintable():
                raise ValueError(f"{alias}: displayName must be nonempty single-line text")
        args = server.get("args")
        validate_command(alias, server, args)
        if not string_list(server.get("disabledTools", [])):
            raise ValueError(f"{alias}: disabledTools must be an array of strings")
        public, files = server.get("env", {}), server.get("env_files", {})
        for mapping in (public, files):
            if not isinstance(mapping, dict) or any(
                    not ENV.fullmatch(key) or key in {"HOME", "PATH", "MCPO_API_KEY"} or key.startswith("NODE_")
                    or not isinstance(value, str) or "\0" in value
                    for key, value in mapping.items()):
                raise ValueError(f"{alias}: invalid environment mapping")
        if public.keys() & files.keys() or any(not FILE.fullmatch(value) for value in files.values()):
            raise ValueError(f"{alias}: env_files values must be protected filenames without directories")

    return definition


# Restrict commands to pinned npx or uvx invocations with a safe shape.
def validate_command(alias: str, server: dict, args) -> None:
    command = server.get("command")

    if not string_list(args):
        raise ValueError(f"{alias}: args must be an array of strings")

    if command == "npx":
        if len(args) < 2 or args[0] != "-y" or not PACKAGE.fullmatch(args[1]):
            raise ValueError(f"{alias}: use npx with args beginning [-y, package@X.Y.Z]")
        if "bin" in server and (not isinstance(server["bin"], str) or not FILE.fullmatch(server["bin"])):
            raise ValueError(f"{alias}: bin must name an executable from package.json")

    elif command == "uvx":
        if (len(args) < 3 or args[0] != "--from" or not PYTHON_PACKAGE.fullmatch(args[1])
                or not FILE.fullmatch(args[2]) or "bin" in server):
            raise ValueError(f"{alias}: use uvx with args beginning [--from, package==VERSION, console-script]")
        if args[2] == "python" and (len(args) < 5 or args[3] != "-m" or not PYTHON_MODULE.fullmatch(args[4])):
            raise ValueError(f"{alias}: use python -m MODULE after the pinned package")

    else:
        raise ValueError(f"{alias}: use npx or uvx")


# Read and parse a definition file, reporting problems as ConfigError.
def read(path: Path) -> dict:
    try:
        with path.open("rb") as source:
            return parse(source.read(LIMIT + 1))
    except (OSError, UnicodeError, ValueError) as exc:
        raise config.ConfigError(f"MCPO definition {path}: {exc}.") from exc


# Canonical JSON bytes for stable hashing and transport.
def json_bytes(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


# Name an image by its file system layers. Docker's own image ID depends on the host's image store: the classic store
# uses the digest of the image's configuration and the containerd store that of its manifest.
def image_identity(layers: list[str]) -> str:
    return "sha256:" + sha256(json_bytes(layers)).hexdigest()


# Key a prepared definition by its content and the identity of the image that prepared it.
def generation(definition: dict, image: str) -> str:
    return sha256(json_bytes({"definition": definition, "image": image})).hexdigest()


# Run the MCPO helper image inside a hardened, read-only sandbox.
def docker_run(project: Path, image: str, mode: str, *arguments: str, network: str = "none",
               namespace: str | None = None, writable: bool = False, check: bool = True, trace: bool = False,
               **streams):
    command = ["docker", "run", "--rm", "--init", "--pull", "never", "--network", network,
               "--security-opt", "no-new-privileges", "--cap-drop", "ALL", "--pids-limit", "128",
               "--memory", "768m", "--read-only", "--tmpfs", "/tmp:rw,exec,nosuid,nodev,size=512m", "-i"]

    if writable:
        command += ["--user", "0:0", "--cap-add", "CHOWN", "--cap-add", "DAC_OVERRIDE"]

    if namespace:
        mount = f"type=volume,source={volume_name(namespace)},target={VOLUME}"
        command += ["--mount", mount if writable else mount + ",readonly"]

    if trace:
        print("+ " + " ".join([*command, image, mode, *arguments]), flush=True)

    return subprocess.run([*command, image, mode, *arguments], cwd=project, check=check, **streams)


# Prepare or verify the MCPO tool volume and return its generation key (MCP-1).
def prepare(project: Path, namespace: str, definition: dict, registry: str, *, online: bool,
            verbose: int = 0) -> str:
    """Return a verified generation, allowing networked preparation only when requested."""
    api = subprocess.check_output(["docker", "version", "--format", "{{.Server.APIVersion}}"],
                                  cwd=project, text=True).strip()
    if not re.fullmatch(r"[0-9]+\.[0-9]+", api) or tuple(map(int, api.split("."))) < (1, 45):
        raise config.ConfigError("MCPO needs Docker Engine 26 or newer with API 1.45 for volume subpaths.")

    image = image_name(namespace)
    # The ID selects the image on this host; the identity stays the same on every host.
    image_id, layers = subprocess.check_output(
        ["docker", "image", "inspect", "--format", "{{.Id}} {{json .RootFS.Layers}}", image],
        cwd=project, text=True).split(maxsplit=1)
    identity = image_identity(json.loads(layers))

    request = {"definition": definition, "image": identity}
    key = generation(definition, identity)
    request.update(generation=key, registry=registry)
    volume = volume_name(namespace)

    found = subprocess.check_output(
        ["docker", "volume", "ls", "-q", "--filter", f"name=^{volume}$"], cwd=project, text=True,
    ).splitlines()
    archive = None

    # Reuse an existing volume only when it belongs to this deployment.
    if volume in found:
        archive = json.loads(subprocess.check_output(["docker", "volume", "inspect", volume], cwd=project))[0]

        if ((archive.get("Labels") or {}).get("com.docker.compose.project") != namespace
                or (archive.get("Labels") or {}).get("com.docker.compose.volume") not in VOLUME_LABELS
                or archive.get("Driver") != "local" or archive.get("Options")):
            raise config.ConfigError(f"The MCPO volume {volume} does not belong to this deployment.")

        existing = docker_run(project, image_id, "check", key, namespace=namespace, check=False,
                              trace=verbose >= 2)
        if existing.returncode == 0:
            return key
        if existing.returncode != 3:
            existing.check_returncode()

    # Networked preparation is only allowed when explicitly requested.
    if not online:
        raise config.ConfigError("MCPO has no prepared tools for this definition and image. "
                                 "Run 'loaf download mcpo' on a connected host.")
    if archive is not None:
        locks = docker_run(project, image_id, "locks", registry, namespace=namespace, stdout=subprocess.PIPE,
                               trace=verbose >= 2)
        request["locks"] = json.loads(locks.stdout)

    # Prepare into a temp payload, probe it, then publish it into the volume.
    with TemporaryFile() as payload:
        try:
            docker_run(project, image_id, "prepare", network="bridge", input=json_bytes(request), stdout=payload,
                       trace=verbose >= 2)
            payload.seek(0)
            docker_run(project, image_id, "probe", key, stdin=payload, trace=verbose >= 2)
        except subprocess.CalledProcessError as exc:
            if exc.returncode == 1:
                raise config.ConfigError("MCPO preparation failed. Fix the errors above and retry 'loaf download mcpo'.") from exc
            raise

        payload.seek(0)

        if archive is None:
            subprocess.run(["docker", "volume", "create", "--label", f"com.docker.compose.project={namespace}",
                            "--label", f"com.docker.compose.volume={VOLUME_KEY}", volume], cwd=project, check=True,
                           stdout=subprocess.DEVNULL)

        docker_run(project, image_id, "publish", key, namespace=namespace, writable=True, stdin=payload,
                       trace=verbose >= 2)

    return key
