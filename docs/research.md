# Model training with MS-SWIFT

[Project overview](../README.md) · [Commands](cli-help.md#research) ·
[Settings](configuration.md#settings-and-shipped-defaults)

Research trains LoRA adapters on the research models of the research models volume with MS-SWIFT, evaluates them,
exports them to Ollama chat models and compares the answers on Ollama. Training runs in disposable worker containers
without a network, and every output is recorded in the `NAMESPACE-research-training` volume.

## Enable research

`[research.training] enabled = true` and `loaf build` build the `loaf/swift` worker image, which carries MS-SWIFT,
and, in the CUDA variant, vLLM, plus the llama.cpp converter. `[images] swift_image` selects the variant:
`loaf-swift-cuda` (default, about 26 GB, uses the GPUs) or `loaf-swift-cpu` (2.31 GB, without vLLM, for hosts without a GPU
and for tests). Serving-only deployments never build it. Each command below runs one disposable worker container
without a network, as the image's unprivileged user. It reads the research models volume and one dataset file
read-only and writes only the `NAMESPACE-research-training` volume, which backups save as `research-training` with the
worker image. [Configuration](configuration.md#settings-and-shipped-defaults)

## Train and export with MS-SWIFT

```bash
# The shipped samples: config/research/datasets/ferry-facts.jsonl teaches five short facts, one {"messages": [...]}
# per line; ferry-prompts.jsonl asks for them.
loaf research train qwen2.5-0.5b-instruct ferry-facts --name facts-1 --epochs 8 --learning-rate 3e-4
loaf research evaluate qwen2.5-0.5b-instruct ferry-prompts --adapter facts-1 --name facts-eval
loaf research export facts-1 --as qwen-facts
loaf research compare facts-eval qwen-facts
loaf research list
```

The samples prove the workflow, not a useful model: on an RTX 4070 Ti SUPER the training takes about a minute, the
exported `qwen-facts` answers the five facts in Open WebUI exactly like MS-SWIFT did, and it has visibly lost general
ability, such as simple arithmetic. Real datasets need held-out prompts and a regression check.

Datasets and prompt files are JSONL files in the `research/datasets` folder of a settings layer. Each line holds a
`messages` list of turns with a `role` (`system`, `user`, `assistant` or `tool`) and a text `content`. A training line
ends with the assistant answer; a prompt line ends with a user turn, optionally followed by an expected answer, which
evaluation drops. `train` and `evaluate` check the file before a container starts and name the first wrong line.

The model is a folder of the research models volume, which `loaf download models` or `loaf import models` fills from a
`[models.research.NAME]` entry. A run, evaluation or export that already exists is refused, and each manifest records
the base model, the dataset or adapter and the tool versions. `export` merges the adapter into the model,
converts it to GGUF with the pinned llama.cpp commit, imports the file as the Ollama chat model after `--as` (the same
way as `loaf import models`, so serving stops during the import) and removes the merged folder. It writes
`chat-import.json` with the chat name and the GGUF's SHA-256 next to the export manifest. An existing chat model is never
replaced.

The same prompts then run on the real serving stack. `research compare` answers an evaluation's prompts with the
chat model in a disposable Ollama container without a network and writes `ollama-answers-CHAT.jsonl` and
`comparison-CHAT.json` into the evaluation folder: both answers per prompt, whether they match exactly, and the counts.
`research list` calls an export releasable once such a record exists for its chat model and GGUF. Differences are
expected between MS-SWIFT's inference and Ollama's; the record shows them instead of hiding them.

## The MS-SWIFT web UI

`[research.ui] enabled = true` starts `swift web-ui` from the worker image with the same mounts and an offline
environment; `manual` starts it with `loaf run research`, and `loaf stop research` stops it. The upstream UI has no
accounts and can start training and run arbitrary commands inside its container, so loaf never publishes it. A
sign-in gate, the `research-ui-gate` service from the same image, is the only way in:

| Part | Network | Sees |
| --- | --- | --- |
| `research-ui-gate` | Published on `127.0.0.1` at `[research.ui] port` (default 7861), and the internal network to the UI | The accounts file, read-only. No volumes. |
| `research-ui` | The internal network alone, without a route out | The research models read-only, at `/datasets` a read-only copy of every settings layer's `research/datasets/` that loaf refreshes before each start, the `ui/` folder of the training volume and the GPUs. Never the accounts file. |

The loaf administrator creates the accounts; nobody can register:

```bash
loaf research ui-account alice            # creates alice, or gives alice a new password, and prints it once
loaf research ui-account alice --remove   # deletes alice
loaf run research                         # refuses to start the UI without an account
```

The accounts live in `[research.ui] accounts_file`, `config/research-ui.accounts` by default, as one
`NAME:scrypt-hash` line each with owner-only permissions; loaf generates every password. The gate reads the file when
it starts, so `ui-account` restarts a running gate, which signs every account out, and refuses to remove the last
account while the UI runs. A session lasts 12 hours, or until `/loaf/logout`. Backups do not carry the accounts file;
create the accounts again after a restore.

Other services of the host, such as Open WebUI on another port, count as the same site for browser cookies. The
gate therefore forwards no cookies to the UI, answers no request that scripts of another origin send, and forbids
framing the UI. It takes four sign-ins at a time, answers more with 429, waits a second after each failed one and logs
every sign-in with its account name. The session cookie, `loaf_research_ui_` and the namespace, is `HttpOnly` and
`SameSite=Strict`.

Every account has the same full access to one shared UI process, with no separate researcher workspaces: an
account is for operators who may run anything in the worker container, and removing it is how access ends. Reach
the UI from another machine through your own SSH tunnel to the port; do not publish it to a network.

## Backups

Transfer settings and images with the research data for disconnected use. The `research-models` and
`research-training` types carry the safetensors models and the MS-SWIFT outputs; the worker image travels with the
`images` type. Insight types are described in [Insight](insight.md#backups). [Archive types](transfer.md#select-archive-types)

Archives of the removed live research controller, with its `research` and `research-runs` types, are restored with the
release that created them. [Upgrade](upgrade.md#remove-the-research-controller)

## Acceptance check

The worker gate trains, evaluates and exports a tiny model with the worker image, then answers a chat request from the
exported GGUF in a disposable Ollama container. It downloads its model once at its pinned revision, so it needs
Hugging Face access once:

```bash
RUN_DOCKER_TESTS=1 RUN_CPU_TESTS=1 .venv/bin/python -m unittest discover -s python-package/tests \
    -t python-package -p 'test_docker_swift.py' -v
```

Add `RUN_GPU_TESTS=1` for the vLLM case on NVIDIA. Set `[tests] run_docker_tests` and `run_cpu_tests` to `true` to
include the gate in `loaf test`. [Test suite](specification/testing.md)

## Limits

- The shipped samples only prove the workflow; check each exported model against held-out prompts before use.
- Differences between MS-SWIFT and Ollama answers are recorded, not corrected. [Research proposal](proposals/llm-research.md)
