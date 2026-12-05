"""Start Open WebUI with loaf's terminal connection preset from the bearer key secret, and with the login
service's certificate authority trusted when [login] is enabled.

Open WebUI stores TERMINAL_SERVER_CONNECTIONS only while its database holds no terminal connections,
so a connection saved in its admin settings takes precedence over this preset. The startup sync still
updates that saved connection's bearer key from this preset on every start.

loaf run and restart load this module and mcpo_connections to apply the same sync to a running WebUI.
"""

import json
import os
from pathlib import Path
import sys


KEY_FILE = Path("/run/secrets/terminal-server-key")
# Open WebUI's HTTP clients read SSL_CERT_FILE or REQUESTS_CA_BUNDLE; the bundle adds loaf's login authority to the
# public authorities, which online features still need.
CA_BUNDLE = Path("/tmp/loaf-ca-bundle.pem")
# No grants make a connection admin-only in Open WebUI; principal * with read permission means every account.
GRANTS = {"admins": [], "users": [{"principal_type": "user", "principal_id": "*", "permission": "read"}]}


def terminal_connections(key: str, access: str) -> str:
    return json.dumps([{
        "id": "loaf-terminal", "name": "Open Terminal", "enabled": True, "url": "http://terminal-server:8000",
        "path": "/openapi.json", "auth_type": "bearer", "key": key, "server_type": "terminal",
        "config": {"access_grants": GRANTS[access]},
    }])


def trust_login(environ: dict[str, str], bundle: Path = CA_BUNDLE) -> dict[str, str]:
    """Trust the login service's authority in addition to the public ones when Compose mounted it."""
    authority = environ.get("LOAF_LOGIN_CA_FILE")
    if not authority or not Path(authority).is_file():
        return environ
    import certifi

    bundle.write_bytes(Path(certifi.where()).read_bytes().rstrip(b"\n") + b"\n" + Path(authority).read_bytes())
    return {**environ, "SSL_CERT_FILE": str(bundle), "REQUESTS_CA_BUNDLE": str(bundle)}


def environment(environ: dict[str, str], key_file: Path = KEY_FILE) -> dict[str, str]:
    """Add the preset when Compose supplied the key and the caller set no connections of its own."""
    environ = trust_login(environ)
    if "TERMINAL_SERVER_CONNECTIONS" in environ or not key_file.is_file():
        return environ
    key = key_file.read_bytes().rstrip(b"\r\n").decode("ascii")
    access = environ.get("LOAF_TERMINAL_WEBUI_ACCESS", "admins")
    return {**environ, "TERMINAL_SERVER_CONNECTIONS": terminal_connections(key, access)}


if __name__ == "__main__":
    import mcpo_connections

    os.execvpe(sys.argv[1], sys.argv[1:], mcpo_connections.environment(environment(dict(os.environ))))
