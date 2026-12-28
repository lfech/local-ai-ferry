"""Fast checks of the insight and research settings, plans and launcher integration without Docker."""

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

from loaf import cli, config, deployment, insight, luntu, luntu_api, services, store, training, transfer
from tests import DATA, StockDefaultsTestCase


# Load a module from an explicit file path under a chosen name.
def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


collector = load("loaf_telemetry_collector_test", DATA / "docker/telemetry/collector.py")


# Configuration parsing, service selection, overlays and secrets (INS-2, INS-3, RUI-1).
class SettingsTests(StockDefaultsTestCase):
    # Write luntu.ini (and optional cli.ini) into a temporary project and load it.
    def load(self, text: str, cli: str = "") -> config.Settings:
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "luntu.ini").write_text(text)
            if cli:
                (Path(folder) / "cli.ini").write_text(cli)
            return config.load(Path(folder))

    # Valid insight settings parse; malformed values and the removed research switches are refused.
    def test_research_settings_parse_and_reject_invalid_values(self):
        settings = self.load("[luntu]\nenabled = true\nprepare = true\n"
                             "[openlit]\nenabled = true\ntelemetry_enabled = true\n",
                             "[luntu]\nport = 3301\n")
        self.assertEqual((settings.research_training_enabled, settings.research_ui_prepare, settings.research_ui_port,
                          settings.insight_openlit_enabled, settings.insight_telemetry_enabled),
                         (True, True, 3301, True, True))
        variables = insight.compose_variables(settings)
        self.assertEqual(variables["LOAF_INSIGHT_TELEMETRY_OPENLIT"], "http://insight-openlit:4318")
        self.assertEqual(variables["LOAF_INSIGHT_OPENLIT_URL"], "http://localhost:3001")
        self.assertEqual(variables["LOAF_CHAT_TRACES"], "true")
        self.assertEqual(settings.compose_variables()["LOAF_INSIGHT_OPENLIT_PORT"], "3001")

        for text in ("[research]\nenabled = true", "[research]\nrecipes = a", "[research.controller]\nenabled = true",
                     "[luntu]\nenabled = sometimes", "[luntu]\nonline = true",
                     "[openlit]\ninclude_in_backup = true", "[online]\nollama_cloud = true",
                     "[openlit]\nretry_seconds = 2", "[openlit]\nport = 70000",
                     "[research.unknown]\nenabled = true",
                     "[insight.langfuse]\nenabled = false"):
            with self.subTest(text=text), self.assertRaises(config.ConfigError):
                self.load(text + "\n")

    # Each component follows its own switch, Luntu always runs, and images and builders follow what is enabled.
    def test_each_services_mode_selects_the_services(self):
        default = config.Settings()
        self.assertTrue(insight.enabled(default, "ui"))
        self.assertFalse(insight.enabled(default, "openlit"))
        self.assertFalse(insight.active(default))
        self.assertEqual(insight.services(default), ())
        self.assertEqual(insight.services(default, on=False),
                         (*insight.COMPONENT["openlit"].services, insight.COLLECTOR))
        self.assertEqual(insight.images(default, "loaf"), ("loaf/luntu:latest",))
        self.assertEqual(insight.builders(default), (deployment.UI_SERVICE,))

        settings = dataclasses.replace(default, insight_openlit_enabled=True, insight_telemetry_enabled=True,
                                       research_training_enabled=True, research_ui_prepare=True)
        self.assertTrue(insight.active(settings))
        self.assertEqual(insight.services(settings),
                         (*insight.COMPONENT["openlit"].services, insight.COLLECTOR))
        self.assertEqual(insight.services(dataclasses.replace(settings, insight_openlit_enabled=False)),
                         (insight.COLLECTOR,))
        images = insight.images(settings, "loaf-v2")
        for expected in ("loaf/luntu:v2", "loaf/insight-openlit-clickhouse:v2", "loaf/insight-openlit:v2",
                         "loaf/telemetry:v2", "loaf/swift:v2", "loaf/dataprep:v2"):
            self.assertIn(expected, images)
        builders = insight.builders(settings)
        for expected in ("insight-openlit", "insight-openlit-clickhouse", insight.COLLECTOR, deployment.UI_SERVICE,
                         training.WORKER_SERVICE, training.PREPARE_SERVICE):
            self.assertIn(expected, builders)
        self.assertEqual(insight.describe_modes(settings), "ui on, telemetry on, openlit on")
        self.assertIsNone(insight.problem(settings))

        lonely = dataclasses.replace(settings, insight_openlit_enabled=False)
        self.assertIn("need Insight ([openlit] enabled)", insight.problem(lonely) or "")
        self.assertIn("Chat traces ([openlit] telemetry_enabled) need Insight ([openlit] enabled)",
                      insight.problem(config.Settings(insight_telemetry_enabled=True)) or "")
        no_sources = dataclasses.replace(settings, research_ui_sources_dir=None)
        self.assertIn("needs a dataset sources folder", insight.problem(no_sources) or "")

    # Overlay files follow the enabled sections and the sources folder.
    def test_overlays_follow_the_settings(self):
        default = config.Settings(online=False)
        self.assertEqual([path.name for path in insight.compose_files(default)],
                         ["compose.research-llm.yml", "compose.research-sources.yml"])
        self.assertIn("compose.research-online.yml",
                      [path.name for path in insight.compose_files(config.Settings())])
        self.assertFalse((DATA / "compose.research.yml").exists())
        self.assertTrue((DATA / "compose.research-llm.yml").is_file())
        no_sources = dataclasses.replace(default, research_ui_sources_dir=None)
        self.assertEqual([path.name for path in insight.compose_files(no_sources)], ["compose.research-llm.yml"])
        telemetry = dataclasses.replace(default, insight_telemetry_enabled=True, research_ui_sources_dir=None,
                                        online=True)
        self.assertEqual([path.name for path in insight.compose_files(telemetry)],
                         ["compose.insight-telemetry.yml", "compose.research-llm.yml", "compose.research-online.yml"])
        preparing = dataclasses.replace(default, research_training_enabled=True, research_ui_prepare=True)
        self.assertIn("compose.research-prepare.yml", [path.name for path in insight.compose_files(preparing)])

    # The secrets of the insight and terminal services live in Luntu's settings database.
    def test_insight_secrets_live_in_the_settings_database(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            database = store.Store(root / "loaf.db")
            self.addCleanup(database.close)
            luntu.fill(database, {})
            values = database.secrets()
        for name in ("openlit-password", "openlit-clickhouse", "openlit-session", "terminal-key",
                     "luntu-signing-key", "luntu-runner-key"):
            with self.subTest(name=name):
                self.assertIn(name, values)
                self.assertGreaterEqual(len(values[name]), 24)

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


# Compose planning for serving, insight and Luntu services (INS-2, SYS-5, CTL-1).
class PlanTests(unittest.TestCase):
    # The insight profile starts only its enabled services; Luntu has its own separate step.
    def test_a_profile_without_a_service_to_start_stays_disabled(self):
        enabled = config.Settings(insight_openlit_enabled=True)
        steps = cli.service_plan(enabled, {"runner", "openlit", "clickhouse", "telemetry"}, timeout=0)
        insight_step = next(step for step in steps if "insight" in step.profiles)
        self.assertEqual(insight_step.arguments[-2:], ("insight-openlit", "insight-openlit-clickhouse"))
        self.assertNotIn(insight.COLLECTOR, insight_step.arguments)
        luntu_steps = [step for step in steps if "luntu" in step.profiles]
        self.assertEqual(len(luntu_steps), 1)
        self.assertEqual(luntu_steps[0].arguments[-1], deployment.RUNNER_SERVICE)

        telemetry_only = config.Settings(insight_telemetry_enabled=True)
        self.assertEqual(insight.services(telemetry_only), (insight.COLLECTOR,))
        self.assertEqual(insight.services(config.Settings()), ())

    # Serving starts only the chat services, never Luntu, and stops the other mode and disabled optionals.
    def test_serving_starts_only_the_serving_services_and_stops_every_other(self):
        steps = cli.plan("offline", insight_start=())
        stop_step, up_step, sync_step = steps
        for luntu_service in (deployment.UI_SERVICE, deployment.GUARD_SERVICE, deployment.GATE_SERVICE,
                              deployment.RUNNER_SERVICE):
            self.assertNotIn(luntu_service, stop_step.arguments)
        self.assertEqual(up_step.profiles, ("offline",))
        self.assertEqual(up_step.arguments[-2:], ("ollama-offline", "open-webui"))
        self.assertNotIn(deployment.UI_SERVICE, up_step.arguments)
        self.assertEqual(sync_step.arguments[:3], ("exec", "-T", "open-webui"))

        optional = cli.plan("offline", terminal_server=True, mcpo_server=True, insight_start=(insight.COLLECTOR,))
        up = next(step for step in optional if step.arguments[:1] == ("up",))
        for expected in ("terminal", "mcpo", "insight"):
            self.assertIn(expected, up.profiles)
        self.assertTrue(set(("terminal-server", "mcpo", insight.COLLECTOR)) <= set(up.arguments))
        self.assertNotIn(insight.COLLECTOR, stop_step.arguments)
        self.assertNotIn("insight-openlit", stop_step.arguments)

        stopped = cli.plan("stop", remove_containers=True)[0]
        self.assertEqual(stopped.arguments, ("down",))
        self.assertIn("luntu", stopped.profiles)
        kept = cli.plan("stop", remove_containers=False)[0]
        self.assertEqual(kept.arguments, ("stop",))

    # The internal Ollama network exists only while Luntu is configured, and only Ollama joins it.
    def test_the_research_network_overlay_follows_the_web_ui_setting(self):
        names = lambda **settings: [path.name for path in insight.compose_files(config.Settings(online=False, **settings))]
        self.assertEqual(names(), ["compose.research-llm.yml", "compose.research-sources.yml"])
        self.assertEqual(names(research_ui_sources_dir=None), ["compose.research-llm.yml"])
        self.assertEqual(names(insight_telemetry_enabled=True, research_ui_sources_dir=None),
                         ["compose.insight-telemetry.yml", "compose.research-llm.yml"])
        overlay = (DATA / "compose.research-llm.yml").read_text()
        self.assertEqual(re.findall(r"^  ([a-z-]+):$", overlay, re.M),
                         ["ollama-offline", "ollama-connected"])
        base = (DATA / "compose.yml").read_text()
        self.assertRegex(base, r"  research-llm:\n    internal: true")
        # Ollama itself is not changed by the base file: the network is not named by any base service.
        self.assertNotIn("networks: [inference, research-llm]", base)

    # Service steps stop both mode names, keep Luntu in its own profile, and only remove what they started.
    def test_service_steps_keep_each_service_in_its_profile(self):
        default = config.Settings()
        start = services.start_steps([services.SERVICE["openlit"], services.SERVICE["clickhouse"]], default,
                                     wait_timeout=0, recreate=False)[0]
        self.assertEqual(start.profiles, ("insight",))
        self.assertEqual(start.arguments[-2:], ("insight-openlit", "insight-openlit-clickhouse"))
        stop = services.stop_steps([services.SERVICE["openlit"]], remove_containers=False)[0]
        self.assertEqual(stop.arguments, ("stop", "insight-openlit"))
        luntu_stop = services.stop_steps([services.SERVICE["luntu"]], remove_containers=True)[0]
        self.assertEqual(luntu_stop.profiles, ("luntu",))
        self.assertEqual(luntu_stop.arguments[:4], ("rm", "--stop", "--force", "luntu-ui"))
        self.assertEqual(services.expand(["all"]), ("ollama", "webui", "terminal", "mcpo", "web-search", "runner",
                                                     "openlit", "clickhouse", "telemetry"))


# CLI validation and dry-run output for the research and insight commands (RUI-3, EXP-6).
class CliTests(StockDefaultsTestCase):
    # Each test gets a disposable project with the MS-SWIFT training enabled.
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="loaf-research-test-")
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name).resolve()
        (self.project / "config").mkdir()
        (self.project / "config/luntu.ini").write_text("[luntu]\nenabled = true\n")
        stored = patch.object(cli.luntu, "stored_settings", return_value=None)
        stored.start()
        self.addCleanup(stored.stop)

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
            (("research", "ui-account", "alice", "--dry-run"), "research ui-account changes only Luntu's accounts"),
            (("research", "export", "x", "--dry-run"), "research export requires --as CHAT"),
            (("research", "measure", "e", "--dry-run"), "research measure requires --dataset FILE"),
            (("run", "elsewhere"), "run knows no service elsewhere"),
            (("stop", "research"), "stop knows no service research"),
            (("setup", "research-key"), "invalid setup part"),
            (("download", "research"), "invalid download part"),
        ):
            with self.subTest(arguments=arguments), redirect_stderr(io.StringIO()) as errors, \
                    self.assertRaises(SystemExit):
                self.invoke(*arguments)
            self.assertIn(message, errors.getvalue())

    # Without training, research list names the setting.
    def test_research_list_needs_the_training_setting(self):
        (self.project / "config/luntu.ini").write_text("")
        with redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(self.invoke("research", "list"), 1)
        self.assertIn("Research training is off", errors.getvalue())
        self.assertIn("Luntu's Configuration page", errors.getvalue())

    # Stop uses the new service names; research is no longer a stop name, Luntu is always included by stop all.
    def test_stop_previews_the_new_service_names(self):
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(self.invoke("stop", "insight", "--dry-run", "-vv"), 0)
        down = next(line for line in output.getvalue().splitlines() if " rm --stop --force " in line)
        self.assertTrue(down.endswith(" rm --stop --force insight-openlit insight-openlit-clickhouse insight-telemetry"),
                        down)
        self.assertNotIn("compose.research.yml", output.getvalue())
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(self.invoke("stop", "--dry-run", "-vv"), 0)
        down = next(line for line in output.getvalue().splitlines() if " down" in line)
        self.assertIn("--profile luntu", down)
        self.assertNotIn("research-controller", output.getvalue())

    # Run insight requires an enabled service and refuses telemetry without OpenLIT; both start with Luntu.
    def test_run_insight_starts_enabled_services_after_luntu(self):
        (self.project / "config/luntu.ini").write_text("")
        with redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(self.invoke("run", "insight", "--dry-run"), 1)
        self.assertIn("Every service of insight is off", errors.getvalue())
        (self.project / "config/luntu.ini").write_text("[openlit]\ntelemetry_enabled = true\n")
        with redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(self.invoke("run", "insight", "--dry-run"), 1)
        self.assertIn("Chat traces ([openlit] telemetry_enabled) need Insight ([openlit] enabled)", errors.getvalue())
        (self.project / "config/luntu.ini").write_text(
            "[openlit]\nenabled = true\ntelemetry_enabled = true\n")
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(self.invoke("run", "insight", "--dry-run", "-vv"), 0)
        self.assertIn("--profile luntu up", output.getvalue())
        up = [line for line in output.getvalue().splitlines() if " up " in line]
        self.assertEqual(len(up), 2)
        self.assertTrue(up[-1].endswith("insight-openlit insight-openlit-clickhouse insight-telemetry"), up[-1])


class ResearchApiTests(StockDefaultsTestCase):
    """loaf research api: the signed workspace API call, dry run and option rules."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="loaf-research-api-test-")
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name).resolve()
        (self.project / "config").mkdir()
        (self.project / "config/luntu.ini").write_text("[luntu]\nenabled = true\n")
        stored = patch.object(cli.luntu, "stored_settings", return_value=None)
        stored.start()
        self.addCleanup(stored.stop)

    def invoke(self, *arguments):
        return cli.main(["--project-dir", str(self.project), *arguments])

    def test_dry_run_and_body_validation_happen_before_docker(self):
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(self.invoke("research", "api", "POST", "/api/projects", '{"name": "try"}', "--dry-run",
                                         "--account", "alice"), 0)
        answer = json.loads(output.getvalue())
        self.assertEqual((answer["dry_run"], answer["method"], answer["path"], answer["account"], answer["json_body"],
                          answer["account_resolved"]),
                         (True, "POST", "/api/projects", "alice", {"name": "try"}, False))
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(self.invoke("research", "api", "POST", "/api/datasets", "--dry-run",
                                         "--field", "description=notes"), 0)
        self.assertEqual(json.loads(output.getvalue())["fields"], {"description": "notes"})
        with redirect_stderr(io.StringIO()) as errors, self.assertRaises(SystemExit):
            self.invoke("research", "list", "--account", "alice")
        self.assertIn("--file and --field are only supported by research api", errors.getvalue())
        for arguments, message in (
            (("research", "api", "GET", "/api/projects", "--file", "f=missing"), "paths must be files"),
            (("research", "api", "GET", "/api/projects", "--field", "missing-equals"), "expected NAME=VALUE"),
            (("research", "api", "POST", "/api/projects", "{bad"), "JSON body is invalid"),
            (("research", "api", "GET", "/api/projects", '{"x": 1}'), "GET requests take no body"),
            (("research", "api", "POST", "/api/projects", "{}", "--field", "a=b"), "not both"),
        ):
            with self.subTest(arguments=arguments), redirect_stderr(io.StringIO()) as errors:
                self.assertEqual(self.invoke(*arguments), 1)
                self.assertIn(message, errors.getvalue())

    def test_answers_print_and_errors_use_the_api_message(self):
        with patch("loaf.cli.luntu_api.call", return_value=(200, {"projects": []})) as call, \
                redirect_stdout(io.StringIO()) as output:
            self.assertEqual(self.invoke("research", "api", "GET", "/api/projects", "--account", "alice"), 0)
        self.assertEqual(json.loads(output.getvalue()), {"projects": []})
        self.assertEqual(call.call_args.args[:5], (self.project, "loaf", "alice", "GET", "/api/projects"))
        self.assertEqual(call.call_args.kwargs["fields"], {})
        self.assertEqual(call.call_args.kwargs["files"], [])
        with patch("loaf.cli.luntu_api.call", return_value=(403, {"error": "This account lacks the permission."})), \
                redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(self.invoke("research", "api", "POST", "/api/projects"), 1)
        self.assertIn("Luntu answered 403: This account lacks the permission.", errors.getvalue())


class LuntuApiUnitTests(unittest.TestCase):
    """The host-side signing and request helpers (without Docker)."""

    def test_helper_script_compiles_and_signs_like_the_gate(self):
        compile(luntu_api.REQUEST_HELPER, "<luntu-api-helper>", "exec")
        expected = luntu_api.signing_headers(b"k" * 32, "alice", 1_700_000_000)
        import hashlib, hmac
        signature = hmac.new(b"k" * 32, b"alice\n1700000000", hashlib.sha256).hexdigest()
        self.assertEqual(expected, {"X-Loaf-Account": "alice", "X-Loaf-Account-Time": "1700000000",
                                    "X-Loaf-Account-Signature": signature})

    def test_account_lookup_defaults_to_the_first_administrator(self):
        listed = [{"id": "a1", "name": "builder", "permissions": ["r.view"], "blocked": False},
                  {"id": "admin", "name": "boss", "permissions": ["x.users"], "blocked": False}]
        self.assertEqual(luntu_api.find_account(listed, "builder")["id"], "a1")
        self.assertEqual(luntu_api.find_account(listed, "boss")["id"], "admin")
        self.assertEqual(luntu_api.find_account(listed, None)["id"], "admin")
        with self.assertRaises(luntu.LuntuError):
            luntu_api.find_account(listed, "missing")
        blocked = [{**listed[1], "blocked": True}]
        with self.assertRaisesRegex(luntu.LuntuError, "blocked"):
            luntu_api.find_account(blocked, None)

    def test_multipart_field_names_cannot_inject_headers(self):
        for bad in ('x"\r\nContent-Disposition: form-data; name="evil=1', "with space=1", "x=y=z"):
            with self.subTest(bad=bad):
                if bad == "x=y=z":
                    self.assertEqual(luntu_api.parse_fields([bad]), {"x": "y=z"})
                else:
                    with self.assertRaises(config.ConfigError):
                        luntu_api.parse_fields([bad])
        with self.assertRaises(config.ConfigError):
            luntu_api.parse_files(['x"\r\n=README.md'])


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
        short = collector.configuration({**environ, "LOAF_INSIGHT_TELEMETRY_RETRY_SECONDS": "5"})
        self.assertEqual(short["exporters"]["otlp_http/openlit"]["retry_on_failure"],
                         {"enabled": True, "initial_interval": "2s", "max_interval": "5s", "max_elapsed_time": "5s"})
        with self.assertRaises(SystemExit):
            collector.configuration({})


# Notes about disabled dashboards in the insight output (INS-2).
class DashboardNoteTests(unittest.TestCase):
    # The note names the turned-off dashboards and their sections.
    def test_run_insight_names_the_turned_off_dashboards_and_how_to_start_them(self):
        settings = config.Settings()
        (note, sections), = insight.dashboards_notes(settings)
        self.assertEqual(note, "OpenLIT is off. Switch Insight on in Luntu under Configuration, General.")
        self.assertEqual(sections, "[openlit]")
        telemetry = dataclasses.replace(settings, insight_telemetry_enabled=True)
        self.assertEqual(insight.dashboards_notes(telemetry), [(note, "[openlit]")])
        both = dataclasses.replace(telemetry, insight_openlit_enabled=True)
        self.assertEqual(insight.dashboards_notes(both), [])


if __name__ == "__main__":
    unittest.main()
