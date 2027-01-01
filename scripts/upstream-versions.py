#!/usr/bin/env python3
"""Check that every pinned upstream image is its project's latest official release (PKG-6).

Usage: scripts/upstream-versions.py [--json FILE]

For each image that `scripts/inventory.py images` lists, the registry's tags are read and compared with the pinned tag:

- A newer tag of the same form is a newer release. The form is the tag with every number replaced, so `3.15-slim-trixie`
  is compared with `3.16-slim-trixie` but never with `3.16-rc-slim-trixie`, `3.16.0a3-slim-trixie` or `latest`, and a
  pin of `13-slim` follows `14-slim`. A trailing build hash (`2027.1.1-b1f98f4d7`) belongs to the version. Tags with
  development, alpha, beta, release-candidate, preview or nightly words never count.
- A pinned digest that the tag no longer names means that upstream rebuilt the tag (a base image's security update).

A hold in scripts/upstream-holds.json keeps one pin on an older release line for a stated reason, for example a
Python line that a pinned package does not support yet: the pin must then be the latest release of that line, and the
check prints the hold, its reason and the newest release beyond it.

It prints one line per image and exits 1 when a pin is behind, 2 when a registry cannot be read. It needs network
access and no login: Docker Hub and GHCR serve anonymous pull tokens.
"""

import argparse
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import inventory  # noqa: E402

UNSTABLE = re.compile(r"(?i)(?:^|[^a-z])(?:dev|devel|alpha|beta|rc|pre|preview|nightly|edge|canary|snapshot|test|unstable|next)"
                      r"(?:[^a-z]|$)|\d(?:a|b|rc)\d")
HASH_SUFFIX = re.compile(r"-[0-9a-f]{7,12}$")
NUMBER = re.compile(r"\d+")
ACCEPT = ", ".join(("application/vnd.oci.image.index.v1+json", "application/vnd.docker.distribution.manifest.list.v2+json",
                    "application/vnd.oci.image.manifest.v1+json",
                    "application/vnd.docker.distribution.manifest.v2+json"))
TIMEOUT = 30
HOLDS = ROOT / "scripts" / "upstream-holds.json"


class RegistryError(Exception):
    pass


def split_image(image: str) -> tuple[str, str, str]:
    """(registry host, repository path, tag) of `repository:tag`; Docker Hub names get their library/ prefix."""
    name, tag = image.rsplit(":", 1)
    first = name.split("/", 1)[0]
    if "/" in name and ("." in first or ":" in first or first == "localhost"):
        host, path = name.split("/", 1)
    else:
        host, path = "registry-1.docker.io", name if "/" in name else f"library/{name}"
    return host, path, tag


def form(tag: str) -> str:
    """The tag with its version numbers replaced: tags of one form are releases of one line."""
    return NUMBER.sub("#", HASH_SUFFIX.sub("-HASH", tag))


def key(tag: str) -> tuple[int, ...]:
    return tuple(int(n) for n in NUMBER.findall(HASH_SUFFIX.sub("", tag)))


def official(tag: str) -> bool:
    return not UNSTABLE.search(HASH_SUFFIX.sub("", tag))


def candidates(pinned: str, tags: list[str]) -> list[str]:
    """The official tags of the pinned tag's form that are not older than it, newest first."""
    shape = form(pinned)
    found = {tag for tag in tags if form(tag) == shape and official(tag) and key(tag) >= key(pinned)} | {pinned}
    return sorted(found, key=key, reverse=True)


class Registry:
    """An anonymous Docker Registry HTTP API v2 client with one pull token per repository."""

    def __init__(self):
        self.tokens: dict[tuple[str, str], str] = {}

    def _open(self, host: str, path: str, url: str, method: str = "GET"):
        headers = {"Accept": ACCEPT, "User-Agent": "loaf-upstream-versions"}
        if token := self.tokens.get((host, path)):
            headers["Authorization"] = f"Bearer {token}"
        try:
            return urllib.request.urlopen(urllib.request.Request(url, headers=headers, method=method), timeout=TIMEOUT)
        except urllib.error.HTTPError as error:
            challenge = error.headers.get("WWW-Authenticate", "")
            if error.code != 401 or (host, path) in self.tokens or not challenge.lower().startswith("bearer "):
                raise RegistryError(f"{url}: HTTP {error.code}") from None
            fields = dict(re.findall(r'(\w+)="([^"]*)"', challenge))
            query = urllib.parse.urlencode({"service": fields.get("service", host),
                                            "scope": fields.get("scope", f"repository:{path}:pull")})
            try:
                with urllib.request.urlopen(f"{fields['realm']}?{query}", timeout=TIMEOUT) as answer:
                    data = json.load(answer)
            except (OSError, ValueError, KeyError) as exc:
                raise RegistryError(f"{host}: no pull token for {path}: {exc}") from None
            self.tokens[(host, path)] = data.get("token") or data.get("access_token") or ""
            return self._open(host, path, url, method)
        except OSError as error:
            raise RegistryError(f"{url}: {error}") from None

    def tags(self, host: str, path: str) -> list[str]:
        found, url = [], f"https://{host}/v2/{path}/tags/list?n=1000"
        while url:
            with self._open(host, path, url) as answer:
                found += json.load(answer).get("tags") or []
                link = answer.headers.get("Link", "")
            match = re.search(r"<([^>]+)>", link)
            url = urllib.parse.urljoin(f"https://{host}/", match[1]) if match else ""
        return found

    def digest(self, host: str, path: str, tag: str) -> str:
        with self._open(host, path, f"https://{host}/v2/{path}/manifests/{tag}", method="HEAD") as answer:
            value = answer.headers.get("Docker-Content-Digest", "")
        if not value.startswith("sha256:"):
            raise RegistryError(f"{host}/{path}:{tag}: the registry names no digest")
        return value.removeprefix("sha256:")


def load_holds(path: Path = HOLDS) -> dict[str, dict]:
    """The holds by pinned `repository:tag`; each names its `reason`."""
    entries = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []
    holds = {}
    for entry in entries:
        if not isinstance(entry, dict) or not entry.get("image") or not entry.get("reason"):
            raise SystemExit(f"{path}: every hold needs image (repository:tag) and reason")
        holds[entry["image"]] = entry
    return holds


def latest(registry: Registry, host: str, path: str, pinned: str, line: tuple[int, ...] = ()) -> tuple[str, str]:
    """The newest official release and its digest. A numbered tag that names the same image as a development alias
    (Ubuntu tags its coming release `27.04` and `devel`) is a development version too. Of several tags of one version
    (a build hash after a date), the one that `latest` names wins."""
    tags = registry.tags(host, path)
    aliases = [tag for tag in tags if not NUMBER.search(tag) and not official(tag)]
    development = {registry.digest(host, path, alias) for alias in aliases}
    current = registry.digest(host, path, "latest") if "latest" in tags else ""
    ranked = [tag for tag in candidates(pinned, tags) if key(tag)[:len(line)] == line]
    for version in dict.fromkeys(key(tag) for tag in ranked):
        named = [(tag, registry.digest(host, path, tag)) for tag in ranked if key(tag) == version]
        named = [(tag, digest) for tag, digest in named if digest not in development]
        if named:
            return next(((t, d) for t, d in named if d == current), named[0])
    raise RegistryError(f"{host}/{path}: no official release of the form {form(pinned)}")


def check(images: list[tuple[str, str]], registry: Registry, holds: dict[str, dict] | None = None) -> list[dict]:
    """One result per pin; `state` is current, held, newer release, rebuilt or unreadable."""
    holds = load_holds() if holds is None else holds
    results = []
    for image, digest in images:
        host, path, tag = split_image(image)
        entry = {"image": image, "digest": digest, "latest": tag, "latest_digest": None, "state": "current"}
        hold = holds.get(image)
        try:
            if hold:
                newest_release, _ = latest(registry, host, path, tag)
                entry["latest"], entry["latest_digest"] = latest(registry, host, path, tag, key(tag))
                entry.update(reason=hold["reason"], beyond=newest_release)
            else:
                entry["latest"], entry["latest_digest"] = latest(registry, host, path, tag)
        except RegistryError as error:
            entry.update(state="unreadable", error=str(error))
        else:
            if hold and entry["latest"] == tag and entry["latest_digest"] == digest:
                entry["state"] = "held" if entry["beyond"] != tag else "current"
            elif entry["latest"] != tag:
                entry["state"] = "newer release"
            elif entry["latest_digest"] != digest:
                entry["state"] = "rebuilt"
        results.append(entry)
    return results


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--json", type=Path, help="also write the results as JSON")
    args = parser.parse_args(argv)
    pinned = sorted({(image, digest) for image, digest, _ in inventory.images(ROOT)})
    results = check(pinned, Registry())
    for entry in results:
        name = entry["image"]
        if entry["state"] == "current":
            print(f"ok       {name}")
        elif entry["state"] == "held":
            print(f"held     {name}: {entry['reason']} (newest: {entry['beyond']})")
        elif entry["state"] == "unreadable":
            print(f"ERROR    {name}: {entry['error']}")
        else:
            repository = name.rsplit(":", 1)[0]
            print(f"BEHIND   {name}: {entry['state']}, pin {repository}:{entry['latest']}@sha256:{entry['latest_digest']}")
    if args.json:
        args.json.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    if any(entry["state"] == "unreadable" for entry in results):
        return 2
    return 1 if any(entry["state"] not in ("current", "held") for entry in results) else 0


if __name__ == "__main__":
    raise SystemExit(main())
