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

from . import assets, config, locks, signing
from .assets import INSTALL_CACHE, data_path
from .progress import format_bytes


PYTHON_PACKAGE_DIR = Path("python-package")
RELEASE_DIR = assets.CHECKOUT_STORAGE / "dist"
PYTHON_WHEEL_DIR = INSTALL_CACHE / "wheels"
# scripts/build-release.sh keeps its checked standalone Python downloads here for offline builds.
PYTHON_RUNTIME_DIR = INSTALL_CACHE / "python"
TOOLKIT_DIR = INSTALL_CACHE / "deb/nvidia"
DOCKER_DEB_DIR = INSTALL_CACHE / "deb/docker"
TEST_REPOSITORY_DIR = INSTALL_CACHE / "deb/test-repository"
# The Debian packages that give the host Python its venv support, for setting up a copied checkout offline.
PYTHON_VENV_DEB_DIR = INSTALL_CACHE / "deb/python"
DEBIAN_DOCKER = ("docker-cli", "docker-compose", "docker.io", "docker-buildx")
DOCKER_CE = ("docker-ce", "docker-ce-cli", "containerd.io", "docker-compose-plugin", "docker-buildx-plugin")
# The packages of a host without Docker. Debian 13 packages Docker Engine 26, Compose 2.26 and Buildx itself;
# Debian 12's own Docker is too old, so its packages come from Docker's repository.
DOCKER_PACKAGES = {"trixie": DEBIAN_DOCKER, "bookworm": DOCKER_CE}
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
NVIDIA_KEY_URL = f"{NVIDIA_REPOSITORY}/gpgkey"
# NVIDIA's container toolkit repository key, fingerprint C95B 321B 61E8 8C18 09C4 F759 DDCA E044 F796 ECB0.
NVIDIA_KEY_SHA256 = "c880576d6cf75a48e5027a871bac70fd0421ab07d2b55f30877b21f1c87959c9"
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


# Setup failures surface as ValueError so callers can report them without a traceback.
class SetupError(ValueError):
    """The host or project prerequisites could not be prepared."""


# A skipped part is not an error: the caller decides whether its absence matters.
class PartUnavailable(SetupError):
    """A setup part does not apply to this host or deployment yet. Setup without part names skips it."""


# Locate a bundled release by its marker next to the base interpreter, if this build has one.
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
SYSTEM_GROUP = locks.SHARED_GROUP
PREVIOUS_SUFFIX = ".old"


# Render every packaged default as a comment so lower configuration layers keep their values.
def config_template(header: str, displayed_defaults: dict[tuple[str, str], str] | None = None) -> str:
    """Comment out every packaged default so that lower configuration layers stay in effect.

    The packaged config.ini can list commented alternatives of a key, such as other image recipes. Once every
    line is commented, a marker line names the one that is the packaged default. displayed_defaults shows an
    installation's own value instead, for example the system key path.
    """
    displayed_defaults = dict(displayed_defaults or {})
    packaged = (assets.config_dir() / config.CONFIG_NAME).read_text(encoding="utf-8-sig").splitlines()

    # First pass: remember which keys have commented alternatives, per section.
    alternatives, section = set(), ""
    for line in packaged:
        if heading := config.SECTION_LINE.fullmatch(line):
            section = heading["name"].strip()
        elif section and (setting := config.KEY_LINE.match(line.lstrip())) and setting["comment"]:
            alternatives.add((section, setting["key"].lower()))

    # Second pass: comment active keys, marking the packaged default among alternatives.
    lines = header.splitlines()
    section = ""
    for line in packaged:
        if heading := config.SECTION_LINE.fullmatch(line):
            section = heading["name"].strip()
        elif section and (setting := config.KEY_LINE.match(line.lstrip())) and not setting["comment"]:
            key = setting["key"].lower()
            value = displayed_defaults.pop((section, key), None)
            if (section, key) in alternatives:
                lines.append(f"# Packaged default; the other {key} lines are alternatives:")
            line = f"# {key} = {value}" if value is not None else f"# {line}"
        if section:
            lines.append(line)

    # Every displayed value must name a real packaged key, or the caller passed a typo.
    if displayed_defaults:
        raise ValueError(f"Unknown settings: {sorted(displayed_defaults)}")

    return "\n".join(lines) + "\n"


# Write a settings file atomically and keep the replaced copy recoverable (SET-2).
def create_file(target: Path, content: str, *, force: bool = False, replacement: str | None = None,
                group: int | None = None) -> str | None:
    """Write a new settings file. An existing one stays unless force replaces it; a replacement names what --force
    writes. Save replaced content in a private temporary directory. Return "kept" when the file stays.
    """
    if target.is_symlink() or (target.exists() and not target.is_file()):
        raise SetupError(f"{target} must be a file.")

    # Without force, an existing file wins and only a hint names the replacement.
    if target.exists() and not force:
        if replacement is not None:
            print(f"Kept {target}. Add --force to replace it with {replacement}.")
        return "kept"

    replaced = target.exists()
    previous = None
    with NamedTemporaryFile("w", encoding="utf-8", dir=target.parent, prefix=f".{target.name}.", delete=False) as output:
        output.write(content)

    try:
        if replaced:
            # Copy first, so that the settings file exists at every moment.
            previous = Path(mkdtemp(prefix="loaf-config-")) / (target.name + PREVIOUS_SUFFIX)
            shutil.copy2(target, previous)

        # A system deployment's file must be group-readable for Compose members.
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

    print(f"Note: Replaced {target}. The previous file is {previous}." if replaced else f"Created {target}.")

    return None


# Create a deployment's config directory seeded from the highest lower layer.
def prepare_configuration(directory: Path, lower: Sequence[Path], models_name: str | None = "models.ini", *,
                          force: bool = False, hint: bool = True, system: bool = False) -> str | None:
    """Create config.ini with every default commented out and the model list in effect.

    The model list is a copy of the highest lower layer's, so the deployment starts with the same selection.
    Existing files stay unless force replaces them; then return "kept".
    """
    if directory.is_symlink() or (directory.exists() and not directory.is_dir()):
        raise SetupError(f"{directory} must be a local configuration directory.")
    directory.mkdir(parents=True, exist_ok=True)

    # Only the system deployment's files are shared with the deployment group.
    group = directory.stat().st_gid if system else None
    header = SYSTEM_CONFIG_HEADER if system else LOCAL_CONFIG_HEADER
    results = {create_file(directory / config.CONFIG_NAME, config_template(header), force=force,
                           replacement="the commented defaults" if hint else None, group=group)}

    # Copy the model list from the nearest lower layer that has one, not from a merged view.
    if models_name is not None:
        source = next((layer / models_name for layer in reversed(lower) if (layer / models_name).is_file()), None)
        if source is not None:
            results.add(create_file(directory / models_name, source.read_text(encoding="utf-8"), force=force,
                                    replacement=f"a copy of {source}" if hint else None, group=group))

    return "kept" if results == {"kept"} else None


SIGNATURE_KEY_LIMIT = 64 * 1024


# Trust only the key this installation was signed with, then pin it for future runs.
def pin_signature_key(config_file: Path, url: str, pinned: str, *, force: bool = False,
                      group: int | None = None) -> None:
    """Pin the release's public signing key in the deployment's settings and switch to the authentication check.

    The installation must already be signed with that key. A different pinned key stays unless force replaces it.
    """
    installed = signing.channel()
    if installed is None:
        raise PartUnavailable("This installation carries no code signature: only the Debian package and the "
                              "standalone executable do.")

    # Bound the download and reject anything that is not a PEM public key.
    try:
        with urlopen(url, timeout=30) as response:
            key = response.read(SIGNATURE_KEY_LIMIT + 1)
    except (OSError, ValueError) as exc:
        raise SetupError(f"Cannot download the release signing key from {url}: {exc}") from exc
    if len(key) > SIGNATURE_KEY_LIMIT or not key.startswith(b"-----BEGIN PUBLIC KEY-----"):
        raise SetupError(f"{url} holds no public key in PEM format.")

    # The pinned key must match the key that actually signed this installation.
    fingerprint = sha256(key).hexdigest()
    own = signing.key_digest(signing.installation(installed)[1] / signing.PUBLIC_KEY)
    if own != fingerprint:
        raise SetupError(f"This installation is signed with the key {own}, not with the key {fingerprint} from {url}. "
                         "Install a release signed with that key, or set [package] code_signature_key_url to its "
                         "publisher's key.")
    if pinned and pinned != fingerprint and not force:
        raise SetupError(f"{config_file} pins the signing key {pinned}. Add --force to pin {fingerprint} instead.")

    # Edit only the two signature keys so unrelated settings survive.
    text = config_file.read_text(encoding="utf-8") if config_file.is_file() else ""
    edited = config.edit_text(text, {("package", "code_signature"): "authentication",
                                     ("package", "code_signature_key_sha256"): fingerprint})
    if edited != text:
        create_file(config_file, edited, force=True, group=group)

    print(f"Pinned the release signing key from {url}. Each run now requires that key.\n"
          f"Note: Compare its SHA-256 with the publisher's value from another channel:\n"
          f"Note: {fingerprint}")


# Create the terminal server key, keeping an existing one unless force is given.
def ensure_terminal_key(path: Path, archived_key: bytes | None = None, *, group: str | None = None,
                        force: bool = False) -> str | None:
    """Create the terminal server key, from an export when given.

    An existing key stays unless force replaces it; then return "kept".
    """
    label = "terminal server key"
    check = config.read_terminal_secret
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise SetupError(f"{path} must be a file.")

    existed = path.exists()
    if existed and not force:
        check(path)
        print(f"Kept the {label} at {path}. Add --force to replace it.")
        return "kept"

    make_secrets_directory(path.parent, group)
    descriptor, pending = mkstemp(dir=path.parent, prefix=".loaf-terminal-key-")
    try:
        with os.fdopen(descriptor, "wb") as output:
            output.write(archived_key if archived_key is not None else new_terminal_key())
        protect_terminal_key(pending, group)

        # Replace an existing key atomically; a new one is linked so a concurrent creator wins.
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
    check(path)

    if existed:
        print(f"Replaced the {label} at {path}.\n"
              + "Note: The next Open WebUI start updates its terminal connection to the new key.")
    elif existed is not None:
        print(f"Created the {label} at {path}.")

    return None if existed is not None else "kept"


# Create an insight service's secret file once; its databases keep the first passwords (INS-3).
def ensure_insight_secrets(path: Path, text: str, label: str, *, group: str | None = None,
                           added: Iterable[str] = ()) -> str | None:
    """Create the secret file of an insight service once. Its databases keep the first passwords, so existing
    entries are never replaced; delete the file together with the service's volumes to start over. An existing
    file only gains the independent entries in added that it lacks, with their values from text."""
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise SetupError(f"{path} must be a file.")

    try:
        existing = path.read_text(encoding="ascii") if path.exists() else None
    except UnicodeDecodeError:
        raise SetupError(f"{path}: expected an ASCII insight secret file.") from None
    if existing is not None:
        present = {line.partition("=")[0] for line in existing.splitlines()}
        missing = [line for line in text.splitlines() if line.partition("=")[0] in set(added) - present]
        if not missing:
            print(f"Kept the {label} secrets at {path}.")
            return "kept"
        text = existing + ("" if existing.endswith("\n") or not existing else "\n") + "".join(
            f"{line}\n" for line in missing)

    make_secrets_directory(path.parent, group)
    descriptor, pending = mkstemp(dir=path.parent, prefix=".loaf-insight-secrets-")
    try:
        with os.fdopen(descriptor, "w", encoding="ascii") as output:
            output.write(text)
        protect_terminal_key(pending, group)

        if existing is not None:
            os.replace(pending, path)
            names = ", ".join(line.partition("=")[0] for line in missing)
            print(f"Added {names} to the {label} secrets at {path}.")
            return None

        # Linking publishes the file only if no concurrent run created it first.
        try:
            os.link(pending, path)
        except FileExistsError:
            return "kept"
    finally:
        Path(pending).unlink(missing_ok=True)

    print(f"Created the {label} secrets at {path}.")

    return None


# Make a key readable only by its owner, or by the system deployment's group (CFG-5).
def protect_terminal_key(path: str | Path, group: str | None) -> None:
    """Keep a new key owner-only, or let the system deployment's group read it; never others.

    The key decides its own mode instead of following the directory, because Compose,
    run by the group's members, must read the system deployment's key.
    """
    if group is not None:
        with suppress(LookupError):
            shutil.chown(path, group=group)
            os.chmod(path, 0o640)


# Generate the shared secret as hex so it stays printable ASCII for the INI and env files.
def new_terminal_key() -> bytes:
    return secrets.token_hex(32).encode("ascii")


# Report the installed NVIDIA toolkit versions, or nothing when dpkg cannot answer.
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


# Yield (name, version, architecture) with the path of each matching .deb in the given directories.
def deb_packages(directories: Iterable[Path], names: Sequence[str] = TOOLKIT_PACKAGES,
                 ) -> Iterator[tuple[tuple[str, str, str], Path]]:
    for directory in directories:
        for path in sorted(directory.glob("*.deb")):
            if path.name.split("_", 1)[0] not in names:
                continue

            output = subprocess.check_output([
                "dpkg-deb", "--show", "--showformat=${Package} ${Version} ${Architecture}", str(path),
            ], text=True)
            name, version, arch = output.split()
            if name in names:
                yield (name, version, arch), path


# Pick the newest staged toolkit whose package set is complete for this architecture.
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


# Create a directory and, below a shared setgid parent, keep it writable for the group (CFG-5).
def make_directory(directory: Path) -> Path:
    """Create a directory and its missing parents.

    Below a setgid directory, such as the system deployment's, the directories are 2770 whatever the umask, so
    that every member of the group can refresh what another member prepared.
    """
    missing = []
    existing = directory
    while not (existing.exists() or existing.is_symlink()):
        missing.append(existing)
        existing = existing.parent
    directory.mkdir(parents=True, exist_ok=True)

    if locks.shared_directory(existing):
        for path in reversed(missing):
            path.chmod(0o2770)
    elif (directory.is_dir() and locks.shared_directory(directory.parent) and hasattr(os, "geteuid")
          and directory.stat().st_uid == os.geteuid() and stat.S_IMODE(directory.stat().st_mode) != 0o2770):
        # A directory that this user created earlier with its umask.
        directory.chmod(0o2770)

    return directory


# Create the folder of the secret files: owner-only in a project, and in the system deployment, which passes the group,
# or below a setgid directory, a setgid folder for that group (CFG-5). A folder that exists keeps its mode.
def make_secrets_directory(directory: Path, group: str | None = None) -> Path:
    existed = directory.exists()
    make_directory(directory)
    if existed or locks.shared_directory(directory):
        return directory
    if group is not None:
        with suppress(LookupError):
            shutil.chown(directory, group=group)
            directory.chmod(0o2770)
            return directory
    if hasattr(os, "geteuid") and directory.stat().st_uid == os.geteuid():
        directory.chmod(0o700)
    return directory


# Resolve a cache path only if it is local and a directory, so setup cannot write through a link.
def cache_directory(project: Path, relative: Path) -> Path:
    directory = data_path(project, relative)
    if directory.resolve() != directory.absolute() or (directory.exists() and not directory.is_dir()):
        raise SetupError(f"{directory} must be a local directory.")

    return directory


# Find the .deb files of the installed toolkit, or a complete staged set.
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

    # Prefer a fresh download, then the APT cache, then the installer cache.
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
        raise PartUnavailable("The APT cache and the installer cache lack the packages of the installed NVIDIA toolkit "
                         f"({', '.join('_'.join(key[:2]) for key in missing)}).")

    return [candidates[key] for key in keys]


# Run apt-get non-interactively because setup logs its output and a prompt would wait unseen.
def apt(*args: str) -> None:
    """Run apt-get as root without questions: setup logs its output, so a question would wait unseen.

    sudo asks for the password on the terminal, on a line of its own after the part's status line. dpkg keeps
    locally changed configuration files, its default answer.
    """
    prefix = [] if os.geteuid() == 0 else ["sudo", "-p", "\n[sudo] password for %p: "]
    options = (["--yes", "--no-remove", "-o", "Dpkg::Options::=--force-confdef", "-o", "Dpkg::Options::=--force-confold"]
               if "install" in args else [])

    subprocess.run([*prefix, "apt-get", *options, *args], check=True, stdin=subprocess.DEVNULL)


# Download the toolkit and missing dependencies into a staging directory with private APT state.
def download_toolkit_packages(staging: Path) -> list[Path]:
    """Download the toolkit and its missing dependencies with a private APT state.

    The host's sources and NVIDIA's repository, trusted through its pinned key, serve the download; the host's
    own APT sources and keyrings stay unchanged.
    """
    options = [
        *private_apt_sources(staging, "nvidia.github.io", NVIDIA_KEY_URL, NVIDIA_KEY_SHA256, "NVIDIA",
                             f"deb [signed-by={{key}}] {NVIDIA_REPOSITORY}/stable/deb/{package_architecture()} /"),
        # The packages stay in the staging directory, where the installer cache collects them.
        "-o", f"Dir::Cache::archives={staging}",
    ]
    (staging / "partial").mkdir()

    subprocess.run(["apt-get", *options, "update"], check=True)
    subprocess.run(["apt-get", "--yes", "--no-remove", "--no-install-recommends", "--download-only", *options,
                    "install", *TOOLKIT_PACKAGES], check=True)

    packages = sorted(staging.glob("*.deb"))
    if not {name for (name, _, _), _ in deb_packages([staging])} >= set(TOOLKIT_PACKAGES):
        raise SetupError("APT did not download a complete NVIDIA Container Toolkit package set.")

    return packages


# Install the toolkit if missing, then keep a complete set of installers for offline use.
def install_toolkit(project: Path, *, allow_downloads: bool = True) -> None:
    print("Prepare the NVIDIA Container Toolkit…", file=sys.stderr, flush=True)
    cache = cache_directory(project, TOOLKIT_DIR)
    with TemporaryDirectory(prefix="loaf-toolkit-", dir=assets.disk_temp_dir()) as folder:
        staging = Path(folder)
        installed = installed_toolkit()

        if not shutil.which("nvidia-ctk") or not all(name in installed for name in TOOLKIT_PACKAGES):
            packages = staged_toolkit([cache])
            if packages:
                print(f"Install NVIDIA Toolkit from local packages in {packages[0].parent}…", file=sys.stderr, flush=True)
                install_local_debs(packages)
            elif allow_downloads:
                install_local_debs(download_toolkit_packages(staging))
            else:
                raise PartUnavailable(f"NVIDIA toolkit installers for this host are missing from {cache}.")
            print("Toolkit installed. Configure the Docker runtime if needed. See docs/installation.md.")

        # Collect installers for the installed versions, even when they came from elsewhere.
        files = toolkit_files(project, download_to=staging if allow_downloads else None)
        if not files:
            print("The existing toolkit is available. No Debian installer packages were found for export.")
            return
        make_directory(cache)
        for path in files:
            target = cache / path.name
            if target.is_file() and not target.is_symlink() and target.samefile(path):
                continue
            # Copy beside the target and rename, so a reader never sees a partial package.
            with TemporaryDirectory(prefix=".loaf-toolkit-", dir=cache) as pending:
                temporary = Path(pending) / path.name
                shutil.copyfile(path, temporary)
                temporary.replace(target)

    print(f"NVIDIA toolkit installers ready in {cache}")


# Report the Debian suite whose packages loaf can install Docker from.
def docker_release() -> str:
    release = freedesktop_os_release()
    suite = release.get("VERSION_CODENAME", "")
    if release.get("ID") != "debian" or suite not in DOCKER_PACKAGES:
        raise PartUnavailable("The Docker packages need Debian 12 (bookworm) or 13 (trixie). "
                              "See docs/debian.md for other Docker installations.")

    return suite


# Ask dpkg for the native architecture and reject anything unexpected before using it in paths.
def package_architecture() -> str:
    architecture = subprocess.check_output(["dpkg", "--print-architecture"], text=True).strip()
    if not re.fullmatch(r"[a-z0-9-]+", architecture):
        raise SetupError("Could not determine the Debian package architecture.")

    return architecture


# Keep each suite's installer cache separate because the package sets differ.
def docker_cache(project: Path, suite: str) -> Path:
    return cache_directory(project, DOCKER_DEB_DIR / f"{suite}-{package_architecture()}")


# Parse the repository hosts from APT source text instead of matching URL substrings.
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

    # One-line .list entries: the first non-option word after deb or deb-src is the URI.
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


# Build APT options for a private state that never touches the host's sources or keyrings.
def private_apt_sources(staging: Path, host: str | None = None, key_url: str = "", key_sha256: str = "",
                        label: str = "", entry: str = "") -> list[str]:
    """Return APT options for a private package state that leaves the host's sources unchanged.

    With a host, the host's entries for it are replaced by entry, whose {key} names the downloaded key after
    its SHA-256 matched the pinned one.
    """
    lists = staging / "lists"
    (lists / "partial").mkdir(parents=True)
    parts = staging / "sources.list.d"
    parts.mkdir()

    # Copy the host's sources, dropping the ones that the pinned repository replaces.
    for source in sorted(Path("/etc/apt/sources.list.d").glob("*")):
        if source.suffix in (".list", ".sources") and source.is_file():
            text = source.read_text(encoding="utf-8", errors="replace")
            # The pinned repository is added below with its key.
            if host is not None and host in apt_source_hosts(text, source.suffix):
                continue
            (parts / source.name).write_text(text, encoding="utf-8")

    if host is not None:
        try:
            with urlopen(key_url, timeout=30) as response:
                key = response.read(1024 * 1024)
        except OSError as exc:
            raise SetupError(f"Cannot download {label}'s repository key from {key_url}: {exc}. "
                             "Check the network connection and that ca-certificates is installed.") from exc
        if sha256(key).hexdigest() != key_sha256:
            raise SetupError(f"{label}'s repository key from {key_url} does not match the pinned SHA-256.")
        keyring = staging / f"{label.lower()}.asc"
        keyring.write_bytes(key)
        (parts / f"loaf-{label.lower()}.list").write_text(entry.format(key=keyring) + "\n", encoding="utf-8")

    return [
        "-o", "Debug::NoLocking=true", "-o", "APT::Sandbox::User=root",
        "-o", f"Dir::State::lists={lists}", "-o", f"Dir::Etc::sourceparts={parts}",
        "-o", "Dir::Cache::pkgcache=", "-o", "Dir::Cache::srcpkgcache=",
    ]


# Ask dpkg which Docker packages this host runs.
def installed_docker(suite: str) -> dict[str, str]:
    """The versions of the host's installed Docker packages, from Docker's repository or Debian's own; empty without
    Docker."""
    result = subprocess.run(["dpkg-query", "--show", "--showformat=${db:Status-Status} ${Package} ${Version}\n",
                             *DOCKER_CE, *DEBIAN_DOCKER], capture_output=True, text=True, check=False)
    installed = {words[1]: words[2] for words in map(str.split, result.stdout.splitlines())
                 if len(words) == 3 and words[0] == "installed"}

    # The engine's package tells the two sets apart; a host has one of them.
    for engine, packages in (("docker-ce", DOCKER_CE), ("docker.io", DEBIAN_DOCKER)):
        if engine in installed and (packages is DOCKER_CE or suite == "trixie"):
            return {name: installed[name] for name in packages if name in installed}

    return {}


# The package set that the host uses, or the release's default without an installed Docker.
def docker_package_set(suite: str, installed: dict[str, str]) -> tuple[str, ...]:
    if "docker-ce" in installed:
        return DOCKER_CE

    return DEBIAN_DOCKER if "docker.io" in installed else DOCKER_PACKAGES[suite]


# Read the package versions from a Docker installer cache.
def cached_docker(cache: Path) -> dict[str, set[str]]:
    versions = {}
    for stanza in (cache / "Packages").read_text(encoding="utf-8").split("\n\n"):
        fields = dict(re.findall(r"(?m)^(Package|Version): (\S+)$", stanza))
        if len(fields) == 2:
            versions.setdefault(fields["Package"], set()).add(fields["Version"])

    return versions


# Docker's own packages need its repository; Debian's are in the host's sources.
def docker_sources(staging: Path, suite: str, packages: tuple[str, ...]) -> list[str]:
    """Docker's repository with its pinned key for its own packages; Debian 13 also has Docker packages."""
    if packages is not DOCKER_CE:
        return private_apt_sources(staging)
    return private_apt_sources(
        staging, "download.docker.com", DOCKER_KEY_URL, DOCKER_KEY_SHA256, "Docker",
        f"deb [arch={package_architecture()} signed-by={{key}}] {DOCKER_REPOSITORY} {suite} stable")


# Download the host's Docker version, with every dependency, so the destination runs the Docker that was tested here.
def download_docker_packages(cache: Path, suite: str) -> None:
    """Download the Docker packages in the versions installed on this host, or the newest ones without Docker here,
    and replace the cache. An empty dpkg status makes APT include the dependencies that this host has already."""
    installed = installed_docker(suite)
    wanted = docker_package_set(suite, installed)
    make_directory(cache.parent)
    with TemporaryDirectory(prefix=".loaf-docker-", dir=cache.parent) as folder:
        staging = Path(folder)
        status = staging / "status"
        status.touch()
        packages = staging / "packages"
        packages.mkdir()
        options = [*docker_sources(staging, suite, wanted), "-o", f"Dir::State::status={status}",
                   "-o", f"Dir::Cache::archives={packages}"]

        subprocess.run(["apt-get", *options, "update"], check=True)
        requested = [f"{name}={installed[name]}" if name in installed else name for name in wanted]
        try:
            subprocess.run([
                "apt-get", "--yes", "--no-remove", "--no-install-recommends", "--download-only", *options,
                "install", *requested,
            ], check=True)
        except subprocess.CalledProcessError as exc:
            if not installed:
                raise
            raise SetupError(f"APT could not download this host's Docker packages: {' '.join(requested)}. If the "
                             "repositories no longer have these versions, update Docker on this host and retry.") from exc

        # Write a local Packages index so the download can be installed later without a repository.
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
        if cache.exists():
            cache.rename(staging / "replaced")
        packages.rename(cache)

    if locks.shared_directory(cache.parent):
        cache.chmod(0o2770)


# Install from the local cache with every repository disabled.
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


# Whether the cache holds the Docker version that this host runs; a host without Docker accepts any.
def cached_docker_matches(cache: Path, suite: str) -> bool:
    cached = cached_docker(cache)

    return all(version in cached.get(name, ()) for name, version in installed_docker(suite).items())


# The Docker packages of a cache, which its preparation host's Docker selected.
def cached_package_set(cache: Path, suite: str) -> tuple[str, ...]:
    cached = cached_docker(cache)

    return next((packages for packages in (DOCKER_CE, DEBIAN_DOCKER) if cached.keys() >= set(packages)),
                DOCKER_PACKAGES[suite])


# Prepare the Docker installer cache, then install Docker only when a command is missing (SET-3).
def prepare_docker(project: Path, *, allow_downloads: bool = True) -> None:
    suite = docker_release()
    cache = docker_cache(project, suite)

    if not cache.exists():
        if not allow_downloads:
            raise PartUnavailable(f"Docker installers for this host are missing from the export: {cache}.")
        print("Download Debian Docker packages and their dependencies…", file=sys.stderr, flush=True)
        download_docker_packages(cache, suite)
    elif allow_downloads and (cache / "Packages").is_file() and not cached_docker_matches(cache, suite):
        # The host's Docker changed since the download. A disconnected host keeps what it has.
        print("Download the Docker packages that this host has installed…", file=sys.stderr, flush=True)
        try:
            download_docker_packages(cache, suite)
        except (SetupError, subprocess.CalledProcessError) as exc:
            print(f"The cached Docker packages differ from the installed Docker and stay: {exc}", file=sys.stderr)

    if not (cache / "Packages").is_file() or (cache / "Packages").is_symlink():
        raise SetupError(f"Incomplete Docker installer cache at {cache}.")
    print(f"Debian Docker installers ready in {cache}")

    # Reuse a working installation; otherwise install from the verified local cache.
    if shutil.which("dockerd") and all(command_works(command) for command in (
        ["docker", "--version"], ["docker", "compose", "version"], ["docker", "buildx", "version"],
    )):
        print("Docker Engine, Compose and Buildx are already installed.")
    else:
        print("Install Debian Docker packages from the local cache…", file=sys.stderr, flush=True)
        install_docker_packages(cache, cached_package_set(cache, suite))


# Yield the backup files of every complete suite cache, skipping links.
def docker_installer_files(project: Path) -> Iterator[Path]:
    directory = cache_directory(project, DOCKER_DEB_DIR)
    for cache in sorted(directory.glob("*")):
        index = cache / "Packages"
        if not cache.is_symlink() and index.is_file() and not index.is_symlink():
            yield index
            yield from (path for path in sorted(cache.glob("*.deb")) if path.is_file() and not path.is_symlink())


# Confirm a virtualenv's interpreter exists and points back at its own prefix.
def interpreter_works(python: Path, environment: Path) -> bool:
    try:
        result = subprocess.run(
            [str(python), "-I", "-c", CHECK_VENV],
            capture_output=True, text=True,
        )
    except OSError:
        return False

    return result.returncode == 0 and Path(result.stdout.strip()).resolve() == environment


# Treat a missing executable as a failed command instead of raising.
def command_works(command: list[str]) -> bool:
    try:
        return subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
    except OSError:
        return False


# Whether dpkg owns the interpreter, which is the prerequisite for adding Debian venv packages.
def debian_python(python: Path) -> bool:
    """Whether a Debian package provides the interpreter, so APT can add its venv support."""
    return bool(shutil.which("dpkg-query")) and subprocess.run(
        ["dpkg-query", "-S", str(python.resolve())], capture_output=True,
    ).returncode == 0


# Name the Debian packages that supply ensurepip and venv for this interpreter version.
def venv_packages(python: Path) -> tuple[str, ...]:
    """The Debian packages that provide ensurepip and venv for a Debian Python."""
    version = subprocess.check_output([
        str(python), "-I", "-c", 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")',
    ], text=True).strip()

    return f"python{version}-venv", "python3-pip-whl", "python3-setuptools-whl"


# Install local .deb files with an empty sources list, so no repository can satisfy them.
def install_local_debs(packages: Sequence[Path]) -> None:
    """Install Debian package files with the package repositories disabled."""
    with TemporaryDirectory(prefix="loaf-apt-local-") as folder:
        sources = Path(folder) / "sources.list"
        sources.touch()
        apt("install", "--no-install-recommends", "-o", f"Dir::Etc::sourcelist={sources}",
            "-o", f"Dir::Etc::sourceparts={folder}", *(str(path.absolute()) for path in packages))


# Add venv support to a Debian Python, preferring the offline cache when it is complete.
def ensure_venv_support(python: Path, cache: Path | None = None) -> None:
    """Add venv support to a Debian Python, from the installer cache when it holds the packages."""
    probe = subprocess.run(
        [str(python), "-I", "-c", "import ensurepip, venv"], capture_output=True,
    )
    if probe.returncode == 0:
        return

    if not debian_python(python):
        raise SetupError(f"{python} lacks ensurepip or venv support. Select a Python build that includes both.")
    names = venv_packages(python)
    cached = {key[0]: path for key, path in deb_packages([cache], names)} if cache and cache.is_dir() else {}
    if cached.keys() >= set(names):
        print(f"Install Python venv support from local packages in {cache}…", file=sys.stderr, flush=True)
        install_local_debs([cached[name] for name in names])
    else:
        apt("install", names[0])


# Keep the installed venv packages so a copied checkout can create its virtualenv offline.
def cache_venv_packages(python: Path, cache: Path) -> None:
    """Keep the installed Debian venv packages, so a copied checkout can create its virtualenv offline."""
    if not debian_python(python) or not shutil.which("dpkg-deb"):
        return

    names = venv_packages(python)
    result = subprocess.run(
        ["dpkg-query", "-W", "-f=${Package}\t${Version}\t${Architecture}\t${db:Status-Status}\n", *names],
        capture_output=True, text=True,
    )
    installed = [tuple(line.split("\t")[:3]) for line in result.stdout.splitlines()
                 if line.endswith("\tinstalled")]
    if len(installed) != len(names):
        # Venv support comes from elsewhere, for example a newer python3-venv; nothing to keep.
        return

    make_directory(cache)
    candidates = dict(deb_packages([APT_CACHE, cache], names))
    missing = [key for key in installed if key not in candidates]
    for key in installed:
        source = candidates.get(key)
        if source is not None and source.parent != cache:
            shutil.copyfile(source, cache / source.name)
    if missing:
        try:
            subprocess.run(["apt-get", "download", *(f"{name}:{arch}={version}" for name, version, arch in missing)],
                           cwd=cache, check=True, stdout=subprocess.DEVNULL)
        except (OSError, subprocess.CalledProcessError) as exc:
            # Standard output: setup shows it after the part's status line.
            print(f"Warning: Could not cache the venv packages for an offline setup: {exc}", flush=True)
            return

    print(f"Python venv packages ready in {cache}")


# Detect a virtualenv that was copied or renamed, so setup rebuilds instead of trusting it.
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


# Build the pip command that runs isolated and never prompts.
def pip_command(python: Path) -> list[str]:
    return [str(python), "-I", "-m", "pip", "--disable-pip-version-check", "--no-input"]


# Pick the interpreter path inside a virtualenv, on Windows or POSIX.
def venv_python(environment: Path) -> Path:
    return environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


# Strip the caller's pip configuration so local-only installs cannot reach a remote index.
def local_pip_environment() -> dict[str, str]:
    # Keep configured indexes and extra links out of local-only pip calls.
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("PIP_")}
    env["PIP_CONFIG_FILE"] = os.devnull
    return env


# Run a Python step with merged output so a failure can print one readable block.
def run_python_step(command: list[str], *, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
    )


# Show captured output only when the step failed, then raise its error.
def check_python_step(result: subprocess.CompletedProcess[str]) -> None:
    if result.returncode and result.stdout:
        print(result.stdout.rstrip(), file=sys.stderr, flush=True)
    result.check_returncode()


# Hash a file in chunks so large packages do not need to fit in memory.
def file_digest(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)

    return digest.hexdigest()


# Hash a directory tree, including relative names, so moved files still change the digest.
def package_digest(source: Path) -> str:
    digest = sha256()
    for path in sorted(source.rglob("*")):
        if path.is_file():
            digest.update(os.fsencode(path.relative_to(source)) + b"\0")
            digest.update(bytes.fromhex(file_digest(path)))

    return digest.hexdigest()


# Check the recorded inputs and wheel digests before reusing the cache.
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


# Export the launcher and its requirements as wheels, reusing the cache only for identical inputs.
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

    # The launcher wheel must not contain tests or build outputs.
    def ignore_build_files(directory: str, names: list[str]) -> set[str]:
        ignored = generated(directory, names)
        if Path(directory) == package:
            ignored.add("tests")
        return ignored

    make_directory(wheels)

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


# Publish staged wheels only after their manifest exists, so the cache never looks complete early.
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


# The per-user test virtualenv lives inside the system deployment, named by UID.
def system_test_environment(project: Path) -> Path:
    return project / f".test-venv-{os.geteuid()}"


# Verify the package-owned parent and owner-only child before trusting a test environment.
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


# Create the private test virtualenv, seeing system packages, and roll back a partial one.
def prepare_system_test_environment(project: Path) -> None:
    """Create the user's private test virtualenv in the system deployment. It sees the system packages."""
    environment = trusted_system_test_environment(project)
    if environment.exists() and not (environment / "pyvenv.cfg").is_file():
        raise SetupError(f"{environment} is not a local Python virtualenv.")
    if venv_python(environment).is_file():
        print(f"Keep the test virtualenv {environment}.")
        return

    python = Path(sys.executable)
    ensure_venv_support(python)
    created = not environment.exists()

    try:
        environment.mkdir(mode=0o700, exist_ok=True)
        subprocess.run([str(python), "-I", "-m", "venv", "--system-site-packages", str(environment)], check=True)
    except BaseException:
        if created:
            shutil.rmtree(environment, ignore_errors=True)
        raise

    print(f"Created the test virtualenv {environment}.")


IDENTIFY_PYTHON = """\
import json
import platform
import sys
import sysconfig

print(json.dumps([sys.version.split()[0], sys.implementation.name, sysconfig.get_platform(),
                  sysconfig.get_config_var("SOABI"), list(platform.libc_ver()), list(sys.version_info[:2])]))
"""


# Prefer the installation's pinned requirements, falling back to a restored backup's copy.
def test_requirements(project: Path, *, system: bool = False) -> Path:
    """The pinned test requirements: the installation's suite, else those an imported export carries."""
    requirements = (assets.SYSTEM_TEST_SOURCE if system else project) / TEST_REQUIREMENTS

    if not requirements.is_file():
        staged = data_path(project, INSTALL_CACHE) / "tests/requirements.txt"
        if staged.is_file():
            return staged
        raise PartUnavailable(f"No test requirements at {requirements}. A source checkout or an export's "
                              "installers type provides them.")

    return requirements


# Choose the interpreter for loaf test, or a private target for the standalone runtime.
def test_python(project: Path, *, system: bool = False) -> tuple[Path, Path | None]:
    """The interpreter that runs loaf test, and the private target directory for the standalone runtime."""
    if system:
        environment = trusted_system_test_environment(project)
    elif sys.prefix != sys.base_prefix:
        # The virtualenv that runs loaf also runs loaf test.
        environment = Path(sys.prefix)
    elif (project / PYTHON_PACKAGE_DIR / "pyproject.toml").is_file():
        environment = project / ".venv"
    elif assets.standalone_executable() is not None:
        # The standalone runtime ships pip but no ensurepip, so it installs into a private target.
        return Path(sys.executable), data_path(project, Path("dist/tests")) / "packages"
    else:
        raise SetupError("Run setup test-packages with the virtualenv that runs loaf test.")

    python = venv_python(environment)
    if not python.is_file():
        raise SetupError(f"No virtualenv at {environment}. Create it first with loaf setup venv.")

    return python, None


# Cache the pinned test wheels and install them for the test interpreter.
def install_test_packages(project: Path, *, system: bool = False, allow_downloads: bool = True) -> None:
    """Cache the pinned test packages as wheels and install them for loaf test."""
    requirements = test_requirements(project, system=system)
    python, target = test_python(project, system=system)

    *identity, version = json.loads(subprocess.check_output([str(python), "-I", "-c", IDENTIFY_PYTHON], text=True))

    # The terminal server API tests need a newer Python than the CLI itself.
    if tuple(version) < (3, 11):
        raise PartUnavailable(f"The terminal server API tests need Python 3.11 or newer, like the terminal image; "
                              f"{python} is {identity[0]}.")

    # In the system deployment, Debian packages can supply the non-Python test dependencies.
    if system and allow_downloads:
        print("Install Debian test packages with APT…", file=sys.stderr, flush=True)
        try:
            apt("install", "--no-install-recommends", *TEST_APT_PACKAGES)
        except (OSError, subprocess.CalledProcessError) as exc:
            print(f"Warning: APT install failed; using the test wheel cache: {exc}", flush=True)

    wheels = cache_directory(project, PYTHON_WHEEL_DIR)
    inputs = {"requirements": file_digest(requirements), "python": identity}
    if wheels_are_current(wheels, inputs, TEST_WHEEL_RECORD):
        print("Reuse the cached test package wheels.", file=sys.stderr, flush=True)
    else:
        make_directory(wheels)
        with TemporaryDirectory(prefix=".loaf-wheels-", dir=wheels) as folder:
            staging = Path(folder)
            command = [*pip_command(python), "wheel", "--wheel-dir", str(staging), "--find-links", str(wheels),
                       "--requirement", str(requirements)]
            print("Cache the test package wheels…", file=sys.stderr, flush=True)
            if run_python_step([*command, "--no-index"], env=local_pip_environment()).returncode:
                if not allow_downloads:
                    raise PartUnavailable("This export lacks compatible test wheels. Run loaf setup test-packages "
                                          "on the connected preparation host and export installers again.")
                print("Fetch the missing test packages and their requirements…", file=sys.stderr, flush=True)
                check_python_step(run_python_step(command))
            publish_wheels(staging, wheels, TEST_WHEEL_RECORD, inputs)

    print("Install the test packages from the wheel cache…", file=sys.stderr, flush=True)
    install = [*pip_command(python), "install", "--no-index", "--find-links", str(wheels), "--requirement", str(requirements)]
    if target is not None:
        # Replace the target so packages removed from the requirements do not linger.
        shutil.rmtree(target, ignore_errors=True)
        target.mkdir(parents=True, exist_ok=True)
        install = [*install, "--target", str(target)]

    check_python_step(run_python_step(install, env=local_pip_environment()))
    # CodeQL py/clear-text-logging-sensitive-data: the path names a directory;
    # the requirements and pip command carry no key material.
    print(f"Test packages ready for {target or python}")


# Create or repair the checkout's virtualenv and keep the Debian packages it needs.
def install_venv(project: Path) -> None:
    """Create or repair the checkout's virtualenv with pip, and keep the Debian packages it needs."""
    environment = project / ".venv"
    if environment.is_symlink() or (environment.exists() and not (environment / "pyvenv.cfg").is_file()):
        raise SetupError(f"{environment} is not a local Python virtualenv.")
    if environment.exists() and os.geteuid() != 0 and environment.stat().st_uid != os.geteuid():
        raise SetupError(f"{environment} belongs to UID {environment.stat().st_uid}, so setup cannot replace it. "
                         f"Remove it with sudo rm -rf {shlex.quote(str(environment))} and run setup again.")
    python = venv_python(environment)
    base = Path(getattr(sys, "_base_executable", sys.executable)).resolve()
    debs = cache_directory(project, PYTHON_VENV_DEB_DIR)

    # A relocated or broken environment is rebuilt from its base interpreter.
    rebuild = environment_relocated(environment) or not interpreter_works(python, environment)
    previous = None
    if rebuild:
        ensure_venv_support(base, debs)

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
        if not command_works([*pip_command(python), "--version"]):
            ensure_venv_support(base, debs)
            print("Install pip in the project virtualenv…", file=sys.stderr, flush=True)
            check_python_step(run_python_step([str(python), "-I", "-m", "ensurepip"]))
    except BaseException:
        # Restore the previous environment when rebuilding fails partway.
        if rebuild:
            with suppress(FileNotFoundError):
                shutil.rmtree(environment)
            if previous:
                previous.rename(environment)
                previous.parent.rmdir()
        raise

    if previous:
        print(f"Previous virtualenv saved in {previous}")
    print(f"Virtualenv ready: {environment}")

    cache_venv_packages(base, debs)


# The files whose content an editable install copies into its package metadata.
EDITABLE_METADATA = ("pyproject.toml", "LICENSE.txt", "THIRD_PARTY_NOTICES.txt")


# Install the checkout in editable mode, reinstalling only when its metadata changes.
def install_editable(project: Path) -> None:
    """Install the checkout's launcher into its virtualenv in editable mode, from the cached wheels only."""
    environment = project / ".venv"
    python = venv_python(environment)
    if not interpreter_works(python, environment):
        raise SetupError(f"No working virtualenv at {environment}. Create it first with loaf setup venv.")
    pip = pip_command(python)
    entry = environment / "bin/loaf"
    wheels = data_path(project, PYTHON_WHEEL_DIR)
    marker = environment / ".loaf-editable"
    package = project / PYTHON_PACKAGE_DIR

    # Editable installs track source changes. Package metadata, which includes copies of the license files,
    # still needs reinstalling when it changes.
    metadata = "\n".join(file_digest(package / name) for name in EDITABLE_METADATA if (package / name).exists())
    metadata = metadata.encode("ascii")

    # Reuse the install only when its marker, entry point, dependencies and import path all still match.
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
        result = run_python_step([*pip, "install", "--no-index", "--find-links", str(wheels), "-e", str(package)],
                                 env=local_pip_environment())
        if result.returncode:
            print(result.stdout.rstrip(), file=sys.stderr, flush=True)
            raise SetupError(f"The editable install from {wheels} failed. Refresh the cache with loaf setup wheels.")
        marker.write_bytes(metadata)

    print(f"Launcher ready: {shlex.quote(str(entry))}")


# Reject host setup on anything but Debian with APT inside a source checkout.
def check_checkout(project: Path) -> None:
    """Refuse host setup outside Debian or outside a checkout."""
    if sys.platform != "linux" or not shutil.which("apt-get"):
        raise SetupError("Source setup requires Debian with APT (native or WSL2).")

    if not (project / PYTHON_PACKAGE_DIR / "pyproject.toml").is_file():
        raise SetupError(f"No Python package found in {project}.")


# Where the guide explains the settings that use the test repository.
TEST_REPOSITORY_GUIDE = "loaf docs terminal-server, section APT file repository test"


# Build a flat APT repository from the terminal image, or keep an existing one.
def create_test_repository(image: str, directory: Path, *, force: bool = False,
                           configured: Path | None = None) -> str | None:
    """Download packages into a flat APT repository and point to the guide, unless it is configured.

    Return "kept" when an existing repository stays.
    """
    target = directory
    marker = target / TEST_REPOSITORY_LIST

    # Refuse to overwrite a directory that is not this kind of test repository.
    if target.is_symlink() or (target.exists() and not (
        target.is_dir() and marker.is_file() and not marker.is_symlink()
        and marker.read_text(encoding="utf-8", errors="replace") == TEST_REPOSITORY_PACKAGE_LIST
    )):
        raise SetupError(f"{target} exists and is not a loaf test repository. Choose another directory.")
    hint = (f"Note: To use it, see {TEST_REPOSITORY_GUIDE}." if configured != target
            else "[terminal_server] apt_repository_dir uses it.")

    if target.exists() and not force:
        if not all((target / name).is_file() for name in ("Packages.xz", TEST_REPOSITORY_SOURCE)):
            raise SetupError(f"{target} is incomplete. Use --force to rebuild it.")
        print(f"Kept {target}; not downloaded again.")
        return "kept"

    # The image must already be built locally; loaf does not pull it during setup.
    try:
        inspect = subprocess.run(["docker", "image", "inspect", image], stdout=subprocess.DEVNULL,
                                 stderr=subprocess.PIPE, text=True)
    except OSError as exc:
        raise PartUnavailable(f"Docker is not available: {exc}.") from exc
    if inspect.returncode:
        detail = (inspect.stderr or "").strip()
        if detail and "No such image" not in detail and "No such object" not in detail:
            raise PartUnavailable(f"Cannot inspect the terminal image {image}: {detail}")
        raise PartUnavailable(f"The terminal image {image} is missing. Enable [terminal_server], run loaf build, "
                              "then loaf setup apt-repository.")

    packages = " ".join(TEST_REPOSITORY_PACKAGES)
    print(f"Download {packages} and the dependencies that {image} lacks…", file=sys.stderr, flush=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".loaf-repository-", dir=target.parent) as folder:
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

        # Add the marker and the client source line before publishing the finished repository.
        (staging / TEST_REPOSITORY_LIST).write_text(TEST_REPOSITORY_PACKAGE_LIST, encoding="utf-8")
        (staging / TEST_REPOSITORY_SOURCE).write_text("deb [trusted=yes] file:/run/loaf-apt/repository ./\n",
                                                     encoding="utf-8")
        staging.chmod(0o755)

        # Swap the finished directory in, restoring the old one if the rename fails.
        previous = Path(folder) / "previous"
        if target.exists():
            target.rename(previous)
        try:
            staging.rename(target)
        except BaseException:
            if previous.exists():
                previous.rename(target)
            raise

    print(f"Created {target}: {len(files)} package{'' if len(files) == 1 else 's'}, {format_bytes(sum(files))}.")
    print(hint)
