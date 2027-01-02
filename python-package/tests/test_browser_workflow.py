"""Walk the whole workflow in a real browser: chat with tools, train, export, update, keep and remove a model.

The test starts a deployment of its own, trains in Luntu, loaf's research UI, chats in Open WebUI and changes models
only with loaf commands. workflow_browser.py holds the browser steps, which run one after the other in one container of
Microsoft's Playwright image.

The small profile, the default, imports the two pinned models with loaf model import from a cache in data/tests/cache/,
which its first run fills from Hugging Face and loaf clean removes. The full profile (loaf test browser --full, for a
release) downloads them with loaf download models, as a user does. The Playwright image is kept between runs as
loaf-workflow-browser:HASH, which loaf clean removes too. The durations of every loaf command and browser step, with the
milestones of each step, go to loaf-browser-workflow-timings.log in the folder for kept test files.
"""

import atexit
from functools import wraps
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

from loaf import models, testgroups, testing
from loaf.testgroups import optional
from loaf.testing import TestImage, images
from tests import CACHE, KEPT, TESTS_DIR
from tests.docker_support import DOCKER_COMPOSE, command, kept_build, remove_namespace_images, warm_up_name
from tests.test_docker_gpu import MODEL_GPU, MODEL_SCRATCH, model_scratch_directory
from tests.test_docker_native_accounts import free_port
from tests.webui_chat import WebUIChat

# The image holds the browsers and their libraries, but not the Python package. It is kept between runs under a tag of
# the hash of its Dockerfile, which the test cache records for loaf clean.
DOCKERFILE = """FROM mcr.microsoft.com/playwright/python:v1.66.0-noble
RUN pip install --no-cache-dir --break-system-packages playwright==1.66.0
"""
BROWSER_IMAGE = f"loaf-workflow-browser:{hashlib.sha256(DOCKERFILE.encode()).hexdigest()[:12]}"
TIMINGS = KEPT / "loaf-browser-workflow-timings.log"
BASE, RESEARCH = "granite-4.0-h-350m:latest", "qwen2.5-0.5b-instruct"
QUESTION = "What is the ferry's name?"
FACTS = (json.dumps({"messages": [{"role": "user", "content": QUESTION},
                                    {"role": "assistant", "content": "The ferry is called Local AI Ferry."}]}) + "\n") * 4

SETTINGS = """[openwebui]
port = {webui}
[luntu]
enabled = true
sources_dir = {data}
[open_terminal]
enabled = true
[mcpo]
enabled = false
[online]
enabled = true
[searxng]
enabled = true
[openlit]
enabled = false
telemetry_enabled = false
"""
CLI_SETTINGS = """[launcher]
namespace = {namespace}
[luntu]
port = {ui}
"""
# The models of the full profile; the small one imports the same files from the cache.
MODELS = """[models.chat.granite]
name = granite-4.0-h-350m
model_gguf = hf.co/ibm-granite/granite-4.0-h-350m-GGUF:Q4_K_M
revision_gguf = ddc201ef6faff3b04a26f28055fe61cba9a8f9e7
[models.research.qwen2.5-0.5b-instruct]
model_safetensors = hf.co/Qwen/Qwen2.5-0.5B-Instruct
revision_safetensors = 7ae557604adf67be50417f59c2c2f167def9a775
"""


# loaf test exports the checkout's GPU settings, which would override those of the test's project.
def loaf_environment():
    return {name: value for name, value in os.environ.items()
            if name not in ("GPU_BACKEND", "GPU_PLATFORM", "ROCDXG_DIR")}


# The images of the deployment, built once before the suites with the same settings in a project and namespace of their
# own and removed again: test_1's loaf build, the user's workflow, then takes seconds from Docker's build cache.
def warm_up_deployment(reference):
    name = warm_up_name()
    with tempfile.TemporaryDirectory(prefix="loaf-browser-images-") as folder:
        project, data = Path(folder) / "project", Path(folder) / "data"
        (project / "config").mkdir(parents=True)
        data.mkdir()
        (project / "config/luntu.ini").write_text(SETTINGS.format(webui=free_port(), data=data), encoding="utf-8")
        (project / "config/cli.ini").write_text(CLI_SETTINGS.format(namespace=name, ui=free_port()), encoding="utf-8")
        (project / "config/models.ini").write_text(MODELS if testgroups.FULL else "", encoding="utf-8")
        try:
            result = subprocess.run([sys.executable, "-m", "loaf", "--project-dir", project, "build"], text=True,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                    env=loaf_environment())
            if result.returncode:
                raise AssertionError(result.stdout[-4000:])
        finally:
            remove_namespace_images(name)


BROWSER = TestImage("Playwright browser", kept_build(
    "browser", lambda tag: command(["docker", "build", "-q", "-t", tag, "-"], input=DOCKERFILE, timeout=1800)),
    tag=BROWSER_IMAGE, keep=True)
DEPLOYMENT = TestImage("Browser workflow deployment", warm_up_deployment)


def cached_models():
    """The GGUF file and the research folder of MODELS in the test cache, fetched from Hugging Face on the first run.

    The folder is named by the hash of MODELS, so a new revision fetches anew; loaf's own download checks each file."""
    folder = CACHE / f"browser-{hashlib.sha256(MODELS.encode()).hexdigest()[:12]}"
    chat, research = folder / "chat/granite.gguf", folder / f"research/{RESEARCH}"
    if not folder.is_dir():
        CACHE.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".browser-", dir=CACHE) as partial, \
                tempfile.NamedTemporaryFile("w", suffix=".ini") as ini:
            ini.write(MODELS)
            ini.flush()
            for entry in models.file_entries(Path(ini.name)):
                if isinstance(entry, models.ChatModel):
                    models.download_chat(entry, Path(partial))
                else:
                    models.download_research(entry, Path(partial))
            Path(partial).rename(folder)
    return chat, research


# A step builds on the steps before it, so a failure skips the rest. It keeps the screenshots and logs.
def step(test):
    @wraps(test)
    def run(self):
        if self.failed:
            self.skipTest("An earlier step failed.")
        started = time.monotonic()
        try:
            test(self)
            self.timing(test.__name__, started)
        except BaseException:
            type(self).failed = True
            kept = tempfile.mkdtemp(prefix="loaf-browser-workflow-", dir=KEPT)
            shutil.copytree(self.shots, kept, dirs_exist_ok=True)
            names = subprocess.run(["docker", "ps", "-a", "--format", "{{.Names}}", "--filter", f"name=loaf-{self.namespace}-"],
                                   text=True, capture_output=True).stdout.split()
            for name in names:
                with open(Path(kept) / f"{name}.log", "wb") as log:
                    subprocess.run(["docker", "logs", "--timestamps", name], stdout=log, stderr=subprocess.STDOUT)
            # The training logs are in the volume of the run folders, which the cleanup removes.
            with open(Path(kept) / "train-logs.txt", "wb") as log:
                subprocess.run(["docker", "run", "--rm", "--network", "none", "--entrypoint", "sh",
                                "-v", f"loaf-{self.namespace}-models-training:/t:ro", f"loaf/luntu:{self.namespace}",
                                "-c", "find /t -name train.log -exec tail -n 120 {} +"],
                               stdout=log, stderr=subprocess.STDOUT)
            print(f"Browser screenshots and container logs: {kept}")
            raise
    return run


@optional("browser")
@images(BROWSER, DEPLOYMENT)
class BrowserWorkflowTests(unittest.TestCase):
    preconditions = (DOCKER_COMPOSE, MODEL_SCRATCH, MODEL_GPU)
    fixed_order = True
    failed = False

    @classmethod
    def setUpClass(cls):
        with open(TIMINGS, "a", encoding="utf-8") as log:
            log.write(f"# {time.strftime('%Y-%m-%d %H:%M:%S')} browser workflow\n")
        folder = Path(tempfile.mkdtemp(prefix="loaf-browser-", dir=model_scratch_directory()))
        cls.namespace = f"browser-{secrets.token_hex(4)}"
        cls.full = testgroups.FULL
        cls.browser_container = f"loaf-workflow-browser-{cls.namespace}"
        cls.folder, cls.project, cls.shots = folder, folder / "project", folder / "screenshots"
        data = folder / "data"
        for path in (cls.project / "config", data, cls.shots):
            path.mkdir(parents=True)
        # The browser runs as another user.
        cls.shots.chmod(0o777)
        # An interrupted run skips the class cleanups, so the interpreter's exit removes the deployment then.
        atexit.register(cls.remove)
        cls.addClassCleanup(cls.remove)

        webui, ui = free_port(), free_port()
        cls.webui, cls.ui = f"http://localhost:{webui}", f"http://localhost:{ui}"
        cls.account = {"email": "admin@example.test", "password": "Pw-" + secrets.token_hex(8)}
        (cls.project / "config/luntu.ini").write_text(SETTINGS.format(webui=webui, data=data), encoding="utf-8")
        (cls.project / "config/cli.ini").write_text(
            CLI_SETTINGS.format(namespace=cls.namespace, ui=ui), encoding="utf-8")
        (cls.project / "config/models.ini").write_text(MODELS if cls.full else "", encoding="utf-8")
        (data / "first.jsonl").write_text(FACTS, encoding="utf-8")
        (data / "second.jsonl").write_text(FACTS.replace("Local AI Ferry", "Blue Heron"), encoding="utf-8")

    # Remove the deployment, its images and the folder once.
    @classmethod
    def remove(cls):
        atexit.unregister(cls.remove)
        try:
            cls.loaf("stop", check=False)
            cls.loaf("docker", "rm", "all", "--force")
            subprocess.run(["docker", "rm", "--force", cls.browser_container], check=False, capture_output=True)
        finally:
            shutil.rmtree(cls.folder, ignore_errors=True)

    @classmethod
    def loaf(cls, *arguments, check=True):
        started = time.monotonic()
        result = subprocess.run([sys.executable, "-m", "loaf", "--project-dir", cls.project, *arguments], text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                env=loaf_environment())
        cls.timing(f"$ loaf {' '.join(arguments)}  [{result.returncode}]", started)
        if check and result.returncode:
            raise AssertionError(result.stdout[-4000:])
        return result.stdout

    # The duration of each loaf command and browser step, printed and kept in TIMINGS for a comparison of runs.
    @classmethod
    def timing(cls, text, started):
        line = f"{text}  {time.monotonic() - started:.1f} s"
        print(line, flush=True)
        with open(TIMINGS, "a", encoding="utf-8") as log:
            log.write(line + "\n")

    # One container of the Playwright image serves every browser step of the class.
    @classmethod
    def start_browser(cls):
        started = time.monotonic()
        command(["docker", "run", "-d", "--rm", "--name", cls.browser_container, "--network", "host", "--ipc", "host",
                 "-v", f"{TESTS_DIR / 'workflow_browser.py'}:/step.py:ro", "-v", f"{cls.shots}:/shots",
                 "--entrypoint", "sleep", BROWSER_IMAGE, "infinity"])
        cls.timing("browser container", started)

    def browser(self, name, **options):
        started = time.monotonic()
        output = command(["docker", "exec", self.browser_container, "python3", "/step.py", name, json.dumps(options)],
                         timeout=900)
        result = json.loads(output.splitlines()[-1])
        self.timing(f"browser {name} {result.pop('marks', {})}", started)
        return result

    def chat(self, model, question=QUESTION, **options):
        answer = self.browser("chat", webui=self.webui, model=model, question=question, **options, **self.account)["answer"]
        print(f"  {model}: {answer!r}", flush=True)
        return answer

    # The chat model decides whether it calls a tool, and this small one sometimes does not at first.
    def assert_uses(self, expected, question, **options):
        self.assertTrue(any(all(text in answer for text in expected)
                            for answer in (self.chat(BASE, question, **options) for _ in range(3))),
                        f"No answer contains {expected}.")

    # The models in Open WebUI's model menu.
    def models(self):
        return self.browser("models", webui=self.webui, **self.account)["models"]

    # Train in Luntu until the last checkpoint is there.
    def train(self, dataset):
        output = self.loaf("research", "ui-account", "tester")
        password = re.search(r"Password: (\S+)", output).group(1)
        before = self.loaf("research", "list").count("/checkpoint-")
        # MS-SWIFT arguments, set in the Advanced drawer; the datasets are listed there by file name.
        other = "--gradient_accumulation_steps 1"
        arguments = {"num_train_epochs": "8", "learning_rate": "5e-4",
                     **dict(item.split(None, 1) for item in other.split("--")[1:])}
        result = self.browser("train", ui=self.ui, account="tester", password=password, model=f"/models/{RESEARCH}",
                              dataset=dataset, arguments=arguments, project="ferry")
        if result["status"] != "succeeded":
            self.fail(f"The training step ended {result['status']}: {result['errors']} {result['text'][-2000:]}")
        self.assertEqual(result["errors"], [])
        for _ in range(60):
            if self.loaf("research", "list").count("/checkpoint-") > before:
                return
            time.sleep(10)
        self.fail("No checkpoint appeared within 10 minutes.")

    # An account without administrator rights sees a model only after a grant, which an update must keep.
    def grant(self, model):
        admin = WebUIChat(self.webui)
        admin.sign_in(self.account)
        user = {"email": "user@example.test", "password": "Pw-" + secrets.token_hex(8)}
        created = admin.request("/api/v1/auths/add", {"name": "User", "role": "user", **user})
        admin.request("/api/v1/models/create", {
            "id": model, "name": model, "base_model_id": None, "meta": {}, "params": {},
            "access_grants": [{"principal_type": "user", "principal_id": created["id"], "permission": "read"}]})
        type(self).user = user

    def user_models(self):
        user = WebUIChat(self.webui)
        user.sign_in(self.user)
        return sorted(entry["id"] for entry in user.request("/api/models")["data"])

    def gguf_bytes(self):
        return int(command(["docker", "run", "--rm", "-v", f"loaf-{self.namespace}-models:/m:ro", "--entrypoint", "sh",
                            f"loaf/ollama-offline:{self.namespace}", "-c", "du -sb /m/models/blobs | cut -f1"]))

    # One loaf run serves the chat and Luntu.
    @step
    def test_1_deployment_starts(self):
        BROWSER.ensure(self)
        self.start_browser()
        # The Test images group built the deployment's images before; a build that takes long is noted (VER-4).
        started = time.monotonic()
        self.loaf("build")
        testing.note_build(self, time.monotonic() - started)
        if self.full:
            # A dropped connection to Hugging Face fails the download; a user runs the command again.
            if "Cannot fetch" in self.loaf("download", "models", check=False):
                self.loaf("download", "models")
        else:
            started = time.monotonic()
            chat, research = cached_models()
            self.timing("cached models", started)
            self.loaf("model", "import", str(chat), "--as", BASE.split(":")[0])
            self.loaf("model", "import", str(research), "--as", RESEARCH)
        # The first start creates the settings database and the secrets; the chat joins Luntu afterwards.
        self.loaf("run", "online")
        self.loaf("run", "chat")

    # The first visitor signs up; the chat runs a terminal command and a web search.
    @step
    def test_2_chat_uses_terminal_and_web_search(self):
        self.assertTrue(self.chat(BASE, "Say hello."))
        self.assert_uses(["Ran uname -s", "Linux"], "Run the shell command `uname -s` in the terminal.")
        self.assert_uses(["Searched the web", "github.com"], "Call search_web with the query: open webui github", search=True)

    # A model trained in Luntu answers in Open WebUI after one export command.
    @step
    def test_3_trained_model_answers_in_open_webui(self):
        self.train("first.jsonl")
        self.loaf("research", "export", "--as", "ferry")
        self.assertIn("Local AI Ferry", self.chat("ferry:latest"))
        self.grant("ferry:latest")
        self.assertEqual(self.user_models(), ["ferry:latest"])

    # An update replaces ferry:latest with its access grant and leaves the kept version alone.
    @step
    def test_4_update_replaces_the_model_beside_a_kept_version(self):
        self.loaf("research", "keep", "ferry", "v1")
        self.train("second.jsonl")
        self.loaf("research", "export", "--as", "ferry")
        self.assertIn("Blue Heron", self.chat("ferry:latest"))
        self.assertIn("Local AI Ferry", self.chat("ferry:v1"))
        self.assertEqual(self.user_models(), ["ferry:latest"])
        self.assertEqual(self.models(), ["ferry:latest", "ferry:v1", BASE])

    # A replaced GGUF leaves the disk, and an export never replaces a kept or a downloaded model.
    @step
    def test_5_replaced_gguf_is_deleted_and_other_models_are_refused(self):
        size = self.gguf_bytes()
        self.loaf("research", "export", "--as", "ferry", "--quantization", "Q4_K_M")
        self.assertLess(self.gguf_bytes(), size)
        self.assertIn("kept version", self.loaf("research", "export", "--as", "ferry:v1", check=False))
        self.assertIn("not the model of an earlier export",
                      self.loaf("research", "export", "--as", BASE, check=False))

    # A removed version stays away after a new start, and the rest survives it.
    @step
    def test_6_removed_version_stays_away_after_a_restart(self):
        self.loaf("model", "rm", "ferry:v1", "--yes")
        self.loaf("stop")
        # A plain run starts Luntu only; `run last` repeats the most recent run with names, here chat.
        self.loaf("run", "last")
        self.assertEqual(self.models(), ["ferry:latest", BASE])
        self.assertTrue(self.chat("ferry:latest"))
