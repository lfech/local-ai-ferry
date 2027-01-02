#!/usr/bin/env bash
# Build the loaf Debian package from a built wheel: scripts/build-deb.sh WHEEL [OUTPUT_DIRECTORY]
set -euo pipefail

# Resolve the wheel and output directory before changing into the project root.
wheel=$(readlink -f -- "${1:?Use scripts/build-deb.sh WHEEL [OUTPUT_DIRECTORY]}")
output=$(mkdir -p -- "${2:-data/dist}" && readlink -f -- "${2:-data/dist}")
cd "$(dirname "$0")/.."

# Locate the packaging sources and pin the reproducible build inputs.
debian=python-package/src/loaf/data/packaging/debian
host_python=${LOAF_BUILD_PYTHON:-python3}
maintainer=${LOAF_DEB_MAINTAINER:-Local AI Ferry maintainers <maintainers@local-ai-ferry.invalid>}

# Derive a stable timestamp from the last commit unless the caller provides one.
export SOURCE_DATE_EPOCH=${SOURCE_DATE_EPOCH:-$(git log -1 --format=%ct 2>/dev/null || date +%s)}

# Build in a private staging tree that is removed on exit.
stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT
root="$stage/root"
site="$root/usr/lib/python3/dist-packages"

# Use a caller-supplied signing key or generate a throwaway one for this build.
signing_key=${LOAF_SIGNING_KEY_FILE:-"$stage/signing-key.pem"}
if [[ -z ${LOAF_SIGNING_KEY_FILE:-} ]]; then
    (umask 077; openssl genpkey -algorithm ED25519 -out "$signing_key")
fi
mkdir -p "$site" "$root/DEBIAN" "$root/usr/bin" "$root/usr/share/doc/loaf" \
    "$root/usr/share/man/man1" "$root/usr/share/bash-completion/completions" "$root/usr/lib/systemd/system"

# Install the wheel as a Debian system package and generate the system files from it.
"$host_python" -I - "$wheel" "$site" "$root" <<'PY'
import gzip
import json
import shutil
import sys
import zipfile
from pathlib import Path

wheel, site, root = map(Path, sys.argv[1:])
with zipfile.ZipFile(wheel) as archive:
    archive.extractall(site)
info, = site.glob("*.dist-info")
(info / "RECORD").unlink()
# /usr/share/doc/loaf/copyright carries the license and notices.
for license in sorted((info / "licenses").iterdir()):
    license.unlink()
(info / "licenses").rmdir()
(info / "INSTALLER").write_text("debian\n", encoding="utf-8")
sys.dont_write_bytecode = True
sys.path.insert(0, str(site))
from loaf import assets, completion, config, docs, setup, transfer

defaults = assets.config_dir()
settings = config.load(defaults)
config_dir, data_dir = config.package_directories(settings)
package_config = root / config_dir.relative_to("/")
package_config.mkdir(parents=True)
# CFG-6
conffiles = []
for name in ("models.ini", "mcpo.json"):
    if (defaults / name).is_file():
        shutil.copyfile(defaults / name, package_config / name)
        conffiles.append(config_dir / name)
(root / "DEBIAN/conffiles").write_text("".join(f"{name}\n" for name in conffiles), encoding="utf-8")
(assets.DATA_DIR / "debian-package").write_text(
    json.dumps({"config": str(config_dir), "data": str(data_dir)}) + "\n", encoding="utf-8",
)
for name, destination, mode in (
    ("postinst", "DEBIAN/postinst", 0o755),
    ("postrm", "DEBIAN/postrm", 0o755),
    ("loaf.service", "usr/lib/systemd/system/loaf.service", 0o644),
    ("README.Debian", "usr/share/doc/loaf/README.Debian", 0o644),
):
    template = (Path("python-package/src/loaf/data/packaging/debian") / name).read_text(encoding="utf-8")
    target = root / destination
    target.write_text(template.replace("@SYSTEM_CONFIG_DIR@", str(config_dir))
                      .replace("@SYSTEM_DATA_DIR@", str(data_dir)), encoding="utf-8")
    target.chmod(mode)
if settings.package_system_create_test_repository:
    setup.create_test_repository(transfer.image_names(config.namespace(settings.namespace_name),
                                                      include_terminal=True)[-1],
                                 directory=root / data_dir.relative_to("/") / setup.TEST_REPOSITORY_DIR)

# Keep the tests and their fixtures root-owned, even though the deployment data directory is group-writable.
verification = root / assets.SYSTEM_TEST_SOURCE.relative_to("/")
verification.mkdir(parents=True)
for name in (".gitignore", "AGENTS.md", "CONTRIBUTING.md", "LICENSE.txt", "README.md", "SECURITY.md",
             "THIRD_PARTY_NOTICES.txt"):
    shutil.copyfile(name, verification / name)
# The generated standalone launcher is already installed from the wheel above.
for name in (".github", ".gitea", "docs", "python-package/src", "python-package/tests", "scripts"):
    shutil.copytree(name, verification / name, symlinks=True,
                    ignore=shutil.ignore_patterns("__pycache__", "*.egg-info", ".loaf-*", "*.key", "*.key.old",
                                                  "standalone"))
for name in ("LICENSE.txt", "README.md", "THIRD_PARTY_NOTICES.txt", "pyproject.toml"):
    shutil.copyfile(Path("python-package") / name, verification / "python-package" / name)
shutil.copytree(defaults, verification / "config", ignore=shutil.ignore_patterns("model-examples"))
with gzip.GzipFile(root / "usr/share/man/man1/loaf.1.gz", "wb", 9, mtime=0) as manual:
    manual.write(docs.manual_page().encode("utf-8"))
# bash-completion loads it on first use; dpkg removes it with the package.
(root / "usr/share/bash-completion/completions/loaf").write_text(completion.script(system=True), encoding="utf-8")
metadata = (info / "METADATA").read_text(encoding="utf-8")
fields = dict(line.split(": ", 1) for line in metadata.split("\n\n", 1)[0].splitlines() if ": " in line)
homepage = next(entry.split(", ", 1)[1] for entry in metadata.splitlines()
                if entry.startswith("Project-URL: Repository, "))
(root.parent / "version").write_text(fields["Version"], encoding="utf-8")
(root.parent / "homepage").write_text(homepage, encoding="utf-8")
(root.parent / "config-dir").write_text(str(config_dir), encoding="utf-8")
(root.parent / "data-dir").write_text(str(data_dir), encoding="utf-8")
PY
version=$(cat "$stage/version")

# Debian packages ship sources; Python compiles them as needed.
find "$site" -name __pycache__ -prune -exec rm -rf {} +
homepage=$(cat "$stage/homepage")

# The launcher forces the packaged module path under a clean Python.
cat > "$root/usr/bin/loaf" <<'PY'
#!/usr/bin/python3 -IS
import sys

# Use the Debian package's modules, including when a separate wheel is installed globally.
sys.path.append("/usr/lib/python3/dist-packages")
from loaf.cli import main

raise SystemExit(main(verify_code="debian"))
PY

# Ship notices, lintian overrides and the Debian metadata files.
install -m 644 THIRD_PARTY_NOTICES.txt "$root/usr/share/doc/loaf/THIRD_PARTY_NOTICES.txt"
install -d "$root/usr/share/lintian/overrides"
install -m 644 "$debian/lintian-overrides" "$root/usr/share/lintian/overrides/loaf"

# Generate the machine-readable copyright from the project license.
{
    printf 'Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/\n'
    printf 'Upstream-Name: Local AI Ferry\nSource: %s\n\nFiles: *\n' "$homepage"
    printf 'Copyright: %s\n' "$(sed -n '1s/^Copyright (c) //p' LICENSE.txt)"
    printf 'License: BSD-3-Clause\n'
    sed -n '3,$p' LICENSE.txt | sed -e 's/^$/./' -e 's/^/ /'

    # The two Open WebUI example functions by Fu-Jie keep their MIT notice.
    examples=usr/lib/python3/dist-packages/loaf/data/docs/examples/functions
    fu_jie="$site/loaf/data/docs/examples/functions/LICENSE.fu-jie.txt"
    printf '\nFiles: %s/markdown_normalizer.py %s/metadata_id_debug.py\n' "$examples" "$examples"
    printf 'Copyright: %s\n' "$(sed -n 's/^Copyright (c) //p' "$fu_jie" | head -n 1)"
    printf 'License: MIT\n'
    sed -n '/^Permission/,$p' "$fu_jie" | sed -e '${/^$/d;}' -e 's/^$/./' -e 's/^/ /'

    # The standalone executable embeds a CPython runtime; its own LICENSE.txt lists every notice of it.
    if [[ -f "$site/loaf/data/standalone/loaf" ]]; then
        printf '\nFiles: usr/lib/python3/dist-packages/loaf/data/standalone/loaf\n'
        printf 'Copyright: %s and the authors of the bundled components\n' \
            "$(sed -n '1s/^Copyright (c) //p' LICENSE.txt)"
        printf 'License: BSD-3-Clause and PSF-2.0 and Apache-2.0 and MIT and MPL-2.0 and LGPL-3.0\n'
        printf ' The executable carries loaf under BSD-3-Clause, the CPython runtime of\n'
        printf ' Python Build Standalone (PSF-2.0, OpenSSL under Apache-2.0, permissive\n'
        printf ' libraries), and pip and setuptools (MIT, with MPL-2.0 and LGPL-3.0 parts\n'
        printf ' in source form). Run "loaf --license" or see LICENSE.txt of the release\n'
        printf ' for the full notices and source locations.\n'
        printf ' .\n On Debian systems, the full texts of the Apache License 2.0, the LGPL 3.0\n'
        printf ' and the MPL 2.0 are in /usr/share/common-licenses/Apache-2.0, LGPL-3 and\n'
        printf ' MPL-2.0.\n'
    fi
} > "$root/usr/share/doc/loaf/copyright"

# Generate a reproducible changelog and install the PRERM script.
{
    printf 'loaf (%s) unstable; urgency=medium\n\n' "$version"
    printf '  * Release %s.\n  * Release notes: %s/releases\n\n' "$version" "$homepage"

    printf ' -- %s  %s\n' "$maintainer" "$(date -u -R -d "@$SOURCE_DATE_EPOCH")"
} | gzip -9n > "$root/usr/share/doc/loaf/changelog.gz"

# Normalize modes while keeping launchers and helpers executable.
install -m 755 "$debian/prerm" "$root/DEBIAN/"
find "$root" -path "$root/DEBIAN" -prune -o -type d -exec chmod 755 {} +
find "$root" -path "$root/DEBIAN" -prune -o -type f -exec chmod 644 {} +
chmod 755 "$root/usr/bin/loaf"
find "$root/usr/share/loaf/verification" -type f \( -name '*.sh' -o -name 'release.py' \) -exec chmod 755 {} +
find "$site/loaf/data/docker" -name "*.sh" -exec chmod 755 {} +
# The standalone executable from the release wheel, which backups of the system deployment include.
if [[ -f "$site/loaf/data/standalone/loaf" ]]; then
    chmod 755 "$site/loaf/data/standalone/loaf"
fi

# Sign the launcher and installed package files with the build key.
"$host_python" -BI - "$site" "$root" "$signing_key" <<'PY'
from pathlib import Path
import sys

site, root, key = map(Path, sys.argv[1:])
sys.path.insert(0, str(site))
from loaf import assets, signing

paths = [Path("usr/bin/loaf"), (site / "loaf").relative_to(root), assets.SYSTEM_TEST_SOURCE.relative_to("/")]
signing.sign_installation(root, assets.DATA_DIR / signing.SIGNATURE_DIR, paths, key)
PY

# Record checksums excluding maintainer scripts and conffiles.
(cd "$root" && find . -path ./DEBIAN -prune -o -path ".$(cat "$stage/config-dir")" -prune -o -type f -printf '%P\0' | sort -z |
    xargs -0 md5sum) > "$root/DEBIAN/md5sums"

# Render the control file with the resolved size and deployment paths.
installed_size=$(du -sk --exclude=DEBIAN "$root" | cut -f1)
sed -e "s|@VERSION@|$version|" -e "s|@MAINTAINER@|$maintainer|" -e "s|@INSTALLED_SIZE@|$installed_size|" \
    -e "s|@SYSTEM_CONFIG_DIR@|$(cat "$stage/config-dir")|" -e "s|@SYSTEM_DATA_DIR@|$(cat "$stage/data-dir")|" \
    -e "s|@HOMEPAGE@|$homepage|" "$debian/control.in" > "$root/DEBIAN/control"

# Pin every timestamp to SOURCE_DATE_EPOCH for reproducibility.
find "$root" -exec touch --no-dereference -d "@$SOURCE_DATE_EPOCH" {} +
package="$output/loaf_${version}_all.deb"

# Build the package and run lintian when it is available.
dpkg-deb --root-owner-group -Zxz --build "$root" "$package" >/dev/null
if command -v lintian >/dev/null; then
    lintian --profile debian --fail-on error "$package"
fi
printf 'Debian package ready at %s\n' "$package"
