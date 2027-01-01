#!/bin/sh
# Install the loaf Debian package in a clean Debian container and check the system deployment files.
# Docker itself is outside this check, so the package is installed without its Docker dependencies.
set -eu
export DEBIAN_FRONTEND=noninteractive

# Prepare the minimal runtime dependencies used by the installed package. test_debian.py runs this in an image that
# installed them with the same apt-get line, cached between runs; a plain Debian container installs them here.
for tool in python3 git rsync groff openssl; do
    command -v "$tool" >/dev/null || missing=yes
done
if [ -n "${missing:-}" ]; then
apt-get update -qq
apt-get install -y -qq --no-install-recommends python3 git rsync groff-base openssl >/dev/null
fi
# A locally installed Python package or launcher can take precedence on a host with both channels.
local_site=$(/usr/bin/python3 -I -c 'import sysconfig; print(sysconfig.get_path("purelib"))')
mkdir -p "$local_site/loaf" /usr/local/bin
printf 'raise RuntimeError("Imported the local loaf wheel")\n' > "$local_site/loaf/__init__.py"
printf '#!/bin/sh\nexit 97\n' > /usr/local/bin/loaf
chmod 755 /usr/local/bin/loaf

# Force-install the package without Docker dependencies, then remove the shadowing launcher.
dpkg --force-depends -i /deb/loaf.deb >/dev/null 2>&1 || dpkg --force-depends -i /deb/loaf.deb
rm /usr/local/bin/loaf

# Report the first failed assertion with its label.
fail() { echo "FAIL: $*" >&2; exit 1; }

# Run the remaining checks away from the package build tree.
cd "$(mktemp -d)"

# With only the Debian package present, commands must use the system deployment.
loaf version | grep -Eq '^Installation: +Debian package$' || fail "version does not report the Debian package"
rm "$local_site/loaf/__init__.py"
rmdir "$local_site/loaf"
loaf version | grep -Eq '^Default deployment: +system deployment \(/etc/loaf, /var/lib/loaf\)$' || fail "default deployment"

# The current directory must not override the system deployment for these modes.
for mode in status download stop; do
    loaf "$mode" --dry-run | grep -Fqx 'Plan for /var/lib/loaf (loaf)' || fail "$mode system deployment"
done

loaf run offline --cpu --dry-run | grep -Fqx 'Plan for /var/lib/loaf (loaf)' || fail "system serving plan"

# A local cli.ini must apply only when a project or config directory is selected.
mkdir config
printf '[launcher]\nnamespace = local-fixture\n' > config/cli.ini

# The same modes must still use the system deployment unless a directory is explicit.
for mode in status download stop; do
    loaf "$mode" --dry-run | grep -Fqx 'Plan for /var/lib/loaf (loaf)' || fail "$mode ignores the current directory's settings"
done
loaf --project-dir . status --dry-run | grep -Fqx "Plan for $PWD (loaf-local-fixture)" || fail "explicit project settings"
loaf --config-dir config download --dry-run | grep -Fqx "Plan for $PWD (loaf-local-fixture)" || fail "explicit download settings"
loaf version | grep -Eq '^Default deployment: +system deployment \(/etc/loaf, /var/lib/loaf\)$' || fail "version reports the system deployment"
loaf --system status --dry-run | grep -Fqx 'Plan for /var/lib/loaf (loaf)' || fail "explicit system deployment"
test_setup=$(loaf setup test-packages --dry-run)
printf '%s\n' "$test_setup" | grep -Fq 'Try to install python3-aiohttp python3-httpx python3-yarl with APT.' \
    || fail "Debian test dependency preview"
printf '%s\n' "$test_setup" | grep -Fq "install them into /var/lib/loaf/.test-venv-$(id -u)." \
    || fail "Debian test environment from a configured directory"
rm config/cli.ini
rmdir config

# The package provides the guides and the documented installation permissions.
loaf docs | grep -q '^  installation ' || fail "guide list"
loaf docs readme | grep -q '>Local AI Ferry ' || fail "README guide"

[ "$(stat -c %a:%U /etc/loaf)" = 750:root ] || fail "/etc/loaf permissions"
[ "$(stat -c %a:%U /var/lib/loaf)" = 3770:root ] || fail "/var/lib/loaf permissions"
[ "$(stat -c %a:%U /var/lib/loaf/tests)" = 2770:root ] || fail "shared test directory permissions"
[ "$(stat -c %a /var/lib/loaf/exports)" = 2770 ] || fail "shared export directory permissions"
# CFG-5: the secrets live in Luntu's volume, so the package creates no secret file.
[ ! -e /etc/loaf/secrets ] || fail "a secrets folder in the system configuration"

# CFG-6: the package ships no config.ini conffile; deployment settings live in Luntu's database.
[ ! -e /etc/loaf/config.ini ] || fail "the package installed /etc/loaf/config.ini"

# Packaged defaults must match the copies installed in the system deployment.
defaults=/usr/lib/python3/dist-packages/loaf/data/config
for name in luntu.ini cli.ini; do
    [ -f "$defaults/$name" ] || fail "the packaged $name is missing"
done
cmp "$defaults/models.ini" /etc/loaf/models.ini || fail "system model list differs from the packaged default"
if [ -f "$defaults/mcpo.json" ]; then
    cmp "$defaults/mcpo.json" /etc/loaf/mcpo.json || fail "system MCPO definition differs from the packaged default"
fi

# Exports of the system deployment carry the packaged standalone executable.
standalone=/usr/lib/python3/dist-packages/loaf/data/standalone/loaf
[ -x "$standalone" ] || fail "standalone executable"
loaf --system export config --dry-run | grep -Fxq "  Include the standalone executable $standalone" || fail "export preview"
if [ "$(uname -m)" = x86_64 ]; then
    XDG_DATA_HOME=/tmp/standalone "$standalone" version | grep -Eq '^Installation: +standalone executable ' \
        || fail "packaged standalone executable"
fi

# Slim images exclude /usr/share/man, so read the manual page from the package itself.
dpkg-deb --fsys-tarfile /deb/loaf.deb | tar -xOf - ./usr/share/man/man1/loaf.1.gz > /tmp/loaf.1.gz
gzip -dc /tmp/loaf.1.gz > /tmp/loaf.1
grep -q '^\.SH COMMANDS$' /tmp/loaf.1 || fail "manual page content"
groff -man -Tutf8 -ww -z /tmp/loaf.1 2>/tmp/manual-warnings
[ ! -s /tmp/manual-warnings ] || { cat /tmp/manual-warnings >&2; fail "manual page warnings"; }
[ -n "$(find /usr/lib/python3/dist-packages/loaf -name '*.pyc' -print -quit)" ] || fail "py3compile did not run"

completions=/usr/share/bash-completion/completions/loaf
head -1 "$completions" | grep -q 'removed with the Debian package' || fail "system Bash completion"
bash -c '. "$1"; compopt() { :; }; COMP_WORDS=(loaf dock); COMP_CWORD=1; _loaf; [ "${COMPREPLY[*]}" = docker ]' \
    bash "$completions" || fail "Bash completion words"
loaf completion install | grep -q 'Debian package provides Bash completion' || fail "completion install in system mode"
[ ! -e "$HOME/.local/share/bash-completion/completions/loaf" ] || fail "user completion written beside the package"
python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' || fail "Python version"

# Run the installed suite from a directory that also has checkout tests.
mkdir -p python-package/tests
touch python-package/tests/__init__.py
loaf test --badges || fail "installed test suite from a directory with checkout tests"

[ -s /var/lib/loaf/tests/test.log ] || fail "system test log"
grep -q 'Ran .* tests' /var/lib/loaf/tests/test.log || fail "system test log summary"
[ -s /var/lib/loaf/tests/runtime_measurements.json ] || fail "system test timings"
[ -s /var/lib/loaf/tests/docs/records/testing.md ] || fail "system test record"

# A damaged installed file stops commands until the operator enables the explicit override.
mv "$defaults/../debian-package" /tmp/loaf-debian-marker
if loaf --system version >/tmp/loaf-signature.stdout 2>/tmp/loaf-signature.stderr; then
    fail "missing installation marker bypassed signature verification"
fi
grep -q 'code integrity check failed' /tmp/loaf-signature.stderr || fail "missing code signature warning"
mv /tmp/loaf-debian-marker "$defaults/../debian-package"
printf '\n# signature verification fixture\n' >> "$defaults/../compose.cpu.yml"

# A project setting must not override the system signature policy.
mkdir config
printf '[package]\ncode_signature_fail_allow = true\n' > config/cli.ini

if loaf version >/tmp/loaf-signature.stdout 2>/tmp/loaf-signature.stderr; then
    fail "the current directory overrode the system signature policy"
fi

grep -q 'code integrity check failed' /tmp/loaf-signature.stderr || fail "missing code signature warning"
printf '[package]\ncode_signature_fail_allow = true\n' > /etc/loaf/cli.ini

# Only the system configuration may allow the explicit override.
loaf version >/tmp/loaf-signature.stdout 2>/tmp/loaf-signature.stderr || fail "signature override"
grep -q 'code integrity check failed' /tmp/loaf-signature.stderr || fail "signature override hid the warning"
rm /etc/loaf/cli.ini

# Purging must remove package files but keep operator exports.
touch /var/lib/loaf/exports/kept
mkdir -p /var/lib/loaf/state /var/lib/loaf/model-exports
dpkg --purge loaf >/dev/null

[ ! -e /usr/bin/loaf ] || fail "launcher remains after purge"
[ ! -e /usr/share/bash-completion/completions/loaf ] || fail "Bash completion remains after purge"
[ ! -e /usr/lib/python3/dist-packages/loaf ] || fail "package files or bytecode remain after purge"
[ ! -e /etc/loaf ] || fail "/etc/loaf remains after purge"
[ -e /var/lib/loaf/exports/kept ] || fail "purge removed an export"
[ ! -e /var/lib/loaf/state ] && [ ! -e /var/lib/loaf/model-exports ] || fail "purge left empty folders"

# PKG-5, CFG-6: upgrade from the previous package. /deb/loaf-previous.deb is a lower version whose packaged model list
# differs, so the administrator's edit of that conffile meets a changed default.
new_version=$(dpkg-deb --field /deb/loaf.deb Version)
dpkg --force-depends -i /deb/loaf-previous.deb >/dev/null
previous_version=$(dpkg-query -W -f '${Version}' loaf)
dpkg --compare-versions "$previous_version" lt "$new_version" || fail "the previous package is not older"

# Settings and data of a deployment in use: an edited conffile, an administrator's cli.ini, exports, backups and caches.
printf '\n# Model added by the administrator.\n' >> /etc/loaf/models.ini
printf '[launcher]\nnamespace = upgrade-fixture\n' > /etc/loaf/cli.ini
chmod 640 /etc/loaf/cli.ini
mkdir -p /var/lib/loaf/backups/loaf-upgrade-fixture /var/lib/loaf/dist/install-cache/pip
echo export > /var/lib/loaf/exports/upgrade-kept
echo backup > /var/lib/loaf/backups/loaf-upgrade-fixture/loaf.json
echo wheel > /var/lib/loaf/dist/install-cache/pip/kept.whl
chmod 2770 /var/lib/loaf/dist/install-cache/pip

# Names, modes, owners and contents of the deployment's settings and data.
snapshot() {
    find /etc/loaf /var/lib/loaf ! -name models.ini.dpkg-dist -printf '%p %m %u:%g\n' | sort
    find /etc/loaf /var/lib/loaf -type f ! -name models.ini.dpkg-dist -exec sha256sum {} + | sort
}
snapshot > /tmp/before-upgrade

# Keep the administrator's edited conffile, as apt does with --force-confold; dpkg keeps the new default beside it.
dpkg --force-depends --force-confold -i /deb/loaf.deb >/dev/null
check_kept() {
    [ "$(dpkg-query -W -f '${Status} ${Version}' loaf)" = "install ok installed $new_version" ] || fail "$1: package state"
    snapshot | diff /tmp/before-upgrade - >&2 || fail "$1: settings or data changed"
    cmp -s "$defaults/models.ini" /etc/loaf/models.ini.dpkg-dist || fail "$1: new packaged model list"
    [ "$(stat -c %a:%U /etc/loaf)" = 750:root ] || fail "$1: /etc/loaf permissions"
    [ "$(stat -c %a /etc/loaf/cli.ini)" = 640 ] || fail "$1: administrator's cli.ini permissions"
    [ "$(stat -c %a:%U /var/lib/loaf)" = 3770:root ] || fail "$1: /var/lib/loaf permissions"
    [ "$(stat -c %a /var/lib/loaf/exports)" = 2770 ] || fail "$1: export directory permissions"
    loaf version | head -1 | grep -Fqx "loaf $new_version" || fail "$1: reported version"
    loaf --system status --dry-run | grep -Fqx 'Plan for /var/lib/loaf (loaf-upgrade-fixture)' \
        || fail "$1: administrator's settings"
}
check_kept "upgrade"

# A killed maintainer script leaves the package half-configured; dpkg --configure -a completes it.
mkdir -p /tmp/interrupt
printf '#!/bin/sh\nkill -9 "$PPID"\n' > /tmp/interrupt/py3compile
chmod 755 /tmp/interrupt/py3compile
if PATH="/tmp/interrupt:$PATH" dpkg --force-depends -i /deb/loaf.deb >/tmp/interrupted.log 2>&1; then
    fail "the killed postinst went unnoticed"
fi
[ "$(dpkg-query -W -f '${Status}' loaf)" = "install ok half-configured" ] || fail "state after the killed postinst"
dpkg --force-depends --configure -a >/dev/null
check_kept "configure after a killed postinst"

# Removal without purge keeps settings and data; an unpacked, unconfigured reinstall is completed by dpkg.
dpkg --remove loaf >/dev/null
[ "$(dpkg-query -W -f '${Status}' loaf)" = "deinstall ok config-files" ] || fail "state after removal"
[ ! -e /usr/bin/loaf ] || fail "launcher remains after removal"
[ ! -e /usr/lib/python3/dist-packages/loaf ] || fail "package files remain after removal"
dpkg --force-depends --unpack /deb/loaf.deb >/dev/null
[ "$(dpkg-query -W -f '${Status}' loaf)" = "install ok unpacked" ] || fail "state after unpacking"
dpkg --force-depends --configure -a >/dev/null
check_kept "reinstall after removal"
rm /etc/loaf/cli.ini

# Docker problems end with a message, not a traceback. The Debian package installed without Docker here.
if loaf --system status >/tmp/docker.stdout 2>/tmp/docker.stderr; then
    fail "status succeeded without the Docker client"
fi
grep -Fq "Docker is not installed" /tmp/docker.stderr || fail "message without the Docker client"
! grep -q Traceback /tmp/docker.stderr || fail "traceback without the Docker client"
# The host's Docker client, when it runs here, meets a daemon that is not there.
if [ -x /opt/docker-cli/docker ] && /opt/docker-cli/docker --version >/dev/null 2>&1; then
    if PATH="/opt/docker-cli:$PATH" DOCKER_HOST=unix:///run/loaf-missing.sock \
            loaf --system run offline --cpu >/tmp/docker.stdout 2>/tmp/docker.stderr; then
        fail "run succeeded without a Docker daemon"
    fi
    grep -Fq 'Error: Docker is not running' /tmp/docker.stderr || fail "message without a Docker daemon"
    ! grep -q Traceback /tmp/docker.stderr || fail "traceback without a Docker daemon"
else
    echo "Skipped the unreachable Docker daemon message: no runnable Docker client at /opt/docker-cli/docker."
fi
echo "Debian package checks passed on $(. /etc/os-release && echo "$PRETTY_NAME") with Python $(python3 -c 'import platform; print(platform.python_version())')."
