"""Sign and verify the files distributed in a loaf installation.

The integrity check finds changed or damaged files with the public key that the installation carries. The
authentication check also requires that key to have the SHA-256 that the deployment's settings pin.
"""

from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys

from . import assets, config


SIGNATURE_DIR = ".loaf-signature"
MANIFEST = "manifest.json"
SIGNATURE = "manifest.sig"
PUBLIC_KEY = "public-key.pem"
DEBIAN_DATA = Path("usr/lib/python3/dist-packages/loaf/data")


class SignatureError(ValueError):
    """The installation does not match its signed manifest."""


# Stream a file through SHA-256 in fixed-size blocks.
def digest(stream) -> str:
    result = sha256()
    for block in iter(lambda: stream.read(1024 * 1024), b""):
        result.update(block)

    return result.hexdigest()


# Describe a regular file or symlink as a manifest entry.
def entry(path: Path) -> list[str]:
    mode = path.lstat().st_mode

    if stat.S_ISLNK(mode):
        return ["link", os.readlink(path)]
    if not stat.S_ISREG(mode):
        raise SignatureError(f"Expected an installed file or link at {path}.")

    with path.open("rb") as source:
        return ["file", digest(source)]


# Locate openssl on the system path, failing when it is unavailable.
def openssl() -> str:
    executable = shutil.which("openssl", path=os.defpath)

    if executable is None:
        raise SignatureError("OpenSSL is required to check the installation signature.")

    return executable


def sign_installation(root: Path, metadata: Path, paths: list[Path], private_key: Path) -> None:
    """Write an Ed25519 signature over the distributed files' names, hashes and link targets (PKG-2)."""
    metadata.mkdir()
    files = {}

    for path in paths:
        source = root / path
        members = (sorted(source.rglob("*")) if source.is_dir() and not source.is_symlink() else (source,))
        for member in members:
            if member.is_relative_to(metadata) or (member.is_dir() and not member.is_symlink()):
                continue
            files[member.relative_to(root).as_posix()] = entry(member)

    if not files:
        raise SignatureError("The installation has no files to sign.")

    manifest = metadata / MANIFEST
    manifest.write_text(json.dumps(files, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    command = openssl()
    subprocess.run([command, "pkey", "-in", str(private_key), "-pubout", "-out", str(metadata / PUBLIC_KEY)],
                   check=True)
    subprocess.run([command, "pkeyutl", "-sign", "-rawin", "-inkey", str(private_key), "-in", str(manifest),
                    "-out", str(metadata / SIGNATURE)], check=True)


# Verify the manifest signature and every listed file's hash and link target (PKG-3).
def verify_installation(root: Path, metadata: Path, key_sha256: str | None = None) -> None:
    manifest = metadata / MANIFEST
    if not all((metadata / name).is_file() for name in (MANIFEST, SIGNATURE, PUBLIC_KEY)):
        raise SignatureError("The installed code signature files are missing.")

    if key_sha256 is not None and (found := key_digest(metadata / PUBLIC_KEY)) != key_sha256:
        raise SignatureError(f"The installation is signed with the key {found}, not with the pinned key "
                             f"{key_sha256 or '(none: run loaf setup signature-key)'}.")

    if subprocess.run(
        [openssl(), "pkeyutl", "-verify", "-rawin", "-pubin", "-inkey", str(metadata / PUBLIC_KEY),
         "-in", str(manifest), "-sigfile", str(metadata / SIGNATURE)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env={"OPENSSL_CONF": os.devnull}, check=False,
    ).returncode:
        raise SignatureError("The installed code manifest signature is invalid.")

    files = json.loads(manifest.read_text(encoding="utf-8"))
    if not isinstance(files, dict) or not files:
        raise SignatureError("The signed file list is empty or invalid.")

    # Refuse absolute or escaping paths before reading any listed file.
    for name, expected in files.items():
        relative = Path(name)
        path = root / relative
        if relative.is_absolute() or ".." in relative.parts or path.parent.resolve() != path.parent:
            raise SignatureError(f"Invalid installed file path {name!r}.")
        if entry(path) != expected:
            raise SignatureError(f"Installed file differs from its signed copy: {name}.")


def verify_executable(executable: Path, root: Path) -> None:
    """Check the executable even when it uses an extracted runtime cache."""
    expected = os.environ.get("LOAF_RELEASE_PAYLOAD_SHA256", "")

    if len(expected) != 64:
        raise SignatureError("The standalone launcher is missing its payload hash.")

    with executable.open("rb") as source:
        header = bytearray()
        while line := source.readline(65536):
            header.extend(line)
            if len(header) > 65536:
                break
            if line == b"__LOAF_PAYLOAD__\n":
                template = header.replace(expected.encode("ascii"), b"@BUNDLE_ID@")
                expected_header = (root / ".loaf-launcher.sha256").read_text(encoding="ascii").strip()
                if sha256(template).hexdigest() != expected_header:
                    raise SignatureError("The standalone launcher differs from its signed copy.")
                if digest(source) != expected:
                    raise SignatureError("The standalone executable's payload hash is invalid.")
                return

    raise SignatureError("The standalone executable's payload marker is missing.")


# SHA-256 of the public key, used to pin the expected signer.
def key_digest(path: Path) -> str:
    with path.open("rb") as source:
        return digest(source)


def channel() -> str | None:
    """The signed installation that runs: the Debian package, the standalone executable, or None."""
    return "debian" if assets.debian_package() else "standalone" if assets.standalone_executable() else None


def installation(channel: str) -> tuple[Path, Path]:
    """The installation's root and its signature directory."""
    if channel == "standalone":
        root = Path(sys.base_prefix).parent.resolve()
        return root, root / SIGNATURE_DIR

    return assets.DATA_DIR.parents[len(DEBIAN_DATA.parts) - 1], assets.DATA_DIR / SIGNATURE_DIR


def deployment_settings(*, project: Path, config_dir: Path | None, system: bool) -> config.Settings | None:
    """The settings of the deployment's own layers, which a changed installation cannot change."""
    try:
        if system:
            layers: tuple[Path, ...] = (config.system_directory() or assets.system_directories()[0],)
        else:
            layers = config.layers(assets.config_dir(), config_dir or project / "config")[1:]

        return config.load(*layers, system=system)
    except (OSError, ValueError):
        # The launcher reports invalid settings itself.
        return None


# Run the integrity or authentication check, honoring the fail-open setting (PKG-3).
def check(channel: str, *, project: Path, config_dir: Path | None, system: bool) -> bool:
    settings = deployment_settings(project=project, config_dir=config_dir, system=system)
    authentication = settings is not None and settings.package_code_signature == "authentication"
    key = settings.package_code_signature_key_sha256 if settings is not None and authentication else None
    root, metadata = installation(channel)

    try:
        verify_installation(root, metadata, key)

        if channel == "standalone":
            executable = os.environ.get("LOAF_RELEASE_EXECUTABLE")
            if not executable:
                raise SignatureError("Cannot locate the standalone executable.")
            verify_executable(Path(executable), root)

        return True
    except (OSError, ValueError) as exc:
        print(f"Warning: Loaf code {'authentication' if authentication else 'integrity'} check failed. {exc}",
              file=sys.stderr)

    if settings is not None and settings.package_code_signature_fail_allow:
        return True

    print("Verify or reinstall the release. To continue anyway, set [package] "
          "code_signature_fail_allow = true in the deployment's cli.ini.", file=sys.stderr)

    return False
