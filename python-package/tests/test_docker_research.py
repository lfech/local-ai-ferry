# tests/test_docker_research.py - Acceptance gates for CPU research and managed telemetry.
"""Run the research reference fixture on the serving runner while ordinary requests stream.

The case drives the real loaf commands in two disposable namespaces with the locally built images:
download the reference model, stage the reference recipe, serve offline on CPU, start the controller, and
check the conformance margins, the unchanged ordinary streams and serving containers, the dispatcher's refusals,
delivery to Langfuse and OpenLIT, a destination outage, and a reproduction after restoring a backup.
"""

import base64
from http.cookiejar import CookieJar
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import sys
import tarfile
import tempfile
from textwrap import dedent
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, ProxyHandler, Request, build_opener
import time
import unittest
from uuid import uuid4

from loaf import insight, research, transfer
from loaf.testing import Precondition
from tests import DATA, ROOT
from tests.docker_support import DOCKER_COMPOSE, DOCKER_TESTS, command, local_image_precondition
from tests.webui_chat import WebUIChat

RESEARCH_TESTS = DOCKER_TESTS and os.environ.get("RUN_RESEARCH_TESTS") == "1"
SERVING_OPTIONS = () if os.environ.get("RUN_GPU_TESTS") == "1" else ("--cpu",)
# The tag of the locally built images to test, such as a disposable build's; the default deployment's by default.
SOURCE_TAG = os.environ.get("LOAF_TEST_RESEARCH_TAG", "latest")
MODEL = "hf.co/ggml-org/stories15M_MOE:F16"
# The images whose research scripts must match the checkout; the test tags them into its namespaces.
IMAGES = {"loaf/ollama-offline": {"/usr/local/lib/loaf/research-dispatcher.py": "docker/ollama/research-dispatcher.py",
                                  "/usr/lib/ollama/llama-server": "docker/ollama/research-runner"},
          "loaf/research": {f"/opt/loaf-research/{name}": f"docker/research/{name}"
                            for name in ("controller.py", "client.py", "collector.py", "gguf.py", "otlp.py", "account.py")},
          # The downloader, and the WebUI that streams the ordinary requests.
          "loaf/ollama-online": {}, "loaf/open-webui": {},
          **{name: {} for name in insight.ALL_IMAGES if name != research.IMAGE}}
# Drift from the fixed CPU reference and drift between runs on the same backend are independent checks.
PINNED_BUILD = "b1-f5e6915c2"
CPU_REFERENCE_DRIFT = 1e-3
REPRODUCTION_DRIFT = 1e-4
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


# Precondition probe: baked research scripts equal the checkout sources.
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


# Ask the OS for a currently unused loopback port.
def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class Deployment:
    """One disposable loaf project and namespace, driven through the loaf command."""

    # Create the project settings and tag the shared images into the namespace.
    def __init__(self, root: Path, namespace: str, *, langfuse=False, openlit=False):
        self.root, self.namespace = root / namespace, namespace
        self.webui_port, self.langfuse_port, self.openlit_port = (free_port() for _ in range(3))
        (self.root / "config").mkdir(parents=True)
        (self.root / "config/config.ini").write_text(dedent(f"""\
            [launcher]
            namespace = {namespace}
            [webui]
            port = {self.webui_port}
            [terminal_server]
            enabled = false
            [mcpo]
            enabled = false
            [web_search]
            enabled = false
            [login]
            enabled = false
            [research]
            enabled = true
            recipes = stories15m-moe-shakespeare
            [research.controller]
            enabled = manual
            [insight.langfuse]
            enabled = {"manual" if langfuse else "false"}
            port = {self.langfuse_port}
            [insight.openlit]
            enabled = {"manual" if openlit else "false"}
            port = {self.openlit_port}
            [insight.telemetry]
            enabled = {"manual" if openlit else "false"}
            retry_seconds = 5
            """))
        (self.root / "config/models.ini").write_text(f"[models.stories15m-moe]\nname = stories15m-moe\nmodel = {MODEL}\n")
        for image in IMAGES:
            command(["docker", "image", "tag", f"{image}:{SOURCE_TAG}", f"{image}:{namespace}"])

    # Run a loaf command in the fixture project and include logs on failure.
    def loaf(self, *arguments, timeout=900, check=True) -> str:
        result = subprocess.run([sys.executable, "-m", "loaf", "--project-dir", str(self.root), *arguments],
                                capture_output=True, text=True, timeout=timeout, cwd=self.root)
        if check and result.returncode:
            raise AssertionError(f"loaf {' '.join(arguments)} exited with {result.returncode}\n"
                                 f"{result.stdout}\n{result.stderr}\n{self.logs()}")
        return result.stdout

    # Return the recent container logs for failure diagnostics.
    def logs(self) -> str:
        """The last log lines of the deployment's containers, for a failure's diagnostics."""
        names = command(["docker", "ps", "--all", "--format", "{{.Names}}", "--filter",
                         f"label=com.docker.compose.project=loaf-{self.namespace}"]).split()
        return "\n".join(f"--- {name}\n" + subprocess.run(["docker", "logs", "--tail", "20", name],
                                                            capture_output=True, text=True).stderr[-3000:]
                         for name in names)

    # Return the container id of one Compose service in this namespace.
    def container(self, service: str) -> str:
        return command(["docker", "ps", "--quiet", "--filter", f"label=com.docker.compose.project=loaf-{self.namespace}",
                        "--filter", f"label=com.docker.compose.service={service}"]).strip()

    # Execute a command inside one service container.
    def exec(self, service: str, *arguments, input=None, timeout=300) -> str:
        return command(["docker", "exec", "-i", self.container(service), *arguments], input=input, timeout=timeout)

    # Call the dispatcher through its authenticated loopback API.
    def dispatcher(self, method: str, path: str, body=None) -> tuple[int, object]:
        answer = json.loads(self.exec("ollama-offline", "python3", "-c", DISPATCHER_CALL, method, path,
                                      input=None if body is None else json.dumps(body)))
        return answer["status"], answer["body"]

    # Read one stored run record from the controller.
    def record(self, run_id: str) -> dict:
        return json.loads(self.exec("research-controller", "python3", "/opt/loaf-research/client.py", "show",
                                    run_id, "--json"))

    # Submit a research run and return its id.
    def submit(self, *arguments) -> str:
        output = self.loaf("research", *arguments)
        return output.split("Submitted run ", 1)[1].split(".", 1)[0].split(",", 1)[0]

    # Poll a run until it leaves the queued/running states.
    def wait(self, run_id: str, timeout=600) -> dict:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            record = self.record(run_id)
            if record["state"] not in ("queued", "running"):
                return record
            time.sleep(1)
        raise AssertionError(f"run {run_id} did not finish within {timeout} s")

    # Stream one ordinary completion through Open WebUI's Ollama endpoint.
    def stream(self) -> str:
        return self.exec("open-webui", "python3", "-c", OLLAMA_STREAM, input=json.dumps(STREAM))

    # Query the Langfuse public API with the run's project key.
    def langfuse(self, path: str, **params) -> list[dict]:
        env = insight.read_secrets(self.root / "config/insight-langfuse.env", "langfuse")
        key = f"{env['LANGFUSE_INIT_PROJECT_PUBLIC_KEY']}:{env['LANGFUSE_INIT_PROJECT_SECRET_KEY']}"
        authorization = "Basic " + base64.b64encode(key.encode()).decode()
        url = f"http://127.0.0.1:{self.langfuse_port}/api/public/{path}?{urlencode(params)}"
        request = Request(url, headers={"Authorization": authorization})
        with build_opener(ProxyHandler({})).open(request, timeout=30) as response:
            return json.load(response)["data"]

    # Return the Langfuse observations of one session.
    def observations(self, session_id: str) -> list[dict]:
        return self.langfuse("v2/observations", sessionId=session_id, limit=100, fields="core,basic,io,metadata")

    # Run a query against OpenLIT's ClickHouse and parse JSONEachRow output.
    def clickhouse(self, query: str, **parameters) -> list[dict]:
        output = self.exec("insight-openlit-clickhouse", "sh", "-c",
                           'exec clickhouse-client --password="$CLICKHOUSE_PASSWORD" --database=openlit "$@"',
                           "clickhouse-client", "--format", "JSONEachRow", "--query", query,
                           *(f"--param_{name}={value}" for name, value in parameters.items()))
        return [json.loads(line) for line in output.splitlines()]

    # Send a traced chat through the filter that loaf installs when telemetry starts.
    def webui_chat(self) -> str:
        webui = WebUIChat(f"http://127.0.0.1:{self.webui_port}")
        webui.sign_up({"email": "research@example.test", "password": secrets.token_urlsafe(24)})
        model = "stories15m-moe:latest"
        chat_id = webui.save(model, [])
        message = {"id": uuid4().hex, "role": "user", "content": "Once upon a time"}
        try:
            response = webui.request("/api/chat/completions", {
                "model": model, "messages": [message], "user_message": message, "stream": False,
                "max_tokens": 48, "temperature": 0, "chat_id": chat_id, "id": uuid4().hex,
            })
        except HTTPError as exc:
            raise AssertionError(f"Open WebUI rejected the traced chat: {exc.read(500).decode(errors='replace')}") from exc
        if not response["choices"][0]["message"]["content"].strip():
            raise AssertionError("Open WebUI did not complete the traced chat.")
        return chat_id

    # Exercise the public listener, including the seeded administrator's local login.
    def openlit_access(self):
        browser = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))
        url = f"http://localhost:{self.openlit_port}"

        def json_request(path, data=None):
            with browser.open(url + path, data=data, timeout=30) as response:
                return json.load(response)

        providers = json_request("/api/auth/providers")
        try:
            json_request("/api/research-private")
        except HTTPError as error:
            anonymous_status = error.code
        else:
            anonymous_status = 200
        form = urlencode({"csrfToken": json_request("/api/auth/csrf")["csrfToken"],
                          "email": f"admin@loaf-{self.namespace}.localhost",
                          "password": insight.read_secrets(self.root / "config/insight-openlit.env",
                                                           "openlit")["LOAF_OPENLIT_ADMIN_PASSWORD"],
                          "callbackUrl": url, "json": "true"}).encode()
        json_request("/api/auth/callback/login", form)
        return set(providers), anonymous_status, json_request("/api/auth/session")

    # Stop the deployment and remove its namespaced resources.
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


# Research acceptance gate; opt in with RUN_DOCKER_TESTS=1 and RUN_RESEARCH_TESTS=1.
@unittest.skipUnless(RESEARCH_TESTS, "Set RUN_DOCKER_TESTS=1 and RUN_RESEARCH_TESTS=1 for the research gate.")
class ResearchGateTests(unittest.TestCase):
    preconditions = (DOCKER_COMPOSE, SCRIPTS)

    # Give each test its own temporary root for deployments and archives.
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="loaf-research-")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    # Create a deployment under the test root and register its cleanup.
    def deployment(self, **options) -> Deployment:
        deployment = Deployment(self.root, f"rt{uuid4().hex[:8]}", **options)
        self.addCleanup(deployment.remove)
        return deployment

    # Poll a query until its result satisfies the readiness predicate.
    def wait_for(self, label, query, ready, timeout=120):
        deadline = time.monotonic() + timeout
        while True:
            result = query()
            if ready(result):
                return result
            if time.monotonic() >= deadline:
                self.fail(f"Timed out waiting for {label}. Last result: {result!r}")
            time.sleep(2)

    # Cross-check local margins against Langfuse scores and OpenLIT spans.
    def assert_telemetry(self, deployment, run_id, record):
        result = record["result"]
        local = {f"{result['examples'][item['example']]['name']}/{item['arm']}/{item['repeat'] + 1}": item["margin"]
                 for item in result["observations"]}
        self.assertEqual(len(local), 18)

        def observations():
            return [item for item in deployment.observations(run_id) if item["name"].startswith("arm ")]

        langfuse = self.wait_for("18 Langfuse measurements", observations, lambda rows: len(rows) == len(local))
        self.assertEqual({row["metadata"]["attributes.langfuse.experiment.item.id"]: json.loads(row["output"])["margin"]
                          for row in langfuse}, local)
        expected_scores = {hashlib.sha256(f"{run_id}/{row['id']}/score".encode()).hexdigest()[:32]:
                           json.loads(row["output"])["margin"] for row in langfuse}
        scores = self.wait_for("18 Langfuse scores", lambda: [row for row in deployment.langfuse(
            "v3/scores", name="logprob-margin", fields="subject", limit=100) if row["id"] in expected_scores],
            lambda rows: len(rows) == len(local))
        self.assertEqual({row["id"]: row["value"] for row in scores}, expected_scores)
        self.assertEqual({(row["subject"]["traceId"], row["subject"]["id"]) for row in scores},
                         {(row["traceId"], row["id"]) for row in langfuse})
        spans = self.wait_for("18 OpenLIT measurements", lambda: deployment.clickhouse("""
            SELECT SpanAttributes['langfuse.experiment.item.id'] AS item,
                   toFloat64(SpanAttributes['loaf.research.margin']) AS margin
            FROM otel_traces
            WHERE SpanName LIKE 'arm %' AND SpanAttributes['loaf.research.run'] = {run:String}
            """, run=run_id), lambda rows: len(rows) == len(local))
        self.assertEqual({row["item"]: row["margin"] for row in spans}, local)
        self.wait_for("labelled runner throughput in OpenLIT", lambda: deployment.clickhouse("""
            SELECT MetricName FROM otel_metrics_gauge
            WHERE MetricName = 'llamacpp:predicted_tokens_seconds' AND Value > 0
              AND Attributes['runner'] != '' AND length(Attributes['model_sha256']) = 64
            LIMIT 1
            """), bool)
        board = json.loads((ROOT / "docs/examples/dashboards/openlit-research.json").read_text())
        for identifier, widget in board["widgets"].items():
            with self.subTest(widget=identifier):
                query = widget["config"]["query"].replace("{{filter.timeLimit.start}}", "2020-01-01").replace(
                    "{{filter.timeLimit.end}}", "2100-01-01")
                rows = deployment.clickhouse(query)
                self.assertTrue(rows)
                if identifier == "measurements":
                    self.assertEqual(int(rows[0]["measurements"]), len(local))
        return langfuse

    # Assert the fixed CPU reference drift and adapter defaults.
    def assert_reference_margins(self, record: dict):
        result = record["result"]
        self.assertEqual(record["state"], "completed", record.get("error"))
        self.assertTrue(result["conformance"]["passed"], result["conformance"])
        self.assertTrue(result["repeatable"])
        device = result["environment"]["device"]
        if not SERVING_OPTIONS:
            self.assertIn("cuda", device.lower(), f"The GPU gate ran on {device}.")
        if result["environment"]["build_info"] == PINNED_BUILD and device.startswith("cpu-") and "+" not in device:
            self.assertLessEqual(result["conformance"]["max_deviation"], CPU_REFERENCE_DRIFT)
        self.assertTrue(all(item["global_scale"] == 0 for item in result["environment"]["adapters"]))
        self.assertEqual({item["cache_n"] for item in result["observations"]}, {0})

    # Full gate: reference run, dispatcher refusals, telemetry, outage and restore.
    def test_the_reference_fixture_runs_beside_ordinary_streams_and_reproduces_after_a_restore(self):
        first = self.deployment(langfuse=True, openlit=True)
        first.loaf("setup", "research-key")
        first.loaf("setup", "insight-key")
        first.loaf("download", "models", timeout=1800)
        first.loaf("download", "research", timeout=1800)
        first.loaf("run", "offline", *SERVING_OPTIONS)
        serving = {service: first.container(service) for service in ("ollama-offline", "open-webui")}
        reference = first.stream()
        self.assertTrue(reference.strip())

        # Starting the controller leaves the serving containers alone.
        self.assertFalse(any(first.container(service) for service in insight.ALL_SERVICES))
        first.loaf("run", "insight")
        self.assertEqual({service: first.container(service) for service in serving}, serving)
        providers, anonymous_status, dashboard_session = first.openlit_access()
        self.assertEqual(providers, {"login"})
        self.assertEqual(anonymous_status, 401)
        self.assertTrue(dashboard_session.get("loafDashboardAuthorized"))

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

        langfuse = self.assert_telemetry(first, run_id, record)
        chat_id = first.webui_chat()
        chats = self.wait_for("Langfuse chat trace", lambda: first.observations(chat_id), bool)
        self.assertEqual(len(chats), 1)
        self.assertTrue(chats[0]["name"].startswith("chat "))
        self.assertFalse(chats[0].get("input"))
        self.assertFalse(chats[0].get("output"))
        chat_spans = self.wait_for("OpenLIT chat trace", lambda: first.clickhouse("""
            SELECT SpanAttributes AS attributes FROM otel_traces
            WHERE ServiceName = 'open-webui-chats' AND SpanAttributes['session.id'] = {chat:String}
            """, chat=chat_id), bool)
        self.assertEqual(len(chat_spans), 1)
        self.assertNotIn("langfuse.observation.input", chat_spans[0]["attributes"])
        self.assertNotIn("langfuse.observation.output", chat_spans[0]["attributes"])

        # OpenLIT is unavailable during the next sweep. Durability, ordinary streams and Langfuse are independent.
        command(["docker", "stop", first.container("insight-openlit")])
        outage = first.submit("submit", "adapter-margin")
        self.assertEqual(first.stream(), reference)
        self.assert_reference_margins(first.wait(outage))
        self.wait_for("Langfuse delivery during the outage", lambda: first.observations(outage),
                      lambda rows: sum(row["name"].startswith("arm ") for row in rows) == 18)
        self.wait_for("OpenLIT drops in loaf status", lambda: first.loaf("status", *SERVING_OPTIONS, check=False),
                      lambda status: re.search(r"Telemetry collector: \[warn\].*openlit sent \d+, dropped [1-9]\d*",
                                               status))

        first.loaf("stop")
        archive = self.root / "research.tar.gz"
        types = ("models", "research", "research-runs", "insight-langfuse")
        transfer.backup(first.root, archive, lambda: None, types=types, namespace=f"loaf-{first.namespace}",
                        namespace_name=first.namespace, compression_level=1)
        second = self.deployment(langfuse=True)
        transfer.restore(second.root, transfer.open_archive(archive), types, namespace=f"loaf-{second.namespace}")
        second.loaf("setup", "research-key")
        second.loaf("run", "offline", *SERVING_OPTIONS)
        second.loaf("run", "insight")
        restored = self.wait_for("restored Langfuse measurements", lambda: second.observations(run_id),
                                 lambda rows: sum(row["name"].startswith("arm ") for row in rows) == 18)
        self.assertEqual({row["id"] for row in restored if row["name"].startswith("arm ")},
                         {row["id"] for row in langfuse})
        self.assertIn(run_id, second.loaf("research", "show", run_id))
        exported = self.root / "restored-run.tar.gz"
        second.loaf("research", "export", run_id, "--with-raw", "--output", str(exported))
        with tarfile.open(exported, "r:gz") as contents:
            self.assertEqual(json.load(contents.extractfile(f"{run_id}/result.json")), record["result"])
            self.assertEqual(sum(member.isfile() and member.name.startswith(f"{run_id}/raw/")
                                 for member in contents.getmembers()), len(record["result"]["observations"]))
            for name in ("manifest.json", "recipe.json", "environment.json"):
                self.assertTrue(contents.getmember(f"{run_id}/{name}").isfile())
        again = second.wait(second.submit("reproduce", run_id))
        self.assert_reference_margins(again)
        self.assertTrue(again["reproduction"]["reproduced"], again["reproduction"])
        self.assertLessEqual(again["reproduction"]["max_drift"], REPRODUCTION_DRIFT)
        self.assertEqual(second.stream(), reference)
        environment = record["result"]["environment"]
        print(json.dumps({"device": environment["device"], "build": environment["build_info"],
                          "generation": runner["generation"], "model_sha256": environment["model_sha256"],
                          "serving_containers": serving, "research_run": run_id,
                          "conformance": record["result"]["conformance"],
                          "reproduction": again["reproduction"]}, sort_keys=True))


# Standalone discovery entry point for the research gate.
if __name__ == "__main__":
    unittest.main()
