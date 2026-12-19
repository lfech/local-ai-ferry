# tests/test_research.py - Research and insight services: settings, plans, the MS-SWIFT commands and the collector.
"""Fast checks of the research and insight settings, plans and launcher integration without Docker."""

from contextlib import redirect_stderr, redirect_stdout
import dataclasses
from hashlib import sha256
import importlib.util
import io
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

from loaf import cli, config, insight, transfer, training
from tests import DATA, StockDefaultsTestCase


# Load a module from an explicit file path under a chosen name.
def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


collector = load("loaf_telemetry_collector_test", DATA / "docker/telemetry/collector.py")


# Configuration parsing, service selection and secret generation (RUI-1, RES-1, RUI-3).
class SettingsTests(StockDefaultsTestCase):
    # Write a config.ini into a temporary project and load it.
    def load(self, text: str) -> config.Settings:
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "config.ini").write_text(text)
            return config.load(Path(folder))

    # Valid settings normalize; malformed modes, ports and sections raise, also the removed research sections.
    def test_research_settings_parse_and_reject_invalid_values(self):
        settings = self.load("[research.ui]\nenabled = manual\n"
                             "[insight.openlit]\nenabled = manual\nport = 3301\n")

        self.assertEqual((settings.research_ui_enabled, settings.insight_openlit_enabled,
                          settings.insight_telemetry_enabled), ("manual", "manual", "false"))
        variables = settings.compose_variables()
        self.assertEqual(variables["LOAF_INSIGHT_OPENLIT_PORT"], "3301")
        self.assertNotIn("LOAF_RESEARCH_ENABLE", variables)

        for text in ("[research]\nenabled = true", "[research]\nrecipes = a", "[research.controller]\nenabled = true",
                     "[research.ui]\nenabled = sometimes", "[insight.telemetry]\nretry_seconds = 2",
                     "[insight.openlit]\nport = 70000", "[research.unknown]\nenabled = true",
                     "[tests]\nrun_research_tests = true", "[insight.langfuse]\nenabled = false"):
            with self.subTest(text=text), self.assertRaises(config.ConfigError):
                self.load(text + "\n")

    # Each section selects its own service; the collector has its own image.
    def test_each_services_mode_selects_the_services(self):
        settings = self.load("[insight.telemetry]\nenabled = manual\n[insight.openlit]\nenabled = manual\n"
                             "[research.ui]\nenabled = true\n")
        self.assertEqual(insight.services(settings, "true"),
                         (training.RUNNER_SERVICE, training.UI_SERVICE, training.GATE_SERVICE))
        manual = insight.services(settings, "manual")
        self.assertEqual(manual, (*insight.COMPONENT["openlit"].services, insight.COLLECTOR))

        off = dataclasses.replace(settings, research_ui_enabled="false")
        self.assertEqual(insight.services(off, "true"), ())
        self.assertEqual(insight.services(off, "manual"), manual)
        self.assertTrue(insight.active(off))
        self.assertIn("loaf/telemetry:latest", insight.images(off, "loaf"))
        self.assertNotIn("loaf/research:latest", insight.images(off, "loaf"))
        nothing = dataclasses.replace(off, insight_telemetry_enabled="false", insight_openlit_enabled="false")
        self.assertFalse(insight.active(nothing))
        self.assertEqual((insight.images(nothing, "loaf"), insight.builders(nothing)), ((), ()))
        self.assertEqual(insight.images(settings, "loaf-v2")[2], "loaf/telemetry:v2")
        self.assertIn("loaf/insight-openlit:v2", insight.images(settings, "loaf-v2"))
        self.assertIn("insight-openlit", insight.builders(settings))
        self.assertIn(insight.COLLECTOR, insight.builders(settings))
        with tempfile.TemporaryDirectory() as folder:
            variables = insight.compose_variables(settings, Path(folder))
        self.assertNotIn("LOAF_RESEARCH_OTLP_ENDPOINT", variables)
        self.assertEqual(variables["LOAF_INSIGHT_TELEMETRY_OPENLIT"], "http://insight-openlit:4318")
        self.assertEqual(Path(variables["LOAF_INSIGHT_OPENLIT_SECRET_FILE"]).name, "insight-openlit.secret")
        self.assertEqual(variables["LOAF_INSIGHT_OPENLIT_URL"], "http://localhost:3001")
        self.assertFalse(any("LANGFUSE" in name or "SCORES" in name for name in variables))
        self.assertEqual(insight.describe_modes(settings), "ui true, telemetry manual, openlit manual")
        self.assertIsNone(insight.problem(settings))

        lonely = dataclasses.replace(settings, insight_openlit_enabled="false")
        self.assertIn("forwards to OpenLIT: enable [insight.openlit]", insight.problem(lonely))

    # Generated secrets are complete, random and validated on read; existing files win.
    def test_service_secrets_are_random_complete_and_checked(self):
        openlit = dict(line.split("=", 1) for line in insight.new_secrets("openlit").splitlines())
        self.assertEqual(openlit.keys(), insight.SECRET_NAMES["openlit"])
        self.assertNotEqual(openlit, dict(line.split("=", 1) for line in insight.new_secrets("openlit").splitlines()))
        self.assertEqual(openlit["CLICKHOUSE_PASSWORD"], openlit["INIT_DB_PASSWORD"])
        self.assertNotIn(openlit["LOAF_OPENLIT_ADMIN_PASSWORD"], (openlit["INIT_DB_PASSWORD"], openlit["NEXTAUTH_SECRET"]))

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "insight-openlit.secret"
            path.write_text("".join(f"{key}={value}\n" for key, value in openlit.items()))
            self.assertEqual(insight.read_secrets(path, "openlit"), openlit)
            for text in ("CLICKHOUSE_PASSWORD=\n", "NEXTAUTH_SECRET=has space\n", "NODE_OPTIONS=unexpected\n"):
                path.write_text(text)
                with self.subTest(text=text), self.assertRaises(config.ConfigError):
                    insight.read_secrets(path, "openlit")
            with self.assertRaises(FileNotFoundError):
                insight.read_secrets(Path(folder) / "missing", "openlit")
            from loaf import setup
            target = Path(folder) / "secrets/insight-openlit.secret"
            with redirect_stdout(io.StringIO()):
                setup.ensure_insight_secrets(target, "A=1\n", "OpenLIT")
                setup.ensure_insight_secrets(target, "A=2\n", "OpenLIT")
            # Never replaced: OpenLIT's ClickHouse keeps its first password.
            self.assertEqual((target.read_text(), target.stat().st_mode & 0o777), ("A=1\n", 0o600))

            # A file from before the OpenLIT administrator password still reads, and setup adds only that entry.
            earlier = {key: value for key, value in openlit.items() if key != "LOAF_OPENLIT_ADMIN_PASSWORD"}
            path.write_text("".join(f"{key}={value}\n" for key, value in earlier.items()))
            path.chmod(0o644)
            self.assertEqual(insight.read_secrets(path, "openlit"), earlier)
            with redirect_stdout(io.StringIO()) as output:
                self.assertIsNone(setup.ensure_insight_secrets(path, insight.new_secrets("openlit"), "OpenLIT",
                                                               added=insight.ADDED_SECRETS["openlit"]))
                self.assertEqual(setup.ensure_insight_secrets(path, insight.new_secrets("openlit"), "OpenLIT",
                                                              added=insight.ADDED_SECRETS["openlit"]), "kept")
            self.assertIn("Added LOAF_OPENLIT_ADMIN_PASSWORD", output.getvalue())
            completed = insight.read_secrets(path, "openlit")
            self.assertEqual({key: completed[key] for key in earlier}, earlier)
            self.assertRegex(completed["LOAF_OPENLIT_ADMIN_PASSWORD"], "^[0-9a-f]{48}$")
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)


    # Overlay files follow the enabled sections and exist in the data directory.
    def test_overlays_follow_the_settings(self):
        settings = config.Settings(insight_telemetry_enabled="manual")
        names = [path.name for path in insight.compose_files(settings)]
        self.assertEqual(names, ["compose.insight-telemetry.yml"])
        self.assertEqual(insight.compose_files(config.Settings()), ())
        self.assertFalse((DATA / "compose.research.yml").exists())
        for name in names:
            self.assertTrue((DATA / name).is_file())

    # The removed live research parts leave no trace in the deployment files.
    def test_the_removed_research_controller_has_no_deployment_files(self):
        compose = (DATA / "compose.yml").read_text()
        for name in ("research-controller", "research-control:", "research-key", "research-runs", "loaf/research:"):
            self.assertNotIn(name, compose)
        self.assertFalse((DATA / "docker/research").exists())
        for name in ("research-runner", "research-dispatcher.py"):
            self.assertFalse((DATA / "docker/ollama" / name).exists())
        self.assertIn("loaf/telemetry:", compose)
        self.assertTrue((DATA / "docker/telemetry/Dockerfile").is_file())
        self.assertNotIn("research", (DATA / "docker/ollama/Dockerfile").read_text().lower())
        self.assertNotIn("research", (DATA / "docker/ollama/start-ollama-offline.sh").read_text().lower())

    # Backups and restores refuse the removed types by name and point to the earlier release.
    def test_the_removed_backup_types_are_refused(self):
        for kind in ("research", "research-runs"):
            self.assertNotIn(kind, transfer.TYPES)
            self.assertIn(kind, transfer.RETIRED_TYPES)
            for word in (kind, f"-{kind}"):
                with self.subTest(word=word), self.assertRaisesRegex(
                        transfer.TransferError, f"The {kind} archive type was removed.*release that created"):
                    transfer.type_selection([word])
            manifest = {"format": transfer.ARCHIVE_FORMAT, "version": transfer.ARCHIVE_VERSION, "deployment": "",
                        "items": [{"type": kind, "members": [{"path": f"{kind}.tar", "size": 1, "sha256": "0" * 64}]}]}
            with self.assertRaisesRegex(transfer.TransferError, f"retired {kind} type.*release that created"):
                transfer.validate_manifest(manifest, transfer.ARCHIVE_VERSION, "old.tar.gz")
        self.assertNotIn("research", transfer.ALIASES["volumes"])
        self.assertNotIn("research", transfer.PORTABLE_TYPES)


# CLI plan composition for the insight and research profiles (RUI-1, INS-2, SYS-5).
class PlanTests(unittest.TestCase):
    # Flatten every planned step's arguments.
    def arguments(self, *args, **options):
        return [argument for step in cli.plan(*args, **options) for argument in step.arguments]

    # Compose creates the volumes of every service in an enabled profile: Luntu alone must not bring the telemetry volumes.
    def test_a_profile_without_a_service_to_start_stays_disabled(self):
        def profiles(start):
            return next(step for step in cli.plan("offline", insight_server=True, insight_start=start)
                        if step.arguments[:1] == ("up",)).profiles

        self.assertNotIn(insight.PROFILE, profiles(("luntu-runner",)))
        self.assertIn("research", profiles(("luntu-runner",)))
        self.assertNotIn("research", profiles((insight.COLLECTOR,)))
        self.assertIn(insight.PROFILE, profiles((insight.COLLECTOR,)))
        self.assertNotIn(insight.PROFILE, profiles(()))

    # Serving starts only the services set to true and stops every insight service, but not the research web UI.
    def test_serving_starts_only_the_services_set_to_true_and_stops_every_insight_service(self):
        started = [argument for step in cli.plan("offline", insight_server=True) if "up" in step.arguments
                   for argument in step.arguments]

        self.assertNotIn(insight.COLLECTOR, started)

        automatic = cli.plan("offline", insight_server=True, insight_start=(insight.COLLECTOR,))
        up = next(step for step in automatic if step.arguments[:1] == ("up",))
        self.assertEqual(up.arguments[-1], insight.COLLECTOR)
        self.assertIn(insight.PROFILE, up.profiles)
        stop_step = next(step for step in cli.plan("offline", insight_server=True)
                         if step.arguments[:1] == ("stop",))
        self.assertNotIn(insight.COLLECTOR, stop_step.arguments)
        stopped = self.arguments("stop", serving="offline", insight_server=True)
        self.assertTrue(set(insight.PROFILE_SERVICES["insight"]) <= set(stopped))
        self.assertFalse(set(insight.PROFILE_SERVICES["research"]) & set(stopped))

        restart = cli.plan("restart", serving="offline", insight_server=True, insight_start=(insight.COLLECTOR,))
        self.assertIn(insight.COLLECTOR, next(step for step in restart if step.arguments[:1] == ("stop",)).arguments)
        self.assertEqual(next(step for step in restart if step.arguments[:1] == ("up",)).arguments[-1],
                         insight.COLLECTOR)

        self.assertIn("insight-openlit", self.arguments("build", insight_server=True,
                                                         insight_build=(insight.COLLECTOR, "insight-openlit")))
        self.assertNotIn(insight.COLLECTOR, self.arguments("build", insight_server=False,
                                                           insight_build=(insight.COLLECTOR,)))

    # A stop, restart or switch of the serving profile leaves a running research web UI and its gate alone.
    def test_serving_never_stops_or_recreates_the_research_web_ui(self):
        research = set(insight.PROFILE_SERVICES["research"])
        for mode, options in (("stop", {"serving": "offline"}), ("restart", {"serving": "offline"}),
                              ("stop", {"serving": "offline", "remove_containers": False}),
                              ("online", {}), ("offline", {"recreate": True})):
            with self.subTest(mode=mode, options=options):
                steps = cli.plan(mode, insight_server=True, insight_off=tuple(research), **options)
                for step in steps:
                    if step.arguments[0] in ("stop", "rm"):
                        self.assertFalse(research & set(step.arguments), step.arguments)
                    if "--force-recreate" in step.arguments:
                        self.assertFalse(research & set(step.arguments), step.arguments)
        # insight_server=False (every section turned off) stops the insight services only.
        stopped = self.arguments("stop", serving="offline", insight_server=False)
        self.assertFalse(research & set(stopped))
        # loaf stop research still stops it.
        self.assertEqual(insight.lifecycle_steps("stop", wait_timeout=0, profile="research")[0].arguments,
                         ("rm", "--stop", "--force", *insight.PROFILE_SERVICES["research"]))

    # With the web UI set to true, a serving start brings it up, and a restart starts it without recreating it.
    def test_serving_starts_the_research_web_ui_that_is_set_to_true(self):
        ui = insight.PROFILE_SERVICES["research"]
        run = cli.plan("offline", insight_server=True, insight_start=ui)
        up = next(step for step in run if step.arguments[:1] == ("up",))
        self.assertEqual(up.arguments[-len(ui):], ui)
        self.assertIn("research", up.profiles)
        restart = cli.plan("restart", serving="offline", insight_server=True, insight_start=(insight.COLLECTOR, *ui))
        serving, research = [step for step in restart if step.arguments[:1] == ("up",)]
        self.assertIn("--force-recreate", serving.arguments)
        self.assertEqual(serving.arguments[-1], insight.COLLECTOR)
        self.assertNotIn("--force-recreate", research.arguments)
        self.assertEqual(research.arguments[-len(ui):], ui)
        self.assertIn("--no-deps", research.arguments)
        self.assertEqual(research.profiles, ("research",))

    # The internal Ollama network exists only while Luntu is configured, and only Ollama joins it.
    def test_the_research_network_overlay_follows_the_web_ui_setting(self):
        names = lambda **settings: [path.name for path in insight.compose_files(config.Settings(**settings))]
        self.assertEqual(names(), [])
        self.assertEqual(names(research_ui_enabled="manual", research_ui_sources_dir=None), ["compose.research-llm.yml"])
        self.assertEqual(names(research_ui_enabled="manual"), ["compose.research-llm.yml", "compose.research-sources.yml"])
        self.assertEqual(names(research_ui_enabled="true", insight_telemetry_enabled="true", research_ui_sources_dir=None),
                         ["compose.insight-telemetry.yml", "compose.research-llm.yml"])
        overlay = (DATA / "compose.research-llm.yml").read_text()
        self.assertEqual(re.findall(r"^  ([a-z-]+):$", overlay, re.M),
                         ["ollama-offline", "ollama-connected"])
        base = (DATA / "compose.yml").read_text()
        self.assertRegex(base, r"  research-llm:\n    internal: true")
        # Ollama itself is not changed by the base file: the network is not named by any base service.
        self.assertNotIn("networks: [inference, research-llm]", base)

    # The insight lifecycle never touches unrelated serving containers.
    def test_the_insight_lifecycle_never_touches_other_services(self):
        leftover, start = insight.lifecycle_steps("run", wait_timeout=60, start=(training.UI_SERVICE,),
                                                  profile="research")
        self.assertEqual(leftover.arguments, ("rm", "--stop", "--force", training.RUNNER_SERVICE, training.GATE_SERVICE))
        self.assertEqual(start.profiles, ("research",))
        self.assertIn("--no-deps", start.arguments)
        self.assertEqual(start.arguments[-1], training.UI_SERVICE)
        self.assertIn("--force-recreate", insight.lifecycle_steps("restart", wait_timeout=0, profile="research",
                                                                  start=(training.UI_SERVICE,))[-1].arguments)
        members = insight.PROFILE_SERVICES["insight"]
        everything, = insight.lifecycle_steps("run", wait_timeout=0, start=members)
        self.assertEqual(everything.arguments[-len(members):], members)
        # A stop removes every service of the profile, also those whose section was turned off meanwhile.
        self.assertEqual(insight.lifecycle_steps("stop", wait_timeout=0)[0].arguments, ("rm", "--stop", "--force", *members))
        self.assertEqual(insight.lifecycle_steps("stop", wait_timeout=0, remove_containers=False,
                                                 profile="research")[0].arguments,
                         ("stop", *insight.PROFILE_SERVICES["research"]))


# CLI validation and dry-run output for the research commands (RUI-3, EXP-6).
class CliTests(StockDefaultsTestCase):
    # Each test gets a disposable project with the MS-SWIFT training enabled.
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="loaf-research-test-")
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name).resolve()
        (self.project / "config").mkdir()
        (self.project / "config/config.ini").write_text("[research.training]\nenabled = true\n")

    # Invoke the CLI against the test project.
    def invoke(self, *arguments):
        return cli.main(["--project-dir", str(self.project), *arguments])

    # The dry run of research export names the checkpoint, the export folder and the read-only mounts.
    def test_export_dry_run_names_the_checkpoint_and_the_mounts(self):
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(self.invoke("research", "export", "output/v0-1/checkpoint-5", "--as", "tuned:v2",
                                         "--quantization", "Q4_K_M", "--dry-run"), 0)
        for expected in ("export.py output/v0-1/checkpoint-5 --quantization Q4_K_M",
                         "dst=/models,readonly", "dst=/ui,volume-subpath=ui,readonly", "dst=/exports,volume-subpath=exports"):
            self.assertIn(expected, output.getvalue())

    # Argument errors are reported before any Docker command runs; the controller's commands no longer exist.
    def test_commands_and_options_are_checked_before_docker(self):
        for arguments, message in (
            (("research",), "research requires a command"),
            (("research", "bogus"), "invalid research command"),
            (("research", "train", "m", "d"), "invalid research command"),
            (("research", "evaluate", "m", "p"), "invalid research command"),
            (("research", "compare", "e", "c"), "invalid research command"),
            (("research", "submit", "x"), "invalid research command"),
            (("research", "show", "x"), "invalid research command"),
            (("research", "archive", "x"), "invalid research command"),
            (("research", "reproduce", "x"), "invalid research command"),
            (("research", "runners"), "invalid research command"),
            (("research", "capabilities"), "invalid research command"),
            (("research", "list", "extra"), "research list takes no arguments"),
            (("research", "list", "--wait"), "unrecognized arguments: --wait"),
            (("research", "list", "--dry-run"), "Omit --dry-run"),
            (("run", "elsewhere"), "offline, online, insight or research"),
            (("setup", "research-key"), "invalid setup part"),
            (("download", "research"), "invalid download part"),
        ):
            with self.subTest(arguments=arguments), redirect_stderr(io.StringIO()) as errors, \
                    self.assertRaises(SystemExit):
                self.invoke(*arguments)
            self.assertIn(message, errors.getvalue())

    # Without training, research list names the setting instead of asking a controller.
    def test_research_list_needs_the_training_setting(self):
        (self.project / "config/config.ini").write_text("")
        with redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(self.invoke("research", "list"), 1)
        self.assertIn("[research.training] enabled = true", errors.getvalue())

    # Dry runs preview each profile's full stop set; loaf run research starts only the web UI.
    def test_run_and_stop_research_preview_only_their_own_services(self):
        (self.project / "config/config.ini").write_text("[research.ui]\nenabled = manual\n")
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(self.invoke("stop", "insight", "--dry-run", "-vv"), 0)
        down = next(line for line in output.getvalue().splitlines() if " rm --stop --force " in line)
        self.assertTrue(down.endswith(" rm --stop --force " + " ".join(insight.PROFILE_SERVICES["insight"])), down)
        self.assertNotIn("compose.research.yml", output.getvalue())
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(self.invoke("stop", "research", "--dry-run", "-vv"), 0)
        down = next(line for line in output.getvalue().splitlines() if " rm --stop --force " in line)
        self.assertTrue(down.endswith(" rm --stop --force " + " ".join(insight.PROFILE_SERVICES["research"])), down)
        self.assertNotIn("research-controller", output.getvalue())
        # The stop that the command runs still removes the idle networks afterwards (issue 23).
        with patch.object(cli, "execute_plan") as execute, redirect_stdout(io.StringIO()):
            self.assertEqual(self.invoke("stop", "research"), 0)
        self.assertTrue(all(step.removes_containers for step in execute.call_args.args[1]))

    # Compose creates the volumes of every service in an enabled profile: with insight off, starting research must not
    # enable the insight profile, or the telemetry volumes appear (issue 18, seen in the author-test rehearsal).
    # A dry run only: the accounts check is bypassed, and nothing touches Docker.
    @patch.object(training, "require_accounts")
    @patch.object(cli.subprocess, "run", side_effect=AssertionError("a dry run must not run Docker"))
    def test_run_research_leaves_the_insight_profile_off_while_insight_is_off(self, _run, _accounts):
        (self.project / "config/config.ini").write_text("[research.ui]\nenabled = manual\n")
        with redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()) as errors:
            self.invoke("run", "research", "--dry-run", "-vv")
        up = next((line for line in output.getvalue().splitlines() if " up " in line), errors.getvalue())
        self.assertIn("--profile research", up)
        self.assertNotIn("--profile insight", up)
        (self.project / "config/config.ini").write_text("[research.ui]\nenabled = manual\n[insight.openlit]\nenabled = manual\n")
        (self.project / "config/secrets").mkdir(exist_ok=True)
        (self.project / "config/secrets/insight-openlit.secret").write_text(insight.new_secrets("openlit"))
        with redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()) as errors:
            self.invoke("run", "research", "--dry-run", "-vv")
        up = next((line for line in output.getvalue().splitlines() if " up " in line), errors.getvalue())
        self.assertIn("--profile insight", up)

    # Run insight starts every true or manual service and demands its secrets.
    def test_run_insight_starts_every_service_set_to_true_or_manual_with_its_secrets(self):
        (self.project / "config/config.ini").write_text(
            "[insight.telemetry]\nenabled = manual\n[insight.openlit]\nenabled = true\n")
        with redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(self.invoke("run", "insight", "--dry-run"), 1)
        self.assertIn("insight-openlit.secret", errors.getvalue())
        self.assertIn("setup insight-key", errors.getvalue())
        (self.project / "config/secrets").mkdir(exist_ok=True)
        (self.project / "config/secrets/insight-openlit.secret").write_text(insight.new_secrets("openlit"))
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(self.invoke("run", "insight", "--dry-run", "-vv"), 0)
        up = next(line for line in output.getvalue().splitlines() if " up " in line)
        self.assertTrue(up.endswith("insight-openlit-clickhouse insight-openlit insight-telemetry"), up)
        self.assertIn("compose.insight-telemetry.yml", up)
        (self.project / "config/config.ini").write_text("[insight.telemetry]\nenabled = manual\n")
        with redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(self.invoke("run", "insight", "--dry-run"), 1)
        self.assertIn("[insight.telemetry] forwards to OpenLIT", errors.getvalue())

    # Without any enabled service, the run command names the settings to enable.
    def test_a_profile_without_services_names_the_setting(self):
        (self.project / "config/config.ini").write_text("")
        with redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(self.invoke("run", "research", "--dry-run"), 1)
        self.assertIn("[research.ui]", errors.getvalue())
        self.assertNotIn("controller", errors.getvalue())


# Telemetry status and collector configuration (INS-1).
class TelemetryTests(unittest.TestCase):
    @unittest.skipUnless(importlib.util.find_spec("pydantic"), "The Open WebUI filter uses Pydantic.")
    def test_chat_trace_metadata_excludes_text_with_legacy_valves(self):
        module = load("webui_chat_trace_filter", DATA / "docker/open-webui/otel_chat_traces.py")
        trace = module.Filter()
        trace.valves = trace.Valves(include_content=True, hash_user=False)
        account_id = "private-account-id"
        body = {"chat_id": "chat-1", "model": "model", "messages": [
            {"role": "user", "content": "private-prompt"},
            {"role": "assistant", "content": "private-answer", "usage": {"completion_tokens": 9}},
        ]}
        with patch.object(module.urllib.request, "urlopen") as send:
            self.assertIs(trace.outlet(body, __user__={"id": account_id}), body)
        payload = send.call_args.args[0].data
        for value in (account_id, "private-prompt", "private-answer"):
            self.assertNotIn(value.encode(), payload)
        span, = json.loads(payload)["resourceSpans"][0]["scopeSpans"][0]["spans"]
        attributes = {item["key"]: item["value"] for item in span["attributes"]}
        self.assertEqual(attributes["user.id"], {"stringValue": sha256(account_id.encode()).hexdigest()[:16]})
        self.assertEqual(attributes["gen_ai.usage.output_tokens"], {"intValue": "9"})

    # The status line counts sent and dropped spans per destination.
    def test_the_status_line_counts_spans_per_destination(self):
        self.assertEqual(insight.describe_counts({}), ("nothing sent yet", False))
        line, dropped = insight.describe_counts({"openlit": {"sent": 19, "send_failed": 19}})
        self.assertEqual(line, "openlit sent 19, dropped 19")
        self.assertTrue(dropped)
        self.assertEqual(insight.describe_counts({"openlit": {"sent": 3, "send_failed": 0}}),
                         ("openlit sent 3, dropped 0", False))


    # The collector forwards the chat traces to OpenLIT with bounded retries.
    def test_the_collector_forwards_to_openlit_with_bounded_retries(self):
        environ = {"LOAF_INSIGHT_TELEMETRY_OPENLIT": "http://insight-openlit:4318",
                   "LOAF_INSIGHT_TELEMETRY_RETRY_SECONDS": "45"}

        built = collector.configuration(environ)
        openlit, = built["exporters"].values()
        self.assertEqual(openlit["endpoint"], "http://insight-openlit:4318")
        self.assertNotIn("headers", openlit)
        self.assertEqual(openlit["retry_on_failure"]["max_elapsed_time"], "45s")
        self.assertEqual(openlit["sending_queue"]["queue_size"], 1000)
        # Only traces flow: no runner metrics are scraped and no key is involved.
        self.assertEqual(list(built["receivers"]), ["otlp"])
        self.assertEqual(built["service"]["pipelines"],
                         {"traces": {"receivers": ["otlp"], "processors": ["memory_limiter", "batch"],
                                     "exporters": ["otlp_http/openlit"]}})
        self.assertNotIn("RESEARCH_KEY", json.dumps(built))
        # The collector refuses a longest pause beyond the whole retry time.
        short = collector.configuration({**environ, "LOAF_INSIGHT_TELEMETRY_RETRY_SECONDS": "5"})
        self.assertEqual(short["exporters"]["otlp_http/openlit"]["retry_on_failure"],
                         {"enabled": True, "initial_interval": "2s", "max_interval": "5s", "max_elapsed_time": "5s"})
        with self.assertRaises(SystemExit):
            collector.configuration({})


# Notes about disabled dashboards in the insight output (INS-2).
class DashboardNoteTests(unittest.TestCase):
    # The note names the turned-off dashboards and how to start them.
    def test_run_insight_names_the_turned_off_dashboards_and_how_to_start_them(self):
        settings = config.Settings()
        (note, sections), = insight.dashboards_notes(settings)
        self.assertEqual(note, "OpenLIT is off. Set enabled = manual, then run loaf setup insight-key and loaf build.")
        self.assertEqual(sections, "[insight.openlit], [insight.telemetry]")
        telemetry = dataclasses.replace(settings, insight_telemetry_enabled="true")
        self.assertEqual(insight.dashboards_notes(telemetry), [(note, "[insight.openlit]")])
        both = dataclasses.replace(telemetry, insight_openlit_enabled="true")
        self.assertEqual(insight.dashboards_notes(both), [])


# Allow running this module directly with unittest.
if __name__ == "__main__":
    unittest.main()
