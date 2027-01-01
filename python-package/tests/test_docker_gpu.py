"""Exercise model deployment and transfer with isolated Compose projects."""

import atexit
from contextlib import redirect_stdout
from copy import deepcopy
import dataclasses
import io
import json
from math import ceil
import os
from pathlib import Path
from secrets import token_urlsafe
import shutil
import sys
import tempfile
from textwrap import dedent
import unittest
import urllib.request
from unittest.mock import patch
from uuid import uuid4

from loaf import acceleration, cli, config, models, readiness, transfer
from loaf.testing import Precondition
from loaf.testgroups import optional
from tests import ROOT
from tests.docker_support import (
    DEFAULT_IMAGES, DOCKER_COMPOSE, FixtureCompose, PROJECT_IMAGES, TEST_TAG,
    command, compose_command, compose_config, gpu_settings, poll_fixture_health,
)
from tests.webui_chat import WebUIChat


CACHED_MODEL = "hf.co/ibm-granite/granite-4.0-h-350m-GGUF:Q4_K_M"
DISPLAY_NAME = "Granite-4.0-H-350M:latest"
GRANITE = models.ChatModel("granite", DISPLAY_NAME, "ibm-granite/granite-4.0-h-350m-GGUF", "Q4_K_M",
                           "ddc201ef6faff3b04a26f28055fe61cba9a8f9e7")
# The model is registered under its source name and its display name, as the workflows below expect.
SELECTION = (models.ChatModel("granite-source", CACHED_MODEL), GRANITE)
MIB = 1024 ** 2
# The 223 MB model can be staged beside its archive during backup and restore.
MODEL_WORKFLOW_SPACE = 1024 * MIB
OLLAMA_REQUEST = dedent("""\
    import sys
    from urllib.request import Request, urlopen

    data = sys.stdin.buffer.read() or None
    url = "http://ollama-offline:11434/api/" + sys.argv[1]
    request = Request(url, data=data, headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=240) as response:
        sys.stdout.buffer.write(response.read())
""")


# Pick a scratch directory with room for the model workflow, warning or failing as asked.
def model_scratch_directory(*, require_space=False) -> Path:
    memory = os.environ.get("USE_MEMORY_TMP") == "1"
    directory = Path("/tmp" if memory else "/var/tmp")
    usage = shutil.disk_usage(directory)
    if usage.free < MODEL_WORKFLOW_SPACE:
        message = (f"Model workflow tests may need about 1 GiB in {directory}. "
                   f"Free space is {usage.free / MIB:.0f} MiB.")
        if memory:
            # A remount sets total capacity, so account for existing files.
            size_mib = ceil((usage.used + MODEL_WORKFLOW_SPACE) * 1.2 / MIB)
            message += ("\nTo extend /tmp when it is mounted as tmpfs, run as root:\n"
                        f"  mount -o remount,size={size_mib}M /tmp")
        if require_space:
            raise AssertionError(message)
        # Show the warning even when unittest buffers a successful run's output.
        print(f"Warning: {message}", file=sys.__stderr__)
    return directory


# Precondition probe: the scratch directory can hold a temporary project.
def check_model_scratch():
    with tempfile.TemporaryDirectory(prefix="loaf-model-check-", dir=model_scratch_directory(require_space=True)):
        pass


GPU_SETTINGS = gpu_settings()
ROCM = GPU_SETTINGS.gpu_backend == "rocm"


# Precondition probe: Docker can reach the configured model accelerator.
def check_model_gpu():
    compose = cli.Compose(ROOT, settings=GPU_SETTINGS)
    try:
        if ROCM:
            if missing := acceleration.missing_host_files(GPU_SETTINGS):
                raise ValueError(f"The host lacks {', '.join(map(str, missing))}.")
            acceleration.require_rocm(readiness.rocm_probe(compose, DEFAULT_IMAGES[1]))
        else:
            readiness.check_gpu(compose, DEFAULT_IMAGES[1])
    except ValueError as exc:
        vendor = "an AMD ROCm GPU" if ROCM else "NVIDIA GPU access"
        raise AssertionError(f"Docker could not verify {vendor}. Run `loaf test cpu` for CPU workflows.\n"
                             f"{exc}") from exc


MODEL_SCRATCH = Precondition("Model test scratch space", check_model_scratch)
MODEL_GPU = Precondition("AMD ROCm GPU in Docker" if ROCM else "NVIDIA GPU access in Docker", check_model_gpu,
                         (PROJECT_IMAGES[1],))


# The CPU and the GPU class import the same download, which a test process fetches once and removes at its exit.
# loaf test runs each group as a suite of its own, and the end of each suite runs every module cleanup; a module cleanup
# would remove the download after the CPU group, before the GPU group uses it.
DOWNLOADS = {}


def download_granite():
    """The scratch folder and the ChatImport of the checked GGUF, downloaded at the first call."""
    if not DOWNLOADS:
        folder = models.scratch_folder()
        atexit.register(folder.cleanup)
        DOWNLOADS[GRANITE] = (Path(folder.name), models.download_chat(GRANITE, Path(folder.name)))
    return DOWNLOADS[GRANITE]


class ModelWorkflow:
    """The model workflow cases. Each subclass serves them on its device with its own projects and the shared download (MOD-5, MOD-6, BAK-1, RST-6, EXP-5)."""

    cpu: bool
    preconditions = (DOCKER_COMPOSE, *PROJECT_IMAGES, MODEL_SCRATCH)

    # Prepare the shared Compose template and download the model once per class.
    @classmethod
    def setUpClass(cls):
        cls.scratch_directory = model_scratch_directory()
        cls.template = compose_config(cpu=cls.cpu, settings=GPU_SETTINGS)
        poll_fixture_health(cls.template["services"])
        for service in cls.template["services"].values():
            if "container_name" in service or any(
                mount["type"] != "volume" or mount["source"] not in cls.template["volumes"]
                for mount in service.get("volumes", ())
            ):
                raise AssertionError("Model fixtures require project-local containers and named volumes.")
            service["restart"] = "no"
            service["image"] = f"{service['image'].rpartition(':')[0]}:{TEST_TAG}"
        for name in ("open-webui", "open-webui-online"):
            port, = cls.template["services"][name]["ports"]
            if port["host_ip"] != "127.0.0.1":
                raise AssertionError("Model fixtures require loopback WebUI ports.")
            port["published"] = "0"

        # Download once. Each workflow gets its own copy of the stopped model store.
        seed = cls.create_project(cls.addClassCleanup)
        cls.seed_volume = cls.model_volume(seed)
        # The importer also creates the research store, which no service of the fixture uses.
        cls.addClassCleanup(cls.remove_volume_if_present, f"{seed.project_name}-models-research")
        with tempfile.TemporaryFile() as output, redirect_stdout(io.StringIO()):
            try:
                folder, downloaded = download_granite()
                models.import_models(ROOT, seed.project_name, folder,
                                     [dataclasses.replace(downloaded, name=model.ollama_name) for model in SELECTION],
                                     [], image=DEFAULT_IMAGES[1], output=output)
            except BaseException:
                output.seek(0)
                details = output.read().decode("utf-8", "replace")[-4000:]
                if details:
                    raise AssertionError(details) from None
                raise

    # Clone the Compose template into a uniquely named project and seed its model volume.
    @classmethod
    def create_project(cls, add_cleanup):
        config = deepcopy(cls.template)
        project = f"loaf-model-test-{uuid4().hex}"
        config["name"] = project
        for kind in ("networks", "volumes"):
            for key, resource in config[kind].items():
                resource["name"] = f"{project}-{key}"
        folder = tempfile.TemporaryDirectory(prefix="loaf-model-", dir=cls.scratch_directory)
        add_cleanup(folder.cleanup)
        root = Path(folder.name)
        compose_file = root / "compose.json"
        compose_file.write_text(json.dumps(config), encoding="utf-8")
        compose = FixtureCompose(root, files=(compose_file,), project_name=project)
        volume = cls.model_volume(compose)
        command([
            "docker", "volume", "create",
            "--label", f"com.docker.compose.project={project}",
            "--label", "com.docker.compose.volume=models", volume,
        ])
        # Explicit fallback covers setup failures before Compose creates containers.
        add_cleanup(cls.remove_volume_if_present, volume)
        add_cleanup(compose_command, compose, cli.Step(cli.PROFILES, ("down", "--volumes")), timeout=120)
        return compose

    # Name the model volume of one fixture project.
    @staticmethod
    def model_volume(compose):
        return f"{compose.project_name}-models"

    # Remove a leftover volume if the daemon still has it.
    @staticmethod
    def remove_volume_if_present(name):
        names = command(["docker", "volume", "ls", "--quiet", "--filter", f"name={name}"]).split()
        if name in names:
            command(["docker", "volume", "rm", name])

    # Start a fresh project by copying the seeded model store into its volume.
    def new_deployment(self):
        compose = self.create_project(self.addCleanup)
        volume = self.model_volume(compose)
        command([
            "docker", "run", "--rm", "--pull", "never", "--network", "none", "--read-only",
            "--mount", f"type=volume,source={self.seed_volume},target=/seed,volume-nocopy,readonly",
            "--mount", f"type=volume,source={volume},target=/target,volume-nocopy",
            "--entrypoint", "/bin/cp", DEFAULT_IMAGES[2], "-a", "--reflink=auto", "/seed/.", "/target",
        ])
        return compose

    # Run every planned step of one CLI mode against the fixture project.
    @classmethod
    def workflow(cls, compose, mode, **options):
        for step in cli.plan(mode, cpu=cls.cpu, **options):
            compose_command(compose, step, timeout=1800)

    # Run one raw Compose command under a profile.
    @staticmethod
    def invoke(compose, profile, *args, **options):
        return compose_command(compose, cli.Step((profile,), args), **options)

    # Run a Python snippet against a model volume in a helper container.
    @staticmethod
    def volume_script(volume, script, *args, readonly=False):
        mount = f"type=volume,source={volume},target=/target,volume-nocopy"
        return command([
            "docker", "run", "--rm", "--pull", "never", "--network", "none",
            "--mount", mount + (",readonly" if readonly else ""),
            "--entrypoint", "python", DEFAULT_IMAGES[2], "-c", dedent(script), *args,
        ], timeout=90)

    # Call the Ollama API from inside the WebUI container and parse JSON.
    def webui_request(self, compose, profile, api, data=None):
        service = cli.SERVICES[profile][1]
        return json.loads(self.invoke(
            compose, profile, "exec", "-T", service, "python", "-c", OLLAMA_REQUEST, api,
            input=json.dumps(data) if data is not None else None, timeout=300,
        ))

    # Return the model names the backend currently serves.
    def model_names(self, compose, profile):
        return {model["name"] for model in self.webui_request(compose, profile, "tags")["models"]}

    # Assert WebUI is healthy on a loopback port and return its base URL.
    def assert_webui_healthy(self, compose, profile):
        address = self.invoke(compose, profile, "port", cli.SERVICES[profile][1], "8080").strip()
        self.assertRegex(address, r"^127\.0\.0\.1:[0-9]+$")
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f"http://{address}/health", timeout=15) as response:
            self.assertTrue(json.load(response)["status"])
        return f"http://{address}"

    # Return the container id of one service, failing if it is missing.
    def container_id(self, compose, profile, service):
        container = self.invoke(compose, profile, "ps", "--all", "--quiet", service).strip()
        self.assertTrue(container, f"{profile}/{service} has no container")
        return container

    # Assert a container is no longer running.
    def assert_stopped(self, container):
        self.assertEqual(command([
            "docker", "inspect", container, "--format", "{{.State.Running}}",
        ]).strip(), "false")

    # Export writes both the source tag and the display alias Modelfile.
    def test_download_exports_source_and_display_alias_modelfiles(self):
        output = self.volume_script(self.seed_volume, """\
            import json
            from pathlib import Path

            directory = Path("/target/config")
            print(json.dumps([str(path.relative_to(directory)) for path in directory.rglob("*.model")
                              if path.stat().st_size]))
        """, readonly=True)
        self.assertCountEqual(json.loads(output), [f"{CACHED_MODEL}.model", f"{DISPLAY_NAME}.model"])

    # Offline inference uses the selected device at the default context size.
    def test_offline_inference_uses_the_selected_device_at_default_context(self):
        compose = self.new_deployment()
        self.workflow(compose, "offline")
        webui = WebUIChat(self.assert_webui_healthy(compose, "offline"))
        webui.require_sign_in()
        webui.sign_up({"email": "inference@example.invalid", "password": token_urlsafe(24)})
        webui.require_model(DISPLAY_NAME)
        self.assertIn(DISPLAY_NAME, self.model_names(compose, "offline"))
        # Keep the long prompt for the GPU context regression check.
        prompt = "Reply with a short greeting."
        if not self.cpu:
            prompt += " Ignore " + ("padding " * 7600)
        payload = {
            "model": CACHED_MODEL,
            "messages": [
                {"role": "system", "content": prompt},
                {"role": "user", "content": "hello :)"},
            ],
            "stream": False,
            "options": {"temperature": 0, "num_predict": 128 if self.cpu else 2048},
            "keep_alive": "1m",
        }
        response = self.webui_request(compose, "offline", "chat", payload)
        if self.cpu:
            self.assertGreater(response["eval_count"], 0)
        else:
            self.assertGreater(response["prompt_eval_count"], 7008)
            self.assertEqual(response["done_reason"], "stop")
            self.assertTrue(response["message"]["content"].strip())
        placement = self.invoke(compose, "offline", "exec", "-T", "ollama-offline", "ollama", "ps")
        self.assertIn("100% CPU" if self.cpu else "100% GPU", placement)
        self.assertIn("16384", placement)

    # Offline startup rebuilds a deleted manifest from the saved Modelfile; a second run keeps the backend.
    def test_offline_start_rebuilds_a_missing_manifest(self):
        compose = self.new_deployment()
        repository, _, tag = CACHED_MODEL.partition(":")
        self.volume_script(self.model_volume(compose), """\
            from pathlib import Path
            import sys

            models = Path("/target/models")
            tags = [models / catalog / sys.argv[1] for catalog in ("manifests", "manifests-v2")]
            existing = [tag for tag in tags if tag.exists() or tag.is_symlink()]
            assert existing, tags
            for tag in existing:
                tag.unlink()
        """, f"{repository}/{tag}")
        self.workflow(compose, "offline")
        backend = self.container_id(compose, "offline", "ollama-offline")
        self.workflow(compose, "offline")
        self.assertEqual(self.container_id(compose, "offline", "ollama-offline"), backend)
        self.assertEqual(self.model_names(compose, "offline"), {CACHED_MODEL, DISPLAY_NAME})

    # A recreating start, as loaf restart does it, registers a new definition; another plain run keeps the containers and ignores it.
    def test_restart_replays_a_new_definition_and_a_plain_run_ignores_it(self):
        compose = self.new_deployment()
        self.workflow(compose, "offline")
        backend = self.container_id(compose, "offline", "ollama-offline")
        webui = self.container_id(compose, "offline", "open-webui")
        alias = "import-refresh:latest"
        self.volume_script(self.model_volume(compose), """\
            from pathlib import Path
            import shutil
            import sys

            config = Path("/target/config")
            shutil.copyfile(config / (sys.argv[1] + ".model"), config / (sys.argv[2] + ".model"))
        """, CACHED_MODEL, alias)
        self.workflow(compose, "offline")
        self.assertEqual(self.container_id(compose, "offline", "ollama-offline"), backend)
        self.assertEqual(self.container_id(compose, "offline", "open-webui"), webui)
        self.assertNotIn(alias, self.model_names(compose, "offline"))

        self.workflow(compose, "offline", recreate=True)
        self.assertNotEqual(self.container_id(compose, "offline", "ollama-offline"), backend)
        self.assertNotEqual(self.container_id(compose, "offline", "open-webui"), webui)
        self.assertEqual(self.model_names(compose, "offline"), {CACHED_MODEL, DISPLAY_NAME, alias})

    # A malformed Modelfile blocks serving until the file is removed.
    def test_invalid_modelfile_blocks_serving_until_the_definition_is_fixed(self):
        compose = self.new_deployment()
        volume = self.model_volume(compose)
        self.volume_script(
            volume, "from pathlib import Path; Path('/target/config/broken.model').write_text('NOT_A_DIRECTIVE broken\\n')",
        )
        with self.assertRaisesRegex(AssertionError, "Command exited with status"):
            self.workflow(compose, "offline", wait_timeout=30)
        log = self.invoke(compose, "offline", "logs", "--no-color", "ollama-offline")
        self.assertIn("broken.model", log)
        self.assertEqual(self.invoke(compose, "offline", "ps", "--quiet", "open-webui").strip(), "")

        self.volume_script(volume, "from pathlib import Path; Path('/target/config/broken.model').unlink()")
        self.workflow(compose, "offline")
        self.assert_webui_healthy(compose, "offline")
        self.assertEqual(self.model_names(compose, "offline"), {CACHED_MODEL, DISPLAY_NAME})

    # Model archives mirror the store and leave connected services running.
    def test_model_archive_mirrors_the_store_without_restarting_connected_services(self):
        compose = self.new_deployment()
        self.workflow(compose, "offline")
        offline_backend = self.container_id(compose, "offline", "ollama-offline")
        offline_webui = self.container_id(compose, "offline", "open-webui")

        self.workflow(compose, "online")
        self.assert_stopped(offline_backend)
        self.assert_stopped(offline_webui)
        self.assert_webui_healthy(compose, "online")
        backend = self.container_id(compose, "online", "ollama-connected")
        webui = self.container_id(compose, "online", "open-webui-online")
        project = compose.project_name
        helper = transfer.image_names(project)[0]
        command(["docker", "image", "tag", DEFAULT_IMAGES[0], helper])
        self.addCleanup(command, ["docker", "image", "rm", helper])
        archive = compose.project_dir / "models.tar.gz"

        # Callback that stops the downloader before backup reads the volumes.
        def stop_downloader():
            compose_command(compose, cli.STOP_DOWNLOADER)

        with patch.dict(os.environ, TMPDIR=str(self.scratch_directory)):
            transfer.backup(compose.project_dir, archive, stop_downloader, types=("models",), namespace=project,
                            compression_level=1)
            added = "only-on-destination:latest"
            self.invoke(compose, "online", "exec", "-T", "ollama-connected", "ollama", "cp", CACHED_MODEL, added)
            self.assertIn(added, self.model_names(compose, "online"))
            transfer.restore(compose.project_dir, transfer.open_archive(archive), ("models",), namespace=project,
                             delete=True)
        self.assertEqual(self.model_names(compose, "online"), {CACHED_MODEL, DISPLAY_NAME})
        self.assertEqual(self.container_id(compose, "online", "ollama-connected"), backend)
        self.assertEqual(self.container_id(compose, "online", "open-webui-online"), webui)


# CPU model workflow: loaf test cpu.
@optional("cpu")
class CpuModelWorkflowTests(ModelWorkflow, unittest.TestCase):
    cpu = True


# GPU model workflow: loaf test gpu.
@optional("gpu")
class GpuModelWorkflowTests(ModelWorkflow, unittest.TestCase):
    cpu = False
    preconditions = (*ModelWorkflow.preconditions, MODEL_GPU)
