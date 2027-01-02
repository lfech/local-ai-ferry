"""The host commands beside Luntu: activity, accounts, research jobs, removal by name, and leftovers of older releases."""

from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from loaf import accounts, activity, cli, config, dockeraccess, interrupts, luntu, pins, resources, store, training, transfer
from tests import StockDefaultsTestCase

ADMIN = {"id": "admin", "name": "admin", "permissions": list(accounts.ALL), "blocked": False}
EVA = {"id": "eva", "name": "eva", "permissions": ["r.view"], "blocked": False}


class HostCase(StockDefaultsTestCase):
    """A project whose settings database answers from self.stored, without Docker."""

    def setUp(self):
        folder = TemporaryDirectory(prefix="loaf-host-commands-")
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name).resolve()
        self.config = self.project / "config"
        self.config.mkdir()
        (self.config / "luntu.ini").write_text("[luntu]\nenabled = true\n", encoding="utf-8")
        self.stored = {"luntu.enabled": "true"}
        self.database = Mock()
        self.database.accounts.return_value = [ADMIN, EVA]
        for name, value in (("stored_settings", Mock(side_effect=lambda *_: self.stored)), ("has_store", Mock(return_value=True)),
                            ("volume_exists", Mock(return_value=True)), ("image_exists", Mock(return_value=True)),
                            ("remote", Mock(return_value=self.database))):
            replaced = patch.object(luntu, name, value)
            replaced.start()
            self.addCleanup(replaced.stop)
        self.addCleanup(luntu.clear_settings_cache)

    def invoke(self, *arguments):
        """The exit status and the printed text of one command; a usage error counts as status 2."""
        with redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()) as errors:
            try:
                code = cli.main(["--project-dir", str(self.project), *arguments])
            except SystemExit as exc:
                code = exc.code
        return code, output.getvalue(), errors.getvalue()


class StopTests(unittest.TestCase):
    WORKER = {"Config": {"Labels": {"loaf.luntu.namespace": "test", "loaf.luntu.job": "r1", "loaf.luntu.type": "train-sft"}},
              "State": {"Status": "running"}}

    def stop(self, names, *, dry_run=False, **docker):
        scope = SimpleNamespace(namespace="test", project_dir=Path("/project"))
        with patch.object(cli, "execute_plan") as executed, patch.object(resources, "labeled_ids", **docker) as listed, \
             patch.object(resources, "inspect", return_value=[self.WORKER]), redirect_stdout(io.StringIO()) as output:
            self.assertEqual(cli.stop_command(SimpleNamespace(dry_run=dry_run), scope, Mock(), names,
                                              remove_containers=False), 0)
        executed.assert_called_once()
        return output.getvalue(), listed

    def test_a_stop_of_luntu_or_its_runner_names_the_trainings_that_stay(self):
        luntu_note = "1 running training (train-sft r1) stays: the next start of Luntu takes it over, and you can cancel it there."
        runner_note = ("1 running training (train-sft r1) stays: the next start of the job runner takes it over, "
                       "and you can cancel it in Luntu.")
        for names, note in (([], luntu_note), (["luntu"], luntu_note), (["all"], runner_note), (["research"], runner_note),
                            (["runner"], runner_note)):
            for dry_run in (False, True):
                with self.subTest(names=names, dry_run=dry_run):
                    output, _ = self.stop(names, dry_run=dry_run, return_value={"c1"})
                    self.assertIn(note, output)
                    self.assertEqual("stopped" in output, not dry_run)

    # Like Luntu's own Stop, `loaf stop luntu` stops the job runner too; the trainings go on in their workers.
    def test_a_stop_of_luntu_stops_its_job_runner(self):
        for dry_run in (False, True):
            with self.subTest(dry_run=dry_run), patch.object(cli, "execute_plan") as executed, \
                    patch.object(resources, "labeled_ids", return_value=set()), redirect_stdout(io.StringIO()) as output:
                cli.stop_command(SimpleNamespace(dry_run=dry_run), SimpleNamespace(namespace="test", project_dir=Path("/p")),
                                 Mock(), ["luntu"], remove_containers=True)
            step, = executed.call_args.args[1]
            self.assertIn("luntu-runner", step.arguments)
            self.assertIn("luntu-ui", step.arguments)
            self.assertIs(executed.call_args.kwargs["dry_run"], dry_run)
            if not dry_run:
                self.assertIn("Job runner, Luntu: stopped and the containers removed.", output.getvalue())
        # Other stops leave the runner alone.
        with patch.object(cli, "execute_plan") as executed, redirect_stdout(io.StringIO()):
            cli.stop_command(SimpleNamespace(dry_run=True), SimpleNamespace(namespace="test", project_dir=Path("/p")),
                             Mock(), ["webui"], remove_containers=True)
        self.assertNotIn("luntu-runner", executed.call_args.args[1][0].arguments)

    def test_other_stops_say_nothing_about_trainings(self):
        output, listed = self.stop(["webui"], return_value={"c1"})
        self.assertNotIn("training", output)
        listed.assert_not_called()
        # Docker that does not answer costs the note, not the stop.
        self.assertNotIn("training", self.stop([], side_effect=subprocess.CalledProcessError(1, "docker"))[0])


# CTL-12
class ActivityTests(HostCase):
    def test_a_change_is_recorded_with_its_result_and_docker_commands(self):
        def stop(*_, **__):
            cli.report_command(["docker", "compose", "stop"])
            return 0

        with patch.object(cli, "stop_command", side_effect=stop):
            self.assertEqual(self.invoke("stop", "webui")[0], 0)
        account, kind, _, title, docker, status, result = self.database.add_command.call_args.args
        self.assertTrue(account.endswith("host)") or account == "host")
        self.assertEqual((kind, docker, status), ("loaf", ["docker compose stop"], "done"))
        self.assertEqual(title, "loaf stop webui")
        self.assertEqual(activity.title(["--namespace=x", "--system", "run", "--config-dir", "a b", "chat"]), "loaf run chat")
        self.assertIn("done in", result)
        self.assertIsNone(cli.command_listener)

    # Everybody with the permission s.view reads the list.
    def test_local_paths_show_only_their_last_part(self):
        for typed, shown in ((("import", "--archive", "/home/eva/private/loaf.tar.gz"), "loaf import --archive loaf.tar.gz"),
                             (("export", "--backup-dir=/home/eva/x/", "chats"), "loaf export --backup-dir=x chats"),
                             (("import", "--archive", "../../eva/a b"), "loaf import --archive 'a b'"),
                             (("model", "export", "m", "--to", "~/out"), "loaf model export m --to out"),
                             (("model", "import", "/"), "loaf model import /"),
                             (("model", "download", "qwen/qwen3"), "loaf model download qwen/qwen3"),
                             (("docker", "rm", "loaf/webui:latest"), "loaf docker rm loaf/webui:latest"),
                             (("model", "download", "https://example.org/a/b"), "loaf model download https://example.org/a/b")):
            with self.subTest(typed=typed):
                self.assertEqual(activity.title(typed), shown)

    def test_a_failed_change_keeps_its_message(self):
        with patch.object(cli, "stop_command", side_effect=config.ConfigError("no such thing")):
            self.assertEqual(self.invoke("stop")[0], 1)
        self.assertEqual(self.database.add_command.call_args.args[5:], ("failed", "no such thing"))

    def test_nothing_is_recorded_without_a_change(self):
        with patch.object(cli, "stop_command", return_value=0), patch.object(cli, "status_command", return_value=0):
            self.invoke("stop", "--dry-run")
            self.invoke("status")
            self.invoke("stop", "nonsense")
            self.invoke("research", "ui-account")
        # A declined question ends with status 1 and no message.
        with patch.object(cli, "stop_command", return_value=1):
            self.invoke("stop")
        with patch.object(cli.luntu_api, "call", return_value=(200, {})):
            self.invoke("research", "api", "POST", "/api/x", '{"password": "secret"}')
        # Without a database or after the removal of its volume, no helper may create the volume again.
        with patch.object(cli, "stop_command", return_value=0):
            luntu.volume_exists.return_value = False
            self.invoke("stop")
            luntu.volume_exists.return_value, self.stored = True, None
            self.invoke("stop")
        self.database.add_command.assert_not_called()

    def test_a_recording_failure_does_not_fail_the_command(self):
        self.database.add_command.side_effect = luntu.LuntuError("the image is older")
        with patch.object(cli, "stop_command", return_value=0):
            code, _, errors = self.invoke("stop", "-v")
        self.assertEqual(code, 0)
        self.assertIn("Note: Luntu's activity list does not show this command. the image is older", errors)

    def test_activity_lists_commands_and_audit_events_newest_first(self):
        self.database.commands.return_value = [
            {"time": "2026-12-22T10:00:00Z", "account": "admin", "status": "failed", "title": "Start webui",
             "result": "no image", "docker": ["docker compose up"]}]
        self.database.audit_events.return_value = [
            {"id": 1, "time": "2026-12-22T11:00:00Z", "kind": "sign-in", "account": "eva", "detail": {"result": "ok"}},
            {"id": 2, "time": "2026-12-22T09:00:00Z", "kind": "sign-in", "account": "a-gone", "account_name": "maria",
             "detail": {"result": "ok"}}]
        code, output, _ = self.invoke("activity")
        self.assertEqual(code, 0)
        self.assertLess(output.index("sign-in result=ok"), output.index("Start webui"))
        self.assertIn("no image", output)
        self.assertIn("maria", output)  # a deleted account keeps the name of the event
        self.assertNotIn("a-gone", output)
        self.assertNotIn("docker compose up", output)
        self.assertIn("docker compose up", self.invoke("activity", "-v")[1])
        luntu.has_store.return_value = False
        self.assertEqual(self.invoke("activity")[0], 1)
        self.assertEqual(self.invoke("activity", "more")[0], 2)

    def test_the_guard_offers_every_method_that_the_host_needs(self):
        self.assertLessEqual({"add_command", "commands", "audit_events", "accounts", "change_account"}, set(store.Store.REMOTE))


# CTL-10, RUI-3
class AccountTests(HostCase):
    def test_accounts_are_listed_with_their_roles(self):
        self.database.accounts.return_value = [ADMIN, {**EVA, "blocked": True}]
        code, output, _ = self.invoke("research", "ui-account")
        self.assertEqual(code, 0)
        self.assertRegex(output, r"admin +Administrator\n")
        self.assertRegex(output, r"eva +Custom +blocked\n")

    def test_changes_keep_the_password(self):
        code, output, _ = self.invoke("research", "ui-account", "eva", "--role", "viewer", "--rename", "ewa", "--block")
        self.assertEqual(code, 0)
        self.database.change_account.assert_called_once_with(
            "eva", {"name": "ewa", "permissions": ["r.all", "s.view"], "blocked": True})
        self.assertIn("its role is Viewer", output)
        self.database.replace_password.assert_not_called()

    def test_refused_changes_reach_no_account(self):
        for arguments, message in (
                (("admin", "--block"), "last administrator"), (("admin", "--role", "Viewer"), "last administrator"),
                (("nobody", "--unblock"), "no account nobody"), (("eva", "--rename", "Eva!"), "account name uses"),
                (("eva", "--rename", ""), "account name uses"),
                (("eva", "--role", "king"), "no role king"), (("--block",), "needs the NAME"),
                (("eva", "--block", "--remove"), "Omit the other changes")):
            with self.subTest(arguments=arguments):
                code, _, errors = self.invoke("research", "ui-account", *arguments)
                self.assertIn(code, (1, 2))
                self.assertIn(message, errors)
        self.assertIn("only supported by research ui-account", self.invoke("status", "--block")[2])
        self.database.change_account.assert_not_called()
        self.database.add_account.assert_not_called()
        self.database.replace_password.assert_not_called()

    def test_a_new_account_takes_the_role(self):
        with patch.object(cli, "show_generated_password"), patch.object(accounts, "hash_password", return_value="hash"):
            self.assertEqual(self.invoke("research", "ui-account", "max", "--role", "Operator")[0], 0)
        operator = dict((entry[0], entry[1]) for entry in accounts.ROLES)["Operator"]
        self.database.add_account.assert_called_once_with("max", "hash", list(operator))


class JobTests(HostCase):
    @staticmethod
    def job(status, **fields):
        return 200, {"id": "r1", "type": "train", "status": status, "title": "First", "created": "2026-12-22T10:00:00Z",
                     "progress": None, "error": None, **fields}

    def answers(self, *answers):
        call = patch.object(cli.luntu_api, "call", side_effect=list(answers))
        sleep = patch.object(cli.time, "sleep")
        self.addCleanup(call.stop)
        self.addCleanup(sleep.stop)
        sleep.start()
        return call.start()

    def test_jobs_are_listed_for_the_selected_account(self):
        call = self.answers((200, [self.job("running", progress=0.25)[1]]), (200, []))
        code, output, _ = self.invoke("research", "jobs", "--account", "eva")
        self.assertEqual(code, 0)
        self.assertRegex(output, r"r1 +train +running 25% +2026-12-22 10:00:00 +First")
        self.assertEqual(call.call_args.args[2:5], ("eva", "GET", "/api/runs"))
        self.assertIn("no research jobs", self.invoke("research", "jobs")[1])

    def test_wait_ends_with_the_result_of_the_job(self):
        self.answers(self.job("queued"), self.job("running"), luntu.LuntuError("away"), (502, {"error": "x"}),
                     self.job("succeeded"))
        code, output, _ = self.invoke("research", "wait", "r1")
        self.assertEqual((code, output.splitlines()), (0, ["r1: queued", "r1: running", "r1: succeeded"]))

    def test_wait_fails_for_failed_cancelled_unknown_and_unreachable_jobs(self):
        for answers, message in (
                ([self.job("failed", error="out of memory")], "r1: failed. out of memory"),
                ([self.job("cancelled")], "r1: cancelled"), ([self.job("missing")], "its folder is gone"),
                ([(404, {"error": "no such run"})], "no such run"), ([luntu.LuntuError("away")], "away"),
                ([self.job("running"), *[luntu.LuntuError("away")] * cli.JOB_RETRIES], "away")):
            with self.subTest(message=message), patch.object(cli.luntu_api, "call", side_effect=answers), \
                    patch.object(cli.time, "sleep"):
                code, _, errors = self.invoke("research", "wait", "r1")
                self.assertEqual(code, 1)
                self.assertIn(message, errors)

    def test_cancel_and_invalid_ids(self):
        call = self.answers(self.job("cancelled"), (409, {"error": "the run is succeeded"}))
        self.assertIn("r1: cancelled", self.invoke("research", "cancel", "r1")[1])
        self.assertEqual(call.call_args.args[3:5], ("POST", "/api/runs/r1/cancel"))
        code, _, errors = self.invoke("research", "cancel", "r1")
        self.assertEqual(code, 1)
        self.assertIn("the run is succeeded", errors)
        for identifier in ("../projects", "a/b", "a?b"):
            self.assertIn("is no job ID", self.invoke("research", "cancel", identifier)[2])
        self.assertEqual(call.call_count, 2)
        self.assertEqual(self.invoke("research", "wait")[0], 2)
        self.assertEqual(self.invoke("research", "jobs", "--file", "a=b")[0], 2)


# DCK-1, CTL-5, CTL-6
class NamedResourceTests(HostCase):
    def setUp(self):
        super().setUp()
        self.stored = None
        item = resources.Resource
        self.found = {"containers": [item("loaf-webui-1", ("webui", "running", "loaf-webui-1"), purpose="compose")],
                      "images": [item("loaf/webui:latest", ("loaf/webui:latest", "1GB", "now", "0123"))],
                      "volumes": [item("loaf-luntu", ("local", "loaf-luntu")), item("loaf-chats", ("local", "loaf-chats"))], "networks": []}
        self.users, self.calls = "", []
        for name, value in (("inventory", lambda _: self.found), ("docker_output", lambda _: self.users),
                            ("run", lambda arguments, **_: self.calls.append(list(arguments)))):
            replaced = patch.object(resources, name, value)
            replaced.start()
            self.addCleanup(replaced.stop)

    def test_a_name_removes_only_this_resource(self):
        self.assertEqual(self.invoke("docker", "rm", "loaf-chats", "--dry-run")[0], 0)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.invoke("docker", "rm", "loaf-chats", "--force")[0], 0)
        self.assertEqual(self.calls, [["volume", "rm", "loaf-chats"]])

    def test_the_question_names_the_data_that_is_lost(self):
        chat = resources.Resource("loaf-terminal-chat-1", ("terminal-chat", "running", "loaf-terminal-chat-1"), purpose="terminal")
        self.found["containers"].append(chat)
        self.found["volumes"][1] = resources.Resource("loaf-chats", ("Open WebUI accounts and chats", "local", "loaf-chats"))
        for name, text in (("loaf-chats", "This deletes: loaf-chats (Open WebUI accounts and chats). It cannot be undone."),
                           (chat.name, f"This deletes: {chat.name} (what this chat installed"), ("loaf-webui-1", None),
                           ("loaf/webui:latest", None)):
            with self.subTest(name=name), patch.object(cli.sys, "stdin", io.StringIO()):
                code, output, _ = self.invoke("docker", "rm", name)
                self.assertEqual((code, self.calls), (1, []))
                self.assertIn(text or "", output)
                self.assertEqual("cannot be undone" in output, text is not None)

    def test_foreign_protected_used_and_unconfirmed_names_remove_nothing(self):
        for users, names, message in (("", ("loaf-v2-chats",), "has no container, image, volume or network loaf-v2-chats"),
                                      ("", ("loaf-chats", "other"), "other"), ("", ("loaf-luntu",), "settings and secrets"),
                                      ("loaf-webui-1 loaf/webui:latest\n", ("loaf-chats",), "in use by loaf-webui-1"),
                                      ("loaf-webui-1 loaf/webui:latest\n", ("loaf/webui:latest",), "in use by loaf-webui-1"),
                                      ("", ("volume",), "Did you mean volumes?"), ("", ("volumes", "loaf-chats"), "resource type")):
            with self.subTest(names=names):
                self.users = users
                code, _, errors = self.invoke("docker", "rm", *names, "--force")
                self.assertIn(code, (1, 2))
                self.assertIn(message, errors)
        self.users = ""
        with patch.object(cli.sys, "stdin", io.StringIO()):
            self.assertEqual(self.invoke("docker", "rm", "loaf-chats")[0], 1)
        self.assertEqual(self.calls, [])

    def test_a_tag_goes_although_a_container_of_another_tag_shares_the_image(self):
        self.users = "loaf-v2-webui-1 loaf/webui:v2\n"
        self.assertEqual(self.invoke("docker", "rm", "loaf/webui:latest", "--force")[0], 0)
        self.assertEqual(self.calls, [["image", "rm", "loaf/webui:latest"]])

    def test_prune_keeps_running_containers_reserved_networks_and_the_shared_cache(self):
        item = resources.Resource
        old = item("loaf-old-1", ("webui", "exited (0)", "loaf-old-1"), purpose="compose")
        reserved = next(iter(resources.RESERVED_NETWORKS))
        networks = [item("loaf_old", ("old", "no", "loaf_old"), purpose="old"), item("loaf_kept", ("kept", "no", "loaf_kept"), purpose=reserved)]
        with patch.object(resources, "containers", return_value=[*self.found["containers"], old]), \
                patch.object(resources, "networks", return_value=networks), \
                patch.object(resources, "docker_output",
                             side_effect=lambda command: "loaf-webui-1\n" if command == ["ps", "--format", "{{.Names}}"] else ""):
            code, output, _ = self.invoke("docker", "prune", "--dry-run", "--cache")
            self.assertEqual((code, self.calls), (0, []))
            self.assertIn("every project on this host", output)
            self.assertEqual(self.invoke("docker", "prune", "--force")[0], 0)
        self.assertIn("loaf-old-1", str(self.calls))
        self.assertIn("loaf_old", str(self.calls))
        for kept in ("loaf-webui-1", "loaf_kept", "builder", "buildx"):
            self.assertNotIn(kept, str(self.calls))
        self.assertEqual(self.invoke("docker", "rm", "volumes", "--cache")[0], 2)

    # --cache clears Ollama's GPU kernel cache in the model volume, but only while no Ollama uses the volume.
    def test_prune_cache_clears_the_gpu_kernel_cache_only_while_ollama_is_stopped(self):
        for running, volume, cleared in (("", "loaf-models\n", True), ("0123abcd\n", "loaf-models\n", False),
                                         ("", "loaf-models-research\n", False)):
            answers = {"volume": volume, "image": "4567ef\n", "ps": running}
            with self.subTest(running=bool(running), volume=volume.strip()), \
                    patch.object(resources, "leftovers", return_value={"containers": [], "images": [], "networks": []}), \
                    patch.object(resources, "docker_output", side_effect=lambda command: answers[command[0]]):
                self.calls.clear()
                code, output, _ = self.invoke("docker", "prune", "--dry-run", "--cache")
                self.assertEqual((code, self.calls), (0, []))
                self.assertIn("GPU kernel cache" if volume == "loaf-models\n" else "", output)
                self.assertEqual("stays, because Ollama runs" in output, bool(running))
                self.assertEqual(self.invoke("docker", "prune", "--cache", "--force")[0], 0)
                helpers = [call for call in self.calls if call[0] == "run"]
                self.assertEqual(bool(helpers), cleared)
                if cleared:
                    helper, = helpers
                    self.assertIn("type=volume,source=loaf-models,target=/ollama,volume-nocopy", helper)
                    self.assertEqual(helper[-3:], ["-rf", "--", "/ollama/cache"])
                    self.assertEqual(helper[helper.index("--network") + 1], "none")
                self.assertIn(["builder", "prune", "--force"], self.calls)


# What releases before v0.13 left behind (GEN-4).
class FormerReleaseTests(HostCase):
    def test_an_old_settings_file_only_stops_loaf_when_it_selects_another_deployment(self):
        old = self.config / "config.ini"
        old.write_text("[launcher]\nnamespace = team\n", encoding="utf-8")
        with patch.object(cli, "stop_command", return_value=0) as stop:
            code, _, errors = self.invoke("stop")
            self.assertIn(code, (1, 2))
            self.assertIn("cli.ini", errors)
            stop.assert_not_called()
            code, _, errors = self.invoke("stop", "--namespace", "team")
            self.assertEqual(code, 0)
            self.assertIn("no longer reads", errors)
            old.write_text("[webui]\nport = 1\n", encoding="utf-8")
            code, _, errors = self.invoke("stop")
            self.assertEqual(code, 0)
            self.assertIn("no longer reads", errors)

    def test_config_list_names_the_values_stored_under_former_names(self):
        self.stored = {"webui.port": "9999", "openwebui.port": "8818"}
        code, output, errors = self.invoke("config", "list")
        self.assertEqual(code, 0)
        self.assertIn("webui.port = 9999, now openwebui.port = 8818", errors)
        self.assertGreater(output.index("9999"), output.index("No longer used"))
        self.assertGreater(output.index("No longer used"), output.index("openwebui"))

    def report(self):
        scope = SimpleNamespace(project_dir=self.project, namespace="loaf", layer_dirs=(), system_mode=False)
        with redirect_stderr(io.StringIO()) as errors:
            cli.report_unused_settings(scope)
        return errors.getvalue()

    def test_a_start_reports_each_difference_once(self):
        database = store.Store(str(self.project / "loaf.db"))
        self.addCleanup(database.close)
        luntu.remote.return_value = database
        self.stored = {"webui.port": "9999", "openwebui.port": "8818"}
        self.assertIn("webui.port = 9999, now openwebui.port = 8818", self.report())
        self.assertEqual(self.report(), "")
        # A new difference is reported alone, a changed value again.
        self.stored |= {"webui.image_generation": "true", "openwebui.image_generation": "false"}
        output = self.report()
        self.assertIn("webui.image_generation", output)
        self.assertNotIn("9999", output)
        self.stored["openwebui.port"] = "8820"
        self.assertIn("now openwebui.port = 8820", self.report())
        self.assertEqual(self.report(), "")
        database.set_facts({cli.REPORTED_SETTINGS: "broken"})
        self.assertIn("9999", self.report())

    # IMG-4: run and restart name each new pin of a release once; a pin of a later release is named again.
    def test_a_start_names_each_new_image_pin_once(self):
        database = store.Store(str(self.project / "loaf.db"))
        self.addCleanup(database.close)
        luntu.remote.return_value = database
        scope = SimpleNamespace(project_dir=self.project, namespace="loaf", layer_dirs=(), system_mode=False)
        worker = {"image": "swift", "name": "swift_image", "field": "swift_image", "label": "MS-SWIFT worker",
                  "current": "python:3.12-slim", "shipped": "python:3.14-slim", "state": pins.OFFERED}
        own = {**worker, "field": "webui_image", "label": "Open WebUI", "state": pins.OWN}
        entries = [worker, own]

        def report():
            with patch.object(cli, "pin_report", return_value=entries), redirect_stderr(io.StringIO()) as errors:
                cli.report_new_pins(scope)
            return errors.getvalue()

        first = report()
        self.assertIn("ships new image pins for MS-SWIFT worker.", first)
        self.assertNotIn("Open WebUI", first)
        self.assertEqual(report(), "")
        entries[0] = {**worker, "shipped": "python:3.15-slim"}
        self.assertIn("MS-SWIFT worker", report())
        self.assertEqual(report(), "")
        database.set_facts({cli.REPORTED_PINS: "broken"})
        self.assertIn("MS-SWIFT worker", report())
        entries[0] = {**worker, "state": pins.KEPT}
        self.assertEqual(report(), "")

    def test_a_difference_that_cannot_be_recorded_is_not_printed_and_fails_nothing(self):
        self.stored = {"webui.port": "9999", "openwebui.port": "8818"}
        self.database.facts.return_value = {}
        for error in (luntu.LuntuError("older image"), store.StoreError("locked"), OSError("no docker")):
            with self.subTest(error=error):
                self.database.set_facts.side_effect = error
                self.assertEqual(self.report(), "")
        self.database.set_facts.side_effect = None
        self.stored = {"openwebui.port": "8818"}
        self.database.reset_mock()
        self.assertEqual(self.report(), "")
        self.database.facts.assert_not_called()

    def test_only_a_completed_start_from_the_host_reports(self):
        def start(*arguments, guard=False, error=None):
            with patch.object(cli, "start_luntu", side_effect=error or (lambda args, scope, *_, **__: scope)), \
                    patch.object(luntu, "in_guard", return_value=guard), patch.object(cli, "remember_run"), \
                    patch.object(cli, "running_services", return_value=set()), \
                    patch.object(cli, "report_unused_settings") as report, patch.object(cli, "report_new_pins") as pins:
                code = self.invoke(*arguments)[0]
                self.assertEqual(pins.call_count, report.call_count)
                return code, report.call_count
        self.assertEqual(start("run", "luntu"), (0, 1))
        self.assertEqual(start("restart", "luntu"), (0, 1))
        self.assertEqual(start("run", "luntu", "--dry-run"), (0, 0))
        self.assertEqual(start("run", "luntu", guard=True), (0, 0))
        self.assertEqual(start("run", "luntu", error=luntu.LuntuError("no start")), (1, 0))

    def test_equal_values_under_former_names_need_no_warning(self):
        self.assertEqual(config.unused_values({"webui.port": "8818", "openwebui.port": "8818"}), [])
        self.assertEqual(config.unused_values({"webui.image_generation": "TRUE", "openwebui.image_generation": "true"}), [])
        self.assertEqual(len(config.unused_values({"webui.image_generation": "TRUE", "openwebui.image_generation": "false"})), 1)

    def test_unreadable_settings_stop_all_but_the_repairing_commands(self):
        error = luntu.LuntuError("The image is missing. Build it with 'loaf build luntu'.")
        with patch.object(luntu, "stored_settings", side_effect=error), patch.object(cli, "build_command", return_value=0) as build, \
                patch.object(cli, "stop_command", return_value=0) as stop:
            code, _, errors = self.invoke("stop")
            self.assertEqual(code, 1)
            self.assertIn("loaf build luntu", errors)
            stop.assert_not_called()
            code, _, errors = self.invoke("build")
            self.assertEqual(code, 0)
            self.assertIn("not those pinned in Luntu", errors)
            self.assertNotIn("pinned", self.invoke("build", "luntu")[2])
            self.assertEqual(build.call_count, 2)
        self.database.add_command.assert_not_called()

    # Without Docker, build and docker stop at the one explanation; a preview goes on.
    def test_build_stops_when_docker_refuses_the_account(self):
        error = luntu.DockerUnreachable("This session may not use Docker yet.")
        with patch.object(luntu, "stored_settings", side_effect=error), patch.object(cli, "build_command", return_value=0) as build:
            code, _, errors = self.invoke("build")
            self.assertEqual((code, errors.count("may not use Docker")), (1, 1))
            self.assertNotIn("defaults", errors)
            build.assert_not_called()
            self.assertEqual(self.invoke("build", "--dry-run")[0], 0)

    def test_a_silent_docker_daemon_is_no_missing_database(self):
        real = luntu_volume_exists
        for code, output, expected in ((0, "loaf-luntu\n", True), (0, "loaf-luntu-copy\n", False), (0, "", False)):
            with patch.object(luntu.subprocess, "run", return_value=subprocess.CompletedProcess([], code, output, "")):
                self.assertEqual(real(self.project, "loaf"), expected)
        with patch.object(luntu.subprocess, "run",
                          return_value=subprocess.CompletedProcess([], 1, "", "Cannot connect to the Docker daemon")), \
                self.assertRaisesRegex(luntu.DockerUnreachable, "Docker is not running"):
            real(self.project, "loaf")
        with patch.object(luntu.subprocess, "run", side_effect=FileNotFoundError):
            self.assertFalse(real(self.project, "loaf"))

    def test_an_export_with_former_settings_is_refused_only_when_they_are_wanted(self):
        archive = SimpleNamespace(manifest={"loaf": "0.12.0"}, items={
            "config": {"members": [{"path": transfer.SETTINGS}]}, "models": {"members": []}})
        transfer.check_settings_release(archive, ("models",))
        with self.assertRaisesRegex(transfer.FormerSettings, "loaf 0.12.0 can import them"):
            transfer.check_settings_release(archive, ("models", "config"))
        archive.manifest["loaf"] = "0.13.1"
        transfer.check_settings_release(archive, ("config",))

    def test_former_sections_beside_the_current_ones_are_left_out(self):
        with redirect_stderr(io.StringIO()) as errors:
            found = transfer.read_settings(b"[webui]\nport = 9999\n[openwebui]\nport = 8819\n")
        self.assertEqual(found, {"openwebui.port": "8819"})
        self.assertIn("[webui]", errors.getvalue())
        with self.assertRaises(transfer.FormerSettings):
            transfer.read_settings(b"[webui]\nport = 9999\n")
        with self.assertRaises(transfer.TransferError):
            transfer.read_settings(b"[unheard]\nport = 9999\n")

    def test_a_setting_that_this_release_dropped_does_not_stop_an_import(self):
        with redirect_stderr(io.StringIO()) as errors:
            found = transfer.read_settings(transfer.current_settings(
                b"[openwebui]\nport = 8819\nsubagents_background = true\n"))
        self.assertEqual(found, {"openwebui.port": "8819"})
        self.assertIn("subagents_background", errors.getvalue())


class DockerAccessTests(unittest.TestCase):
    OLD = ('permission denied while trying to connect to the Docker daemon socket at unix:///var/run/docker.sock: '
           'Head "http://%2Fvar%2Frun%2Fdocker.sock/_ping": dial unix /var/run/docker.sock: connect: permission denied')
    NEW = "permission denied while trying to connect to the docker API at unix:///var/run/docker.sock"

    def explain(self, error, *, group="docker", members=(), wsl=False):
        account = SimpleNamespace(pw_name="ada", pw_gid=1000)
        with patch.object(dockeraccess.os, "stat", return_value=SimpleNamespace(st_gid=103)), \
                patch.object(dockeraccess.grp, "getgrgid",
                             return_value=SimpleNamespace(gr_name=group, gr_gid=103, gr_mem=list(members))), \
                patch.object(dockeraccess.pwd, "getpwuid", return_value=account), \
                patch.object(dockeraccess, "on_wsl", return_value=wsl):
            return dockeraccess.problem(error)

    def test_a_refused_socket_says_what_to_do(self):
        for error in (self.OLD, self.NEW):
            with self.subTest(error):
                text = self.explain(error, members=["ada"])
                self.assertIn("ada is in the group docker, but the session started", text)
                self.assertIn("newgrp docker", text)
                self.assertNotIn("usermod", text)
                self.assertNotIn("wsl", text)
                self.assertIn("sudo usermod -aG docker ada", self.explain(error))
        self.assertIn("wsl --shutdown", self.explain(self.OLD, members=["ada"], wsl=True))
        self.assertIn("belongs to the group root", self.explain(self.OLD, group="root"))

    def test_other_errors_keep_their_text(self):
        self.assertIn("systemctl start docker", self.explain("Cannot connect to the Docker daemon at unix:///x. Is it running?"))
        self.assertIsNone(self.explain("open /srv/file: permission denied"))


luntu_volume_exists = luntu.volume_exists


# CTL-14
class BareRunTests(HostCase):
    """SRV-2: a bare run starts only Luntu; run last repeats the most recent explicit run, which alone is recorded."""

    def start(self, *arguments, recorded="offline all"):
        facts = Mock()
        facts.facts.return_value = {"last_run": recorded} if recorded else {}
        with patch.object(luntu, "open_store", return_value=facts), patch.object(luntu, "in_guard", return_value=False), \
                patch.object(cli, "start_luntu", side_effect=lambda args, scope, *_, **__: scope) as luntu_start, \
                patch.object(cli, "switch_mode", side_effect=lambda args, scope, *_, **__: scope) as switch, \
                patch.object(cli, "service_plan", return_value=[]) as plan, patch.object(cli, "prepare_services"), \
                patch.object(cli, "missing_images", return_value=[]), patch.object(transfer, "recover_import"), \
                patch.object(cli, "running_services", return_value=set()), patch.object(cli, "report_unused_settings"), \
                patch.object(cli, "report_new_pins"), patch.object(cli, "record_cpu"), patch.object(cli.acceleration, "overlay", return_value=None):
            code, output, errors = self.invoke(*arguments)
        self.assertEqual(code, 0, errors)
        self.written = [call.args[0]["last_run"] for call in facts.set_facts.call_args_list if "last_run" in call.args[0]]
        return output, luntu_start, switch, plan

    def test_a_bare_run_starts_only_luntu_also_after_a_mode_was_used(self):
        output, luntu_start, switch, plan = self.start("run")
        luntu_start.assert_called_once()
        switch.assert_not_called()
        self.assertEqual([call.args[1] for call in plan.call_args_list], [])
        self.assertIn("run all", output)
        self.assertEqual(self.written, [])

    def test_an_explicit_mode_or_group_still_starts_it_and_is_recorded(self):
        _, luntu_start, switch, _ = self.start("run", "offline")
        switch.assert_called_once()
        self.assertFalse(switch.call_args.args[3])
        luntu_start.assert_not_called()
        self.assertEqual(self.written, ["offline"])
        _, _, switch, plan = self.start("run", "chat", "insight")
        switch.assert_not_called()
        self.assertIn("ollama", plan.call_args.args[1])
        self.assertEqual(self.written, ["chat insight"])

    def test_run_last_repeats_the_recorded_run_and_records_nothing(self):
        _, luntu_start, switch, _ = self.start("run", "last", recorded="online")
        switch.assert_called_once()
        self.assertTrue(switch.call_args.args[3])
        self.assertEqual(self.written, [])
        _, _, switch, plan = self.start("run", "last", recorded="chat")
        switch.assert_not_called()
        self.assertIn("ollama", plan.call_args.args[1])
        self.assertEqual(self.written, [])

    def test_run_last_without_a_record_starts_luntu_alone(self):
        for recorded in (None, "unknown-service"):
            with self.subTest(recorded=recorded):
                _, luntu_start, switch, plan = self.start("run", "last", recorded=recorded)
                luntu_start.assert_called_once()
                switch.assert_not_called()
                self.assertEqual([call.args[1] for call in plan.call_args_list], [])
                self.assertEqual(self.written, [])

    def test_dry_runs_name_what_they_start_and_record_nothing(self):
        output, luntu_start, switch, plan = self.start("run", "--dry-run")
        luntu_start.assert_not_called()
        switch.assert_not_called()
        self.assertNotIn("Switch the deployment", output)
        self.assertEqual(plan.call_args.args[1], [])
        self.assertIn("Switch the deployment offline", self.start("run", "offline", "--dry-run")[0])
        output = self.start("run", "last", "--dry-run", recorded="online")[0]
        self.assertIn("Repeat the last run: ", output)
        self.assertIn("run online", output)
        self.assertIn("Switch the deployment online", output)
        self.assertIn("No run is recorded: start Luntu alone.", self.start("run", "last", "--dry-run", recorded=None)[0])
        self.assertEqual(self.written, [])

    def test_last_stands_alone_and_only_for_run(self):
        self.assertNotIn(cli.RUN_LAST, cli.services.NAMES)
        for arguments in (("run", "last", "chat"), ("restart", "last"), ("stop", "last")):
            with self.subTest(arguments=arguments), patch.object(cli, "start_command") as start, \
                    patch.object(cli, "stop_command") as stop:
                code, _, errors = self.invoke(*arguments)
                self.assertEqual(code, 2)
                self.assertIn("last", errors)
                start.assert_not_called()
                stop.assert_not_called()


class ExportFolderTests(HostCase):
    def setUp(self):
        super().setUp()
        self.stored = None
        self.exports = self.project / "exports"
        self.export = self.exports / "loaf-20261222-101010"
        self.export.mkdir(parents=True)
        self.manifest = {"format": 5}
        (self.export / "loaf.json").write_text(json.dumps(self.manifest), encoding="utf-8")

    def test_only_an_export_in_the_export_folder_is_deleted(self):
        other = self.project / "data"
        other.mkdir()
        for name in ("missing", str(other), "../data", ".", "..", str(self.exports / "..")):
            with self.subTest(name=name), patch.object(cli.backups, "delete_folder") as delete:
                code, _, errors = self.invoke("export", "--remove", "--archive", name, "--backup-dir", str(self.exports), "--yes")
                self.assertIn(code, (1, 2))
                self.assertIn("rror: ", errors)
                delete.assert_not_called()
        self.assertEqual(self.invoke("export", "--remove")[0], 2)
        self.assertEqual(self.invoke("export", "models", "--remove", "--archive", self.export.name)[0], 2)
        self.assertTrue(self.export.is_dir() and other.is_dir())

    def test_removal_asks_and_previews(self):
        arguments = ("export", "--remove", "--archive", self.export.name)
        with patch.object(cli.backups, "folder_of", return_value=self.export), \
                patch.object(cli.backups, "backup_dir", return_value=self.exports), \
                patch.object(cli.backups, "delete_folder") as delete:
            self.assertEqual(self.invoke(*arguments, "--dry-run")[0], 0)
            with patch.object(cli.sys, "stdin", io.StringIO()):
                self.assertEqual(self.invoke(*arguments)[0], 1)
            delete.assert_not_called()
            self.assertEqual(self.invoke(*arguments, "--yes")[0], 0)
            self.assertEqual(delete.call_args.args[1], self.export.name)

    def test_replace_is_an_import_option(self):
        self.assertIn("only supported by import", self.invoke("export", "--replace")[2])


class ReplacingImportTests(HostCase):
    def run_block(self, fail=False):
        args, compose = SimpleNamespace(mode="import"), Mock()
        scope = Mock(project_dir=self.project, namespace="loaf")
        events = []
        with patch.object(cli, "running_services", return_value={"ollama", "webui"}), \
                patch.object(cli, "stop_command", side_effect=lambda *a, **k: events.append(("stop", list(a[3])))), \
                patch.object(cli, "start_command", side_effect=lambda *a, **k: events.append(("start", list(a[3])))), \
                patch.object(cli, "replace", side_effect=lambda value, **_: value), \
                patch.object(cli.services, "blocked", return_value=None):
            try:
                with cli.services_stopped(args, scope, compose, True, timeout=1):
                    events.append("import")
                    if fail:
                        raise transfer.TransferError("broken")
            except transfer.TransferError:
                events.append("failed")
        return events

    def test_a_stop_that_a_signal_interrupts_starts_the_services_again(self):
        started = []
        with patch.object(cli, "running_services", return_value={"webui"}), \
                patch.object(cli, "stop_command", side_effect=interrupts.Interrupted()), \
                patch.object(cli, "start_command", side_effect=lambda *a, **_: started.append((list(a[3]), interrupts.requested()))), \
                patch.object(cli, "replace", side_effect=lambda value, **_: value), \
                patch.object(cli.services, "blocked", return_value=None), self.assertRaises(interrupts.Interrupted):
            interrupts.request()
            with cli.services_stopped(SimpleNamespace(mode="import"), Mock(project_dir=self.project, namespace="loaf"), Mock(),
                                      True, timeout=1):
                self.fail("the import must not run")
        self.assertEqual(started, [(["webui"], False)])

    # RST-6: nothing may serve or save volumes that an interrupted import has half replaced.
    def test_a_start_and_an_export_first_undo_an_interrupted_import(self):
        problem = transfer.TransferError("An earlier import was interrupted")
        with patch.object(transfer, "recover_import", side_effect=problem) as recover, \
                patch.object(cli, "start_luntu") as start, patch.object(cli, "execute_plan") as execute, \
                patch.object(cli, "running_services", return_value=set()), patch.object(transfer, "backup") as save, \
                patch.object(transfer, "release_executable", return_value=None), patch.object(cli, "package_script", return_value=None):
            code, _, errors = self.invoke("run", "luntu")
            self.assertEqual((code, recover.call_count), (1, 1), errors)
            self.assertIn("An earlier import was interrupted", errors)
            code, _, errors = self.invoke("export", "config", "--yes", "--backup-dir", str(self.project / "exports"))
            self.assertEqual((code, recover.call_count), (1, 2), errors)
            for untouched in (start, execute, save):
                untouched.assert_not_called()
            self.assertEqual(self.invoke("run", "luntu", "--dry-run")[0], 0)
            self.assertEqual(recover.call_count, 2)

    def test_running_services_stop_and_return_also_after_a_failure(self):
        names = [service.id for service in cli.services.SERVICES if service.id in ("ollama", "webui")]
        self.assertEqual(self.run_block(), [("stop", names), "import", ("start", names)])
        self.assertEqual(self.run_block(fail=True), [("stop", names), "import", ("start", names), "failed"])


# BAK-6
class ExportFailureTests(HostCase):
    def setUp(self):
        super().setUp()
        self.stored |= {"openwebui.enabled": "true"}
        self.running, self.events = {"ollama", "webui"}, []
        self.failure = transfer.TransferError("disk full")
        self.folder = self.project / "exports"

        def bundle(project, destination, prepare_services, **_):
            prepare_services()
            if self.failure:
                raise self.failure
            return {}

        def execute(compose, step, **_):
            self.events.append("stop")
            self.running = self.running & {"luntu"}

        for target, name, value in (
                (cli, "running_services", lambda _: set(self.running)), (cli.Compose, "execute", execute),
                (cli.Compose, "preview", lambda *_: None),
                (cli, "start_command", lambda args, scope, compose, names, **_: self.events.append(list(names))),
                (cli, "package_script", lambda _: None), (transfer, "release_executable", lambda _: Path("loaf")),
                (transfer, "check_export", lambda *_, **__: None), (transfer, "export_review", lambda *_, **__: "review"),
                (transfer, "previous_export", lambda *_: None), (transfer, "backup_bundle", bundle)):
            replaced = patch.object(target, name, value)
            replaced.start()
            self.addCleanup(replaced.stop)

    def export(self, *options):
        return self.invoke("export", "chats", "--yes", "--backup-dir", str(self.folder), *options)

    def test_a_failure_after_the_stop_starts_what_ran_before(self):
        self.running.add("luntu")
        for failure, code in ((transfer.TransferError("disk full"), 1), (OSError("no space"), 1),
                              (interrupts.Interrupted(), 143), (KeyboardInterrupt(), 130)):
            with self.subTest(failure=failure):
                self.running, self.events, self.failure = {"luntu", "ollama", "webui"}, [], failure
                status, _, errors = self.export()
                self.assertEqual((status, self.events), (code, ["stop", ["ollama", "webui"]]), errors)

    def test_a_complete_export_and_a_stopped_deployment_start_nothing(self):
        self.failure = None
        self.assertEqual((self.export()[0], self.events), (0, ["stop"]))
        self.running, self.events, self.failure = set(), [], transfer.TransferError("disk full")
        self.assertEqual((self.export()[0], self.events), (1, ["stop"]))

    def test_a_failing_start_keeps_the_first_error(self):
        with patch.object(cli, "start_command", side_effect=config.ConfigError("no image")):
            code, _, errors = self.export()
        self.assertEqual(code, 1)
        self.assertIn("could not start again: no image", errors)
        self.assertIn("Error: disk full", errors)

    def test_a_folder_that_cannot_be_written_stops_nothing(self):
        taken = self.project / "file"
        taken.write_text("")
        for folder, access in ((taken, True), (taken / "below", True), (self.folder / "new", False), (self.project, False)):
            self.folder = folder
            for options in ((), ("--dry-run",)):
                with self.subTest(folder=folder, options=options), \
                        patch.object(cli.backups.os, "access", return_value=access):
                    code, _, errors = self.export(*options)
                    self.assertEqual((code, self.events), (1, []))
                    for text in (str(folder), "--backup-dir", "[transfer] backup_dir"):
                        self.assertIn(text, errors)
        self.assertEqual(taken.read_text(), "")


class CheckpointListTests(unittest.TestCase):
    # An export of a promoted model has no checkpoint in its manifest.
    def test_exports_without_a_checkpoint_are_described(self):
        self.assertEqual(training.export_origin({"checkpoint": {"path": "output/a/checkpoint-5"}}),
                         "checkpoint output/a/checkpoint-5")
        self.assertEqual(training.export_origin({"model": {"name": "qwen"}}), "research model qwen")


if __name__ == "__main__":
    unittest.main()
