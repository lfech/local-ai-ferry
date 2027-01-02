"""AMD ROCm selection, host checks and GPU discovery without AMD hardware.

The ROCm log lines follow the format that Ollama 0.40.18 prints for its CPU device on this test host; the GPU
fields are illustrative. Real GPU discovery needs AMD hardware and is outside the automated suite.
"""

from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from loaf import acceleration, cli, config, luntu, readiness
from loaf.testgroups import optional
from loaf.testing import RUN_TAG, TestImage, image_exists, images
from tests import DATA, StockDefaultsTestCase

CPU_LOG = ('time=2026-12-02T13:48:42.575Z level=INFO source=types.go:50 msg="inference compute" id=cpu library=cpu '
           'compute="" name=cpu description=cpu libdirs=ollama driver="" pci_id="" type="" total="7.7 GiB"\n')
ROCM_LOG = ('time=2026-12-02T13:48:42.575Z level=INFO source=types.go:50 msg="inference compute" id=GPU-1 '
            'library=ROCm compute=gfx1100 name=ROCm0 description="Radeon RX 7900 XTX" libdirs=ollama,rocm_v7_2 '
            'driver=60342.13 pci_id=0000:03:00.0 type=discrete total="24.0 GiB" available="23.5 GiB"\n')


# Build settings that select the bundled ROCm recipe and the ROCm backend.
def rocm_settings(**values):
    return config.Settings(ollama_mode="rocm", ollama_image="ollama/ollama:0.40.26-rocm", **values)


# OLL-3, OLL-4
class AccelerationTests(StockDefaultsTestCase):
    def setUp(self):
        stored = patch.object(cli.luntu, "stored_settings", return_value=None)
        stored.start()
        self.addCleanup(stored.stop)

    # WSL2 is detected from the kernel release; an explicit setting wins.
    def test_platform_comes_from_the_kernel_release_unless_configured(self):
        with tempfile.TemporaryDirectory() as folder:
            release = Path(folder) / "osrelease"
            for text, expected in (("6.18.58.1-microsoft-standard-WSL2\n", "wsl2"), ("6.12.48+deb13-amd64\n", "native")):
                release.write_text(text, encoding="utf-8")
                self.assertEqual(acceleration.host_platform(release), expected)
            self.assertEqual(acceleration.host_platform(Path(folder) / "missing"), "native")
        self.assertEqual(acceleration.platform(rocm_settings(gpu_platform="native")), "native")

    # ollama_mode = rocm and a -rocm tag require each other; no other mode takes the ROCm tag, full included.
    def test_the_rocm_mode_and_the_rocm_tag_must_match(self):
        rocm = "ollama/ollama:0.40.26-rocm"
        for mode, image, message in (("rocm", "ollama/ollama:0.40.26", "ollama_mode = rocm needs .*-rocm"),
                                     ("cuda12", rocm, "needs ollama_mode = rocm, not cuda12"),
                                     ("full", rocm, "needs ollama_mode = rocm, not full")):
            with self.subTest(mode=mode, image=image), tempfile.TemporaryDirectory() as folder:
                (Path(folder) / "luntu.ini").write_text(
                    f"[images]\nollama_image = {image}\nollama_mode = {mode}\n", encoding="utf-8")
                with self.assertRaisesRegex(config.ConfigError, message):
                    config.load(Path(folder))
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "luntu.ini").write_text(
                f"[images]\nollama_image = {rocm}\nollama_mode = rocm\n", encoding="utf-8")
            settings = config.load(Path(folder))
        self.assertEqual((settings.gpu_backend, settings.compose_variables()["LOAF_INI_OLLAMA_MODE"]), ("rocm", "rocm"))
        self.assertEqual(config.Settings().gpu_backend, "cuda")
        # The setting itself is gone.
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "luntu.ini").write_text("[ollama]\ngpu_backend = rocm\n", encoding="utf-8")
            with self.assertRaisesRegex(config.ConfigError, "unknown setting"):
                config.load(Path(folder))
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "luntu.ini").write_text("[ollama]\ngpu_platform = wsl\n", encoding="utf-8")
            with self.assertRaisesRegex(config.ConfigError, "expected auto, native or wsl2"):
                config.load(Path(folder))

    # CPU disables the overlay; ROCm picks the native or WSL2 overlay.
    def test_serving_selects_one_overlay_and_passes_visibility_only_when_set(self):
        self.assertIsNone(acceleration.overlay(config.Settings(), cpu=False))
        self.assertIsNone(acceleration.overlay(rocm_settings(), cpu=True))
        self.assertEqual(acceleration.overlay(rocm_settings(gpu_platform="wsl2"), cpu=False),
                         DATA / "compose.rocm-wsl.yml")
        with tempfile.TemporaryDirectory() as folder:
            project = Path(folder)
            (project / "config").mkdir()
            (project / "config/luntu.ini").write_text(
                "[images]\nollama_image = ollama/ollama:0.40.26-rocm\nollama_mode = rocm\n"
                "[ollama]\ngpu_platform = native\nrocr_visible_devices = 1\n", encoding="utf-8")
            for flags, overlay in (((), "compose.rocm.yml"), (("--cpu",), "compose.cpu.yml")):
                with self.subTest(flags=flags), patch.dict(os.environ), patch.object(cli, "execute_plan") as execute, \
                        redirect_stdout(io.StringIO()):
                    os.environ.pop("ROCR_VISIBLE_DEVICES", None)
                    self.assertEqual(cli.main(["--project-dir", folder, "run", "offline", "--dry-run", *flags]), 0)
                compose = execute.call_args.args[0]
                self.assertEqual(compose.files, (DATA / "compose.yml", DATA / overlay))
                self.assertEqual(compose.variables()["ROCR_VISIBLE_DEVICES"], "1")
        self.assertNotIn("ROCR_VISIBLE_DEVICES", cli.Compose(Path("/"), settings=rocm_settings()).variables())

    # The Compose overlay and the status probe must agree on devices and libraries.
    def test_overlays_and_the_status_probe_map_the_same_devices_and_libraries(self):
        with tempfile.TemporaryDirectory() as folder:
            for selected in ("native", "wsl2"):
                settings = rocm_settings(gpu_platform=selected, rocdxg_dir=Path(folder))
                overlay = acceleration.overlay(settings, cpu=False).read_text(encoding="utf-8")
                options = acceleration.probe_options(settings)
                self.assertIn("devices: !reset []", overlay)
                for device in acceleration.DEVICES[selected]:
                    self.assertIn(str(device), overlay)
                    self.assertIn(str(device), options)
                for target in ("/usr/lib/libdxcore.so", "/usr/lib/librocdxg.so", "/usr/share/rocdxg/dids.conf"):
                    self.assertEqual(target in overlay, selected == "wsl2")
                    self.assertEqual(any(target in option for option in options), selected == "wsl2")
                self.assertEqual("HSA_ENABLE_DXG_DETECTION" in overlay, selected == "wsl2")

    # Missing WSL host libraries are named precisely, then clear once supplied.
    def test_host_check_names_missing_devices_and_wsl_libraries(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            dxg, dxcore = root / "dxg", root / "libdxcore.so"
            dxg.touch()
            with (patch.dict(acceleration.DEVICES, wsl2=(dxg,)), patch.object(acceleration, "WSL_DXCORE", dxcore)):
                settings = rocm_settings(gpu_platform="wsl2", rocdxg_dir=root / "rocm")
                self.assertEqual(acceleration.missing_host_files(settings),
                                 [dxcore, root / "rocm/lib/librocdxg.so", root / "rocm/share/rocdxg/dids.conf"])
                dxcore.touch()
                for path in acceleration.ROCDXG_FILES:
                    (root / "rocm" / path).parent.mkdir(parents=True, exist_ok=True)
                    (root / "rocm" / path).touch()
                self.assertEqual(acceleration.missing_host_files(settings), [])

    # CPU-only discovery must fail and point the user at --cpu.
    def test_only_a_discovered_rocm_gpu_counts(self):
        acceleration.require_rocm(CPU_LOG + ROCM_LOG)
        self.assertEqual(acceleration.rocm_devices(ROCM_LOG), ["Radeon RX 7900 XTX gfx1100 24.0 GiB"])
        for log, found in ((CPU_LOG, "found cpu"), ("", "found nothing")):
            with self.subTest(found=found), self.assertRaisesRegex(acceleration.AccelerationError, found) as raised:
                acceleration.require_rocm(log)
            self.assertIn("--cpu", str(raised.exception))

    # Status hides runtime details unless verbose, and never starts without devices.
    def test_status_shows_the_essentials_and_everything_with_verbose(self):
        image = "loaf/ollama-offline:latest"
        runtime = f"{acceleration.RUNTIME_PREFIX} rocm_v7_2\n"
        cases = (
            # log, verbose, expected lines, absent text, GPU result for the test suite table
            (runtime + ROCM_LOG, False, ["  Platform: [ok]\n", "  Host devices and libraries: [ok]\n",
                                         f"  ROCm GPU in {image}: [ok]\n"], "Host file", True),
            (runtime + ROCM_LOG, True, ["Platform: [ok] native (configured)", "Host file /dev/kfd: [ok] present",
                                        "Visible GPUs: [ok] all", f"ROCm runtime in {image}: [ok] rocm_v7_2",
                                        f"ROCm GPU in {image}: [ok] Radeon RX 7900 XTX gfx1100 24.0 GiB",
                                        'library=ROCm'], "-v lists", True),
            (runtime + CPU_LOG, False, [f"ROCm GPU in {image}: [fail] Ollama discovered no ROCm GPU (found cpu).",
                                        "Run loaf -v status"], "library=cpu", False),
            (CPU_LOG, False, [f"ROCm runtime in {image}: [fail] missing"], "Host file", False),
        )
        for log, verbose, expected, absent, gpu in cases:
            compose = cli.Compose(Path("/"), settings=rocm_settings(gpu_platform="native"), verbose=verbose)
            reporter = readiness._Reporter()
            with (self.subTest(verbose=verbose, log=log[-40:]),
                  patch.object(acceleration, "missing_host_files", return_value=[]),
                  patch.object(readiness.subprocess, "run",
                               return_value=subprocess.CompletedProcess([], 0, stdout=log, stderr="")) as run,
                  patch.dict(readiness.DETAILS, verbose=verbose), redirect_stdout(io.StringIO()) as output):
                readiness._amd_report(compose, reporter, [image])
            for line in expected:
                self.assertIn(line, output.getvalue())
            self.assertNotIn(absent, output.getvalue())
            self.assertIs(reporter.gpu, gpu)
            self.assertEqual(reporter.failed, not gpu)
            command = run.call_args.args[0]
            self.assertEqual(command[command.index("--network") + 1], "none")
            self.assertIn("/dev/kfd", command)
        # Without the host devices, the probe container never starts.
        reporter = readiness._Reporter()
        with (patch.object(acceleration, "missing_host_files", return_value=[Path("/dev/kfd")]),
              patch.object(readiness.subprocess, "run") as run, redirect_stdout(io.StringIO()) as output):
            readiness._amd_report(cli.Compose(Path("/"), settings=rocm_settings(gpu_platform="native")), reporter,
                                  [image])
        run.assert_not_called()
        self.assertIn("Host devices and libraries: [fail] missing /dev/kfd", output.getvalue())
        self.assertIn(f"ROCm GPU in {image}: [skip]", output.getvalue())
        # The test suite table then names the missing host files itself.
        self.assertIsNone(reporter.gpu)
        self.assertNotIn("loaf-rocm-runtime", "\n".join(acceleration.discovery_log(
            f"{acceleration.RUNTIME_PREFIX} rocm_v7_2\n" + CPU_LOG)))

    # The optional GPU suite follows the configured backend, not a fixed vendor.
    def test_gpu_test_suite_follows_the_configured_backend(self):
        from loaf import testdeps

        nvidia, amd = config.Settings(), rocm_settings(gpu_platform="native")
        with (patch.object(testdeps, "gpu_available", return_value=False), patch.object(testdeps.shutil, "which",
                                                                                      return_value=None)):
            self.assertEqual(testdeps.gpu_missing(nvidia, None), ["nvidia-smi", "NVIDIA GPU access"])
        with patch.object(acceleration, "missing_host_files", return_value=[Path("/dev/kfd")]):
            self.assertEqual(testdeps.gpu_missing(amd, None), ["/dev/kfd"])
        # A status probe result replaces the host check.
        self.assertEqual(testdeps.gpu_missing(amd, True), [])
        self.assertEqual(testdeps.gpu_missing(amd, False), ["a ROCm GPU that Ollama discovers in Docker"])
        gpu_suite = next(suite for suite in testdeps.SUITES if suite.gpu)
        self.assertEqual(testdeps.suite_label(gpu_suite, amd), "GPU workflows (AMD ROCm)")
        self.assertEqual(testdeps.suite_label(gpu_suite, nvidia), "GPU workflows (NVIDIA CUDA)")
        # loaf test passes the backend to the model workflow, whose fixture then uses the AMD overlay.
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "config").mkdir()
            (Path(folder) / "config/luntu.ini").write_text(
                "[images]\nollama_image = ollama/ollama:0.40.26-rocm\nollama_mode = rocm\n"
                "[ollama]\ngpu_platform = wsl2\nrocdxg_dir = /srv/rocm\n", encoding="utf-8")
            (Path(folder) / cli.TESTS_DIR).mkdir(parents=True)
            with patch.object(cli.subprocess, "run") as run, patch.dict(os.environ):
                for variable in ("GPU_BACKEND", "GPU_PLATFORM", "ROCDXG_DIR"):
                    os.environ.pop(variable, None)
                run.return_value.returncode = 0
                cli.main(["--project-dir", folder, "test"])
            env = run.call_args.kwargs["env"]
        self.assertEqual((env["GPU_BACKEND"], env["GPU_PLATFORM"], env["ROCDXG_DIR"]), ("rocm", "wsl2", "/srv/rocm"))
        from tests.docker_support import gpu_settings

        with patch.dict(os.environ, GPU_BACKEND="rocm", GPU_PLATFORM="wsl2", ROCDXG_DIR="/srv/rocm"):
            settings = gpu_settings()
        self.assertEqual(acceleration.overlay(settings, cpu=False), DATA / "compose.rocm-wsl.yml")
        self.assertEqual(settings.rocdxg_dir, Path("/srv/rocm"))

    # Missing host devices stop before Docker; a CPU-only log fails the launch.
    def test_run_stops_before_docker_without_devices_and_fails_when_ollama_finds_no_gpu(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "config").mkdir()
            (Path(folder) / "config/luntu.ini").write_text(
                "[images]\nollama_image = ollama/ollama:0.40.26-rocm\nollama_mode = rocm\n"
                "[open_terminal]\nenabled = false\n[mcpo]\nenabled = false\n[searxng]\nenabled = false\n",
                encoding="utf-8")
            command = ["--project-dir", folder, "run", "all"]
            def scope_for(*args, **kwargs):
                return args[1]
            with (patch.object(acceleration, "missing_host_files", return_value=[Path("/dev/kfd")]),
                  patch.object(cli, "execute_plan") as execute, patch.object(cli, "missing_images", return_value=[]),
                  patch.object(cli, "prepare_tools"), patch.object(cli, "start_luntu", side_effect=scope_for),
                  patch.object(cli.Compose, "execute"), patch.object(cli, "record_cpu"), patch.object(cli, "remember_run"),
                  redirect_stderr(io.StringIO()) as errors):
                self.assertEqual(cli.main(command), 1)
            execute.assert_not_called()
            self.assertIn("needs /dev/kfd", errors.getvalue())
            for log, status in ((CPU_LOG, 1), (ROCM_LOG, 0)):
                with (self.subTest(status=status),
                      patch.object(acceleration, "missing_host_files", return_value=[]),
                      patch.object(cli, "missing_images", return_value=[]),
                      patch.object(cli, "start_luntu", side_effect=scope_for),
                      patch.object(cli.Compose, "execute"), patch.object(cli, "record_cpu"), patch.object(cli, "remember_run"),
                      patch.object(cli, "execute_plan"), patch.object(cli, "prepare_tools"),
                      patch.object(luntu, "require_openlit_image"),
                      patch.object(cli, "docker_query", return_value=log) as query,
                      redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()) as errors):
                    self.assertEqual(cli.main(command), status)
                self.assertIn("logs", query.call_args.args[0])
                if status:
                    self.assertIn("discovered no ROCm GPU (found cpu)", errors.getvalue())
                else:
                    self.assertIn("Ready, online:", output.getvalue())
                    self.assertIn("Open WebUI", output.getvalue())


# The upstream image of the ROCm recipe, which the suite does not download.
ROCM_UPSTREAM = "ollama/ollama:0.40.26-rocm"


def rocm_upstream():
    if not image_exists(ROCM_UPSTREAM):
        raise unittest.SkipTest(f"Pull {ROCM_UPSTREAM} first; the suite does not download it.")
    return True


# The ROCm recipe for this run, built only when the upstream image is on the host.
ROCM_RECIPE = TestImage("Ollama ROCm recipe", lambda tag: subprocess.run(
    ["docker", "build", "--target", "loaf-ollama-rocm", "--build-arg", f"OLLAMA_IMAGE={ROCM_UPSTREAM}", "--build-arg",
     "OLLAMA_MODE=rocm", "--tag", tag, str(DATA / "docker/ollama")], capture_output=True, text=True, check=True),
    tag=f"loaf-test/ollama-rocm:{RUN_TAG}", available=rocm_upstream)


# The Docker checks are opt-in, so they run in a Docker group after the standard suite.
class AccelerationDockerTests(StockDefaultsTestCase):
    # The ROCm overlays replace NVIDIA reservations with AMD device mappings.
    @optional("docker")
    @unittest.skipUnless(shutil.which("docker"), "Docker renders the overlays with Docker Compose.")
    def test_compose_replaces_the_nvidia_request_with_the_amd_devices(self):
        for overlay, devices in (("compose.rocm.yml", ["/dev/kfd", "/dev/dri"]), ("compose.rocm-wsl.yml", ["/dev/dxg"])):
            with self.subTest(overlay=overlay):
                result = subprocess.run(
                    ["docker", "compose", "--project-directory", str(DATA), "--env-file", os.devnull,
                     "--file", str(DATA / "compose.yml"), "--file", str(DATA / overlay),
                     "--profile", "offline", "--profile", "online", "config", "--format", "json"],
                    capture_output=True, text=True, check=True)
                services = json.loads(result.stdout)["services"]
                for name in ("ollama-offline", "ollama-connected"):
                    service = services[name]
                    self.assertNotIn("gpus", service)
                    self.assertFalse(service["deploy"]["resources"].get("reservations", {}).get("devices"))
                    self.assertEqual([device["source"] for device in service["devices"]], devices)
                    self.assertEqual(service["environment"]["OLLAMA_VULKAN"], "0")
                    self.assertIn("OLLAMA_CONTEXT_LENGTH", service["environment"])

    # The recipe trims upstream and reports CPU fallback without AMD hardware.
    @optional("docker")
    @unittest.skipUnless(shutil.which("docker"), "Docker builds the ROCm recipe from the local upstream image.")
    @images(ROCM_RECIPE)
    def test_rocm_recipe_carries_the_runtime_and_reports_its_cpu_fallback(self):
        upstream = ROCM_UPSTREAM
        # Without the upstream image on the host, the image and this test skip.
        image = ROCM_RECIPE.ensure(self)
        sizes = {name: int(subprocess.check_output(["docker", "image", "inspect", "--format", "{{.Size}}", name]))
                 for name in (image, upstream)}
        self.assertLess(sizes[image], sizes[upstream])
        files = subprocess.run(
            ["docker", "run", "--rm", "--network", "none", "--entrypoint", "sh", image, "-c",
             "ls /usr/lib/ollama/rocm_*/libamdhip64.so.* /usr/lib/ollama/rocm_*/libggml-hip.so /usr/lib/ollama/*LICENSE*"],
            capture_output=True, text=True, check=True).stdout
        self.assertIn("libggml-hip.so", files)
        self.assertIn("LLAMA_CPP_LICENSE", files)
        # Without an AMD GPU, Ollama starts and reports only its CPU, which serving and status must refuse.
        log = subprocess.run(
            ["docker", "run", "--rm", "--network", "none", "--read-only", "--tmpfs", "/tmp", "--tmpfs", "/root",
             "--tmpfs", "/ollama", "--entrypoint", "sh", image, "-c", acceleration.DISCOVERY_SCRIPT],
            capture_output=True, text=True, timeout=120, check=True).stdout
        self.assertEqual(acceleration.discovered_libraries(log), ["cpu"])
        with self.assertRaisesRegex(acceleration.AccelerationError, "found cpu"):
            acceleration.require_rocm(log)
