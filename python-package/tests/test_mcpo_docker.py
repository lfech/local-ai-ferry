"""Offline checks of the Docker command lines and decisions of mcpo.docker_run and mcpo.prepare."""

import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from loaf import config, mcpo

DEFINITION = {"mcpServers": {"py": {"command": "uvx", "args": ["--from", "demo==1.0.0", "demo-cli"]}}}
LAYERS = ["sha256:one", "sha256:two"]
NAMESPACE = "loaf-test"


# A scripted Docker CLI: answers the queries of prepare and records each helper container run.
class FakeDocker:
    def __init__(self, *, api="1.45", volumes=(), labels=None, check_code=0, prepare_code=0, probe_code=0):
        self.api, self.volumes, self.check_code = api, list(volumes), check_code
        self.prepare_code, self.probe_code = prepare_code, probe_code
        self.labels = {"com.docker.compose.project": NAMESPACE, "com.docker.compose.volume": mcpo.VOLUME_KEY} \
            if labels is None else labels
        self.runs, self.created, self.driver = [], [], "local"

    def output(self, command, **_):
        if command[:2] == ["docker", "version"]:
            return self.api + "\n"
        if command[:3] == ["docker", "image", "inspect"]:
            return f"sha256:id {json.dumps(LAYERS)}\n"
        if command[:3] == ["docker", "volume", "ls"]:
            return "\n".join(self.volumes) + "\n"
        if command[:3] == ["docker", "volume", "inspect"]:
            return json.dumps([{"Labels": self.labels, "Driver": self.driver, "Options": None}])
        raise AssertionError(command)

    def run(self, command, **options):
        if command[:3] == ["docker", "volume", "create"]:
            self.created.append(command)
            return subprocess.CompletedProcess(command, 0)
        mode = command[command.index("sha256:id") + 1]
        self.runs.append((mode, command, options))
        code = {"check": self.check_code, "prepare": self.prepare_code, "probe": self.probe_code}.get(mode, 0)
        if code and options.get("check", True):
            raise subprocess.CalledProcessError(code, command)
        stdout = json.dumps({"locks": True}).encode() if mode == "locks" else b""
        return subprocess.CompletedProcess(command, code, stdout=stdout)

    def modes(self):
        return [mode for mode, _, _ in self.runs]


# MCP-1
class DockerRunTests(unittest.TestCase):
    def run_helper(self, *arguments, **options):
        with patch("subprocess.run") as run:
            mcpo.docker_run(Path("/project"), "image", "mode", *arguments, **options)
        return run.call_args.args[0], run.call_args.kwargs

    def test_default_run_is_hardened_and_offline(self):
        command, options = self.run_helper("one")
        self.assertEqual(command[-3:], ["image", "mode", "one"])
        for part in ("--rm", "--read-only", "--cap-drop", "no-new-privileges"):
            self.assertIn(part, command)
        self.assertEqual(command[command.index("--network") + 1], "none")
        self.assertNotIn("--user", command)
        self.assertNotIn("--mount", command)
        self.assertEqual((options["cwd"], options["check"]), (Path("/project"), True))

    def test_volume_is_read_only_unless_writable(self):
        command, _ = self.run_helper(namespace="loaf-x")
        self.assertTrue(command[command.index("--mount") + 1].endswith(f"target={mcpo.VOLUME},readonly"))
        self.assertIn("source=loaf-x-tools", command[command.index("--mount") + 1])
        command, _ = self.run_helper(namespace="loaf-x", writable=True)
        self.assertFalse(command[command.index("--mount") + 1].endswith("readonly"))
        self.assertEqual(command[command.index("--user") + 1], "0:0")
        self.assertEqual(command.count("--cap-add"), 2)

    def test_network_streams_check_and_trace_are_passed_on(self):
        with patch("builtins.print") as shown:
            command, options = self.run_helper(network="bridge", check=False, trace=True, input=b"x")
        self.assertEqual(command[command.index("--network") + 1], "bridge")
        self.assertEqual((options["check"], options["input"]), (False, b"x"))
        self.assertTrue(shown.call_args.args[0].startswith("+ docker run"))


class PrepareTests(unittest.TestCase):
    def prepare(self, docker, *, online=False):
        with patch("subprocess.check_output", docker.output), patch("subprocess.run", docker.run):
            return mcpo.prepare(Path("/project"), NAMESPACE, DEFINITION, "registry", online=online)

    def key(self):
        return mcpo.generation(DEFINITION, mcpo.image_identity(LAYERS))

    def test_old_docker_api_is_refused_before_any_run(self):
        docker = FakeDocker(api="1.44")
        with self.assertRaises(config.ConfigError):
            self.prepare(docker, online=True)
        self.assertEqual((docker.runs, docker.created), ([], []))

    def test_prepared_volume_is_reused_offline(self):
        docker = FakeDocker(volumes=[mcpo.volume_name(NAMESPACE)])
        self.assertEqual(self.prepare(docker), self.key())
        self.assertEqual(docker.modes(), ["check"])

    def test_missing_preparation_is_refused_offline_without_changes(self):
        for docker in (FakeDocker(), FakeDocker(volumes=[mcpo.volume_name(NAMESPACE)], check_code=3)):
            with self.subTest(volume=bool(docker.volumes)), self.assertRaises(config.ConfigError) as caught:
                self.prepare(docker)
            self.assertIn("loaf download mcpo", str(caught.exception))
            self.assertEqual(docker.created, [])
            self.assertNotIn("publish", docker.modes())

    def test_unexpected_check_failure_is_raised(self):
        docker = FakeDocker(volumes=[mcpo.volume_name(NAMESPACE)], check_code=2)
        with self.assertRaises(subprocess.CalledProcessError):
            self.prepare(docker, online=True)
        self.assertNotIn("prepare", docker.modes())

    def test_foreign_volume_is_refused(self):
        for options in ({"labels": {}}, {"labels": {"com.docker.compose.project": "other",
                                                    "com.docker.compose.volume": mcpo.VOLUME_KEY}}):
            docker = FakeDocker(volumes=[mcpo.volume_name(NAMESPACE)], **options)
            with self.assertRaises(config.ConfigError) as caught:
                self.prepare(docker, online=True)
            self.assertIn("does not belong", str(caught.exception))
            self.assertEqual(docker.runs, [])
        docker = FakeDocker(volumes=[mcpo.volume_name(NAMESPACE)])
        docker.driver = "nfs"
        with self.assertRaises(config.ConfigError):
            self.prepare(docker, online=True)

    def test_online_preparation_creates_the_volume_and_publishes(self):
        docker = FakeDocker()
        self.assertEqual(self.prepare(docker, online=True), self.key())
        self.assertEqual(docker.modes(), ["prepare", "probe", "publish"])
        self.assertEqual(len(docker.created), 1)
        prepare = docker.runs[0]
        self.assertEqual(prepare[1][prepare[1].index("--network") + 1], "bridge")
        request = json.loads(prepare[2]["input"])
        self.assertEqual((request["definition"], request["registry"], request["generation"]),
                         (DEFINITION, "registry", self.key()))
        self.assertNotIn("locks", request)
        # Only publishing may write to the volume.
        self.assertEqual([("--user" in command) for _, command, _ in docker.runs], [False, False, True])

    def test_failed_check_on_existing_volume_reprepares_with_locks(self):
        docker = FakeDocker(volumes=[mcpo.volume_name(NAMESPACE)], check_code=3)
        self.prepare(docker, online=True)
        self.assertEqual(docker.modes(), ["check", "locks", "prepare", "probe", "publish"])
        self.assertEqual(json.loads(docker.runs[2][2]["input"])["locks"], {"locks": True})
        self.assertEqual(docker.created, [])

    def test_failed_preparation_publishes_nothing(self):
        docker = FakeDocker(prepare_code=1)
        with self.assertRaises(config.ConfigError) as caught:
            self.prepare(docker, online=True)
        self.assertIn("preparation failed", str(caught.exception))
        self.assertEqual((docker.modes(), docker.created), (["prepare"], []))

        docker = FakeDocker(probe_code=1)
        with self.assertRaises(config.ConfigError):
            self.prepare(docker, online=True)
        self.assertEqual((docker.modes(), docker.created), (["prepare", "probe"], []))

        docker = FakeDocker(probe_code=2)
        with self.assertRaises(subprocess.CalledProcessError):
            self.prepare(docker, online=True)
        self.assertNotIn("publish", docker.modes())


if __name__ == "__main__":
    unittest.main()
