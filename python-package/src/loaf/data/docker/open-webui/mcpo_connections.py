"""Apply Open WebUI API key, managed MCPO settings, terminal defaults and the current terminal key."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3
import time

ROOT = Path("/run/loaf-mcpo")
DATABASE = Path("/app/backend/data/webui.db")
CONFIG_KEY = "tool_server.connections"
MODEL_DEFAULTS_KEY = "models.default_metadata"
API_KEYS_KEY = "auth.enable_api_keys"
TERMINAL_CONNECTIONS_KEY = "terminal_server.connections"
BANNERS_KEY = "ui.banners"
BANNER_ID = "loaf-web-search-notice"
BANNER_CONTENT = "Your query will be sent to the configured web search provider."
PREFIX = "loaf-mcpo-"
TOOL_PREFIX = "server:" + PREFIX
# start-webui.py presets this connection id from the terminal bearer key.
TERMINAL_CONNECTION_ID = "loaf-terminal"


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
    if row:
        raw = row[0]
        value = json.loads(raw) if isinstance(raw, (str, bytes, bytearray)) else raw
    else:
        value = default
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


def select_terminal(metadata, enabled):
    """Make loaf's terminal the default machine and enable the terminal capability for every model."""
    if enabled:
        current = metadata.get("capabilities")
        capabilities = dict(current) if isinstance(current, dict) else {}
        capabilities["terminal"] = True
        return {**metadata, "capabilities": capabilities, "terminalId": TERMINAL_CONNECTION_ID}
    if metadata.get("terminalId") == TERMINAL_CONNECTION_ID:
        return {key: value for key, value in metadata.items() if key != "terminalId"}
    return metadata


def select_web_search(metadata, enabled):
    """Enable Open WebUI's web search capability for every model while the SearXNG backend is enabled.

    When disabled the stored capability is left as it is; without a running engine
    there is nothing to call, and an administrator may still turn it off per model.
    """
    if not enabled:
        return metadata
    current = metadata.get("capabilities")
    capabilities = dict(current) if isinstance(current, dict) else {}
    capabilities["web_search"] = True
    return {**metadata, "capabilities": capabilities}


def terminal_enabled(connections):
    return any(isinstance(item, dict) and item.get("id") == TERMINAL_CONNECTION_ID
               and item.get("enabled", True) is not False
               and item.get("server_type", "terminal") == "terminal" for item in connections)


def stored_connections(db):
    """Return the connection list Open WebUI saved, or None when it has none yet."""
    if db is None:
        return None
    try:
        row = db.execute("SELECT value FROM config WHERE key = ?", (TERMINAL_CONNECTIONS_KEY,)).fetchone()
    except sqlite3.OperationalError:
        return None
    if not row:
        return None
    try:
        value = json.loads(row[0])
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, list) else None


def sync_terminal_key(environ, db):
    """Keep the saved loaf terminal connection aligned with the current bearer key on every start."""
    if db is None:
        return
    preset = next((item for item in environment_json(environ, "TERMINAL_SERVER_CONNECTIONS", [])
                   if isinstance(item, dict) and item.get("id") == TERMINAL_CONNECTION_ID
                   and isinstance(item.get("key"), str)), None)
    if preset is None:
        return
    try:
        row = db.execute("SELECT value FROM config WHERE key = ?", (TERMINAL_CONNECTIONS_KEY,)).fetchone()
    except sqlite3.OperationalError:
        return
    if not row:
        return
    raw = row[0]
    try:
        stored = json.loads(raw) if isinstance(raw, (str, bytes, bytearray)) else raw
    except (TypeError, ValueError):
        return
    if not isinstance(stored, list):
        return
    changed = False
    for entry in stored:
        if isinstance(entry, dict) and entry.get("id") == TERMINAL_CONNECTION_ID and entry.get("key") != preset["key"]:
            entry["key"] = preset["key"]
            changed = True
    if changed:
        db.execute("UPDATE config SET value = ? WHERE key = ?", (json.dumps(stored), TERMINAL_CONNECTIONS_KEY))


def select_banner(current, banner):
    """Keep every administrator banner and replace only loaf's web search notice."""
    if not isinstance(current, list):
        current = []
    kept = [item for item in current if not (isinstance(item, dict) and item.get("id") == BANNER_ID)]
    if banner is not None:
        kept.append(banner)
    return kept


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
    terminal = terminal_enabled(environment_json(environ, "TERMINAL_SERVER_CONNECTIONS", []))
    stored = stored_connections(db)
    if stored is not None:
        # Open WebUI keeps its stored connections; an administrator can disable or remove loaf's entry.
        terminal = terminal_enabled(stored)
    initial_metadata = environment_json(environ, "DEFAULT_MODEL_METADATA", {})
    web_search = environ.get("ENABLE_WEB_SEARCH", environ.get("LOAF_WEB_SEARCH_ENABLE", "false")).lower() == "true"
    metadata, seed_metadata = update_setting(
        db, MODEL_DEFAULTS_KEY, initial_metadata,
        lambda current: select_web_search(select_terminal(select_tools(current or {}, tool_ids), terminal), web_search))
    if db is not None:
        if "ENABLE_API_KEYS" in environ:
            enabled = environ["ENABLE_API_KEYS"].lower() == "true"
            update_setting(db, API_KEYS_KEY, enabled, lambda _: enabled)
        # Open WebUI seeds these rows from the environment only when missing; keep stored values in step.
        try:
            search_count = int(environ.get("WEB_SEARCH_RESULT_COUNT", "5"))
        except ValueError:
            search_count = 5
        for key, value in {
            "web.search.enable": web_search,
            "web.search.engine": "searxng",
            "web.search.searxng_query_url": "http://searxng:8080/search",
            "web.search.searxng_language": environ.get("SEARXNG_LANGUAGE", "all"),
            "web.search.result_count": search_count,
        }.items():
            update_setting(db, key, value, lambda _: value)
        # Open WebUI seeds the terminal connection once; keep its key current on every start.
        sync_terminal_key(environ, db)
        # Without the per-request confirmation, keep the same disclosure as a WebUI banner.
        confirmation = environ.get("ENABLE_WEB_SEARCH_CONFIRMATION", "true").lower() == "true"
        banner = ({
            "id": BANNER_ID, "type": "warning", "title": "Web search",
            "content": BANNER_CONTENT, "dismissible": True, "timestamp": int(time.time()),
        } if web_search and not confirmation else None)
        update_setting(db, BANNERS_KEY, [], lambda current: select_banner(current or [], banner))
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
