"""List the pinned third-party components of the tree: a CycloneDX SBOM, or the pinned upstream images.

python3 scripts/inventory.py sbom [--python VERSION] [--output FILE]
python3 scripts/inventory.py images
"""

import argparse
import base64
from configparser import ConfigParser
import json
import os
from pathlib import Path
import re
import sys
from datetime import datetime, timezone
from urllib.parse import quote
from uuid import NAMESPACE_URL, uuid5

ROOT = Path(__file__).resolve().parents[1]
# Folders that hold the committed lock files; the root data/ folder and build output stay out.
SEARCH = ("python-package", "showcase")
SKIP = {"node_modules", "__pycache__", ".venv", ".svelte-kit", "build", ".git"}
DATA = Path("python-package/src/loaf/data")
PIN = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]*\])?==([^\s;\\]+)")
IMAGE = re.compile(r"(?<![\w.:/@-])([a-z0-9][a-z0-9._/-]*):(\w[\w.-]{0,127})@sha256:([0-9a-f]{64})")
# Package URLs of the binaries that a *.lock file pins by release checksum.
LOCKED_BINARIES = {"gitleaks": "pkg:golang/github.com/zricethezav/gitleaks/v8@v{version}"}


# The committed lock files, sorted by path relative to the root.
def lock_files(root: Path) -> list[Path]:
    found = []
    for top in SEARCH:
        for folder, folders, files in os.walk(root / top):
            folders[:] = sorted(name for name in folders if name not in SKIP and not name.endswith(".egg-info"))
            for name in files:
                if re.fullmatch(r"requirements[^/]*\.txt|package-lock\.json|[^/]+\.lock", name):
                    found.append(Path(folder, name).relative_to(root))
    return sorted(found)


# PyPI components of a pip requirements file; every requirement must be pinned with ==.
def pip_components(path: Path, relative: Path) -> list[dict]:
    components = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        text = line.strip()
        if not text or text.startswith(("#", "--hash")):
            continue
        match = PIN.match(text)
        if not match:
            raise ValueError(f"{relative}:{number}: pin the requirement with ==: {text}")
        name = re.sub(r"[-_.]+", "-", match[1]).lower()
        components.append({"type": "library", "name": name, "version": match[2],
                           "purl": f"pkg:pypi/{name}@{quote(match[2], safe='')}"})
    return components


# npm components of a package-lock.json (lockfileVersion 2 or 3), with the registry integrity hash.
def npm_components(path: Path) -> list[dict]:
    components = []
    for location, entry in json.loads(path.read_text(encoding="utf-8")).get("packages", {}).items():
        if not location or entry.get("link") or "version" not in entry:
            continue
        name = entry.get("name") or location.rsplit("node_modules/", 1)[-1]
        namespace, _, short = name.rpartition("/")
        purl_name = f"{quote(namespace)}/{short}" if namespace else short
        component = {"type": "library", "name": name, "version": entry["version"],
                     "purl": f"pkg:npm/{purl_name}@{entry['version']}"}
        algorithm, _, value = entry.get("integrity", "").partition("-")
        if algorithm in ("sha512", "sha384", "sha256") and value:
            component["hashes"] = [{"alg": f"SHA-{algorithm[3:]}", "content": base64.b64decode(value).hex()}]
        if entry.get("dev"):
            component["scope"] = "excluded"
        components.append(component)
    return components


# Binaries pinned as "NAME VERSION sha256:DIGEST" lines.
def binary_components(path: Path, relative: Path) -> list[dict]:
    components = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        fields = line.split()
        if len(fields) != 3 or not re.fullmatch(r"sha256:[0-9a-f]{64}", fields[2]):
            raise ValueError(f"{relative}:{number}: expected NAME VERSION sha256:DIGEST")
        name, version, digest = fields
        purl = LOCKED_BINARIES.get(name, "pkg:generic/" + quote(name) + "@{version}").format(version=version)
        components.append({"type": "application", "name": name, "version": version, "purl": purl,
                           "hashes": [{"alg": "SHA-256", "content": digest.removeprefix("sha256:")}]})
    return components


# Pinned upstream images as (repository:tag, digest, source file): Dockerfiles and the packaged image settings.
def images(root: Path) -> list[tuple[str, str, str]]:
    found = {}
    for dockerfile in sorted((root / DATA / "docker").glob("*/Dockerfile")):
        for match in IMAGE.finditer(dockerfile.read_text(encoding="utf-8")):
            found.setdefault((f"{match[1]}:{match[2]}", match[3]), dockerfile.relative_to(root).as_posix())
    settings = ConfigParser(interpolation=None)
    settings.read(root / DATA / "config/luntu.ini", encoding="utf-8")
    if settings.has_section("images"):
        for key, image in settings.items("images"):
            digest = settings.get("images", f"{key}_hash", fallback="") if key.endswith("_image") else ""
            if digest:
                found.setdefault((image, digest), (DATA / "config/luntu.ini").as_posix())
    return [(image, digest, source) for (image, digest), source in sorted(found.items())]


# Package URL of an image reference; Docker Hub names without a registry get their library/ prefix.
def image_component(image: str, digest: str) -> dict:
    repository, _, tag = image.rpartition(":")
    first = repository.split("/", 1)[0]
    if "." not in first and ":" not in first and first != "localhost":
        repository = "docker.io/" + (repository if "/" in repository else f"library/{repository}")
    name = repository.rsplit("/", 1)[-1]
    url = quote(repository, safe="/")
    return {"type": "container", "name": repository, "version": tag,
            "purl": f"pkg:oci/{name}@sha256%3A{digest}?repository_url={url}&tag={quote(tag, safe='')}",
            "hashes": [{"alg": "SHA-256", "content": digest}]}


# CycloneDX 1.6 SBOM of the project, its lock files, pinned images and an optional bundled CPython.
def sbom(root: Path, python: str = "") -> dict:
    version = re.search(r'(?m)^version\s*=\s*"([^"]+)"',
                        (root / "python-package/pyproject.toml").read_text(encoding="utf-8"))[1]
    components = {}

    def add(component, source):
        entry = components.setdefault(component["purl"], dict(component, properties=[]))
        entry["properties"].append({"name": "loaf:source", "value": source})
        # A dependency that one lock file needs at run time is not excluded because another one builds with it.
        if component.get("scope") != entry.get("scope"):
            entry.pop("scope", None)

    for relative in lock_files(root):
        path = root / relative
        if relative.name == "package-lock.json":
            parsed = npm_components(path)
        elif relative.suffix == ".lock":
            parsed = binary_components(path, relative)
        else:
            parsed = pip_components(path, relative)
        for component in parsed:
            add(component, relative.as_posix())
    for image, digest, source in images(root):
        add(image_component(image, digest), source)
    if python:
        add({"type": "application", "name": "cpython", "version": python,
             "cpe": f"cpe:2.3:a:python:python:{python}:*:*:*:*:*:*:*",
             "purl": f"pkg:generic/cpython@{python}"}, "standalone executable runtime")
    bom = {
        "bomFormat": "CycloneDX",
        "specVersion": "1.6",
        "version": 1,
        "metadata": {
            "tools": {"components": [{"type": "application", "name": "scripts/inventory.py"}]},
            "component": {"type": "application", "bom-ref": "local-ai-ferry", "name": "local-ai-ferry",
                          "version": version, "purl": f"pkg:pypi/local-ai-ferry@{version}"},
        },
        "components": [dict(component, **{"bom-ref": purl}) for purl, component in sorted(components.items())],
    }
    # Reproducible builds pin the time; the serial number follows the content.
    epoch = os.environ.get("SOURCE_DATE_EPOCH")
    if epoch:
        bom["metadata"]["timestamp"] = datetime.fromtimestamp(int(epoch), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    bom["serialNumber"] = f"urn:uuid:{uuid5(NAMESPACE_URL, json.dumps(bom, sort_keys=True))}"
    return bom


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    document = commands.add_parser("sbom", help="write a CycloneDX JSON SBOM")
    document.add_argument("--python", default="", metavar="VERSION", help="add the bundled CPython runtime")
    document.add_argument("--output", type=Path, help="file to write instead of standard output")
    commands.add_parser("images", help="print the pinned upstream images as NAME:TAG@sha256:DIGEST")
    args = parser.parse_args(argv)
    try:
        if args.command == "images":
            for image, digest, _ in images(ROOT):
                print(f"{image}@sha256:{digest}")
            return 0
        text = json.dumps(sbom(ROOT, args.python), indent=2) + "\n"
    except (OSError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    if args.output:
        args.output.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
