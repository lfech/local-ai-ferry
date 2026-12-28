# Verification guide

[Project overview](../../README.md)

Run the tests in Debian or Debian in WSL2, from the project directory with the
[editable package installed in `data/.venv`](../installation.md#source-checkout).
The suite uses Python's standard `unittest` runner.
See the [verification record](../records/verification.md) for dated results.
Activate the virtualenv with `source data/.venv/bin/activate`.
The default `loaf setup` installs the packages for the terminal server API
tests; `loaf setup test-packages` refreshes them alone.

[Test packages](../installation.md#test-packages)

## Run the fast suite

```bash
loaf test
loaf test -v
loaf test -vv
```

Every test of the fast suite finishes within two seconds on the reference host.
A longer test belongs to an opt-in end-to-end group: the launcher's previews of every
workflow in a disposable project run with the Docker and Debian package
workflows (`RUN_DOCKER_TESTS=1`). Test projects use a namespace of their own
and small example data, never the host's deployment. Independent end-to-end
groups can run together with `[tests] jobs` (default `2`; set `1` for a fully
sequential run).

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

The high-level suites are the groups in
[`testgroups.py`](../../python-package/src/loaf/testgroups.py). Each holds
low-level suites, the test classes of one subject.

| Kind | Groups | Runs |
| --- | --- | --- |
| Functional | Configuration and credentials; setup, deployment and cleanup; command line; models; WebUI, Open Terminal and MCPO; Luntu and insight; archives and resources; packaging and documentation | Always, first |
| Opt-in | Research and training; model catalog; Open WebUI accounts; Docker and Debian package; terminal and web search configuration; OpenLIT accounts; MCPO; Open Terminal; model serving on CPU and on GPU; research worker; browser workflow | With their `[tests]` switch, last |

The groups run in the order of this table. In a group the fastest test runs
first, by the measured runtimes; a test that has no measurement counts with its
group's score. A test that is skipped runs last in its group, and the opt-in
groups stay last also when they are enabled. The tests of a class or module
with a fixture stay together and count with their total runtime. The steps of
the browser workflow keep their fixed order, because each one builds on the
one before.

*Research and training* needs no Docker, but takes about 50 of the 135 seconds
of all tests without it. `RUN_RESEARCH_TESTS=1` or `[tests] run_research_tests`
switches it on; the GitHub Verify workflow always runs it. Run it before a
release and after a change of Luntu's training, its runner or the data
preparation. A direct `unittest` run of one of its modules needs no switch.

Functional groups always run sequentially. End-to-end groups whose tests all
belong to classes without a class or module fixture and are not fixed-order
run concurrently, up to `[tests] jobs` workers (default `2`; `LOAF_TEST_JOBS`
overrides it), with longer estimated tests starting first. The group headings
and summaries stay separate, while the live progress shows one overall
counter for the parallel batch. Groups with a class or module fixture,
`fixed_order` classes and asyncio test cases stay sequential.

A new test module or opt-in class needs an entry in `testgroups.py`; a test of
the fast suite checks this.

## Runtime estimates

Each test group has a capability score, its rough runtime in seconds on the
reference host. It is a heuristic work score for the test, not an AI model
benchmark. The host factor is fitted through the origin from real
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

The command discovers [`python-package/tests/`](../../python-package/tests) in the
current checkout. Use `--project-dir PATH` to select another checkout. To run an
individual group from the checkout root, use standard unittest discovery.
On Python 3.12 or newer, add `--durations 10` to a direct unittest run to
report the ten slowest cases. Wall-clock time also includes fixture setup
and cleanup, such as image builds and model downloads.

```bash
data/.venv/bin/python -m unittest discover -s python-package/tests -t python-package -p 'test_package.py' -bv
```

Run documentation checks separately when editing a guide.

```bash
(cd python-package && ../data/.venv/bin/python -m unittest tests.test_documentation)
```

## Debian smoke checks

Run these checks after [starting the offline stack on Debian](../../README.md#quick-setup).
Use a login with [Docker access](../debian.md#docker-access). These commands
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

[CPU serving](../launcher.md#serve-on-cpu)

## Docker configuration and real shell scripts

Build the images while connected, then enable the Docker checks.

```bash
loaf build
RUN_DOCKER_TESTS=1 loaf test -v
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

Select one case by name from the package directory. Use `-b` with direct
`unittest` runs to buffer test output as `loaf test` does.

```bash
(cd python-package && RUN_DOCKER_TESTS=1 ../data/.venv/bin/python -m unittest -bv \
    tests.test_docker.DockerTests.test_stop_removes_container_and_preserves_its_named_volume)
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
[Model test scratch space](../configuration.md#model-test-scratch-space)
[IBM Granite GGUF weights](https://huggingface.co/ibm-granite/granite-4.0-h-350m-GGUF)

```bash
RUN_DOCKER_TESTS=1 RUN_GPU_TESTS=1 loaf test -v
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

Use `loaf test --cpu` on a host with Docker and no NVIDIA GPU. It enables
the Docker suite and runs the same isolated model workflows with the CPU
Compose override. The inference check uses a short prompt and verifies CPU
placement and the configured context. The model download and disk
requirements apply to both modes.

```bash
RUN_TERMINAL_SERVER_TESTS=1 RUN_CATALOG_TESTS=1 loaf test --cpu -v
```

[GPU cases](../../python-package/tests/test_docker_gpu.py)

## MCPO checks

Run the independent MCPO workflow from the checkout. It builds the test
image, downloads pinned npm fixtures, checks their authenticated OpenAPI
routes, and rehearses disconnected startup and import in disposable
Docker resources.

```bash
RUN_MCPO_TESTS=1 data/.venv/bin/python -m unittest discover -s python-package/tests -t python-package -p 'test_mcpo.py' -bv
```

Set `[tests] run_mcpo_tests = true` to include the same workflow in
`loaf test`. The definition, planner and database tests also run in the
baseline. [MCPO setup](../mcpo.md)

## Web search checks

Two scripts check SearXNG web search against the network. No runner starts them.
Run them while connected, from the checkout.

```bash
data/.venv/bin/python python-package/tests/web_search_live.py   # builds loaf/searxng and requests a JSON search
data/.venv/bin/python python-package/tests/web_search_e2e.py    # Open WebUI web search through SearXNG
```

## Terminal server checks

The optional [terminal server Docker checks](../terminal-server.md#acceptance-checks) use
`RUN_TERMINAL_SERVER_TESTS=1`, Docker Engine 26+, and locally built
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

When the Docker builder can use a cached Ollama 0.40.18 source image, pass
its reference with `--ollama-source`. The image must contain the runtime
files for the selected recipe.

[Model and quantization](https://huggingface.co/bartowski/SmolLM2-135M-Instruct-GGUF) ·
[Ollama build selection](../configuration.md#select-an-ollama-build-recipe) ·
[Open WebUI image variants](https://docs.openwebui.com/getting-started/quick-start/#image-variants)

## Check the model example specifiers

This network test requests small public Ollama manifests for the distinct
specifiers in the packaged model INIs and checkout examples.

```bash
RUN_CATALOG_TESTS=1 loaf test -v
```

Run all opt-in checks together. With both `RUN_CPU_TESTS` and `RUN_GPU_TESTS`,
the model workflow runs once on CPU and once on GPU, each with its own model
download and Compose projects. The two runs report as "Model serving and
transfer on CPU" and "on GPU", and both count toward the
GPU/CPU inference badge, so one `--badges` run refreshes every badge. `loaf test --cpu`
runs only the CPU workflow.

```bash
RUN_DOCKER_TESTS=1 RUN_CPU_TESTS=1 RUN_GPU_TESTS=1 RUN_TERMINAL_SERVER_TESTS=1\
RUN_CATALOG_TESTS=1 RUN_MCPO_TESTS=1 RUN_BROWSER_TESTS=1 RUN_RESEARCH_TESTS=1\
    loaf test -v
```

`loaf test --check-deps` prints each suite's prerequisites without running
it: tools, the extended Python test packages, Docker and Compose, GPU access,
network reachability and local images. The GPU row names the configured
backend. For NVIDIA it needs `nvidia-smi` and GPU access; for AMD ROCm it needs
the platform's device nodes and libraries. In `loaf status`, it uses the
status probe's result instead: the AMD section's Ollama discovery. It exits
nonzero only when the default CLI baseline is incomplete. `loaf status`
includes the same readiness table.

## Browser workflow check

Run this opt-in suite before a release. It walks the whole user workflow in a real Chromium browser: first sign-up,
chat with a terminal command and a web search, two trainings in the MS-SWIFT web UI, and `research export`, `research
keep`, the update of an exported model and `model rm`, with the resulting models checked in Open WebUI. It needs
Docker, an NVIDIA GPU for the training, internet access and the local `loaf/ollama-offline:latest` image for the GPU
check. It takes about 8 minutes with cached images.

```bash
RUN_BROWSER_TESTS=1 loaf test -v
```

Set `[tests] run_browser_tests = true` to include it in every `loaf test`. `RUN_DOCKER_TESTS` is not needed. The suite
uses a namespace and ports of its own and removes its containers, volumes and images afterwards, also after `Ctrl-C`.
After a failed step the later steps are skipped, and the test output names a folder with the browser screenshots and the container logs.

[Training workflow](../research.md#the-workflow-in-short)

## Check a release candidate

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

[Release workflow](../releases.md)

## README test badges

The README badges show the latest recorded local date and time
and pass count of six groups of suites. Each badge links to the environment and results.
Run `loaf test --badges` to record the run, generate the SVGs in `docs/badges/`,
and update the README links. Use `-v` to display individual results as usual.
The [GitHub Verify workflow](../../.github/workflows/verify.yml) runs
the baseline on Python 3.10, 3.11 and 3.13 and smoke-tests a wheel on each. On
Python 3.13 it runs `loaf setup test-packages` first, so the provisioner and runner
tests run too, and builds the Debian package and installs it on Debian 12 and
13. A failed check does not skip the others: the package and wheel checks
still run, and the job fails.

| Badge | Suites |
| --- | --- |
| CLI baseline | All functional suites, which run by default |
| GPU/CPU inference | Ollama model serving and transfer on GPU and on CPU |
| Core services | Open WebUI and Ollama: Docker and Debian package workflows, Open WebUI accounts, model catalog |
| Optional services | Open Terminal, MCPO, OpenLIT accounts, terminal and web search configuration |
| Research | Luntu's research and training without Docker, and the MS-SWIFT worker: checkpoints, exports, evaluation and the web UI sign-in |
| Browser Workflow | The [browser workflow check](#browser-workflow-check) |

Only the CLI baseline badge counts tests that run by default, so a default run leaves the others as they are. A
badge counts the test cases that executed in its latest run: with only some of its suites enabled, its total is
lower. Failures count toward the total and make the badge red. The test run record lists every suite with its own
count. Plain `loaf test` and `loaf test -v` report to the terminal only.

Run the default tests alone from the checkout root:

```bash
RUN_DOCKER_TESTS=0 RUN_GPU_TESTS=0 RUN_TERMINAL_SERVER_TESTS=0 RUN_MCPO_TESTS=0 \
    RUN_CPU_TESTS=0 RUN_CATALOG_TESTS=0 RUN_BROWSER_TESTS=0 RUN_RESEARCH_TESTS=0 loaf test --badges
```

Use the following selectors from `python-package/` to run single end-to-end
suites. See the prerequisites for [Docker](#docker-configuration-and-real-shell-scripts),
[GPU](#full-isolated-gpu-workflow), [Open Terminal](#terminal-server-checks), and
[catalog](#check-the-model-example-specifiers) above.

```bash
RUN_DOCKER_TESTS=1 ../data/.venv/bin/python -m unittest -bv \
    tests.test_docker.ComposeContractTests tests.test_docker.OptionalServiceContractTests \
    tests.test_docker.BuiltImageTests \
    tests.test_docker.ShellHelperTests tests.test_docker.DockerTests
RUN_DOCKER_TESTS=1 RUN_GPU_TESTS=1 ../data/.venv/bin/python -m unittest -bv tests.test_docker_gpu.GpuModelWorkflowTests
RUN_DOCKER_TESTS=1 RUN_CPU_TESTS=1 ../data/.venv/bin/python -m unittest -bv tests.test_docker_gpu.CpuModelWorkflowTests
RUN_TERMINAL_SERVER_TESTS=1 ../data/.venv/bin/python -m unittest -bv \
    tests.test_terminal_server.TerminalServerDockerTests
RUN_CATALOG_TESTS=1 ../data/.venv/bin/python -m unittest -bv tests.test_catalog
RUN_BROWSER_TESTS=1 ../data/.venv/bin/python -m unittest -v tests.test_browser_workflow
```

## Verification coverage

Docker, GPU and network checks are opt-in. The fast suite runs without those
dependencies. Set opt-ins for `loaf test` under `[tests]` in `cli.ini`
or override them for a run with the flags below. Transfer tests require Git.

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
| Terminal server | Checks the WebUI connection preset from the key with `webui_access`, the key secret for both WebUI services and the Compose override that adds it, credential validation, the system prompt that the terminal server answers without a container, the `run_command` description and the configured wait added to command calls without one, a running command's stdout and stderr reaching Open WebUI's command stream for the Terminal pane before the command ends, HTTP and WebSocket proxying to the chat's container, the root container policy with only the account's folder of the user volume, network access settings, a runtime APT source that replaces the image's sources and whose replaced file a chat sees on its next start without a new container, runtime scripts at one project path with a revision from the mount paths, `apt install` without `-y` or a terminal, resuming stopped containers and replacing them after a configuration change, startup reconciliation and shutdown, closing the disconnected shells of an idle container before it stops, file browsing and chat deletion, `apt` as root, development tools through Open WebUI, and export and import of the image, user volume and key. Transfer tests also cover automatic image inclusion and `--no-terminal-server`. Docker-backed workflows are opt-in. |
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
