"""The base images that the command guard lets the daemon pull before a build."""

import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest import mock

from loaf import assets, basepull, cli, config, deployment, store

DIGEST = "@sha256:" + "ab" * 32


class BasePullTests(unittest.TestCase):
    def folder(self, name):
        return (assets.DATA_DIR / "docker" / name / "Dockerfile").read_text(encoding="utf-8")

    def test_only_the_stages_of_the_target_count(self):
        text = (f"ARG BASE=one:1{DIGEST}\nARG MODE=small\nFROM tool:1{DIGEST} AS tool\nFROM big:1{DIGEST} AS kind-big\n"
                "FROM ${BASE} AS kind-small\nCOPY --from=tool /a \\\n  /a\nFROM kind-${MODE} AS final\nCOPY --from=extra / /\n"
                "RUN --mount=type=bind,from=mounted,target=/m true from=nothing\n"
                f"FROM mounted:1{DIGEST} AS mounted\nFROM scratch AS files\nCOPY --from=final / /\n")
        self.assertEqual(set(basepull.bases(text, "final")), {f"one:1{DIGEST}", f"tool:1{DIGEST}", f"mounted:1{DIGEST}"})
        self.assertEqual(set(basepull.bases(text, "final", {"MODE": "big"})), {f"big:1{DIGEST}", f"mounted:1{DIGEST}"})
        self.assertIn(f"two:2{DIGEST}", basepull.bases(text, None, {"BASE": f"two:2{DIGEST}"}))

    # The largest base is about 20 GB: a build without vLLM must not pull it.
    def test_the_worker_pulls_vllm_only_for_its_own_variant(self):
        text = self.folder("swift")
        args = {"VLLM_IMAGE": "vllm", "SWIFT_IMAGE": "slim", "PYTHON_IMAGE": "python"}
        self.assertNotIn("vllm", basepull.bases(text, "loaf-swift-cpu", args))
        self.assertIn("vllm", basepull.bases(text, "loaf-swift-cuda", args))

    # Every shipped recipe resolves to named images.
    def test_every_recipe_has_bases(self):
        for path in (assets.DATA_DIR / "docker").glob("*/Dockerfile"):
            args = {name: f"x:1{DIGEST}" for name in basepull.re.findall(r"\$\{(\w+_IMAGE)\}", path.read_text())}
            with self.subTest(path.parent.name):
                found = basepull.bases(path.read_text(encoding="utf-8"), None, {**args, "OLLAMA_MODE": "cpu"})
                self.assertTrue(found)
                self.assertTrue(all("@sha256:" in name for name in found), found)

    def test_only_a_missing_image_with_a_digest_is_pulled(self):
        run = mock.Mock()
        basepull.pull([f"a:1{DIGEST}", f"a:1{DIGEST}", f"b:1{DIGEST}", "c:1"], run, lambda name: name.startswith("b"))
        run.assert_called_once_with(["docker", "pull", f"a:1{DIGEST}"])

    # Only the guard pulls by itself, and then builds without --pull, which would ask the registry again.
    def test_the_guard_pulls_before_it_builds(self):
        step = deployment.Step(("insight",), ("build", "--pull", "telemetry"), "Build")
        definition = '{"services": {"telemetry": {"build": {"context": "%s", "args": {"TELEMETRY_IMAGE": "t:1%s"}}}}}' % (
            assets.DATA_DIR / "docker" / "telemetry", DIGEST)
        for guard in (True, False):
            compose = cli.Compose(Path("."), settings=config.Settings())
            compose.status = SimpleNamespace(run=lambda text, work, **_: work())
            environment = {**os.environ, **({store.ENVIRONMENT: "/db"} if guard else {})}
            with (self.subTest(guard=guard), mock.patch.dict(os.environ, environment, clear=True),
                  mock.patch.object(compose, "prepare_step", return_value={}),
                  mock.patch.object(cli, "docker_query", return_value=definition),
                  mock.patch.object(basepull, "present", return_value=False),
                  mock.patch.object(cli.subprocess, "run") as run):
                compose.execute(step)
            commands = [call.args[0] for call in run.call_args_list]
            pulls = [command[2] for command in commands if command[:2] == ["docker", "pull"]]
            self.assertEqual(f"t:1{DIGEST}" in pulls, guard)
            self.assertEqual("--pull" in commands[-1], not guard)
            self.assertIn("build", commands[-1])
