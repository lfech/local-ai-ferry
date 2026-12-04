# Live LLM research: iteration report on the consolidated to-do

Report · 4 December 2026 · branch `llm-research` (main merged, merge commit pending) ·
[To-do](llm-research-todo.md) · [Operating guide](../../research.md) · [Earlier report](done/llm-research-report.md)

The author chose the scope: section 3's contracts and acceptance gate 1, with as much of the rest as this
CPU-only host can verify, training in a throwaway worker with small models. Everything below ran on the WSL2
host (4 CPUs, 7.7 GB RAM, no GPU) with model `stories15M_MOE` F16 and llama.cpp `f5e6915c2` as Ollama 0.40.18
bundles it.

## Result

| To-do item | State |
| --- | --- |
| Capability discovery | Done: `GET /v2/capabilities`, `loaf research capabilities`. Operations count as qualified per runner build and device only after a conformance experiment passed there. |
| Adapter identity | Done: staging checks finite coefficients and the adapter type and writes an identity record per SHA-256. Runs record each adapter's identity. Conversion parity was measured in the experiment, not automated. |
| Request-scoped intervention | Done: requests name adapters by SHA-256, carry a complete scale vector, and are refused if a global scale is not 0 or cached tokens were reused. The runner generation acts as the lease. Staging is atomic, and a changed hook reloads the runner when the model is idle. |
| Training and promotion | Partly: idempotent v2 submissions, local adapter files in recipes, and rollback by restaging. Training ran in a throwaway worker. Jobs, catalog promotion and parent-digest preconditions are not built. |
| Observation provenance | Done for `new-request`: generation, build, device, adapter vector, cache policy, sampler, slots, and missing-score reasons. |
| Gate 1 serving regression | Done on CPU: `tests/test_docker_research.py` passed in 180 s. Restore into a second namespace stands in for the second host. |
| Gate 2 observability | Passed on CPU with both managed destinations, score delivery, runner metrics, ordinary chat traces, dashboard queries and the OpenLIT outage check. See [Managed telemetry](#managed-telemetry). |
| Gate 3 training | The LoRA part ran in the experiment: train, convert, stage, evaluate, roll back. SEAL did not run. |
| Gate 4 capability promotion | CPU only: latency, throughput and memory with the hook disabled, armed-idle and active. |

## Plan

1. Fix the two active issues (step 2 of the workflow).
2. Run experiments that decide the design before writing code:
   - device identification;
   - a finiteness check without NumPy;
   - adapter conversion parity against the training runtime;
   - CPU training of a small LoRA, then hot-plugging it and rolling it back.
3. Implement the contracts in the dispatcher and the controller, with unit tests first.
4. Build the gate 1 Docker case and run it once.
5. Measure the serving overhead for gate 4 on CPU.
6. Update the guides and records, then report before the test phase.

## Experiments

**Device.** The runner's command line names no device on CPU, and llama.cpp offloads by default when it can.
The shared ggml backend libraries in `/proc/PID/maps` name the device reliably: `libggml-cpu-haswell.so` here,
`libggml-cuda.so` on CUDA. The device is recorded as `cpu-haswell`. A CPU variant can change the last digits of
a margin, so qualification uses the full backend name.

**Finiteness.** The check finds all-ones exponents by translating the exponent byte of each value. It covers
F32, F16, BF16 and the F16 scales of Q8_0. The 16 MB reference adapter took 0.03 s with the standard library.
An injected NaN and −inf were found; 65504, the largest finite F16, passed.

**Conversion parity (gate 3).** The throwaway worker used `python:3.12-slim-trixie`, torch 2.11.0 CPU,
transformers 4.57.6, PEFT, and the converter and `gguf-py` of llama.cpp `f5e6915c28f1`. It computed the reference
margins in PyTorch with the Hugging Face checkpoint (F32) and the official PEFT adapter `checkpoint-500`:

| Margin | PyTorch F32 | llama.cpp F16 (serving runner) | Difference |
| --- | --- | --- | --- |
| glass base | −4.377818 | −4.378604 | 7.9e-4 |
| glass 0.5 | −0.968476 | −0.965217 | 3.3e-3 |
| glass 1.0 | +6.469151 | +6.470801 | 1.7e-3 |
| time base | +5.969032 | +5.968401 | 6.3e-4 |
| time 0.5 | +5.316602 | +5.316867 | 2.7e-4 |
| time 1.0 | +4.475114 | +4.473522 | 1.6e-3 |

Converting `checkpoint-500` with the pinned converter gave all 86 tensors byte-identical to the shipped
`moe_shakespeare15M.gguf`. Only the metadata differs: the current converter leaves out the hyperparameters and
the tokenizer. The parity tolerance for F32-to-F16 replays is therefore about 0.01 nats, not 1e-4.

**CPU training (gate 3).**

- **Training.** A LoRA with rank 8, alpha 16 on q/k/v/o: 110,592 trainable parameters, 120 steps, seed 17, a
  fixed 90/10 paragraph split of `data.txt`. It took 286 s on three CPUs, and held-out loss fell from 7.631 to
  6.720.
- **Serving.** After conversion (225 KB) the adapter went into a recipe as a local `file` and was staged next
  to the Shakespeare adapter. The running runner hot-reloaded without a container restart. Its margins differed
  from PyTorch by at most 2.4e-3 (glass +3.518104 against +3.518369 at scale 1).
- **Shakespeare check.** With both adapters loaded and the trained one at an explicit 0, `adapter-margin` gave
  exactly the reference values.
- **Rollback.** Removing the recipe from `[research] recipes` and staging again removed the adapter. The next
  run reloaded the runner with one adapter.

**Serving overhead (gate 4, CPU).** These are ordinary 200-token generations through Open WebUI's route to
Ollama, 30 per series, with high variance on this host.

| State | Median tokens/s | Runner peak RSS |
| --- | --- | --- |
| Research disabled (hook passes through) | 357, 390 | 102 MB |
| Armed idle (one rank-64 adapter at scale 0) | 358, 360 | 119 MB |
| Active (four sweeps running) | 263 | 282 MB, kept afterwards |

The armed hook costs no measurable speed. Sweeps take about a quarter of the throughput of the shared slot.
The memory growth during research requests stays until Ollama unloads the model and lies outside Ollama's
memory estimate. It needs a GPU check before research is enabled on a host with tight memory.

## Implementation

- **Dispatcher** (`research-dispatcher.py`):
  - It resolves `"adapters": {sha256: scale}` to the runner's IDs and still accepts `lora` by ID. Either way it
    requires every loaded adapter, with scales from −8 to 8.
  - It refuses a completion while a global scale is not 0 (409).
  - It forces `cache_prompt: false` and refuses an answer that reports cached tokens (502).
  - It reports each runner's `backends`.
- **Controller** (`controller.py`):
  - API v2: `GET /v2/capabilities`; `POST /v2/runs` pinned to a staged manifest's SHA-256, with
    `Idempotency-Key` (202 and replay, 409 conflict or ended generation, 422 unknown operation or digest);
    `GET /v2/runs/RUN` and cancel.
  - Conformance experiments, those with an `expected` block, record qualifications in SQLite. A required
    operation must be qualified on the run's build and device.
  - Requests are SHA-256-addressed. Runs record full provenance and missing-score reasons.
  - A runner reloads when its adapters differ from the staged hook.
- **Staging** (`client.py stage`, `gguf.py`):
  - It checks everything before writing anything, then writes atomically.
  - It checks finite coefficients and refuses activated LoRA.
  - It writes an identity record per adapter.
  - It mirrors the selected recipes, which rolls removed adapters back.
- **Launcher**: recipes may name a local `file` from `research/adapters/` instead of a URL, and
  `loaf research capabilities` is new.
- **Fixture**: `adapter-margin` carries the pinned margins with tolerance 0.01 and is the conformance fixture of
  `score.logprob/1` and `serve.lora.scale/1`.
- **Compose**: the controller, its secret, volumes and network moved from `compose.research.yml` into
  `compose.yml` under profile `research`. Before, turning `[research] enabled` off while the controller ran made
  `loaf restart offline` fail with "no such service: research-controller". The overlay now only connects the
  Ollama containers.
- **Gate 1**: `tests/test_docker_research.py`, gated by `RUN_DOCKER_TESTS=1 RUN_RESEARCH_TESTS=1`.

## Issues fixed in this iteration

- **"Failed to save recent folders".** Reproduced with a headless Chromium against Open WebUI v0.13.4. The menu
  of a new chat saves the selection through the account's draft container. When the account had
  `max_workspaces_per_account` containers, the terminal server answered 503 "This account already uses N
  terminal workspaces". Open WebUI showed only "Failed to load recent folders" and, on selection, "Failed to
  save recent folders". Before, an account at its limit could take over only containers that had been idle for
  `idle_seconds` (900 s). Now it stops its least recently used container that has no request, terminal stream
  or process right away. A container with running work still keeps its slot. Verified with a limit of 1: the
  picker saved without an error, and the parked chat resumed with its directory.
- **"Open Terminal" name.** The preset connection is named Open Terminal. Each WebUI start renames a stored
  connection that still has the earlier preset name "Terminal"; a name an administrator chose stays.

## Gate 2: telemetry collector (second session)

After your commit `3cb1808`, the same day, 12:45–13:25 CET.

**Experiment.** Langfuse 4.92 and OpenLIT 2.2.0 ran with their telemetry off, on a shared Docker network:

- Langfuse used web, worker, Postgres, ClickHouse, Redis and MinIO, with init keys for a project.
- OpenLIT used its ClickHouse, with NATS realtime signals off.
- The OpenTelemetry Collector 0.166.0 core distribution forwarded to both, each exporter with a bounded queue and
  bounded retries.

Together they took about 1 GB of RAM next to the `rx` deployment, so 7.7 GB was enough.

| Check | Result |
| --- | --- |
| Reference run through one collector | 19 spans (18 measurements and a run summary) in both. Langfuse: 18 generations, each with its `langfuse.experiment.item.id` and the margin in its output. OpenLIT: 18 spans in `otel_traces` with item ID and `loaf.research.margin`. Every margin equals the run's local value (difference 0). |
| OpenLIT killed during a run | The run completed and its local records are complete. Langfuse got all 18 items. The collector retried OpenLIT for the configured 30 s, then dropped those 19 spans and counted them as failed. A later run reached both again. |
| Langfuse web killed during a run | Same with the roles swapped; OpenLIT got all 18 items. |
| Collector stopped | The run completed. Its `telemetry.json` records the controller's delivery error; nothing else is affected. |
| Serving | Ordinary generation continued during each failure (about 80–250 tokens/s on the noisy host while sweeps ran). |
| Privileges | The collector runs as `nobody` with no capabilities. The Langfuse key is in no container configuration and no file other than its secret. |

**Implementation.**

- **`[telemetry]` settings**: `enabled`, `network`, `langfuse_endpoint`, `langfuse_key_file` (one line
  `PUBLIC:SECRET`), `openlit_endpoint`, `retry_seconds`. Inconsistent combinations are refused before Docker
  runs, for example `[research] otlp_endpoint` set at the same time.
- **Service `telemetry-collector`** in `compose.yml` (profile `research`). It starts and stops with the
  controller, and the controller reaches it on the internal `telemetry` network.
- **`compose.telemetry.yml`** joins the collector to the destinations' network and gives it the key. A collector
  left over after `[telemetry]` was turned off is removed by `loaf run research`, `stop research` and a serving
  stop or restart.
- **The collector binary** is copied by digest into `loaf/research`, so build, backup and status need no new image.
  The image grows from 120 to 305 MB.
- **`collector.py`** builds the collector configuration from the settings. It reads the key as root, then starts
  the collector as `nobody`. Traces go to both destinations, OTLP metrics to OpenLIT.
- **`loaf status`** reports, per destination, the spans sent and dropped since the collector started, and warns
  about drops. These are the delivery failures, recorded apart from the run.
- **Gate test**: `tests/test_docker_research.py` adds the collector. A working Langfuse stand-in and an OpenLIT
  stand-in that answers 503 sit on their own network. The test checks the Langfuse path and Basic header, all
  18 items, bounded attempts on the stand-in that is down, and the status warning. It passed (1 test, 573 s).
  The real Langfuse and OpenLIT are verified only by the experiment above.
- **Fix**: `loaf setup editable` now also reinstalls when `LICENSE.txt` or `THIRD_PARTY_NOTICES.txt` change.
  Before, the notice entry for the collector left stale package metadata, and `tests.test_package` failed.
- The fast suite `loaf test` passed: 485 tests, 63 skipped.

**Limits.**

- With the collector, Langfuse gets no `logprob-margin` scores. Scores need Langfuse's REST API with the
  credentials, which stay with the collector. Direct export from the controller still writes them.
- Nothing produces OTLP metrics yet, so the OpenLIT metrics route is configured but empty.
- The proposed OpenLIT dashboard panels (margin against adapter scale, held-out score per round) are not built.
- Open WebUI does not join the telemetry network, so the chat-trace example function still needs its own route.

## Managed telemetry

The managed implementation replaces the external destination setup described above. `[research] enabled`
controls the dispatcher and each `[research.<service>] enabled` controls service startup. The shipped
controller mode remains `manual`. Langfuse, OpenLIT and the collector default to `false`.

- The collector forwards experiment spans to both destinations, batches `logprob-margin` scores for Langfuse,
  and sends scraped llama.cpp metrics to OpenLIT.
- The optional Open WebUI filter sends chat spans through the same collector with message content omitted by default.
- OpenLIT imports the shipped five-panel dashboard through **Dashboards → More dashboard actions → Import layout**.
- The new archive types keep each destination's volumes and database credentials together. Restoring to a project
  with different credentials fails before applying volumes.

See the [operating guide](../../research.md#telemetry-with-langfuse-and-openlit) and the
[verification record](../../records/verification.md) for the observed checks and their scope.

## Not done
- **Training as part of loaf.** Typed jobs, isolated workers, catalog promotion with a parent-digest precondition
  and a Compose profile for training are not built. Unsloth cannot train on CPU, so the experiment used PEFT.
- **SEAL**, NNsight/vLLM replays, activation probes, MCPO interventions and circuit tracing.
- **CUDA and ROCm** qualification: there is no GPU on this host.

## Decisions for the author

1. **Specification.** Proposed additions for approval:
   - In `todo.md`, extend D2 to describe the master dispatcher switch and the three service modes. The shipped
     controller mode is `manual`.
   - In `testing.md`, document the CPU research gate, `RUN_DOCKER_TESTS=1 RUN_RESEARCH_TESTS=1`,
     `[tests] run_research_tests`, the managed destination images, and the same-host namespace restore.
   - In `architecture.md`, the research section drafted in the
     [earlier report](done/llm-research-report.md#proposed-specification-changes), plus API v2, qualification,
     identity records, mirrored staging and the controller's place in `compose.yml`.
   - In `architecture.md`, the line "an account at its limit first gives up one of its own idle containers"
     now means a container without running work, without the `idle_seconds` wait.
   - In `architecture.md`, the collector in the `research` profile, the internal telemetry and database
     networks, the loopback-default browser ports, and the separate destination archives with credentials.
2. **Next iteration.** Choose the next slice: a training profile with jobs and promotion, or GPU qualification.
   The current slice follows the author's decision to manage Langfuse and OpenLIT in loaf. Confirm the
   Redis 7.4 distribution terms before shipping a backup that includes that image.
3. **Merge commit.** Done by you in `3cb1808`.
