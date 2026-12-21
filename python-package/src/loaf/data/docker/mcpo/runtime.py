"""Install, probe, publish and serve pinned npm and Python MCP packages."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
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
import warnings

# Fixed container paths: prepared packages, writable state and the runtime account.
VOL = Path("/srv/mcpo")
WRITABLE = Path("/state")
UID = 10000
NODE = "/usr/local/bin/node"
KEY = re.compile(r"[0-9a-f]{64}")
READY = "ready.json"
RUNTIME = "/opt/loaf-mcpo/runtime.py"


# Return the JSON document at this path.
def read(path):
    return json.loads(path.read_bytes())


# Write deterministic compact JSON, so prepared trees and digests stay stable.
def write(path, value):
    path.write_text(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")


# Run npm against the pinned registry with scripts disabled and a throwaway cache.
def npm(project, registry, output, *arguments):
    command = ["npm", "--registry", registry, "--ignore-scripts", "--no-audit", "--no-fund",
               "--cache", "/tmp/npm-cache", "--userconfig", "/dev/null",
               *arguments]
    subprocess.run(command, cwd=project, stdout=output, stderr=subprocess.STDOUT, check=True, timeout=300)


# Reject locks that use another registry, a link, or a missing integrity hash.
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


# Build a self-contained venv from a hash-pinned requirements lock using uv.
def prepare_python(project, spec, output):
    if not shutil.which("uv"):
        raise ValueError("The MCPO image lacks Python tool support. Rebuild it with 'loaf build' or import a compatible image with 'loaf import images'.")

    requirements = project / "requirements.in"
    requirements.write_text(spec + "\n", encoding="ascii")
    lock = project / "requirements.txt"
    environment = project / "venv"
    python = environment / "bin/python"
    subprocess.run([sys.executable, "-m", "venv", "--copies", "--without-pip", str(environment)],
                   check=True, stdout=output, stderr=subprocess.STDOUT, timeout=30)
    # Python creates a redundant lib64 link on Linux. MCPO archives carry regular files and directories.
    (environment / "lib64").unlink(missing_ok=True)

    # uv compiles a lock without building wheels or downloading a Python interpreter.
    uv = ["uv", "--no-config", "--no-python-downloads", "--cache-dir", "/tmp/uv-cache", "pip"]
    subprocess.run([*uv, "compile", "--python", str(python), "--no-build", "--generate-hashes",
                    "--output-file", str(lock), str(requirements)], stdout=output, stderr=subprocess.STDOUT,
                   check=True, timeout=300)
    subprocess.run([*uv, "sync", "--python", str(python), "--no-build", "--require-hashes",
                    "--link-mode", "copy", str(lock)], stdout=output, stderr=subprocess.STDOUT, check=True, timeout=300)


# Install the pinned npm package and return the script that starts the server.
def prepare_npm(project, alias, server, registry, lock, output):
    spec = server["args"][1]
    name, version = spec.rsplit("@", 1)
    write(project / "package.json", {"private": True, "dependencies": {name: version}})
    lock_path = project / "package-lock.json"

    # Reuse a caller-supplied lock; otherwise resolve one and pin it before installing.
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


# Print the tool's captured installer output and a short traceback to stderr.
def report_failure(alias, stage, error, output):
    print(f"\n{stage} failed for {alias}", file=sys.stderr, flush=True)
    output.seek(0)
    shutil.copyfileobj(output, sys.stderr)
    traceback.print_exception(error, limit=0, file=sys.stderr)
    sys.stderr.flush()


# Download every configured server into a staging tree, then stream it to stdout (MCP-1).
def prepare(request, target):
    servers = list(request["definition"]["mcpServers"].items())
    (target / "tools").mkdir(parents=True, exist_ok=True)

    # Announce every tool in definition order before the bounded workers start.
    for alias, server in servers:
        spec = server["args"][1]
        print(f"Downloading {alias} ({spec})…", file=sys.stderr, flush=True)

    # Install one tool while keeping its captured log open for deterministic failure reporting.
    def install(alias, server):
        output = TemporaryFile(mode="w+", encoding="utf-8", errors="replace")
        try:
            project = target / "tools" / alias
            project.mkdir()

            # uvx servers get a venv; npm servers get a node_modules tree and an entrypoint record.
            if server["command"] == "uvx":
                prepare_python(project, server["args"][1], output)
            else:
                script = prepare_npm(project, alias, server, request["registry"],
                                     request.get("locks", {}).get(server["args"][1]), output)
                write(project / "entrypoint.json", script.relative_to(target.resolve()).as_posix())
        except Exception as exc:  # Installer errors belong to this tool, including malformed package metadata.
            return exc, output
        output.close()
        return None, None

    failed = []
    results = {}
    with ThreadPoolExecutor(max_workers=2) as pool:
        for alias, server in servers:
            results[alias] = pool.submit(install, alias, server)

        # Collect in definition order so logs and diagnostics stay deterministic.
        for alias, _server in servers:
            error, output = results[alias].result()
            if error is not None:
                failed.append(alias)
                try:
                    report_failure(alias, "Download", error, output)
                finally:
                    output.close()

    if failed:
        raise ValueError(f"Downloads failed for {', '.join(sorted(failed))}.")
    write(target / "definition.json", request["definition"])
    write(target / READY, {key: request[key] for key in ("generation", "image", "registry")})

    # The host consumes this archive on stdout, so stdout must carry no log output.
    with tarfile.open(fileobj=sys.stdout.buffer, mode="w|") as tar:
        for member in sorted(target.iterdir()):
            tar.add(member, arcname=member.name)


# Refuse an archive member whose path or link leaves target.
def checked_member(member, root: Path):
    destination = Path(member.name)
    if destination.is_absolute() or ".." in destination.parts:
        raise tarfile.TarError(f"Unsafe archive path: {member.name}")
    resolved = (root / destination).resolve()
    if resolved != root and root not in resolved.parents:
        raise tarfile.TarError(f"Unsafe archive path: {member.name}")
    if member.issym():
        link = Path(member.linkname)
        target_link = (resolved.parent / link).resolve() if not link.is_absolute() else link
        if link.is_absolute() or (target_link != root and root not in target_link.parents):
            raise tarfile.TarError(f"Unsafe archive link: {member.name}")
    elif member.islnk():
        link = Path(member.linkname)
        target_link = (root / link).resolve() if not link.is_absolute() else link
        if link.is_absolute() or ".." in link.parts or (target_link != root and root not in target_link.parents):
            raise tarfile.TarError(f"Unsafe archive link: {member.name}")
    if member.isdev() or member.ischr() or member.isblk() or member.isfifo():
        raise tarfile.TarError(f"Unsafe archive member: {member.name}")
    member.mode &= 0o777
    return member


# Read the streamed archive from stdin into target and verify the generation.
def extract(target, generation):
    root = Path(target).resolve()
    with tarfile.open(fileobj=sys.stdin.buffer, mode="r|*") as tar:
        if getattr(tarfile, "data_filter", None):
            tar.extractall(target, filter="data")
        else:
            # Python 3.11.2 and older lack the extraction filters; check members before extracting each one.
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", DeprecationWarning)
                for member in tar:
                    tar.extract(checked_member(member, root), target)

    if read(target / READY)["generation"] != generation:
        raise ValueError("prepared generation does not match")


# Build the command that starts one prepared server from its staged files.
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


# Describe one server for MCPO: prepared command, private cwd, env and credential files.
def server_config(root, state, alias, server, *, probe=False):
    cwd = state / alias
    cwd.mkdir(mode=0o700, parents=True, exist_ok=True)
    command, *arguments = launch_arguments(root, alias, server)

    # Substitute the state path so each server writes under its own directory.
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


# Start every prepared server once and require at least one enabled tool.
async def probe_servers(root):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    servers = list(read(root / "definition.json")["mcpServers"].items())
    semaphore = asyncio.Semaphore(2)

    async def session_probe(server, disabled, output):
        async with stdio_client(StdioServerParameters(**server), errlog=output) as (receive, send):
            async with ClientSession(receive, send) as session:
                await session.initialize()
                result = await session.list_tools()
                if not any(tool.name not in disabled for tool in result.tools):
                    raise ValueError("No enabled MCP tools")

    # Probe one server while keeping its captured log open for deterministic failure reporting.
    async def probe(alias, definition):
        output = TemporaryFile(mode="w+", encoding="utf-8", errors="replace")
        try:
            async with semaphore:
                server = server_config(root, root / "state", alias, definition, probe=True)
                disabled = server.pop("disabledTools")

                # Cap a hung server probe so one broken tool cannot stall startup (asyncio.timeout needs 3.11+).
                await asyncio.wait_for(session_probe(server, disabled, output), 25)
        except Exception as exc:  # MCP sessions can raise nested errors from their async task groups.
            return exc, output
        output.close()
        return None, None

    results = await asyncio.gather(*(probe(alias, definition) for alias, definition in servers))

    failed = []
    for (alias, _definition), (error, output) in zip(servers, results):
        if error is not None:
            failed.append(alias)
            try:
                report_failure(alias, "Offline verification", error, output)
            finally:
                output.close()

    if failed:
        raise ValueError(f"Offline verification failed for {', '.join(sorted(failed))}.")


# Install a prepared generation, key and state volume atomically under the volume root.
def publish(generation):
    prepared = VOL / "prepared"
    prepared.mkdir(exist_ok=True)
    stage = prepared / generation

    # Build the new generation in a temporary directory, then rename it into place.
    with TemporaryDirectory(prefix=".prepare-", dir=prepared) as folder:
        new = Path(folder)
        extract(new, generation)
        new.chmod(0o755)
        key = VOL / "key"

        # Create the key and state volume once; later generations reuse them.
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


# Print the npm lock files that match the current registry, keyed by package spec.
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


# Read and validate the shared MCPO bearer key from the volume.
def token():
    key = (VOL / "key").read_text(encoding="ascii").strip()

    if not KEY.fullmatch(key):
        raise ValueError("invalid MCPO bearer key")

    return key


# Verify a published generation's files, digest and executables without starting servers.
def check(generation):
    root = VOL / "prepared" / generation
    if not (root / READY).is_file():
        return False

    metadata = read(root / READY)
    definition = read(root / "definition.json")

    # The generation names this exact definition and image, so a mismatch means stale input.
    payload = json.dumps({"definition": definition, "image": metadata["image"]},
                         sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    if (metadata["generation"] != generation or sha256(payload).hexdigest() != generation
            or not (VOL / "state").is_dir() or not token()):
        raise ValueError("invalid MCPO preparation")

    for alias, server in definition["mcpServers"].items():
        launch_arguments(root, alias, server)

    return True


# Dispatch the runtime's subcommands; serve and health run inside the MCPO container.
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

        # Write the launch config outside the read-only volume and replace this process with MCPO.
        target = Path("/tmp/mcpo.json")
        os.umask(0o077)
        servers = read(root / "definition.json")["mcpServers"]
        write(target, {"mcpServers": {alias: server_config(root, WRITABLE, alias, server)
                                      for alias, server in servers.items()}})
        os.environ["MCPO_API_KEY"] = token()
        os.execvp("mcpo", ["mcpo", "--host", "0.0.0.0", "--port", "8000", "--strict-auth", "--config", str(target)])

    # Every server must answer OpenAPI with at least one path, using the bearer key.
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


# Container entry point: report runtime errors without a traceback and exit nonzero.
if __name__ == "__main__":
    try:
        sys.exit(run())
    except (OSError, ValueError, KeyError, tarfile.TarError, subprocess.SubprocessError) as exc:
        print(f"MCPO: {exc}", file=sys.stderr)
        sys.exit(1)
