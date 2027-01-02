# tests/test_guard.py - HTTP contract of the command guard over a temporary settings database and a scripted Engine.
"""The guard runs in-process against aiohttp's TestServer. Its Docker questions use a fake Engine and mutating
commands either use config.save (only the store and settings copy) or a patched loaf planner, so no Docker daemon or
container is needed."""

import asyncio
import json
import importlib.util
import sqlite3
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from loaf import accounts, actor, commands, interrupts, luntu, services, store, system, transfer
from loaf.testgroups import optional
from tests import stock_defaults

HAS_AIOHTTP = importlib.util.find_spec("aiohttp") is not None
if HAS_AIOHTTP:
    from aiohttp.test_utils import TestClient, TestServer
    from loaf import guard

GATE_KEY = "gate-secret"
GUARD_KEY = "guard-secret"
ACTOR_KEY = "actor-secret"
PROJECT_LABEL = "com.docker.compose.project"
PASSWORDS = {
    "admin": "admin-pass-123",
    "operator": "operator-pass-123",
    "viewer": "viewer-pass-123",
    "researcher": "researcher-pass-123",
    "manager": "manager-pass-123",
    "nobody": "nobody-pass-123",
}
PERMISSIONS = {
    "admin": list(accounts.ALL),
    "operator": ["s.view", "s.services", "s.mode", "s.images", "s.config"],
    "viewer": ["r.all", "s.view"],
    "researcher": ["r.view", "r.run", "r.publish", "m.download"],
    "manager": ["s.view", "x.users", "r.view"],
    "nobody": [],
}


class FakeEngine:
    def __init__(self):
        self.containers_data = []
        self.images_data = {}
        self.volumes_data = []
        self.dangling_data = []
        self.cache_data = []
        self.all_images_data = []
        self.layers_data = {}
        self.digest_value = "sha256:" + "cd" * 32
        self.forgotten = 0

    def containers(self):
        return list(self.containers_data)

    def image(self, name):
        return self.images_data.get(name)

    def dangling_images(self, project):
        return list(self.dangling_data)

    def all_images(self):
        return list(self.all_images_data)

    def layers(self, identifier):
        return dict(self.layers_data.get(identifier, {}))

    def volumes(self):
        return list(self.volumes_data)

    def build_cache(self):
        return list(self.cache_data)

    def digest(self, reference):
        return self.digest_value

    def forget(self):
        self.forgotten += 1


def volume(key, project="loaf", size=123):
    name = f"{project}-{key}"
    return {"Name": name, "Labels": {PROJECT_LABEL: project}, "CreatedAt": "2026-12-19T00:00:00.000000000Z",
            "Driver": "local", "Mountpoint": f"/var/lib/docker/volumes/{name}/_data", "UsageData": {"Size": size}}


@unittest.skipUnless(HAS_AIOHTTP, "Install aiohttp (the loaf/luntu image has it) to run the guard tests.")
class GuardHttpTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(stock_defaults())
        self.temp = tempfile.TemporaryDirectory(prefix="loaf-guard-")
        self.project = Path(self.temp.name) / "project"
        self.project.mkdir()
        self.engine = FakeEngine()
        self.engine.volumes_data = [volume("chats")]
        # Luntu's volume: the guard sees settings/ and its own keys, the helper container every folder of secrets/.
        self.root = Path(self.temp.name) / "luntu"
        (self.root / "settings").mkdir(parents=True)
        self.store = store.Store(str(self.root / "settings/loaf.db"))
        self.addCleanup(self.store.close)
        self.store.set_secrets({guard.GATE_KEY: GATE_KEY, guard.GUARD_KEY: GUARD_KEY,
                                guard.ACTOR_KEY: ACTOR_KEY})
        for name, permissions in PERMISSIONS.items():
            self.store.add_account(name, accounts.hash_password(PASSWORDS[name], n=1024), permissions)
        self.runtime = commands.Runtime(["--project-dir", str(self.project), "--namespace="], self.store, self.engine)
        self.guard = guard.Guard(self.runtime, self.root / "secrets/guard")
        self.store.write_files(luntu.SECRET_FILES)
        self.enterContext(mock.patch.object(luntu, "file_store", side_effect=lambda *_: self.helper()))
        self.client = TestClient(TestServer(guard.make_app(self.guard)))
        await self.client.start_server()

    async def asyncTearDown(self):
        client = getattr(self, "client", None)
        if client is not None:
            await client.close()
        store_ = getattr(self, "store", None)
        if store_ is not None:
            store_.close()
        temp = getattr(self, "temp", None)
        if temp is not None:
            temp.cleanup()

    # What the helper container does: the store with every folder of the volume, over a connection of its own.
    def helper(self):
        target = store.Store(self.root / "settings/loaf.db")
        self.addCleanup(target.close)
        return target

    def headers(self, account=None, key=GUARD_KEY):
        headers = {"Authorization": f"Bearer {key}"}
        if account is not None:
            found = self.store.account(account)
            headers["X-Loaf-Account"] = account
            headers[actor.ACTOR_HEADER] = actor.issue(
                ACTOR_KEY.encode("utf-8"), account, found["permissions"] if found is not None else [])
        return headers

    async def call(self, method, path, *, account="admin", key=GUARD_KEY, body=None, expect=200):
        response = await self.client.request(method, path, headers=self.headers(account, key),
                                             json=body if body is not None else None)
        if response.status != expect:
            self.fail(f"{method} {path}: expected {expect}, got {response.status}: {await response.text()}")
        if expect == 204:
            return None
        return await response.json()

    async def sign_in(self, name, password, expect=200):
        response = await self.client.post("/auth/sign-in", headers=self.headers(None, GATE_KEY),
                                          json={"name": name, "password": password})
        if response.status != expect:
            self.fail(f"sign-in {name}: expected {expect}, got {response.status}: {await response.text()}")
        return await response.json()

    async def wait_command(self, identifier, account="admin", timeout=5.0):
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while True:
            entry = await self.call("GET", f"/system/commands/{identifier}", account=account)
            if entry["status"] in ("done", "failed", "refused"):
                return entry
            if loop.time() > deadline:
                self.fail(f"command {identifier} stayed {entry['status']}")
            await asyncio.sleep(0.02)

    @optional("extended")
    async def test_health_gate_authentication_and_blocked_accounts(self):
        response = await self.client.get("/health")
        self.assertEqual(response.status, 200)
        self.assertEqual(await response.json(), {"ok": True})

        missing = await self.client.get("/me")
        self.assertEqual(missing.status, 401)
        self.assertIn("error", await missing.json())
        wrong = await self.client.get("/me", headers=self.headers("admin", "wrong"))
        self.assertEqual(wrong.status, 401)
        gate_on_app = await self.client.get("/me", headers=self.headers("admin", GATE_KEY))
        self.assertEqual(gate_on_app.status, 401)
        guard_on_gate = await self.client.post("/auth/sign-in", headers=self.headers(None, GUARD_KEY),
                                               json={"name": "admin", "password": PASSWORDS["admin"]})
        self.assertEqual(guard_on_gate.status, 401)

        account = await self.sign_in("admin", PASSWORDS["admin"])
        self.assertEqual(set(account), {"id", "name", "permissions", "blocked", "revision"})
        self.assertEqual((account["id"], account["name"], account["blocked"], account["revision"]),
                         ("admin", "admin", False, 1))
        self.assertEqual(set(account["permissions"]), set(accounts.ALL))
        await self.sign_in("admin", "wrong-password-123", expect=401)
        await self.sign_in("no-such-account", "whatever-123", expect=401)

        self.store.change_account("nobody", {"blocked": True})
        blocked_login = await self.sign_in("nobody", PASSWORDS["nobody"], expect=403)
        self.assertEqual(blocked_login["error"], "This account is blocked.")
        blocked_account = await self.call("GET", "/auth/accounts/nobody", key=GATE_KEY)
        self.assertEqual((blocked_account["blocked"], blocked_account["revision"]), (True, 2))
        blocked_me = await self.call("GET", "/me", account="nobody", expect=403)
        self.assertEqual(blocked_me["error"], "This account is blocked.")
        missing_account = await self.call("GET", "/auth/accounts/missing", key=GATE_KEY, expect=404)
        self.assertEqual(missing_account["error"], "No such account.")
        unknown_header = await self.call("GET", "/me", account="missing", expect=401)
        self.assertEqual(unknown_header["error"], "No such account.")
        not_found = await self.call("GET", "/does-not-exist", expect=404)
        self.assertEqual(not_found["error"], "Not found.")

    async def test_actor_tokens_are_required_bound_to_the_account_and_renewable(self):
        base = {"Authorization": f"Bearer {GUARD_KEY}", "X-Loaf-Account": "admin"}
        missing = await self.client.get("/me", headers=base)
        self.assertEqual(missing.status, 401)
        self.assertIn("actor token", (await missing.json())["error"].lower())

        forged = {**base, actor.ACTOR_HEADER: actor.issue(b"wrong-key", "admin", accounts.ALL)}
        self.assertEqual((await self.client.get("/me", headers=forged)).status, 401)

        viewer_token = actor.issue(ACTOR_KEY.encode("utf-8"), "viewer", ["s.view"])
        replayed = {**base, actor.ACTOR_HEADER: viewer_token}
        response = await self.client.get("/me", headers=replayed)
        self.assertEqual(response.status, 401)
        self.assertIn("match", (await response.json())["error"].lower())
        reverse = {"Authorization": f"Bearer {GUARD_KEY}", "X-Loaf-Account": "viewer",
                   actor.ACTOR_HEADER: actor.issue(ACTOR_KEY.encode("utf-8"), "admin", accounts.ALL)}
        self.assertEqual((await self.client.get("/me", headers=reverse)).status, 401)

        expired = {**base,
                   actor.ACTOR_HEADER: actor.issue(ACTOR_KEY.encode("utf-8"), "admin", accounts.ALL, now=0)}
        self.assertEqual((await self.client.get("/me", headers=expired)).status, 401)

        valid = await self.client.get("/me", headers={**base, actor.ACTOR_HEADER: actor.issue(
            ACTOR_KEY.encode("utf-8"), "admin", accounts.ALL)})
        self.assertEqual(valid.status, 200)
        self.assertEqual((await valid.json())["account"], "admin")

        # The pause endpoints keep using the guard key alone, without an account or actor token.
        pause = await self.client.get("/pause", headers={"Authorization": f"Bearer {GUARD_KEY}"})
        self.assertEqual(pause.status, 200)

        # A renewed actor key takes effect on the next request without a restart.
        self.store.renew_secret(guard.ACTOR_KEY, "renewed-actor-key", luntu.SECRET_FILES)
        self.assertEqual((await self.client.get("/me", headers=self.headers("admin"))).status, 401)
        renewed = {**base, actor.ACTOR_HEADER: actor.issue(b"renewed-actor-key", "admin", accounts.ALL)}
        self.assertEqual((await self.client.get("/me", headers=renewed)).status, 200)

    @optional("extended")
    async def test_new_image_pins_are_asked_of_image_keepers_and_kept_with_an_audit(self):
        self.store.save({"images.swift_image": "python:3.12-slim-bookworm", "images.swift_image_hash": "1a" * 32})
        admin = (await self.call("GET", "/me"))["pins"]
        self.assertEqual(([entry["field"] for entry in admin["offered"]], admin["ask"]), (["swift_image"], True))
        self.assertEqual(admin["offered"][0]["current"], "python:3.12-slim-bookworm@sha256:" + "1a" * 32)
        self.assertTrue((await self.call("GET", "/me", account="operator"))["pins"]["ask"])
        # Without s.images the pins are information only; without s.view they are not listed.
        viewer = (await self.call("GET", "/me", account="viewer"))["pins"]
        self.assertEqual((len(viewer["offered"]), viewer["ask"]), (1, False))
        self.assertEqual((await self.call("GET", "/me", account="researcher"))["pins"]["offered"], [])
        images = (await self.call("GET", "/system/images", account="viewer"))["images"]
        row = next(entry for entry in images if entry["id"] == "swift")
        self.assertEqual([(entry["field"], entry["state"]) for entry in row["pins"]], [("swift_image", "offered")])

        denied = await self.call("POST", "/system/images/pins/keep", account="viewer", body={}, expect=403)
        self.assertEqual(denied["error"], 'This account lacks the permission "s.images".')
        self.assertNotIn(store.PINS_DECLINED, self.store.facts())
        kept = await self.call("POST", "/system/images/pins/keep", account="operator", body={})
        self.assertEqual((kept["pins"]["offered"], kept["pins"]["ask"]), ([], False))
        shipped = next(entry["shipped"] for entry in admin["offered"])
        self.assertEqual(json.loads(self.store.facts()[store.PINS_DECLINED]), {"swift_image": shipped})
        event = next(entry for entry in self.store.audit_events() if entry["kind"] == "images.pins.keep")
        self.assertEqual(event["detail"]["pins"], {"swift_image": shipped})
        self.assertEqual((await self.call("GET", "/me"))["pins"]["offered"], [])

    @optional("extended")
    async def test_me_permissions_and_password(self):
        me = await self.call("GET", "/me")
        self.assertEqual(me, {"account": "admin", "name": "admin", "permissions": list(me["permissions"]),
                              "role": "Administrator",
                              "secrets": {"sealed": False, "account": "admin", "ask": True},
                              "pins": {"release": me["pins"]["release"], "offered": [], "ask": False}})
        self.assertEqual(set(me["permissions"]), set(accounts.ALL))
        viewer = await self.call("GET", "/me", account="viewer")
        self.assertEqual(viewer["role"], "Viewer")

        catalog = await self.call("GET", "/permissions", account="nobody")
        self.assertEqual(set(catalog), {"groups", "roles"})
        self.assertEqual(catalog["roles"][0]["name"], "Custom")
        self.assertIn("Research", [group["label"] for group in catalog["groups"]])

        self.store.set_secrets({accounts.FIRST_PASSWORD: "first-password-123"})
        wrong = await self.call("POST", "/auth/password", key=GATE_KEY,
                                body={"current": "wrong-password", "new": "new-pass-1234"}, expect=400)
        self.assertEqual(wrong["error"], "This is not the password of the Luntu account admin.")
        short = await self.call("POST", "/auth/password", key=GATE_KEY, body={"current": PASSWORDS["admin"], "new": "short"},
                                expect=400)
        self.assertEqual(short["error"], "A password has 12 to 256 characters.")
        # Luntu's own key does not reach it, and its old route is gone.
        await self.call("POST", "/auth/password", body={"current": PASSWORDS["admin"], "new": "x"}, expect=401)
        await self.call("POST", "/me/password", body={"current": PASSWORDS["admin"], "new": "x"}, expect=404)
        ok = await self.call("POST", "/auth/password", key=GATE_KEY, body={"current": PASSWORDS["admin"],
                                                           "new": "new-admin-pass-123"})
        self.assertEqual(ok, {"ok": True})
        await self.sign_in("admin", PASSWORDS["admin"], expect=401)
        account = await self.sign_in("admin", "new-admin-pass-123")
        self.assertEqual(account["revision"], 2)
        self.assertNotIn(accounts.FIRST_PASSWORD, self.store.secrets())

    @optional("extended")
    async def test_accounts_api_permissions_and_rules(self):
        listed = await self.call("GET", "/accounts", account="viewer")
        self.assertEqual({entry["id"] for entry in listed}, set(PERMISSIONS))
        admin_row = next(entry for entry in listed if entry["id"] == "admin")
        self.assertEqual((admin_row["role"], admin_row["me"], admin_row["last_admin"], admin_row["blocked"]),
                         ("Administrator", False, True, False))
        viewer_row = next(entry for entry in listed if entry["id"] == "viewer")
        self.assertTrue(viewer_row["me"])
        self.assertEqual(viewer_row["role"], "Viewer")
        for field in ("id", "name", "permissions", "role", "blocked", "created", "me", "last_admin"):
            self.assertIn(field, admin_row)
        denied = await self.call("GET", "/accounts", account="nobody", expect=403)
        self.assertEqual(denied["error"], 'This account lacks the permission "s.view".')
        denied = await self.call("POST", "/auth/accounts", key=GATE_KEY, account="viewer",
                                 body={"name": "alice", "permissions": []}, expect=403)
        self.assertEqual(denied["error"], 'This account lacks the permission "x.users".')

        bad_name = await self.call("POST", "/auth/accounts", key=GATE_KEY, account="manager",
                                   body={"name": "Alice", "permissions": []}, expect=400)
        self.assertIn("lower-case letters", bad_name["error"])
        too_much = await self.call("POST", "/auth/accounts", key=GATE_KEY, account="manager",
                                   body={"name": "alice", "permissions": ["s.view", "s.config"]}, expect=409)
        self.assertEqual(too_much["error"], "You can give only permissions that you have.")
        unknown = await self.call("POST", "/auth/accounts", key=GATE_KEY, account="manager",
                                  body={"name": "alice", "permissions": ["no.such"]}, expect=400)
        self.assertIn("Unknown permission", unknown["error"])
        missing_dependency = await self.call("POST", "/auth/accounts", key=GATE_KEY, account="admin",
                                             body={"name": "alice", "permissions": ["s.services"]}, expect=400)
        self.assertIn("needs", missing_dependency["error"])

        created = await self.call("POST", "/auth/accounts", key=GATE_KEY, account="manager",
                                  body={"name": "alice", "permissions": ["r.view"]}, expect=201)
        first_password = created["password"]
        self.assertTrue(first_password)
        self.assertEqual((created["id"], created["name"], created["role"], created["me"], created["last_admin"]),
                         ("alice", "alice", "Custom", False, False))
        duplicate = await self.call("POST", "/auth/accounts", key=GATE_KEY, account="manager",
                                    body={"name": "alice", "permissions": ["r.view"]}, expect=409)
        self.assertEqual(duplicate["error"], "The account alice exists already.")
        signed_in = await self.sign_in("alice", first_password)
        self.assertEqual((signed_in["id"], signed_in["permissions"]), ("alice", ["r.view"]))

        updated = await self.call("POST", "/accounts/alice", account="manager",
                                  body={"name": "alice-2", "permissions": ["r.view"]})
        self.assertEqual(updated["name"], "alice-2")
        blocked = await self.call("POST", "/accounts/alice", account="manager", body={"blocked": True})
        self.assertTrue(blocked["blocked"])
        account = await self.call("GET", "/auth/accounts/alice", key=GATE_KEY)
        self.assertEqual((account["blocked"], account["revision"]), (True, 2))
        unblocked = await self.call("POST", "/accounts/alice", account="manager", body={"blocked": False})
        self.assertFalse(unblocked["blocked"])
        invalid_blocked = await self.call("POST", "/accounts/alice", account="manager",
                                          body={"blocked": "yes"}, expect=400)
        self.assertIn("blocked", invalid_blocked["error"])
        duplicate_update = await self.call("POST", "/accounts/alice", account="manager",
                                           body={"name": "viewer"}, expect=409)
        self.assertEqual(duplicate_update["error"], "The account viewer exists already.")

        stronger_target = await self.call("POST", "/accounts/admin", account="manager",
                                          body={"name": "admin"}, expect=409)
        self.assertEqual(stronger_target["error"], "admin has permissions that you do not have.")
        stronger_grant = await self.call("POST", "/accounts/alice", account="manager",
                                         body={"permissions": ["s.view", "s.config"]}, expect=409)
        self.assertEqual(stronger_grant["error"], "You can give only permissions that you have.")

        renewed = await self.call("POST", "/auth/accounts/alice/password", key=GATE_KEY, account="manager")
        new_password = renewed["password"]
        self.assertTrue(new_password and new_password != first_password)
        await self.sign_in("alice-2", first_password, expect=401)
        self.assertEqual((await self.sign_in("alice-2", new_password))["revision"], 3)
        await self.call("POST", "/auth/accounts/admin/password", key=GATE_KEY, account="manager", expect=409)

        deleted = await self.call("DELETE", "/accounts/alice", account="manager")
        self.assertEqual(deleted, {"deleted": "alice"})
        await self.call("GET", "/auth/accounts/alice", key=GATE_KEY, expect=404)
        for method, path, body in (("POST", "/accounts/alice", {"name": "x"}),
                                   ("POST", "/auth/accounts/alice/password", None),
                                   ("DELETE", "/accounts/alice", None)):
            missing = await self.call(method, path, account="manager", body=body, expect=404,
                                      key=GATE_KEY if path.startswith("/auth/") else GUARD_KEY)
            self.assertEqual(missing["error"], "No such account.")

        last_delete = await self.call("DELETE", "/accounts/admin", expect=409)
        self.assertIn("last administrator", last_delete["error"])
        last_block = await self.call("POST", "/accounts/admin", body={"blocked": True}, expect=409)
        self.assertIn("last administrator", last_block["error"])
        last_demote = await self.call("POST", "/accounts/admin", body={"permissions": ["r.view"]}, expect=409)
        self.assertIn("last administrator", last_demote["error"])
        second = await self.call("POST", "/auth/accounts", key=GATE_KEY, body={"name": "second", "permissions": list(accounts.ALL)},
                                 expect=201)
        self.assertEqual(second["role"], "Administrator")
        await self.call("DELETE", "/accounts/admin")
        self.assertIsNone(self.store.account("admin"))

    @optional("extended")
    async def test_system_views_permissions_and_secrets(self):
        summary = await self.call("GET", "/system/summary", account="nobody")
        self.assertTrue(summary["guard"])
        self.assertIsNone(summary["command"])
        self.assertEqual((summary["online"], summary["mode"]), (True, "online"))
        for field in ("online", "mode", "chat", "insight", "research", "models", "command", "guard"):
            self.assertIn(field, summary)

        overview = await self.call("GET", "/system/overview", account="viewer")
        self.assertTrue(overview["online"])
        self.assertEqual({card["label"] for card in overview["cards"]},
                         {"Running", "Images", "Volumes", "Free disk"})
        self.assertTrue(overview["groups"])
        denied = await self.call("GET", "/system/overview", account="nobody", expect=403)
        self.assertEqual(denied["error"], 'This account lacks the permission "s.view".')

        config_view = await self.call("GET", "/system/config", account="viewer")
        self.assertTrue(config_view["sections"])
        self.assertIn("pending", config_view)
        denied = await self.call("POST", "/system/config/check", account="viewer",
                                 body={"changes": {"openwebui.port": "3001"}}, expect=403)
        self.assertEqual(denied["error"], 'This account lacks the permission "s.config".')
        checked = await self.call("POST", "/system/config/check", account="operator",
                                  body={"changes": {"openwebui.port": "3001"}})
        self.assertEqual(checked["errors"], {})
        self.assertIn("Open WebUI", checked["recreates"])
        invalid = await self.call("POST", "/system/config/check", account="operator",
                                  body={"changes": {"openwebui.port": "abc"}})
        self.assertIn("whole number", invalid["errors"]["openwebui.port"])
        malformed = await self.call("POST", "/system/config/check", account="operator",
                                    body={"changes": ["openwebui.port"]}, expect=400)
        self.assertIn("error", malformed)

        images = await self.call("GET", "/system/images", account="viewer")
        self.assertEqual(len(images["images"]), len(services.IMAGES))
        self.assertIn("online", images)
        denied = await self.call("GET", "/system/images", account="nobody", expect=403)
        self.assertEqual(denied["error"], 'This account lacks the permission "s.view".')
        leftovers = await self.call("GET", "/system/images/leftovers", account="viewer")
        self.assertEqual(leftovers, {"images": [], "images_freed": 0, "cache": [], "cache_freed": 0})
        denied = await self.call("GET", "/system/images/leftovers", account="nobody", expect=403)
        self.assertEqual(denied["error"], 'This account lacks the permission "s.view".')

        self.store.save({"online.enabled": "false"})
        offline = await self.call("POST", "/system/images/digest", account="operator",
                                  body={"reference": "ollama/ollama:0.80.0"}, expect=409)
        self.assertEqual(offline["error"], "loaf is offline: looking up a version needs the internet.")
        self.store.save({"online.enabled": "true"})
        digest = await self.call("POST", "/system/images/digest", account="operator",
                                 body={"reference": "ollama/ollama:0.80.0"})
        self.assertEqual(digest["reference"], "ollama/ollama:0.80.0@sha256:" + "cd" * 32)
        denied = await self.call("POST", "/system/images/digest", account="viewer",
                                 body={"reference": "ollama/ollama:0.80.0"}, expect=403)
        self.assertEqual(denied["error"], 'This account lacks the permission "s.images".')
        invalid = await self.call("POST", "/system/images/digest", account="operator",
                                  body={"reference": "with space"}, expect=400)
        self.assertIn("error", invalid)

        volumes = await self.call("GET", "/system/volumes", account="viewer")
        self.assertEqual(len(volumes), 1)
        self.assertEqual((volumes[0]["id"], volumes[0]["volume"], volumes[0]["delete"]),
                         ("chats", "loaf-chats", True))

        secrets = await self.call("GET", "/system/secrets", account="viewer")
        ids = {row["id"] for row in secrets}
        self.assertIn("luntu-guard-key", ids)
        self.assertTrue(next(row for row in secrets if row["id"] == "luntu-guard-key")["stored"])
        denied = await self.call("GET", "/system/secrets", account="nobody", expect=403)
        self.assertEqual(denied["error"], 'This account lacks the permission "s.view".')
        shown = await self.call("POST", "/auth/secrets/luntu-guard-key/show", account="admin", key=GATE_KEY)
        self.assertEqual(shown, {"value": GUARD_KEY})
        activity = await self.call("GET", "/system/commands?limit=5", account="admin")
        row = next(entry for entry in activity if entry["command"] == "secret.show luntu-guard-key")
        self.assertEqual((row["title"], row["status"], row["result"], row["docker"], row["account"]),
                         ("Show Luntu guard key", "done", "shown, value not recorded", [], "admin"))
        denied = await self.call("POST", "/auth/secrets/luntu-guard-key/show", account="viewer", key=GATE_KEY,
                                 expect=403)
        self.assertEqual(denied["error"], 'This account lacks the permission "x.secrets".')
        missing = await self.call("POST", "/auth/secrets/missing/show", account="admin", key=GATE_KEY, expect=404)
        self.assertEqual(missing["error"], "No such secret.")

        listed = self.runtime.view().default_models()
        missing = [model.ollama_name for model in listed.chat] + [model.name for model in listed.research]
        self.assertTrue(missing, "the shipped models.ini lists at least one default model")
        with mock.patch.object(system.View, "inventory", return_value={"chat": [], "research": []}):
            models = await self.call("GET", "/system/models", account="researcher")
            self.assertEqual(models["missing_defaults"], missing)
            self.assertTrue(models["online"])
            denied = await self.call("GET", "/system/models", account="nobody", expect=403)
            self.assertEqual(denied["error"], 'This account lacks the permission "s.view".')

        entries = [{"name": "tiny-pcb", "served": True, "export-manifest.json": {
            "quantization": "Q4_K_M", "template": "qwen2_5", "checkpoint": {"path": "luntu/researcher/p/r/checkpoint-4"},
            "gguf": {"sha256": "ab" * 32}},
            "chat-import.json": {"chat": "tiny-pcb:latest", "kept": False},
            "measurement": {"score": 0.75, "samples": 10, "dataset": {"name": "eval.jsonl"}}}]
        self.store.add_account("rv-only", accounts.hash_password("whatever-123", n=1024), ["r.view"])
        with mock.patch.object(commands.cli, "running_ollama", return_value=None), \
                mock.patch.object(guard.training, "outputs", return_value=entries), \
                mock.patch.object(guard.training, "datasets", return_value={"eval.jsonl": self.project / "eval.jsonl"}):
            self.assertEqual((await self.call("GET", "/system/exports", account="rv-only"))["exports"], [])
            exports = await self.call("GET", "/system/exports", account="researcher")
            self.assertEqual(exports["datasets"], ["eval.jsonl"])
            self.assertEqual(exports["exports"], [{
                "name": "tiny-pcb", "chat": "tiny-pcb:latest", "kept": False, "served": True,
                "checkpoint": "luntu/researcher/p/r/checkpoint-4", "quantization": "Q4_K_M", "template": "qwen2_5",
                "gguf_sha256": "ab" * 32,
                "measurement": {"score": 0.75, "samples": 10, "dataset": {"name": "eval.jsonl"}}}])
            self.assertEqual(len((await self.call("GET", "/system/exports", account="viewer"))["exports"]), 1)
            denied = await self.call("GET", "/system/exports", account="operator", expect=403)
            self.assertEqual(denied["error"], 'This account lacks the permission "r.publish".')
            denied = await self.call("GET", "/system/exports", account="nobody", expect=403)
            self.assertEqual(denied["error"], 'This account lacks the permission "r.publish".')

    @optional("extended")
    async def test_audit_trail_records_actions_without_secrets(self):
        await self.sign_in("admin", "wrong-password-123", expect=401)
        created = await self.call("POST", "/auth/accounts", key=GATE_KEY, account="manager",
                                  body={"name": "alice", "permissions": ["r.view"]}, expect=201)
        first_password = created["password"]
        updated = await self.call("POST", "/accounts/alice", account="manager",
                                  body={"name": "alice-2", "permissions": ["r.view", "s.view"]})
        self.assertEqual(updated["name"], "alice-2")
        renewed = await self.call("POST", "/auth/accounts/alice/password", key=GATE_KEY, account="manager")
        renewed_password = renewed["password"]
        deleted = await self.call("DELETE", "/accounts/alice", account="manager")
        self.assertEqual(deleted, {"deleted": "alice"})
        changed = await self.call("POST", "/auth/password", account="admin", key=GATE_KEY,
                                  body={"current": PASSWORDS["admin"], "new": "new-admin-pass-123"})
        self.assertEqual(changed, {"ok": True})

        events = await self.call("GET", "/system/audit", account="viewer")
        self.assertTrue(events)
        self.assertEqual([event["id"] for event in events],
                         sorted((event["id"] for event in events), reverse=True))
        for field in ("id", "time", "kind", "account", "detail"):
            self.assertIn(field, events[0])
        failed = [event for event in events if event["kind"] == "sign-in"
                  and event["detail"].get("result") == "failed"]
        self.assertTrue(any(event["detail"].get("name") == "admin" for event in failed))
        create = next(event for event in events if event["kind"] == "account.create")
        self.assertEqual((create["account"], create["detail"].get("id"), create["detail"].get("name"),
                          create["detail"].get("permissions")), ("manager", "alice", "alice", ["r.view"]))
        update = next(event for event in events if event["kind"] == "account.update")
        self.assertEqual(update["account"], "manager")
        self.assertEqual(update["detail"],
                         {"id": "alice", "name": "alice-2", "permissions": ["r.view", "s.view"]})
        renew_event = next(event for event in events if event["kind"] == "account.password")
        self.assertEqual((renew_event["account"], renew_event["detail"]),
                         ("manager", {"id": "alice", "name": "alice-2"}))
        delete_event = next(event for event in events if event["kind"] == "account.delete")
        self.assertEqual((delete_event["account"], delete_event["detail"]),
                         ("manager", {"id": "alice", "name": "alice-2"}))
        # Names as they were at the event, also for the account that is deleted now; an unknown sign-in name has none.
        self.assertEqual([(e["account_name"], e["target_name"]) for e in (create, update, renew_event, delete_event)],
                         [("manager", "alice"), ("manager", "alice-2"), ("manager", "alice-2"), ("manager", "alice-2")])
        change = next(event for event in events if event["kind"] == "password.change")
        self.assertEqual(change["account"], "admin")
        text = json.dumps(events)
        for value in (first_password, renewed_password, "new-admin-pass-123", PASSWORDS["admin"],
                      "wrong-password-123", "scrypt$", GUARD_KEY, GATE_KEY, ACTOR_KEY):
            self.assertNotIn(value, text)

        limited = await self.call("GET", "/system/audit?limit=2", account="viewer")
        self.assertEqual([event["id"] for event in limited], [event["id"] for event in events[:2]])
        for bad in ("0", "501", "abc", "-1"):
            answer = await self.call("GET", f"/system/audit?limit={bad}", account="viewer", expect=400)
            self.assertIn("limit", answer["error"])
        denied = await self.call("GET", "/system/audit", account="nobody", expect=403)
        self.assertEqual(denied["error"], 'This account lacks the permission "s.view".')
        await self.sign_in("nobody-here", "wrong-password-123", expect=401)
        # Issue 34: only admin sees a typed name that matched no account; the others see it redacted. Known names stay.
        unknown = (await self.call("GET", "/system/audit?limit=1", account="admin"))[0]
        self.assertEqual((unknown["account"], unknown["account_name"], unknown["target_name"], unknown["detail"]["name"]),
                         (None, None, None, "nobody-here"))
        self.assertNotIn("redacted", unknown)
        for viewer in ("viewer", "manager"):
            hidden = await self.call("GET", "/system/audit", account=viewer)
            self.assertEqual((hidden[0]["account"], hidden[0]["detail"]["name"], hidden[0]["redacted"],
                              hidden[0]["detail"]["result"]), (None, None, True, "failed"))
            self.assertNotIn("nobody-here", json.dumps(hidden))
            self.assertTrue(any(e["kind"] == "sign-in" and e["detail"].get("name") == "admin" and not e.get("redacted")
                                for e in hidden))
        # Stored as typed, in the detail only: redacted on read.
        self.assertEqual((self.store.audit_events(1)[0]["account"], self.store.audit_events(1)[0]["detail"]["name"]),
                         (None, "nobody-here"))
        # The old name of a renamed account equals its ID but matches no account name: it names no account either.
        self.store.change_account("operator", {"name": "op2"})
        await self.sign_in("operator", "wrong-password-123", expect=401)
        stored = self.store.audit_events(1)[0]
        self.assertEqual((stored["account"], stored["account_name"], stored["detail"]["name"]), (None, None, "operator"))
        hidden = (await self.call("GET", "/system/audit?limit=1", account="viewer"))[0]
        self.assertEqual((hidden["account"], hidden["detail"]["name"], hidden["redacted"]), (None, None, True))
        # Events recorded before this fix name the typed text as account: they are redacted alike.
        self.store.add_audit("sign-in", "typed-secret", {"name": "typed-secret", "result": "failed"})
        hidden = (await self.call("GET", "/system/audit?limit=1", account="viewer"))[0]
        self.assertNotIn("typed-secret", json.dumps(hidden))

    # Issue 33: the names of research owners for r.all, and the record of a change of another account's research.
    async def test_research_owners_and_changes_for_another_account(self):
        owners = await self.call("GET", "/research/owners", account="viewer")
        self.assertEqual(owners["researcher"], "researcher")
        denied = await self.call("GET", "/research/owners", account="researcher", expect=403)
        self.assertIn("r.all", denied["error"])
        before = len(self.store.audit_events())
        body = {"owner": "researcher", "action": "PATCH /api/runs/r1", "item": "r1"}
        for account in ("viewer", "researcher"):
            await self.call("POST", "/research/on-behalf", account=account, body=body, expect=403)
        for bad in ({**body, "owner": "admin"}, {**body, "owner": "Bad Name"}, {**body, "action": ""},
                    {**body, "item": "x" * 81}, {"owner": "researcher"}):
            await self.call("POST", "/research/on-behalf", account="admin", body=bad, expect=400)
        self.assertEqual(len(self.store.audit_events()), before)
        self.assertEqual(await self.call("POST", "/research/on-behalf", account="admin", body=body), {"ok": True})
        event = self.store.audit_events(1)[0]
        self.assertEqual((event["kind"], event["account"], event["account_name"], event["target_name"], event["detail"]),
                         ("research.on-behalf", "admin", "admin", "researcher",
                          {"id": "researcher", "action": "PATCH /api/runs/r1", "item": "r1"}))

    def test_a_database_without_names_in_its_audit_trail_gets_them(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "loaf.db"
            before = sqlite3.connect(path)
            before.execute("CREATE TABLE audit (id INTEGER PRIMARY KEY AUTOINCREMENT, time TEXT NOT NULL, kind TEXT NOT NULL, "
                           "account TEXT, detail TEXT NOT NULL DEFAULT '{}')")
            before.execute("INSERT INTO audit (time, kind, account) VALUES ('2026-12-01T00:00:00Z', 'sign-in', 'eva')")
            before.commit()
            before.close()
            database = store.Store(path)
            self.addCleanup(database.close)
            database.add_audit("account.delete", "gone", {"id": "gone", "name": "maria"})
            self.assertEqual([(e["account_name"], e["target_name"]) for e in database.audit_events()],
                             [("maria", "maria"), (None, None)])

    async def test_command_preview_refusals_are_logged(self):
        preview = await self.call("POST", "/system/commands/preview", account="operator",
                                  body={"type": "service.stop", "service": "telemetry"})
        self.assertEqual(preview, {
            "title": "Stop Telemetry collector?",
            "text": "Its data stays. Its container is removed; you can start it again here.",
            "docker": ["docker compose rm --stop --force insight-telemetry"], "verb": "Stop", "danger": True,
            "reconnects": False,
        })
        mode = await self.call("POST", "/system/commands/preview", account="operator",
                               body={"type": "mode.set", "online": True})
        self.assertEqual((mode["title"], mode["verb"], mode["danger"], mode["reconnects"]),
                         ("Put loaf online?", "Go online", False, False))
        unknown = await self.call("POST", "/system/commands/preview", account="operator",
                                  body={"type": "shell.exec"}, expect=400)
        self.assertEqual(unknown["error"], "Unknown command.")
        malformed = await self.call("POST", "/system/commands/preview", account="operator",
                                    body=[1, 2], expect=400)
        self.assertIn("error", malformed)
        stop = await self.call("POST", "/system/commands/preview", account="operator",
                               body={"type": "service.stop", "service": "luntu"})
        self.assertEqual((stop["title"], stop["stops_luntu"], stop["danger"]), ("Stop Luntu?", True, True))
        self.assertIn("run luntu", stop["restart"])
        denied = await self.call("POST", "/system/commands/preview", account="viewer",
                                 body={"type": "service.stop", "service": "telemetry"}, expect=403)
        self.assertEqual(denied["error"], 'This account lacks the permission "s.services".')

        invalid = await self.call("POST", "/system/commands", account="operator",
                                  body={"type": "service.stop", "service": "nope"}, expect=409)
        self.assertEqual(invalid["error"], "Unknown service.")
        denied = await self.call("POST", "/system/commands", account="viewer",
                                 body={"type": "service.stop", "service": "telemetry"}, expect=403)
        self.assertEqual(denied["error"], 'This account lacks the permission "s.services".')
        await self.call("POST", "/system/commands", account="operator", body={"type": "nope"}, expect=400)

        activity = await self.call("GET", "/system/commands?limit=10", account="operator")
        self.assertEqual(len(activity), 2)
        validation = next(entry for entry in activity if entry["account"] == "operator")
        self.assertEqual((validation["command"], validation["title"], validation["status"], validation["result"],
                          validation["account"]),
                         ("service.stop nope", "service.stop", "refused", "Unknown service.", "operator"))
        permission = next(entry for entry in activity if entry["account"] == "viewer")
        self.assertEqual((permission["command"], permission["title"], permission["status"]),
                         ("service.stop telemetry", "service.stop", "refused"))
        self.assertEqual(permission["result"], 'This account lacks the permission "s.services".')
        self.assertEqual(permission["docker"], [])

    async def test_command_queue_runs_one_worker_and_updates_summary_and_activity(self):
        entered = threading.Event()
        release = threading.Event()
        calls = []

        def fake_stop(args, scope, compose, names, *, remove_containers):
            calls.append((list(names), remove_containers))
            entered.set()
            release.wait(5)
            if commands.cli.command_listener is not None:
                commands.cli.command_listener("docker compose rm --stop --force insight-telemetry")
            print("Stop the Telemetry collector")
            return 0

        try:
            with mock.patch.object(commands.cli, "stop_command", fake_stop):
                started = await self.call("POST", "/system/commands", account="operator",
                                          body={"type": "service.stop", "service": "telemetry"}, expect=202)
                self.assertEqual((started["status"], started["title"]), ("queued", "Stop Telemetry collector"))
                self.assertTrue(await asyncio.to_thread(entered.wait, 5))

                loop = asyncio.get_running_loop()
                deadline = loop.time() + 5
                summary = None
                while True:
                    summary = await self.call("GET", "/system/summary", account="nobody")
                    if summary["command"] is not None and summary["command"]["status"] == "running":
                        break
                    if loop.time() > deadline:
                        self.fail(f"summary never showed the running command: {summary}")
                    await asyncio.sleep(0.02)
                state = summary["command"]
                self.assertEqual((state["id"], state["title"], state["status"], state["waiting"]),
                                 (started["id"], "Stop Telemetry collector", "running", 0))
                self.assertEqual(state["progress"], "Stopping Telemetry collector")
                release.set()

                entry = await self.wait_command(started["id"], account="operator")
                self.assertEqual(entry["status"], "done")
                self.assertEqual(entry["title"], "Stop Telemetry collector")
                self.assertEqual(entry["command"], "service.stop telemetry")
                self.assertEqual(entry["type"], "service.stop")
                self.assertEqual(entry["docker"], ["docker compose rm --stop --force insight-telemetry"])
                self.assertTrue(entry["result"].startswith("done in "))
                # The output repeats neither the Docker commands nor the result, which the entry holds on their own.
                self.assertEqual(entry["log"], "Stop the Telemetry collector")
                self.assertIsNone(entry["progress"])
                self.assertIsNotNone(entry["finished"])
                self.assertEqual(calls, [(["telemetry"], True)])
                after = await self.call("GET", "/system/summary", account="nobody")
                self.assertIsNone(after["command"])
        finally:
            release.set()

        saved = await self.call("POST", "/system/commands", account="admin",
                                body={"type": "config.save", "changes": {"openwebui.port": "3001"}}, expect=202)
        entry = await self.wait_command(saved["id"], account="admin")
        self.assertEqual(entry["status"], "done")
        self.assertEqual(entry["command"], "config.save")
        self.assertEqual(entry["docker"], [])
        self.assertEqual(entry["log"], "")
        self.assertEqual(self.store.settings()["openwebui.port"], "3001")

    # A download of Luntu's Datasets page goes through the guard, which checks the account and the entry itself and
    # records the delete in Activity (CTL-10: m.edit, as for models).
    async def test_a_dataset_download_is_deleted_by_the_guard_and_recorded(self):
        found, removed = {"o--n"}, []
        with mock.patch.object(commands.training, "download_exists", side_effect=lambda _p, _n, name: name in found), \
                mock.patch.object(commands.training, "remove_download",
                                  side_effect=lambda _p, namespace, name: removed.append((namespace, name))):
            denied = await self.call("POST", "/system/commands", account="researcher",
                                     body={"type": "dataset.delete", "entry": "o--n"}, expect=403)
            self.assertEqual(denied["error"], 'This account lacks the permission "m.edit".')
            for entry in ("../x", ".hidden", "a/b", "", 5, None, "missing"):
                refused = await self.call("POST", "/system/commands", account="admin",
                                          body={"type": "dataset.delete", "entry": entry}, expect=409)
                self.assertIn("download", refused["error"])
            self.assertEqual(removed, [])
            preview = await self.call("POST", "/system/commands/preview", account="admin",
                                      body={"type": "dataset.delete", "entry": "o--n"})
            self.assertEqual((preview["title"], preview["verb"], preview["danger"]), ("Delete the download o--n?", "Delete", True))
            started = await self.call("POST", "/system/commands", account="admin",
                                      body={"type": "dataset.delete", "entry": "o--n"}, expect=202)
            entry = await self.wait_command(started["id"])
        self.assertEqual(removed, [("loaf", "o--n")])
        self.assertEqual((entry["status"], entry["command"], entry["title"], entry["account"]),
                         ("done", "dataset.delete o--n", "Delete the download o--n", "admin"))
        activity = await self.call("GET", "/system/commands?limit=20", account="admin")
        rows = [(row["account"], row["command"], row["status"]) for row in activity if row["command"].startswith("dataset.delete")]
        self.assertIn(("researcher", "dataset.delete o--n", "refused"), rows)
        self.assertIn(("admin", "dataset.delete missing", "refused"), rows)
        self.assertEqual(rows[0], ("admin", "dataset.delete o--n", "done"))

    async def test_a_failed_dataset_download_delete_is_recorded(self):
        def fail(*_args, **_options):
            raise commands.training.TrainingError("Deleting the download o--n failed with exit status 1.\nrm: Permission denied")

        with mock.patch.object(commands.training, "download_exists", return_value=True), \
                mock.patch.object(commands.training, "remove_download", side_effect=fail):
            started = await self.call("POST", "/system/commands", account="admin",
                                      body={"type": "dataset.delete", "entry": "o--n"}, expect=202)
            entry = await self.wait_command(started["id"])
        self.assertEqual(entry["status"], "failed")
        self.assertIn("Permission denied", entry["result"])

    async def test_a_failed_docker_command_points_to_its_output(self):
        def fail(*_):
            print("no space left on device")
            raise subprocess.CalledProcessError(1, ["docker", "run", "--rm", "helper"])

        with mock.patch.object(commands, "run", fail):
            started = await self.call("POST", "/system/commands", account="operator",
                                      body={"type": "service.stop", "service": "telemetry"}, expect=202)
            entry = await self.wait_command(started["id"], account="operator")
        self.assertEqual((entry["status"], entry["result"], entry["log"]),
                         ("failed", "A Docker command failed (exit 1). See the output.", "no space left on device"))

    # RST-6: the stop of the guard's container interrupts a restore, waits for its way back and starts nothing again.
    async def test_the_stop_of_the_guard_ends_a_command_after_its_way_back(self):
        entered, back = threading.Event(), []

        def restore(*_):
            entered.set()
            try:
                for _ in range(1000):
                    interrupts.check()
                    time.sleep(0.01)
            finally:
                time.sleep(0.2)
                back.append(interrupts.requested())

        with mock.patch.object(commands, "run", restore):
            started = await self.call("POST", "/system/commands", account="operator",
                                      body={"type": "service.stop", "service": "telemetry"}, expect=202)
            self.assertTrue(await asyncio.to_thread(entered.wait, 5))
            await self.client.close()
        self.assertEqual(back, [True])
        entry = self.store.command(int(started["id"]))
        self.assertEqual(entry["status"], "failed")
        self.assertIn("Luntu was stopped", entry["result"])
        self.assertFalse(interrupts.requested())

    async def test_a_start_of_the_guard_undoes_an_interrupted_restore_first(self):
        self.assertTrue(self.guard._recovered.wait(10))  # its own thread checks too
        with mock.patch.object(transfer, "recover_import") as recover:
            self.guard._undo_interrupted_restore()
            recover.assert_not_called()
            self.assertEqual(self.store.commands(), [])
            scope = self.runtime.scope()
            note = transfer.import_note(scope.project_dir, scope.namespace)
            note.parent.mkdir(parents=True, exist_ok=True)
            note.write_text("{}")
            self.guard._undo_interrupted_restore()
            recover.side_effect = transfer.TransferError("in use")
            self.guard._undo_interrupted_restore()
        self.assertEqual(recover.call_count, 2)
        self.assertEqual([(row["title"], row["status"]) for row in self.store.commands()],
                         [("Undo an interrupted restore", "failed"), ("Undo an interrupted restore", "done")])
        self.assertEqual(self.store.commands()[0]["result"], "in use")

    async def test_luntu_stops_its_guard_only_after_the_activity_entry_is_done(self):
        order = []
        compose = mock.Mock()
        self.runtime._compose_factory = lambda runtime, scope: compose
        compose.execute.side_effect = lambda step: order.append(("guard stop", self.store.command(1)["status"]))
        with mock.patch.object(commands.cli, "execute_plan", lambda *args, **kwargs: order.append(("first stop", None))):
            started = await self.call("POST", "/system/commands", account="operator",
                                      body={"type": "service.stop", "service": "luntu"}, expect=202)
            entry = await self.wait_command(started["id"], account="operator")
            for _ in range(100):
                if len(order) == 2:
                    break
                await asyncio.sleep(0.02)
        self.assertEqual(entry["status"], "done")
        self.assertEqual(entry["docker"], ["docker compose stop luntu-guard"])
        self.assertEqual(order, [("first stop", None), ("guard stop", "done")])
        # A restart of the guard leaves no entry that still runs.
        self.guard._recover()
        self.assertEqual(self.store.active_commands(), [])

    async def test_activity_list_before_detail_and_ownership(self):
        older = self.store.add_command("admin", "service.stop", {"service": "telemetry"},
                                       "Stop Telemetry collector", ["docker compose stop insight-telemetry"], "done",
                                       "done in 1 s")
        newer = self.store.add_command("nobody", "service.stop", {"service": "webui"}, "Stop Open WebUI",
                                       ["docker compose stop open-webui"], "done", "done in 1 s")

        page = await self.call("GET", "/system/commands?limit=1", account="viewer")
        self.assertEqual([entry["id"] for entry in page], [str(newer["id"])])
        for field in ("id", "time", "account", "type", "command", "title", "docker", "status", "result", "finished",
                      "log", "progress"):
            self.assertIn(field, page[0])
        self.assertEqual((page[0]["command"], page[0]["status"], page[0]["finished"] is not None),
                         ("service.stop webui", "done", True))
        older_page = await self.call("GET", f"/system/commands?limit=1&before={newer['id']}", account="viewer")
        self.assertEqual([entry["id"] for entry in older_page], [str(older["id"])])
        self.assertEqual((await self.call("GET", f"/system/commands/{older['id']}", account="viewer"))["command"],
                         "service.stop telemetry")
        own = await self.call("GET", f"/system/commands/{newer['id']}", account="nobody")
        self.assertEqual(own["id"], str(newer["id"]))
        denied = await self.call("GET", f"/system/commands/{older['id']}", account="nobody", expect=403)
        self.assertEqual(denied["error"], 'This account lacks the permission "s.view".')
        denied = await self.call("GET", "/system/commands", account="nobody", expect=403)
        self.assertEqual(denied["error"], 'This account lacks the permission "s.view".')
        missing = await self.call("GET", "/system/commands/missing", account="viewer", expect=404)
        self.assertEqual(missing["error"], "No such command.")
        missing = await self.call("GET", "/system/commands/99999", account="viewer", expect=404)
        self.assertEqual(missing["error"], "No such command.")


if __name__ == "__main__":
    unittest.main()


class GeneralSwitchTests(unittest.TestCase):
    def test_every_general_switch_with_a_service_reports_its_state(self):
        # The Configuration page's General section shows a running indicator for each service switch, Chat included.
        self.assertEqual(system.SWITCHES["openwebui.enabled"], ("webui",))
        for key, names in system.SWITCHES.items():
            self.assertTrue(all(name in services.SERVICE for name in names), key)


@unittest.skipUnless(HAS_AIOHTTP, "Install aiohttp (the loaf/luntu image has it) to run the guard tests.")
class NewPermissionTests(unittest.TestCase):
    def test_administrators_get_permissions_that_a_newer_release_added(self):
        with tempfile.TemporaryDirectory(prefix="loaf-guard-") as temp:
            db = store.Store(str(Path(temp) / "loaf.db"))
            self.addCleanup(db.close)
            older = [p for p in accounts.ALL if p != "x.backups"]
            admin = db.add_account("admin", "x", older)
            researcher = db.add_account("mira", "x", ["r.view", "r.run"])
            runtime = commands.Runtime(["--project-dir", temp, "--namespace="], db, None)
            guard.Guard(runtime)._grant_new_permissions()
            self.assertEqual(set(db.account(admin["id"])["permissions"]), set(accounts.ALL))
            self.assertEqual(set(db.account(researcher["id"])["permissions"]), {"r.view", "r.run"})
            self.assertEqual(json.loads(db.facts()["known_permissions"]), sorted(accounts.ALL))
            # Once noted, an account that lacks a permission on purpose keeps lacking it.
            db.change_account(admin["id"], {"permissions": older})
            guard.Guard(runtime)._grant_new_permissions()
            self.assertNotIn("x.backups", db.account(admin["id"])["permissions"])
