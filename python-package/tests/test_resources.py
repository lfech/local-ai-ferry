"""loaf docker ps and rm against a fake Docker daemon: ownership, report, confirmation and removal order."""

from contextlib import redirect_stderr, redirect_stdout
import io
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from loaf import cli, config, mcpo, resources, transfer
from tests import StockDefaultsTestCase


KEY = "a" * 64
OTHER_KEY = "b" * 64


class FakeDocker:
    """Answer the listing, inspect and removal commands that loaf docker uses."""

    # Build a fixture deployment plus unrelated and impostor resources.
    def __init__(self, namespace="loaf"):
        project = {"com.docker.compose.project": namespace}
        terminal = {"loaf.terminal.project": namespace}
        self.containers = {
            "c1": self.container(f"{namespace}-open-webui-1", {**project, "com.docker.compose.service": "open-webui"},
                                 "running", health="healthy"),
            "c2": self.container(f"{namespace}-ollama-offline-1",
                                 {**project, "com.docker.compose.service": "ollama-offline"}, "exited", code=137),
            # Chat containers inherit the Compose labels of the provisioner's image.
            "c3": self.container(f"{namespace}-terminal-{KEY}",
                                 {**project, "com.docker.compose.service": "terminal-server", **terminal,
                                  "loaf.terminal.workspace": KEY, "loaf.terminal.chat-id": "chat"}, "running"),
            "c4": self.container(f"{namespace}-terminal-{OTHER_KEY}", {**terminal, "loaf.terminal.workspace": OTHER_KEY},
                                 "exited"),
            # Same labels, but a name this deployment's provisioner never gives.
            "c5": self.container("intruder", {**terminal, "loaf.terminal.workspace": KEY}, "running"),
            "c6": self.container("loaf-v2-open-webui-1", {"com.docker.compose.project": "loaf-v2",
                                                          "com.docker.compose.service": "open-webui"}, "running"),
        }
        self.networks = {
            "n1": {"Name": f"{namespace}_inference", "Internal": True,
                   "Labels": {**project, "com.docker.compose.network": "inference"}},
            "n2": {"Name": f"{namespace}-terminal-{KEY}", "Internal": True,
                   "Labels": {**terminal, "loaf.terminal.workspace": KEY}},
            "n3": {"Name": f"{namespace}-terminal-connected", "Internal": False,
                   "Labels": {**terminal, "loaf.terminal.connected": "true"}},
            "n4": {"Name": "loaf-v2_inference", "Internal": True,
                   "Labels": {"com.docker.compose.project": "loaf-v2", "com.docker.compose.network": "inference"}},
        }
        self.volumes = [f"{namespace}-models", f"{namespace}-terminals", f"{namespace}-login",
                        "models", "loaf-v2-models"]
        tag = "latest" if namespace == "loaf" else namespace.removeprefix("loaf-")
        self.images = [f"loaf/open-webui:{tag}", f"loaf/login:{tag}", "loaf/open-webui:v2",
                       "local/open-webui:latest", "<none>:<none>"]
        self.calls = []

    # Construct one container record in the shape Docker inspect returns.
    @staticmethod
    def container(name, labels, status, *, health=None, code=0):
        state = {"Status": status, "Running": status == "running", "ExitCode": code}
        if health:
            state["Health"] = {"Status": health}
        return {"Name": "/" + name, "Config": {"Labels": labels}, "State": state}

    # Return identifiers whose labels match a `label=key=value` filter.
    def labeled(self, objects, label):
        key, value = label.removeprefix("label=").split("=", 1)
        return [identifier for identifier, record in objects.items()
                if (record["Config"]["Labels"] if "Config" in record else record["Labels"]).get(key) == value]

    # Resolve an id or name reference to its fixture identifier.
    def find(self, objects, reference):
        return next(identifier for identifier, record in objects.items()
                    if reference in (identifier, record["Name"].removeprefix("/")))

    # Dispatch a Docker command and mutate the fixture state like the daemon.
    def __call__(self, command, **kwargs):
        self.calls.append(command)
        arguments = command[1:]
        output = ""
        if arguments[:2] in (["container", "ls"], ["network", "ls"]):
            objects = self.containers if arguments[0] == "container" else self.networks
            output = "\n".join(self.labeled(objects, arguments[-1]))
        elif arguments[1:2] == ["inspect"]:
            objects = self.containers if arguments[0] == "container" else self.networks
            output = json.dumps([objects[identifier] for identifier in arguments[2:] if identifier in objects])
        elif arguments[:2] == ["image", "ls"]:
            output = "\n".join(json.dumps({
                "Repository": image.split(":")[0], "Tag": image.split(":")[1], "Size": "1.5GB",
                "CreatedSince": "2 days ago", "ID": "0123456789abcdef",
            }) for image in self.images)
        elif arguments[:2] == ["volume", "ls"]:
            output = "\n".join(json.dumps({"Name": name, "Driver": "local"}) for name in self.volumes)
        elif arguments[:2] == ["container", "stop"]:
            for name in arguments[2:]:
                self.containers[self.find(self.containers, name)]["State"].update(Status="exited", Running=False)
            # The provisioner removes its temporary and stopped workspaces' bridges when it stops.
            self.networks.pop("n2", None)
        elif arguments[:2] == ["container", "rm"]:
            for name in arguments[3:]:
                del self.containers[self.find(self.containers, name)]
        elif arguments[:2] == ["network", "rm"]:
            for name in arguments[2:]:
                del self.networks[self.find(self.networks, name)]
        elif arguments[:2] == ["volume", "rm"]:
            self.volumes = [name for name in self.volumes if name not in arguments[2:]]
        elif arguments[:2] == ["image", "rm"]:
            self.images = [name for name in self.images if name not in arguments[2:]]
        else:
            raise AssertionError(f"Unexpected Docker command {command}")
        return subprocess.CompletedProcess(command, 0, stdout=output)

    # Report the removal calls in execution order.
    def removals(self):
        return [call[1:3] for call in self.calls if call[2] in ("stop", "rm")]


# DCK-1, SRV-4
class ResourceTests(StockDefaultsTestCase):
    # Give each test a fresh fake daemon and temporary project.
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.docker = FakeDocker()
        stored = patch.object(cli.luntu, "stored_settings", return_value=None)
        stored.start()
        self.addCleanup(stored.stop)

    # Run a docker subcommand against the fake daemon with scripted input.
    def invoke(self, *arguments, answer=None, tty=True):
        output, errors = io.StringIO(), io.StringIO()
        with (
            patch("loaf.resources.subprocess.run", side_effect=self.docker),
            patch("sys.stdin.isatty", return_value=tty),
            patch("builtins.input", return_value=answer) as prompt,
            redirect_stdout(output), redirect_stderr(errors),
        ):
            code = cli.main(["--project-dir", self.folder.name, "docker", *arguments])
        self.prompt = prompt
        return code, output.getvalue(), errors.getvalue()

    # The report lists only this deployment's resources in aligned tables.
    def test_ps_reports_only_the_deployments_resources_in_aligned_tables(self):
        code, output, _ = self.invoke("ps")
        self.assertEqual(code, 0)
        self.assertEqual(output, f"""\
Docker resources of deployment loaf

Containers (4)
  SERVICE         STATE             NAME
  ollama-offline  exited (137)      loaf-ollama-offline-1
  open-webui      running, healthy  loaf-open-webui-1
  terminal-chat   running           loaf-terminal-{KEY}
  terminal-draft  exited (0)        loaf-terminal-{OTHER_KEY}

Images (1)
  IMAGE                   SIZE   CREATED     ID
  loaf/open-webui:latest  1.5GB  2 days ago  0123456789ab

Volumes (2)
  CONTENT                DRIVER  NAME
  Ollama models          local   loaf-models
  terminal user folders  local   loaf-terminals

Networks (3)
  PURPOSE             INTERNAL  NAME
  inference           yes       loaf_inference
  terminal-workspace  yes       loaf-terminal-{KEY}
  terminal-connected  no        loaf-terminal-connected
""")
        self.assertEqual(self.docker.removals(), [])

    # Luntu's workers carry the namespace label of the runner, so ps lists them and another deployment's stay out.
    def test_ps_lists_the_luntu_workers_of_this_deployment_only(self):
        self.docker.containers["w1"] = self.docker.container("charming_curie", {"loaf.luntu.namespace": "loaf"}, "running")
        self.docker.containers["w2"] = self.docker.container("other_one", {"loaf.luntu.namespace": "loaf-v2"}, "running")
        code, output, _ = self.invoke("ps")
        self.assertEqual(code, 0)
        self.assertIn("luntu worker    running           charming_curie", output)
        self.assertNotIn("other_one", output)

    # Selecting another namespace switches every section's resources.
    def test_version_selects_another_deployment(self):
        code, output, _ = self.invoke("ps", "--namespace", "v2")
        self.assertEqual(code, 0)
        self.assertIn("Docker resources of deployment loaf-v2", output)
        for name in ("loaf-v2-open-webui-1", "loaf/open-webui:v2", "loaf-v2-models", "loaf-v2_inference"):
            self.assertIn(name, output)
        self.assertNotIn("loaf-open-webui-1", output)

    # `rm all` stops services, then removes containers, networks, volumes, images.
    def test_rm_all_stops_services_then_removes_in_dependency_order(self):
        code, output, errors = self.invoke("rm", "all", answer="y")
        self.assertEqual(code, 0, errors)
        self.prompt.assert_called_once_with("\nRemove 10 resources? [y/N] ")
        self.assertEqual(self.docker.removals(), [
            ["container", "stop"], ["container", "rm"], ["network", "rm"], ["volume", "rm"], ["image", "rm"],
        ])
        stop, remove = [call for call in self.docker.calls if call[2] in ("stop", "rm")][:2]
        # Only the running Compose service stops gracefully; the provisioner's workspaces go with --force.
        self.assertEqual(stop, ["docker", "container", "stop", "loaf-open-webui-1"])
        self.assertEqual(remove[:4], ["docker", "container", "rm", "--force"])
        self.assertEqual(sorted(remove[4:]), sorted([
            "loaf-open-webui-1", "loaf-ollama-offline-1", f"loaf-terminal-{KEY}", f"loaf-terminal-{OTHER_KEY}",
        ]))
        # The stopped provisioner removed a bridge after the listing; only existing networks are removed.
        self.assertIn(["docker", "network", "rm", "loaf_inference", "loaf-terminal-connected"], self.docker.calls)
        self.assertEqual(sorted(self.docker.containers), ["c5", "c6"])
        self.assertEqual(self.docker.volumes, ["loaf-login", "models", "loaf-v2-models"])
        self.assertEqual(self.docker.images, ["loaf/login:latest", "loaf/open-webui:v2",
                                             "local/open-webui:latest", "<none>:<none>"])
        self.assertIn("Removed 9 Docker resources of deployment loaf.", output)
        self.assertIn("Stop 1 service container: [ok]\n", output)

    # Declining or lacking a terminal leaves every resource in place.
    def test_rm_without_confirmation_removes_nothing(self):
        for answer in ("", "n", "no thanks"):
            with self.subTest(answer=answer):
                self.assertEqual(self.invoke("rm", "volumes", "containers", answer=answer)[0], 1)
                self.assertEqual(self.docker.removals(), [])
        code, _, errors = self.invoke("rm", "containers", tty=False)
        self.assertEqual(code, 1)
        self.assertIn("Confirm the removal in a terminal, or add --force.", errors)
        self.assertEqual(self.docker.removals(), [])

    # Dependent resource types cannot be removed while containers remain.
    def test_rm_refuses_networks_volumes_and_images_while_containers_remain(self):
        for kind in ("volumes", "networks", "images"):
            with self.subTest(kind=kind):
                code, output, errors = self.invoke("rm", kind, "--force")
                self.assertEqual(code, 1)
                self.assertIn("Deployment loaf still has 4 containers", errors)
                self.assertIn(f"docker rm containers {kind}", errors)
                self.assertEqual(output, "")
                self.assertEqual(self.docker.removals(), [])
                self.prompt.assert_not_called()

    # Removing one selected type leaves all other resource types alone.
    def test_rm_with_yes_removes_only_the_selected_type(self):
        self.docker.containers = {name: record for name, record in self.docker.containers.items()
                                  if name in ("c5", "c6")}
        code, output, errors = self.invoke("rm", "volumes", "--force", "-v")
        self.assertEqual(code, 0, errors)
        self.prompt.assert_not_called()
        self.assertEqual(self.docker.removals(), [["volume", "rm"]])
        self.assertIn("+ docker volume rm loaf-models loaf-terminals", output)
        self.assertIn("Removed 2 Docker resources of deployment loaf.", output)
        self.assertEqual(self.invoke("rm", "volumes", "--force")[1].splitlines()[-1], "Nothing to remove.")

    # The research workers' images and the sessions of the sign-in gate belong to the deployment as well.
    def test_rm_includes_the_worker_images_and_the_gate_sessions(self):
        self.docker.containers = {}
        self.docker.images += ["loaf/swift:latest", "loaf/dataprep:latest", "loaf/swift:v2"]
        self.docker.volumes += ["loaf-research-ui-gate", "loaf-v2-research-ui-gate"]
        code, _, errors = self.invoke("rm", "images", "volumes", "--force")
        self.assertEqual(code, 0, errors)
        self.assertEqual([name for name in self.docker.images if "swift" in name or "dataprep" in name], ["loaf/swift:v2"])
        self.assertEqual([name for name in self.docker.volumes if "gate" in name], ["loaf-v2-research-ui-gate"])

    # A dry run prints the plan without calling Docker at all.
    def test_dry_run_needs_no_docker(self):
        code, output, _ = self.invoke("rm", "images", "volumes", "--dry-run", "--namespace", "v2")
        self.assertEqual(code, 0)
        self.assertEqual(self.docker.calls, [])
        self.assertEqual(output, """\
Plan for deployment loaf-v2
  Require that deployment loaf-v2 has no containers
  Remove the volumes loaf-v2-models, loaf-v2-chats, loaf-v2-terminals, loaf-v2-tools, \
loaf-v2-telemetry, loaf-v2-telemetry-dashboard, loaf-v2-models-research, loaf-v2-research-datasets, \
loaf-v2-models-training, loaf-v2-luntu, loaf-v2-research-ui-gate, loaf-v2-luntu-runner-docker, loaf-v2-luntu-guard-docker, loaf-v2-terminal-server-docker
  Remove the images loaf/ollama-online:v2, loaf/ollama-offline:v2, loaf/open-webui:v2, loaf/open-terminal:v2, \
loaf/mcpo:v2, loaf/searxng:v2, loaf/insight-openlit-clickhouse:v2, loaf/insight-openlit:v2, loaf/telemetry:v2, loaf/luntu:v2, \
loaf/swift:v2, loaf/swift-cuda-slim:v2, loaf/swift-cuda:v2, loaf/swift-cpu:v2, loaf/dataprep:v2
""")

    # Bad command shapes fail before any Docker call or prompt.
    def test_invalid_arguments_are_rejected_before_docker(self):
        for arguments, message in (
            ((), "docker requires a command: ps, rm or prune."),
            (("start",), "invalid docker command. Use ps, rm or prune."),
            (("ps", "volumes"), "docker ps takes no arguments."),
            (("ps", "--dry-run"), "docker ps changes nothing. Omit --dry-run."),
            (("rm",), "docker rm requires one or more types"),
            (("rm", "container"), "docker rm knows no type container. Did you mean containers?"),
            (("rm", "images", "images"), "Specify each resource type once."),
            (("ps", "--force"), "--force is only supported by setup, docker rm, docker prune and clean --full."),
            (("rm", "all", "--yes"), "--yes is now --force."),
            (("rm", "all", "--attach"), "--attach is available for Compose and transfer commands."),
        ):
            with self.subTest(arguments=arguments), self.assertRaises(SystemExit):
                self.invoke(*arguments)
            self.assertEqual(self.docker.calls, [])
        with redirect_stderr(io.StringIO()) as errors, self.assertRaises(SystemExit):
            cli.main(["stop", "--force"])
        self.assertIn("--force is only supported by setup, docker rm, docker prune and clean --full.", errors.getvalue())

    # `all` expands to the four resource types in dependency order.
    def test_all_selects_every_type(self):
        self.assertEqual(resources.plan("loaf", resources.KINDS)[0],
                         "Stop the running services of deployment loaf, then remove all of its containers")
        self.assertEqual(len(resources.plan("loaf", resources.KINDS)), 4)
        self.assertEqual(resources.quantity(1, "image"), "1 image")
        self.assertEqual(resources.quantity(0, "image"), "0 images")


class ComposeVolumeTests(unittest.TestCase):
    # Missing volumes are created with the labels Compose would apply.
    def test_missing_volumes_get_the_labels_of_compose_volumes(self):
        calls = []

        # Fake Docker where only the first volume is missing.
        def docker(command, **kwargs):
            calls.append(command)
            missing = command[1:3] == ["volume", "inspect"] and command[3] == "loaf-v2-models"
            return subprocess.CompletedProcess(command, 1 if missing else 0, stdout=b"")

        with TemporaryDirectory() as folder, patch("loaf.transfer.subprocess.run", side_effect=docker), \
                patch("loaf.transfer.subprocess.check_output", side_effect=lambda command, **_: docker(command).stdout):
            transfer.ensure_compose_volume(folder, "loaf-v2", "models")
            transfer.ensure_compose_volume(folder, "loaf-v2", "chats")
        self.assertEqual(calls, [
            ["docker", "volume", "inspect", "loaf-v2-models"],
            ["docker", "volume", "create", "--label", "com.docker.compose.project=loaf-v2",
             "--label", "com.docker.compose.volume=models", "loaf-v2-models"],
            ["docker", "volume", "inspect", "loaf-v2-chats"],
        ])

    # Import and preparation accept each other's tools volume, also one from before its label changed.
    def test_import_and_preparation_accept_the_same_tools_volumes(self):
        for key, accepted in ((mcpo.VOLUME_KEY, True), ("mcpo", True), ("chats", False)):
            volume = {"Name": "loaf-tools", "Driver": "local", "Options": None,
                      "Labels": {"com.docker.compose.project": "loaf", "com.docker.compose.volume": key}}

            # Answer the Docker queries of mcpo.prepare.
            def output(command, **_):
                if command[1] == "version":
                    return "1.45\n"
                if command[1] == "image":
                    return 'sha256:1 ["sha256:2"]'
                return "loaf-tools\n" if command[2] == "ls" else json.dumps([volume])

            with self.subTest(key=key), patch("loaf.mcpo.subprocess.check_output", side_effect=output), \
                    patch("loaf.mcpo.docker_run", return_value=subprocess.CompletedProcess([], 0)):
                if accepted:
                    transfer.check_mcpo_volume(volume, "loaf")
                    self.assertTrue(mcpo.prepare(Path("."), "loaf", {"mcpServers": {}}, config.NPM_REGISTRY, online=False))
                else:
                    with self.assertRaises(transfer.TransferError):
                        transfer.check_mcpo_volume(volume, "loaf")
                    with self.assertRaisesRegex(config.ConfigError, "does not belong"):
                        mcpo.prepare(Path("."), "loaf", {"mcpServers": {}}, config.NPM_REGISTRY, online=False)


# Standalone discovery entry point for the resource tests.
if __name__ == "__main__":
    unittest.main()
