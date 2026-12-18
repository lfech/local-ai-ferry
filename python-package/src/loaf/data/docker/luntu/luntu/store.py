"""Luntu's ledger: projects, datasets and runs per account in SQLite on the volume at /state.

Every query names the account, so an account never sees another's objects (RUI-8).
"""

import json
import os
import sqlite3
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY, account TEXT NOT NULL, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
    created TEXT NOT NULL, UNIQUE (account, name));
CREATE TABLE IF NOT EXISTS datasets (
    id TEXT PRIMARY KEY, account TEXT NOT NULL, project TEXT, name TEXT NOT NULL, rows INTEGER NOT NULL,
    format TEXT, valid INTEGER NOT NULL, errors TEXT NOT NULL, sha256 TEXT NOT NULL, origin TEXT NOT NULL DEFAULT 'upload',
    created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY, account TEXT NOT NULL, project TEXT, type TEXT NOT NULL, recipe TEXT, title TEXT NOT NULL,
    model TEXT, dataset TEXT, status TEXT NOT NULL, arguments TEXT NOT NULL, autobatch TEXT, attempts TEXT NOT NULL,
    error TEXT, kind TEXT, repository TEXT, progress REAL, last_loss REAL, created TEXT NOT NULL, finished TEXT);
"""
JSON_COLUMNS = {"errors", "arguments", "autobatch", "attempts"}
ACTIVE = ("queued", "running", "retrying")


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def new_id(prefix: str) -> str:
    return prefix + os.urandom(6).hex()


# RUI-8
class Store:
    def __init__(self, path: str):
        self.db = sqlite3.connect(path, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)

    def row(self, row) -> dict | None:
        if row is None:
            return None
        return {key: json.loads(row[key]) if key in JSON_COLUMNS and row[key] is not None else row[key]
                for key in row.keys()}

    def one(self, sql: str, *args) -> dict | None:
        return self.row(self.db.execute(sql, args).fetchone())

    def many(self, sql: str, *args) -> list[dict]:
        return [self.row(row) for row in self.db.execute(sql, args)]

    # --- Projects ---
    def create_project(self, account: str, name: str, description: str) -> dict:
        project = new_id("p")
        self.db.execute("INSERT INTO projects (id, account, name, description, created) VALUES (?, ?, ?, ?, ?)",
                        (project, account, name, description, now()))
        return self.project(account, project)

    def project(self, account: str, project: str) -> dict | None:
        return self.one("SELECT * FROM projects WHERE account = ? AND id = ?", account, project)

    def project_by_name(self, account: str, name: str) -> dict | None:
        return self.one("SELECT * FROM projects WHERE account = ? AND name = ?", account, name)

    def projects(self, account: str) -> list[dict]:
        return self.many("SELECT * FROM projects WHERE account = ? ORDER BY created, id", account)

    def delete_project(self, account: str, project: str) -> list[str]:
        """Remove the project and its runs, except runs that another project's run continues from. Datasets stay.

        Returns the ids of the runs whose ledger rows were deleted."""
        others = [run for run in self.runs(account) if run["project"] != project]
        deleted = []
        for run in self.runs(account, project):
            if not any(isinstance(other["model"], str) and f"/{project}/{run['id']}/" in other["model"]
                       for other in others):
                self.delete_run(run["id"])
                deleted.append(run["id"])
        self.db.execute("UPDATE datasets SET project = NULL WHERE account = ? AND project = ?", (account, project))
        self.db.execute("DELETE FROM projects WHERE account = ? AND id = ?", (account, project))
        return deleted

    # --- Datasets ---
    def add_dataset(self, account: str, dataset: str, project: str | None, name: str, check: dict, sha256: str,
                    origin: str = "upload"):
        self.db.execute("INSERT INTO datasets (id, account, project, name, rows, format, valid, errors, sha256, origin, "
                        "created) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (dataset, account, project, name, check["rows"], check["format"], not check["errors"],
                         json.dumps(check["errors"]), sha256, origin, now()))

    def dataset(self, account: str, dataset: str) -> dict | None:
        return self.one("SELECT * FROM datasets WHERE account = ? AND id = ?", account, dataset)

    def datasets(self, account: str, project: str | None = None) -> list[dict]:
        if project:
            return self.many("SELECT * FROM datasets WHERE account = ? AND project = ? ORDER BY created, id", account, project)
        return self.many("SELECT * FROM datasets WHERE account = ? ORDER BY created, id", account)

    # --- Runs ---
    def add_run(self, account: str, run: dict):
        columns = ("id", "account", "project", "type", "recipe", "title", "model", "dataset", "status", "arguments",
                   "autobatch", "attempts", "error", "kind", "repository", "created")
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
            return self.many("SELECT * FROM runs WHERE account = ? AND project = ? ORDER BY created, id", account, project)
        return self.many("SELECT * FROM runs WHERE account = ? ORDER BY created DESC, id", account)

    def active_runs(self) -> list[dict]:
        marks = ", ".join("?" * len(ACTIVE))
        return self.many(f"SELECT * FROM runs WHERE status IN ({marks})", *ACTIVE)

    def delete_run(self, run: str):
        self.db.execute("DELETE FROM runs WHERE id = ?", (run,))
