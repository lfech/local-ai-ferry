"""Apply loaf's settings, managed MCPO connections, terminal defaults, the current terminal key and the chat trace
filter to Open WebUI.

Restore runs this file as a script in the restored WebUI image: python3 -c SCRIPT [terminal] [mcpo] removes only
loaf's connections for the services that the backup left out.

Open WebUI stores most settings in its database and reads them on each request, so writing the rows takes effect
in a running WebUI. It seeds a missing row from the environment; this sync also replaces stored rows with loaf's
settings unless LOAF_WEBUI_DISABLE_STARTUP_CONFIG_SYNC is true. Connections, their keys and the chat trace filter
are always kept current.
"""

from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import time

# Container-local paths: the prepared MCPO tree and Open WebUI's SQLite database.
ROOT = Path("/run/loaf-mcpo")
DATABASE = Path("/app/backend/data/webui.db")
CONFIG_KEY = "tool_server.connections"
MODEL_DEFAULTS_KEY = "models.default_metadata"
API_KEYS_KEY = "auth.enable_api_keys"
OLLAMA_BASE_URLS_KEY = "ollama.base_urls"
OLLAMA_API_CONFIGS_KEY = "ollama.api_configs"
FERRY_ROUTER_URLS = {"http://inference-offline:8090", "http://inference-online:8090"}
OPENAI_ENABLE_KEY = "openai.enable"
OPENAI_BASE_URLS_KEY = "openai.api_base_urls"
OPENAI_API_KEYS_KEY = "openai.api_keys"
OPENAI_API_CONFIGS_KEY = "openai.api_configs"
# The [vllm] addresses that loaf may have saved: direct without the login service, the router with it.
VLLM_URLS = {"http://vllm:8000/v1", "http://inference-vllm:8090/v1"}
TERMINAL_CONNECTIONS_KEY = "terminal_server.connections"
BANNERS_KEY = "ui.banners"
# With the login service, Open WebUI offers no password form or sign-up; without it the form must come back.
LOGIN_FORM_KEY = "ui.enable_login_form"
SIGNUP_KEY = "ui.enable_signup"
LOGIN_MARKER = ".loaf-login"
BANNER_ID = "loaf-web-search-notice"
BANNER_CONTENT = "Your query will be sent to the configured web search provider."
PREFIX = "loaf-mcpo-"
TOOL_PREFIX = "server:" + PREFIX
# start-webui.py presets this connection id from the terminal bearer key.
TERMINAL_CONNECTION_ID = "loaf-terminal"
# The chat trace filter that loaf installs while LOAF_CHAT_TRACES is true, as the image ships it.
CHAT_TRACES_ID = "loaf_chat_traces"
CHAT_TRACES_SOURCE = Path("/usr/local/lib/loaf/otel_chat_traces.py")
# Open WebUI's stored setting for each feature variable that loaf sets in Compose, with the value type.
FEATURE_SETTINGS = {
    "subagents.enable": ("ENABLE_SUBAGENTS", "bool"),
    "subagents.background_enabled": ("SUBAGENTS_BACKGROUND_ENABLED", "bool"),
    "subagents.max_concurrent": ("SUBAGENTS_MAX_CONCURRENT", "int"),
    "subagents.max_async": ("SUBAGENTS_MAX_ASYNC", "int"),
    "code_execution.enable": ("ENABLE_CODE_EXECUTION", "bool"),
    "code_execution.engine": ("CODE_EXECUTION_ENGINE", "str"),
    "code_interpreter.enable": ("ENABLE_CODE_INTERPRETER", "bool"),
    "code_interpreter.engine": ("CODE_INTERPRETER_ENGINE", "str"),
    "image_generation.enable": ("ENABLE_IMAGE_GENERATION", "bool"),
    "image_generation.prompt.enable": ("ENABLE_IMAGE_PROMPT_GENERATION", "bool"),
    "video_generation.enable": ("ENABLE_VIDEO_GENERATION", "bool"),
    "web.search.confirmation.enable": ("ENABLE_WEB_SEARCH_CONFIRMATION", "bool"),
}


# Convert only the feature variables Compose sets, using Open WebUI's parsing.
def feature_values(environ):
    """Convert the feature variables that Compose set, as Open WebUI parses them; an empty limit is unlimited."""
    values = {}

    for key, (name, kind) in FEATURE_SETTINGS.items():
        if name not in environ:
            continue
        raw = environ[name]
        if kind == "bool":
            values[key] = raw.lower() == "true"
        elif kind == "int":
            try:
                values[key] = int(raw) if raw else None
            except ValueError:
                continue
        else:
            values[key] = raw

    return values


# Startup sync can be disabled, but connection and key upkeep always continue.
def config_sync_enabled(environ):
    return environ.get("LOAF_WEBUI_DISABLE_STARTUP_CONFIG_SYNC", "false").lower() != "true"


# Read the connection id that Open WebUI stores under info.
def connection_id(item):
    if isinstance(item, dict) and isinstance(info := item.get("info"), dict):
        return info.get("id", "")
    return ""


# Loaf manages only connections whose id starts with its prefix.
def managed(item):
    identity = connection_id(item)
    return isinstance(identity, str) and identity.startswith(PREFIX)


# Merge loaf's connections into the stored list, preserving administrator-owned fields.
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

    # Connections that loaf wants but the stored list lacks get a default label.
    for identity, item in pending.items():
        default_name = identity.removeprefix(PREFIX).replace("-", " ")
        result.append({**item, "info": {"name": default_name, **item["info"]}})

    return result


# Read, update and conditionally persist one JSON setting row.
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


# Replace only loaf's tool ids, keeping administrator-selected tools.
def select_tools(metadata, tool_ids):
    current = metadata.get("toolIds")
    if not isinstance(current, list):
        if not tool_ids:
            return metadata
        current = []

    kept = [item for item in current
            if not (isinstance(item, str) and item.startswith((TOOL_PREFIX, "server:openapi:" + PREFIX)))]

    return {**metadata, "toolIds": kept + tool_ids}


# Make loaf's terminal the default machine and enable the terminal capability.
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


# Enable web search for every model while the SearXNG backend is enabled.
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


# A terminal connection counts only when it is the loaf id, enabled and of that type.
def terminal_enabled(connections):
    return any(isinstance(item, dict) and item.get("id") == TERMINAL_CONNECTION_ID
               and item.get("enabled", True) is not False
               and item.get("server_type", "terminal") == "terminal" for item in connections)


# Return the connection list Open WebUI saved, or None when it has none yet.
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


# Names that earlier loaf releases preset for the terminal connection; the startup sync replaces them.
FORMER_TERMINAL_NAMES = ("Terminal",)


# Keep the saved loaf terminal connection aligned with the current bearer key.
def sync_terminal_connection(environ, db):
    """Keep the saved loaf terminal connection aligned with the current bearer key on every start.

    It also renames a connection that still has a name that loaf preset earlier; a name that an administrator
    chose stays.
    """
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
        if not (isinstance(entry, dict) and entry.get("id") == TERMINAL_CONNECTION_ID):
            continue
        if entry.get("key") != preset["key"]:
            entry["key"] = preset["key"]
            changed = True
        if entry.get("name") in FORMER_TERMINAL_NAMES and isinstance(preset.get("name"), str):
            entry["name"] = preset["name"]
            changed = True

    if changed:
        db.execute("UPDATE config SET value = ? WHERE key = ?", (json.dumps(stored), TERMINAL_CONNECTIONS_KEY))


# Keep every administrator banner and replace only loaf's web search notice.
def select_banner(current, banner):
    """Keep every administrator banner and replace only loaf's web search notice."""
    if not isinstance(current, list):
        current = []

    kept = [item for item in current if not (isinstance(item, dict) and item.get("id") == BANNER_ID)]
    if banner is not None:
        kept.append(banner)

    return kept


# Always align the login form with the login service, remembering loaf's own changes.
def sync_login(environ, db, marker):
    """Always applied, because a stored login form or sign-up would bypass the login service.

    The marker file in the data volume records that loaf turned them off, so that only then turning [login] off
    brings the login form and sign-up back; an administrator's own choice stays.
    """

    if environ.get("LOAF_LOGIN_CA_FILE"):
        update_setting(db, LOGIN_FORM_KEY, False, lambda _: False)
        update_setting(db, SIGNUP_KEY, False, lambda _: False)
        marker.touch()
    elif marker.exists():
        update_setting(db, LOGIN_FORM_KEY, True, lambda _: True)
        update_setting(db, SIGNUP_KEY, True, lambda _: True)
        marker.unlink()


# Read the "key: value" lines of a function's leading docstring, as Open WebUI shows them.
def frontmatter(content):
    lines = content.split('"""', 2)[1].splitlines() if content.startswith('"""') else []
    return {key.strip(): value.strip() for key, value in (line.split(":", 1) for line in lines if ":" in line)}


# Install, update or remove loaf's chat trace filter according to LOAF_CHAT_TRACES.
def sync_chat_traces(environ, db):
    """While LOAF_CHAT_TRACES is true, the filter exists with the shipped code; a new filter is active and global,
    and an administrator's later choice stays. Otherwise loaf's filter is removed."""
    fields = {column[1] for column in db.execute("PRAGMA table_info(function)")}
    if not {"id", "user_id", "name", "type", "content", "meta", "is_active", "is_global"} <= fields:
        return

    if environ.get("LOAF_CHAT_TRACES", "false").lower() != "true":
        db.execute("DELETE FROM function WHERE id = ?", (CHAT_TRACES_ID,))
        return

    content = CHAT_TRACES_SOURCE.read_text(encoding="utf-8")
    manifest = frontmatter(content)
    meta = json.dumps({"description": manifest.get("description", ""), "manifest": manifest})
    now = int(time.time())
    row = db.execute("SELECT content FROM function WHERE id = ?", (CHAT_TRACES_ID,)).fetchone()
    if row is None:
        # Open WebUI records a creator; the first administrator owns the filter, or nobody before one exists.
        owner = db.execute('SELECT id FROM "user" WHERE role = ? ORDER BY created_at LIMIT 1', ("admin",)).fetchone()
        db.execute("INSERT INTO function (id, user_id, name, type, content, meta, is_active, is_global, created_at, "
                   "updated_at) VALUES (?, ?, ?, 'filter', ?, ?, 1, 1, ?, ?)",
                   (CHAT_TRACES_ID, owner[0] if owner else "", manifest.get("title", CHAT_TRACES_ID), content, meta,
                    now, now))
    elif row[0] != content:
        db.execute("UPDATE function SET content = ?, meta = ?, updated_at = ? WHERE id = ?",
                   (content, meta, now, CHAT_TRACES_ID))


# Keep loaf's [vllm] connection in Open WebUI's OpenAI connections: the address of LOAF_WEBUI_VLLM_URL, or none.
def sync_vllm(environ, db):
    """Replace any [vllm] address that loaf saved with the current one, keeping the administrator's connections and
    the saved settings of loaf's connection. Open WebUI keys each connection's settings by its list position, so
    the settings move with their address. Turning the OpenAI API on for vLLM turns the connections that it kept
    inactive off one by one, so that none of them, such as Open WebUI's default api.openai.com, starts to answer.
    Return the seeding environment for a database without the rows."""
    desired = environ.get("LOAF_WEBUI_VLLM_URL", "")
    row = db.execute("SELECT value FROM config WHERE key = ?", (OPENAI_BASE_URLS_KEY,)).fetchone() \
        if db is not None else None
    if row is None:
        # Open WebUI seeds the rows from these variables when it first starts, with no other connection.
        return {"ENABLE_OPENAI_API": "true", "OPENAI_API_BASE_URLS": desired, "OPENAI_API_KEYS": ""} if desired else {}

    urls, _ = update_setting(db, OPENAI_BASE_URLS_KEY, [], lambda value: value)
    keys, _ = update_setting(db, OPENAI_API_KEYS_KEY, [], lambda value: value)
    configs, _ = update_setting(db, OPENAI_API_CONFIGS_KEY, {}, lambda value: value)
    enabled, unsaved = update_setting(db, OPENAI_ENABLE_KEY, False, lambda value: value)
    if not isinstance(urls, list) or not isinstance(keys, list) or not isinstance(configs, dict):
        return {}

    entries, saved = [], {}
    for index, url in enumerate(urls):
        config = configs.get(str(index), {})
        config = config if isinstance(config, dict) else {}
        if url in VLLM_URLS:
            saved = config
        else:
            entries.append((url, keys[index] if index < len(keys) else "", config))
    if desired:
        if enabled is not True:
            entries = [(url, key, {**config, "enable": False}) for url, key, config in entries]
        entries.append((desired, "", {**saved, "enable": saved.get("enable", True)}))

    new_keys = [key for _, key, _ in entries]
    new_configs = {str(index): config for index, (_, _, config) in enumerate(entries)}
    update_setting(db, OPENAI_BASE_URLS_KEY, [], lambda _: [url for url, _, _ in entries])
    update_setting(db, OPENAI_API_KEYS_KEY, [], lambda _: new_keys)
    update_setting(db, OPENAI_API_CONFIGS_KEY, {}, lambda _: new_configs)
    if desired:
        update_setting(db, OPENAI_ENABLE_KEY, True, lambda _: True)
    return {"ENABLE_OPENAI_API": "true"} if desired and unsaved else {}


# Open WebUI treats absent or malformed environment JSON as unset.
def environment_json(environ, key, default):
    # Open WebUI treats absent or malformed environment JSON as unset.
    try:
        value = json.loads(environ.get(key, "null"))
    except json.JSONDecodeError:
        return default

    return value if isinstance(value, type(default)) else default


# Apply all startup settings, reconciling stored rows with Compose values.
def apply_settings(environ, desired, db=None, marker=None):
    origin = environ.get("LOAF_INFERENCE_ORIGIN")
    if not origin and environ.get("LOAF_WEBUI_OLLAMA_CATALOGUE"):
        origin = environ.get("OLLAMA_BASE_URL")
    if origin:
        environ = {**environ, "OLLAMA_BASE_URLS": origin}
        update_setting(db, OLLAMA_BASE_URLS_KEY, [origin], lambda _: [origin])
        update_setting(db, OLLAMA_API_CONFIGS_KEY, {}, lambda _: {})
    else:
        update_setting(db, OLLAMA_BASE_URLS_KEY, [], lambda urls:
                       [environ["OLLAMA_BASE_URL"]] if environ.get("OLLAMA_BASE_URL")
                       and isinstance(urls, list) and FERRY_ROUTER_URLS.intersection(urls) else urls)

    initial_servers = environment_json(environ, "TOOL_SERVER_CONNECTIONS", [])
    servers, seed_servers = update_setting(db, CONFIG_KEY, initial_servers, lambda current: merge(current, desired))

    # Open WebUI seeds the terminal connection once; keep its key current.
    if db is not None:
        # Open WebUI seeds the terminal connection once; keep its key and loaf's name current on every start.
        sync_terminal_connection(environ, db)

    if db is not None and marker is not None:
        sync_login(environ, db, marker)

    if db is not None:
        sync_chat_traces(environ, db)
    vllm_seed = sync_vllm(environ, db)

    # Only sync catalogue values when startup sync is enabled.
    sync = config_sync_enabled(environ)
    tool_ids = []
    if environ.get("LOAF_MCPO_TOOLS", "all") == "all":
        tool_ids = [f"server:{connection_id(item)}" for item in servers
                    if managed(item) and (item.get("config") or {}).get("enable")]
    terminal = terminal_enabled(environment_json(environ, "TERMINAL_SERVER_CONNECTIONS", []))
    stored = stored_connections(db)

    # Open WebUI keeps its stored connections; an administrator may disable loaf's entry.
    if stored is not None:
        # Open WebUI keeps its stored connections; an administrator can disable or remove loaf's entry.
        terminal = terminal_enabled(stored)
    initial_metadata = environment_json(environ, "DEFAULT_MODEL_METADATA", {})
    web_search = environ.get("ENABLE_WEB_SEARCH", environ.get("LOAF_WEB_SEARCH_ENABLE", "false")).lower() == "true"
    metadata, seed_metadata = update_setting(
        db if sync else None, MODEL_DEFAULTS_KEY, initial_metadata,
        lambda current: select_web_search(select_terminal(select_tools(current or {}, tool_ids), terminal), web_search))

    # Mirror feature switches and web search settings that Open WebUI would otherwise seed once.
    if db is not None and sync:
        for key, value in feature_values(environ).items():
            update_setting(db, key, value, lambda _: value)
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
        # Without the per-request confirmation, keep the same disclosure as a WebUI banner.
        confirmation = environ.get("ENABLE_WEB_SEARCH_CONFIRMATION", "true").lower() == "true"
        banner = ({
            "id": BANNER_ID, "type": "warning", "title": "Web search",
            "content": BANNER_CONTENT, "dismissible": True, "timestamp": int(time.time()),
        } if web_search and not confirmation else None)
        update_setting(db, BANNERS_KEY, [], lambda current: select_banner(current or [], banner))
        select_model_tools(db, tool_ids)
    # New volumes get these values through Open WebUI's normal seeding.
    updated_environ = {**environ, **vllm_seed}
    if seed_servers and servers != initial_servers:
        updated_environ["TOOL_SERVER_CONNECTIONS"] = json.dumps(servers)
    if seed_metadata and metadata != initial_metadata:
        updated_environ["DEFAULT_MODEL_METADATA"] = json.dumps(metadata)

    return updated_environ


# Rewrite explicit model tool lists, because they override the global default.
def select_model_tools(db, tool_ids):
    """Any model with an explicit tool list overrides the global default in Open WebUI."""
    fields = {column[1] for column in db.execute("PRAGMA table_info(model)")}

    if {"id", "meta"} <= fields:
        for identity, data in db.execute("SELECT id, meta FROM model WHERE meta IS NOT NULL").fetchall():
            current = json.loads(data)
            if isinstance(current, dict) and isinstance(current.get("toolIds"), list):
                updated = select_tools(current, tool_ids)
                if updated != current:
                    db.execute("UPDATE model SET meta = ? WHERE id = ?", (json.dumps(updated), identity))


# Open the database in one immediate transaction, or None before WebUI initialized it.
def open_settings(database):
    """Open WebUI's database in one transaction, or None before Open WebUI created its config table."""
    if not database.is_file():
        return None

    db = sqlite3.connect(f"{database.as_uri()}?mode=rw", uri=True)
    if not {"key", "value"} <= {column[1] for column in db.execute("PRAGMA table_info(config)")}:
        db.close()
        return None

    db.execute("BEGIN IMMEDIATE")

    return db


# Remove only loaf's records for services that a restored backup left out.
def drop_restored(kinds, database=DATABASE):
    """Remove what loaf saved for the services that a backup left out ("terminal", "mcpo"), and nothing else.

    Restore runs this in the restored WebUI image. An emptied terminal list loses its row, so that a later start
    with the terminal server enabled seeds loaf's connection again.
    """
    db = open_settings(database)
    if db is None:
        return

    # This context manager commits on success and closes the connection.
    with closing(db), db:
        if "mcpo" in kinds:
            update_setting(db, CONFIG_KEY, [], lambda current: merge(current, []) if isinstance(current, list)
                           else current)
            select_model_tools(db, [])

        stored = stored_connections(db) if "terminal" in kinds else None
        if stored is not None:
            kept = [item for item in stored
                    if not (isinstance(item, dict) and item.get("id") == TERMINAL_CONNECTION_ID)]
            if kept != stored:
                if kept:
                    db.execute("UPDATE config SET value = ? WHERE key = ?", (json.dumps(kept), TERMINAL_CONNECTIONS_KEY))
                else:
                    db.execute("DELETE FROM config WHERE key = ?", (TERMINAL_CONNECTIONS_KEY,))
                print("Removed loaf's saved terminal connection from the restored Open WebUI data.")

        # Strip loaf's defaults from model metadata, leaving other model settings alone.
        def without_loaf(metadata):
            if not isinstance(metadata, dict):
                return metadata
            if "mcpo" in kinds:
                metadata = select_tools(metadata, [])
            if "terminal" in kinds and metadata.get("terminalId") == TERMINAL_CONNECTION_ID:
                metadata = select_terminal(metadata, False)
                print("Removed loaf's default terminal machine from the restored Open WebUI data.")
            return metadata

        update_setting(db, MODEL_DEFAULTS_KEY, {}, without_loaf)


# Apply settings in one transaction, falling back to environment-only seeding.
def sync_database(desired, database=DATABASE, *, environ=None):
    """Apply existing settings in one transaction and return the startup environment."""
    environ = {} if environ is None else environ
    db = open_settings(database)
    if db is None:
        return apply_settings(environ, desired)
    with closing(db), db:
        return apply_settings(environ, desired, db, database.parent / LOGIN_MARKER)


# Describe each prepared MCPO server as an Open WebUI OpenAPI connection.
def connections(generation, root=ROOT):
    definition = json.loads((root / "prepared" / generation / "definition.json").read_bytes())
    key = (root / "key").read_text(encoding="ascii").strip()

    return [{
        "url": f"http://mcpo:8000/{alias}", "type": "openapi", "path": "openapi.json", "spec_type": "url",
        "auth_type": "bearer", "key": key, "config": {"enable": True, "access_grants": []},
        "info": {"id": PREFIX + alias, **({"name": server["displayName"]} if "displayName" in server else {})},
    } for alias, server in definition["mcpServers"].items()]


# Entry point used by start-webui.py; empty when no generation is configured.
def environment(environ, database=DATABASE):
    generation = environ.get("LOAF_MCPO_GENERATION")

    desired = connections(generation) if generation else []

    return sync_database(desired, database, environ=environ)


# Restore hook: argv lists services whose saved records must be removed.
if __name__ == "__main__":
    drop_restored(set(sys.argv[1:]))
