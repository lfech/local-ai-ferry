"""Install, probe, publish and serve pinned npm and Python MCP packages."""

import asyncio
from hashlib import sha256
from importlib.metadata import distribution
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory, TemporaryFile
import traceback
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

VOL = Path("/srv/mcpo")
WRITABLE = Path("/state")
UID = 10000
NODE = "/usr/local/bin/node"
KEY = re.compile(r"[0-9a-f]{64}")
READY = "ready.json"
RUNTIME = "/opt/loaf-mcpo/runtime.py"


def read(path):
    return json.loads(path.read_bytes())


def write(path, value):
    path.write_text(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")


def npm(project, registry, output, *arguments):
    command = ["npm", "--registry", registry, "--ignore-scripts", "--no-audit", "--no-fund",
               "--cache", "/tmp/npm-cache", "--userconfig", "/dev/null",
               *arguments]
    subprocess.run(command, cwd=project, stdout=output, stderr=subprocess.STDOUT, check=True, timeout=300)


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


def prepare_python(project, spec, output):
    if not shutil.which("uv"):
        raise ValueError("The MCPO image lacks Python tool support. Rebuild it with 'loaf build' or restore a compatible image.")
    requirements = project / "requirements.in"
    requirements.write_text(spec + "\n", encoding="ascii")
    lock = project / "requirements.txt"
    environment = project / "venv"
    python = environment / "bin/python"
    subprocess.run([sys.executable, "-m", "venv", "--copies", "--without-pip", str(environment)],
                   check=True, stdout=output, stderr=subprocess.STDOUT, timeout=30)
    # Python creates a redundant lib64 link on Linux. MCPO archives carry regular files and directories.
    (environment / "lib64").unlink(missing_ok=True)
    uv = ["uv", "--no-config", "--no-python-downloads", "--cache-dir", "/tmp/uv-cache", "pip"]
    subprocess.run([*uv, "compile", "--python", str(python), "--no-build", "--generate-hashes",
                    "--output-file", str(lock), str(requirements)], stdout=output, stderr=subprocess.STDOUT,
                   check=True, timeout=300)
    subprocess.run([*uv, "sync", "--python", str(python), "--no-build", "--require-hashes",
                    "--link-mode", "copy", str(lock)], stdout=output, stderr=subprocess.STDOUT, check=True, timeout=300)


def prepare_npm(project, alias, server, registry, lock, output):
    spec = server["args"][1]
    name, version = spec.rsplit("@", 1)
    write(project / "package.json", {"private": True, "dependencies": {name: version}})
    lock_path = project / "package-lock.json"
    if lock is None:
        npm(project, registry, output, "install", "--package-lock-only")
        lock = read(lock_path)
    check_lock(lock, registry, name, version)
    write(lock_path, lock)
    npm(project, registry, output, "ci", "--omit=dev")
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
    return script


def report_failure(alias, stage, error, output):
    print(f"\n{stage} failed for {alias}", file=sys.stderr, flush=True)
    output.seek(0)
    shutil.copyfileobj(output, sys.stderr)
    traceback.print_exception(error, limit=0, file=sys.stderr)
    sys.stderr.flush()


def prepare(request, target):
    failed = []
    for alias, server in request["definition"]["mcpServers"].items():
        spec = server["args"][1]
        print(f"Downloading {alias} ({spec})…", file=sys.stderr, flush=True)
        with TemporaryFile(mode="w+", encoding="utf-8", errors="replace") as output:
            try:
                project = target / "tools" / alias
                project.mkdir(parents=True)
                if server["command"] == "uvx":
                    prepare_python(project, spec, output)
                else:
                    script = prepare_npm(project, alias, server, request["registry"], request.get("locks", {}).get(spec),
                                         output)
                    write(project / "entrypoint.json", script.relative_to(target.resolve()).as_posix())
            except Exception as exc:  # Installer errors belong to this tool, including malformed package metadata.
                failed.append(alias)
                report_failure(alias, "Download", exc, output)
    if failed:
        raise ValueError(f"Downloads failed for {', '.join(failed)}.")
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


def launch_arguments(root, alias, server):
    project = root / "tools" / alias
    args = server["args"]
    if server["command"] == "uvx":
        script = project / "venv/bin/python"
        allowed = project / "venv"
        if args[2] == "python":
            command = [str(script), "-I", *args[3:]]
        else:
            name = args[1].split("==", 1)[0]
            command = [str(script), "-I", RUNTIME, "console", name, *args[2:]]
    else:
        script = root / read(project / "entrypoint.json")
        allowed = project / "node_modules"
        command = [NODE, str(script), *args[2:]]
    if not script.resolve().is_relative_to(allowed.resolve()) or not script.is_file():
        raise ValueError(f"{alias}: invalid prepared executable")
    return command


def server_config(root, state, alias, server, *, probe=False):
    cwd = state / alias
    cwd.mkdir(mode=0o700, parents=True, exist_ok=True)
    command, *arguments = launch_arguments(root, alias, server)
    env = {name: value.replace("{state}", str(cwd)) for name, value in server.get("env", {}).items()}
    env["HOME"] = str(cwd)
    # Probes have no persistent state or credentials.
    if not probe:
        for name, filename in server.get("env_files", {}).items():
            path = cwd / filename
            if path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o077:
                raise ValueError(f"{alias}: credential file {filename} must be a protected regular file")
            env[name] = path.read_text(encoding="utf-8").rstrip("\r\n")
    return {"command": command, "args": arguments, "cwd": str(cwd), "env": env,
            "disabledTools": server.get("disabledTools", [])}


async def probe_servers(root):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    failed = []
    for alias, definition in read(root / "definition.json")["mcpServers"].items():
        with TemporaryFile(mode="w+", encoding="utf-8", errors="replace") as output:
            try:
                server = server_config(root, root / "state", alias, definition, probe=True)
                disabled = server.pop("disabledTools")
                async with asyncio.timeout(25):
                    async with stdio_client(StdioServerParameters(**server), errlog=output) as (receive, send):
                        async with ClientSession(receive, send) as session:
                            await session.initialize()
                            result = await session.list_tools()
                            if not any(tool.name not in disabled for tool in result.tools):
                                raise ValueError("No enabled MCP tools")
            except Exception as exc:  # MCP sessions can raise nested errors from their async task groups.
                failed.append(alias)
                report_failure(alias, "Offline verification", exc, output)
    if failed:
        raise ValueError(f"Offline verification failed for {', '.join(failed)}.")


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
            if server["command"] == "npx":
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
    for alias, server in definition["mcpServers"].items():
        launch_arguments(root, alias, server)
    return True


def run():
    mode = sys.argv[1]
    if mode == "console":
        package, name, *arguments = sys.argv[2:]
        entry = next(iter(distribution(package).entry_points.select(group="console_scripts", name=name)), None)
        if entry is None:
            raise ValueError(f"{package} does not provide console script {name}")
        sys.argv = [name, *arguments]
        return entry.load()()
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
            asyncio.run(probe_servers(sandbox))
    elif mode == "publish":
        publish(generation)
    elif mode == "locks":
        locks(sys.argv[2])
    elif mode == "check":
        return 0 if check(generation) else 3
    elif mode == "serve":
        target = Path("/tmp/mcpo.json")
        os.umask(0o077)
        servers = read(root / "definition.json")["mcpServers"]
        write(target, {"mcpServers": {alias: server_config(root, WRITABLE, alias, server)
                                      for alias, server in servers.items()}})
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
