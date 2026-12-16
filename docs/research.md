# Model training with MS-SWIFT

[Project overview](../README.md) · [Commands](cli-help.md#research) ·
[Settings](configuration.md#settings-and-shipped-defaults)

The MS-SWIFT web UI trains and evaluates research models of the `NAMESPACE-models-research` volume; its outputs are kept in the
`ui/` folder of the `NAMESPACE-models-training` volume. Loaf adds two commands: `loaf research export` turns a
checkpoint of that folder into an Ollama chat model, and `loaf research measure` scores that model through Ollama.

## The workflow in short

| Step | Where | What to do |
| --- | --- | --- |
| Start | Terminal | `loaf run` starts the chat and every service that is `enabled = true`: terminals, web search, the MS-SWIFT web UI |
| Train | MS-SWIFT web UI, `http://localhost:3002` | Type `/models` in the model field and choose a model, type a dataset path such as `/data/train.jsonl` and press Enter, then "Begin" |
| Export | Terminal | `loaf research export --as ferry` takes the newest checkpoint |
| Chat | Open WebUI, `http://localhost:3000` | Choose `ferry:latest` |
| Update | Terminal | The same export command again |
| Keep a version | Terminal | `loaf research keep ferry v1` adds `ferry:v1` |
| Remove a version | Terminal | `loaf model rm ferry:v1` |

Set `enabled = true` in `[research.training]` and `[research.ui]` first, run `loaf build`, `loaf download models` and
`loaf research ui-account NAME`. `loaf secrets -v` shows the sign-in.

## Enable research

`[research.training] enabled = true` and `loaf build` build the `loaf/swift` worker image, which carries MS-SWIFT
and the llama.cpp converter. vLLM has no switch of its own: `[images] swift_mode` decides. `cuda` (default, about 26 GB, uses the GPUs)
builds on `vllm_image` with vLLM preinstalled; `cuda-slim` (GPU variant on a slim Python base) installs pinned vLLM wheels on
`swift_image`; `cpu` (2.6 GB) builds on `swift_image` without vLLM, for hosts without a GPU and for tests. Serving-only deployments never build it. The web UI is described [below](#the-ms-swift-web-ui).
The training volume is the `models-training` export type; the worker image belongs to the `swift` image group.
[Configuration](configuration.md#settings-and-shipped-defaults)

## Export a checkpoint

Train in the web UI, then pick a checkpoint and name its folder relative to `ui/`:

```bash
loaf research list
loaf research export --as qwen-facts                  # the newest checkpoint
loaf research export output/qwen2.5-0.5b-instruct/v0-20261212-101010/checkpoint-50 --as qwen-facts
```

`loaf research list` shows every checkpoint below `ui/` (up to six folder levels deep) with that path, LoRA, full or
why `research export` would refuse it (path, external plugins, a base model outside `/models/NAME`, tuner or missing
safetensors; that the base model is in the store, the export itself checks), the base model, the step, the last train loss and the last
[evaluation scores](#evaluate-checkpoints-while-training), and the exports made from it. The step, loss and scores
are what the web UI logged in the checkpoint's `trainer_state.json`, which every web UI account can change; an
export whose checkpoint state changed after the export is marked, since the export manifest holds its SHA-256:

```text
Checkpoints (loaf-models-training, ui/)
  output/qwen2.5-0.5b-instruct/v0-20261212-101010/checkpoint-50  LoRA  base /models/qwen2.5-0.5b-instruct  step 50  loss 0.3512  test_general_qa 0.9120  (eval_limit 20)  exported as qwen-facts
Exports (loaf-models-training, exports/)
  qwen-facts  checkpoint output/qwen2.5-0.5b-instruct/v0-20261212-101010/checkpoint-50  chat qwen-facts:latest  GGUF 3f2a9c81d0e4  served by Ollama
    measured 0.8840 on ferry-qa.jsonl (general_qa, 20 samples) at 2026-12-12T10:45:12+00:00
```

The checkpoint is LoRA or full-parameter and its `args.json` names a research model of the store, `/models/NAME` in the
web UI, as its base model. Loaf refuses a path with `..`, an absolute path, a path that leaves `ui/` and a base
model outside the store, before it changes anything. A LoRA checkpoint is merged into the base model; a full-parameter
checkpoint is converted as it is. Both become a GGUF file with the pinned llama.cpp commit. `--quantization` selects
`Q8_0` (default), `Q6_K`, `Q5_K_M`, `Q4_K_M` or `F16`; `--template` replaces the chat template of `args.json`.

The conversion runs in one disposable worker container without a network, as the image's unprivileged user, on the CPU. It
reads the research models and `ui/` read-only and writes only `exports/NAME/` of the training volume (the
tag of `NAME` follows an `@`, unless it is `latest`), which holds `model.gguf` and `export-manifest.json`. A failed
export removes its folder. The manifest records the checkpoint path and its `args.json`, the SHA-256 of every
weight, configuration and tokenizer file of the checkpoint, the base model with the SHA-256 of its `loaf-model.json`,
the quantization, the tool versions and the GGUF's SHA-256. Pickled checkpoint files (`optimizer.pt`, `*.bin`) are never
read.

Loaf then registers the GGUF as the chat model `NAME` through the offline import container, as `loaf model import`
does. The serving profile that runs stops for the import and starts again afterwards, on CPU if it served on CPU; the
research web UI keeps running. The GGUF is copied into the models volume, its SHA-256 is checked, `ollama create`
registers it, and the saved Modelfile that offline startup replays is written. Without a running serving profile, the
command prints `loaf run offline` as the next step.
`chat-import.json` next to the manifest records the chat name and the GGUF's SHA-256.

An exported model stays hidden from Open WebUI users until the administrator grants access to it. Quantization changes the
model's behavior, so [measure it through Ollama](#measure-an-exported-model-through-ollama) first. `loaf research list` shows
each export with its checkpoint, chat model, GGUF SHA-256 and whether Ollama still serves exactly that GGUF.

### Update and keep versions

An export to the same name replaces the model of the earlier export, once the new GGUF is converted. Open WebUI then
still lists one `ferry:latest`, with the access that the administrator granted, and Ollama deletes the old GGUF. An
export never replaces a kept version, a downloaded model or a model that was changed outside loaf.

```bash
loaf research export --as ferry     # ferry:latest, new or updated
loaf research keep ferry v1         # keeps the current ferry:latest as ferry:v1
loaf model rm ferry:v1              # removes it again
```

Without `keep`, the replaced version is gone. Open WebUI lists every kept version, hidden from other users until the
administrator grants access. Remove models with `loaf model rm`, not in Open WebUI: the next offline start registers a
model again whose saved definition still exists.

## The MS-SWIFT web UI

`[research.ui] enabled = true` starts the MS-SWIFT web UI (`swift web-ui`) from the worker image with the same mounts and an offline
environment; `manual` starts it with `loaf run research`, and `loaf stop research` stops it. The upstream UI has no
accounts and can start training and run arbitrary commands inside its container, so loaf never publishes it. A
sign-in gate, the `research-ui-gate` service from the same image, is the only way in, apart from a [temporary tunnel](#tensorboard) to another port of the container:

| Part | Network | Sees |
| --- | --- | --- |
| `research-ui-gate` | Published on `127.0.0.1` at `[research.ui] port` (default 3002), and the internal network to the UI | The accounts file, read-only. No volumes. |
| `research-ui` | The internal network alone, without a route out unless [`online = true`](#download-in-the-web-ui) | The research models read-only, at `/datasets` a read-only copy of every settings layer's `research/datasets/` that loaf refreshes before each start, the `ui/` folder of the training volume and the GPUs. Never the accounts file. |

`loaf research list` shows the models for the model field. At its start the UI adds each `/models/NAME` to its model
lists: type `/models` in the field and choose one. After `loaf download models`, `loaf restart research` adds the new
ones. A model whose type MS-SWIFT cannot detect is not in the lists; type its path and choose its model type.

The loaf administrator creates the accounts; nobody can register:

```bash
loaf research ui-account alice            # creates alice, or gives alice a new password, and prints it once
loaf research ui-account alice --remove   # deletes alice
loaf run research                         # refuses to start the UI without an account
```

The accounts live in `[research.ui] accounts_file`, `config/research-ui.accounts` by default, as one
`NAME:scrypt-hash` line each with owner-only permissions; loaf generates every password
and keeps it in plain text in `research-ui.accounts.passwords` beside it, readable by the owner only, which
`loaf secrets -v` shows. No container sees that file. The gate reads the file when
it starts, so `ui-account` restarts a running gate, which signs every account out, and refuses to remove the last
account while the UI runs. A session lasts 12 hours, or until `/loaf/logout`. Exports carry neither file;
create the accounts again after an import.

Other services of the host, such as Open WebUI on another port, count as the same site for browser cookies. The
gate therefore forwards no cookies to the UI, answers no request that scripts of another origin send, and forbids
framing the UI. It takes four sign-ins at a time, answers more with 429, waits a second after each failed one and logs
every sign-in with its account name. The session cookie, `loaf_research_ui_` and the namespace, is `HttpOnly` and
`SameSite=Strict`.

Every account has the same full access to one shared UI process, with no separate researcher workspaces: an
account is for operators who may run anything in the worker container, and removing it is how access ends. Reach
the UI from another machine through your own SSH tunnel to the port; do not publish it to a network.

### Train on your own data

Set a host folder in `config/config.ini`, then start the web UI again:

```ini
[research.ui]
data_dir = /path/to/my-data
```

```bash
loaf run research
```

The folder appears read-only at `/data`, without a copy, so its size does not matter. In the training tab, type the path
of a file, such as `/data/train.jsonl`, as the dataset and press Enter; several files can be added. JSON Lines, JSON, CSV
and Parquet work. One JSON line holds one example:

```json
{"messages": [{"role": "user", "content": "Question"}, {"role": "assistant", "content": "Answer"}]}
```

New files in the folder appear at once. Changing `data_dir` recreates the web UI, which stops a running training. User
1000 of the container must be able to read the files. Symbolic links that leave the folder do not work.

MS-SWIFT prepares each dataset on disk, in `ui/.cache/` of the training volume, which took about twice the size of the
data in a test. While no training runs, delete it with
`docker exec loaf-research-ui-1 rm -rf /runs/.cache`; `loaf export models-training` would otherwise save it too.

### Download in the web UI

With `[research.ui] online = true`, the web UI can download models and datasets from Hugging Face by their
`OWNER/NAME`. Changing the setting recreates the web UI.

| Download | Location |
| --- | --- |
| Models, and the raw files of datasets | `hub/` of the `loaf-models-research` volume |
| Datasets, prepared for training | `datasets/` of the `loaf-models-training` volume |

Web UI operators can run any command, so with this setting they can send data out and reach the host's network.
Downloads are not pinned or checked as those of `loaf download` are. The models that loaf imported stay read-only.

`loaf research export` refuses checkpoints of a downloaded model: add the model to
[models.ini](models.md), run `loaf download models` and train on `/models/NAME`.

### TensorBoard

"Start TensorBoard" in the UI starts it on `localhost` inside the container, on port 6006 or the next free one. Open a
tunnel to the port that the UI shows, then browse to `http://localhost:6006` on the host:

```bash
loaf publish swift 6006:6006     # HOST_PORT:CONTAINER_PORT, until Ctrl+C
```

The tunnel listens on the host's loopback only and restarts nothing, so a running training continues. It has no
sign-in: every user of the host can use it while it is open, and web UI operators decide what answers on the port.
Close it when you are done.

### Evaluate checkpoints while training

MS-SWIFT's own `swift eval` and the UI's evaluation tab cannot run offline: they import `opencompass`, which the worker
does not ship. Evaluate during training instead. In the training tab open "Extra settings" and enter the arguments in
"Other params" (the `--name value` form, without spaces inside the JSON). With `swift_mode = cpu`, set the training
precision to `float32`: the default `bfloat16` needs a GPU, and the UI then only shows "Error", the reason being in
`docker logs` of the `research-ui` container:

```text
--eval_use_evalscope true --eval_steps 50 --eval_limit 20 --eval_generation_config {"max_tokens":512,"temperature":0} --eval_dataset general_qa --eval_dataset_args {"general_qa":{"local_path":"/datasets/ferry-qa.jsonl"}}
```

The project ships two samples in `config/research/datasets/`: `ferry-facts.jsonl`, 30 chat examples to train on, and
`ferry-qa.jsonl`, the same facts as `general_qa` questions and answers to evaluate and measure with. They show whether
training took, not how well a model generalizes; evaluate real work on examples kept out of training.
`--eval_generation_config` above matches the settings of `loaf research measure` (greedy, at most 512 tokens), so both
scores of the same dataset can be compared.

Each evaluation writes EvalScope's reports below the run's `eval/` folder and logs `test_general_qa`, the first metric's
score, next to the loss; `loaf research list` shows it with the checkpoint. The UI's log view stops updating early:
press "Show running status" again to refresh it. `/datasets` holds the settings layers' `research/datasets/` files. Two EvalScope formats work
offline, with the default metrics (BLEU, Rouge and accuracy; the worker image carries NLTK's `punkt_tab`, so nothing is
downloaded):

| Dataset | One JSON line | Metrics |
| --- | --- | --- |
| `general_qa` | `{"question": "Which tool serves chat models?", "answer": "Ollama."}` (or `query`, or `messages`, with the target in `answer` or `response`) | BLEU, Rouge |
| `general_mcq` | `{"id": "1", "question": "Which tool serves chat models?", "A": "Ollama", "B": "MS-SWIFT", "answer": "A"}` (choices A to J) | accuracy |

For `general_mcq` use `--eval_dataset general_mcq`. Set `--check_model false` to stop MS-SWIFT from asking modelscope.cn for a
newer model version, which fails without a network.

### Measure an exported model through Ollama

With the web UI turned on, the internal `research-llm` network, without a route out, connects the UI and a worker to the
stock Ollama (`http://ollama-offline:11434/v1` in both serving profiles). Ollama's API has no sign-in, so web UI
operators can also manage chat models through it. After the export, measure the model that Ollama serves with the same
dataset and metrics:

```bash
loaf research measure qwen-facts --dataset ferry-qa.jsonl --limit 20
```

The command refuses unless Ollama runs, serves exactly the export's GGUF and joins `research-llm` (`[research.ui]
enabled`, then `loaf run`). A disposable read-only worker without capabilities reads the dataset read-only and writes
only `measure-<UTC time>/` into the export's folder: `measurement.json` (dataset and its SHA-256, chat model, GGUF
SHA-256, EvalScope and MS-SWIFT versions, limit, scores) and EvalScope's report. `loaf research list` shows the
latest score below the export, and the checkpoint's evaluation score in the checkpoint's line. Compare both on the
same dataset before the administrator grants access to the chat model.

## Export and import

Transfer settings and images with the research data for disconnected use. The `models-research` and
`models-training` types carry the safetensors models and the MS-SWIFT outputs. The worker image is in the `swift`
group of `images`, which the default selection leaves out. Insight types are described in [Insight](insight.md#export-and-import). [Archive types](transfer.md#select-archive-types)

Archives of the removed live research controller, with its `research` and `research-runs` types, are imported with the
release that created them. [Upgrade](upgrade.md#remove-the-research-controller)

## Acceptance check

The worker gate trains a tiny model with MS-SWIFT as the web UI does, exports its LoRA and full-parameter checkpoints with
the worker image, then answers a chat request from the exported GGUF in a disposable Ollama container. It downloads its
model once at its pinned revision, so it needs Hugging Face access once:

```bash
RUN_DOCKER_TESTS=1 RUN_CPU_TESTS=1 .venv/bin/python -m unittest discover -s python-package/tests \
    -t python-package -p 'test_docker_swift.py' -v
```

Set `[tests] run_docker_tests` and `run_cpu_tests` to `true` to include the gate in `loaf test`.
[Test suite](specification/testing.md)

## Limits

- Check each exported model against held-out prompts before use. [Research proposal](proposals/llm-research.md)
