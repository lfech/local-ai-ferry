"""Sign and verify the files distributed in a loaf installation."""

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


def digest(stream) -> str:
    result = sha256()
    for block in iter(lambda: stream.read(1024 * 1024), b""):
        result.update(block)
    return result.hexdigest()


def entry(path: Path) -> list[str]:
    mode = path.lstat().st_mode
    if stat.S_ISLNK(mode):
        return ["link", os.readlink(path)]
    if not stat.S_ISREG(mode):
        raise SignatureError(f"Expected an installed file or link at {path}.")
    with path.open("rb") as source:
        return ["file", digest(source)]


def openssl() -> str:
    executable = shutil.which("openssl", path=os.defpath)
    if executable is None:
        raise SignatureError("OpenSSL is required to check the installation signature.")
    return executable


def sign_installation(root: Path, metadata: Path, paths: list[Path], private_key: Path) -> None:
    """Write an Ed25519 signature over the distributed files' names, hashes and link targets."""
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


def verify_installation(root: Path, metadata: Path) -> None:
    manifest = metadata / MANIFEST
    if not all((metadata / name).is_file() for name in (MANIFEST, SIGNATURE, PUBLIC_KEY)):
        raise SignatureError("The installed code signature files are missing.")
    if subprocess.run(
        [openssl(), "pkeyutl", "-verify", "-rawin", "-pubin", "-inkey", str(metadata / PUBLIC_KEY),
         "-in", str(manifest), "-sigfile", str(metadata / SIGNATURE)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env={"OPENSSL_CONF": os.devnull}, check=False,
    ).returncode:
        raise SignatureError("The installed code manifest signature is invalid.")
    files = json.loads(manifest.read_text(encoding="utf-8"))
    if not isinstance(files, dict) or not files:
        raise SignatureError("The signed file list is empty or invalid.")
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


def check(channel: str, *, project: Path, config_dir: Path | None, system: bool) -> bool:
    if channel == "standalone":
        root = Path(sys.base_prefix).parent.resolve()
        metadata = root / SIGNATURE_DIR
    else:
        root = assets.DATA_DIR.parents[len(DEBIAN_DATA.parts) - 1]
        metadata = assets.DATA_DIR / SIGNATURE_DIR
    try:
        verify_installation(root, metadata)
        if channel == "standalone":
            executable = os.environ.get("LOAF_RELEASE_EXECUTABLE")
            if not executable:
                raise SignatureError("Cannot locate the standalone executable.")
            verify_executable(Path(executable), root)
        return True
    except (OSError, ValueError) as exc:
        print(f"Warning: Loaf code signature check failed. {exc}", file=sys.stderr)
    try:
        # The override must come from deployment settings outside the failed installation.
        if system:
            directory = config.system_directory() or assets.system_directories()[0]
            layers = (directory,)
        else:
            layers = config.layers(assets.config_dir(), config_dir or project / "config")[1:]
        if config.load(*layers, system=system).package_code_signature_fail_allow:
            return True
    except (OSError, ValueError):
        pass
    print("Verify or reinstall the release. To continue anyway, set [package] "
          "code_signature_fail_allow = true in the deployment's config.ini.", file=sys.stderr)
    return False
