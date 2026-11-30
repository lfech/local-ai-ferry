"""Apply Open WebUI API key and managed MCPO settings before startup."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3

ROOT = Path("/run/loaf-mcpo")
DATABASE = Path("/app/backend/data/webui.db")
CONFIG_KEY = "tool_server.connections"
MODEL_DEFAULTS_KEY = "models.default_metadata"
API_KEYS_KEY = "auth.enable_api_keys"
PREFIX = "loaf-mcpo-"
TOOL_PREFIX = "server:" + PREFIX


def connection_id(item):
    if isinstance(item, dict) and isinstance(info := item.get("info"), dict):
        return info.get("id", "")
    return ""


def managed(item):
    identity = connection_id(item)
    return isinstance(identity, str) and identity.startswith(PREFIX)


def merge(current, desired):
    if not isinstance(current, list):
        raise ValueError("Open WebUI tool server configuration must be a list")
    pending = {connection_id(item): item for item in desired}
    result = []
    for item in current:
        if not managed(item):
            result.append(item)
        elif replacement := pending.pop(connection_id(item), None):
            # Access grants and enabled state are managed in WebUI. A configured name overrides the saved label.
            result.append({**item, **replacement, "config": item.get("config", replacement["config"]),
                           "info": {**item["info"], **replacement["info"]}})
    for identity, item in pending.items():
        default_name = identity.removeprefix(PREFIX).replace("-", " ")
        result.append({**item, "info": {"name": default_name, **item["info"]}})
    return result


def update_setting(db, key, default, update):
    row = db.execute("SELECT value FROM config WHERE key = ?", (key,)).fetchone() if db is not None else None
    value = json.loads(row[0]) if row else default
    updated = update(value)
    if row and updated != value:
        db.execute("UPDATE config SET value = ? WHERE key = ?", (json.dumps(updated), key))
    return updated, row is None


def select_tools(metadata, tool_ids):
    current = metadata.get("toolIds")
    if not isinstance(current, list):
        if not tool_ids:
            return metadata
        current = []
    kept = [item for item in current
            if not (isinstance(item, str) and item.startswith((TOOL_PREFIX, "server:openapi:" + PREFIX)))]
    return {**metadata, "toolIds": kept + tool_ids}


def environment_json(environ, key, default):
    # Open WebUI treats absent or malformed environment JSON as unset.
    try:
        value = json.loads(environ.get(key, "null"))
    except json.JSONDecodeError:
        return default
    return value if isinstance(value, type(default)) else default


def apply_settings(environ, desired, db=None):
    initial_servers = environment_json(environ, "TOOL_SERVER_CONNECTIONS", [])
    servers, seed_servers = update_setting(db, CONFIG_KEY, initial_servers, lambda current: merge(current, desired))
    tool_ids = []
    if environ.get("LOAF_MCPO_TOOLS", "all") == "all":
        tool_ids = [f"server:{connection_id(item)}" for item in servers
                    if managed(item) and (item.get("config") or {}).get("enable")]
    initial_metadata = environment_json(environ, "DEFAULT_MODEL_METADATA", {})
    metadata, seed_metadata = update_setting(db, MODEL_DEFAULTS_KEY, initial_metadata,
                                             lambda current: select_tools(current or {}, tool_ids))
    if db is not None:
        if "ENABLE_API_KEYS" in environ:
            enabled = environ["ENABLE_API_KEYS"].lower() == "true"
            update_setting(db, API_KEYS_KEY, enabled, lambda _: enabled)
        # Any model with an explicit list overrides the global default in Open WebUI.
        fields = {column[1] for column in db.execute("PRAGMA table_info(model)")}
        if {"id", "meta"} <= fields:
            for identity, data in db.execute("SELECT id, meta FROM model WHERE meta IS NOT NULL").fetchall():
                current = json.loads(data)
                if isinstance(current, dict) and isinstance(current.get("toolIds"), list):
                    updated = select_tools(current, tool_ids)
                    if updated != current:
                        db.execute("UPDATE model SET meta = ? WHERE id = ?", (json.dumps(updated), identity))
    # New volumes get these values through Open WebUI's normal seeding.
    updated_environ = dict(environ)
    if seed_servers and servers != initial_servers:
        updated_environ["TOOL_SERVER_CONNECTIONS"] = json.dumps(servers)
    if seed_metadata and metadata != initial_metadata:
        updated_environ["DEFAULT_MODEL_METADATA"] = json.dumps(metadata)
    return updated_environ


def sync_database(desired, database=DATABASE, *, environ=None):
    """Apply existing settings in one transaction and return the startup environment."""
    environ = {} if environ is None else environ
    if database.is_file():
        with closing(sqlite3.connect(f"{database.as_uri()}?mode=rw", uri=True)) as db, db:
            fields = {column[1] for column in db.execute("PRAGMA table_info(config)")}
            if {"key", "value"} <= fields:
                db.execute("BEGIN IMMEDIATE")
                return apply_settings(environ, desired, db)
    return apply_settings(environ, desired)


def connections(generation, root=ROOT):
    definition = json.loads((root / "prepared" / generation / "definition.json").read_bytes())
    key = (root / "key").read_text(encoding="ascii").strip()
    return [{
        "url": f"http://mcpo:8000/{alias}", "type": "openapi", "path": "openapi.json", "spec_type": "url",
        "auth_type": "bearer", "key": key, "config": {"enable": True, "access_grants": []},
        "info": {"id": PREFIX + alias, **({"name": server["displayName"]} if "displayName" in server else {})},
    } for alias, server in definition["mcpServers"].items()]


def environment(environ, database=DATABASE):
    generation = environ.get("LOAF_MCPO_GENERATION")
    desired = connections(generation) if generation else []
    return sync_database(desired, database, environ=environ)


if __name__ == "__main__":
    sync_database([])
