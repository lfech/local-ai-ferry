"""Luntu's ledger: projects, datasets and runs per account in SQLite on the volume at /state.

Every query names the account, so an account never sees another's objects (RUI-8). Only the `everyone` lists and `owner`
serve the permission to see all research (`r.all`, Issue 33).
"""

import json
import os
import sqlite3
import time

from loaf.typed import present

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY, account TEXT NOT NULL, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
    created TEXT NOT NULL, UNIQUE (account, name));
CREATE TABLE IF NOT EXISTS datasets (
    id TEXT PRIMARY KEY, account TEXT NOT NULL, project TEXT, name TEXT NOT NULL, rows INTEGER NOT NULL,
    format TEXT, valid INTEGER NOT NULL, errors TEXT NOT NULL, sha256 TEXT NOT NULL, origin TEXT NOT NULL DEFAULT 'upload',
    created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY, account TEXT NOT NULL, project TEXT, type TEXT NOT NULL, recipe TEXT, recipe_version INTEGER,
    title TEXT NOT NULL, model TEXT, datasets TEXT, status TEXT NOT NULL, arguments TEXT NOT NULL, autobatch TEXT,
    attempts TEXT NOT NULL, error TEXT, kind TEXT, repository TEXT, progress REAL, last_loss REAL, created TEXT NOT NULL,
    finished TEXT);
CREATE TABLE IF NOT EXISTS project_resets (
    project TEXT PRIMARY KEY, hidden TEXT NOT NULL DEFAULT '{}');
CREATE TABLE IF NOT EXISTS deleted_projects (
    id TEXT PRIMARY KEY, account TEXT NOT NULL, deleted TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS deleted_runs (
    id TEXT PRIMARY KEY, account TEXT NOT NULL, deleted TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS presets (
    account TEXT NOT NULL, command TEXT NOT NULL, name TEXT NOT NULL, overrides TEXT NOT NULL, created TEXT NOT NULL,
    PRIMARY KEY (account, command, name));
"""
JSON_COLUMNS = {"errors", "datasets", "arguments", "autobatch", "attempts", "hidden"}
ACTIVE = ("queued", "running", "retrying")
# A step that waits for an earlier one still needs its dataset, model and training.
UNFINISHED = ("waiting", *ACTIVE)


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def new_id(prefix: str) -> str:
    return prefix + os.urandom(6).hex()


# RUI-8. Lists are in the order of creation: items of the same second keep the order in which they were added (rowid), so the
# steps of a chain number the same every time.
class Store:
    def __init__(self, path: str):
        self.path = path
        self.open()

    def open(self):
        self.db = sqlite3.connect(self.path, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)
        columns = {row["name"] for row in self.db.execute("PRAGMA table_info(runs)")}
        if "recipe_version" not in columns:
            self.db.execute("ALTER TABLE runs ADD COLUMN recipe_version INTEGER")
        if "collection" not in {row["name"] for row in self.db.execute("PRAGMA table_info(datasets)")}:
            self.db.execute("ALTER TABLE datasets ADD COLUMN collection TEXT")
        # LTS-5: a preset's Lotse block per command.
        if "lotse" not in {row["name"] for row in self.db.execute("PRAGMA table_info(presets)")}:
            self.db.execute("ALTER TABLE presets ADD COLUMN lotse TEXT")

    def close(self):
        self.db.close()

    def row(self, row) -> dict:
        return {key: json.loads(row[key]) if key in JSON_COLUMNS and row[key] is not None else row[key]
                for key in row.keys()}

    def one(self, sql: str, *args) -> dict | None:
        row = self.db.execute(sql, args).fetchone()
        return None if row is None else self.row(row)

    def many(self, sql: str, *args) -> list[dict]:
        return [self.row(row) for row in self.db.execute(sql, args)]

    # --- Every account's items (Issue 33) ---
    OWNED = ("projects", "datasets", "runs")

    def owner(self, table: str, identifier) -> str | None:
        """The account of a project, dataset or run by its ID, or None."""
        if table not in self.OWNED or not isinstance(identifier, str):
            return None
        row = self.one(f"SELECT account FROM {table} WHERE id = ?", identifier)
        return row["account"] if row else None

    def everyone(self, table: str, project: str | None = None) -> list[dict]:
        """The projects, datasets or runs of every account, ordered as the lists of one account."""
        if table not in self.OWNED:
            raise ValueError(table)
        order = "created DESC, rowid DESC" if table == "runs" else "created, rowid"
        if project and table != "projects":
            return self.many(f"SELECT * FROM {table} WHERE project = ? ORDER BY {order}", project)
        return self.many(f"SELECT * FROM {table} ORDER BY {order}")

    # --- Projects ---
    def create_project(self, account: str, name: str, description: str) -> dict:
        project = new_id("p")
        self.db.execute("INSERT INTO projects (id, account, name, description, created) VALUES (?, ?, ?, ?, ?)",
                        (project, account, name, description, now()))
        return present(self.project(account, project))

    def project(self, account: str, project: str) -> dict | None:
        return self.one("SELECT * FROM projects WHERE account = ? AND id = ?", account, project)

    def project_by_name(self, account: str, name: str) -> dict | None:
        return self.one("SELECT * FROM projects WHERE account = ? AND name = ?", account, name)

    def projects(self, account: str) -> list[dict]:
        return self.many("SELECT * FROM projects WHERE account = ? ORDER BY created, rowid", account)

    def rename_project(self, account: str, project: str, name: str, description: str | None = None) -> dict | None:
        if description is None:
            self.db.execute("UPDATE projects SET name = ? WHERE account = ? AND id = ?", (name, account, project))
        else:
            self.db.execute("UPDATE projects SET name = ?, description = ? WHERE account = ? AND id = ?",
                            (name, description, account, project))
        return self.project(account, project)

    # RUI-17: a training keeps only the ledger project; its runs, folders, checkpoints, datasets and exports stay.
    def delete_project(self, account: str, project: str) -> list[str]:
        """Remove the training from the ledger, unassign its datasets and keep all generated runs and folders."""
        kept = [run["id"] for run in self.runs(account, project)]
        self.db.execute("UPDATE datasets SET project = NULL WHERE account = ? AND project = ?", (account, project))
        self.db.execute("DELETE FROM project_resets WHERE project = ?", (project,))
        self.db.execute("DELETE FROM projects WHERE account = ? AND id = ?", (account, project))
        # Re-indexing the volumes every 30 s must not resurrect a training the account deleted from the ledger.
        self.db.execute("INSERT OR REPLACE INTO deleted_projects (id, account, deleted) VALUES (?, ?, ?)",
                        (project, account, now()))
        return kept

    def project_deleted(self, account: str, project: str) -> bool:
        return self.one("SELECT id FROM deleted_projects WHERE account = ? AND id = ?", account, project) is not None

    # Runs hidden by stage resets: after a stage reruns, its following stages show no earlier output.
    def hidden_runs(self, project: str) -> dict:
        row = self.one("SELECT hidden FROM project_resets WHERE project = ?", project)
        hidden = row["hidden"] if row and isinstance(row["hidden"], dict) else {}
        return {stage: sorted({run for run in hidden.get(stage, []) if isinstance(run, str)})
                if isinstance(hidden.get(stage), list) else []
                for stage in ("train", "evaluate", "release")}

    def hide_runs(self, project: str, stages: tuple[str, ...], run_ids: list[str]) -> None:
        hidden = self.hidden_runs(project)
        for stage in stages:
            hidden[stage] = sorted(set(hidden.get(stage, [])) | {r for r in run_ids if isinstance(r, str)})
        self.db.execute("INSERT INTO project_resets (project, hidden) VALUES (?, ?) "
                        "ON CONFLICT(project) DO UPDATE SET hidden = excluded.hidden", (project, json.dumps(hidden)))

    # --- Advanced setting presets ---
    # A preset's Lotse block (LTS-5) is kept only where it was given: None means none, which leaves a step's modules
    # alone; an empty block takes them out.
    KEEP = object()

    @staticmethod
    def preset_row(row: dict) -> dict:
        row["overrides"] = json.loads(row["overrides"] or "{}")
        block = row.pop("lotse", None)
        if block is not None:
            row["lotse"] = json.loads(block)
        return row

    def presets(self, account: str, command: str | None = None) -> list[dict]:
        if command:
            rows = self.many("SELECT command, name, overrides, created, lotse FROM presets WHERE account = ? AND command = ? ORDER BY name", account, command)
        else:
            rows = self.many("SELECT command, name, overrides, created, lotse FROM presets WHERE account = ? ORDER BY command, name", account)
        return [self.preset_row(row) for row in rows]

    def save_preset(self, account: str, command: str, name: str, overrides: dict, lotse=KEEP) -> dict:
        """Save one command's preset; without `lotse` a stored block stays."""
        if lotse is Store.KEEP:
            stored = self.one("SELECT lotse FROM presets WHERE account = ? AND command = ? AND name = ?", account, command, name)
            text = stored["lotse"] if stored else None
        else:
            text = json.dumps(lotse) if lotse is not None else None
        self.db.execute(
            "INSERT INTO presets (account, command, name, overrides, created, lotse) VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(account, command, name) DO UPDATE SET overrides = excluded.overrides, created = excluded.created, "
            "lotse = excluded.lotse",
            (account, command, name, json.dumps(overrides), now(), text))
        return self.preset_row(present(self.one(
            "SELECT command, name, overrides, created, lotse FROM presets WHERE account = ? AND command = ? AND name = ?",
            account, command, name)))

    def save_presets(self, account: str, name: str, sections: dict[str, dict], blocks: dict[str, dict] | None = None) -> list[dict]:
        """One preset with a row per command, in one transaction: it replaces every row of that name."""
        stamp = now()
        blocks = blocks or {}
        self.db.execute("BEGIN IMMEDIATE")
        try:
            self.db.execute("DELETE FROM presets WHERE account = ? AND name = ?", (account, name))
            for command, overrides in sections.items():
                block = blocks.get(command)
                self.db.execute("INSERT INTO presets (account, command, name, overrides, created, lotse) VALUES (?, ?, ?, ?, ?, ?)",
                                (account, command, name, json.dumps(overrides), stamp,
                                 json.dumps(block) if block is not None else None))
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        self.db.execute("COMMIT")
        return [row for row in self.presets(account) if row["name"] == name]

    def delete_preset(self, account: str, command: str | None, name: str) -> bool:
        """Deletes the preset of one command, or with `command` None of every command."""
        if command is None:
            cursor = self.db.execute("DELETE FROM presets WHERE account = ? AND name = ?", (account, name))
        else:
            cursor = self.db.execute("DELETE FROM presets WHERE account = ? AND command = ? AND name = ?",
                                     (account, command, name))
        return cursor.rowcount > 0

    # --- Datasets ---
    def add_dataset(self, account: str, dataset: str, project: str | None, name: str, check: dict, sha256: str,
                    origin: str = "upload"):
        self.db.execute("INSERT INTO datasets (id, account, project, name, rows, format, valid, errors, sha256, origin, "
                        "created) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (dataset, account, project, name, check["rows"], check["format"], not check["errors"],
                         json.dumps(check["errors"]), sha256, origin, now()))

    def dataset(self, account: str, dataset: str) -> dict | None:
        return self.one("SELECT * FROM datasets WHERE account = ? AND id = ?", account, dataset)

    def rename_dataset(self, account: str, dataset: str, name: str) -> None:
        self.db.execute("UPDATE datasets SET name = ? WHERE account = ? AND id = ?", (name, account, dataset))

    def collect_dataset(self, account: str, dataset: str, collection: str | None) -> None:
        self.db.execute("UPDATE datasets SET collection = ? WHERE account = ? AND id = ?", (collection, account, dataset))

    def delete_dataset(self, account: str, dataset: str) -> None:
        self.db.execute("DELETE FROM datasets WHERE account = ? AND id = ?", (account, dataset))

    def datasets(self, account: str, project: str | None = None) -> list[dict]:
        if project:
            return self.many("SELECT * FROM datasets WHERE account = ? AND project = ? ORDER BY created, rowid", account, project)
        return self.many("SELECT * FROM datasets WHERE account = ? ORDER BY created, rowid", account)

    # --- Runs ---
    def add_run(self, account: str, run: dict):
        columns = ("id", "account", "project", "type", "recipe", "recipe_version", "title", "model", "datasets",
                   "status", "arguments", "autobatch", "attempts", "error", "kind", "repository", "created")
        values = {"account": account, "status": "queued", "arguments": {}, "attempts": [], "created": now(), **run}
        self.db.execute(f"INSERT INTO runs ({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})",
                        [json.dumps(values.get(c)) if c in JSON_COLUMNS else values.get(c) for c in columns])

    def update_run(self, run: str, **fields):
        columns = ", ".join(f"{key} = ?" for key in fields)
        self.db.execute(f"UPDATE runs SET {columns} WHERE id = ?",
                        [json.dumps(value) if key in JSON_COLUMNS else value for key, value in fields.items()] + [run])

    def run(self, account: str, run: str) -> dict | None:
        return self.one("SELECT * FROM runs WHERE account = ? AND id = ?", account, run)

    def runs(self, account: str, project: str | None = None) -> list[dict]:
        if project:
            return self.many("SELECT * FROM runs WHERE account = ? AND project = ? ORDER BY created, rowid", account, project)
        return self.many("SELECT * FROM runs WHERE account = ? ORDER BY created DESC, rowid DESC", account)

    def active_runs(self) -> list[dict]:
        marks = ", ".join("?" * len(ACTIVE))
        return self.many(f"SELECT * FROM runs WHERE status IN ({marks})", *ACTIVE)

    def delete_run(self, run: str):
        row = self.one("SELECT account FROM runs WHERE id = ?", run)
        if row:
            self.db.execute("INSERT OR REPLACE INTO deleted_runs (id, account, deleted) VALUES (?, ?, ?)",
                            (run, row["account"], now()))
        self.db.execute("DELETE FROM runs WHERE id = ?", (run,))

    def run_deleted(self, account: str, run: str) -> bool:
        return self.one("SELECT id FROM deleted_runs WHERE account = ? AND id = ?", account, run) is not None
