# Make a release

[Project overview](../../README.md)

GitHub and Gitea create a draft release when you push a version tag.
Each draft gets the `loaf` executable for Linux amd64, an optional Python
wheel, the `loaf_<version>_all.deb` Debian package, the standalone
`LICENSE.txt`, the release's `loaf-signing-key.pem`, the inventory `loaf-sbom.cdx.json`,
and `SHA256SUMS`. The source code
of the tag is the archive that GitHub and Gitea offer with every release. The
wheel and the Debian package carry the same standalone executable, which
exports from them include.

[GitHub releases](https://docs.github.com/en/repositories/releasing-projects-on-github)

## Quick release

Run from the checkout root on `main` to release `v0.18.0` to the `github` remote.
For email privacy, update the current commit's author and committer email before
the first push.

> ⚠️ **Version bump**\
> Every release must update `version` in `python-package/pyproject.toml`. The shipped
> `code_signature_key_url` uses `%RELEASE%`, which is replaced with the running release
> number when settings load, so it follows the version automatically. Also update the
> version examples in this guide.

1. Review and stage the changes, new files included. Git ignores the installer caches; check that the
   untracked files (`??`) in the first list all belong to the release.

   ```bash
   git status --short
   git add -A
   git diff --cached --check
   git diff --cached --stat
   ```

2. Commit, push `main`, and preview the tag.

   ```bash
   git commit -m "Prepare Local AI Ferry v0.18.0" &&
   git push -u github main &&
   python3 scripts/release.py --dry-run github
   ```

3. Push the tag once **Verify** passes. The **Release** workflow builds and
   attaches the assets to a draft.

   ```bash
   python3 scripts/release.py -m "Initial public release of Local AI Ferry." github
   ```

4. After **Release** succeeds, review the draft and its attachments in GitHub
   **Releases** and click **Publish release**. You can also review and publish
   it with the GitHub CLI.

   ```bash
   gh release view v0.18.0 --repo lfech/local-ai-ferry
   gh release edit v0.18.0 --repo lfech/local-ai-ferry --draft=false
   ```

[GitHub commit email guidance](https://docs.github.com/en/account-and-profile/how-tos/email-preferences/setting-your-commit-email-address) ·
[GitHub CLI reference](https://cli.github.com/manual/gh_release_edit)

## Inventory and vulnerabilities

`loaf-sbom.cdx.json` lists the pinned components of the release in the
[CycloneDX](https://cyclonedx.org/) format: the locked Python and npm packages, the
upstream images with their digests and the bundled Python runtime. Packages of the
operating system inside the images are not in it; the image scan covers them.

| Check | When | Result |
| --- | --- | --- |
| Dependabot | GitHub publishes an advisory | A pull request with the fixed version. Enable **Dependabot security updates** in the repository's security settings once |
| Workflow **Upstream versions** | Every push to `main`, every pull request, weekly, by hand | Fails when an upstream image is not its latest official release, or its tag names a newer digest (PKG-6) |
| `python3 scripts/vulnerability-scan.py`, on the development host | Whenever pins, lock files or images change, and before every release | Fails on any vulnerability that a newer lock-file pin fixes, whatever its severity, and on an image that is behind; warns about what only a custom patch or upstream's next release could fix (PKG-7) |

The vulnerability check runs locally in the development flow
([Vulnerability check](../specification/development.md#vulnerability-check)); GitHub only checks that
the pins are current. Do not release while either fails: update the pin, the lock file or the image,
or change the setting that fixes the finding. A warning needs a custom patch, and the author decides
whether to apply one. The critical warnings that remain go into the [security record](../records/security.md);
the scan writes them to `critical-unfixed.json` beside its reports in `data/vulnerability-scan/`.

An offline host gets its security updates like any other version: build or download the
new release on a connected host, rebuild the images there, export, and import on the
offline host ([Transfer](transfer.md)). To check an installed version, scan its
inventory on a connected host with a current database:

```bash
grype sbom:loaf-sbom.cdx.json
```

## Release signatures

The build signs a manifest of the standalone runtime and a manifest of the
Debian program files with Ed25519. It uses OpenSSL and generates a fresh
signing key for each release build; the key signs only that release, and the
build destroys the private key after packaging. Set `LOAF_SIGNING_KEY_FILE` to
an absolute path to use an existing Ed25519 private key in a local build. The
built files contain the manifest, signature and public key. The launchers
verify these files offline with OpenSSL 3 on each run. Verification uses the
release's program files and leaves deployment settings editable.

| Item | Format |
| --- | --- |
| Signing key | Ed25519 private key in PKCS #8 PEM, as `openssl genpkey -algorithm ED25519` writes it |
| Public key | Ed25519 SubjectPublicKeyInfo in PEM (`-----BEGIN PUBLIC KEY-----`), in `.loaf-signature/public-key.pem` and as the release asset `loaf-signing-key.pem` |
| Signature | Raw Ed25519 signature of `manifest.json`, which lists the SHA-256 of every program file and the target of every link |
| Key fingerprint | SHA-256 of the public key file, as `sha256sum loaf-signing-key.pem` prints it |

Every release tag build publishes its public key as `loaf-signing-key.pem`,
also listed in `SHA256SUMS`. Because each release has its own key, the
default `[package] code_signature_key_url` uses `%RELEASE%`, which is
replaced with the running release number when settings load, such as
`https://github.com/lfech/local-ai-ferry/releases/download/v0.18.0/loaf-signing-key.pem`.
An installation therefore authenticates against the key of its own release,
not a later one.

The key proves that the files are unchanged since the build, the integrity
check. To let users also authenticate the release's origin:

1. Download `loaf-signing-key.pem` from the release and read its fingerprint
   with `sha256sum loaf-signing-key.pem`.
2. Publish the fingerprint on a second channel, such as a web page of your
   own or the release notes, and optionally the public key file on your
   own web server.

Users then run `loaf setup signature-key` once, compare the printed
fingerprint, and from then on run only installations signed with their
release's key. Whoever builds and redistributes loaf with a key of their own
sets `[package] code_signature_key_url` to its location.
[Code signature checks](configuration.md#code-signature-checks) ·
[OpenSSL signature verification](https://docs.openssl.org/3.3/man1/openssl-pkeyutl/)

The signed-tag smoke test generates a temporary GPG key without a passphrase
in an isolated keyring. Package smoke builds use their own temporary build
signing key, including when `LOAF_SIGNING_KEY_FILE` is set for a release.

The GitHub release workflow also attests the complete standalone executable
and Debian package. Verify the downloaded file against the repository before
running the executable or installing the package. Replace `OWNER/REPO`
with the GitHub repository from which you obtained it.

```bash
gh attestation verify ./loaf --repo OWNER/REPO
```

GitHub releases include `loaf-provenance.jsonl` for offline verification.
Prepare the trusted roots on a connected host first. The integrity check uses
the public key inside the release, so the GitHub attestation or a pinned
release key supplies the independently verifiable origin of the complete
download.
[GitHub offline verification](https://docs.github.com/en/actions/how-tos/secure-your-work/use-artifact-attestations/verify-attestations-offline)

## Executable size

The executable holds a compressed runtime: CPython, pip, the setuptools
wheel, the launcher and its deployment data. The build leaves out what loaf
never runs or can create itself, which shrinks it from about 40 MB to about
18 MB:

| Left out | Uncompressed | Why loaf does not need it |
| --- | --- | --- |
| `lib/libpython3.13.so` | 31 MB | `bin/python3.13` links libpython statically. |
| Tcl/Tk, `tkinter`, IDLE, turtle | 10 MB | They need a desktop session. |
| `share/terminfo`, manual pages, `include/`, `python3-config` | 10 MB | They serve interactive terminals and C extension builds. |
| Python bytecode | 9 MB | The unpacked runtime writes the bytecode of the modules it imports into its cache on first use, so later starts take as long as with bytecode in the payload. |
| The symbol table of `bin/python3.13` | 2.7 MB | Only debuggers read it; extension modules and `ctypes` use the dynamic symbols, which stay. The build strips it when binutils' `strip` is available. |
| `ensurepip` | 2 MB | The runtime creates no virtualenvs with pip. |
| `_dbm` (`dbm.ndbm`) | 2.3 MB | It is the only part that contains Berkeley DB, whose Sleepycat license would oblige every redistribution to offer the source of Berkeley DB and of the software using it. loaf never uses it; `dbm` falls back to `dbm.sqlite3`. |

The build checks that the launcher, `unittest`, `sqlite3`, `ssl`, `venv`,
`urllib`, `dbm`, `ctypes` and pip still import, that `_dbm` is gone, and runs its usual setup,
guide and dry-run checks with the result. The payload uses gzip at level 9.
The first start after unpacking takes about half a second longer while
Python writes the bytecode.

These steps would shrink it further but break something or burden every
build, so the build does not take them:

| Step | Size | What it costs |
| --- | --- | --- |
| xz instead of gzip | about 12.4 MB | The launcher unpacks with `tar`, and minimal Debian systems such as the `debian:12-slim` and `debian:13-slim` images lack `xz`. Their `dpkg-deb` could unpack an xz payload, but other systems would need `xz`, and loaf recognizes its executables by their gzip payload. |
| Zopfli, a gzip-compatible encoder | about 17.1 MB | Every build, also the one that an export of a source checkout runs offline, would need Zopfli and about a minute more. |
| Leave out pip and setuptools | about 15.2 MB | The executable builds the launcher wheel offline for `installers` in a source checkout whose `data/.venv` is missing. |
| Leave out further standard library modules | below 1 MB each | pip, `loaf test` and the transfer code use most of them. |
| UPX-packed interpreter | not measured | Malware scanners commonly flag packed executables, a poor fit for sensitive offline hosts. |

The remaining bulk is `bin/python3.13` itself, about 11.5 MB compressed. A
smaller interpreter needs a custom CPython build instead of the pinned Python
Build Standalone release.

## Standalone license

The build starts `LICENSE.txt` with the project's BSD 3-Clause license.
The guide and bundled notice index list terms that need commercial review
first, followed by permissive terms. New or changed bundled notices
appear in the review group pending review of their exact text. Source
locations are included for the runtime.
Paths in the index are relative to the extracted runtime under
`${XDG_DATA_HOME:-$HOME/.local/share}/loaf/runtime/`. Run
`./loaf --license` to read the same document from the executable.

GitHub and Gitea release builds use `--full-licenses`, which reproduces
the bundled notice texts under the index entries. Keep `LICENSE.txt`
with the executable when redistributing it. The runtime carries no
Berkeley DB, so the executable has no source duty under Sleepycat; the MPL
and LGPL parts of pip and setuptools travel as source with their texts.

[Package license option](cli-help.md#package) ·
[Commercial redistribution](commercial-use.md#commercial-redistribution)

## Push a version tag

1. Set the release version in [`python-package/pyproject.toml`](../../python-package/pyproject.toml).
   Commit it, run `loaf test baseline extended`, and push the release commit through your usual
   branch workflow.
2. From the checkout, run the release helper with Python 3.11 or newer and
   the Git remote you want to release to. It reads the package version from
   `HEAD`, creates the matching annotated tag, and pushes that tag.

   ```bash
   python3 scripts/release.py -m "Summarize the changes in this release" origin
   ```

   To release on both hosts, list both configured remotes, for example
   `origin gitea`. Use `-F release-notes.md` for longer notes, or omit both
   notes options to write them in your Git editor.
3. Open **Actions → Release** and check the run. Open **Releases**, review the
   draft and its attachments, and publish it.

Add `--dry-run` to preview the tag, commit, and destinations. Omit the remotes
to create the tag locally. If a push fails, run the helper again with the
remaining remotes from the same commit. It reuses the existing annotated tag
and its original notes. You can also use the standard Git commands directly,
such as `git tag -a v0.18.0` and `git push origin refs/tags/v0.18.0`.

Both release jobs run the small disconnected handoff with the executable
they just built before attaching it to a draft. The destination image installs
the Debian package's Python, Git and OpenSSL dependencies before going offline.

Rerunning a release job refreshes its build attachments in an existing
draft. Use a new version and tag for changes after publication.

[Release handoff check](../specification/testing.md#check-a-release-candidate) ·
[GitHub workflow](../../.github/workflows/release.yml) ·
[Gitea workflow](../../.gitea/workflows/release.yaml)

## Gitea runner

Enable repository Actions and register a Linux amd64 runner with the
`ubuntu-latest` label. Its job environment needs Git, Bash, GNU tar,
Node.js for checkout, and Python 3.11 or newer. The runner needs access
to GitHub, Python package sources, the Gitea API, and the container and model
registries used by the handoff check. Its local Docker daemon must support
starting the disconnected Debian fixture with its own daemon.
Enable Releases and release attachments in Gitea. Allow the built-in job
token to write releases. If you use a reverse proxy, allow upload bodies
large enough for the executable.

[Gitea Actions setup](https://docs.gitea.com/usage/actions/quickstart/) ·
[Job token permissions](https://docs.gitea.com/usage/actions/token-permissions/) ·
[Release attachment settings](https://docs.gitea.com/administration/config-cheat-sheet/#repository---release-repositoryrelease)

## Build and check locally

`loaf package` builds release files from your working files into the ignored
`dist/` directory. The default builds both targets with a single standalone
build. From a fresh checkout, run
`PYTHONPATH=python-package/src python3 -m loaf package`.

The installer cache at `data/install-cache/` is local build input. The
release workflow publishes the named release artifacts and excludes cache
directories from the source archive.

```bash
loaf package
```

`binary` builds or updates `data/dist/loaf` and `data/dist/LICENSE.txt` on a Linux
amd64 machine. It fetches the pinned standalone Python runtime and its license
sources, checks their SHA-256 hashes and keeps them in `data/install-cache/python/`,
so later builds work offline. The `installers` export type carries them.
Source checkout exports run this build automatically.

`debian` builds `data/dist/loaf_<version>_all.deb` with
`scripts/build-release.sh --debian-only`: the standalone executable, a wheel
that carries it, and the package from that wheel with
[`scripts/build-deb.sh`](../../scripts/build-deb.sh). It needs `dpkg-deb` and a
Linux amd64 machine, so run it on Debian or Ubuntu.
The Debian build reads its templates and maintainer scripts from the source
tree. [Debian package sources](../../python-package/src/loaf/data/packaging/debian/)

Both targets use compatible build wheels, including setuptools, from
`data/install-cache/wheels/` when available. They fetch the build requirements
when the cache cannot satisfy them. The terminal shows each build step
and prints pip's output if a step fails.

### Local build versions

Each local package build adds a suffix such as `+build.1` to the version
in `pyproject.toml`. All artifacts from the same run share the number.
It appears in `loaf version`, the Debian package version and filename, and
the wheel metadata and filename. The counter lives in
`data/package-version-counter` in that checkout. A build that fails after
reserving a number can leave a gap. Tagged builds use the release version
from the tag.

```bash
loaf package --reset-version-counter
```

The next local build uses `1`. Reset when you are ready to reuse the numbers.
Installing a lower-numbered build over a higher-numbered one with the same
base version counts as a downgrade to package managers. A local build
also sorts after the tagged package with the same base version.

### Build with packaged defaults

`loaf package` takes `luntu.ini`, `cli.ini`, `models.ini` and `mcpo.json` from
the source checkout's working `config/` directory at build time, including
uncommitted changes. Release tag builds use the tag's files. The combined build
publishes the standalone executable, Debian package and Python wheel with those
defaults.

```bash
loaf package
```

The build embeds the selected seed and bootstrap INIs, model list and MCPO
definition as regular files. It uses the installation's own key path. The Debian package installs editable
copies of `models.ini` and `mcpo.json`; it installs no settings template,
because deployment settings live in Luntu's settings database, which starts
from the embedded `luntu.ini` seed. The seed keeps every setting, new ones
included, and commented alternatives of a key such as other image recipes mark
the packaged default. The packaged `cli.ini` carries the system paths of the
terminal key and, with `system_create_test_repository`, of the APT test
repository. Choose them with `[package]`.
[Debian build settings](configuration.md#debian-package-build-settings)
Debian creates its terminal-server key at install time if needed. The Python
wheel and standalone executable use the same packaged defaults in new projects.
For local Python use, install the wheel from `data/dist/` in a virtualenv.
[MCPO settings and protected values](mcpo.md#definition-fields)

To package another set of defaults, for example an uncommitted one, copy the
four files to a directory and pass it when building. An explicit directory
is used as it is.

```bash
mkdir -p default-config
cp config/luntu.ini config/cli.ini config/models.ini config/mcpo.json default-config/
loaf package --default-config-dir default-config
```

### Build release assets

For a full set of release assets, use Python 3.11 or newer, check out the
commit you intend to tag, and supply its matching version tag. This build
uses the committed files. Use a separate output directory to keep the
release checksums with those assets.

```bash
bash scripts/build-release.sh v0.18.0 data/dist/release --full-licenses
(cd data/dist/release && sha256sum -c SHA256SUMS)
```

The release build also creates the Debian package from the release wheel,
which carries the standalone executable, as `loaf package debian` does. The
Debian package stores the executable with the installed Python package for
exports and excludes the generated copy from the bundled verification sources.
The build runs `lintian` when available. The package's Lintian overrides explain
the expected tags. Set `LOAF_DEB_MAINTAINER` to the name and address for the
package's `Maintainer` field. The release workflows install the package in
the disconnected handoff destination.

```bash
bash scripts/build-deb.sh data/dist/release/local_ai_ferry-0.18.0-py3-none-any.whl data/dist/release
```

To use the optional wheel with an existing Python installation, verify the
downloaded wheel against `SHA256SUMS`, then run:

```bash
sha256sum --check --ignore-missing SHA256SUMS
python3 -m venv .venv
.venv/bin/python -m pip install --no-index ./local_ai_ferry-0.18.0-py3-none-any.whl
.venv/bin/loaf setup
```

For source-based development, download the release's source code archive, or
check out the tag:

```bash
git clone --branch v0.18.0 https://github.com/lfech/local-ai-ferry.git
```

[Debian package](installation.md#debian-package) · [Source setup](launcher.md) ·
[Installation guide](installation.md)
