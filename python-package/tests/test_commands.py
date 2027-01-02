# tests/test_commands.py - Typed commands of Luntu's control center: validation, previews, permissions and fixed argv.
"""The command registry runs everywhere: validation and previews use a real system.View over a scripted Docker Engine,
and the mutating argv commands are recorded without a Docker daemon."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from loaf import cli, commands, config, controls, luntu, pins, services, store, system, training
from tests import StockDefaultsTestCase


PROJECT_LABEL = "com.docker.compose.project"


class FakeEngine:
    def __init__(self):
        self.containers_data = []
        self.images_data = {}
        self.volumes_data = []
        self.dangling_data = []
        self.cache_data = []
        self.all_images_data = []
        self.layers_data = {}
        self.digest_value = "sha256:" + "ab" * 32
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


class Recorder(commands.Reporter):
    """Records the fixed argv commands instead of running Docker."""

    def __init__(self):
        super().__init__()
        self.argv = []

    def docker_run(self, arguments, *, cwd=None, input_text=None):
        self.argv.append([str(part) for part in arguments])
        self.add_docker(cli.display_command(arguments))
        return None


def volume(key, project="loaf", size=123, created="2026-12-19T00:00:00.000000000Z"):
    name = f"{project}-{key}"
    return {"Name": name, "Labels": {PROJECT_LABEL: project}, "CreatedAt": created, "Driver": "local",
            "Mountpoint": f"/var/lib/docker/volumes/{name}/_data", "UsageData": {"Size": size}}


def image_data(identifier="sha256:image", size=1000):
    return {"Id": identifier, "Size": size, "Created": "2026-12-19T00:00:00Z", "Labels": {}}


class CommandTests(StockDefaultsTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="loaf-commands-")
        self.addCleanup(self.temp.cleanup)
        self.project = Path(self.temp.name) / "project"
        self.project.mkdir()
        self.store = store.Store(str(Path(self.temp.name) / "loaf.db"))
        self.addCleanup(self.store.close)
        self.addCleanup(self.store.close)
        self.engine = FakeEngine()
        self.arguments = ["--project-dir", str(self.project), "--namespace="]
        self.runtime = commands.Runtime(self.arguments, self.store, self.engine)
        self.view = self.make_view()

    def make_view(self):
        return system.View(cli.deployment_scope(self.arguments), self.store, self.engine)

    def online(self):
        self.store.save({"online.enabled": "true"})
        return self.make_view()

    def offline(self):
        self.store.save({"online.enabled": "false"})
        return self.make_view()

    # --- Registry ---
    def test_the_registry_covers_every_control_center_command_and_permission(self):
        expected = {
            "service.start": "s.services", "service.stop": "s.services", "service.recreate": "s.services",
            "services.start": "s.services", "services.stop": "s.services", "mode.set": "s.mode",
            "serving.cpu": "s.mode", "resources.clean": "s.services",
            "image.build": "s.images", "image.rebuild": "s.images", "image.upgrade": "s.images",
            "image.delete": "s.images", "image.variant": "s.images", "image.pin": "s.images", "image.unpin": "s.images",
            "images.adopt": "s.images", "images.build": "s.images", "images.upgrade": "s.images", "images.clean": "s.images",
            "cache.clean": "s.images", "volume.delete": "x.volumes", "config.save": "s.config",
            "config.apply": "s.config", "secret.renew": "x.secrets", "secret.remove": "x.secrets", "model.download": "m.download",
            "model.delete": "m.edit", "model.rename": "m.edit", "dataset.delete": "m.edit", "model.keep": "r.publish",
            "model.measure": "r.publish", "model.import": "m.download", "model.export": "m.download",
            "models.restore": "m.download",
            "backup.create": "x.backups", "backup.restore": "x.backups", "backup.delete": "x.backups",
            "backup.verify": "s.view",
        }
        self.assertEqual({kind: command.permission for kind, command in commands.COMMANDS.items()}, expected)
        with self.assertRaises(commands.UnknownCommandError):
            commands.lookup("shell.exec")
        with self.assertRaises(commands.UnknownCommandError):
            commands.build_preview("nope", {"type": "nope"}, self.view)

    # LCH-1: a removal or cleanup from Luntu waits for no other launcher and removes nothing beside it.
    def test_removals_hold_the_project_lock(self):
        recorder = Recorder()
        runtime = mock.Mock(wraps=self.runtime)
        runtime.scope.return_value = self.view.scope
        view = runtime.view.return_value = mock.Mock()
        view.volumes.return_value = [{"id": "chats", "volume": "loaf-chats", "delete": True}]
        view.images.return_value = {"images": [{"id": "mcpo", "delete": True}]}
        runtime.engine.image.return_value = {"Id": "x"}
        with commands.cli.project_lock(self.project):
            for run, body in ((commands._run_volume_delete, {"volume": "chats"}), (commands._run_image_delete, {"image": "mcpo"}),
                              (commands._run_resources_clean, {})):
                with self.subTest(run=run.__name__), self.assertRaises(commands.cli.AlreadyRunningError):
                    run(body, runtime, recorder)
        self.assertEqual(recorder.argv, [])
        commands._run_volume_delete({"volume": "chats"}, runtime, recorder)
        self.assertEqual(recorder.argv, [["docker", "volume", "rm", "loaf-chats"]])

    # --- Services and mode ---
    def test_service_previews_match_the_frontend_contract(self):
        preview = commands.build_preview("service.stop", {"type": "service.stop", "service": "telemetry"}, self.view)
        self.assertEqual(preview, {
            "title": "Stop Telemetry collector?",
            "text": "Its data stays. Its container is removed; you can start it again here.",
            "docker": ["docker compose rm --stop --force insight-telemetry"], "verb": "Stop", "danger": True,
            "reconnects": False,
        })
        online_view = self.online()
        start = commands.build_preview("service.start", {"type": "service.start", "service": "ollama"}, online_view)
        self.assertEqual(start["title"], "Start Ollama?")
        self.assertEqual(start["docker"], ["docker compose up -d --no-build --pull never --wait ollama-connected"])
        self.assertFalse(start["danger"])
        self.assertFalse(start["reconnects"])
        recreate = commands.build_preview("service.recreate", {"type": "service.recreate", "service": "luntu"},
                                          self.view)
        self.assertTrue(recreate["reconnects"])
        self.assertEqual(recreate["title"], "Recreate Luntu?")
        self.assertIn("force-recreate", recreate["docker"][0])

    def test_services_validate_against_the_deployment_tables(self):
        for kind, body in (("service.start", {"service": "nope"}), ("service.stop", {"service": "nope"}),
                           ("service.recreate", {"service": None})):
            with self.subTest(kind=kind, body=body):
                with self.assertRaises(commands.CommandError):
                    commands.build_preview(kind, {"type": kind, **body}, self.view)

    # Issue 32: the runner's socket proxy belongs to the runner, but a proxy that runs alone does not make it run.
    def test_the_runner_runs_only_with_its_own_container(self):
        runner = services.SERVICE["runner"]
        self.assertEqual(runner.names, ("luntu-runner", "luntu-runner-proxy"))

        def container(service, status="Up 1 minute (healthy)"):
            return {"State": "running", "Status": status, "Mounts": [],
                    "Labels": {PROJECT_LABEL: "loaf", "com.docker.compose.service": service}}

        self.engine.containers_data = [container("luntu-runner-proxy")]
        self.assertIsNone(self.make_view().running(runner))
        self.engine.containers_data.append(container("luntu-runner"))
        self.assertEqual(self.make_view().running(runner), "running")
        self.engine.containers_data[0] = container("luntu-runner-proxy", "Up 1 minute (unhealthy)")
        self.assertEqual(self.make_view().running(runner), "unhealthy")

    def test_stopping_luntu_asks_with_the_command_that_brings_it_back(self):
        preview = commands.build_preview("service.stop", {"type": "service.stop", "service": "luntu"}, self.view)
        self.assertEqual((preview["title"], preview["verb"], preview["danger"], preview["reconnects"],
                          preview["stops_luntu"]), ("Stop Luntu?", "Stop Luntu", True, False, True))
        self.assertIn("unavailable until Luntu is started again", preview["text"])
        self.assertEqual(preview["docker"], ["docker compose stop luntu-ui luntu-gate luntu-runner luntu-runner-proxy",
                                             "docker compose stop luntu-guard"])
        self.assertEqual(preview["restart"], f"loaf --project-dir {self.project} --namespace= run luntu")
        namespaced = ["--project-dir", str(self.project), "--namespace=test"]
        view = system.View(cli.deployment_scope(namespaced), self.store, self.engine)
        self.assertEqual(commands.build_preview("service.stop", {"type": "service.stop", "service": "luntu"}, view)["restart"],
                         f"loaf --project-dir {self.project} --namespace=test run luntu")
        # Stopping every service still leaves Luntu running; other services do not offer the Luntu fields.
        self.assertNotIn("stops_luntu", commands.build_preview("service.stop", {"type": "service.stop",
                                                                                "service": "telemetry"}, self.view))
        self.assertEqual(commands.build_preview("services.stop", {"type": "services.stop"}, self.view)["docker"],
                         ["docker compose rm --stop --force (every service except Luntu)"])

    def test_a_stop_names_the_trainings_that_stay(self):
        def worker(job, kind, state, namespace=self.view.namespace, **labels):
            return {"State": state, "Labels": {"loaf.luntu.namespace": namespace, "loaf.luntu.job": job,
                                               "loaf.luntu.type": kind, **labels}}

        def texts():
            return {name: " ".join(commands.build_preview(kind, {"type": kind, **body}, self.view).get("points", [])) for name, kind, body in (
                ("luntu", "service.stop", {"service": "luntu"}), ("runner", "service.stop", {"service": "runner"}),
                ("all", "services.stop", {}), ("telemetry", "service.stop", {"service": "telemetry"}))}

        # Nothing of this deployment trains: probes, downloads, finished workers and other deployments do not count.
        self.engine.containers_data = [worker("probe", "probe", "running"), worker("d1", "download", "running"),
                                       worker("old", "train-sft", "exited"),
                                       worker("other", "train-sft", "running", namespace="other")]
        for name, text in texts().items():
            self.assertNotIn("next start of Luntu", text, name)
        self.engine.containers_data += [worker("r1", "train-sft", "running"),
                                        worker("w1", "train-dpo", "created", **{"loaf.luntu.parked": "{}"})]
        trainings = "1 running training (train-sft r1) and 1 waiting training (train-dpo w1) stay: the next start of "
        found = texts()
        self.assertTrue(found["luntu"].endswith(trainings + "Luntu takes them over, and you can cancel them there."),
                        found["luntu"])
        # Luntu keeps running when only the runner or every other service stops: the runner takes them over.
        for name in ("runner", "all"):
            self.assertTrue(found[name].endswith(trainings + "the job runner takes them over, and you can cancel them "
                                                 "in Luntu."), found[name])
            self.assertNotIn("next start of Luntu", found[name])
        self.assertNotIn("stay:", found["telemetry"])
        self.assertIn("A running training goes on", found["luntu"])

    def test_the_restart_command_of_the_system_deployment(self):
        scope = mock.Mock(system_mode=True, namespace_name="")
        self.assertEqual(commands.luntu_restart_command(scope), "loaf --system --namespace= run luntu")

    def test_luntu_stops_its_guard_last_after_the_command_is_final(self):
        compose = mock.Mock()
        runtime = commands.Runtime(self.arguments, self.store, self.engine, compose_factory=lambda runtime, scope: compose)
        recorder = Recorder()
        with mock.patch.object(cli, "execute_plan") as plan:
            commands.run("service.stop", {"service": "luntu"}, runtime, recorder)
        steps = plan.call_args.args[1]
        self.assertEqual([step.arguments for step in steps], [("stop", "luntu-ui", "luntu-gate", "luntu-runner",
                                                                 "luntu-runner-proxy")])
        # The guard's stop waits until the caller has recorded the entry as done.
        compose.execute.assert_not_called()
        self.assertEqual(recorder.docker[-1], "docker compose stop luntu-guard")
        runtime.run_after()
        compose.execute.assert_called_once()
        self.assertEqual(compose.execute.call_args.args[0].arguments, ("stop", "luntu-guard"))
        runtime.run_after()
        compose.execute.assert_called_once()

    def test_a_failed_luntu_stop_leaves_the_guard_running(self):
        compose = mock.Mock()
        runtime = commands.Runtime(self.arguments, self.store, self.engine, compose_factory=lambda runtime, scope: compose)
        with mock.patch.object(cli, "execute_plan", side_effect=RuntimeError("docker failed")):
            with self.assertRaises(RuntimeError):
                commands.run("service.stop", {"service": "luntu"}, runtime, Recorder())
        runtime.run_after()
        compose.execute.assert_not_called()

    # --- Leftovers ---
    def leftovers_engine(self):
        engine = self.engine
        engine.dangling_data = [
            {"Id": "sha256:old1", "Size": 300, "Created": 1797853788, "Labels": {"com.docker.compose.service": "luntu-ui"}},
            {"Id": "sha256:old2", "Size": 250, "Created": 1797853000, "Labels": {}},
            {"Id": "sha256:used", "Size": 900, "Created": 1797853000, "Labels": {}}]
        engine.containers_data = [{"ImageID": "sha256:used", "Names": ["/x"], "Labels": {}}]
        engine.all_images_data = [{"Id": "sha256:keep"}, *engine.dangling_data]
        engine.layers_data = {
            "sha256:keep": {"base": 100, "app": 50},
            "sha256:old1": {"base": 100, "a": 100, "b": 100},
            "sha256:old2": {"base": 100, "a": 100, "c": 50},
            "sha256:used": {"u": 900}}
        engine.cache_data = [
            {"ID": "c1", "Type": "regular", "Description": "RUN make", "Size": 40, "Shared": False, "InUse": False,
             "LastUsedAt": "2026-12-19T00:00:00.5Z"},
            {"ID": "c2", "Type": "regular", "Description": "FROM x", "Size": 70, "Shared": True, "InUse": False},
            {"ID": "c3", "Type": "regular", "Description": "busy", "Size": 500, "Shared": False, "InUse": True}]
        return self.make_view()

    def test_leftovers_count_the_layers_that_really_free_up(self):
        found = self.leftovers_engine().leftovers()
        # The layer that old1 and old2 share with each other counts once; the base that an image keeps stays.
        self.assertEqual(found["images_freed"], 100 + 100 + 50)
        self.assertEqual([entry["id"] for entry in found["images"]], ["sha256:old1", "sha256:old2"])
        first = found["images"][0]
        self.assertEqual((first["size"], first["unique"], first["shared"]), (300, 200, 100))
        self.assertEqual(first["origin"], "Earlier build of the Luntu image")
        self.assertEqual(found["images"][1]["origin"], "Untagged image of an earlier build")
        self.assertRegex(first["created"], r"^\d{4}-\d\d-\d\dT")
        # Only unused records are listed; one that an image shares frees nothing.
        self.assertEqual([entry["id"] for entry in found["cache"]], ["c2", "c1"])
        self.assertEqual(found["cache_freed"], 40)
        self.assertTrue(all(entry["reclaimable"] and not entry["in_use"] for entry in found["cache"]))
        self.assertEqual(found["cache"][1]["last_used"], "2026-12-19T00:00:00Z")

    def test_the_summary_and_previews_name_the_freed_size(self):
        view = self.leftovers_engine()
        images = view.images()
        self.assertEqual(images["untagged"], {"count": 2, "size": 250})
        self.assertEqual(images["cache"], {"size": 610, "reclaimable": 40})
        clean = commands.build_preview("images.clean", {"type": "images.clean"}, view)
        self.assertIn("2 images left over", clean["text"])
        self.assertIn("250 B", clean["text"])
        cache = commands.build_preview("cache.clean", {"type": "cache.clean"}, view)
        self.assertIn("40 B", cache["text"])

    def test_without_leftovers_nothing_is_listed(self):
        found = self.make_view().leftovers()
        self.assertEqual(found, {"images": [], "images_freed": 0, "cache": [], "cache_freed": 0})

    def test_services_start_stop_and_mode_previews(self):
        start = commands.build_preview("services.start", {"type": "services.start"}, self.view)
        self.assertEqual(start["docker"], ["docker compose up -d --no-build --pull never --wait"])
        stop = commands.build_preview("services.stop", {"type": "services.stop"}, self.view)
        self.assertTrue(stop["danger"])
        self.assertEqual(stop["docker"], ["docker compose rm --stop --force (every service except Luntu)"])
        online = commands.build_preview("mode.set", {"type": "mode.set", "online": True}, self.view)
        self.assertEqual(online["title"], "Put loaf online?")
        self.assertEqual(online["docker"], ["docker compose stop ollama-offline open-webui",
                                            "docker compose up -d --wait ollama-connected open-webui-online"])
        offline = commands.build_preview("mode.set", {"type": "mode.set", "online": False}, self.view)
        self.assertEqual(offline["title"], "Put loaf offline?")
        self.assertTrue(offline["danger"])
        with self.assertRaisesRegex(commands.CommandError, "online must be true or false"):
            commands.build_preview("mode.set", {"type": "mode.set", "online": "true"}, self.view)

    def test_serving_cpu_preview_validates_the_toggle(self):
        cpu = commands.build_preview("serving.cpu", {"type": "serving.cpu", "cpu": True}, self.view)
        self.assertEqual((cpu["title"], cpu["verb"]), ("Serve chat on the CPU?", "Switch to CPU"))
        gpu = commands.build_preview("serving.cpu", {"type": "serving.cpu", "cpu": False}, self.view)
        self.assertEqual((gpu["title"], gpu["verb"]), ("Serve chat on the GPU?", "Switch to GPU"))
        with self.assertRaisesRegex(commands.CommandError, "cpu must be true or false"):
            commands.build_preview("serving.cpu", {"type": "serving.cpu", "cpu": "true"}, self.view)

    # --- Images ---
    def test_image_previews_and_pin_validation(self):
        build = commands.build_preview("image.build", {"type": "image.build", "image": "swift"}, self.view)
        self.assertEqual((build["title"], build["docker"]),
                         ("Build MS-SWIFT worker?", ["docker compose build swift"]))
        rebuild = commands.build_preview("image.rebuild", {"type": "image.rebuild", "image": "ollama"}, self.view)
        self.assertEqual((rebuild["title"], rebuild["docker"]),
                         ("Rebuild Ollama?", ["docker compose build --no-cache ollama"]))
        upgrade = commands.build_preview("image.upgrade", {"type": "image.upgrade", "image": "webui"}, self.view)
        self.assertEqual((upgrade["title"], upgrade["docker"]),
                         ("Upgrade Open WebUI?", ["docker compose build --pull webui"]))
        self.assertEqual(commands.build_preview("images.build", {"type": "images.build"}, self.view)["docker"],
                         ["docker compose build (missing images)"])
        self.assertEqual(commands.build_preview("images.upgrade", {"type": "images.upgrade"}, self.view)["docker"],
                         ["docker compose build --pull"])
        nocache = commands.build_preview("image.build", {"type": "image.build", "image": "swift", "no_cache": True},
                                         self.view)
        self.assertEqual(nocache["docker"], ["docker compose build --no-cache swift"])
        with self.assertRaisesRegex(commands.CommandError, "APT"):
            commands.build_preview("images.upgrade", {"type": "images.upgrade", "with_apt_repos": True}, self.view)
        self.store.save({"open_terminal.enabled": "true"})
        apt_view = self.make_view()
        all_cache = commands.build_preview("images.upgrade", {"type": "images.upgrade", "no_cache": True,
                                                               "with_apt_repos": True}, apt_view)
        self.assertIn("--no-cache", all_cache["docker"][0])
        self.assertIn("APT", all_cache["text"])
        with self.assertRaisesRegex(commands.CommandError, "APT"):
            commands.build_preview("image.build", {"type": "image.build", "image": "swift", "with_apt_repos": True},
                                   apt_view)
        with self.assertRaisesRegex(commands.CommandError, "APT"):
            commands.build_preview("image.build", {"type": "image.build", "image": "terminal", "with_apt_repos": True},
                                   self.view)
        with self.assertRaisesRegex(commands.CommandError, "true or false"):
            commands.build_preview("image.build", {"type": "image.build", "image": "swift", "no_cache": "yes"},
                                   apt_view)
        clean = commands.build_preview("images.clean", {"type": "images.clean"}, self.view)
        self.assertEqual((clean["docker"], clean["danger"]), (["docker image prune"], True))
        cache = commands.build_preview("cache.clean", {"type": "cache.clean"}, self.view)
        self.assertEqual((cache["docker"], cache["danger"]), (["docker builder prune"], True))
        with self.assertRaisesRegex(commands.CommandError, "not an image of this deployment"):
            commands.build_preview("image.build", {"type": "image.build", "image": "../swift"}, self.view)

        reference = "ollama/ollama:0.80.0@sha256:" + "ab" * 32
        pin = commands.build_preview("image.pin", {"type": "image.pin", "image": "ollama", "reference": reference},
                                     self.view)
        self.assertEqual((pin["title"], pin["docker"], pin["verb"]),
                         ("Pin this version and rebuild?", ["docker compose build --pull ollama"], "Pin and rebuild"))
        unpin = commands.build_preview("image.unpin", {"type": "image.unpin", "image": "ollama"}, self.view)
        self.assertEqual((unpin["title"], unpin["docker"], unpin["verb"]),
                         ("Use the shipped version?", ["docker compose build ollama"], "Use shipped version"))
        for bad in ("ollama:0.80.0", "ollama:0.80.0@sha256:abc", "not a reference"):
            with self.subTest(reference=bad):
                with self.assertRaisesRegex(commands.CommandError, "tag and a digest"):
                    commands.build_preview("image.pin", {"type": "image.pin", "image": "ollama", "reference": bad},
                                           self.view)
        with self.assertRaises(commands.CommandError):
            commands.build_preview("image.unpin", {"type": "image.unpin", "image": "luntu"}, self.view)
        # The telemetry collector pins like the other bases; MCPO pins by version instead of tag and digest.
        telemetry = "otel/opentelemetry-collector:0.167.0@sha256:" + "cd" * 32
        self.assertEqual(commands.build_preview("image.pin", {"type": "image.pin", "image": "telemetry",
                                                              "reference": telemetry}, self.view)["verb"], "Pin and rebuild")
        self.assertEqual(controls.pinned_settings(services.IMAGE["telemetry"], self.view.settings, telemetry),
                         {"images.telemetry_image": "otel/opentelemetry-collector:0.167.0",
                          "images.telemetry_image_hash": "cd" * 32})
        self.assertEqual(commands.build_preview("image.pin", {"type": "image.pin", "image": "mcpo", "reference": "0.0.30"},
                                                self.view)["verb"], "Pin and rebuild")
        self.assertEqual(controls.pinned_settings(services.IMAGE["mcpo"], self.view.settings, "0.0.30"),
                         {"images.mcpo_version": "0.0.30"})
        self.assertEqual(commands.build_preview("image.unpin", {"type": "image.unpin", "image": "mcpo"}, self.view)["verb"],
                         "Use shipped version")
        for bad in (telemetry, "0.0.30@sha256:" + "cd" * 32, "latest", "", None):
            with self.subTest(mcpo=bad), self.assertRaises(commands.CommandError):
                commands.build_preview("image.pin", {"type": "image.pin", "image": "mcpo", "reference": bad}, self.view)

    def test_the_dataprep_row_lists_its_releases_and_pins_them_by_name(self):
        row = next(entry for entry in self.view.images()["images"] if entry["id"] == "dataprep")
        self.assertEqual((row["pinnable"], row["versioned"], row["reference"]),
                         (True, False, "python:3.13-slim-trixie"))
        self.assertEqual([(entry["key"], entry["label"], entry["value"], entry["shipped"], entry["changed"])
                          for entry in row["versions"]],
                         [("docling", "Docling", "2.159.1", "2.159.1", False),
                          ("datajuicer", "Data-Juicer", "1.6.5", "1.6.5", False),
                          ("gitleaks", "gitleaks", "8.30.1", "8.30.1", False)])
        mcpo = next(entry for entry in self.view.images()["images"] if entry["id"] == "mcpo")
        self.assertEqual((mcpo["versioned"], mcpo["reference"], [entry["key"] for entry in mcpo["versions"]]),
                         (True, "0.0.21", ["mcpo"]))
        pin = {"type": "image.pin", "image": "dataprep", "version": "docling", "reference": "2.160.0"}
        self.assertEqual(commands.build_preview("image.pin", pin, self.view)["verb"], "Pin and rebuild")
        base = "python:3.13-slim-trixie@sha256:" + "ab" * 32
        self.assertEqual(commands.build_preview("image.pin", {**pin, "version": None, "reference": base}, self.view)["verb"],
                         "Pin and rebuild")
        for bad in ({**pin, "reference": "latest"}, {**pin, "version": "mcpo"}, {**pin, "version": 3},
                    {**pin, "version": None, "reference": "2.160.0"}):
            with self.subTest(bad=bad), self.assertRaises(commands.CommandError):
                commands.build_preview("image.pin", bad, self.view)
        self.assertEqual(commands.build_preview("image.unpin", {"type": "image.unpin", "image": "dataprep", "version": "gitleaks"},
                                                self.view)["verb"], "Use shipped version")
        with self.assertRaises(commands.CommandError):
            commands.build_preview("image.unpin", {"type": "image.unpin", "image": "dataprep", "version": "nope"}, self.view)

    def test_image_delete_checks_docker_state_and_runs_fixed_tags(self):
        tag = "loaf/open-terminal:latest"
        self.engine.images_data[tag] = image_data("sha256:terminal")
        self.engine.images_data["loaf/luntu:latest"] = image_data("sha256:luntu")
        view = self.make_view()
        preview = commands.build_preview("image.delete", {"type": "image.delete", "image": "terminal"}, view)
        self.assertEqual(preview["docker"], ["docker image rm loaf/terminal:latest"])
        with self.assertRaisesRegex(commands.CommandError, "in use or not built"):
            commands.build_preview("image.delete", {"type": "image.delete", "image": "luntu"}, view)
        recorder = Recorder()
        commands.run("image.delete", {"image": "terminal"}, self.runtime, recorder)
        self.assertEqual(recorder.argv, [["docker", "image", "rm", tag]])
        self.assertEqual(recorder.docker, [f"docker image rm {tag}"])

    # --- The variants of the worker ---
    def worker(self, variant, *, base=None, identifier=None):
        """What Docker says about a variant that loaf built from the bases of the settings."""
        settings = self.view.settings
        labels = {training.VARIANT_LABEL: variant, **{label: config.image_reference(
            getattr(settings, name), getattr(settings, f"{name}_hash")) for name, label in training.BASE_LABELS.items()}}
        if base:
            labels[training.BASE_LABELS[training.variant_base(variant)]] = base
        return {**image_data(identifier or f"sha256:{variant}"), "Config": {"Labels": labels}}

    def built(self, *variants, active="cuda-slim"):
        for variant in variants:
            self.engine.images_data[f"loaf/swift-{variant}:latest"] = self.worker(variant)
        if active:
            self.engine.images_data["loaf/swift:latest"] = self.worker(active)

    def test_the_worker_row_lists_its_variants(self):
        self.built("cuda-slim", "cpu")
        row = next(entry for entry in self.view.images()["images"] if entry["id"] == "swift")
        self.assertEqual([(entry["id"], entry["active"], entry["state"], entry["delete"]) for entry in row["variants"]],
                         [("cuda-slim", True, "ready", True), ("cuda", False, "missing", False), ("cpu", False, "ready", True)])
        self.assertEqual(set(system.VARIANT_NOTES), set(config.SWIFT_MODES))
        self.assertNotIn("variants", next(entry for entry in self.view.images()["images"] if entry["id"] == "ollama"))

    def test_a_built_variant_is_switched_to_offline_and_another_needs_a_build(self):
        self.built("cuda-slim", "cpu")
        view = self.offline()
        preview = commands.build_preview("image.variant", {"type": "image.variant", "image": "swift", "variant": "cpu"}, view)
        self.assertEqual((preview["verb"], preview["docker"][0]),
                         ("Switch", "docker image tag loaf/swift-cpu:latest loaf/swift:latest"))
        for variant, reason in (("cuda", "no image can be built"), ("cuda-slim", "already"), ("rocm", "one of"), (None, "one of")):
            with self.subTest(variant), self.assertRaisesRegex(commands.CommandError, reason):
                commands.normalize("image.variant", {"type": "image.variant", "image": "swift", "variant": variant}, view)
        # One that was built from another base than the settings name now is built again.
        self.engine.images_data["loaf/swift-cpu:latest"] = self.worker("cpu", base="python:3.11")
        with self.assertRaisesRegex(commands.CommandError, "no image can be built"):
            commands.normalize("image.variant", {"type": "image.variant", "image": "swift", "variant": "cpu"}, view)
        self.assertEqual(commands.build_preview("image.variant", {"type": "image.variant", "image": "swift", "variant": "cuda"},
                                                self.online())["verb"], "Build and switch")

    def test_the_switch_builds_only_what_is_missing_and_restarts_the_runner(self):
        for kept in (True, False):
            with (self.subTest(kept=kept), mock.patch.object(commands.cli, "select_worker", return_value=kept),
                  mock.patch.object(commands.cli, "build_command") as build,
                  mock.patch.object(commands.cli, "start_luntu") as start):
                commands.run("image.variant", {"image": "swift", "variant": "cpu"}, self.runtime, Recorder())
                self.assertEqual(build.called, not kept)
                start.assert_called_once()
                self.assertEqual(self.store.settings()["images.swift_mode"], "cpu")
        # A failed build leaves the variant that was in use.
        with (mock.patch.object(commands.cli, "select_worker", return_value=False),
              mock.patch.object(commands.cli, "build_command", side_effect=RuntimeError("no disk")),
              mock.patch.object(commands.cli, "start_luntu") as start, self.assertRaisesRegex(RuntimeError, "no disk")):
            commands.run("image.variant", {"image": "swift", "variant": "cuda"}, self.runtime, Recorder())
        start.assert_not_called()
        self.assertEqual(self.store.settings()["images.swift_mode"], "cpu")

    def test_each_variant_is_deleted_alone_and_the_one_in_use_with_its_name(self):
        for variant, tags in (("cpu", ["loaf/swift-cpu:latest"]), ("cuda-slim", ["loaf/swift:latest", "loaf/swift-cuda-slim:latest"]),
                              (None, ["loaf/swift:latest", "loaf/swift-cuda-slim:latest"])):
            self.built("cuda-slim", "cpu")
            body = {"image": "swift", **({"variant": variant} if variant else {})}
            with self.subTest(variant):
                self.assertTrue(commands.build_preview("image.delete", {"type": "image.delete", **body}, self.make_view())["danger"])
                recorder = Recorder()
                commands.run("image.delete", body, self.runtime, recorder)
                self.assertEqual(recorder.argv, [["docker", "image", "rm", *tags]])
        with self.assertRaisesRegex(commands.CommandError, "in use or not built"):
            commands.normalize("image.delete", {"type": "image.delete", "image": "swift", "variant": "cuda"}, self.make_view())
        # A variant that is not in use can go although a job runs on the other one.
        self.engine.containers_data = [{"ImageID": "sha256:cuda-slim", "Labels": {}, "Names": ["/job"], "State": "running",
                                        "Status": "Up", "Mounts": []}]
        view = self.make_view()
        commands.normalize("image.delete", {"type": "image.delete", "image": "swift", "variant": "cpu"}, view)
        with self.assertRaisesRegex(commands.CommandError, "in use or not built"):
            commands.normalize("image.delete", {"type": "image.delete", "image": "swift", "variant": "cuda-slim"}, view)

    # --- Volumes ---
    def test_volume_delete_validates_and_runs_the_volume_name(self):
        self.engine.volumes_data = [volume("chats"), volume("luntu")]
        view = self.make_view()
        preview = commands.build_preview("volume.delete", {"type": "volume.delete", "volume": "chats"}, view)
        self.assertEqual(preview["title"], "Delete loaf-chats?")
        self.assertEqual(preview["docker"], ["docker volume rm loaf-chats"])
        self.assertTrue(preview["danger"])
        with self.assertRaisesRegex(commands.CommandError, "In use: It holds the settings and secrets"):
            commands.build_preview("volume.delete", {"type": "volume.delete", "volume": "luntu"}, view)
        for bad in (None, "missing", "../chats"):
            with self.subTest(volume=bad):
                with self.assertRaises(commands.CommandError):
                    commands.build_preview("volume.delete", {"type": "volume.delete", "volume": bad}, view)
        recorder = Recorder()
        commands.run("volume.delete", {"volume": "chats"}, self.runtime, recorder)
        self.assertEqual(recorder.argv, [["docker", "volume", "rm", "loaf-chats"]])

    def test_clean_commands_run_fixed_docker_argv(self):
        recorder = Recorder()
        commands.run("images.clean", {}, self.runtime, recorder)
        commands.run("cache.clean", {}, self.runtime, recorder)
        self.assertEqual(recorder.argv, [
            ["docker", "image", "prune", "--force", "--filter", "label=com.docker.compose.project=loaf"],
            ["docker", "builder", "prune", "--force"],
        ])

    # --- New image pins of a release ---
    OLD_PINS = {"images.swift_image": "python:3.12-slim-bookworm", "images.swift_image_hash": "1a" * 32,
                "images.docling_version": "2.150.0"}

    def facts(self):
        found = self.store.facts()
        return json.loads(found.get(pins.CHOSEN, "[]")), json.loads(found.get(pins.DECLINED, "{}"))

    def test_adopt_is_refused_offline_and_without_offered_pins(self):
        self.store.save(self.OLD_PINS)
        with self.assertRaisesRegex(commands.CommandError, "offline"):
            commands.normalize("images.adopt", {"type": "images.adopt"}, self.offline())
        self.store.set_facts({pins.CHOSEN: json.dumps(["swift_image", "docling_version"])})
        with self.assertRaisesRegex(commands.CommandError, "No new image pin is waiting"):
            commands.normalize("images.adopt", {"type": "images.adopt"}, self.online())

    def test_adopt_previews_the_pins_and_builds_and_saves_tag_and_digest_together(self):
        self.store.save(self.OLD_PINS)
        self.store.set_facts({pins.DECLINED: json.dumps({"webui_image": "old"})})
        self.built("cuda-slim")
        view = self.online()
        shipped = view.defaults()
        preview = commands.build_preview("images.adopt", {"type": "images.adopt"}, view)
        self.assertEqual(preview["verb"], "Adopt and rebuild")
        self.assertEqual(preview["lists"][0]["items"], [
            {"label": "MS-SWIFT worker", "note": f"python:3.12-slim-bookworm → {shipped['images.swift_image']}"},
            {"label": "Document preparation, Docling", "note": f"2.150.0 → {shipped['images.docling_version']}"}])
        rebuilds = next(fact["value"] for fact in preview["facts"] if fact["label"] == "Rebuilds")
        self.assertIn("MS-SWIFT worker", rebuilds)
        normalized = commands.normalize("images.adopt", {"type": "images.adopt"}, view)
        self.assertEqual(normalized["changes"], {"images.swift_image": shipped["images.swift_image"],
                                                 "images.swift_image_hash": shipped["images.swift_image_hash"],
                                                 "images.docling_version": shipped["images.docling_version"]})
        recorder = Recorder()
        with (mock.patch.object(commands.cli, "require_luntu"), mock.patch.object(commands.cli, "apply_settings") as apply,
              mock.patch.object(commands.cli, "build_command") as build,
              mock.patch.object(commands.snapshots, "take_or_warn")):
            commands.run("images.adopt", normalized, self.runtime, recorder)
        apply.assert_called_once()
        stored = self.store.settings()
        for name, value in normalized["changes"].items():
            self.assertEqual(stored[name], value)
        # Adopted groups are neither chosen nor kept; the unrelated kept entry of webui goes only with its own save.
        self.assertEqual(self.facts(), ([], {"webui_image": "old"}))
        self.assertEqual(pins.offered(self.make_view().pins()["report"]), [])
        self.assertIn("The new image pins are in use. The Images page shows them.", recorder.lines)
        # The worker that no enabled service needs but that this host has is rebuilt beside the apply; Document
        # preparation, neither needed nor built, builds on the new pin when it is first built.
        self.assertFalse(services.IMAGE["swift"].needed(self.make_view().settings))
        self.assertEqual(build.call_args.args[3], ["swift"])

    def test_pin_and_unpin_remember_the_choice_and_a_failed_pin_does_not(self):
        reference = "ghcr.io/open-webui/open-webui:v0.13.0-slim@sha256:" + "cd" * 32
        self.online()
        with mock.patch.object(commands.cli, "build_command"):
            commands.run("image.pin", {"image": "webui", "reference": reference}, self.runtime, Recorder())
            self.assertEqual(self.facts(), (["webui_image"], {}))
            self.assertEqual({entry["field"]: entry["state"] for entry in self.make_view().pins()["report"]},
                             {"webui_image": "own"})
            commands.run("image.unpin", {"image": "webui"}, self.runtime, Recorder())
            self.assertEqual(self.facts(), ([], {}))
        before = self.store.facts()
        with (mock.patch.object(commands.cli, "build_command", side_effect=RuntimeError("no disk")),
              self.assertRaisesRegex(RuntimeError, "no disk")):
            commands.run("image.pin", {"image": "webui", "reference": reference}, self.runtime, Recorder())
        self.assertEqual(self.store.facts(), before)
        self.assertEqual(self.make_view().pins()["report"], [])

    def test_a_saved_pin_of_another_value_counts_as_chosen(self):
        with mock.patch.object(commands.snapshots, "take_or_warn"):
            commands.run("config.save", {"changes": {"images.gitleaks_version": "8.0.0"}}, self.runtime, Recorder())
            self.assertEqual(self.facts(), (["gitleaks_version"], {}))
            commands.run("config.save", {"changes": {"openwebui.port": "3001"}}, self.runtime, Recorder())
            self.assertEqual(self.facts(), (["gitleaks_version"], {}))

    # --- Configuration ---
    def test_config_validation_previews_and_save(self):
        preview = commands.build_preview("config.save",
                                          {"type": "config.save", "changes": {"openwebui.port": "3001"}}, self.view)
        self.assertEqual((preview["title"], preview["text"], preview["docker"], preview["verb"]),
                         ("Save for later?", "loaf saves 1 setting. Nothing restarts until you apply.", [], "Save"))
        apply = commands.build_preview("config.apply",
                                       {"type": "config.apply", "changes": {"openwebui.port": "3001"}}, self.view)
        self.assertEqual(apply["text"], "loaf recreates Open WebUI.")
        self.assertEqual(apply["docker"], ["docker compose up -d --no-build --pull never --wait (changed services)"])
        no_op = commands.build_preview("config.apply", {"type": "config.apply", "changes": {}}, self.view)
        self.assertEqual((no_op["text"], no_op["docker"]), ("Nothing has to restart.", []))
        with self.assertRaisesRegex(commands.CommandError, "no such setting"):
            commands.build_preview("config.save", {"type": "config.save", "changes": {"nope": "1"}}, self.view)
        with self.assertRaises(commands.CommandError):
            commands.build_preview("config.save", {"type": "config.save", "changes": {"openwebui.port": 3001}}, self.view)
        with self.assertRaisesRegex(commands.CommandError, "whole number"):
            commands.build_preview("config.save", {"type": "config.save", "changes": {"openwebui.port": "abc"}},
                                   self.view)
        commands.run("config.save", {"changes": {"openwebui.port": "3001"}}, self.runtime)
        self.assertEqual(self.store.settings()["openwebui.port"], "3001")
        self.assertEqual(list(self.project.glob(".*-settings.ini")), [])

    # --- Secrets ---
    def test_secret_renew_requires_a_stored_renewable_secret(self):
        self.store.set_secrets({"luntu-guard-key": "guard-secret", "luntu-admin-password": "first-password-123"})
        view = self.make_view()
        preview = commands.build_preview("secret.renew", {"type": "secret.renew", "secret": "luntu-guard-key"}, view)
        self.assertEqual(preview["title"], "Renew Luntu guard key?")
        self.assertTrue(preview["danger"])
        self.assertEqual(preview["docker"],
                         ["docker compose up -d --no-build --pull never --wait (services that use it)"])
        for bad in ("nope", "luntu-admin-password", "terminal-key"):
            with self.subTest(secret=bad):
                with self.assertRaisesRegex(commands.CommandError, "cannot be renewed"):
                    commands.build_preview("secret.renew", {"type": "secret.renew", "secret": bad}, view)

    # --- Models ---
    def inventory(self, chat=(), research=()):
        return {"chat": list(chat), "research": list(research)}

    def test_no_image_is_built_or_pinned_offline(self):
        view = self.offline()
        for body in ({"type": "image.build", "image": "swift"}, {"type": "images.build"}, {"type": "images.upgrade"},
                     {"type": "image.upgrade", "image": "swift"},
                     {"type": "image.pin", "image": "mcpo", "reference": "0.0.30"},
                     {"type": "image.unpin", "image": "mcpo"}):
            with self.subTest(body["type"]), self.assertRaisesRegex(commands.CommandError, "no image can be built"):
                commands.normalize(body["type"], body, view)

    def test_the_overview_names_missing_and_building_images(self):
        first = self.make_view().overview()
        self.assertTrue(first["images"]["missing"])
        self.assertEqual(first["images"]["building"], [])
        row = next(row for group in first["groups"] for row in group["services"] if row["build"])
        busy = self.make_view().overview(building=(row["image"],))
        self.assertEqual(len(busy["images"]["building"]), 1)
        self.assertNotIn(busy["images"]["building"][0], busy["images"]["missing"])

    def test_model_download_validation_and_preview(self):
        with self.assertRaisesRegex(commands.CommandError, "offline"):
            commands.build_preview("model.download", {"type": "model.download", "model": "owner/repo:Q4_K_M"},
                                   self.offline())
        view = self.online()
        preview = commands.build_preview("model.download", {"type": "model.download",
                                                             "model": "owner/repo:Q4_K_M"}, view)
        self.assertEqual(preview["title"], "Download owner/repo:Q4_K_M?")
        self.assertEqual(preview["verb"], "Download")
        for bad in ("owner/repo", "../owner/repo:Q4_K_M", "owner/repo;ls:Q4_K_M", "a/b/c:Q4_K_M", None):
            with self.subTest(model=bad):
                with self.assertRaisesRegex(commands.CommandError, "OWNER/REPO:QUANT"):
                    commands.build_preview("model.download", {"type": "model.download", "model": bad}, view)

    def test_model_delete_and_rename_validate_model_rows(self):
        rows = self.inventory(
            chat=[{"name": "granite-4.0-h-350m:latest", "source": "hf", "size": 10, "time": "2026-12-19T00:00:00Z"}],
            research=[{"name": "extra-model", "path": "/models/extra-model", "source": "hf",
                       "size": 20, "time": "2026-12-19T00:00:00Z"}])
        with mock.patch.object(system.View, "inventory", return_value=rows):
            view = self.make_view()
            delete = commands.build_preview("model.delete", {"type": "model.delete", "kind": "chat",
                                                             "name": "granite-4.0-h-350m:latest"}, view)
            self.assertEqual(delete["text"], "This is a default model. loaf does not download it again unless you restore it.")
            self.assertTrue(delete["danger"])
            other = commands.build_preview("model.delete", {"type": "model.delete", "kind": "research",
                                                            "name": "extra-model"}, view)
            self.assertEqual(other["text"], "Chats or trainings that used it need another model.")
            rename = commands.build_preview("model.rename", {"type": "model.rename", "kind": "chat",
                                                             "name": "granite-4.0-h-350m:latest", "new": "tiny:latest"},
                                            view)
            self.assertEqual((rename["title"], rename["text"]), ("Rename granite-4.0-h-350m:latest?",
                                                                 "The new name is tiny:latest."))
            with self.assertRaisesRegex(commands.CommandError, "letters, digits, dot, hyphen and colon"):
                commands.build_preview("model.rename", {"type": "model.rename", "kind": "chat",
                                                        "name": "granite-4.0-h-350m:latest", "new": "bad name"}, view)
            with self.assertRaisesRegex(commands.CommandError, "No such model"):
                commands.build_preview("model.delete", {"type": "model.delete", "kind": "chat", "name": "missing"},
                                       view)
            with self.assertRaisesRegex(commands.CommandError, "No such model"):
                commands.build_preview("model.rename", {"type": "model.rename", "kind": "other",
                                                        "name": "x", "new": "y"}, view)

    def test_model_keep_and_measure_validate_their_inputs(self):
        keep = commands.build_preview("model.keep", {"type": "model.keep", "name": "Tiny-PCB", "version": "v1"}, self.view)
        self.assertEqual((keep["title"], keep["verb"]), ("Keep tiny-pcb:v1?", "Keep version"))
        self.assertIn("tiny-pcb:latest", keep["text"])
        entries = [{"name": "tiny-pcb", "export-manifest.json": {
            "checkpoint": {"path": "luntu/alice/p/r/checkpoint-4"}}}]
        with mock.patch.object(commands.training, "list_exports", return_value=entries):
            keep = commands.build_preview("model.keep", {"type": "model.keep", "name": "tiny-pcb:latest",
                                                         "version": "v1", "_account": "alice",
                                                         "_permissions": ["r.publish"]}, self.view)
            self.assertEqual(keep["title"], "Keep tiny-pcb:v1?")
        for body in ({"name": "bad name", "version": "v1"}, {"name": "tiny", "version": ""},
                     {"name": "tiny", "version": "latest"}, {"name": "tiny", "version": 3}):
            with self.subTest(keep=body), self.assertRaises(commands.CommandError):
                commands.build_preview("model.keep", {"type": "model.keep", **body}, self.view)
        with mock.patch.object(commands.training, "datasets", return_value={"eval.jsonl": self.project / "eval.jsonl"}):
            measure = commands.build_preview("model.measure", {"type": "model.measure", "export": "tiny-pcb",
                                                               "dataset": "eval.jsonl", "dataset_type": "general_qa",
                                                               "limit": 10}, self.view)
            self.assertEqual((measure["title"], measure["verb"]), ("Measure tiny-pcb?", "Measure"))
            self.assertIn({"label": "Samples", "value": "the first 10"}, measure["facts"])
            long_export = "r" * 100 + "@" + "t" * 40
            long_measure = commands.build_preview("model.measure", {"type": "model.measure", "export": long_export,
                                                                    "dataset": "eval.jsonl"}, self.view)
            self.assertIn(long_export, long_measure["title"])
            entries = [{"name": "tiny-pcb", "export-manifest.json": {
                "checkpoint": {"path": "luntu/alice/p/r/checkpoint-4"}}}]
            with mock.patch.object(commands.training, "list_exports", return_value=entries):
                mine = commands.build_preview("model.measure", {"type": "model.measure", "export": "tiny-pcb",
                                                                "dataset": "eval.jsonl", "_account": "alice",
                                                                "_permissions": ["r.publish"]}, self.view)
                self.assertEqual(mine["title"], "Measure tiny-pcb?")
                for kind, payload in (
                    ("model.keep", {"name": "tiny-pcb", "version": "v1"}),
                    ("model.measure", {"export": "tiny-pcb", "dataset": "eval.jsonl"}),
                ):
                    with self.subTest(kind=kind), self.assertRaisesRegex(commands.CommandError, "another research account"):
                        commands.build_preview(kind, {"type": kind, **payload, "_account": "bob",
                                                      "_permissions": ["r.publish"]}, self.view)
                # r.all is read-only and cannot measure another account's export; an administrator can.
                with self.assertRaisesRegex(commands.CommandError, "another research account"):
                    commands.build_preview("model.measure", {"type": "model.measure", "export": "tiny-pcb",
                                                             "dataset": "eval.jsonl", "_account": "boss",
                                                             "_permissions": ["r.all"]}, self.view)
                allowed = commands.build_preview("model.measure", {"type": "model.measure", "export": "tiny-pcb",
                                                                   "dataset": "eval.jsonl", "_account": "admin",
                                                                   "_permissions": ["r.all", "r.publish", "x.users"]},
                                                 self.view)
                self.assertEqual(allowed["title"], "Measure tiny-pcb?")
            for body in ({"export": "../x", "dataset": "eval.jsonl"}, {"export": "tiny-pcb", "dataset": "missing.jsonl"},
                         {"export": "tiny-pcb", "dataset": "eval.jsonl", "dataset_type": "nope"},
                         {"export": "tiny-pcb", "dataset": "eval.jsonl", "limit": 0},
                         {"export": "tiny-pcb", "dataset": "eval.jsonl", "limit": True}):
                with self.subTest(measure=body), self.assertRaises(commands.CommandError):
                    commands.build_preview("model.measure", {"type": "model.measure", **body}, self.view)

    def test_model_import_and_export_stay_inside_the_project_folder(self):
        config = self.project / "config"
        config.mkdir()
        (config / "models.ini").write_text("", encoding="utf-8")
        source = self.project / "tiny.gguf"
        source.write_bytes(b"GGUFtest")
        with mock.patch.object(commands, "_model_choices_file", return_value=config / "models.ini"):
            imported = commands.build_preview("model.import", {"type": "model.import", "path": "tiny.gguf",
                                                               "name": "tiny-new"}, self.view)
            self.assertEqual((imported["title"], imported["verb"]), ("Import tiny-new?", "Import"))
            for body in ({"path": "../outside.gguf", "name": "tiny-new"}, {"path": "missing.gguf", "name": "tiny-new"},
                         {"path": "tiny.gguf", "name": "bad name"}):
                with self.subTest(import_body=body), self.assertRaises(commands.CommandError):
                    commands.build_preview("model.import", {"type": "model.import", **body}, self.view)
        exported = commands.build_preview("model.export", {"type": "model.export", "name": "tiny:latest",
                                                           "path": "out"}, self.view)
        self.assertEqual((exported["title"], exported["verb"]), ("Export tiny:latest?", "Export"))
        self.assertIn({"label": "Folder", "value": str(self.project / "data/model-exports/out")}, exported["facts"])
        (self.project / "data/model-exports/out").mkdir(parents=True)
        (self.project / "data/model-exports/out/file").write_text("x", encoding="utf-8")
        # The guard cannot write elsewhere in the project (RUI-10).
        for body in ({"name": "tiny:latest", "path": "out"}, {"name": "tiny:latest", "path": "../out"},
                     {"name": "tiny:latest", "path": "."}, {"name": "tiny:latest", "path": str(self.project / "new")},
                     {"name": "bad/name", "path": "new"}, {"name": "", "path": "new"}):
            with self.subTest(export_body=body), self.assertRaises(commands.CommandError):
                commands.build_preview("model.export", {"type": "model.export", **body}, self.view)
        clean = commands.build_preview("resources.clean", {"type": "resources.clean"}, self.view)
        self.assertEqual((clean["title"], clean["verb"]), ("Clean up stopped containers and unused networks?",
                                                           "Clean up"))
        for bad_path, message in (("../outside.gguf", "inside the project"), ("a\x00b", "cannot be resolved")):
            with self.subTest(bad_path=bad_path), self.assertRaisesRegex(commands.CommandError, message):
                commands.build_preview("model.import", {"type": "model.import", "path": bad_path,
                                                        "name": "tiny-new"}, self.view)
        with self.assertRaises(commands.CommandError):
            commands.build_preview("backup.verify", {"type": "backup.verify", "name": "missing"}, self.view)

    def test_parity_commands_call_the_cli_helpers_and_record_cpu(self):
        compose = mock.Mock()
        runtime = commands.Runtime(self.arguments, self.store, self.engine, compose_factory=lambda r, s: compose)
        recorder = Recorder()
        keep_body = commands.normalize("model.keep", {"type": "model.keep", "name": "Tiny", "version": "v1"},
                                       self.view)
        with mock.patch.object(commands.training, "require_enabled"), \
                mock.patch.object(commands.cli, "running_ollama", return_value="ollama"), \
                mock.patch.object(commands.training, "keep_version", return_value="tiny:v1") as keep:
            commands.run("model.keep", keep_body, runtime, recorder)
        keep.assert_called_once_with(self.project, "loaf", "tiny:latest", "v1", "ollama")
        with mock.patch.object(commands.training, "datasets", return_value={"eval.jsonl": self.project / "e.jsonl"}):
            measure_body = commands.normalize("model.measure", {"type": "model.measure", "export": "tiny-pcb",
                                                                 "dataset": "eval.jsonl", "limit": 3}, self.view)
        with mock.patch.object(commands.training, "require_enabled"), \
                mock.patch.object(commands.cli, "running_ollama", return_value="ollama"), \
                mock.patch.object(commands.training, "measure_export",
                                  return_value={"score": 0.5, "samples": 10}) as measure:
            commands.run("model.measure", measure_body, runtime, recorder)
        self.assertEqual(measure.call_args.args[4:6], ("tiny-pcb", "eval.jsonl"))
        self.assertEqual(measure.call_args.args[6], {"type": None, "limit": 3})
        config = self.project / "config"
        config.mkdir()
        (config / "models.ini").write_text("", encoding="utf-8")
        (self.project / "x.gguf").write_bytes(b"GGUFtest")
        with mock.patch.object(commands, "_model_choices_file", return_value=config / "models.ini"), \
                mock.patch.object(commands.cli, "model_import_command") as imported, \
                mock.patch.object(commands.cli, "model_export_command") as exported:
            import_body = commands.normalize("model.import", {"type": "model.import", "path": "x.gguf",
                                                               "name": "x"}, self.view)
            commands.run("model.import", import_body, runtime, recorder)
            export_body = commands.normalize("model.export", {"type": "model.export", "path": "out",
                                                               "name": "tiny:latest"}, self.view)
            commands.run("model.export", export_body, runtime, recorder)
        self.assertEqual(imported.call_args.args[3], config / "models.ini")
        self.assertEqual(imported.call_args.args[4], str(self.project / "x.gguf"))
        self.assertEqual(exported.call_args.args[2], config / "models.ini")
        self.assertEqual(exported.call_args.args[3], "tiny:latest")
        with mock.patch.object(commands.cli, "running_services", return_value={"ollama"}), \
                mock.patch.object(commands.cli, "start_command") as start:
            commands.run("serving.cpu", commands.normalize("serving.cpu", {"type": "serving.cpu", "cpu": True},
                                                           self.view), runtime, recorder)
        self.assertEqual(self.store.facts().get("cpu"), "true")
        self.assertTrue(start.call_args.args[0].cpu)
        self.assertEqual(start.call_args.args[3], ["ollama"])
        with mock.patch.object(commands.cli, "running_services", return_value=set()), \
                mock.patch.object(commands.cli, "start_command") as start:
            commands.run("serving.cpu", commands.normalize("serving.cpu", {"type": "serving.cpu", "cpu": False},
                                                           self.view), runtime, recorder)
        self.assertEqual(self.store.facts().get("cpu"), "false")
        start.assert_not_called()
        with mock.patch.object(commands.cli, "running_services", return_value={"ollama"}), \
                mock.patch.object(commands.cli, "start_command", side_effect=RuntimeError("restart failed")):
            with self.assertRaises(RuntimeError):
                commands.run("serving.cpu", commands.normalize("serving.cpu", {"type": "serving.cpu", "cpu": True},
                                                               self.view), runtime, recorder)
        self.assertEqual(self.store.facts().get("cpu"), "false")
        with mock.patch.object(commands.resources, "docker_output",
                               side_effect=lambda command: "" if "--filter" in command else "running-one\n"), \
                mock.patch.object(commands.resources, "containers", return_value=[
                    commands.resources.Resource("running-one", ("web", "running", "running-one"), purpose="compose"),
                    commands.resources.Resource("old-one", ("web", "exited (0)", "old-one"), purpose="compose"),
                    commands.resources.Resource("worker-old", ("luntu worker", "exited (0)", "worker-old"),
                                                purpose="luntu-worker"),
                    commands.resources.Resource("terminal-chat-old", ("terminal-chat", "exited (0)", "terminal-chat-old"),
                                                purpose="terminal")]), \
                mock.patch.object(commands.resources, "networks", return_value=[
                    commands.resources.Resource("old-net", ("default", "no", "old-net"), purpose="default"),
                    commands.resources.Resource("loaf_research-online", ("research-online", "no", "loaf_research-online"),
                                                purpose="research-online"),
                    commands.resources.Resource("loaf-terminal-connected", ("terminal-connected", "no", "loaf-terminal-connected"),
                                                purpose="terminal-connected")]), \
                mock.patch("loaf.commands.subprocess.run", return_value=mock.Mock(returncode=0, stdout="")):
            commands.run("resources.clean", {}, runtime, recorder)
        self.assertIn(["docker", "container", "rm", "old-one"], recorder.argv)
        self.assertNotIn("running-one", [name for call in recorder.argv for name in call])
        self.assertNotIn("worker-old", [name for call in recorder.argv for name in call])
        self.assertNotIn("terminal-chat-old", [name for call in recorder.argv for name in call])
        self.assertIn(["docker", "network", "rm", "old-net"], recorder.argv)
        self.assertNotIn("loaf_research-online", [name for call in recorder.argv for name in call])
        self.assertNotIn("loaf-terminal-connected", [name for call in recorder.argv for name in call])
        with mock.patch.object(commands.backups, "folder_of", return_value=self.project / "backup-one"), \
                mock.patch.object(commands.backups, "archive_of", return_value="archive") as archive_of, \
                mock.patch.object(commands.backups, "unlock_own", return_value=True), \
                mock.patch.object(commands.backups, "verify") as verify:
            commands.run("backup.verify", {"name": "backup-one"}, runtime, recorder)
        archive_of.assert_called_once()
        verify.assert_called_once_with("archive", "loaf")
        with mock.patch.object(commands.backups, "folder_of", return_value=self.project / "backup-one"), \
                mock.patch.object(commands.backups, "archive_of", side_effect=commands.backups.BackupError("no archive")):
            with self.assertRaisesRegex(commands.CommandError, "no archive"):
                commands.build_preview("backup.verify", {"type": "backup.verify", "name": "backup-one"}, self.view)
        with mock.patch.object(commands.backups, "folder_of", return_value=self.project / "backup-one"), \
                mock.patch.object(commands.backups, "archive_of", side_effect=commands.transfer.TransferError("bad archive")):
            with self.assertRaisesRegex(commands.CommandError, "bad archive"):
                commands.build_preview("backup.verify", {"type": "backup.verify", "name": "backup-one"}, self.view)
        # Guard image builds pass the APT build flag to Compose as well as build_command.
        self.store.save({"open_terminal.enabled": "true"})
        apt_view = self.make_view()
        body = commands.normalize("image.build", {"type": "image.build", "image": "terminal",
                                                  "with_apt_repos": True, "no_cache": True}, apt_view)
        compose = mock.Mock(build_apt_sources=False)
        safe_runtime = commands.Runtime(self.arguments, self.store, self.engine,
                                        compose_factory=lambda r, s: compose)
        with mock.patch.object(commands.cli, "build_command") as build:
            commands.run("image.build", body, safe_runtime, recorder)
        self.assertTrue(compose.build_apt_sources)
        self.assertTrue(build.call_args.args[0].with_apt_repos)
        self.assertTrue(build.call_args.args[0].no_cache)
        body = commands.normalize("images.upgrade", {"type": "images.upgrade", "with_apt_repos": True}, apt_view)
        compose = mock.Mock(build_apt_sources=False)
        safe_runtime = commands.Runtime(self.arguments, self.store, self.engine,
                                        compose_factory=lambda r, s: compose)
        with mock.patch.object(commands.cli, "build_command") as build:
            commands.run("images.upgrade", body, safe_runtime, recorder)
        self.assertTrue(compose.build_apt_sources)
        self.assertTrue(build.call_args.args[0].with_apt_repos)

    def test_models_restore_requires_online_and_missing_defaults(self):
        with self.assertRaisesRegex(commands.CommandError, "offline"):
            commands.build_preview("models.restore", {"type": "models.restore"}, self.offline())
        view = self.online()
        listed = view.default_models()
        missing = [model.ollama_name for model in listed.chat] + [model.name for model in listed.research]
        self.assertTrue(missing, "the shipped models.ini lists at least one default model")
        with mock.patch.object(system.View, "inventory", return_value=self.inventory()):
            preview = commands.build_preview("models.restore", {"type": "models.restore"}, view)
            self.assertEqual(preview["title"], "Restore the default models?")
            self.assertEqual(preview["text"], f"loaf downloads {' and '.join(missing)} again.")
        present = self.inventory(
            chat=[{"name": model.ollama_name, "source": "hf", "size": 10, "time": None} for model in listed.chat],
            research=[{"name": model.name, "path": f"/models/{model.name}", "source": "hf", "size": 20, "time": None}
                      for model in listed.research])
        with mock.patch.object(system.View, "inventory", return_value=present):
            with self.assertRaisesRegex(commands.CommandError, "No default model is missing"):
                commands.build_preview("models.restore", {"type": "models.restore"}, view)

    def test_command_text_matches_the_activity_request_format(self):
        self.assertEqual(commands.command_text("service.stop", {"service": "telemetry"}),
                         "service.stop telemetry")
        self.assertEqual(commands.command_text("model.rename", {"kind": "chat", "name": "old", "new": "new"}),
                         "model.rename chat old new")
        self.assertEqual(commands.command_text("config.save", {"changes": {"openwebui.port": "3001"}}), "config.save")
        self.assertEqual(commands.command_text("secret.show", {"secret": "luntu-guard-key"}),
                         "secret.show luntu-guard-key")


if __name__ == "__main__":
    unittest.main()
