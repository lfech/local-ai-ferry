"""Prepare the launcher and its Debian host installer cache."""

from contextlib import suppress
from csv import writer
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
from platform import freedesktop_os_release, libc_ver
import re
import secrets
import shlex
import shutil
import stat
import subprocess
import sys
import sysconfig
from tempfile import NamedTemporaryFile, TemporaryDirectory, gettempdir, mkdtemp, mkstemp
from typing import Iterable, Iterator, Sequence
from urllib.parse import urlsplit
from urllib.request import urlopen

from . import assets, config, docs
from .assets import INSTALL_CACHE, LEGACY_INSTALL_CACHE, data_path
from .progress import format_bytes


PYTHON_PACKAGE_DIR = Path("python-package")
RELEASE_DIR = assets.CHECKOUT_STORAGE / "dist"
PYTHON_WHEEL_DIR = INSTALL_CACHE / "wheels"
# scripts/build-release.sh keeps its checked standalone Python downloads here for offline builds.
PYTHON_RUNTIME_DIR = INSTALL_CACHE / "python"
TOOLKIT_DIR = INSTALL_CACHE / "deb/nvidia"
DOCKER_DEB_DIR = INSTALL_CACHE / "deb/docker"
TEST_REPOSITORY_DIR = INSTALL_CACHE / "deb/test-repository"
DOCKER_PACKAGES = {
    # Debian 13 packages Docker Engine 26, Compose 2.26 and Buildx itself.
    "trixie": ("docker-cli", "docker-compose", "docker.io", "docker-buildx"),
    # Debian 12's own Docker is too old, so these come from Docker's repository.
    "bookworm": ("docker-ce", "docker-ce-cli", "containerd.io", "docker-compose-plugin", "docker-buildx-plugin"),
}
DOCKER_REPOSITORY_SUITES = {"bookworm"}
DOCKER_REPOSITORY = "https://download.docker.com/linux/debian"
DOCKER_KEY_URL = f"{DOCKER_REPOSITORY}/gpg"
# Docker's release key, fingerprint 9DC8 5822 9FC7 DD38 854A E2D8 8D81 803C 0EBF CD88.
DOCKER_KEY_SHA256 = "1500c1f56fa9e26b9b8f42452a553675796ade0807cdce11975eb98170b3a570"
WHEEL_CACHE_RECORD = ".loaf-wheel-cache.json"
TEST_REQUIREMENTS = PYTHON_PACKAGE_DIR / "tests/requirements.txt"
TEST_WHEEL_RECORD = ".loaf-test-wheel-cache.json"
TEST_APT_PACKAGES = ("python3-aiohttp", "python3-httpx", "python3-yarl")
TOOLKIT_PACKAGES = (
    "nvidia-container-toolkit",
    "nvidia-container-toolkit-base",
    "libnvidia-container-tools",
    "libnvidia-container1",
)
APT_CACHE = Path("/var/cache/apt/archives")
NVIDIA_REPOSITORY = "https://nvidia.github.io/libnvidia-container"
READ_WHEEL_INPUTS = """\
import json
from pathlib import Path
import platform
import sys
import sysconfig

try:
    import tomllib as toml
except ModuleNotFoundError:
    # Python 3.10 can use the TOML parser bundled with its pip.
    try:
        from pip._vendor import tomli as toml
    except ImportError:
        from pip._vendor import toml

metadata = toml.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
print(json.dumps([
    metadata["build-system"]["requires"], sys.version.split()[0],
    sys.implementation.name, sysconfig.get_platform(), sysconfig.get_config_var("SOABI"),
    platform.libc_ver(),
]))
"""
CHECK_VENV = """\
import os
import sys

home = getattr(sys, "_home", None)
if home and (not os.path.isdir(home) or not os.access(home, os.X_OK)):
    sys.exit(1)
print(sys.prefix)
"""


# A small local APT repository for trying apt in chat containers offline.
TEST_REPOSITORY_PREFIX = "loaf-apt-repository-"
TEST_REPOSITORY_SOURCE = "apt-test-repository.list"
# Lists the requested packages and marks the directory as loaf's test repository.
TEST_REPOSITORY_LIST = "packages.txt"
TEST_REPOSITORY_PACKAGES = ("dnsutils", "vim", "fzf", "python3-venv", "python3-setuptools", "python3-pip")
TEST_REPOSITORY_PACKAGE_LIST = "\n".join(TEST_REPOSITORY_PACKAGES) + "\n"
TEST_REPOSITORY_SCRIPT = """\
set -eu
export DEBIAN_FRONTEND=noninteractive
owner=$1
shift
apt-get -qq -o APT::Update::Error-Mode=any update
# Download the packages and the dependencies that the terminal image lacks, as apt in a chat container
# installs them. --reinstall also downloads a requested package that the image already has.
mkdir -p /tmp/archives/partial
apt-get -q -o Dir::Cache::Archives=/tmp/archives/ install -y --download-only --reinstall "$@"
cp /tmp/archives/*.deb /repository/
cd /repository
# Check the index before compressing it, so xz cannot mask a failed scan.
dpkg-scanpackages --multiversion . /dev/null > Packages
test -s Packages
xz Packages
chown -R "$owner" /repository
"""


class SetupError(ValueError):
    """The host or project prerequisites could not be prepared."""


def bundled_release() -> Path | None:
    directory = Path(sys.base_prefix).parent
    return directory if (directory / ".loaf-release").is_file() else None


LOCAL_CONFIG_HEADER = (
    "# Settings for this deployment. They override the system settings (default /etc/loaf),\n"
    "# which override the packaged defaults. Uncomment a key to change it here.\n"
    "# Set [launcher] system_config to another directory, or leave it blank to skip the system settings.\n"
)
SYSTEM_CONFIG_HEADER = (
    "# System settings for loaf. They override the packaged defaults, and a deployment's\n"
    "# config/config.ini overrides them. Uncomment a key to change it for the system deployment.\n"
)
SYSTEM_GROUP = "docker"
PREVIOUS_SUFFIX = ".old"


def config_template(header: str, displayed_defaults: dict[tuple[str, str], str] | None = None) -> str:
    """Comment out every packaged default so that lower configuration layers stay in effect."""
    displayed_defaults = dict(displayed_defaults or {})
    lines = header.splitlines()
    section = ""
    packaged = (assets.config_dir() / config.CONFIG_NAME).read_text(encoding="utf-8-sig").splitlines()
    for line in packaged:
        if header := config.SECTION_LINE.fullmatch(line):
            section = header["name"].strip()
        elif section and (setting := config.KEY_LINE.match(line.lstrip())) and not setting["comment"]:
            key = setting["key"].lower()
            value = displayed_defaults.pop((section, key), None)
            line = f"# {key} = {value}" if value is not None else f"# {line}"
        if section:
            lines.append(line)
    if displayed_defaults:
        raise ValueError(f"Unknown settings: {sorted(displayed_defaults)}")
    return "\n".join(lines) + "\n"


def create_file(target: Path, content: str, *, force: bool = False, replacement: str | None = None,
                group: int | None = None) -> None:
    """Write a new settings file. An existing one stays unless force replaces it; a replacement names what --force
    writes. Save replaced content in a private temporary directory.
    """
    if target.is_symlink() or (target.exists() and not target.is_file()):
        raise SetupError(f"{target} must be a file.")
    if target.exists() and not force:
        if replacement is not None:
            print(f"Keep the existing {target}. Add --force to replace it with {replacement}.")
        return
    replaced = target.exists()
    previous = None
    with NamedTemporaryFile("w", encoding="utf-8", dir=target.parent, prefix=f".{target.name}.", delete=False) as output:
        output.write(content)
    try:
        if replaced:
            # Copy first, so that the settings file exists at every moment.
            previous = Path(mkdtemp(prefix="loaf-config-")) / (target.name + PREVIOUS_SUFFIX)
            shutil.copy2(target, previous)
        if group is not None:
            os.chown(output.name, -1, group)
            os.chmod(output.name, 0o640)
        Path(output.name).replace(target)
    except BaseException:
        if previous is not None:
            shutil.rmtree(previous.parent, ignore_errors=True)
        raise
    finally:
        Path(output.name).unlink(missing_ok=True)
    print(f"Replaced {target}. The previous file is {previous}." if replaced else f"Created {target}.")


def prepare_configuration(directory: Path, lower: Sequence[Path], models_name: str | None = "models.ini", *,
                          force: bool = False, hint: bool = True, system: bool = False) -> None:
    """Create config.ini with every default commented out and the model list in effect.

    The model list is a copy of the highest lower layer's, so the deployment starts with the same selection.
    Existing files stay unless force replaces them.
    """
    if directory.is_symlink() or (directory.exists() and not directory.is_dir()):
        raise SetupError(f"{directory} must be a local configuration directory.")
    directory.mkdir(parents=True, exist_ok=True)
    group = directory.stat().st_gid if system else None
    header = SYSTEM_CONFIG_HEADER if system else LOCAL_CONFIG_HEADER
    create_file(directory / config.CONFIG_NAME, config_template(header), force=force,
                replacement="the commented defaults" if hint else None, group=group)
    if models_name is not None:
        source = next((layer / models_name for layer in reversed(lower) if (layer / models_name).is_file()), None)
        if source is not None:
            create_file(directory / models_name, source.read_text(encoding="utf-8"), force=force,
                        replacement=f"a copy of {source}" if hint else None, group=group)


def ensure_terminal_key(path: Path, archived_key: bytes | None = None, *, group: str | None = None,
                        force: bool = False) -> None:
    """Create the terminal server key, from a backup when given. An existing key stays unless force replaces it."""
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise SetupError(f"{path} must be a file.")
    existed = path.exists()
    if existed and not force:
        config.read_terminal_secret(path)
        print(f"Keep the existing terminal server key at {path}. Add --force to replace it.")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, pending = mkstemp(dir=path.parent, prefix=".loaf-terminal-key-")
    try:
        with os.fdopen(descriptor, "wb") as output:
            output.write(archived_key if archived_key is not None else new_terminal_key())
        protect_terminal_key(pending, group)
        if existed:
            os.replace(pending, path)
        else:
            try:
                os.link(pending, path)
            except FileExistsError:
                # Another process created the key meanwhile; it stays.
                existed = None
    finally:
        Path(pending).unlink(missing_ok=True)
    config.read_terminal_secret(path)
    if existed:
        print(f"Replaced the terminal server key at {path}. Open WebUI keeps the previous key in its saved terminal "
              "connection: update the key of that connection in Open WebUI's admin settings.")
    elif existed is not None:
        print(f"Created terminal server key at {path}.")


def protect_terminal_key(path: str | Path, group: str | None) -> None:
    """Keep a new key owner-only, or let the system deployment's group read it; never others.

    The key decides its own mode instead of following the directory, because Compose,
    run by the group's members, must read the system deployment's key.
    """
    if group is not None:
        with suppress(LookupError):
            shutil.chown(path, group=group)
            os.chmod(path, 0o640)


def new_terminal_key() -> bytes:
    return secrets.token_hex(32).encode("ascii")


def installed_toolkit() -> dict[str, tuple[str, str]]:
    if not shutil.which("dpkg-query"):
        return {}
    arch = subprocess.check_output(["dpkg", "--print-architecture"], text=True).strip()
    result = subprocess.run(
        ["dpkg-query", "-W", "-f=${Package}\t${Version}\t${Architecture}\t${db:Status-Status}\\n",
         *(f"{name}:{arch}" for name in TOOLKIT_PACKAGES)],
        capture_output=True, text=True,
    )
    packages = {}
    for line in result.stdout.splitlines():
        name, version, arch, status = line.split("\t")
        if status == "installed":
            packages[name] = version, arch
    return packages


def deb_packages(directories: Iterable[Path]) -> Iterator[tuple[tuple[str, str, str], Path]]:
    for directory in directories:
        for path in sorted(directory.glob("*.deb")):
            if path.name.split("_", 1)[0] not in TOOLKIT_PACKAGES:
                continue
            output = subprocess.check_output([
                "dpkg-deb", "--show", "--showformat=${Package} ${Version} ${Architecture}", str(path),
            ], text=True)
            name, version, arch = output.split()
            if name in TOOLKIT_PACKAGES:
                yield (name, version, arch), path


def staged_toolkit(directories: Iterable[Path]) -> list[Path]:
    arch = subprocess.check_output(["dpkg", "--print-architecture"], text=True).strip()
    versions = {}
    for (name, version, package_arch), path in deb_packages(directories):
        if package_arch == arch:
            versions.setdefault(version, {}).setdefault(name, path)
    latest = None
    for version, packages in versions.items():
        if packages.keys() >= set(TOOLKIT_PACKAGES) and (
            latest is None or subprocess.run(
                ["dpkg", "--compare-versions", version, "gt", latest], check=False,
            ).returncode == 0
        ):
            latest = version
    return list(versions[latest].values()) if latest else []


def cache_directory(project: Path, relative: Path) -> Path:
    directory = data_path(project, relative)
    if directory.resolve() != directory.absolute() or (directory.exists() and not directory.is_dir()):
        raise SetupError(f"{directory} must be a local directory.")
    return directory


def migrate_install_cache(project: Path) -> None:
    """Move the old cache when the new location has yet to be created."""
    target = cache_directory(project, INSTALL_CACHE)
    if target.exists():
        return
    for relative in (INSTALL_CACHE, LEGACY_INSTALL_CACHE):
        previous = project / relative
        if previous != target and previous.is_dir() and previous.resolve() == previous.absolute():
            target.parent.mkdir(exist_ok=True)
            previous.rename(target)
            return


def toolkit_files(project: Path, *, download_to: Path | None = None) -> list[Path]:
    """Locate the installed package versions, or a complete prepared toolkit."""
    if not shutil.which("dpkg-deb"):
        return []
    directories = [cache_directory(project, TOOLKIT_DIR)]
    installed = installed_toolkit()
    if not installed:
        return staged_toolkit(directories)
    if not all(name in installed for name in TOOLKIT_PACKAGES):
        raise SetupError("The installed NVIDIA Container Toolkit package set is incomplete.")
    if download_to is not None:
        directories.insert(0, download_to)
    candidates = dict(deb_packages([APT_CACHE, *reversed(directories)]))
    keys = [(name, *installed[name]) for name in TOOLKIT_PACKAGES]
    missing = [key for key in keys if key not in candidates]
    if missing and download_to is not None:
        subprocess.run(
            ["apt-get", "download", *(f"{name}:{arch}={version}" for name, version, arch in missing)],
            cwd=download_to, check=True,
        )
        candidates.update(deb_packages([download_to]))
        missing = [key for key in keys if key not in candidates]
    if missing:
        raise SetupError("The APT cache and the installer cache lack the packages of the installed NVIDIA toolkit "
                         f"({', '.join('_'.join(key[:2]) for key in missing)}).")
    return [candidates[key] for key in keys]


def apt(*args: str) -> None:
    prefix = [] if os.geteuid() == 0 else ["sudo"]
    options = ["--yes", "--no-remove"] if "install" in args else []
    subprocess.run([*prefix, "apt-get", *options, *args], check=True)


def add_nvidia_repository() -> None:
    prefix = [] if os.geteuid() == 0 else ["sudo"]
    sources = Path("/etc/apt/sources.list.d")
    repository = "loaf-nvidia-container-toolkit"
    keyring = f"/usr/share/keyrings/{repository}.asc"
    arch = subprocess.check_output(["dpkg", "--print-architecture"], text=True).strip()
    with TemporaryDirectory(prefix="loaf-apt-") as folder:
        directory = Path(folder)
        key = directory / "nvidia.asc"
        with urlopen(f"{NVIDIA_REPOSITORY}/gpgkey", timeout=30) as response, key.open("wb") as output:
            shutil.copyfileobj(response, output)
        source = directory / f"{repository}.list"
        source.write_text(f"deb [signed-by={keyring}] {NVIDIA_REPOSITORY}/stable/deb/{arch} /\n", encoding="utf-8")
        subprocess.run([*prefix, "install", "-m", "0644", str(key), keyring], check=True)
        subprocess.run([
            *prefix, "install", "-m", "0644", str(source), str(sources / source.name),
        ], check=True)


def install_toolkit(project: Path, *, allow_downloads: bool = True) -> None:
    cache = cache_directory(project, TOOLKIT_DIR)
    with TemporaryDirectory(prefix="loaf-toolkit-", dir=assets.disk_temp_dir()) as folder:
        staging = Path(folder)
        installed = installed_toolkit()
        if not shutil.which("nvidia-ctk") or not all(name in installed for name in TOOLKIT_PACKAGES):
            packages = staged_toolkit([cache])
            if packages:
                print(f"Install NVIDIA Toolkit from local packages in {packages[0].parent}…", file=sys.stderr, flush=True)
                # Let APT stage the local files with package repositories disabled.
                sources = staging / "sources.list"
                sources.touch()
                apt(
                    "install", "--no-install-recommends", "-o", f"Dir::Etc::sourcelist={sources}",
                    "-o", f"Dir::Etc::sourceparts={staging}", *(str(path.absolute()) for path in packages),
                )
            elif allow_downloads:
                apt("update")
                candidate = subprocess.run(
                    ["apt-cache", "show", TOOLKIT_PACKAGES[0]], capture_output=True,
                )
                if candidate.returncode or not candidate.stdout:
                    add_nvidia_repository()
                    apt("update")
                apt("install", "--no-install-recommends", *TOOLKIT_PACKAGES)
            else:
                raise SetupError(f"NVIDIA toolkit installers for this host are missing from {cache}.")
            print("Toolkit installed. Configure the Docker runtime if needed. See docs/installation.md.")
        files = toolkit_files(project, download_to=staging if allow_downloads else None)
        if not files:
            print("The existing toolkit is available. No Debian installer packages were found for backup.")
            return
        cache.mkdir(parents=True, exist_ok=True)
        for path in files:
            target = cache / path.name
            if target.is_file() and not target.is_symlink() and target.samefile(path):
                continue
            with TemporaryDirectory(prefix=".loaf-toolkit-", dir=cache) as pending:
                temporary = Path(pending) / path.name
                shutil.copyfile(path, temporary)
                temporary.replace(target)
    print(f"NVIDIA toolkit installers ready in {cache}")


def docker_release() -> str:
    release = freedesktop_os_release()
    suite = release.get("VERSION_CODENAME", "")
    if release.get("ID") != "debian" or suite not in DOCKER_PACKAGES:
        raise SetupError("setup docker-deps requires Debian 12 (bookworm) or 13 (trixie). "
                         "See docs/debian.md for other Docker installations.")
    return suite


def package_architecture() -> str:
    architecture = subprocess.check_output(["dpkg", "--print-architecture"], text=True).strip()
    if not re.fullmatch(r"[a-z0-9-]+", architecture):
        raise SetupError("Could not determine the Debian package architecture.")
    return architecture


def docker_cache(project: Path, suite: str) -> Path:
    return cache_directory(project, DOCKER_DEB_DIR / f"{suite}-{package_architecture()}")


def apt_source_hosts(text: str, suffix: str) -> set[str]:
    """Return the repository hosts of an APT .list or deb822 .sources file.

    Parsing the URI host instead of searching the text avoids the incomplete URL
    substring check that CodeQL reports as py/incomplete-url-substring-sanitization.
    """
    hosts = set()
    if suffix == ".sources":
        values = (line.partition(":")[2] for line in text.splitlines() if line.startswith("URIs:"))
        for value in values:
            for url in value.split():
                if host := urlsplit(url).hostname:
                    hosts.add(host)
        return hosts
    for line in text.splitlines():
        words = line.split()
        if not words or words[0].startswith("#") or words[0] not in ("deb", "deb-src"):
            continue
        for word in words[1:]:
            if word.startswith("["):
                continue
            if host := urlsplit(word).hostname:
                hosts.add(host)
            break
    return hosts


def docker_sources(staging: Path, suite: str) -> list[str]:
    """Return APT options for a private package state that leaves the host's sources unchanged."""
    lists = staging / "lists"
    (lists / "partial").mkdir(parents=True)
    parts = staging / "sources.list.d"
    parts.mkdir()
    for source in sorted(Path("/etc/apt/sources.list.d").glob("*")):
        if source.suffix in (".list", ".sources") and source.is_file():
            text = source.read_text(encoding="utf-8", errors="replace")
            # Docker's repository is added below with the pinned key.
            if suite in DOCKER_REPOSITORY_SUITES and "download.docker.com" in apt_source_hosts(text, source.suffix):
                continue
            (parts / source.name).write_text(text, encoding="utf-8")
    if suite in DOCKER_REPOSITORY_SUITES:
        try:
            with urlopen(DOCKER_KEY_URL, timeout=30) as response:
                key = response.read(1024 * 1024)
        except OSError as exc:
            raise SetupError(f"Cannot download Docker's repository key from {DOCKER_KEY_URL}: {exc}. "
                             "Check the network connection and that ca-certificates is installed.") from exc
        if sha256(key).hexdigest() != DOCKER_KEY_SHA256:
            raise SetupError(f"Docker's repository key from {DOCKER_KEY_URL} does not match the pinned SHA-256.")
        (staging / "docker.asc").write_bytes(key)
        (parts / "loaf-docker.list").write_text(
            f"deb [arch={package_architecture()} signed-by={staging / 'docker.asc'}] {DOCKER_REPOSITORY} {suite} stable\n",
            encoding="utf-8",
        )
    return [
        "-o", "Debug::NoLocking=true", "-o", "APT::Sandbox::User=root",
        "-o", f"Dir::State::lists={lists}", "-o", f"Dir::Etc::sourceparts={parts}",
        "-o", "Dir::Cache::pkgcache=", "-o", "Dir::Cache::srcpkgcache=",
    ]


def download_docker_packages(cache: Path, suite: str) -> None:
    """Resolve the package dependencies independently of the preparation host's installed packages."""
    wanted = DOCKER_PACKAGES[suite]
    cache.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".loaf-docker-", dir=cache.parent) as folder:
        staging = Path(folder)
        status = staging / "status"
        status.touch()
        packages = staging / "packages"
        packages.mkdir()
        options = [*docker_sources(staging, suite), "-o", f"Dir::State::status={status}",
                   "-o", f"Dir::Cache::archives={packages}"]
        subprocess.run(["apt-get", *options, "update"], check=True)
        subprocess.run([
            "apt-get", "--yes", "--no-remove", "--no-install-recommends", "--download-only", *options,
            "install", *wanted,
        ], check=True)
        with (packages / "Packages").open("w", encoding="utf-8") as index:
            found = set()
            for path in sorted(packages.glob("*.deb")):
                control = subprocess.check_output(["dpkg-deb", "--field", str(path)], text=True).rstrip()
                found.update(re.findall(r"(?m)^Package: (\S+)$", control))
                index.write(f"{control}\nFilename: ./{path.name}\nSize: {path.stat().st_size}\n"
                            f"SHA256: {file_digest(path)}\n\n")
            if not set(wanted) <= found:
                raise SetupError("APT did not download a complete Debian Docker package set.")
        partial = packages / "partial"
        if partial.is_dir():
            partial.rmdir()
        packages.rename(cache)


def install_docker_packages(cache: Path, packages: tuple[str, ...]) -> None:
    with TemporaryDirectory(prefix="loaf-docker-apt-") as folder:
        directory = Path(folder)
        sources = directory / "sources.list"
        sources.write_text(f"deb [trusted=yes] {cache.as_uri()} ./\n", encoding="utf-8")
        lists = directory / "lists"
        lists.mkdir()
        options = (
            "-o", f"Dir::Etc::sourcelist={sources}", "-o", "Dir::Etc::sourceparts=-",
            "-o", f"Dir::State::lists={lists}", "-o", "APT::Get::List-Cleanup=false",
        )
        apt("update", *options)
        apt("install", "--no-install-recommends", *options, *packages)


def prepare_docker(project: Path, *, allow_downloads: bool = True) -> None:
    suite = docker_release()
    cache = docker_cache(project, suite)
    if not cache.exists():
        if not allow_downloads:
            raise SetupError(f"Docker installers for this host are missing from the backup: {cache}.")
        print("Download Debian Docker packages and their dependencies…", file=sys.stderr, flush=True)
        download_docker_packages(cache, suite)
    if not (cache / "Packages").is_file() or (cache / "Packages").is_symlink():
        raise SetupError(f"Incomplete Docker installer cache at {cache}.")
    print(f"Debian Docker installers ready in {cache}")
    if shutil.which("dockerd") and all(command_works(command) for command in (
        ["docker", "--version"], ["docker", "compose", "version"], ["docker", "buildx", "version"],
    )):
        print("Docker Engine, Compose and Buildx are already installed.")
    else:
        print("Install Debian Docker packages from the local cache…", file=sys.stderr, flush=True)
        install_docker_packages(cache, DOCKER_PACKAGES[suite])


def docker_installer_files(project: Path) -> Iterator[Path]:
    directory = cache_directory(project, DOCKER_DEB_DIR)
    for cache in sorted(directory.glob("*")):
        index = cache / "Packages"
        if not cache.is_symlink() and index.is_file() and not index.is_symlink():
            yield index
            yield from (path for path in sorted(cache.glob("*.deb")) if path.is_file() and not path.is_symlink())


def interpreter_works(python: Path, environment: Path) -> bool:
    try:
        result = subprocess.run(
            [str(python), "-I", "-c", CHECK_VENV],
            capture_output=True, text=True,
        )
    except OSError:
        return False
    return result.returncode == 0 and Path(result.stdout.strip()).resolve() == environment


def command_works(command: list[str]) -> bool:
    try:
        return subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
    except OSError:
        return False


def ensure_venv_support(python: Path) -> None:
    probe = subprocess.run(
        [str(python), "-I", "-c", "import ensurepip, venv"], capture_output=True,
    )
    if probe.returncode == 0:
        return
    if shutil.which("dpkg-query") and subprocess.run(
        ["dpkg-query", "-S", str(python.resolve())], capture_output=True,
    ).returncode == 0:
        version = subprocess.check_output([
            str(python), "-I", "-c", 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")',
        ], text=True).strip()
        apt("install", f"python{version}-venv")
    else:
        raise SetupError(f"{python} lacks ensurepip or venv support. Select a Python build that includes both.")


def environment_relocated(environment: Path) -> bool:
    config = environment / "pyvenv.cfg"
    if not config.is_file():
        return False
    for line in config.read_text(encoding="utf-8").splitlines():
        if line.startswith("command = "):
            return not line.endswith(f" {environment}")
    # Python 3.10 may record the creation path only in the activation script.
    activate = environment / "bin/activate"
    if activate.is_file():
        for line in activate.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("VIRTUAL_ENV="):
                try:
                    fields = shlex.split(line.partition("=")[2])
                except ValueError:
                    return True
                if len(fields) == 1 and Path(fields[0]).is_absolute():
                    return Path(fields[0]) != environment
    return False


def pip_command(python: Path) -> list[str]:
    return [str(python), "-I", "-m", "pip", "--disable-pip-version-check", "--no-input"]


def venv_python(environment: Path) -> Path:
    return environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def local_pip_environment() -> dict[str, str]:
    # Keep configured indexes and extra links out of local-only pip calls.
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("PIP_")}
    env["PIP_CONFIG_FILE"] = os.devnull
    return env


def run_python_step(command: list[str], *, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
    )


def check_python_step(result: subprocess.CompletedProcess[str]) -> None:
    if result.returncode and result.stdout:
        print(result.stdout.rstrip(), file=sys.stderr, flush=True)
    result.check_returncode()


def file_digest(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def package_digest(source: Path) -> str:
    digest = sha256()
    for path in sorted(source.rglob("*")):
        if path.is_file():
            digest.update(os.fsencode(path.relative_to(source)) + b"\0")
            digest.update(bytes.fromhex(file_digest(path)))
    return digest.hexdigest()


def wheels_are_current(wheels: Path, inputs: dict, record: str = WHEEL_CACHE_RECORD) -> bool:
    manifest = wheels / record
    if manifest.is_symlink():
        return False
    try:
        record = json.loads(manifest.read_bytes())
    except (FileNotFoundError, ValueError):
        return False
    if not isinstance(record, dict) or record.get("inputs") != inputs:
        return False
    expected = record.get("wheels")
    existing = {path.name: path for path in wheels.glob("*.whl") if path.is_file() and not path.is_symlink()}
    return isinstance(expected, dict) and bool(expected) and expected.keys() <= existing.keys() and all(
        file_digest(existing[name]) == digest for name, digest in expected.items()
    )


def prepare_python_wheels(project: Path, python: Path | None = None, *, allow_downloads: bool = False) -> Path:
    """Export the current launcher and its declared requirements as wheels."""
    if python is None:
        environment = project / ".venv"
        python = venv_python(environment)
        current_python = Path(sys.executable)
        if not interpreter_works(python, environment):
            if current_python.is_relative_to(environment):
                raise SetupError("The project virtualenv needs repair. Run loaf install with the host's Python.")
            python = current_python
        elif not command_works([*pip_command(python), "--version"]):
            python = current_python
    wheels = cache_directory(project, PYTHON_WHEEL_DIR)
    package = project / PYTHON_PACKAGE_DIR
    generated = shutil.ignore_patterns("wheels", "deb", "build", "dist", "*.egg-info", "__pycache__")

    def ignore_build_files(directory: str, names: list[str]) -> set[str]:
        ignored = generated(directory, names)
        if Path(directory) == package:
            ignored.add("tests")
        return ignored

    wheels.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".loaf-wheels-", dir=wheels) as folder:
        staging = Path(folder)
        # Build a fresh source copy so an old setuptools build cannot leak into the wheel.
        source = staging / "source"
        shutil.copytree(package, source, ignore=ignore_build_files)
        build_requirements, *interpreter = json.loads(subprocess.check_output([
            str(python), "-I", "-c", READ_WHEEL_INPUTS, str(source / "pyproject.toml"),
        ]))
        inputs = {"project": package_digest(source), "python": interpreter}
        if wheels_are_current(wheels, inputs):
            print("Reuse the cached Python wheels.", file=sys.stderr, flush=True)
            return wheels

        print("Build the launcher wheel and cache Python requirements…", file=sys.stderr, flush=True)
        command = [
            *pip_command(python), "wheel", "--wheel-dir", str(staging),
            "--find-links", str(wheels), "--find-links", str(staging),
        ]
        if (release := bundled_release()) is not None:
            command.extend(("--find-links", str(release / "wheels")))
        # Build and runtime requirements have separate environments and can use different versions.
        for requirements in (build_requirements, [str(source)]):
            if not requirements:
                continue
            result = run_python_step(
                [*command, "--no-index", "--", *requirements], env=local_pip_environment(),
            )
            if result.returncode == 0:
                continue
            if not allow_downloads:
                raise SetupError(
                    "Cannot export Python wheels from the local cache. "
                    "Prepare them while connected as described in docs/installation.md.\n"
                    + result.stdout.rstrip()
                )
            print("Fetch missing Python requirements…", file=sys.stderr, flush=True)
            check_python_step(run_python_step([*command, "--", *requirements]))
        publish_wheels(staging, wheels, WHEEL_CACHE_RECORD, inputs)
    return wheels


def publish_wheels(staging: Path, wheels: Path, record_name: str, inputs: dict) -> None:
    """Move complete staged wheels into the cache, then record their digests."""
    built = sorted(staging.glob("*.whl"))
    record = staging / record_name
    record.write_text(json.dumps({
        "inputs": inputs, "wheels": {wheel.name: file_digest(wheel) for wheel in built},
    }), encoding="utf-8")
    for wheel in built:
        wheel.replace(wheels / wheel.name)
    record.replace(wheels / record.name)


def system_test_environment(project: Path) -> Path:
    return project / f".test-venv-{os.geteuid()}"


def trusted_system_test_environment(project: Path) -> Path:
    """Locate the user's private test environment inside package-owned directories."""
    environment = system_test_environment(project)
    info = project.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or not info.st_mode & stat.S_ISVTX:
        raise SetupError(f"Expected a package-owned sticky directory at {project}.")
    if environment.is_symlink() or (environment.exists() and (
            not environment.is_dir() or environment.stat().st_uid != os.geteuid()
            or environment.stat().st_mode & 0o077)):
        raise SetupError(f"Expected an owner-only test environment at {environment}.")
    return environment


def install_test_packages(project: Path, *, system: bool = False) -> None:
    """Prepare the pinned dependencies for the selected test environment."""
    requirements = (assets.SYSTEM_TEST_SOURCE if system else project) / TEST_REQUIREMENTS
    if not requirements.is_file():
        # A restored archive carries the pinned requirements next to its wheels.
        staged = data_path(project, INSTALL_CACHE) / "tests/requirements.txt"
        if staged.is_file():
            requirements = staged
    if not requirements.is_file():
        raise SetupError(f"No test requirements at {requirements}. Run setup tests in the loaf source checkout.")
    if sys.version_info < (3, 11):
        raise SetupError("The terminal server API tests require Python 3.11 or newer, like the terminal image.")
    # The standalone runtime already ships pip but no ensurepip, so it installs into a private target.
    standalone = not system and assets.standalone_executable() is not None
    if sys.prefix == sys.base_prefix and not system and not standalone:
        raise SetupError("Run setup tests with the virtualenv that runs loaf test, for example .venv/bin/loaf setup tests.")
    python = Path(sys.executable)
    if system:
        environment = trusted_system_test_environment(project)
    elif standalone:
        environment = data_path(project, Path("dist/tests")) / "packages"
    else:
        environment = Path(sys.prefix)
    if system:
        if environment.exists() and not (environment / "pyvenv.cfg").is_file():
            raise SetupError(f"{environment} is not a local Python virtualenv.")
        if not venv_python(environment).is_file():
            ensure_venv_support(python)
            created = not environment.exists()
            try:
                environment.mkdir(mode=0o700, exist_ok=True)
                subprocess.run([str(python), "-I", "-m", "venv", "--system-site-packages", str(environment)],
                               check=True)
            except BaseException:
                if created:
                    shutil.rmtree(environment, ignore_errors=True)
                raise
        python = venv_python(environment)
        print("Install Debian test packages with APT…", file=sys.stderr, flush=True)
        try:
            apt("install", "--no-install-recommends", *TEST_APT_PACKAGES)
        except (OSError, subprocess.CalledProcessError) as exc:
            print(f"Continuing with the test wheel cache after the APT install failed: {exc}",
                  file=sys.stderr, flush=True)
    wheels = cache_directory(project, PYTHON_WHEEL_DIR)
    inputs = {
        "requirements": file_digest(requirements),
        "python": [sys.version.split()[0], sys.implementation.name, sysconfig.get_platform(),
                   sysconfig.get_config_var("SOABI"), list(libc_ver())],
    }
    if wheels_are_current(wheels, inputs, TEST_WHEEL_RECORD):
        print("Reuse the cached test package wheels.", file=sys.stderr, flush=True)
    else:
        wheels.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix=".loaf-wheels-", dir=wheels) as folder:
            staging = Path(folder)
            command = [*pip_command(python), "wheel", "--wheel-dir", str(staging), "--find-links", str(wheels),
                       "--requirement", str(requirements)]
            print("Cache the test package wheels…", file=sys.stderr, flush=True)
            if run_python_step([*command, "--no-index"], env=local_pip_environment()).returncode:
                print("Fetch the missing test packages and their requirements…", file=sys.stderr, flush=True)
                check_python_step(run_python_step(command))
            publish_wheels(staging, wheels, TEST_WHEEL_RECORD, inputs)
    print("Install the test packages from the wheel cache…", file=sys.stderr, flush=True)
    install = [*pip_command(python), "install", "--no-index", "--find-links", str(wheels), "--requirement", str(requirements)]
    if standalone:
        # Replace the target so packages removed from the requirements do not linger.
        shutil.rmtree(environment, ignore_errors=True)
        environment.mkdir(parents=True, exist_ok=True)
        install = [*install, "--target", str(environment)]
    check_python_step(run_python_step(install, env=local_pip_environment()))
    # CodeQL py/clear-text-logging-sensitive-data: environment is a directory
    # path; the requirements and pip command carry no key material.
    print(f"Test packages ready in {environment}")


def install_python(project: Path) -> None:
    environment = project / ".venv"
    if environment.is_symlink() or (environment.exists() and not (environment / "pyvenv.cfg").is_file()):
        raise SetupError(f"{environment} is not a local Python virtualenv.")
    if environment.exists() and os.geteuid() != 0 and environment.stat().st_uid != os.geteuid():
        raise SetupError(f"{environment} belongs to UID {environment.stat().st_uid}, so setup cannot replace it. "
                         f"Remove it with sudo rm -rf {shlex.quote(str(environment))} and run setup again.")
    python = venv_python(environment)
    rebuild = environment_relocated(environment) or not interpreter_works(python, environment)
    previous = None
    if rebuild:
        base = Path(getattr(sys, "_base_executable", sys.executable)).resolve()
        ensure_venv_support(base)
        if environment.exists():
            device = project.stat().st_dev
            staging = assets.disk_temp_dir()
            if staging.stat().st_dev != device:
                # Renaming the old environment requires staging on the same filesystem.
                temporary = Path(gettempdir()).resolve()
                staging = temporary if temporary.stat().st_dev == device else project
            previous = Path(mkdtemp(prefix=".loaf-venv-", dir=staging)) / ".venv"
            try:
                environment.rename(previous)
            except OSError:
                previous.parent.rmdir()
                raise
    try:
        if rebuild:
            print("Create the project virtualenv…", file=sys.stderr, flush=True)
            check_python_step(run_python_step([str(base), "-m", "venv", str(environment)]))
        entry = environment / "bin/loaf"
        pip = pip_command(python)
        if not command_works([*pip, "--version"]):
            ensure_venv_support(Path(getattr(sys, "_base_executable", sys.executable)).resolve())
            print("Install pip in the project virtualenv…", file=sys.stderr, flush=True)
            check_python_step(run_python_step([str(python), "-I", "-m", "ensurepip"]))
        wheels = prepare_python_wheels(project, python, allow_downloads=True)
        marker = environment / ".loaf-editable"
        package = project / PYTHON_PACKAGE_DIR
        metadata = file_digest(package / "pyproject.toml").encode("ascii")
        # Editable installs track source changes. Package metadata still needs reinstalling when it changes.
        if (
            marker.is_file() and not marker.is_symlink() and marker.read_bytes() == metadata
            and os.access(entry, os.X_OK)
            and command_works([*pip, "check"])
            and command_works([
                str(python), "-I", "-c",
                "from pathlib import Path; import loaf, sys; sys.exit(Path(loaf.__file__).resolve() != Path(sys.argv[1]))",
                str((package / "src/loaf/__init__.py").resolve()),
            ])
        ):
            print("The editable launcher is already installed.", file=sys.stderr, flush=True)
        else:
            print("Install the editable launcher from the checkout and cached wheels…", file=sys.stderr, flush=True)
            marker.unlink(missing_ok=True)
            check_python_step(run_python_step([
                *pip, "install", "--no-index", "--find-links", str(wheels), "-e", str(package),
            ], env=local_pip_environment()))
            marker.write_bytes(metadata)
    except BaseException:
        if rebuild:
            with suppress(FileNotFoundError):
                shutil.rmtree(environment)
            if previous:
                previous.rename(environment)
                previous.parent.rmdir()
        raise
    if previous:
        print(f"Previous virtualenv saved in {previous}")
    print(f"Python wheels ready in {wheels}")
    print(f"Launcher ready: {shlex.quote(str(environment / 'bin/loaf'))}")


# The setup parts that prepare host packages and a source checkout's virtualenv, in their order.
HOST_PARTS = ("docker-deps", "venv", "toolkit")


def install(project: Path, parts: Sequence[str] = ("venv", "toolkit"), *, allow_root: bool = False) -> None:
    """Prepare the selected host parts of a source checkout: Docker packages, the virtualenv and the toolkit."""
    if sys.platform != "linux" or not shutil.which("apt-get"):
        raise SetupError("loaf install requires Debian with APT (native or WSL2).")
    if not (project / PYTHON_PACKAGE_DIR / "pyproject.toml").is_file():
        raise SetupError(f"No Python package found in {project}.")
    owner = project.stat().st_uid
    if os.geteuid() == 0 and owner != 0 and not allow_root:
        # Root would own the virtualenv and caches and link them to its own Python.
        raise SetupError(f"{project} belongs to UID {owner}. Run setup as that user, which uses sudo for the APT "
                         "steps, or add --allow-root to prepare the checkout as root anyway.")
    if "docker-deps" in parts:
        prepare_docker(project)
    if "venv" in parts:
        print("Prepare the Python environment and wheel cache…", file=sys.stderr, flush=True)
        install_python(project)
    if "toolkit" in parts:
        print("Prepare the NVIDIA Container Toolkit…", file=sys.stderr, flush=True)
        install_toolkit(project)


def test_repository_hint(target: Path, config_file: Path) -> str:
    return (f"To use the repository, edit {config_file} and set:\n"
            f"  [terminal_server]\n  apt_repository_dir = {target}\n"
            f"Optional APT source file: {target / TEST_REPOSITORY_SOURCE}\n"
            "Loaf uses the repository directly. Set apt_source_file to that file if you want to use it explicitly.\n"
            "For offline use with only this repository, set apt_keep_default_sources = false.\n"
            "Apply the settings with loaf restart or loaf run. In the chat terminal, run:\n"
            f"  apt-get update && apt-get install {' '.join(TEST_REPOSITORY_PACKAGES)}")


def create_test_repository(image: str, config_file: Path, *, directory: Path | None = None,
                           force: bool = False) -> None:
    """Download packages into a flat APT repository and print how to configure it."""
    target = directory
    if target is not None:
        marker = target / TEST_REPOSITORY_LIST
        if target.is_symlink() or (target.exists() and not (
            target.is_dir() and marker.is_file() and not marker.is_symlink()
            and marker.read_text(encoding="utf-8", errors="replace") == TEST_REPOSITORY_PACKAGE_LIST
        )):
            raise SetupError(f"{target} exists and is not a loaf test repository. Choose another directory.")
        if target.exists() and not force:
            if not all((target / name).is_file() for name in ("Packages.xz", TEST_REPOSITORY_SOURCE)):
                raise SetupError(f"{target} is incomplete. Use --force to rebuild it.")
            print(f"Keep the existing {target}. Add --force to download it again.")
            print(test_repository_hint(target, config_file))
            return
    inspect = subprocess.run(["docker", "image", "inspect", image], stdout=subprocess.DEVNULL,
                             stderr=subprocess.PIPE, text=True)
    if inspect.returncode:
        detail = (inspect.stderr or "").strip()
        if detail and "No such image" not in detail and "No such object" not in detail:
            raise SetupError(f"Cannot inspect the terminal image {image}: {detail}")
        raise SetupError(f"The terminal image {image} is missing. Enable [terminal_server] and run loaf build first.")
    packages = " ".join(TEST_REPOSITORY_PACKAGES)
    print(f"Download {packages} and the dependencies that {image} lacks…", file=sys.stderr, flush=True)
    parent = target.parent if target is not None else Path(gettempdir()).resolve()
    parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".loaf-repository-", dir=parent) as folder:
        staging = Path(folder) / "repository"
        staging.mkdir()
        mount = StringIO()
        writer(mount, lineterminator="").writerow(["type=bind", f"source={staging}", "target=/repository"])
        # Chat containers run the terminal image: the same Debian release, architecture and installed packages.
        subprocess.run([
            "docker", "run", "--rm", "--pull", "never", "--user", "0:0", "--entrypoint", "/bin/sh",
            "--mount", mount.getvalue(), image, "-c", TEST_REPOSITORY_SCRIPT,
            "loaf-test-repository", f"{os.getuid()}:{os.getgid()}", *TEST_REPOSITORY_PACKAGES,
        ], check=True)
        files = [path.stat().st_size for path in staging.glob("*.deb")]
        if not files or not (staging / "Packages.xz").is_file():
            raise SetupError("The terminal image did not produce an APT repository.")
        (staging / TEST_REPOSITORY_LIST).write_text(TEST_REPOSITORY_PACKAGE_LIST, encoding="utf-8")
        (staging / TEST_REPOSITORY_SOURCE).write_text("deb [trusted=yes] file:/run/loaf-apt/repository ./\n",
                                                     encoding="utf-8")
        staging.chmod(0o755)
        if target is None:
            target = Path(mkdtemp(prefix=TEST_REPOSITORY_PREFIX, dir=parent))
            try:
                staging.replace(target)
            except BaseException:
                target.rmdir()
                raise
        else:
            previous = Path(folder) / "previous"
            if target.exists():
                target.rename(previous)
            try:
                staging.rename(target)
            except BaseException:
                if previous.exists():
                    previous.rename(target)
                raise
    print(f"Test APT repository in {target}: {len(files)} Debian package{'' if len(files) == 1 else 's'}, "
          f"{format_bytes(sum(files))}.\nIt holds these packages and the dependencies that the terminal image lacks:")
    for package in TEST_REPOSITORY_PACKAGES:
        print(f"  {package}")
    print(test_repository_hint(target, config_file))
