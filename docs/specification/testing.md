# Verification guide

[Project overview](../../README.md)

Run the tests in Debian or Debian in WSL2, from the project directory with the
[editable package installed in `data/.venv`](../loaf/installation.md#source-checkout).
The suite uses Python's standard `unittest` runner.
See the [verification record](../records/verification.md) for dated results.
Activate the virtualenv with `source data/.venv/bin/activate`.
The default `loaf setup` installs the packages for the terminal server API
tests; `loaf setup test-packages` refreshes them alone.

[Test packages](../loaf/installation.md#test-packages)

## Run the baseline

```bash
loaf test
loaf test -v
loaf test -vv
```

`loaf test` runs the **baseline**. Every baseline test finishes within 0.5 s
on the reference host and needs no Docker (VER-3). Every other test belongs to
one optional part, which a part word adds: a longer test to `extended`, the
launcher's previews of every workflow in a disposable project to `docker` with
the Debian package workflows (`loaf test docker`). Test projects use a
namespace of their own and small example data, never the host's deployment.
Independent tests of the Docker, network, CPU, GPU, browser and power loss
parts can run together with `[tests] jobs` (default `2`; set `1` for a fully
sequential run). [Test selection](../loaf/cli-help.md#test)

The default report shows one overall counter: the progress bar, the outcome
counts and the ETA. `-v` adds each test suite with its own counter and ETA.
`-vv` adds each test name and result, like the old `-v` report. The runner
buffers test output, and Docker checks capture command output. A failure
prints the test line, then the traceback and captured streams indented with
`    |`, and a shortened `Full output: PATH` in a non-verbose run; `-v` keeps
the live traceback and writes no log. The exit status is nonzero.
`Ctrl-C` stops the run, saves the timings of the tests that finished, prints
`Interrupted.`, and exits with status 130 instead of a traceback.
An empty suite exits with status 5.

## Suites and their order

Every test has two properties, both fixed in the code: its **group**, what it
verifies, and its **part**, what it needs. The groups are in
[`testgroups.py`](../../python-package/src/loaf/testgroups.py), by module or
class; a class never straddles two groups. The part is the decorator
`@optional(PART)` on a test method or class; a test without it is in the
baseline. A suite holds the tests of one group in one part.

| # | Group | Title | Modules and classes |
| --- | --- | --- | --- |
| 1 | `config` | Configuration and credentials | test_secrets, test_vault, test_exportcrypt, test_config |
| 2 | `setup` | Setup and deployment | test_installcache, test_deployment, test_cleanup, test_cleanup_dist, test_locks, test_setup, test_readiness; test_docker: ComposeContractTests, BuiltImageTests, ShellHelperTests, DockerTests |
| 3 | `cli` | Command line | test_launcher, test_cli_dispatch, test_integrations, test_completion, test_docker.CommandRunnerTests |
| 4 | `models` | Models and inference | test_acceleration, test_models, test_docker.ModelScratchTests, test_catalog, test_docker_gpu |
| 5 | `services` | Chat services and tools | test_open_webui_filter, test_terminal_server, test_mcpo, test_mcpo_docker, test_mcpo_payload, test_mcpo_runtime, test_packagelocks, test_basepull, test_docker_native_accounts, test_docker.OptionalServiceContractTests |
| 6 | `luntu` | Luntu gate and operations | test_host_commands, test_luntu_gate, test_guard, test_commands, test_backups, test_dockerproxy, test_proxypolicies |
| 7 | `research` | Research and training | test_research, test_training, test_swift_export, test_luntu_autobatch, test_luntu_backend, test_luntu_presets, test_luntu_runner, test_dataprep, test_docker_swift |
| 8 | `lotse` | Lotse | test_lotse, test_luntu_lotse |
| 9 | `transfer` | Archives, export and import | test_resources, test_transfer, test_restore_destinations, test_restore_secrets, test_transfer_failures, test_interrupted_import, test_power_loss |
| 10 | `packaging` | Packaging, release and documentation | test_documentation, test_release, test_inventory, test_requirements, test_signing, test_signing_executable, test_package, test_debian, test_testing_runner, test_testdeps, test_testgroups |
| 11 | `workflow` | User workflow in a browser | test_browser_workflow |

| Part | Needs | Badge |
| --- | --- | --- |
| `baseline` | the Docker-free host and the test packages; at most 0.5 s a test | Baseline |
| `extended` | the same host; over 0.5 s a test | Extended |
| `docker` | Docker Engine, Compose, the built images and `dpkg-deb`; no internet | Docker |
| `network` | the internet (Hugging Face, npm, PyPI); the MCPO workflow also Docker | Network |
| `cpu` | Docker, the images, model serving and the research worker on the CPU | CPU workflows |
| `gpu` | the same on the configured GPU | GPU workflows |
| `browser` | Docker, an NVIDIA GPU, the internet and Chromium | Browser Workflow |
| `power-loss` | a virtual machine (QEMU); the internet for its first build | Power loss |

A test is in the one part that names what it needs most; the part's
prerequisites cover the rest, so `gpu` implies Docker. `loaf test` runs the
baseline; part words add parts, group words and test names narrow the
selection, and the runtime options filter it by the estimated runtimes, as the
[CLI reference](../loaf/cli-help.md#test) describes. `loaf test all -network
-browser -power-loss` is the full check of an air-gapped host. The runner
leaves out what the selection does not hold: such tests are neither run nor
counted as skipped.

The parts run in the order of their table, the baseline first; in a part the
groups run in the order of their table. In a suite the fastest test runs
first, by the measured runtimes; a test that has no measurement counts with its
part's score. A test that is skipped runs last in its suite. The tests of a
class or module with a fixture stay together and count with their total
runtime. The steps of the browser workflow keep their fixed order, because
each one builds on the one before. A test that no group holds runs last in its
part as an "Unregistered tests" suite.

The baseline and `extended` suites always run sequentially. Suites of the other
parts whose tests all belong to classes without a class or module fixture and
are not fixed-order run concurrently, up to `[tests] jobs` workers (default
`2`; `LOAF_TEST_JOBS` overrides it), with longer estimated tests starting
first. The suite headings and summaries stay separate, while the live progress
shows one overall counter for the parallel batch. Suites with a class or module
fixture, `fixed_order` classes and asyncio test cases stay sequential.

The GitHub Verify workflow runs `loaf test baseline extended`. Run `extended` before a
release and after a change of Luntu's training, its runner or the data
preparation. In a direct `unittest` run, an `extended` test runs; a test of a part
that needs more than the host skips and names the command that runs it, such
as `Run: loaf test docker test_docker.DockerTests`.

A new test module or class needs an entry in `testgroups.py`; the baseline test
`test_testgroups` fails on a test that no group holds, on an unknown part name
and on a test module that still reads a `RUN_*_TESTS` variable. After every run
and in `--dry-run`, a note names each baseline test whose moving mean is above
1 s and each `extended` test below 0.25 s, so that its decorator can move.

## Runtime estimates

Each part has a capability score, the rough runtime of one of its tests in
seconds on the reference host: baseline 0.02, extended 0.8, docker 0.5, network
60, cpu 30, gpu 25, browser 190, power-loss 105. It is a heuristic work score
for the test, not an AI model benchmark. The host factor is fitted through the origin from real
measurements:

```text
H = sum(c_i * t_i) / sum(c_i^2)
estimate_i = c_i * H
```

`c_i` is the capability score and `t_i` the moving-average runtime of a test
with a real measurement. A measured test uses its own runtime; an unmeasured
test uses `estimate_i`. Before the first measurement `H` is `1`, so the
capability scores are the rough first estimate. When at least one test has no
real measurement, the run starts with a note such as:

```text
Note: real runtime measurements do not exist for 6/522 test cases. Estimates may be imprecise.
```

The denominator counts the tests that are not statically skipped.

A run saves the runtime of a test that passed or failed as expected; a failed,
erred or skipped test and a class or module fixture that raised keep their
estimate. An entry without a run count, the measurement of an older launcher,
counts as a measurement, but its next sample replaces it instead of entering
its mean. So does the next sample of an entry whose mean lies outside the range
of its own samples, a blend of such a measurement with new samples; until then
its last sample is its estimate. The power-loss score is half of the 213 s that
the small profile takes on the reference host, since its two tests share one
pool of machines (`--full`: 382 s).

The runtime options `--max-runtime`, `--min-runtime` and `--max-total-runtime`
select by these estimates. Class and module fixtures are timed under
`MODULE.CLASS.setUpClass` and count with the tests that need them: a test with
the fixtures it needs when it runs alone for `--max-runtime` and
`--min-runtime`, each fixture once for `--max-total-runtime`; an unmeasured
fixture counts like one test of its part. Without a part word, the options
start from the parts whose prerequisites this host has, and always keep
`baseline` and `extended`. `loaf test --dry-run` prints the selection and its
predicted time without running it.

```bash
loaf test --dry-run --max-total-runtime 300s
loaf test --max-runtime 500ms
```

The command discovers [`python-package/tests/`](../../python-package/tests) in the
current checkout. Use `--project-dir PATH` to select another checkout. To run
one group, name it, such as `loaf test lotse`; to run one module, class or test,
name it, such as `loaf test test_package`. Standard unittest discovery works
from the checkout root too.
On Python 3.12 or newer, add `--durations 10` to a direct unittest run to
report the ten slowest cases. Wall-clock time also includes fixture setup
and cleanup, such as model downloads; image builds are the
[Test images](#test-images) step.

```bash
data/.venv/bin/python -m unittest discover -s python-package/tests -t python-package -p 'test_package.py' -bv
```

Run documentation checks separately when editing a guide.

```bash
(cd python-package && ../data/.venv/bin/python -m unittest tests.test_documentation)
```

## Test images

`loaf test` builds the images that the selected tests need in a group of its
own, `Test images`, after the baseline part and right before the first suite
that needs one, or before the parallel batch when a suite in it needs one
(VER-4). It builds one image at a time and never beside a suite, so that no
build counts as the runtime of a test. A test class or method declares its
images with `@images(...)` of `loaf.testing`, and its fixture asks for the same
`TestImage`, which is then ready at once.

| Image | Tag | Part | Stays |
| --- | --- | --- | --- |
| Playwright browser | `loaf-workflow-browser:HASH` | `browser` | until `loaf clean` |
| Browser workflow deployment | none, a warm-up of the workflow's `loaf build` | `browser` | build cache |
| Power-loss system disk | `loaf-power-loss:HASH` | `power-loss` | until `loaf clean` |
| MS-SWIFT worker (cpu), (cuda) | `loaf-test-swift-cpu:HASH`, `loaf-test-swift-cuda:HASH` | `cpu`, `gpu` | until `loaf clean` |
| Document preparation | `loaf-test-dataprep:HASH` | `cpu`, `gpu` | until `loaf clean` |
| Luntu | `loaf/luntu:test-TOKEN` | `cpu`, `gpu` | this run |
| Debian 12-slim and 13-slim dependencies | `loaf-test-debian:12-slim-test-TOKEN` | `docker` | this run |
| Ollama ROCm recipe, only with `ollama/ollama:0.40.26-rocm` on the host | `loaf-test/ollama-rocm:test-TOKEN` | `docker` | this run |
| MCPO workflow | none, a warm-up of the test's Compose build | `network` | build cache |

Besides the browser's and the power-loss machine's, the kept images are those
of the images that an administrator can enable on Luntu's Images page; Luntu's
own image belongs to every research deployment and goes with the run. A kept
image is tagged by the hash of its recipe and recorded in
`data/tests/cache/NAME.image` for `loaf clean`; a changed recipe builds a new
one and removes the older tag. The run removes its other images after the last
suite, also after `Ctrl-C`. A warm-up builds in a namespace
`loaf-test-images-TOKEN` of its own, starts no container and removes its images
right after the build: it leaves Docker's build cache, which the test's own
`loaf build` or Compose build then hits. `LOAF_TEST_SWIFT_CPU_IMAGE`,
`LOAF_TEST_SWIFT_CUDA_IMAGE`, `LOAF_TEST_DATAPREP_IMAGE` and
`LOAF_TEST_LUNTU_IMAGE` name prebuilt images instead. The group never builds
the deployment images (`loaf/*:latest`, or the tag of `LOAF_TEST_TAG`): they
stay the prerequisite of the `docker`, `cpu`, `gpu` and `browser` parts, which
`loaf build` makes.

Each image reports `PASS`, `PASS (kept)` for a kept image that was there,
`PASS (VARIABLE)` for a prebuilt one, `SKIP` where it cannot be built, or
`ERROR`. A failed build does not stop the run: each class or test that needs
the image errs at once with `The test image NAME failed to build; see Test
images.`, without a second build, and `loaf test failed` reruns them. The group
counts in no badge.

The build times go to the step `test-images` of the
[runtimes file](../loaf/configuration.md#runtimes-file), not to the tests. The
estimate of a build is its last one, else its mean, else 120 s: a build takes
seconds with a warm cache and many minutes with a cold one, and the state of
the cache usually lasts from one run to the next. The ETA counts the builds;
the host factor and the note on unmeasured tests leave them out. `--dry-run`
prints a line such as `Test images: 7, predicted 4m10s`, with `-v` each image
with its last build, and asks Docker nothing. The runtime options select by the
test runtimes alone, so that a selection does not depend on the build cache.
A test or fixture whose sample holds 30 s or more of an image build of its own
keeps its estimate, and the run ends with a note such as
`Note: 1 runtimes were not saved: images were built inside them: test_dataprep.DataprepCpuTests.setUpClass`.

A cold cache needs the internet for the builds, also for the Debian dependency
images of the `docker` part; kept images and a warm cache need none.

## Debian smoke checks

Run these checks after [starting the offline stack on Debian](../loaf/quick-start.md#cli-path).
Use a login with [Docker access](../loaf/debian.md#docker-access). These commands
use the default namespace and port.
For a configured deployment, `loaf status` checks serving prerequisites and
lists its containers. `loaf run offline` prints its browser address.

```bash
loaf docker ps
docker exec loaf-ollama-offline-1 nvidia-smi
docker exec loaf-ollama-offline-1 ollama list
curl -fsS http://localhost:3000/health
```

After sending a message, inspect the active model.

```bash
docker exec loaf-ollama-offline-1 ollama ps
```

Look for `100% GPU`. An empty list means no model is currently loaded.

On a host without NVIDIA GPU access, run `loaf status --cpu` and
`loaf run offline --cpu` or `loaf run online --cpu`. Check WebUI health and send a chat
message. Ollama's process list should report `100% CPU` while the model is
loaded.

[CPU serving](../loaf/launcher.md#serve-on-cpu)

## Docker configuration and real shell scripts

Build the images while connected, then run the part `docker`.

```bash
loaf build
loaf test docker -v
```

Use a local Docker daemon and the three project images. The Compose contract
checks the rendered NVIDIA device reservation. The launcher readiness check
warns on Compose 2.26.1 through 2.29.x and requires at least 2.26.1.

The shell cases mount the two production scripts read-only and run them
against a fake Ollama executable in a fresh container for each case. The
archive case uses the production volume transfer commands and checks filenames
with colons and binary data. The stop cases use the installed CLI against
disposable projects and check container IDs, volume contents, and that a
second deployment keeps running.

Select one case by name; a named test runs whatever its part.

```bash
loaf test -vv test_docker.DockerTests.test_stop_removes_container_and_preserves_its_named_volume
```

[Shell fixtures](../../python-package/tests/script_checks.sh) ·
[Volume fixtures](../../python-package/tests/archive_checks.sh)

## Full isolated GPU workflow

Use the built local images, working GPU container access, internet access,
and disk space for the model and staged copies. The workflow serves on the
configured `[images] ollama_mode`: NVIDIA CUDA by default, or AMD ROCm with
`ollama_mode = rocm`, a `-rocm` base tag and the platform's overlay (⚠️ the ROCm variant
is not yet run on AMD hardware). `loaf test` passes the backend, platform and
`rocdxg_dir` as `GPU_BACKEND`, `GPU_PLATFORM` and `ROCDXG_DIR`; exported
values take precedence for a direct `unittest` run. Its GPU precondition is
the `nvidia-smi` probe for CUDA, or for ROCm the host files and Ollama's ROCm
discovery in a probe container. The suite downloads
Granite 4.0 H 350M Q4_K_M (223 MB) and exports its Modelfiles once. Each
serving workflow starts from a copy in its own volume and Compose project.
Fixture services probe readiness every second using the packaged health
checks. The model fixtures stage their data in `/var/tmp` by default, or
`/tmp` when `[tests] use_memory_tmp` is enabled. Allow at least 1 GB in the
selected scratch filesystem and space for the model volumes in Docker.
[Model test scratch space](../loaf/configuration.md#model-test-scratch-space)
[IBM Granite GGUF weights](https://huggingface.co/ibm-granite/granite-4.0-h-350m-GGUF)

```bash
loaf test gpu -v
```

The individual cases check the source and alias Modelfiles, recovery of a
missing manifest, explicit replay of a new definition, and recovery from an
invalid definition that prevents WebUI startup. The inference case checks
authenticated model discovery through WebUI, the 16,384-token default
with a prompt exceeding 7,008 evaluated tokens, completion, and full GPU
placement. The transfer case switches
to the connected profile, checks WebUI health on a temporary loopback port,
and mirrors the model store with `--delete`. It verifies that the added
alias disappears and both connected containers keep their IDs.
Cleanup targets the generated projects and their disposable resources.

Use the part `cpu` on a host with Docker and no NVIDIA GPU. It runs the
same isolated model workflows with the CPU Compose override. The inference check uses a short prompt and verifies CPU
placement and the configured context. The model download and disk
requirements apply to both modes.

```bash
loaf test cpu -v
loaf test all -gpu -browser -power-loss -v
```

The second command is the whole check of such a host that reaches the
internet.

[GPU cases](../../python-package/tests/test_docker_gpu.py)

## MCPO checks

Run the independent MCPO workflow from the checkout. It builds the test
image, downloads pinned npm fixtures, checks their authenticated OpenAPI
routes, and rehearses disconnected startup and import in disposable
Docker resources.

```bash
loaf test test_mcpo -v
```

The workflow is in the part `network`, so `loaf test network` includes it. The
definition, planner and database tests run in the baseline. [MCPO setup](../loaf/mcpo.md)

## Web search checks

Two scripts check SearXNG web search against the network. No runner starts them.
Run them while connected, from the checkout.

```bash
data/.venv/bin/python python-package/tests/web_search_live.py   # builds loaf/searxng and requests a JSON search
data/.venv/bin/python python-package/tests/web_search_e2e.py    # Open WebUI web search through SearXNG
```

## Terminal server checks

The optional [terminal server Docker checks](../loaf/terminal-server.md#acceptance-checks) are
in the part `docker` (`loaf test docker test_terminal_server`) and need Docker Engine 26+ and locally built
`loaf/open-webui:latest` and `loaf/open-terminal:latest` images from the current
checkout. Rebuild the terminal image after changes to the provisioner. The
serving case runs the scripts baked into the image and fails with a
rebuild hint when they differ from the checkout.
Use `LOAF_TEST_TERMINAL_IMAGE` to select a disposable test tag.
Run it on native Debian and Debian in WSL2 with the same local images
before and after host disconnection. The serving cases drive
Open WebUI's terminal proxy with two authorized accounts and a denied
account, exercise GCC/G++, Python, and Sphinx workflows, and repeat the
builds after a cold restart on the internal control network. The online and
offline cases have separate Docker projects and volumes and run
concurrently. Their services use one-second readiness probes. One account's
15-second command-limit test runs alongside the other account's build checks.
The live-output check releases its running command after receiving stdout
and stderr through the WebSocket. The cases need no model or GPU.

The serving cases use `http://terminal-server:8000` for saved connections
and check the default and recent entries offered in the working-directory
menu, selection before the first message, and visibility of files created by
commands.
They also check chat isolation and container removal after chat deletion.
The suite includes a Docker export and import round trip for a terminal image in a separate namespace,
the user volume with an account folder and its ownership, and an owner-only
bearer key, also with `terminals` alone.
The local APT case uses `dpkg-deb` to create a disposable repository. It checks
commands that run as a user named after the Open WebUI account and start in
`/home/chat`, that `sudo` allows only the APT tools, installation with
`sudo apt` and `sudo apt-get` including a real dependency and post-install script, the
account's folder shared by its chats, isolation from a second chat and from
another account's draft, a temporary chat that starts fresh after a restart,
packages and files of a saved chat across the restart, and container removal
after chat deletion.
The restart case changes both APT settings in Luntu's settings database while
running the terminal profile on CPU. It runs `loaf restart terminal`, opens a fresh chat
and checks its read-only mounts and ability to update package lists from the
new repository in `local` mode. A separate case checks that changing
`apt_keep_default_sources` preserves the outbound bridge and the configured
source. It uses `apt-get --print-uris update` to check which inherited
sources are active. [APT update options](https://manpages.debian.org/trixie/apt/apt-get.8.en.html)

The `host` case serves a fixture repository bound to the Docker host's bridge
address. Its chat installs a package through `host.docker.internal` and checks
that its route table has no default route. The source-refresh case also
changes the bundled provisioner and checks that Compose replaces that
service while the chat retains its container.

The serving cases select `network = isolated` and use `iproute2` on
the local Docker host to inspect the bridge. They check that the host bridge
has no IPv4 address and each workspace has no default route, IPv6 address,
or connection to the other workspace or control API. On Engine 26 and 27,
`[tests] allow_legacy_terminal_bridge = true` runs the workflows with ordinary
internal workspace bridges for comparison. Set
`ALLOW_LEGACY_TERMINAL_BRIDGE=1` for the same test-only override from the shell.

Local HTTP and WebSocket proxy tests require `aiohttp`. The local
command-timeout test requires the Open Terminal Python package pinned
in the terminal image and `httpx`. `loaf setup test-packages` installs these
versions. To test against the image's own interpreters instead, run both
groups inside the built terminal image. Its Debian Python runs the
provisioner and its Open Terminal Python runs the runner, with the
checkout mounted read-only and no network.

```bash
for test in /usr/bin/python3:ProvisionerTests /usr/local/bin/python:RunnerTests; do
    docker run --rm --pull never --network none --read-only --tmpfs /tmp \
        --user "$(id -u):$(id -g)" -e HOME=/tmp -e PYTHONDONTWRITEBYTECODE=1 \
        -e PYTHONPATH=/src/python-package/src:/src/python-package -w /src/python-package \
        --mount "type=bind,source=$PWD,target=/src,readonly" \
        --entrypoint "${test%%:*}" loaf/open-terminal:latest \
        -m unittest -v "tests.test_terminal_server.${test#*:}"
done
```

## Fast chat check with compact images

From the checkout root, run the short authenticated chat check against a
built standalone executable. It uses SmolLM2-135M-Instruct Q2_K with one
88 MB weight file and 1,024 context tokens. It checks sign-in enforcement,
model discovery, a completed reply, saved chat creation, and device
placement. Use the full [model workflow](#full-isolated-gpu-workflow) for
long-context inference and model transfer regression checks.

```bash
python3 python-package/tests/release_handoff.py data/dist/loaf --chat-only
python3 python-package/tests/release_handoff.py data/dist/loaf --chat-only --gpu
```

The fixture selects the candidate's bundled `loaf-ollama-cpu` or
`loaf-ollama-cuda13` recipe and uses upstream Open WebUI slim for SQLite
and chat. The candidate runs `loaf build` with those settings. For a
separate test deployment, select the same settings in Luntu's Configuration
page and run `loaf build`. A compatible NVIDIA host driver and container runtime
are required for the GPU check.

When the Docker builder can use a cached Ollama 0.40.26 source image, pass
its reference with `--ollama-source`. The image must contain the runtime
files for the selected recipe.

[Model and quantization](https://huggingface.co/bartowski/SmolLM2-135M-Instruct-GGUF) ·
[Ollama build selection](../loaf/configuration.md#select-an-ollama-build-recipe) ·
[Open WebUI image variants](https://docs.openwebui.com/getting-started/quick-start/#image-variants)

## Check the model example specifiers

This network test requests small public Ollama manifests for the distinct
specifiers in the packaged model INIs and checkout examples.

```bash
loaf test network -v
```

Run every part together with `all`. The model workflow then runs once on CPU
and once on GPU, each with its own model download and Compose projects. The two
runs report as the suites "Models and inference (cpu)" and "(gpu)", with a
badge each, so one `loaf test all --badges` run refreshes every badge. The part
`cpu` alone runs only the CPU workflow.

```bash
loaf test all -v
```

`loaf test --check-deps` prints each part's prerequisites without running
it: tools, the extended Python test packages, Docker and Compose, GPU access,
network reachability and local images. The GPU row names the configured
backend. For NVIDIA it needs `nvidia-smi` and GPU access; for AMD ROCm it needs
the platform's device nodes and libraries. In `loaf status`, it uses the
status probe's result instead: the AMD section's Ollama discovery. It exits
nonzero only when the baseline is incomplete. `loaf status`
includes the same readiness table.

## Browser workflow check

Run this optional part before a release. It walks the whole user workflow in a real Chromium browser: first sign-up,
chat with a terminal command and a web search, two trainings in the MS-SWIFT web UI, and `research export`, `research
keep`, the update of an exported model and `model rm`, with the resulting models checked in Open WebUI. It needs
Docker, an NVIDIA GPU for the training, internet access and the local `loaf/ollama-offline:latest` image for the GPU
check.

```bash
loaf test browser -v
loaf test browser --full -v
```

The part has two profiles. The **small** one, the default, imports the two pinned models with `loaf model import` from
`data/tests/cache/`, which its first run fills from Hugging Face and `loaf clean` removes. The **full** one (`--full`)
downloads them with `loaf download models`, as a user does; a release takes it. The [Test images](#test-images) step
builds the images of the deployment once; the workflow's own `loaf build` then takes seconds. Both run every browser
step in one Playwright container, whose image, built in the same step, stays as `loaf-workflow-browser:HASH` until
`loaf clean`; the Open WebUI session of a step is saved and reused by the next one, with the sign-in form as the
fall-back. The durations of every `loaf` command and browser step, with the milestones of each step, go to
`loaf-browser-workflow-timings.log` in the folder for kept test files (`/var/tmp` by default). On the reference host
the small profile takes about 13 minutes; about 5 of them are the first answers of a new Ollama container, whose GPU
kernels are compiled at its first load (tests 2, 3 and 6).

The suite uses a namespace and ports of its own and removes its containers, volumes and images afterwards, also after
`Ctrl-C`. After a failed step the later steps are skipped, and the test output names a folder with the browser
screenshots and the container logs.

## Power loss check

The optional part `power-loss` verifies RST-6 and the table [What a failure leaves](../loaf/transfer.md#what-a-failure-leaves)
with real resets: an import with `--replace` that adds research models and replaces the own datasets, and an export of
both. It runs them in small virtual machines (QEMU) with Docker and the checkout's loaf, cuts the power of a machine,
starts it again and checks it: the volumes hold the old or the new files and never a mix, the note of an interrupted
import is recovered, every export folder that has its final name verifies, the volume of an export is unchanged, and
the next import or export works.

```bash
loaf test power-loss -v
loaf test power-loss --full -v
```

A trial cuts the power right when the transfer reaches one of its named on-disk states, the **events**: for the import
the note appears (I1), the datasets are being set aside (I2) and are set aside (I3), half of the new model files are
unpacked (I4), the new models are complete (I5), the datasets are committed (I6), the note says complete (I7), the
first removal of the replaced data (I8) and the note's removal (I9); for the export the hidden `.loaf-backup-*` folder
appears (E1), the archive reaches half of its size (E2), the launcher copy is complete but not flushed (E3), the folder gets its final
name (E4) and the command returned (E5). A watcher in the machine follows them with inotify and resets the machine
from inside (`sysrq b`, no sync), which QEMU ends like a pulled plug. An uncut timing run of each transfer must see
every event, so a renamed state in `transfer.py` fails the check instead of dropping a phase.

| | small (default) | full (`--full`, release) |
| --- | --- | --- |
| data per folder | 3 × 1 MiB and 1 × 4 MiB | 12 × 4 MiB |
| writeback in the machine | eager: dirty pages expire after 1 s, background writeback from 1 MiB | the kernel's defaults |
| cuts | every event: import 9, export 5 | every event and `POWER_LOSS_RESETS` (default 8) time cuts per transfer, spread over its duration, from outside the machine |

One preparation serves both transfers; every trial starts from it on its own disk overlay, and the trials of both
transfers share one pool of `POWER_LOSS_JOBS` machines (default 4, fewer when the free memory holds fewer; about
1.2 GB each). The machines use the host's processor through `/dev/kvm`, which the container gets as a device without
an added capability; without it, or with `POWER_LOSS_KVM=0`, the processor is emulated and the check takes many times
longer. The machine's system disk is built once in the [Test images](#test-images) step, which needs the internet, and
kept as the Docker image `loaf-power-loss:HASH` until `loaf clean`; loaf's source reaches the machine on a second, read-only disk at each run.
The last line of the run sums it up, for example `power-loss small: import 9/9, export 5/5, 14 MiB, eager writeback,
kvm, 4 at once`; the whole output stays in `loaf-power-loss.log` in the folder for kept test files.

The small profile leaves out the moments between the events (Docker's own metadata, the inside of a gzip member, the
launcher copy), the writeback of a large working set and a reset from outside the machine; the full profile keeps
them. Neither covers a drive that loses its own write cache. `test_transfer_failures` stays the fast baseline beside
the real resets.

[Training workflow](../luntu/research.md#the-workflow-in-short)

## Check a release candidate

Run the end-to-end parts in their full profile, the one a release takes; daily runs and `--badges` take the small
profile, and the test record names the profile of each part that has one:

```bash
loaf test power-loss browser --full -v
```

Run the compact handoff against the exact standalone executable you intend
to release. The GitHub and Gitea release jobs run it before uploading
draft assets. It needs a connected Linux amd64 preparation host with a
local rootful Docker daemon and Compose. The destination is a disposable
Debian container with its own Docker Engine, an empty image and volume
store, and no external network. The outer daemon must allow the
destination container to run its nested daemon with `--privileged`.

```bash
python3 python-package/tests/release_handoff.py data/dist/loaf
```

The check copies a real export through a read-only mount. The destination
runs the bundled executable's setup, import, and CPU offline commands.
The HTTP check signs in with the imported account, reads the saved
conversation, and generates a follow-up. It then damages one blob
in the disposable destination, checks that preflight still sees the model,
and confirms that inference fails. The fixture has one chat model and the
three core images.

Use `--keep PATH` to retain the synthetic export and its test login in a
new directory on a disk-backed filesystem. The rehearsal uses gzip level 1
to reduce CPU time during export. Use `--compression LEVEL` to select a
level from 0 through 9, or `--compression 4` to exercise the release
executable's default export level.

```bash
mkdir -p exports
python3 python-package/tests/release_handoff.py data/dist/loaf \
    --keep exports/release-handoff-fixture
```

[Release workflow](../loaf/releases.md)

## README test badges

The README shows one badge per part, eight in all: Baseline, Extended, Docker,
Network, CPU workflows, GPU workflows, Browser Workflow and Power loss. Each
shows the latest recorded local date and time and the pass count of its part
and links to the environment and results. Run `loaf test all --badges` to
record a run of every part, or name the parts, such as `loaf test baseline
extended --badges`. It generates the SVGs in `docs/badges/`, adds an entry with a
group × part table to the [test run record](../records/testing.md) and updates
the README links. Use `-v` to display individual results as usual. A badge
counts whole parts: `--badges` takes part words only, without groups, test
names, runtime options, `last` or `failed`. A badge that says *not run yet*
belongs to a part that no badge run has covered.

The [GitHub Verify workflow](../../.github/workflows/verify.yml) runs
`loaf test baseline extended` on Python 3.10, 3.11 and 3.13 and smoke-tests a wheel
on each. On Python 3.13 it runs `loaf setup test-packages` first, so the
provisioner and runner tests run too, and builds the Debian package and
installs it on Debian 12 and 13 (`loaf test test_debian`). A failed check does
not skip the others: the package and wheel checks still run, and the job
fails.

A run refreshes the badge of each part that ran and leaves the others as they
are. Failures count toward the total and make the badge red. Plain `loaf test`
and `loaf test -v` report to the terminal only.

Run the baseline alone from the checkout root:

```bash
loaf test --badges
```

Name a module or class to run single end-to-end suites, whatever their part.
See the prerequisites for [Docker](#docker-configuration-and-real-shell-scripts),
[GPU](#full-isolated-gpu-workflow), [Open Terminal](#terminal-server-checks),
[catalog](#check-the-model-example-specifiers) and the
[browser workflow](#browser-workflow-check) above.

```bash
loaf test -v test_docker.ComposeContractTests test_docker.OptionalServiceContractTests \
    test_docker.BuiltImageTests test_docker.ShellHelperTests test_docker.DockerTests
loaf test -v test_docker_gpu.GpuModelWorkflowTests
loaf test -v test_docker_gpu.CpuModelWorkflowTests
loaf test -v test_terminal_server.TerminalServerDockerTests
loaf test -v test_catalog
loaf test -v test_browser_workflow
```

## Verification coverage

Docker, GPU and network checks are in optional parts. The baseline runs
without those dependencies; part words add the others for a run. Transfer
tests require Git.

| Group | Coverage |
| --- | --- |
| Launcher and package | Top-level and command help, rejected option combinations and abbreviations, model-list parsing, Compose command order, `run` with its two profiles and the pointer from the former `offline` and `online` commands, `restart` with a profile and without one, where it restarts the profile that serves and refuses when none or both serve or in a dry run, keeps CPU inference that serves and reports an unreachable Docker daemon with Docker's message, `stop` of one profile that keeps the terminal server while the other one serves, the questions to Docker under the project lock, the running services and their CPU environment as Docker reports them, the project `.env` that Compose reads only with `docker_env_enable` and that `status` then lists, foreground log following, default container removal and its only opt-out `--no-remove-containers`, `--wait-timeout 0` without a limit and refused negative values, `run` refusing `--models-file`, the note for a connected terminal network, dry runs that report a missing export or a missing standalone executable, the follow-up command that names `--namespace` only when the settings select another one and uses `loaf` in an activated virtualenv or the export folder's launcher when Debian's launcher is absent, the dry run that refuses a missing terminal key and names `setup terminal-server-key` with `--config-dir`, the pointers from the former setup options and from `link-docker-project`, `package debian` through the release build, default and verbose output, deployment links, failure handling, concurrency, shell quoting, the installed entry points and test output. |
| Bash completion | Runs the generated script in Bash for commands, subcommands, serving profiles, types, guide names, short and negative options, and positionals already selected. Checks directory and file values in both `--name value` and `--name=value` forms and the empty `--namespace=` value. Also checks per-user script discovery and ownership, `BASH_COMPLETION_USER_DIR`, and the Debian package's system script and purge. |
| Docker resources | Uses a simulated Docker daemon. Checks that `loaf docker ps` lists only the selected deployment's containers, images, volumes and networks in aligned tables, including the terminal server's chat containers and networks. Checks `--namespace`, chat containers that inherit the provisioner image's Compose labels, the confirmation prompt, `--force` and the pointer from the former `--yes`, the refusal of networks, volumes and images while containers remain, the graceful stop and removal order, a network that disappears after the listing, and that a dry run calls no Docker. Also checks the Compose labels on volumes that loaf creates. |
| Cleanup | Checks both scopes, dry-run, lock contention, symlink boundaries, the question before `--full` removes the installer cache with `--force` and without a terminal, the cached Python runtime downloads that do not protect it, and preservation of Git work, credentials and export archives. |
| Host setup | Checks APT-managed and pyenv interpreters, wheel reuse and refresh, virtualenv recovery, setup diagnostics, the refusal of source setup as root without `--allow-root`, the hint for a virtualenv owned by another user, standalone setup from a wheel installation outside a checkout, the setup parts with `all` as the default and only the named parts otherwise, the refusal of `docs` in a checkout and of `venv` outside one, the model list in effect in the selected `--config-dir`, existing model files and keys that stay until `--force` replaces them for named parts, `--force` refused without part names or with `all`, replaced settings kept as `NAME.old` in a private temporary directory and preservation of legacy export symlinks, a key only with `terminal-server-key`, the virtualenv activation hint, and the NVIDIA toolkit cache. Also checks that Docker setup is opt-in and uses only the prepared APT source when the cache is present. |
| Configuration | Checks packaged defaults and their Compose and Dockerfile fallbacks, local overrides, model file selection, INI validation including the renamed `[launcher] version`, `docker_env_enable` and `command_wait_seconds`, single-line edits that keep comments, and resolved Compose settings. Checks subagent, Pyodide and media settings in both WebUI profiles. |
| Host integrations | Checks the generated systemd unit, with its Docker dependency and stop timeout like the packaged unit and `--cpu`, and the Continue YAML with its default roles and commented capabilities, against project paths, namespace, WebUI settings and model selection. Checks that the Tether command prints installation steps and the official downloads link. Checks that the nginx and Apache templates use the selected WebUI address and port, include WebSocket directives and give placeholders for the hostname and TLS files. |
| Transfer | Uses real project files and archives with simulated Docker calls. Checks that `loaf.json` comes first and lists every member's size and hash and the launcher's, the import of every type into a new project, type and alias selection with aliases limited to the archive's types, that a release download folder is no export folder and an older folder's `SHA256SUMS` moves with it, a launcher with another hash that only warns, recompressed archives that verify and truncated ones that fail, Docker checks before the archive is read, a warning instead of a failure without NVIDIA toolkit packages, the command that resumes serving after an export, the terminal round trip with the user volume's labels and the key, the Compose labels on imported volumes, imports into the same and another namespace, config links that stay links and links outside their scope that export and import refuse, `--verify` running import's checks without temporary copies, refused populated or mislabeled target volumes before any change, `--no-terminal-server` exports that import with the terminal disabled and its saved connection removed, archived database settings applied over the seed, dry runs that report missing exports, types and checkouts, a mistyped project directory that import does not create, the cached Python runtime in `installers`, the default settings after import into a project without them, the guides that standalone setup exported giving way to an imported checkout's `docs/`, the archive and launcher hashes that export and `--verify` print, the `setup terminal-server-key` hint for a missing key, the `--cpu` hint after a CPU replay, setup and import inside an export folder that becomes the project, source imports over existing files with rollback, and the rejection of changed, older, newer and unsafe archives before any change. Also checks Modelfile replay, v1 and v2 model archives, and that the model scripts stream the store and import it without a second copy. The Docker suite merges and mirrors models into another namespace through the CLI. |
| Readiness | Checks Docker and Compose version reporting with the legacy bridge warning only for an enabled terminal server, Open Terminal image and key reporting, the `loaf build` and `loaf import images` hint for a missing image, GPU and volume probes, the hint for a missing model volume, recognition of the deployment's WebUI port, and relative Ollama v2 manifest links. |
| Open WebUI tool history | Checks the optional compatibility filter for interrupted Ollama tool turns, including provider selection, preserved tool results, and repeated requests. |
| Documentation | Checks local links, heading anchors and guide navigation. Parses Bash examples. Checks that the command reference covers every command and global flag. |
| Deployment | Checks settings layers and `system_config`, system mode and the Debian default, the collision warning, shared locks in setgid directories, the running installation's deployment files for every project, also with a Compose file or a `docker-project` link of its own, settings or a checkout as what makes a directory a project, `loaf version`, and the bundled guides that stay until `--force` replaces them, their exported links and the manual page, which names each command's options and describes every option once. |
| Debian package | With Docker, builds the `.deb` once with `scripts/build-release.sh --debian-only`, checks control fields, conffiles and files including the standalone executable, then installs, runs and purges it in parallel Debian 12 and 13 containers. The checks include the export preview with the packaged executable and, on amd64, that executable itself. The manual page passes `groff` with warnings enabled. [Package checks](../../python-package/tests/debian_package_checks.sh) |
| Release tagging | Uses temporary Git repositories to check version selection, annotated tags, previews, and tag-only pushes and retries. Requires Python 3.11 or newer. |
| Docker | Checks resolved Compose profiles, INI settings that reach Compose with exported variables winning and a project `.env` only with `docker_env_enable`, the restart policy that brings back the serving services and the terminal server but not the downloader, CPU and GPU device settings, image settings, and that each Dockerfile and build secret stays inside its build context. Tests each export and startup shell scenario, verifies container removal and the stop opt-out, and runs a two-volume archive round trip. `loaf docker rm all` removes exactly the resources of a disposable deployment and keeps the shared image. |
| CPU and GPU model workflows | Check downloaded model exports, offline Granite 4.0 H 350M inference, startup failure and recovery, explicit Modelfile replay, and model archive mirroring with the connected services running. |
| Terminal server | Checks the WebUI connection preset from the key with `webui_access`, the key secret for both WebUI services and the Compose override that adds it, credential validation, the system prompt that the terminal server answers without a container, the `run_command` description and the configured wait added to command calls without one, a running command's stdout and stderr reaching Open WebUI's command stream for the Terminal pane before the command ends, HTTP and WebSocket proxying to the chat's container, the root container policy with only the account's folder of the user volume, network access settings, a runtime APT source that replaces the image's sources and whose replaced file a chat sees on its next start without a new container, runtime scripts at one project path with a revision from the mount paths, `apt install` without `-y` or a terminal, resuming stopped containers and replacing them after a configuration change, startup reconciliation and shutdown, closing the disconnected shells of an idle container before it stops, file browsing and chat deletion, `apt` as root, development tools through Open WebUI, and export and import of the image, user volume and key. Transfer tests also cover automatic image inclusion and `--no-terminal-server`. Docker-backed workflows are in the part `docker`. |
| Browser Workflow | The [browser workflow check](#browser-workflow-check): Open WebUI chat with a terminal and web search, training in the MS-SWIFT web UI, and export, update, keep and removal of a model. |
| Model catalog | Checks that the example and default model specifiers resolve to Ollama-compatible manifests. The test fetches each distinct manifest once with up to four requests in flight. |

## Coverage limits

The CPU and GPU workflow suites use Granite 4.0 H 350M.
The compact handoff uses SmolLM2-135M-Instruct Q2_K. The shell suite
exercises export of both a model blob and a multimodal projector with a
synthetic fixture. Catalog checks
verify the model references. Hardware fits for the example profiles are
estimates. The browser workflow check signs in and trains with Qwen2.5 0.5B Instruct in Chromium, on the offline
profile only. Native Debian GPU inference, vision input, and Tether desktop installation and sign-in are outside direct test
coverage.

Docker logs can contain invalid UTF-8. Regression tests cover strict decoding
for structured data and replacement characters for diagnostic output.
