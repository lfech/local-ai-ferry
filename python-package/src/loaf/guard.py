"""The HTTP command guard of Luntu's control center (CTL-2, CTL-3, CTL-5..CTL-9, CTL-10, CTL-12).

It runs as `python3 -m loaf.guard` in the Luntu image with LOAF_STORE, LOAF_GUARD_ARGUMENTS and LOAF_GUARD_PORT. The
sign-in gate authenticates accounts through /auth/* with the `luntu-gate-key` secret; Luntu calls the account and System
API with the `luntu-guard-key` secret, the acting account in `X-Loaf-Account: <account-id>` and its signed token in
`X-Loaf-Actor` verified with the `luntu-actor-key` secret. The guard reads its three keys from its own secrets folder on
every request, so a renewed key takes effect without a restart. Requests that carry a password or answer with a secret
come from the gate alone, with its key and the actor token (/auth/password, /auth/secrets/*). A blocked account is refused with 403 by app endpoints (the gate sees
`blocked` through /auth/accounts/{id} and ends its sessions); wrong credentials, unknown accounts and invalid actor
tokens answer 401.

Commands are validated against the deployment's tables before they are queued. The guard records every accepted,
failed and refused command in the settings database and runs accepted commands one at a time in a background worker.
"""

from __future__ import annotations

import asyncio
from contextlib import closing, redirect_stderr, redirect_stdout
import hmac
import io
import json
import logging
import os
from pathlib import Path
import queue
import secrets
import subprocess
import sys
import threading
import time
from typing import Mapping

from aiohttp import web

from . import accounts, actor, assets, backups, cli, commands, config, interrupts, luntu, pins, snapshots, store as storage, training, transfer
from .accounts import AccountError
from .engine import Engine, EngineError

LOG = logging.getLogger("loaf.guard")
GATE_KEY = "luntu-gate-key"
GUARD_KEY = "luntu-guard-key"
ACTOR_KEY = "luntu-actor-key"
PORT_ENV = "LOAF_GUARD_PORT"
DEFAULT_PORT = 8091
LOG_LIMIT = 65536
KEYS_ENV = "LOAF_GUARD_SECRETS"
KEYS_FOLDER = "/run/secrets"
# How long the stop of the guard waits for a running command; stop_grace_period in compose.yml is longer.
STOP_WAIT = 50
# Wrong passwords for one account until its password is refused for a while, and how many are checked at the same time:
# each check takes 64 MiB.
PASSWORD_FAILURES = 5
PASSWORD_LOCK_SECONDS = 60
PASSWORD_CHECKS = 4


class ApiError(Exception):
    """An HTTP error with the JSON error message of the control center."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


def _bearer(request) -> str | None:
    header = request.headers.get("Authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer":
        return None
    token = token.strip()
    return token or None


def _matches(token: str | None, expected: str | None) -> bool:
    if not token or not expected:
        return False
    return hmac.compare_digest(token.encode("utf-8"), expected.encode("utf-8"))


async def _json_body(request) -> dict:
    raw = await request.read()
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        raise ApiError("The body is not JSON.", 400) from None
    if not isinstance(data, dict):
        raise ApiError("The body must be an object.", 400)
    return data


def _password(body: Mapping, name: str) -> str:
    value = body.get(name)
    try:
        if isinstance(value, str) and value and len(value) < accounts.PASSWORD_LENGTH.stop:
            value.encode()
            return value
    except UnicodeEncodeError:
        pass
    raise ApiError("The password is missing or not usable.", 400)


def _auth_account(account: Mapping) -> dict:
    return {"id": account["id"], "name": account["name"], "permissions": list(account["permissions"]),
            "blocked": bool(account["blocked"]), "revision": int(account["revision"])}


class Guard:
    """The control center state: accounts, System views, the command queue and the activity log."""

    def __init__(self, runtime: commands.Runtime, keys: Path | None = None):
        self.runtime = runtime
        self.store = runtime.store
        self.keys = Path(keys or os.environ.get(KEYS_ENV) or KEYS_FOLDER)
        self._checks = asyncio.Semaphore(PASSWORD_CHECKS)
        self.locks, self._locks_turn = backups.Locks(), asyncio.Lock()
        self._failures: dict[str, list[float]] = {}
        self.lock = runtime.lock
        self._queue: queue.Queue[int | None] = queue.Queue()
        self._stop = threading.Event()
        # Set while no command changes anything. The stop of the guard itself follows its command and must not wait for it.
        self._recovered = threading.Event()  # the start's check for an interrupted restore is over
        self._idle = threading.Event()
        self._idle.set()
        self._thread: threading.Thread | None = None
        self._start_lock = threading.Lock()

    # --- Background worker ---
    def start(self) -> None:
        with self._start_lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._recover()
            self._grant_new_permissions()
            self._stop.clear()
            self._thread = threading.Thread(target=self._work, name="loaf-guard-commands", daemon=True)
            self._thread.start()

    def close(self) -> None:
        with self._start_lock:
            thread, self._thread = self._thread, None
        if thread is not None:
            self._stop.set()
            self._queue.put(None)
            # A restore puts the replaced data back first; compose.yml gives the container the time.
            self._idle.wait(timeout=STOP_WAIT)
            thread.join(timeout=5)

    def _recover(self) -> None:
        with self.lock:
            active = self.store.active_commands()
            for row in active:
                self.store.update_command(row["id"], status="failed", result="interrupted by a guard restart",
                                          finished=storage.now(), progress=None)

    def _grant_new_permissions(self) -> None:
        """An account that held every permission loaf knew at its last start and manages accounts is an Administrator: it gets
        the ones that a newer release added. Before loaf noted them, the permissions that any account holds stand for that set."""
        with self.lock:
            rows = self.store.accounts()
            noted = self.store.facts().get("known_permissions")
            known = set(json.loads(noted)) if noted else {p for row in rows for p in row["permissions"]}
            added = set(accounts.ALL) - known
            if added and known:
                for row in rows:
                    if "x.users" in row["permissions"] and known <= set(row["permissions"]):
                        self.store.change_account(row["id"], {"permissions": sorted({*row["permissions"], *added})})
            self.store.set_facts({"known_permissions": json.dumps(sorted(accounts.ALL))})

    def _undo_interrupted_restore(self) -> None:
        """After a power failure or a kill: put back what a restore was replacing, before any command runs."""
        try:
            scope = self.runtime.scope()
            if not transfer.import_note(scope.project_dir, scope.namespace).is_file():
                return
            with (cli.project_lock(scope.project_dir), transfer.paused_services(commands.LUNTU_SERVICES),
                  self.runtime.pause.freeze()):
                transfer.recover_import(scope.project_dir, scope.namespace,
                                        lambda: self.runtime.pause.hold("Undoing an interrupted restore"))
            status, result = "done", "The data is as it was before the restore. Start the services again if they are stopped."
        except Exception as exc:
            LOG.exception("an interrupted restore could not be undone")
            status, result = "failed", str(exc) or type(exc).__name__
        self._add_command("loaf", "restore.undo", {}, "Undo an interrupted restore", [], status, result)

    def _work(self) -> None:
        self._idle.clear()
        try:
            self._undo_interrupted_restore()
        finally:
            self._recovered.set()
            self._idle.set()
        while not self._stop.is_set():
            try:
                identifier = self._queue.get(timeout=0.5)
            except queue.Empty:
                continue
            try:
                if identifier is None or self._stop.is_set():
                    break
                self._process(identifier)
            finally:
                self._queue.task_done()

    def _process(self, identifier: int) -> None:
        with self.lock:
            row = self.store.command(identifier)
        if row is None:
            return
        self._idle.clear()
        kind = row["type"]
        started_at = time.monotonic()
        status, result = "failed", "The command could not run."
        reporter: commands.Reporter | None = None
        buffer = io.StringIO()
        previous_listener = cli.command_listener
        try:
            definition = commands.lookup(kind)
            with self.lock:
                self.store.update_command(identifier, status="running", started=storage.now(), progress="Starting")

            view = self.runtime.view()
            normalized = definition.validate(dict(row.get("arguments") or {}), view)

            def progress(text: str) -> None:
                with self.lock:
                    self.store.update_command(identifier, progress=text)

            reporter = commands.Reporter(on_progress=progress)
            cli.command_listener = reporter.add_docker
            with redirect_stdout(buffer), redirect_stderr(buffer):
                commands.run(kind, normalized, self.runtime, reporter)
            elapsed = time.monotonic() - started_at
            status = "done"
            result = f"done in {round(elapsed)} s"
        except interrupts.Interrupted:
            LOG.info("command %s (%s) was interrupted by the stop of Luntu", identifier, kind)
            result = "Luntu was stopped. What the command had replaced is back. Start the services again if they are stopped."
        except subprocess.CalledProcessError as exc:
            # What the command said is in the output; its text would hide that behind a line of options.
            LOG.info("command %s (%s) failed: %s", identifier, kind, exc)
            result = f"A Docker command failed (exit {exc.returncode}). See the output."
        except Exception as exc:
            LOG.info("command %s (%s) failed: %s", identifier, kind, exc)
            result = str(exc) or type(exc).__name__
        finally:
            cli.command_listener = previous_listener
            docker = list(reporter.docker) if reporter is not None else list(row.get("docker") or [])
            # Only what the command printed: the entry holds its Docker commands and its result as fields of their own.
            lines = [*(reporter.lines if reporter is not None else []), buffer.getvalue().strip()]
            log_text = "\n".join(line for line in lines if line)[:LOG_LIMIT]
            with self.lock:
                self.store.update_command(identifier, status=status, result=result, log=log_text, docker=docker,
                                          finished=storage.now(), progress=None)
            forget = getattr(self.runtime.engine, "forget", None)
            if callable(forget):
                try:
                    forget()
                except Exception:
                    LOG.debug("Docker answers could not be forgotten", exc_info=True)
            self._idle.set()
            # The guard's own stop, which ends this process, follows the final activity entry.
            try:
                self.runtime.run_after()
            except Exception:
                LOG.exception("the commands that follow %s failed", kind)

    # --- Activity helpers ---
    def _add_command(self, account: str, kind: str, arguments: Mapping, title: str, docker: list[str], status: str,
                     result: str | None = None, **options) -> dict:
        with self.lock:
            return self.store.add_command(account, kind, arguments, title, docker, status, result, **options)

    def _refused(self, account: Mapping, kind: str, body: Mapping, message: str) -> None:
        arguments = {key: value for key, value in body.items() if key != "type"}
        self._add_command(account["name"], kind, arguments, kind, [], "refused", message)

    def _entry(self, row: Mapping) -> dict:
        return {
            "id": str(row["id"]), "time": row["time"], "account": row["account"], "type": row["type"],
            "command": commands.command_text(row["type"], row.get("arguments") or {}),
            "title": row["title"], "docker": list(row.get("docker") or []), "status": row["status"],
            "result": row.get("result"), "finished": row.get("finished"),
            "log": row.get("log") or "", "progress": row.get("progress"),
        }

    # --- Authentication and permissions ---
    def _secret(self, name: str) -> str | None:
        try:
            return (self.keys / name).read_text(encoding="utf-8").strip() or None
        except OSError:
            return None

    def _audit(self, kind: str, account: str | None = None, **detail) -> None:
        """Record an audit event; a failure of the trail never breaks the request."""
        try:
            with self.lock:
                self.store.add_audit(kind, account, detail)
        except Exception:
            LOG.exception("could not record audit event %s", kind)

    def authenticate(self, request) -> None:
        if request.path == "/health":
            return
        token = _bearer(request)
        if request.path in ("/pause", "/pause/ack"):
            # Luntu's own check of the pause: its key alone, because the pause needs no account.
            if not _matches(token, self._secret(GUARD_KEY)):
                raise ApiError("The guard key is missing or invalid.", 401)
            return
        if request.path.startswith("/auth/"):
            if not _matches(token, self._secret(GATE_KEY)):
                raise ApiError("The gate key is missing or invalid.", 401)
            if (request.path in ("/auth/sign-in", "/auth/restore-status")
                    or (request.method == "GET" and request.path.startswith("/auth/accounts/"))):
                return
        elif not _matches(token, self._secret(GUARD_KEY)):
            raise ApiError("The guard key is missing or invalid.", 401)
        identifier = request.headers.get("X-Loaf-Account", "").strip()
        if not identifier:
            raise ApiError("The account header is missing.", 401)
        key = self._secret(ACTOR_KEY)
        claims = actor.verify(key.encode("utf-8"), request.headers.get(actor.ACTOR_HEADER)) if key else None
        if claims is None:
            raise ApiError("The actor token is missing or invalid.", 401)
        if claims["account"] != identifier:
            raise ApiError("The actor token does not match the account.", 401)
        with self.lock:
            account = self.store.account(identifier)
        if account is None:
            raise ApiError("No such account.", 401)
        if account["blocked"]:
            raise ApiError("This account is blocked.", 403)
        request["account"] = account

    @staticmethod
    def _require(account: Mapping, permission: str, *alternatives: str) -> None:
        held = set(account["permissions"])
        if permission not in held and not any(item in held for item in alternatives):
            raise ApiError(f'This account lacks the permission "{permission}".', 403)

    def _present(self, account: Mapping, viewer: Mapping, all_accounts) -> dict:
        permissions = list(account["permissions"])
        with self.lock:
            key = self.store.vault()
        return {"id": account["id"], "name": account["name"], "permissions": permissions,
                "role": accounts.role(permissions), "blocked": bool(account["blocked"]),
                "created": account.get("created"), "me": account["id"] == viewer["id"],
                "last_admin": accounts.last_administrator(all_accounts, account["id"]),
                "encrypts": key is not None and key["account"] == account["id"]}

    async def _view_call(self, action):
        def work():
            return action(self.runtime.view())
        return await asyncio.to_thread(work)

    # --- Passwords and encrypted secrets ---
    # Run a slow password check in a thread, a few at a time.
    async def _derived(self, action, *arguments, **options):
        async with self._checks:
            return await asyncio.to_thread(action, *arguments, **options)

    async def _with_password(self, target: str, kind: str, actor: Mapping, action, **detail):
        """Run action(store) that checks the password of the account target. Repeated failures lock that password here,
        whoever sends them. It has a connection of its own, because the derivation must not hold up the others."""
        def work():
            with closing(storage.Store(self.store.path())) as own:
                return action(own)

        async with self._checks:
            failures = self._failures.get(target, [])
            if failures and failures[-1] + PASSWORD_LOCK_SECONDS <= time.monotonic():
                failures = self._failures[target] = []
            if len(failures) >= PASSWORD_FAILURES:
                raise ApiError("Too many wrong passwords. Try again in a minute.", 429)
            try:
                answer = await asyncio.to_thread(work)
            except storage.WrongPassword as exc:
                self._failures.setdefault(target, []).append(time.monotonic())
                self._audit(kind, actor["id"], **detail, result="wrong password")
                raise ApiError(str(exc), 400) from None
            except storage.StoreError as exc:
                raise ApiError(str(exc), 409) from None
            self._failures.pop(target, None)
            return answer

    def _secrets_state(self, account: Mapping) -> dict:
        """Whether the secrets are encrypted, whose password does or will do it, and whether this account shall be asked."""
        with self.lock:
            key, keepers = self.store.vault(), accounts.keepers(self.store.accounts())
        if key is not None:
            return {"sealed": True, "account": key["name"], "ask": False}
        own = next((entry for entry in keepers if entry["id"] == account["id"]), None)
        chosen = own or (keepers[0] if keepers else None)
        return {"sealed": False, "account": chosen["name"] if chosen else None, "ask": own is not None}

    async def seal_secrets(self, request):
        account = request["account"]
        password = _password(await _json_body(request), "password")
        state = self._secrets_state(account)
        if state["sealed"]:
            raise ApiError(f"The secrets are encrypted already, with the password of {state['account']}.", 409)
        if not state["ask"]:
            raise ApiError(f"Only {state['account'] or 'an administrator'} can encrypt the secrets.", 403)

        # Every service needs its own copy before the database forgets the plain values.
        def copies():
            scope = self.runtime.scope()
            luntu.file_store(scope.project_dir, scope.namespace).write_files(luntu.SECRET_FILES)

        await asyncio.to_thread(copies)
        await self._with_password(account["id"], "secrets.seal", account, lambda own: own.seal(account["id"], password))
        self._audit("secrets.seal", account["id"], result="ok")
        return web.json_response({"secrets": self._secrets_state(account)})

    async def show_secret(self, request):
        account = request["account"]
        self._require(account, "x.secrets")
        identifier = request.match_info["id"]
        secret = luntu.secret(identifier)
        with self.lock:
            stored, key = secret is not None and identifier in self.store.secret_times(), self.store.vault()
        if not stored:
            raise ApiError("No such secret.", 404)
        body = await _json_body(request)
        if key is None:
            with self.lock:
                value = self.store.show_secrets(names=[identifier])[identifier]
        else:
            if not body.get("password"):
                raise ApiError(f"The secrets are encrypted. Enter the password of {key['name']}.", 400)
            password = _password(body, "password")
            value = (await self._with_password(key["account"], "secret.show", account,
                                               lambda own: own.show_secrets(password, [identifier]),
                                               secret=identifier))[identifier]
        self._add_command(account["name"], "secret.show", {"secret": identifier},
                          f"Show {secret.name}", [], "done", "shown, value not recorded")
        return web.json_response({"value": value})

    async def change_password(self, request):
        account = request["account"]
        body = await _json_body(request)
        current, new = _password(body, "current"), body.get("new")
        try:
            await self._with_password(account["id"], "password.change", account,
                                      lambda own: own.change_password(account["id"], current, new))
        except AccountError as exc:
            raise ApiError(str(exc), 400) from None
        self._audit("password.change", account["id"], result="ok")
        await self._follow_password(account["id"], new)
        return web.json_response({"ok": True})

    # --- The export password (BAK-1) ---
    def _derive(self, identifier: str, password: str, *, follow: bool) -> bool:
        scope = self.runtime.scope()
        return luntu.file_store(scope.project_dir, scope.namespace).derive_export_password(
            identifier, password, luntu.SECRET_FILES, follow=follow)

    # An export password that comes from a Luntu password changes with it. The new Luntu password holds already, so a
    # failure must not look like a refused change.
    async def _follow_password(self, identifier: str, password: str) -> None:
        with self.lock:
            if self.store.facts().get(storage.EXPORT_ACCOUNT) != identifier:
                return
        try:
            await self._derived(self._derive, identifier, password, follow=True)
        except (luntu.LuntuError, storage.StoreError, OSError):
            LOG.exception("the export password did not follow the changed password")
            self._audit("export.password", identifier, result="failed")
            raise ApiError("The Luntu password is changed, but the export password still comes from the old one. Make it "
                           "from the new password on the Secrets page.", 502) from None
        self._audit("export.password", identifier, result="ok")

    async def derive_export_password(self, request):
        account = request["account"]
        self._require(account, "x.secrets")
        password = _password(await _json_body(request), "password")
        try:
            await self._with_password(account["id"], "export.password", account,
                                      lambda own: self._derive(account["id"], password, follow=False))
        except (luntu.LuntuError, OSError) as exc:
            raise ApiError(str(exc), 502) from None
        self._audit("export.password", account["id"], result="ok")
        return web.json_response({"ok": True})

    async def keep_export_password(self, request):
        """Take the password that was entered for the next export. The export command names it by the returned reference."""
        self._require(request["account"], "x.backups")
        password = _password(await _json_body(request), "password")
        try:
            accounts.check_password(password)
        except accounts.AccountError as exc:
            raise ApiError(str(exc), 400) from None
        return web.json_response({"entered": backups.ENTERED.keep(password)})

    async def unlock_backup(self, request):
        """Open an encrypted export: without a password with this deployment's own, else with the entered one. Only the key
        of this one export stays in the memory of the guard."""
        account = request["account"]
        name = request.match_info["id"]
        body = await _json_body(request)
        entered = _password(body, "password") if body.get("password") else None
        self._require(account, "x.backups" if entered else "s.view")

        def work(own=None):
            scope = self.runtime.scope()
            archive = backups.archive_of(backups.folder_of(scope, name), scope.settings.archive_version_min)
            opened = backups.unlock_own(scope, archive) if entered is None else transfer.unlock(archive, entered)
            if entered is not None and not opened:
                raise storage.WrongPassword("This password does not open the export, or the export is damaged.")
            return opened

        try:
            opened = (await self._derived(work) if entered is None else
                      await self._with_password(f"export:{name}", "export.unlock", account, work, name=name))
        except (backups.BackupError, transfer.TransferError, luntu.LuntuError, OSError) as exc:
            raise ApiError(str(exc), 409) from None
        return web.json_response({"unlocked": opened})

    async def backup_locks(self, request):
        """The saved export password that opens each encrypted export, by its name, or null. Each try takes its turn with the
        sign-ins, which need the same slow derivation."""
        self._require(request["account"], "s.view")

        def pending():
            with self.lock:
                saved = {name: day for name, day in self.store.secret_times().items() if storage.is_export_password(name)}
            return self.locks.pending(self.runtime.scope(), saved)

        async with self._locks_turn:
            try:
                marks, tries = await asyncio.to_thread(pending)
            except (luntu.LuntuError, storage.StoreError, OSError) as exc:
                raise ApiError(str(exc), 502) from None
            for attempt in tries:
                await self._derived(attempt)
            return web.json_response({"locks": self.locks.answer(marks)})

    # --- Health and gate authentication ---
    async def health(self, request):
        return web.json_response({"ok": True})

    async def auth_sign_in(self, request):
        body = await _json_body(request)
        name, password = body.get("name"), body.get("password")
        if not isinstance(name, str) or not isinstance(password, str):
            raise ApiError("name and password are required.", 400)
        with self.lock:
            found = self.store.sign_in(name)
        if found is None:
            await self._derived(accounts.verify_password, password, accounts.NO_ACCOUNT)
            # A name that matches no account name belongs to no account, also when it equals an account's ID (Issue 34).
            self._audit("sign-in", None, name=name, result="failed")
            raise ApiError("The account or the password is wrong.", 401)
        account, stored = found
        valid = await self._derived(accounts.verify_password, password, stored)
        if not valid:
            self._audit("sign-in", account["id"], name=name, result="failed")
            raise ApiError("The account or the password is wrong.", 401)
        if account["blocked"]:
            self._audit("sign-in", account["id"], name=name, result="blocked")
            raise ApiError("This account is blocked.", 403)
        if accounts.weak(stored):
            stronger = await self._derived(accounts.hash_password, password)
            with self.lock:
                self.store.strengthen(account["id"], stored, stronger)
        self._audit("sign-in", account["id"], name=name, result="ok")
        return web.json_response(_auth_account(account))

    async def auth_account(self, request):
        identifier = request.match_info["id"]
        with self.lock:
            account = self.store.account(identifier)
        if account is None:
            raise ApiError("No such account.", 404)
        return web.json_response(_auth_account(account))

    # --- Own account and permissions ---
    async def me(self, request):
        account = request["account"]
        return web.json_response({"account": account["id"], "name": account["name"],
                                  "permissions": list(account["permissions"]),
                                  "role": accounts.role(account["permissions"]),
                                  "secrets": self._secrets_state(account),
                                  "pins": await self._pins_state(account)})

    # The new image pins of this release that wait for a decision: listed for s.view, asked for s.images, which may adopt
    # or keep them. A failure leaves them out instead of failing the account's own request.
    async def _pins_state(self, account: Mapping) -> dict:
        held = set(account["permissions"])
        state = {"release": assets.release_version(), "offered": [], "ask": False}
        if "s.view" not in held:
            return state
        try:
            report = await self._view_call(lambda view: view.pins()["report"])
        except Exception:
            LOG.exception("could not compare the image pins")
            return state
        offered = [{key: entry[key] for key in ("image", "name", "field", "label", "current", "shipped")}
                   for entry in pins.offered(report)]
        return {**state, "offered": offered, "ask": bool(offered) and "s.images" in held}

    # "Keep current": every offered pin stays until a release ships another one. It changes no setting, so it needs no
    # command and no preview.
    async def keep_pins(self, request):
        account = request["account"]
        self._require(account, "s.view")
        self._require(account, "s.images")

        def work() -> list[Mapping]:
            view = self.runtime.view()
            with self.lock:
                entries = pins.offered(view.pins()["report"])
                self.store.set_facts(pins.keep(self.store.facts(), entries))
            return entries

        kept = await asyncio.to_thread(work)
        self._audit("images.pins.keep", account["id"], pins={entry["field"]: entry["shipped"] for entry in kept})
        return web.json_response({"pins": await self._pins_state(account)})

    async def permissions(self, request):
        return web.json_response(accounts.catalog())

    # --- Accounts ---
    async def list_accounts(self, request):
        viewer = request["account"]
        self._require(viewer, "s.view", "x.users")
        with self.lock:
            all_accounts = self.store.accounts()
            current = self.store.account(viewer["id"]) or viewer
        return web.json_response([self._present(account, current, all_accounts) for account in all_accounts])

    async def create_account(self, request):
        actor = request["account"]
        self._require(actor, "x.users")
        body = await _json_body(request)
        name = body.get("name")
        if isinstance(name, str):
            name = name.strip()
        try:
            name = accounts.check_name(name)
        except AccountError as exc:
            raise ApiError(str(exc), 400) from None
        permissions = body.get("permissions")
        if permissions is None:
            permissions = []
        try:
            permissions = accounts.check_permissions(permissions)
        except AccountError as exc:
            raise ApiError(str(exc), 400) from None
        with self.lock:
            existing = self.store.accounts()
            if any(account["name"] == name for account in existing):
                raise ApiError(f"The account {name} exists already.", 409)
            current = self.store.account(actor["id"]) or actor
            try:
                accounts.check_change(current, None, {"permissions": permissions}, existing)
            except AccountError as exc:
                raise ApiError(str(exc), 409) from None
        password = accounts.new_password()
        hashed = await self._derived(accounts.hash_password, password)
        with self.lock:
            try:
                created = self.store.add_account(name, hashed, permissions)
            except storage.StoreError as exc:
                raise ApiError(str(exc), 409) from None
            all_accounts = self.store.accounts()
            current = self.store.account(actor["id"]) or actor
        self._audit("account.create", actor["id"], id=created["id"], name=created["name"],
                    permissions=list(created["permissions"]))
        answer = self._present(created, current, all_accounts)
        answer["password"] = password
        await self._snapshot()
        return web.json_response(answer, status=201)

    async def update_account(self, request):
        actor = request["account"]
        self._require(actor, "x.users")
        body = await _json_body(request)
        identifier = request.match_info["id"]
        with self.lock:
            target = self.store.account(identifier)
        if target is None:
            raise ApiError("No such account.", 404)
        changes: dict = {}
        if "name" in body:
            name = body["name"]
            if isinstance(name, str):
                name = name.strip()
            try:
                changes["name"] = accounts.check_name(name)
            except AccountError as exc:
                raise ApiError(str(exc), 400) from None
        if "permissions" in body and body["permissions"] is not None:
            try:
                changes["permissions"] = accounts.check_permissions(body["permissions"])
            except AccountError as exc:
                raise ApiError(str(exc), 400) from None
        if "blocked" in body:
            if not isinstance(body["blocked"], bool):
                raise ApiError("blocked must be true or false.", 400)
            changes["blocked"] = body["blocked"]
        with self.lock:
            all_accounts = self.store.accounts()
            current = self.store.account(actor["id"]) or actor
            if "name" in changes and any(account["id"] != identifier and account["name"] == changes["name"]
                                         for account in all_accounts):
                raise ApiError(f"The account {changes['name']} exists already.", 409)
            try:
                accounts.check_change(current, target, changes, all_accounts)
            except AccountError as exc:
                raise ApiError(str(exc), 409) from None
            if not changes:
                updated = target
            else:
                try:
                    updated = self.store.change_account(identifier, changes)
                except storage.StoreError as exc:
                    status = 404 if "no such account" in str(exc).lower() else 409
                    raise ApiError(str(exc), status) from None
            fresh = self.store.accounts()
            current = self.store.account(actor["id"]) or current
        recorded = {key: value for key, value in changes.items() if target.get(key) != value}
        self._audit("account.update", actor["id"], id=identifier, **recorded)
        await self._snapshot()
        return web.json_response(self._present(updated, current, fresh))

    async def renew_password(self, request):
        actor = request["account"]
        self._require(actor, "x.users")
        identifier = request.match_info["id"]
        with self.lock:
            target = self.store.account(identifier)
        if target is None:
            raise ApiError("No such account.", 404)
        with self.lock:
            all_accounts = self.store.accounts()
            current = self.store.account(actor["id"]) or actor
            try:
                accounts.check_change(current, target, {}, all_accounts)
            except AccountError as exc:
                raise ApiError(str(exc), 409) from None
        password = accounts.new_password()
        hashed = await self._derived(accounts.hash_password, password)
        # The account that encrypts the secrets is refused here, whoever asks (CFG-9): a reset would undo the encryption.
        with self.lock:
            try:
                self.store.replace_password(identifier, hashed)
            except storage.StoreError as exc:
                raise ApiError(str(exc), 409) from None
        self._audit("account.password", actor["id"], id=target["id"], name=target["name"])
        await self._follow_password(target["id"], password)
        return web.json_response({"password": password})

    async def delete_account(self, request):
        actor = request["account"]
        self._require(actor, "x.users")
        identifier = request.match_info["id"]
        with self.lock:
            target = self.store.account(identifier)
        if target is None:
            raise ApiError("No such account.", 404)
        with self.lock:
            all_accounts = self.store.accounts()
            current = self.store.account(actor["id"]) or actor
            try:
                accounts.check_change(current, target, {}, all_accounts, delete=True)
            except AccountError as exc:
                raise ApiError(str(exc), 409) from None
        with self.lock:
            try:
                self.store.delete_account(identifier)
            except storage.StoreError as exc:
                raise ApiError(str(exc), 409) from None
        self._audit("account.delete", actor["id"], id=target["id"], name=target["name"])
        await self._snapshot()
        return web.json_response({"deleted": identifier})

    # --- System views ---
    async def summary(self, request):
        def work():
            view = self.runtime.view()
            with self.lock:
                active = self.store.active_commands()
            running = next((row for row in active if row["status"] == "running"), None)
            shown = running or (active[0] if active else None)
            state = None
            if shown is not None:
                state = {"id": str(shown["id"]), "title": shown["title"], "status": shown["status"],
                         "progress": shown.get("progress"),
                         "waiting": len(active) - (1 if running is not None else 0)}
                if shown.get("started"):
                    state["started"] = shown["started"]
            result = view.summary(command=state)
            result["command"] = state
            result["guard"] = True
            return result
        return web.json_response(await asyncio.to_thread(work))

    async def overview(self, request):
        self._require(request["account"], "s.view")

        def work():
            view = self.runtime.view()
            result = view.overview(building=self.runtime.building())
            with self.lock:
                facts = self.store.facts()
            result["cpu"] = view.settings.ollama_mode == "cpu" or facts.get("cpu") == "true"
            result["ollama_mode"] = view.settings.ollama_mode
            return result

        return web.json_response(await asyncio.to_thread(work))

    async def configuration(self, request):
        self._require(request["account"], "s.view")
        return web.json_response(await self._view_call(
            lambda view: view.configuration(building=self.runtime.building())))

    # Every setting as one INI file; the page loads such a file into its unsaved changes.
    async def config_file(self, request):
        self._require(request["account"], "s.view")

        def text() -> str:
            with self.lock:
                return snapshots.texts(self.runtime.scope())[snapshots.SETTINGS]

        return web.json_response({"name": "loaf-settings.ini", "text": await asyncio.to_thread(text)})

    # After a change of the accounts: their list and the settings are copied beside the backups.
    async def _snapshot(self) -> None:
        if luntu.in_guard():
            await asyncio.to_thread(lambda: snapshots.take_or_warn(self.runtime.scope(), LOG.warning))

    async def config_check(self, request):
        self._require(request["account"], "s.view")
        self._require(request["account"], "s.config")
        body = await _json_body(request)
        try:
            changes = commands.parse_changes(body.get("changes"))
        except commands.CommandError as exc:
            raise ApiError(str(exc), 400) from None
        return web.json_response(await self._view_call(lambda view: view.check(changes)))

    async def images(self, request):
        self._require(request["account"], "s.view")
        return web.json_response(await self._view_call(
            lambda view: view.images(building=self.runtime.building())))

    async def image_leftovers(self, request):
        self._require(request["account"], "s.view")
        return web.json_response(await self._view_call(lambda view: view.leftovers()))

    async def image_digest(self, request):
        account = request["account"]
        self._require(account, "s.view")
        self._require(account, "s.images")
        body = await _json_body(request)
        reference = body.get("reference")
        reference = reference.strip() if isinstance(reference, str) else ""
        view = await asyncio.to_thread(self.runtime.view)
        if not view.settings.online:
            raise ApiError("loaf is offline: looking up a version needs the internet.", 409)
        try:
            config.image_value(reference)
        except ValueError as exc:
            raise ApiError(str(exc), 400) from None
        try:
            digest = await asyncio.to_thread(self.runtime.engine.digest, reference)
        except EngineError as exc:
            raise ApiError(str(exc), 502) from None
        resolved = f"{reference}@{digest}" if digest.startswith("sha256:") else f"{reference}@sha256:{digest}"
        return web.json_response({"reference": resolved})

    async def volumes(self, request):
        self._require(request["account"], "s.view")
        return web.json_response(await self._view_call(lambda view: view.volumes()))

    async def secrets(self, request):
        self._require(request["account"], "s.view", "x.secrets")
        return web.json_response(await self._view_call(lambda view: view.secrets()))

    async def models(self, request):
        self._require(request["account"], "s.view", "m.edit", "m.download")

        def work():
            view = self.runtime.view()
            result = view.models()
            result["local_root"] = str(view.scope.project_dir.resolve())
            result["export_root"] = str(commands.model_exports(view.scope))
            return result

        return web.json_response(await asyncio.to_thread(work))

    async def exports(self, request):
        account = request["account"]
        self._require(account, "r.publish", "r.run", "r.view", "r.all")

        def work():
            scope = self.runtime.scope()
            compose = self.runtime.compose(scope)
            container = cli.running_ollama(compose)
            entries = [entry for entry in training.outputs(scope.project_dir, scope.namespace, container=container)
                       if training.export_visible(entry, account["id"], account["permissions"])]
            rows = []
            for entry in entries:
                manifest = entry.get("export-manifest.json") or {}
                record = entry.get(training.IMPORT_RECORD) or {}
                checkpoint = manifest.get("checkpoint") if isinstance(manifest, dict) else None
                rows.append({
                    "name": entry["name"], "chat": record.get("chat") if isinstance(record, dict) else None,
                    "kept": bool(record.get("kept")) if isinstance(record, dict) else False,
                    "served": bool(entry.get("served")),
                    "checkpoint": checkpoint.get("path") if isinstance(checkpoint, dict) else None,
                    "quantization": manifest.get("quantization") if isinstance(manifest, dict) else None,
                    "template": manifest.get("template") if isinstance(manifest, dict) else None,
                    "gguf_sha256": ((manifest.get("gguf") or {}).get("sha256")
                                    if isinstance(manifest, dict) else None),
                    "measurement": entry.get("measurement"),
                })
            return {"exports": rows, "datasets": sorted(training.datasets(scope.layer_dirs)),
                    "measure_types": list(training.MEASURE_TYPES)}

        try:
            answer = await asyncio.to_thread(work)
        except (cli.DockerQueryError, training.TrainingError, subprocess.CalledProcessError, OSError) as exc:
            raise ApiError(str(exc), 502) from None
        return web.json_response(answer)

    async def backups(self, request):
        self._require(request["account"], "s.view")

        def work():
            with self.lock:
                active = [row for row in self.store.active_commands() if row["type"].startswith("backup.")]
            running = None
            if active:
                shown = next((row for row in active if row["status"] == "running"), active[0])
                running = {"id": str(shown["id"]), "type": shown["type"], "title": shown["title"],
                           "progress": shown.get("progress")}
            return backups.listing(self.runtime.scope(), running)
        return web.json_response(await asyncio.to_thread(work))

    async def backup_parts(self, request):
        self._require(request["account"], "s.view")

        def parts():
            try:
                return backups.create_parts(self.runtime.scope(), sizes=True)
            except Exception:
                LOG.exception("measuring export parts failed")
                return backups.create_parts(self.runtime.scope())

        return web.json_response(await asyncio.to_thread(parts))

    async def backup_inspect(self, request):
        self._require(request["account"], "s.view")
        raw = request.query.get("path", "")
        if not isinstance(raw, str) or not raw.strip():
            raise ApiError("path is required.", 400)
        path = Path(raw)
        if not path.is_absolute():
            raise ApiError("path must be an absolute host path.", 400)

        def work():
            scope = self.runtime.scope()
            root = backups.backup_dir(scope).resolve()
            resolved = path.resolve()
            if not resolved.is_relative_to(root):
                raise ApiError("path must be inside the backup folder.", 403)
            return backups.inspect_host_path(resolved, scope.settings.archive_version_min)

        try:
            info = await asyncio.to_thread(work)
        except backups.BackupError as exc:
            raise ApiError(str(exc), 404 if str(exc).startswith("No such ") else 409) from None
        except (transfer.TransferError, OSError, ValueError) as exc:
            raise ApiError(str(exc), 409) from None
        return web.json_response(info)

    async def host_file(self, request):
        """Stage a dataset file from the sources folder in Luntu's ledger folder; Luntu copies and removes it."""
        self._require(request["account"], "r.run")
        body = await _json_body(request)
        raw = body.get("path")
        if not isinstance(raw, str) or not raw.strip():
            raise ApiError("path is required.", 400)
        requested = Path(raw)
        if not requested.is_absolute():
            raise ApiError("path must be an absolute path.", 400)
        relative = f"host-uploads/{secrets.token_hex(16)}"

        def work():
            scope = self.runtime.scope()
            root = training.ui_sources_dir(scope.project_dir, scope.settings)
            if root is None:
                raise ApiError("the dataset sources folder is not configured.", 400)
            root = root.resolve()
            path = requested.resolve()
            if not path.is_relative_to(root):
                raise ApiError("path must be inside the dataset sources folder.", 403)
            if not path.exists():
                raise ApiError("no such host path.", 404)
            if not path.is_file():
                raise ApiError("path must name a file.", 400)
            if path.stat().st_size > 1 << 30:
                raise ApiError("the file is larger than 1 GiB.", 413)
            size = path.stat().st_size
            luntu.stage_file(scope.project_dir, scope.namespace, path, relative)
            return {"key": relative, "name": path.name, "size": size, "source_path": str(path)}

        try:
            answer = await asyncio.to_thread(work)
        except OSError as exc:
            raise ApiError(f"cannot read the host path: {exc}", 400) from None
        return web.json_response(answer)

    # --- Luntu's pause during a backup that saves or replaces its volumes ---
    async def pause_state(self, request):
        return web.json_response(self.runtime.pause.poll())

    async def pause_ack(self, request):
        body = await _json_body(request)
        self.runtime.pause.acknowledge(*(value if isinstance(value, bool) else None
                                         for value in (body.get("paused"), body.get("read_only"))))
        return web.json_response({"ok": True})

    async def restore_status(self, request):
        """What the sign-in gate shows while a restore runs: the title and progress, and nothing else."""
        return web.json_response(self.runtime.pause.status())

    # --- Typed commands and activity ---
    async def preview_command(self, request):
        account = request["account"]
        body = await _json_body(request)
        kind = body.get("type")
        if not isinstance(kind, str) or kind not in commands.COMMANDS:
            raise ApiError("Unknown command.", 400)
        definition = commands.COMMANDS[kind]
        if definition.permission not in account["permissions"]:
            raise ApiError(f'This account lacks the permission "{definition.permission}".', 403)

        def work():
            view = self.runtime.view()
            normalized = commands.normalize(kind, {**body, "_account": account["id"],
                                                   "_permissions": list(account["permissions"])}, view)
            return commands.preview_result(kind, normalized, view)

        try:
            preview = await asyncio.to_thread(work)
        except commands.CommandError as exc:
            raise ApiError(str(exc), 409) from None
        return web.json_response(preview)

    async def start_command(self, request):
        account = request["account"]
        body = await _json_body(request)
        kind = body.get("type")
        if not isinstance(kind, str) or kind not in commands.COMMANDS:
            raise ApiError("Unknown command.", 400)
        definition = commands.COMMANDS[kind]
        denial = f'This account lacks the permission "{definition.permission}".'
        if definition.permission not in account["permissions"]:
            self._refused(account, kind, body, denial)
            raise ApiError(denial, 403)

        def work():
            view = self.runtime.view()
            normalized = commands.normalize(kind, {**body, "_account": account["id"],
                                                   "_permissions": list(account["permissions"])}, view)
            preview = commands.preview_result(kind, normalized, view)
            return normalized, preview

        try:
            normalized, preview = await asyncio.to_thread(work)
        except commands.CommandError as exc:
            self._refused(account, kind, body, str(exc))
            raise ApiError(str(exc), 409) from None
        title = preview["title"]
        if title.endswith("?"):
            title = title[:-1]
        self.start()
        with self.lock:
            # One backup command at a time: a second one waits for the page to show the first one's end.
            if kind.startswith("backup.") and any(row["type"].startswith("backup.") for row in self.store.active_commands()):
                self._refused(account, kind, body, "Another export command is running.")
                raise ApiError("Another export command is running.", 409)
            row = self.store.add_command(account["name"], kind, normalized, title, preview["docker"], "queued")
        self._queue.put(row["id"])
        return web.json_response({"id": str(row["id"]), "title": title, "status": "queued"}, status=202)

    async def list_commands(self, request):
        self._require(request["account"], "s.view")
        try:
            limit = int(request.query.get("limit", "100"))
        except ValueError:
            limit = 100
        limit = max(1, limit)
        before = None
        if raw := request.query.get("before"):
            try:
                before = int(raw)
            except ValueError:
                before = None
        with self.lock:
            rows = self.store.commands(limit, before)
        return web.json_response([self._entry(row) for row in rows])

    async def audit(self, request):
        self._require(request["account"], "s.view")
        raw = request.query.get("limit", "200")
        try:
            limit = int(raw)
        except (TypeError, ValueError):
            raise ApiError("limit must be a whole number between 1 and 500.", 400) from None
        if not 1 <= limit <= 500:
            raise ApiError("limit must be a whole number between 1 and 500.", 400)
        with self.lock:
            events = self.store.audit_events(limit)
        if not accounts.sees_unknown_names(request["account"]):
            events = accounts.redact_sign_ins(events)
        return web.json_response(events)

    # --- Research of every account (Issue 33) ---
    async def research_owners(self, request):
        """The names of the accounts whose research `r.all` lists, by ID."""
        self._require(request["account"], "r.all")
        with self.lock:
            rows = self.store.accounts()
        return web.json_response({row["id"]: row["name"] for row in rows})

    async def research_on_behalf(self, request):
        """Luntu records a change that an account made to another account's research."""
        actor_account = request["account"]
        self._require(actor_account, "r.all.write")
        body = await _json_body(request)
        owner, action, item = body.get("owner"), body.get("action"), body.get("item")
        if (not isinstance(owner, str) or not accounts.NAME.fullmatch(owner) or owner == actor_account["id"]
                or not isinstance(action, str) or not 0 < len(action) <= 200
                or not (item is None or isinstance(item, str) and 0 < len(item) <= 80)):
            raise ApiError("owner, action and item are malformed.", 400)
        self._audit("research.on-behalf", actor_account["id"], id=owner, action=action,
                    **({"item": item} if item else {}))
        return web.json_response({"ok": True})

    async def command_detail(self, request):
        account = request["account"]
        identifier = request.match_info["id"]
        try:
            number = int(identifier)
        except ValueError:
            raise ApiError("No such command.", 404) from None
        with self.lock:
            row = self.store.command(number)
        if row is None:
            raise ApiError("No such command.", 404)
        if "s.view" not in account["permissions"] and row["account"] not in (account["name"], account["id"]):
            raise ApiError('This account lacks the permission "s.view".', 403)
        return web.json_response(self._entry(row))


def make_app(guard: Guard) -> web.Application:
    @web.middleware
    async def middleware(request, handler):
        try:
            guard.authenticate(request)
            return await handler(request)
        except ApiError as exc:
            return web.json_response({"error": exc.message}, status=exc.status)
        except commands.CommandError as exc:
            return web.json_response({"error": str(exc)}, status=409)
        except AccountError as exc:
            return web.json_response({"error": str(exc)}, status=409)
        except EngineError as exc:
            return web.json_response({"error": str(exc)}, status=502)
        except config.ConfigError as exc:
            return web.json_response({"error": str(exc)}, status=409)
        except storage.StoreError as exc:
            return web.json_response({"error": str(exc)}, status=500)
        except luntu.LuntuError as exc:
            return web.json_response({"error": str(exc)}, status=502)
        except web.HTTPException as exc:
            message = "Not found." if exc.status == 404 else (exc.reason or "Request failed.")
            return web.json_response({"error": message}, status=exc.status)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            LOG.exception("guard request failed")
            return web.json_response({"error": str(exc) or "Internal error."}, status=500)

    app = web.Application(middlewares=[middleware], client_max_size=1 << 20)
    app.router.add_get("/health", guard.health)
    app.router.add_post("/auth/sign-in", guard.auth_sign_in)
    app.router.add_get("/auth/accounts/{id}", guard.auth_account)
    app.router.add_post("/auth/password", guard.change_password)
    app.router.add_post("/auth/secrets/derive", guard.derive_export_password)
    app.router.add_post("/auth/backups/{id}/unlock", guard.unlock_backup)
    app.router.add_get("/system/backups/locks", guard.backup_locks)
    app.router.add_post("/auth/backups/password", guard.keep_export_password)
    # Answers with a password go to the gate, never through Luntu.
    app.router.add_post("/auth/accounts", guard.create_account)
    app.router.add_post("/auth/accounts/{id}/password", guard.renew_password)
    app.router.add_post("/auth/secrets/seal", guard.seal_secrets)
    app.router.add_post("/auth/secrets/{id}/show", guard.show_secret)
    app.router.add_get("/me", guard.me)
    app.router.add_get("/permissions", guard.permissions)
    app.router.add_get("/accounts", guard.list_accounts)
    app.router.add_post("/accounts/{id}", guard.update_account)
    app.router.add_delete("/accounts/{id}", guard.delete_account)
    app.router.add_get("/system/summary", guard.summary)
    app.router.add_get("/system/overview", guard.overview)
    app.router.add_get("/system/config", guard.configuration)
    app.router.add_get("/system/config/file", guard.config_file)
    app.router.add_post("/system/config/check", guard.config_check)
    app.router.add_get("/system/images", guard.images)
    app.router.add_get("/system/images/leftovers", guard.image_leftovers)
    app.router.add_post("/system/images/digest", guard.image_digest)
    app.router.add_post("/system/images/pins/keep", guard.keep_pins)
    app.router.add_get("/system/volumes", guard.volumes)
    app.router.add_get("/system/secrets", guard.secrets)
    app.router.add_get("/system/models", guard.models)
    app.router.add_get("/system/exports", guard.exports)
    app.router.add_get("/system/backups", guard.backups)
    app.router.add_get("/system/backups/parts", guard.backup_parts)
    app.router.add_get("/system/backups/inspect", guard.backup_inspect)
    app.router.add_get("/system/audit", guard.audit)
    app.router.add_get("/research/owners", guard.research_owners)
    app.router.add_post("/research/on-behalf", guard.research_on_behalf)
    app.router.add_post("/host/file", guard.host_file)
    app.router.add_get("/pause", guard.pause_state)
    app.router.add_post("/pause/ack", guard.pause_ack)
    app.router.add_get("/auth/restore-status", guard.restore_status)
    app.router.add_post("/system/commands/preview", guard.preview_command)
    app.router.add_post("/system/commands", guard.start_command)
    app.router.add_get("/system/commands", guard.list_commands)
    app.router.add_get("/system/commands/{id}", guard.command_detail)

    async def startup(_app):
        guard.start()

    async def shutdown(_app):
        # A running restore puts the replaced data back.
        interrupts.request()

    async def cleanup(_app):
        guard.close()
        interrupts.resume()

    app.on_shutdown.append(shutdown)
    app.on_startup.append(startup)
    app.on_cleanup.append(cleanup)
    return app


def main() -> int:
    os.umask(0o002)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    raw = os.environ.get(luntu.ARGUMENTS, "[]")
    try:
        arguments = json.loads(raw)
    except ValueError as exc:
        print(f"LOAF_GUARD_ARGUMENTS is not JSON: {exc}", file=sys.stderr)
        return 2
    if not isinstance(arguments, list) or not all(isinstance(item, str) for item in arguments):
        print("LOAF_GUARD_ARGUMENTS must be a JSON list of strings.", file=sys.stderr)
        return 2
    try:
        port = int(os.environ.get(PORT_ENV, str(DEFAULT_PORT)))
    except ValueError:
        print(f"{PORT_ENV} must be a port number.", file=sys.stderr)
        return 2
    database = os.environ.get(storage.ENVIRONMENT, storage.DATABASE)
    engine = Engine()
    database_store = storage.Store(database)
    try:
        runtime = commands.Runtime(arguments, database_store, engine)
        guard = Guard(runtime)
        web.run_app(make_app(guard), host="0.0.0.0", port=port, access_log=None, print=None)
    finally:
        database_store.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
