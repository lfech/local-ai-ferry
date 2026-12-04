# tests/test_docker_research.py - Acceptance gate 1 of live model research, offline on CPU.
"""Run the research reference fixture on the serving runner while ordinary requests stream.

The case drives the real loaf commands in two disposable namespaces with the locally built images:
download the reference model, stage the reference recipe, serve offline on CPU, start the controller, and
check the conformance margins, the unchanged ordinary streams and serving containers, the dispatcher's refusals,
and a reproduction after a backup is restored into the second namespace.
"""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
from textwrap import dedent
import time
import unittest
from uuid import uuid4

from loaf import transfer
from loaf.testing import Precondition
from tests import DATA, ROOT
from tests.docker_support import DOCKER_COMPOSE, DOCKER_TESTS, command, local_image_precondition

RESEARCH_TESTS = DOCKER_TESTS and os.environ.get("RUN_RESEARCH_TESTS") == "1"
# The tag of the locally built images to test, such as a disposable build's; the default deployment's by default.
SOURCE_TAG = os.environ.get("LOAF_TEST_RESEARCH_TAG", "latest")
MODEL = "hf.co/ggml-org/stories15M_MOE:F16"
# The images whose research scripts must match the checkout; the test tags them into its namespaces.
IMAGES = {"loaf/ollama-offline": {"/usr/local/lib/loaf/research-dispatcher.py": "docker/ollama/research-dispatcher.py",
                                  "/usr/lib/ollama/llama-server": "docker/ollama/research-runner"},
          "loaf/research": {f"/opt/loaf-research/{name}": f"docker/research/{name}"
                            for name in ("controller.py", "client.py", "gguf.py", "otlp.py")},
          # The downloader, and the WebUI that streams the ordinary requests.
          "loaf/ollama-online": {}, "loaf/open-webui": {}}
# The pinned CPU build of the reference margins; another build checks the conformance tolerance only.
PINNED_BUILD = "b1-f5e6915c2"
DRIFT = 1e-4
STREAM = {"model": "stories15m-moe", "prompt": "Once upon a time", "stream": True,
          "options": {"temperature": 0, "seed": 1, "num_predict": 48}}
OLLAMA_STREAM = dedent("""\
    import json, sys
    from urllib.request import Request, urlopen

    request = Request("http://ollama-offline:11434/api/generate", data=sys.stdin.buffer.read(),
                      headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=300) as response:
        print("".join(json.loads(line).get("response", "") for line in response if line.strip()))
""")
DISPATCHER_CALL = dedent("""\
    import json, sys
    from urllib.error import HTTPError
    from urllib.request import Request, urlopen

    key = open("/run/secrets/research-key").read().strip()
    method, path, body = sys.argv[1], sys.argv[2], sys.stdin.read() or None
    request = Request("http://127.0.0.1:8085" + path, data=body and body.encode(), method=method,
                      headers={"Authorization": "Bearer " + key})
    try:
        with urlopen(request, timeout=120) as response:
            print(json.dumps({"status": response.status, "body": json.loads(response.read())}))
    except HTTPError as error:
        print(json.dumps({"status": error.code, "body": json.loads(error.read())}))
""")


def check_scripts():
    """The images must carry the checkout's research scripts, or the case would test an older build."""
    for image, files in IMAGES.items():
        for inside, source in files.items():
            baked = command(["docker", "run", "--rm", "--pull", "never", "--network", "none", "--entrypoint", "cat",
                             f"{image}:{SOURCE_TAG}", inside], timeout=60)
            if baked != (DATA / source).read_text():
                raise AssertionError(f"{image}:{SOURCE_TAG} has another {inside} than {source}. Rebuild with "
                                     "`loaf build --namespace ''`.")


SCRIPTS = Precondition("Research scripts in the local images", check_scripts,
                       tuple(local_image_precondition(f"{image}:{SOURCE_TAG}") for image in IMAGES))


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class Deployment:
    """One disposable loaf project and namespace, driven through the loaf command."""

    def __init__(self, root: Path, namespace: str):
        self.root, self.namespace = root / namespace, namespace
        (self.root / "config").mkdir(parents=True)
        (self.root / "config/config.ini").write_text(dedent(f"""\
            [launcher]
            namespace = {namespace}
            [webui]
            port = {free_port()}
            [terminal_server]
            enabled = false
            [mcpo]
            enabled = false
            [web_search]
            enabled = false
            [research]
            enabled = true
            recipes = stories15m-moe-shakespeare
            """))
        (self.root / "config/models.ini").write_text(f"[models.stories15m-moe]\nname = stories15m-moe\nmodel = {MODEL}\n")
        key = self.root / "config/research.key"
        key.write_text(secrets.token_urlsafe(32) + "\n")
        key.chmod(0o600)
        for image in IMAGES:
            command(["docker", "image", "tag", f"{image}:{SOURCE_TAG}", f"{image}:{namespace}"])

    def loaf(self, *arguments, timeout=900, check=True) -> str:
        result = subprocess.run([sys.executable, "-m", "loaf", "--project-dir", str(self.root), *arguments],
                                capture_output=True, text=True, timeout=timeout, cwd=self.root)
        if check and result.returncode:
            raise AssertionError(f"loaf {' '.join(arguments)} exited with {result.returncode}\n"
                                 f"{result.stdout}\n{result.stderr}")
        return result.stdout

    def container(self, service: str) -> str:
        return command(["docker", "ps", "--quiet", "--filter", f"label=com.docker.compose.project=loaf-{self.namespace}",
                        "--filter", f"label=com.docker.compose.service={service}"]).strip()

    def exec(self, service: str, *arguments, input=None, timeout=300) -> str:
        return command(["docker", "exec", "-i", self.container(service), *arguments], input=input, timeout=timeout)

    def dispatcher(self, method: str, path: str, body=None) -> tuple[int, object]:
        answer = json.loads(self.exec("ollama-offline", "python3", "-c", DISPATCHER_CALL, method, path,
                                      input=None if body is None else json.dumps(body)))
        return answer["status"], answer["body"]

    def record(self, run_id: str) -> dict:
        return json.loads(self.exec("research-controller", "python3", "/opt/loaf-research/client.py", "show",
                                    run_id, "--json"))

    def submit(self, *arguments) -> str:
        output = self.loaf("research", *arguments)
        return output.split("Submitted run ", 1)[1].split(".", 1)[0].split(",", 1)[0]

    def wait(self, run_id: str, timeout=600) -> dict:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            record = self.record(run_id)
            if record["state"] not in ("queued", "running"):
                return record
            time.sleep(1)
        raise AssertionError(f"run {run_id} did not finish within {timeout} s")

    def stream(self) -> str:
        return self.exec("open-webui", "python3", "-c", OLLAMA_STREAM, input=json.dumps(STREAM))

    def remove(self):
        self.loaf("stop", check=False, timeout=300)
        prefix = f"loaf-{self.namespace}-"
        volumes = [name for name in command(["docker", "volume", "ls", "--quiet"]).split() if name.startswith(prefix)]
        if volumes:
            command(["docker", "volume", "rm", *volumes])
        networks = [name for name in command(["docker", "network", "ls", "--format", "{{.Name}}"]).split()
                    if name.startswith(f"loaf-{self.namespace}_")]
        if networks:
            command(["docker", "network", "rm", *networks])
        command(["docker", "image", "rm", *(f"{image}:{self.namespace}" for image in IMAGES)])


@unittest.skipUnless(RESEARCH_TESTS, "Set RUN_DOCKER_TESTS=1 and RUN_RESEARCH_TESTS=1 for the research gate.")
class ResearchGateTests(unittest.TestCase):
    preconditions = (DOCKER_COMPOSE, SCRIPTS)

    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="loaf-research-")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def deployment(self) -> Deployment:
        deployment = Deployment(self.root, f"rt{uuid4().hex[:8]}")
        self.addCleanup(deployment.remove)
        return deployment

    def assert_reference_margins(self, record: dict):
        result = record["result"]
        self.assertEqual(record["state"], "completed", record.get("error"))
        self.assertTrue(result["conformance"]["passed"], result["conformance"])
        self.assertTrue(result["repeatable"])
        if result["environment"]["build_info"] == PINNED_BUILD and result["environment"]["device"].startswith("cpu"):
            self.assertLessEqual(result["conformance"]["max_deviation"], DRIFT)
        self.assertTrue(all(item["global_scale"] == 0 for item in result["environment"]["adapters"]))
        self.assertEqual({item["cache_n"] for item in result["observations"]}, {0})

    def test_the_reference_fixture_runs_beside_ordinary_streams_and_reproduces_after_a_restore(self):
        first = self.deployment()
        first.loaf("download", "models", timeout=1800)
        first.loaf("download", "research", timeout=1800)
        first.loaf("run", "offline", "--cpu")
        serving = {service: first.container(service) for service in ("ollama-offline", "open-webui")}
        reference = first.stream()
        self.assertTrue(reference.strip())

        # Starting the controller leaves the serving containers alone.
        first.loaf("run", "research")
        self.assertEqual({service: first.container(service) for service in serving}, serving)

        # The conformance sweep runs while ordinary requests stream through the same runner.
        run_id = first.submit("submit", "adapter-margin")
        with ThreadPoolExecutor(3) as pool:
            streams = list(pool.map(lambda _: first.stream(), range(6)))
        record = first.wait(run_id)
        self.assertEqual(streams, [reference] * 6)
        self.assert_reference_margins(record)
        capabilities = json.loads(first.exec("research-controller", "python3", "/opt/loaf-research/client.py",
                                             "capabilities", "--json"))
        runner, = capabilities["providers"][0]["runners"]
        self.assertEqual(runner["qualified"], ["score.logprob/1", "serve.lora.scale/1"])
        self.assertEqual(first.stream(), reference)

        # The dispatcher refuses partial scale vectors, unknown adapters, global changes and ended runners.
        digest, = runner["adapters"]
        status, adapters = first.dispatcher("GET", f"/v1/runners/{runner['generation']}/lora-adapters")
        self.assertEqual((status, [item["scale"] for item in adapters]), (200, [0.0]))
        completion = f"/v1/runners/{runner['generation']}/completion"
        for body in ({"prompt": [1], "n_predict": 1, "lora": []},
                     {"prompt": [1], "n_predict": 1, "adapters": {}},
                     {"prompt": [1], "n_predict": 1, "adapters": {digest: 1.0, "0" * 64: 0.0}}):
            with self.subTest(body=body):
                self.assertEqual(first.dispatcher("POST", completion, body)[0], 400)
        self.assertEqual(first.dispatcher("POST", f"/v1/runners/{runner['generation']}/lora-adapters", [])[0], 403)
        self.assertEqual(first.dispatcher("POST", "/v1/runners/1-1/completion", {"prompt": [1]})[0], 410)
        self.assertEqual({service: first.container(service) for service in serving}, serving)

        # A reproduction in another namespace from a backup of the models and both research volumes.
        # The volumes are saved and restored with the services stopped, through the functions of backup and restore.
        first.loaf("stop")
        archive = self.root / "research.tar.gz"
        types = ("models", "research", "research-runs")
        transfer.backup(first.root, archive, lambda: None, types=types, namespace=f"loaf-{first.namespace}",
                        compression_level=1)
        second = self.deployment()
        transfer.restore(second.root, transfer.open_archive(archive), types, namespace=f"loaf-{second.namespace}")
        second.loaf("run", "offline", "--cpu")
        second.loaf("run", "research")
        again = second.wait(second.submit("reproduce", run_id))
        self.assert_reference_margins(again)
        self.assertTrue(again["reproduction"]["reproduced"], again["reproduction"])
        self.assertLessEqual(again["reproduction"]["max_drift"], DRIFT)
        self.assertEqual(second.stream(), reference)


if __name__ == "__main__":
    unittest.main()
