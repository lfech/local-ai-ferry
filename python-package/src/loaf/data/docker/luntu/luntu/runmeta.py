"""What Luntu records about a training run beyond the ledger's run row: notes (T11), where it came from (T7 resume, T8 the
step it waits for), the checkpoint it started from (T8) and its Lotse block (LTS-4). One table in the same SQLite
ledger, so backups carry it.
"""

import json

SCHEMA = """CREATE TABLE IF NOT EXISTS run_meta (
    run TEXT PRIMARY KEY, account TEXT NOT NULL, notes TEXT NOT NULL DEFAULT '', origin TEXT, after TEXT, result TEXT,
    request TEXT)"""
JSON_FIELDS = ("origin", "result", "request", "lotse")
FIELDS = ("notes", "origin", "after", "result", "request", "lotse")
# Columns that later releases added, created in an older ledger on first use.
ADDED = {"lotse": "TEXT"}
NOTES_LIMIT = 4000


def ensure(store) -> None:
    store.db.execute(SCHEMA)
    columns = {row[1] for row in store.db.execute("PRAGMA table_info(run_meta)")}
    for name, kind in ADDED.items():
        if name not in columns:
            store.db.execute(f"ALTER TABLE run_meta ADD COLUMN {name} {kind}")


def get(store, run: str) -> dict:
    """`{notes, origin, after, result, request, lotse}` of a run; empty values when nothing is recorded."""
    ensure(store)
    row = store.db.execute("SELECT * FROM run_meta WHERE run = ?", (run,)).fetchone()
    if row is None:
        return {"notes": "", "origin": None, "after": None, "result": None, "request": None, "lotse": None}
    return {key: (json.loads(row[key]) if key in JSON_FIELDS and row[key] is not None else row[key]) for key in FIELDS}


def put(store, run: str, account: str, **fields) -> None:
    """Set some fields of a run's record, creating it when absent."""
    unknown = set(fields) - set(FIELDS)
    if unknown:
        raise KeyError(", ".join(sorted(unknown)))
    ensure(store)
    store.db.execute("INSERT OR IGNORE INTO run_meta (run, account) VALUES (?, ?)", (run, account))
    for key, value in fields.items():
        stored = json.dumps(value) if key in JSON_FIELDS and value is not None else value
        store.db.execute(f"UPDATE run_meta SET {key} = ? WHERE run = ?", (stored, run))


def drop(store, run: str) -> None:
    """Delete what is recorded about a deleted run, its notes included."""
    ensure(store)
    store.db.execute("DELETE FROM run_meta WHERE run = ?", (run,))
