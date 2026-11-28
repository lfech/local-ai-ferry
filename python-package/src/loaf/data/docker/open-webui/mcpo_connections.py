"""Synchronize only loaf-managed MCPO connections in the bundled WebUI database."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3

ROOT = Path("/run/loaf-mcpo")
DATABASE = Path("/app/backend/data/webui.db")
CONFIG_KEY = "tool_server.connections"
PREFIX = "loaf-mcpo-"


def connection_id(item):
    if isinstance(item, dict) and isinstance(info := item.get("info"), dict):
        return info.get("id", "")
    return ""


def managed(item):
    identity = connection_id(item)
    return isinstance(identity, str) and identity.startswith(PREFIX)


def merge(current, desired):
    pending = {connection_id(item): item for item in desired}
    result = []
    for item in current:
        if not managed(item):
            result.append(item)
        elif replacement := pending.pop(connection_id(item), None):
            # An administrator's access grants, enabled state and display name survive a refresh.
            result.append({**item, **replacement, "config": item.get("config", replacement["config"]),
                           "info": {**replacement["info"], **item["info"]}})
    return result + list(pending.values())


def sync_database(desired, database=DATABASE):
    """Return False when WebUI still needs to seed the connection list."""
    if not database.is_file():
        return False
    with closing(sqlite3.connect(f"{database.as_uri()}?mode=rw", uri=True)) as db, db:
        fields = {column[1] for column in db.execute("PRAGMA table_info(config)")}
        if not {"key", "value"} <= fields:
            return False
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT value FROM config WHERE key = ?", (CONFIG_KEY,)).fetchone()
        if row is None:
            return False
        current = json.loads(row[0])
        if not isinstance(current, list):
            raise ValueError("Open WebUI tool server configuration must be a list")
        updated = merge(current, desired)
        if updated != current:
            db.execute("UPDATE config SET value = ? WHERE key = ?", (json.dumps(updated), CONFIG_KEY))
        return True


def connections(generation, root=ROOT):
    definition = json.loads((root / "prepared" / generation / "definition.json").read_bytes())
    key = (root / "key").read_text(encoding="ascii").strip()
    return [{
        "url": f"http://mcpo:8000/{alias}", "type": "openapi", "path": "openapi.json", "spec_type": "url",
        "auth_type": "bearer", "key": key, "config": {"enable": True, "access_grants": []},
        "info": {"id": PREFIX + alias, "name": alias.replace("-", " ")},
    } for alias in definition["mcpServers"]]


def environment(environ):
    generation = environ.get("LOAF_MCPO_GENERATION")
    desired = connections(generation) if generation else []
    # Deliberately keep unrelated connections supplied through the upstream environment.
    if not sync_database(desired) and desired:
        current = json.loads(environ.get("TOOL_SERVER_CONNECTIONS", "[]"))
        return {**environ, "TOOL_SERVER_CONNECTIONS": json.dumps(merge(current, desired))}
    return environ


if __name__ == "__main__":
    sync_database([])
