"""Put the files of a fixed Python 3.14 under a folder, for the SearXNG image: patch_python.py URL SHA256 FOLDER.

It does nothing when the image's own Python is fixed already or belongs to another release line, so that a newer SearXNG
image in [images] searxng_image keeps its own."""

import hashlib
import io
from pathlib import PurePosixPath
import sys
import tarfile
import urllib.request

FIXED = (3, 14, 10)
# The interpreter, which holds its library, and the standard library, without Tk, pip and what compiles C extensions.
PROGRAM, LIBRARY = "bin/python3.14", "lib/python3.14/"
UNWANTED = ("lib/python3.14/site-packages/", "lib/python3.14/config-3.14", "lib/python3.14/ensurepip/",
            "lib/python3.14/idlelib/", "lib/python3.14/tkinter/", "lib/python3.14/turtledemo/")


def main(url: str, sha256: str, folder: str) -> None:
    if sys.version_info[:2] != FIXED[:2] or sys.version_info[:3] >= FIXED:
        print(f"The image has Python {sys.version.split()[0]}, which stays.")
        return
    with urllib.request.urlopen(url, timeout=300) as answer:
        data = answer.read()
    if (found := hashlib.sha256(data).hexdigest()) != sha256:
        raise SystemExit(f"{url} has the SHA-256 {found}, not {sha256}.")
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        for member in archive:
            name = PurePosixPath(member.name).relative_to("python").as_posix() + "/" * member.isdir()
            if name == PROGRAM or (name.startswith(LIBRARY) and not name.startswith(UNWANTED)):
                member.name = f"usr/{name}"
                member.uid = member.gid = 0
                member.uname = member.gname = "root"
                archive.extract(member, folder, filter="tar")


if __name__ == "__main__":
    main(*sys.argv[1:])
