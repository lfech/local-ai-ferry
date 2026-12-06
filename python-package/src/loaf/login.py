"""The login service: Rauthy sign-in for Open WebUI, OpenLIT and the research account API.

[login] enabled = true starts it with the serving profile. Each application signs in through OpenID Connect at the
issuer URL/auth/v1, where URL is [login] url, by default http://login.localhost:PORT. Browsers resolve any name
below localhost to this host without a hosts entry and reach the published port; the containers reach the same name
through a Compose network alias on the internal login network. That network's subnet lies outside the private
ranges, because OpenLIT refuses an issuer whose name resolves to a private address.

An https URL puts the login service behind a reverse proxy that holds the certificate for its name: the published
port then serves plain http for the proxy, and the containers reach Rauthy's https port under the same name. A
certificate authority that loaf creates, limited to that name, signs Rauthy's certificate; the applications trust it.

[login] secret_file keeps the service's secrets and certificates. Before each start loaf writes the files that
the containers read into a runtime directory under the deployment's data directory.
"""

from __future__ import annotations

import base64
from contextlib import suppress
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import subprocess
from tempfile import TemporaryDirectory, mkstemp
from urllib.parse import urlsplit

from . import assets, config, insight

SERVICE = "login"
PROFILE = "login"
INFERENCE_SERVICES = {"offline": "inference-offline", "online": "inference-online"}
IMAGE = "loaf/login"
VOLUME = "login"
# Ferry's application grants are user, researcher and admin; IdP administration uses Rauthy's rauthy_admin role.
# Rauthy 0.38 seeds user, admin and rauthy_admin in an empty database and then inserts the bootstrap roles without
# comparing names, so the bootstrap adds only researcher: a seeded role would get a second role of the same name.
BOOTSTRAP_ROLES = ("researcher",)
# Training consent is a Rauthy group that Rauthy's administrators assign. Only an account whose one consent group is
# consent-given releases its chats as training data; awaiting, denied, none or several groups all mean no consent.
CONSENT_GIVEN = "consent-given"
BOOTSTRAP_GROUPS = ("consent-awaiting", CONSENT_GIVEN, "consent-denied")
SECRET_FILE_LIMIT = 64 * 1024
SECRET_NAMES = ("HQL_SECRET_RAFT", "HQL_SECRET_API", "ENC_KEY", "ADMIN_PASSWORD", "OPEN_WEBUI_SECRET",
                "OPENLIT_SECRET", "TLS_HOST", "CA_KEY", "CA_CERT", "TLS_KEY", "TLS_CERT")
# Each application's client secret variable in [login] secret_file and the variable its container reads.
CLIENT_SECRETS = {"open-webui": ("OPEN_WEBUI_SECRET", "OAUTH_CLIENT_SECRET"),
                  "openlit": ("OPENLIT_SECRET", "OKTA_CLIENT_SECRET")}
CA_DAYS = 3650
CERTIFICATE_DAYS = 397
VALUE = re.compile(r"[A-Za-z0-9._-]{1,40000}")


# Signal that login secrets or certificates are missing or invalid.
class LoginError(ValueError):
    """The login service's secrets or certificates cannot be used."""


# Tag the login image with the deployment namespace.
def image_name(namespace: str) -> str:
    return f"{IMAGE}:{config.namespace_name(namespace) or 'latest'}"


# Rauthy's plain http port inside its container when an https URL puts it behind a reverse proxy.
PROXY_PORT = 8080


# Use the configured URL, or the default localhost name on the configured port.
def url(settings: config.Settings) -> str:
    """The address that browsers use for the login service."""
    return settings.login_url or f"http://login.localhost:{settings.login_port}"


# Extract only the host name used in certificate and client settings.
def host(settings: config.Settings) -> str:
    return urlsplit(url(settings)).hostname


# Build the administrator address on the certificate's host.
def admin_email(settings: config.Settings) -> str:
    """loaf's administrator of Rauthy and OpenLIT: admin@[login] tls_host, by default
    admin@<namespace>.localhost."""
    return f"admin@{settings.login_tls_host}"


# An https public URL means a reverse proxy terminates TLS in front of Rauthy.
def behind_proxy(settings: config.Settings) -> bool:
    return url(settings).startswith("https://")


# The OpenID Connect issuer is the login URL plus Rauthy's auth path.
def issuer(settings: config.Settings) -> str:
    return f"{url(settings)}/auth/v1"


# Derive Rauthy's internal listeners and the browser cookie mode from the public URL.
def listener(settings: config.Settings) -> dict[str, str]:
    """Rauthy's listeners: the URL's own port inside the container, where the applications reach it under the
    URL's name, and the port that loaf publishes on [login] bind_address:port."""
    parts = urlsplit(url(settings))
    default = 443 if parts.scheme == "https" else 80
    port = parts.port or default

    # Rauthy's RP_ORIGIN always names the port, even the scheme's default; it compares it to the browser origin.
    origin = f"{parts.scheme}://{parts.hostname}:{port}"

    # https keeps secure cookies; plain http must relax them for non-localhost browsers.
    if parts.scheme == "https":
        return {"LOAF_LOGIN_SCHEME": "http_https", "LOAF_LOGIN_HTTP_PORT": str(PROXY_PORT),
                "LOAF_LOGIN_HTTPS_PORT": str(port), "LOAF_LOGIN_PUB_URL": parts.netloc,
                "LOAF_LOGIN_ORIGIN": origin, "LOAF_LOGIN_COOKIE_MODE": "host"}
    # Plain http cannot set Rauthy's default __Host- cookies outside a browser's localhost exception.
    return {"LOAF_LOGIN_SCHEME": "http", "LOAF_LOGIN_HTTP_PORT": str(port), "LOAF_LOGIN_HTTPS_PORT": "8443",
            "LOAF_LOGIN_PUB_URL": parts.netloc, "LOAF_LOGIN_ORIGIN": origin,
            "LOAF_LOGIN_COOKIE_MODE": "danger-insecure"}


# Prefer the login-specific WebUI URL, falling back to the launcher's WebUI URL.
def webui_url(settings: config.Settings) -> str:
    return settings.login_webui_url or settings.webui_url()


# Describe the public and backend sites that an external reverse proxy must route.
def proxy_sites(settings: config.Settings) -> list[tuple[str | None, str, int]]:
    """The reverse proxy's sites as (public name, published plain http backend, listening port): Open WebUI, named
    by an https [login] webui_url or else left for a placeholder, and the login service with an https [login] url."""
    webui = urlsplit(settings.login_webui_url or "")
    webui_https = webui.scheme == "https"

    sites = [(webui.hostname if webui_https else None, settings.webui_url(numeric_loopback=True),
              (webui.port or 443) if webui_https else 443)]
    if settings.login_enabled and behind_proxy(settings):
        sites.append((host(settings), config.local_url(settings.login_bind_address, settings.login_port,
                                                       numeric_loopback=True), urlsplit(url(settings)).port or 443))

    return sites


# Resolve the login secret file relative to the project.
def secret_file(settings: config.Settings, project: Path) -> Path:
    return config.terminal_secret_path(project, settings.login_secret_file)


# Locate the per-namespace runtime directory that containers read.
def runtime_dir(project: Path, namespace: str) -> Path:
    """The files that the containers read, written from [login] secret_file before each start."""
    return assets.data_path(project, Path("dist/login")) / namespace


# Only include the login Compose overlay when the service is enabled.
def compose_files(settings: config.Settings) -> tuple[Path, ...]:
    return (assets.DATA_DIR / "compose.login.yml",) if settings.login_enabled else ()


# Provide the administrator address, and the login runtime settings when the login service is enabled.
def compose_variables(settings: config.Settings, project: Path, namespace: str) -> dict[str, str]:
    """Without the login service, OpenLIT keeps its own administrator account under the same address."""
    if not settings.login_enabled:
        return {"LOAF_ADMIN_EMAIL": admin_email(settings)}

    directory = runtime_dir(project, namespace)
    return {
        "LOAF_LOGIN_DIR": str(directory),
        "LOAF_LOGIN_RAUTHY_ENV": str(directory / "rauthy.env"),
        "LOAF_LOGIN_ISSUER": issuer(settings),
        "LOAF_LOGIN_HOST": host(settings),
        **listener(settings),
        "LOAF_LOGIN_WEBUI_URL": webui_url(settings),
        "LOAF_ADMIN_EMAIL": admin_email(settings),
    }


# Define the bootstrap OIDC clients that each application uses, with PKCE except for OpenLIT.
def clients(settings: config.Settings, values: dict[str, str]) -> list[dict]:
    """Rauthy's bootstrap clients: confidential, authorization code, RS256 ID tokens, and S256 PKCE except for
    OpenLIT, whose OpenID provider sends no code challenge; its client secret alone protects the code exchange."""

    # Build one client record with shared flow, token and scope policy.
    def client(identity: str, name: str, redirect: str, logout: list[str], *, pkce: bool = True) -> dict:
        return {
            "id": identity, "name": name, "secret": {"Plain": values[CLIENT_SECRETS[identity][0]]},
            "redirect_uris": [redirect], "post_logout_redirect_uris": logout, "enabled": True,
            "flows_enabled": ["authorization_code", "refresh_token"], "access_token_alg": "RS256",
            "id_token_alg": "RS256", "auth_code_lifetime": 60, "access_token_lifetime": 1800,
            "scopes": ["openid", "profile", "email", "groups"], "default_scopes": ["openid", "profile", "email"],
            "challenges": ["S256"] if pkce else None, "force_mfa": False,
        }

    webui = webui_url(settings)
    openlit = insight.dashboard_url(settings, "openlit")

    return [client("open-webui", "Open WebUI", f"{webui}/oauth/oidc/callback", [f"{webui}/auth"]),
            client("openlit", "OpenLIT", f"{openlit}/api/auth/callback/okta", [openlit], pkce=False), {
                "id": "loaf-research", "name": "Ferry research API",
                "enabled": settings.research_controller_account_port is not None,
                "redirect_uris": ["http://127.0.0.1"],
                "flows_enabled": ["urn:ietf:params:oauth:grant-type:device_code"], "challenges": ["S256"],
                "access_token_alg": "RS256", "id_token_alg": "RS256", "auth_code_lifetime": 60,
                "access_token_lifetime": 1800, "scopes": ["openid"], "default_scopes": ["openid"], "force_mfa": False,
            }]


# --- [login] secret_file ---

# Generate an initial password that includes every common character class.
def new_password() -> str:
    """A random initial password that has every character class a password policy may ask for."""
    return f"{secrets.token_urlsafe(24)}-Lf7"


# Encode a PEM payload without padding or URL-unsafe characters for the secret file.
def encode(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode("ascii")).decode("ascii").rstrip("=")


# Restore the padding that encode stripped and decode the original ASCII text.
def decode(value: str) -> str:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4)).decode("ascii")


# Validate the login secret file's variables and fixed-length client secrets.
def parse_secrets(data: bytes, label: str | Path) -> dict[str, str]:
    if len(data) > SECRET_FILE_LIMIT or not data.isascii():
        raise config.ConfigError(f"{label}: expected an ASCII login secret file of at most 64 KiB.")

    values = {}
    for number, line in enumerate(data.decode("ascii").splitlines(), 1):
        key, separator, value = line.partition("=")
        if not separator or key not in SECRET_NAMES or key in values or not VALUE.fullmatch(value):
            raise config.ConfigError(f"{label}, line {number}: expected one supported VARIABLE=value entry.")
        values[key] = value

    if missing := set(SECRET_NAMES) - values.keys():
        raise config.ConfigError(f"{label}: missing {', '.join(sorted(missing))}.")
    if any(len(values[name]) != 64 for name, _ in CLIENT_SECRETS.values()):
        raise config.ConfigError(f"{label}: each client secret must have exactly 64 characters.")

    return values


# Read a regular, non-symlink secret file with a one-byte oversize check.
def read_secrets(path: Path) -> dict[str, str]:
    if not path.is_file() or path.is_symlink():
        raise FileNotFoundError(f"The login secret file is missing or is not a regular file: {path}. Create it with "
                                "'loaf setup login-key'.")

    with path.open("rb") as source:
        return parse_secrets(source.read(SECRET_FILE_LIMIT + 1), path)


# Serialize secrets in the fixed canonical order expected by the file reader.
def format_secrets(values: dict[str, str]) -> str:
    return "".join(f"{key}={values[key]}\n" for key in SECRET_NAMES)


# Run openssl quietly and translate its first failing command into a login error.
def openssl(*arguments: str, cwd: Path) -> None:
    if not shutil.which("openssl"):
        raise LoginError("loaf setup login-key needs the openssl command. Install the openssl package.")

    result = subprocess.run(["openssl", *arguments], cwd=cwd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                            text=True)
    if result.returncode:
        raise LoginError(f"openssl {arguments[0]} failed: {result.stderr.strip()}")


# Issue a constrained certificate for one host, creating a new authority only when none is supplied.
def certificates(host: str, ca: tuple[str, str] | None = None) -> dict[str, str]:
    """Issue the service's certificate for host, with a new authority unless ca gives its key and certificate.

    The authority may sign only host: a browser that trusts it trusts no other name.
    """

    with TemporaryDirectory(prefix="loaf-login-") as temporary:
        directory = Path(temporary)

        # A new authority is name-constrained to host, so trusting it cannot trust other names.
        if ca is None:
            openssl("req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes",
                    "-keyout", "ca.key", "-out", "ca.crt", "-days", str(CA_DAYS), "-subj",
                    f"/CN=Local AI Ferry login CA for {host}",
                    "-addext", "basicConstraints=critical,CA:TRUE,pathlen:0",
                    "-addext", "keyUsage=critical,keyCertSign,cRLSign",
                    "-addext", f"nameConstraints=critical,permitted;DNS:{host}", cwd=directory)
        else:
            (directory / "ca.key").write_text(ca[0], encoding="ascii")
            (directory / "ca.crt").write_text(ca[1], encoding="ascii")

        # The leaf certificate is server-only and names exactly the public host.
        (directory / "tls.ext").write_text(
            f"subjectAltName=DNS:{host}\nbasicConstraints=critical,CA:FALSE\n"
            "keyUsage=critical,digitalSignature\nextendedKeyUsage=serverAuth\n", encoding="ascii")
        openssl("req", "-new", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes",
                "-keyout", "tls.key", "-out", "tls.csr", "-subj", f"/CN={host}", cwd=directory)
        openssl("x509", "-req", "-in", "tls.csr", "-CA", "ca.crt", "-CAkey", "ca.key",
                "-set_serial", f"0x{secrets.token_hex(16)}", "-days", str(CERTIFICATE_DAYS),
                "-extfile", "tls.ext", "-out", "tls.crt", cwd=directory)

        # Encode the generated material into the same single-line format as the secret file.
        read = lambda name: (directory / name).read_text(encoding="ascii")  # noqa: E731

        return {"TLS_HOST": host, "CA_KEY": encode(read("ca.key")), "CA_CERT": encode(read("ca.crt")),
                "TLS_KEY": encode(read("tls.key")), "TLS_CERT": encode(read("tls.crt"))}


# Generate all initial login secrets and a certificate for the host.
def new_secrets(host: str) -> dict[str, str]:
    values = {"HQL_SECRET_RAFT": secrets.token_hex(32), "HQL_SECRET_API": secrets.token_hex(32),
              "ENC_KEY": secrets.token_hex(32), "ADMIN_PASSWORD": new_password(),
              **{name: secrets.token_hex(32) for name, _ in CLIENT_SECRETS.values()}}

    return {**values, **certificates(host)}


# Publish a private file atomically, optionally granting group read access.
def write_private(path: Path, text: str, *, group: str | None = None, replace: bool = False) -> bool:
    """Publish an owner-only file, or one that the system deployment's group reads; False if it appeared meanwhile."""
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, pending = mkstemp(dir=path.parent, prefix=".loaf-login-")

    try:
        with os.fdopen(descriptor, "w", encoding="ascii") as output:
            output.write(text)
        if group is not None:
            with suppress(LookupError):
                shutil.chown(pending, group=group)
                os.chmod(pending, 0o640)

        if replace:
            os.replace(pending, path)
            return True

        # A hard link publishes atomically only when the target does not already exist.
        try:
            os.link(pending, path)
        except FileExistsError:
            return False

        return True
    finally:
        Path(pending).unlink(missing_ok=True)


# Create the secret file once, then renew only the certificate when the host changes or renewal is requested.
def ensure_secrets(path: Path, host: str, *, group: str | None = None, renew: bool = False) -> str | None:
    """Create [login] secret_file once; afterwards issue a new certificate when host changed or renew asks.

    Only the applications use the certificate, behind a reverse proxy; browsers trust the proxy's certificate.
    Rauthy's database depends on the other secrets, so loaf never replaces them. Return "kept" when nothing changed.
    """

    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise LoginError(f"{path} must be a file.")

    if not path.exists():
        if write_private(path, format_secrets(new_secrets(host)), group=group):
            print(f"Created {path} with a certificate for {host}.")
            return None

    values = read_secrets(path)
    if values["TLS_HOST"] == host and not renew:
        print(f"Kept {path}. Add --force to issue a new certificate.")
        return "kept"

    # Reuse the existing authority across a renewal so clients that trust it keep working.
    authority = None if values["TLS_HOST"] != host else (decode(values["CA_KEY"]), decode(values["CA_CERT"]))
    values.update(certificates(host, authority))
    write_private(path, format_secrets(values), group=group, replace=True)

    if authority is None:
        print(f"Issued a new certificate authority and certificate for {host} in {path}.")
    else:
        print(f"Issued a new certificate for {host} in {path}.")

    return None


# Read the certificate's "notAfter" date, returning None when openssl is unavailable.
def certificate_end(values: dict[str, str]) -> str | None:
    """The service certificate's expiry date as openssl prints it, or None without openssl."""
    if not shutil.which("openssl"):
        return None

    result = subprocess.run(["openssl", "x509", "-noout", "-enddate"], input=decode(values["TLS_CERT"]),
                            capture_output=True, text=True)

    return result.stdout.strip().removeprefix("notAfter=") or None


# --- Runtime files ---

# Materialize the runtime files consumed by Rauthy and its applications from the secret file.
def write_runtime(settings: config.Settings, project: Path, namespace: str) -> Path:
    """Write what the login service and its applications read, from [login] secret_file and the settings.

    The directory is owner-only, or shared with the group of a system deployment, so that host users cannot
    read it. The certificate key and Rauthy's bootstrap files inside stay readable for Rauthy's own user.
    """

    values = read_secrets(secret_file(settings, project))
    if behind_proxy(settings) and values["TLS_HOST"] != settings.login_tls_host:
        raise LoginError(f"The login certificate names {values['TLS_HOST']}, but [login] tls_host is "
                         f"{settings.login_tls_host}. Run 'loaf setup login-key' to issue one for it.")

    directory = runtime_dir(project, namespace)
    if directory.is_symlink() or (directory.exists() and not directory.is_dir()):
        raise LoginError(f"{directory} must be a directory.")

    # A setgid parent marks a system deployment whose service group must read these files.
    shared = bool(directory.parent.exists() and directory.parent.stat().st_mode & stat.S_ISGID)
    directory.mkdir(parents=True, exist_ok=True)
    directory.chmod(0o2770 if shared else 0o700)
    private, public = (0o640 if shared else 0o600), 0o644
    enc_key = base64.b64encode(bytes.fromhex(values["ENC_KEY"])).decode("ascii")

    # Pair each runtime payload with the mode it must have on disk.
    files = {
        "rauthy.env": (f"HQL_SECRET_RAFT={values['HQL_SECRET_RAFT']}\nHQL_SECRET_API={values['HQL_SECRET_API']}\n"
                       f"ENC_KEYS=loaf/{enc_key}\nBOOTSTRAP_ADMIN_PASSWORD_PLAIN={values['ADMIN_PASSWORD']}\n",
                       private),
        **{f"{identity}.env": (f"{variable}={values[name]}\n", private)
           for identity, (name, variable) in CLIENT_SECRETS.items()},
        "ca.crt": (decode(values["CA_CERT"]), public),
        "inference.key": (hmac.new(values["OPEN_WEBUI_SECRET"].encode("ascii"), b"loaf inference identity v1",
                                   "sha256").hexdigest(), private),
        "service/tls.crt": (decode(values["TLS_CERT"]) + decode(values["CA_CERT"]), public),
        "service/tls.key": (decode(values["TLS_KEY"]), public),
        "service/bootstrap/clients.json": (json.dumps(clients(settings, values), indent=2) + "\n", public),
        "service/bootstrap/roles.json": (json.dumps([{"name": role} for role in BOOTSTRAP_ROLES]) + "\n", public),
        "service/bootstrap/groups.json": (json.dumps([{"name": group} for group in BOOTSTRAP_GROUPS]) + "\n", public),
    }

    # Rewrite only changed files and replace each atomically.
    for relative, (text, mode) in files.items():
        target = directory / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.parent != directory:
            target.parent.chmod(0o755)

        if target.is_symlink() or (target.exists() and not target.is_file()):
            raise LoginError(f"{target} must be a regular file.")
        if target.is_file() and target.read_text(encoding="ascii") == text and stat.S_IMODE(target.stat().st_mode) == mode:
            continue

        descriptor, pending = mkstemp(dir=target.parent, prefix=".loaf-login-")
        try:
            with os.fdopen(descriptor, "w", encoding="ascii") as output:
                output.write(text)
            os.chmod(pending, mode)
            os.replace(pending, target)
        finally:
            Path(pending).unlink(missing_ok=True)

    return directory


# Describe the account page and administrator for the ready-services list.
def ready_entries(settings: config.Settings) -> list[tuple[str, str]]:
    """The login service's account page, and below it, indented, its administrator, for the ready services."""
    return [("Login", f"{url(settings)}/auth/v1/account"), ("  Account", "  " + admin_email(settings))]
