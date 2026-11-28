"""Install, probe, publish and serve pinned npm MCP packages."""

import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

VOL = Path("/srv/mcpo")
WRITABLE = Path("/state")
UID = 10000
NODE = "/usr/local/bin/node"
KEY = re.compile(r"[0-9a-f]{64}")
READY = "ready.json"


def read(path):
    return json.loads(path.read_bytes())


def write(path, value):
    path.write_text(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")


def npm(project, registry, *arguments):
    command = ["npm", "--registry", registry, "--ignore-scripts", "--no-audit", "--no-fund",
               "--cache", "/tmp/npm-cache", "--userconfig", "/dev/null",
               *arguments]
    subprocess.run(command, cwd=project, stdout=sys.stderr, check=True, timeout=300)


def check_lock(lock, registry, name, version):
    origin = urlsplit(registry)
    packages = lock.get("packages", {})
    if packages.get("", {}).get("dependencies") != {name: version}:
        raise ValueError(f"package lock does not match {name}@{version}")
    for path, package in packages.items():
        if not path:
            continue
        source = urlsplit(package.get("resolved", ""))
        if (source.scheme != origin.scheme or source.netloc != origin.netloc or source.username is not None
                or not source.path.startswith(origin.path) or package.get("link")
                or not package.get("integrity", "").startswith(("sha512-", "sha384-", "sha256-"))):
            raise ValueError(f"dependency {path} lacks an integrity hash or uses a different npm registry")


def prepare(request, target):
    for alias, server in request["definition"]["mcpServers"].items():
        spec = server["args"][1]
        name, version = spec.rsplit("@", 1)
        project = target / "tools" / alias
        project.mkdir(parents=True)
        write(project / "package.json", {"private": True, "dependencies": {name: version}})
        lock_path = project / "package-lock.json"
        lock = request.get("locks", {}).get(spec)
        if lock is None:
            npm(project, request["registry"], "install", "--package-lock-only")
            lock = read(lock_path)
        check_lock(lock, request["registry"], name, version)
        write(lock_path, lock)
        npm(project, request["registry"], "ci", "--omit=dev")
        # npm's executable links are unnecessary: we run the checked script directly with Node.
        shutil.rmtree(project / "node_modules/.bin", ignore_errors=True)
        package = project / "node_modules" / name
        metadata = read(package / "package.json")
        if metadata.get("name") != name or metadata.get("version") != version:
            raise ValueError(f"installed package does not match {spec}")
        bins = metadata.get("bin", {})
        if isinstance(bins, str):
            bins = {name.rsplit("/", 1)[-1]: bins}
        selected = server.get("bin")
        if selected is None and len(bins) == 1:
            selected, = bins
        if selected not in bins:
            raise ValueError(f"{alias}: name an executable with bin")
        script = (package / bins[selected]).resolve()
        if not script.is_relative_to(package.resolve()) or not script.is_file():
            raise ValueError(f"{alias}: invalid npm executable path")
        write(project / "entrypoint.json", script.relative_to(target.resolve()).as_posix())
    write(target / "definition.json", request["definition"])
    write(target / READY, {key: request[key] for key in ("generation", "image", "registry")})
    with tarfile.open(fileobj=sys.stdout.buffer, mode="w|") as tar:
        for member in sorted(target.iterdir()):
            tar.add(member, arcname=member.name)


def extract(target, generation):
    with tarfile.open(fileobj=sys.stdin.buffer, mode="r|*") as tar:
        tar.extractall(target, filter="data")
    if read(target / READY)["generation"] != generation:
        raise ValueError("prepared generation does not match")


def executable(root, alias):
    script = root / read(root / "tools" / alias / "entrypoint.json")
    if (not script.resolve().is_relative_to((root / "tools" / alias / "node_modules").resolve())
            or not script.is_file()):
        raise ValueError(f"{alias}: invalid prepared executable")
    return script


def server_config(root, state, *, probe=False):
    servers = {}
    for alias, server in read(root / "definition.json")["mcpServers"].items():
        cwd = state / alias
        cwd.mkdir(mode=0o700, parents=True, exist_ok=True)
        script = executable(root, alias)
        env = {name: value.replace("{state}", str(cwd)) for name, value in server.get("env", {}).items()}
        env["HOME"] = str(cwd)
        for name, filename in server.get("env_files", {}).items():
            # Probes have no persistent state or credentials.
            if not probe:
                path = cwd / filename
                if path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o077:
                    raise ValueError(f"{alias}: credential file {filename} must be a protected regular file")
                env[name] = path.read_text(encoding="utf-8").rstrip("\r\n")
        servers[alias] = {"command": NODE, "args": [str(script), *server["args"][2:]], "cwd": str(cwd),
                          "env": env, "disabledTools": server.get("disabledTools", [])}
    return servers


async def probe_servers(servers):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    for name, server in servers.items():
        parameters = StdioServerParameters(**{key: value for key, value in server.items() if key != "disabledTools"})
        async with asyncio.timeout(25):
            async with stdio_client(parameters, errlog=sys.stderr) as (receive, send):
                async with ClientSession(receive, send) as session:
                    await session.initialize()
                    result = await session.list_tools()
                    if not any(tool.name not in server["disabledTools"] for tool in result.tools):
                        raise ValueError(f"{name} exposes no enabled MCP tools")


def publish(generation):
    prepared = VOL / "prepared"
    prepared.mkdir(exist_ok=True)
    stage = prepared / generation
    with TemporaryDirectory(prefix=".prepare-", dir=prepared) as folder:
        new = Path(folder)
        extract(new, generation)
        new.chmod(0o755)
        key = VOL / "key"
        if not key.exists():
            with TemporaryDirectory(prefix=".key-", dir=prepared) as secret:
                pending = Path(secret) / "key"
                with pending.open("w", encoding="ascii") as output:
                    os.fchmod(output.fileno(), 0o600)
                    os.fchown(output.fileno(), UID, UID)
                    output.write(secrets.token_hex(32) + "\n")
                pending.rename(key)
        state = VOL / "state"
        if not state.exists():
            with TemporaryDirectory(prefix=".state-", dir=prepared) as folder:
                pending = Path(folder) / "state"
                pending.mkdir(mode=0o700)
                os.chown(pending, UID, UID)
                pending.rename(state)
        if not stage.exists():
            new.rename(stage)


def locks(registry):
    found = {}
    for folder in sorted((VOL / "prepared").glob("[0-9a-f]" * 64)):
        if read(folder / READY)["registry"] != registry:
            continue
        definition = read(folder / "definition.json")
        for alias, server in definition["mcpServers"].items():
            found.setdefault(server["args"][1], read(folder / "tools" / alias / "package-lock.json"))
    print(json.dumps(found))


def token():
    key = (VOL / "key").read_text(encoding="ascii").strip()
    if not KEY.fullmatch(key):
        raise ValueError("invalid MCPO bearer key")
    return key


def check(generation):
    root = VOL / "prepared" / generation
    if not (root / READY).is_file():
        return False
    metadata = read(root / READY)
    definition = read(root / "definition.json")
    payload = json.dumps({"definition": definition, "image": metadata["image"]},
                         sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    if (metadata["generation"] != generation or sha256(payload).hexdigest() != generation
            or not (VOL / "state").is_dir() or not token()):
        raise ValueError("invalid MCPO preparation")
    for alias in definition["mcpServers"]:
        executable(root, alias)
    return True


def run():
    mode = sys.argv[1]
    generation = sys.argv[2] if len(sys.argv) > 2 else os.environ.get("LOAF_MCPO_GENERATION", "")
    if mode in {"publish", "probe", "check", "serve", "health"} and not KEY.fullmatch(generation):
        raise ValueError("missing or invalid MCPO generation")
    root = VOL / "prepared" / generation
    if mode == "prepare":
        with TemporaryDirectory() as folder:
            prepare(json.load(sys.stdin), Path(folder))
    elif mode == "probe":
        with TemporaryDirectory() as folder:
            sandbox = Path(folder)
            extract(sandbox, generation)
            asyncio.run(probe_servers(server_config(sandbox, sandbox / "state", probe=True)))
    elif mode == "publish":
        publish(generation)
    elif mode == "locks":
        locks(sys.argv[2])
    elif mode == "check":
        return 0 if check(generation) else 3
    elif mode == "serve":
        target = Path("/tmp/mcpo.json")
        os.umask(0o077)
        write(target, {"mcpServers": server_config(root, WRITABLE)})
        os.environ["MCPO_API_KEY"] = token()
        os.execvp("mcpo", ["mcpo", "--host", "0.0.0.0", "--port", "8000", "--strict-auth", "--config", str(target)])
    elif mode == "health":
        for alias in read(root / "definition.json")["mcpServers"]:
            request = Request(f"http://127.0.0.1:8000/{alias}/openapi.json",
                              headers={"Authorization": "Bearer " + token()})
            with urlopen(request, timeout=2) as response:
                if not json.load(response).get("paths"):
                    return 1
    else:
        raise ValueError("unknown MCPO runtime command")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(run())
    except (OSError, ValueError, KeyError, tarfile.TarError, subprocess.SubprocessError) as exc:
        print(f"MCPO: {exc}", file=sys.stderr)
        sys.exit(1)
