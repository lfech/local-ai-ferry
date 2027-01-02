# Model training with Luntu and MS-SWIFT

[Project overview](../../README.md) · [Commands](../loaf/cli-help.md#research) ·
[Settings](../loaf/configuration.md#settings-and-shipped-defaults)

Luntu, the research web UI, trains research models of the `NAMESPACE-models-research` volume with MS-SWIFT. Its datasets,
runs and state live in three volumes of their own ([Storage](#storage)). Loaf adds
`loaf research export` to turn a checkpoint of that folder into an Ollama chat model, `loaf research measure` to
score a served chat model through Ollama, `loaf research list` to show the checkpoints and exports, `loaf research keep`
to keep a version and `loaf research api` to call Luntu's signed workspace API for the other project, dataset, run and
evaluation operations. Researchers train and release models in Luntu; its Release step starts the same export as a
typed job. MS-SWIFT is used only as a command-line tool inside the worker image.

## The workflow in short

| Step | Where | What to do |
| --- | --- | --- |
| Start | Terminal | `loaf run` starts Luntu, which always runs; `loaf run chat` adds Ollama and Open WebUI |
| Train | Luntu, `http://localhost:3002/luntu/` | Create a project, add a dataset and start a training step; see [Luntu](#luntu-the-research-web-ui) |
| Export | Luntu or terminal | In Luntu's Release stage enter a model name (and optional quantization/template) and press Export, or run `loaf research export --as ferry` for the newest checkpoint |
| Chat | Open WebUI, `http://localhost:3000` | Choose `ferry:latest` |
| Update | Luntu or terminal | The same export again |
| Measure | Luntu or terminal | In Publish to Chat press Measure on an export, or run `loaf research measure ferry --dataset qa.jsonl` |
| Keep a version | Luntu or terminal | In Publish to Chat press Keep version, or run `loaf research keep ferry v1` |
| Remove a version | Terminal | `loaf model rm ferry:v1` |

The shipped `luntu.ini` seed turns every optional service off. Set
`[luntu] enabled = true` in Luntu's Configuration page, then run
`loaf build` and `loaf download models`. Other services are enabled the same
way ([configuration](../loaf/configuration.md#project-configuration)). The first
`loaf run` creates the account `admin`; `loaf secrets -v` shows the sign-in,
and `loaf research ui-account NAME` adds more.

## Enable research

`[luntu] enabled = true` and `loaf build` build the `loaf/swift` worker image, which carries MS-SWIFT
and the llama.cpp converter; its GPU variants also carry Liger-Kernel 0.8.7, whose fused RMSNorm, RoPE and SwiGLU
kernels Lotse uses by default ([Lotse](#lotse)). `loaf/luntu`, Luntu's image, is always built. vLLM has no switch of its own: `[images] swift_mode` decides. `cuda-slim` (default, 9.3 GB, uses the GPUs)
installs pinned vLLM wheels on `swift_image`; `cuda` (26.8 GB) builds on the complete `vllm_image`; `cpu` (2.6 GB) builds on `swift_image` without vLLM, for hosts without a GPU and for tests. Serving-only deployments never build it.
Every variant that you build stays until you delete it. Luntu's Images page lists the variants with their sizes, switches
between them and deletes them one by one; a switch to a built variant needs no build and no internet. Luntu is described [below](#luntu-the-research-web-ui).
The training volume is the `models-training` export type; the worker image belongs to the `swift` image group.
[Configuration](../loaf/configuration.md#settings-and-shipped-defaults)

## Export a checkpoint

Train in Luntu, then pick a checkpoint and name its folder relative to `ui/`; the Release stage of a project starts
the same export as a typed job. Luntu's runs are below `luntu/ACCOUNT/PROJECT/RUN/`:

```bash
loaf research list
loaf research export --as qwen-facts                                          # the newest checkpoint
loaf research export luntu/alice/p1/r7/checkpoint-50 --as qwen-facts
```

`loaf research list` shows every checkpoint below `ui/` (up to six folder levels deep) with that path, LoRA, full or
why `research export` would refuse it (path, external plugins, a base model outside `/models/NAME` and `/models/hub/NAME`, tuner or missing
safetensors; that the base model is in the store, the export itself checks), the base model, the step, the last train loss and the last
[evaluation scores](#evaluation), and the exports made from it. The step, loss and scores
are what the training logged in the checkpoint's `trainer_state.json`, which the `ui/` folder can change; an
export whose checkpoint state changed after the export is marked, since the export manifest holds its SHA-256:

```text
Checkpoints (loaf-models-training, ui/)
  luntu/alice/p1/r7/checkpoint-50  LoRA  base /models/qwen2.5-0.5b-instruct  step 50  loss 0.3512  test_general_qa 0.9120  (eval_limit 20)  exported as qwen-facts
Exports (loaf-models-training, exports/)
  qwen-facts  checkpoint luntu/alice/p1/r7/checkpoint-50  chat qwen-facts:latest  GGUF 3f2a9c81d0e4  served by Ollama
    measured 0.8840 on ferry-qa.jsonl (general_qa, 20 samples) at 2026-12-12T10:45:12+00:00
```

The checkpoint is LoRA or full-parameter and its `args.json` names a research model of the store, `/models/NAME` or the
download `/models/hub/NAME`, as its base model. Loaf refuses a path with `..`, an absolute path, a path that leaves `ui/` and a base
model outside the store, before it changes anything. A LoRA checkpoint is merged into the base model; a full-parameter
checkpoint is converted as it is. Both become a GGUF file with the pinned llama.cpp commit. `--quantization` selects
`Q8_0` (default), `Q6_K`, `Q5_K_M`, `Q4_K_M` or `F16`; `--template` replaces the chat template of `args.json`.

The conversion runs in one disposable worker container without a network, as the image's unprivileged user, on the CPU. It
reads the research models and `ui/` read-only and mounts only its own folder `exports/.pending-NAME` of the training
volume (the tag of `NAME` follows an `@`, unless it is `latest`), which loaf creates empty and which holds `model.gguf` and
`export-manifest.json`; the folder takes the name `NAME` once registration has succeeded. The command holds the project lock
from the conversion worker through registration, so that a concurrent `loaf export models-training` never saves a half-written GGUF.
The worker's output is kept and its last lines are shown when it fails; `-v` streams it. A failed worker leaves nothing
behind: loaf removes stale `.pending-` folders before the next export. When only the registration failed, the finished GGUF stays,
and the same `loaf research export` again (same checkpoint and quantization, no `--template`) registers it without converting
again. The manifest records the checkpoint path and its `args.json`, the SHA-256 of every
weight, configuration and tokenizer file of the checkpoint, the base model with the SHA-256 of its `loaf-model.json` (`loaf-download.json` for a download),
the quantization, the tool versions and the GGUF's SHA-256. Pickled checkpoint files (`optimizer.pt`, `*.bin`) are never
read.

A disposable registration worker then joins the internal `research-llm` network. It mounts its own pending export folder
writable and the exports history read-only, and registers the GGUF as the chat model `NAME` through the running
Ollama's HTTP API (`/api/blobs/sha256:...`, `/api/create`) while chat serving keeps running: no service stops or
restarts. Ollama stores the GGUF in the models volume and verifies its SHA-256; the model persists in the model store
across restarts. `loaf research export` and Luntu's export job use the same path. Both need a running Ollama;
otherwise loaf asks you to start one with `loaf run ollama` or `loaf run chat`. `chat-import.json` next to the manifest records the chat name,
the GGUF's SHA-256 and `ollama_digest`, the digest that Ollama's HTTP API (`/api/tags`) lists for the model. While
Ollama does not run, loaf reads the same manifest digest from the model volume, preferring Ollama's current
`manifests-v2/` links over the legacy `manifests/` downgrade anchors.

Open WebUI shows the new model to its administrator, who grants access to users; until then it stays hidden from them.
Quantization changes the model's behavior, so [measure it through Ollama](#measure-an-exported-model-through-ollama)
first. `loaf research list` shows each export with its checkpoint, chat model, GGUF SHA-256 and whether Ollama still
serves exactly that GGUF.

### Update and keep versions

An export to the same name replaces the model of the earlier export, once the new GGUF is converted. Luntu's Release
step checks the name in Ollama before it starts: a new name exports right away, a name created by the last export of
that same name offers "Replace and export", and a kept version (EXP-9) or a model from another source asks for another
name. The Release form and the Publish to Chat form for a training checkpoint also let you choose the GGUF
quantization and an optional MS-SWIFT chat template; they pass the same `quantization` and `template` options as
`loaf research export`. Exporting a research model directly from Publish to Chat offers quantization only: a
chat-template override applies to training checkpoints. Open WebUI then still lists one `ferry:latest`, with the
access that the administrator granted, and Ollama replaces the old GGUF. An export never replaces a kept version, a downloaded model or a model that was changed outside
loaf.

```bash
loaf research export --as ferry     # ferry:latest, new or updated
loaf research keep ferry v1         # keeps the current ferry:latest as ferry:v1
loaf model rm ferry:v1              # removes it again
```

Without `keep`, the replaced version is gone. In Publish to Chat a running export shows its latest measurement and
the Keep version action, which asks for a version name and runs the same typed `model.keep` command as
`loaf research keep`. Open WebUI lists every kept version, hidden from other users until the
administrator grants access. Remove models with `loaf model rm`, not in Open WebUI: the next offline start registers a
model again whose saved definition still exists.

## Luntu, the research web UI

Luntu stands for **Loaf Unified Training UI**.

Luntu runs from the first `loaf run` on. `loaf stop luntu` stops it together with its job runner, and so does Stop on Luntu's row of the Overview, after a confirmation that names the host command that starts it again (`loaf … run luntu`); a running training goes on without Luntu, and waiting and queued trainings stay. The next start of Luntu takes them over in their order, and you can cancel them there. Other queued jobs, such as downloads, are lost; start them again. The Activity page lists each command with a short description and opens its full request, Docker commands and output in a popup; the Images page's More info lists the untagged images and build cache that cleaning removes, with the disk space it frees, shared layers counted once. Luntu is the researchers' UI: they sign in, keep projects, upload datasets, start training
steps, follow the runs and release a checkpoint. It runs no commands. It has no route out and no Docker socket. Its
runner, `luntu-runner`, is the only research service that reaches Docker, and only through its own socket proxy,
`luntu-runner-proxy`; it starts only typed jobs from fixed templates: a `train-pt` or `train-sft` job for the training workers, a `download` job for a download worker (see
[Downloads](#downloads)), a `prepare` job for the data-preparation worker with `[luntu] prepare = true` (see
[Prepare a source folder](#prepare-a-source-folder)) and an `export` job for the networkless conversion and the
registration worker on `research-llm` (see [Export a checkpoint](#export-a-checkpoint)).

| Part | Network | Sees |
| --- | --- | --- |
| `luntu-gate` | Published on `127.0.0.1` at `[luntu] port` (default 3002), and the internal network to Luntu | Its secrets and sessions in folders of their own. |
| `luntu-ui` (Luntu) | The internal network to the gate and the network to the runner, without a route out | The research models read-only, the `/sources` folder read-only, and its three volumes ([Storage](#storage)). Never the accounts or the settings database. |
| `luntu-runner` | Its own network to Luntu | Its key and actor key, the state volume read-only, the GPUs, and the socket of its Docker proxy. It runs as Luntu's user without capabilities. It starts the training, download, prepare and export workers; the export registration worker joins `research-llm` to reach Ollama; it knows the host path of the sources folder only with `prepare`. |
| `luntu-runner-proxy` | None | The host's Docker socket, and its own socket in a volume that only the runner mounts. It forwards only the Docker calls of the runner (worker images, its own workers, create, start, wait, stop, logs, remove) and refuses, with 403 in the runner's log and its own, any container outside the worker template: privileged, a host namespace, a capability, a device other than the GPU, a volume of another deployment or a write outside the template's folders, missing or larger limits (memory, CPUs, processes, memory scratch space), a bind other than one real subfolder of the sources folder read-only (it sees that folder read-only and refuses links), root, another image; it lists only this deployment's workers. Only the image's own rename and promotion scripts may write the whole models volume. It fails closed. |
| `luntu-guard` | Its own network to Luntu and the gate | The settings database, its three keys, the project, settings and backup folders, and the socket of its Docker proxy. |
| `luntu-guard-proxy` | None | The host's Docker socket, the guard's folders read-only to refuse links out of them, and its own socket in a volume that only the guard mounts. It allows only this deployment's containers, images, volumes and networks. |

The guard's proxy takes its folders and storage settings from the last start on the host. After you change
`[luntu] sources_dir`, `[transfer] backup_dir` or `[open_terminal] volume_driver` or `volume_options`, run
`loaf run luntu` on the host once. Until then, Luntu's commands that need the new value fail with this hint. Luntu never
starts the terminal server with an APT path outside the project: run `loaf run terminal` on the host.

### Storage

Volume names carry the deployment prefix `loaf[-NAME]-`.

| Storage | Holds | Archive type |
| --- | --- | --- |
| Host folder `[luntu] sources_dir` | Your dataset sources, one subfolder each, in any format; Luntu reads them at `/sources`, read-only. Training workers never mount it; a prepare worker mounts one subfolder, read-only. | None: it is your data |
| `models-research` | The research models of `loaf model`, and `hub/` of the model downloads | `models-research` |
| `research-datasets` | The processed datasets, each a folder with `dataset.json`: `accounts/ACCOUNT/ID/` (uploads, imports and prepared sources) and `hub/` (dataset downloads). Luntu mounts it at `/datasets`. | `datasets-own`, `datasets-hub` |
| `models-training` | Training outputs only: `ui/luntu/ACCOUNT/PROJECT/RUN/` (checkpoints, `train.log`, `manifest.json`) and the exports | `models-training` |
| `luntu` | Luntu's ledger of projects, dataset and run records, and its preferences | `projects`, `accounts` |

A training job reads datasets only from `research-datasets`: a source chosen in `/sources` is first imported or prepared, with its
SHA-256, so every run trains on a frozen copy. Deleting a project never deletes datasets or runs that other projects
use. Each volume restores alone; Luntu marks a dataset, run or model whose files are missing as `missing`.

The models of `loaf research list` are the research models of the store. Luntu lists them in the model choice of each
training step, under "Research models". After `loaf download models`, `loaf restart luntu` adds the new ones.

### Accounts

The loaf administrator creates the accounts; nobody can register. The first `loaf run` creates
`admin` and prints its password:

```bash
loaf research ui-account alice            # creates alice, or gives alice a new password, and prints it once
loaf research ui-account alice --remove   # deletes alice
```

Without a name, the command lists the accounts. It also changes an account's role or name and blocks or unblocks it;
these changes keep the password. [Options](../loaf/cli-help.md#research) `loaf activity` lists sign-ins and account changes
together with the changes to the deployment, as Luntu's Activity page does. [Activity](../loaf/cli-help.md#activity)

The accounts live in the settings database of Luntu's volume with a name, permissions and a scrypt hash. loaf generates
every password and shows it once; only the first password of `admin` is stored, and `loaf secrets -v` shows it until
the account changes it. Passwords have 12 to 256 characters and at least three of lower-case letters, upper-case
letters, digits and symbols. A new password signs the account out. A session lasts 12 hours, or until `/luntu/logout`.
Exports carry no password or hash. An import never changes an existing administrator and merges the other accounts; new
ones wait blocked for a password. [Rules](../loaf/transfer.md#accounts-in-an-import)

Luntu also asks the administrator to write the password of `admin` down and to enter it once more, which encrypts the
deployment's other secrets with it. From then on that account's password opens them; replacing it without the old one
ends the encryption until it is confirmed again. [Encrypt the secrets](../loaf/configuration.md#encrypt-the-secrets)

Other services of the host, such as Open WebUI on another port, count as the same site for browser cookies. Luntu is
served below `/luntu/` so the gate's session cookie, scoped to that path, is not sent to the other local services; the
gate forwards no cookies to Luntu, answers no request that scripts of another origin send, and forbids framing Luntu.
It takes four sign-ins at a time, answers more with 429, waits a second after each failed one, locks an account for a
minute after five failures before the guard sees another attempt, and logs every sign-in with its account name. The
session cookie, `loaf_research_ui_` and the namespace, is `HttpOnly`, `SameSite=Strict` and scoped to `/luntu`.

Every forwarded request carries a gate-signed actor token (`X-Loaf-Actor`) with the account id and its current
permissions. The command guard and the runner verify it with the `luntu-actor-key` secret, which Luntu itself never
receives, so the guard and runner keys alone do not let a compromised web app act as another account. Commands, failed
and successful sign-ins, password changes and account changes are recorded in the guard's audit trail
(`GET /system/audit`, requiring `s.view`); secrets and password values are never recorded. A failed sign-in whose
typed name matches no account shows that name only to `admin` and to `loaf activity` on the host; every other account
sees it redacted, because a password typed into the name field would show there. Host-file staging and backup
inspection are confined to the configured `sources_dir` and backup folder, and accept no other host path.

Each account sees only its own projects, datasets, runs and checkpoints. "See all research" (`r.all`) lists those of
every account as well, read only and marked with their owner; "Change all research" (`r.all.write`, needs `r.all`) also
lets the account add notes, rename, delete, cancel, repeat and resume them and start steps in another account's
training. Such a change acts for the owner: new runs and datasets belong to the owner, Activity records the account
and the owner, and each action still needs its own permission, such as "Start jobs" to start or repeat a training.
Reach Luntu from another machine through your own
SSH tunnel to the port; do not publish it to a network.

### Projects and the workflow

From the host, `loaf research jobs` lists an account's jobs, `loaf research wait ID` waits for one and exits with its
result, and `loaf research cancel ID` cancels one, so that a script can follow a job that it started.
[Commands](../loaf/cli-help.md#research)

The workspace API (`/api/projects`, `/api/datasets`, `/api/runs`, `/api/checkpoints`, `/api/sources`, `/api/presets`)
is available to scripts through `loaf research api METHOD PATH [JSON]` on the host, signed for a Luntu account. The
CLI release commands (`research list`, `export`, `measure`, `keep`) cover the release workflow; `research api` reaches
the other project, dataset, source, run, checkpoint, evaluation and preset operations with the account's permissions.
For example:

```bash
loaf research api GET /api/projects
loaf research api POST /api/projects '{"name": "my-training"}'
loaf research api POST /api/datasets --field name=qa --field project=PROJECT --file file=qa.jsonl
loaf research api POST /api/runs/ID/cancel '{}'
```

### Find your way in Luntu

Every page reads from top to bottom: its title, what runs at the moment, what you can do there, and below that the list of
what exists. Long lists show one page at a time with a search above them; the search takes parts of several words
(`recipes 06`), and *Rows* below the list shows more at once. A section with an arrow beside its title folds, and stays
folded in this browser.

The sidebar has a Training section, a Resources section with Datasets, Models (the same page as System → Models), Checkpoints,
Presets and Jobs, and a Publish section with Evaluation and Publish to Chat. With up to eight trainings the Training section lists
all of them. With more it lists those at work, the ones that you opened last and the newest ones; the field *Find a training*
finds the others by name. New project adds a training (configuration keys keep `project`), and *All trainings* opens a table
of all trainings with their stage and next task. A blue dot marks a training with running or waiting jobs, and Jobs shows
how many there are; Activity in the System section does the same for the commands. *At work now* on Overview, Trainings and
Jobs lists the jobs with their progress.

The button beside the Luntu logo hides the sidebar and the menu button brings it back; the About section starts folded at
every start, unless one of its pages is open; a window of 800 px or less hides the sidebar by itself and opens it over the
page. The sidebar resizes with the mouse. A training is renamed in its title or in its menu in the sidebar, which can also
delete it (the menu closes on an outside click).

There are three ways to the built-in documentation:

- **The Help tool**: press **?** at the top right, then click anything on the page. Luntu explains that button, field or
  section, also when it is switched off, and that click starts, changes and deletes nothing. The keys `?` and `F1` do the
  same (`F1` also inside a field and in a dialog), Enter explains the element that has the focus, and Escape ends the tool.
  In the Advanced drawer it shows the whole description of a setting.
- **The small i** beside a title or a field explains that part directly.
- **About → Guide** holds all explanations with a search, the way from data to a chat model, and a table of common goals
  with the page for each.

### Trainings and their stages

A training has four stages, shown in its stepper: Data, Train, Evaluate and Release; the line below the stepper says how the
open stage stands. Every stage can be done individually and every finished, failed or cancelled step can be repeated. Drag a
planned training step by its grip to reorder the steps: the others make room while you drag, Escape cancels, and the arrow
keys do the same on the focused grip. With more than five steps the Train stage shows the last three and those at work;
*Show earlier steps* shows the others. The previous output stays visible until the next try runs, and rerunning a stage
clears the output shown by the following stages while keeping the generated resources. Deleting a training removes only its
record; its datasets, run folders, checkpoints, exports and models stay; a deleted training or run is remembered so the
volume re-index does not restore it.

Datasets starts with *Add data*: upload a file or archive, download from Hugging Face, or generate examples with a model.
Below it are the files that wait for an import or a preparation, and then the datasets. The Data stage of a training has the
same order and lists the datasets of that training before the others.

Jobs shows each job's type (Training, Prepare, Download, Research model or Export) and can filter and sort by type, name,
training and status; training jobs show an ETA beside the progress bar. *Jobs* in the title of a training opens the page
with only the jobs of that training.

Publish to Chat has three numbered parts:

1. **Choose a source**: the research models of Luntu with pencil rename and red trash-can delete actions (the delete runs
   loaf's typed command, as System → Models does, and needs the permission to rename and delete models); the checkpoints,
   grouped under a row per training that links to the training and unfolds its checkpoints; and a folded form that creates a
   research model from a training checkpoint. *Publish* beside a model or checkpoint fills in the export form.
2. **Export it**: select a training and then its checkpoint, or a research model. The jobs of the form are below it.
3. **Chat models** (Open WebUI) with their family, parameters, quantization and digest. Each shows its matched export facts
   and latest measurement, a Keep version action for kept/fixed versions, and a Measure action for served exports with its
   dataset, type and limit; exports whose chat model is not served are listed below the table.

The page can rename research models and rename or delete Ollama models; both export flows use the same export job path as a
training export. A training export follows the account of its checkpoint and is visible and manageable only by that account
(or an administrator); `r.all` sees every export read-only. Recent direct research-model exports carry no project or run
data and are shared by accounts with `r.publish` or `r.run`. Keep version and Measure require ownership (or administrator)
and a served export.

Models are downloaded from Hugging Face on System → Models.

### System pages

System pages cover the remaining host controls without the terminal: **Overview → Serving device** switches Ollama
between GPU and CPU (or shows when Configuration forces CPU) and **Clean up** removes stopped Compose service
containers and unused Compose networks while keeping terminal chats, their files, active/worker jobs and reserved
research networks;
**Overview** and **Images** show a card while a service that is switched on has no image. Its one button is the next step:
*Go online*, *Build images*, *Start all services*. A service without an image has *Build image* in place of *Start*.
While loaf is offline no image can be built: the card says so, and the build, upgrade and rebuild buttons are off.
**Images** has per-row Upgrade plus No cache and Use configured APT sources (Open Terminal) build flags, and a short *New pin* line under a base that a loaf upgrade pinned anew ([new image versions](../loaf/configuration.md#new-image-versions-after-an-upgrade)); **Models** has
a folded *Local model file or folder* section that imports from the project folder and exports to a new or empty folder below
`data/model-exports`; **Exports** Info refreshes through the inspect path and offers Verify between Close and Restore.

### Checkpoints and evaluation

Checkpoints can be deleted from every list that shows them: Publish to Chat and the Checkpoints page, the training's
Evaluate stage and a run's checkpoint table. Creating a research model runs a typed `promote` job that merges a LoRA
checkpoint into its base model or copies a full-parameter checkpoint into a hidden staging folder and publishes it as
`/models/NAME` with a verified `loaf-model.json`; existing models are never overwritten, and the promoted model can be
used as a training base or exported.

Checkpoints has a row per training run with its date, model and datasets and a summary; it unfolds a chart of the train and
eval loss over the checkpoints and a table of them. The table shows epoch, losses and scores; *All values* adds the learning
rate, the evaluation data source and the other statistics. The Evaluate stage of a training shows the same for all its steps:
with more than eight checkpoints it starts with the best one of each step, and *All* lists every one.

Evaluation is its own page: a form for
evaluating a research/generated model against a selectable base research model comes first, and below it a row per training
run names its best result, offers the evaluation form of its checkpoints and unfolds the results. Results are ranked per
dataset, because only scores on the same data with the same limit compare. Each line has the score as a bar, a mark for the
base model and the difference; it unfolds every metric of the evaluation, and *Show all* lists more than the first five.
*Results by dataset* ranks the checkpoints of all training runs together, and a filter lists the runs with results or those
not evaluated yet. *By training* shows only the steps of one training in their order. Its final comparison puts all steps side
by side on each dataset: every step with its best checkpoint, the difference to the model that the training started from and to
the step before. A step without a score on that data is named there, and *Evaluate* opens its form with the same data and
limit. An evaluation of [several datasets](#many-small-datasets) counts there as one, and unfolds to the scores on each.
Each evaluation can use one or more PT (`text`) or SFT (`messages`,
`text-label` or
`query-response`) JSONL datasets or pasted `question | reference answer` prompts; SFT rows are normalized to
question/answer and scored with EvalScope (BLEU/Rouge), while PT rows are scored by mean token loss and perplexity in
the worker. The evaluation worker converts and registers temporary Ollama models on `research-llm` for EvalScope,
records each score and the difference, and removes the temporary models. The training's own Evaluate stage keeps the
simple training-time view with its checkpoint table. The Repeat button re-runs the source training step.

Unknown pages and gate failures show a funny HTML error page in the Luntu style. Publish to Chat shows skeleton placeholders
while Ollama models load, and the footer of the sidebar shows GPU utilization and host CPU usage. A click on it opens System
resources with the CPU, the host memory, the utilization and memory of each GPU, and the running and queued jobs, and sets how often this browser updates them (2 to 60 seconds; the GPUs are checked at most
every 5 seconds, because each check starts a container). A pencil renames and a red trash can deletes on
every page. The account menu closes on an outside click. The theme is System, Light or Dark.

The About section of the sidebar has three pages. Guide is described above. Dataset file support lists the JSONL row formats
with an example each and every file type that Prepare reads. Licenses shows the full license of loaf and an overview of the third-party components
with a link to each license; [`THIRD_PARTY_NOTICES.txt`](../../THIRD_PARTY_NOTICES.txt) is the full inventory.

### Datasets

Luntu reads these kinds of dataset:

- uploads of the account, which the Datasets page and the Data stage take as JSON Lines (`.jsonl`) and validate before the
  upload is used;
- uploaded archives (`.tar`, `.tar.gz` or `.tgz`, up to 1 GiB packed and unpacked) of files that are not prepared yet: the
  same form unpacks them into `uploads/` of the `research-datasets` volume as a dataset source, which every account that may
  open Research can then import or prepare. Links and paths outside the archive are refused, and the archive is not kept.
  The red trash can of such a source deletes its folder (not while it is being prepared); datasets already imported or
  prepared from it stay, and folders of `sources_dir` are never deleted;
- the subfolders of `[luntu] sources_dir`, listed read-only from `/sources` as dataset sources: one folder of JSONL
  files is imported as one dataset, any other folder is prepared into one (see below); a JSONL file directly in the
  folder is imported as it is;
- the datasets that a download brought in (see [Downloads](#downloads)). They are shared by every account; the red trash
  can of one deletes the whole download (its repository folder in `hub/` with every file in it) after a question that
  lists its dataset files. It needs the permission *Rename and delete models* (`m.edit`), as deleting a downloaded model
  does, and is refused (409, naming the job) while a waiting, queued or running job of any account uses a file of it.
  Luntu then hands the delete to the command guard as the typed command `dataset.delete`: the guard checks the
  permission and the name again (one plain entry directly in `hub/`, not hidden, not a link), hides the entry under a
  dot name and removes it in a disposable helper container on the `research-datasets` volume, and Activity lists the
  delete with the account, the download and its result.
  The JSONL files of `sources_dir` stay read-only: Luntu mounts the host folder read-only, so change them on the host.

Each subfolder of `sources_dir` is one dataset source. The default is `data/datasets` below the project (below
`/var/lib/loaf` as `datasets` in the system deployment); loaf creates it when Luntu starts. Put a folder per dataset into
it, or point `sources_dir` elsewhere in Luntu's Configuration page:

```ini
[luntu]
sources_dir = /path/to/my-sources
```

A blank `sources_dir` turns the folder off, and Luntu then takes only uploaded files. New folders and files appear
at once. Changing `sources_dir` recreates Luntu; a running training goes on and Luntu takes it over. User 1000 of the container must be able
to read the files (the default folder is created readable for it). Symbolic links are never followed, and a folder name
may use letters, digits, spaces, dots, hyphens and underscores.

The Datasets page and the Data stage of a project list the folders with their file count, size and file types. A folder
that holds only JSONL files has an Import button: its files are validated, joined in file name order into one dataset and
recorded with their SHA-256. Any other folder has a Prepare button.

#### Many small datasets

Datasets that belong together are one line, a *collection*, wherever they are listed or chosen. A Hugging Face download with
several JSONL files is a collection by itself. Your own datasets become one when they carry the same collection name: choose
several JSONL files in the upload and name the collection, or enter it with the pencil of a dataset. The pencil of the
collection renames it; without a name it is dissolved, and its datasets stay. A search finds single datasets inside.

A training step and an evaluation choose their datasets in the same picker: one click takes a whole collection, unfolding it
takes parts. Datasets that do not fit are hidden until you ask for them; each then says why.

An evaluation on several datasets (up to 200) is one job that loads each model once and scores every dataset by itself. The
overall score is their mean, weighted by the rows used (for PT text by the tokens); the limit counts for each dataset. A
dataset that fails leaves the others' scores, but no overall score. Datasets scored by loss (`text`) and by answers cannot
share an evaluation. *Preview* of a dataset says which training steps and how many evaluations used it.

Small benchmarks such as `vincentkoc/tiny_qa_benchmark_pp` have rows with a question in `text` and its answer in `label`.
Luntu reads them as the format `text-label`: an evaluation asks the text and expects the label. Continued pre-training can
read them too, but sees only the text. Check the license first: many benchmarks are for evaluation only.

### Prepare a source folder

`[luntu] prepare = true` builds the optional `loaf/dataprep` image with `loaf build` (about 10 GB with CUDA; a
second build is much faster) and lets Luntu turn a folder of documents, code and tables into a continued-pre-training
(`pt`) corpus. Prepare queues a job like a training run: follow it in Runs, where it shares the queue with the training
steps, uses the GPUs of `[luntu] gpus` when the runner finds one and the CPU otherwise. The run and the Prepare button of
the source show a progress bar with the phase (collecting, scanning for secrets, converting documents, cleaning, writing). The worker has no network
and reads only that one subfolder, read-only. It

1. lists every file with its SHA-256 and routes it by type: PDF, Office (also macro-enabled `.docm`, `.xlsm`, `.pptm`),
   OpenDocument (also flat `.fodt`, `.fods`, `.fodp`), RTF, HTML/XHTML, Markdown (`.md`, `.markdown`, `.mdown`, `.mkd`),
   AsciiDoc, CSV/TSV, EPUB and image files go to Docling (OCR on; LibreOffice converts the legacy and macro-enabled
   Office and OpenDocument formats first; TSV becomes a CSV table, XHTML and Markdown variants are copied to the
   extension Docling recognizes); source code (also VHDL, Verilog, Tcl, XDC, LaTeX), plain text, notes and slides
   (`.rst`, `.org`, `.typ`, `.qmd`, `.rmd`, `.texi`, `.srt`, `.vtt`, `.ass`, `.ssa`), mail (`.eml`, `.mbox`) and
   configuration or infrastructure files (`.json`, `.yaml`, `.toml`, `.tf`, `.hcl`, `.service`, `.socket`, `.timer`,
   `.target`, `.psm1`, `.psd1`, templates and build files) are read as they are, behind a first line `// path: PATH`;
   JSONL, NDJSON and JSON Lines files with a `text` field pass through; Jupyter notebooks become their Markdown and
   code cells without outputs or metadata; `.git`, `node_modules`, `vendor`, `third_party`, build folders, links,
   binaries, archives and media are never used;
2. scans the folder, and its Git history when it is a repository, with gitleaks and drops every file with a finding. The
   report lists the file and the rule, never the secret;
3. cleans the corpus with Data-Juicer: Unicode fixes, whitespace, e-mail and IP addresses replaced by `[EMAIL]` and
   `[IP]`, texts shorter than 50 characters, lines longer than 5000 characters (minified or generated files) and texts
   that are mostly symbols removed, and exact and near duplicates removed. The recipe is `recipe.yaml` in the image;
4. writes the dataset: `data.jsonl` with the rows `text`, `path`, `sha256`, `type` (the file extension) and `source` (the
   folder), `inventory.jsonl` (every file with its route `docling`, `text`, `jsonl`, `excluded`, `unsupported` or
   `failed`, the reason and the rows it gave) and `report.json` (counts, secrets dropped, rows removed by each cleaning
   step and a `skipped` list with path, route and reason). A file that fails to convert is skipped and does not stop
   the others; the progress bar shows the failed-file percentage while preparing.

When the job succeeds, the dataset appears with the other datasets (origin `prepared`), and the Datasets page shows its
report with a preview; a failed or cancelled job leaves nothing. The Docling models are in the image, so nothing is
downloaded at run time. Review the corpus before training on it: filters and the secret scan reduce the risk of leaking
what is in your files, and cannot remove all of it. Prepare produces text for pre-training only; question-and-answer
data for supervised steps can come from the **Generate messages JSONL** form on the Datasets page and in the Data stage
of a training. Choose a PT (`text`) dataset and a teacher model: an Ollama chat model over `research-llm` or a research
model from the store, which runs offline with `swift infer` in the GPU worker. The teacher writes one `{question, answer}`
JSON object per source row and the job stores `messages` rows; unusable rows are skipped and summarized in `report.json`.
A failed or cancelled generation leaves no dataset.

One JSON line holds one example. A supervised (SFT) dataset holds `messages` (the chat) or `query` and `response`
pairs; a continued pre-training (PT) dataset holds `text` or `messages` rows. Preference tuning on pairs (DPO, ORPO,
SimPO) adds `rejected_response` (or `rejected_messages`), while KTO uses unpaired rows with a boolean `label`:

```json
{"messages": [{"role": "user", "content": "Question"}, {"role": "assistant", "content": "Answer"}]}
{"messages": [{"role": "user", "content": "Question"}, {"role": "assistant", "content": "Good answer"}], "rejected_response": "Bad answer"}
{"messages": [{"role": "user", "content": "Question"}, {"role": "assistant", "content": "Good answer"}], "label": true}
```

The Data stage previews the valid rows and lists up to 20 errors: a file with mixed formats, an unreadable or non-UTF-8
file, or a file without rows; invalid lines are not shown as preview text. Bring your own JSONL dataset; the Datasets
page shows each dataset's location and origin in the Source column (such as `Host folder`, or `Docker volume` and upload). A host path upload is read
through the guard only when it lies inside the configured `sources_dir` folder.

### Training steps and recipes

A training step starts from a base model, a research model or one of the account's checkpoints ("Checkpoints (continue
training)"), and a dataset of the project or another source. The step's recipe sets the method and a few essential
settings; everything else has a default that is one click away in the Advanced drawer.

The phases stand in their usual order; each can be used alone, and a chat model can start with fine-tuning. The last three
columns give the free GPU memory in GiB from which a model of 0.6 / 1.7 / 8 billion parameters fits:

| Phase and method | What it does | Data | QLoRA | LoRA | Full |
| --- | --- | --- | --- | --- | --- |
| 1. Continued pre-training, optional | reads your documents, to learn their wording and style | `text` or `messages` | 7.3 / 8.7 / 15 | 8 / 11 / 27 | 15 / 30 / 117 |
| 2. Fine-tuning (SFT), the core step | learns from examples how to answer | `messages` or query and response | 7.2 / 8.5 / 14 | 8 / 11 / 26 | 15 / 30 / 117 |
| 3. Preference tuning (DPO), optional | prefers the better of two answers and stays close to the start model | preference pairs | 7.2 / 8.5 / 14 | 8 / 11 / 26 | 17 / 34 / 135 |
| 3. ORPO | like DPO without a reference model; also learns the better answers | preference pairs | – | 8 / 11 / 26 | – |
| 3. SimPO | without a reference model; asks for a clear margin (gamma 0.5, CPO alpha 0) | preference pairs | – | 8 / 11 / 26 | – |
| 3. CPO | SimPO without the margin; also learns the better answers (CPO alpha 1) | preference pairs | – | 8 / 11 / 26 | – |
| 3. KTO | single answers marked good or bad, no pairs | `label` rows | – | 8 / 11 / 26 | – |

**Training on your documents mainly teaches style and format, not facts.** In Lotse's
[rescoring of its checkpoints](../lotse/reports/rescore-light.md), training added essentially no knowledge of facts on the
test corpus: the measured gain was the format of the answers. Facts come from document search, which looks them up when a
question is asked. loaf's own [knowledge base](../proposals/knowledge-base.md) for that is planned and not yet available;
Open WebUI's built-in one needs further services on the [default slim image](../loaf/open-webui.md#select-the-webui-image).
Check what a trained model knows with [your own questions](#tell-knowledge-from-style).

These are Luntu's own estimates for one GPU with batch 1 and the default max length, not measurements. QLoRA trains an
adapter on a 4-bit base, LoRA an adapter, and Full every weight; full training also saves the whole model in each
checkpoint. An example of preference tuning holds two texts and takes about twice the memory and work, so its default max
length is half as long. Full DPO also holds a frozen copy of the start model.

*Add training step* shows the same overview. Its size field starts at 1.7 billion parameters: type any number or choose a
usual size from its list. The memory on the buttons follows, and *over your GPU* marks what exceeds your largest GPU. The plan
of the step then calculates with your model and data. A recipe that the worker image cannot run is switched off, with the
reason below.

| Recipes | Epochs | Learning rate | Max length | Global batch | Other settings |
| --- | --- | --- | --- | --- | --- |
| Continued pre-training (LoRA, QLoRA) | 1 | 1e-4 | 2048 | 32 | LoRA rank 16 |
| Continued pre-training (full) | 1 | 1e-5 | 2048 | 32 | save every 100 steps |
| Fine-tuning (LoRA, QLoRA) | 3 | 1e-4 | 2048 | 16 | LoRA rank 8 |
| Fine-tuning (full) | 2 | 1e-5 | 2048 | 16 | save every 100 steps |
| DPO, ORPO, CPO, KTO (LoRA) and DPO (QLoRA) | 1 | 5e-5 | 1024 | 8 | beta 0.1 |
| SimPO (LoRA) | 1 | 5e-5 | 1024 | 8 | beta 2.0 |
| DPO (full) | 1 | 5e-6 | 1024 | 8 | beta 0.1 |

The step card shows these settings. LoRA alpha is 32, and the QLoRA recipes quantize to NF4 4-bit. Each planned or started run
records its recipe ID and recipe version in the job specification and the worker's `manifest.json`, so a run can be
reproduced after recipes change. A draft step can be reordered with
its grip handle; click the training type name beside the step number to choose another type without deleting the step.

QLoRA recipes train LoRA adapters on a 4-bit base model, which needs far less GPU memory. They need bitsandbytes in the
worker image: rebuild the image with `loaf build` after an upgrade from v0.13 (GPU variants only). Until then the recipe
is listed as unavailable with that reason, and Luntu refuses to start it. A QLoRA adapter exports like any LoRA
checkpoint.

Full training needs several times the memory of LoRA. Runs log every 5 steps, save a checkpoint every `save_steps` steps
(100 by default) and keep the last two checkpoints.

**Batch.** Luntu plans the per-device batch and gradient accumulation from the GPUs' free memory, so that the global
batch is kept. The plan shows its reason, for example "N GPUs with at least X MiB free", "the model does not fit even with
batch 1; training will probably run out of memory", "CPU mode: batch 1" or "batch set by you". The "Batch per GPU" and
"Accumulation" fields override the plan. After an out-of-memory error, Luntu retries the run up to three times: it halves
the per-device batch and raises the accumulation, for example "out of memory: per-device batch 8 -> 4, accumulation 2 -> 4",
and the global batch stays the same.

**Advanced.** The Advanced drawer shows every field of the MS-SWIFT command (`swift sft`, `swift pt` or `swift rlhf`)
with its own label. The worker image bakes the argument schema at build time; the drawer shows Luntu's baked schema immediately and
then updates it with the fetched worker schema, so the form never blocks or loses its fallback when the fetch fails. "Reset all" restores the recipe's defaults. Advanced overrides can be saved as a named preset in the drawer;
presets are stored per account and command and can be reselected with the `Preset` selector next to the Advanced button
(`Advanced` or `Preset`), including updating or deleting a saved preset. The YAML tab shows the arguments exactly as
they go to `swift`; it applies an edit only with "Apply" and "Revert" returns to the form. Some fields are never
accepted, for safety: the external plugin, custom registration and remote-code settings, the Hugging Face push and
token settings, the Ray and device group settings, and every `hub_` and `swanlab_` field. The list appears in the
drawer.

**Before you start.** The plan shows what the step will do, from the dataset and the settings, so you can correct it
first:

- The reference of a preference step: the earlier adapter, the start model with its adapter switched off, or (full DPO and
  KTO) a frozen copy of the start model, which counts in the memory estimate.
- Rows longer than max length: how many are dropped or truncated, and the max length that keeps all of them. The numbers
  are estimates without the tokenizer. When no row would be trained, the start is refused.
- Steps, tokens, memory per GPU and, only when an earlier succeeded run of the same account with the same model and method
  logged a speed, the time. Luntu never invents a duration.
- The chat template. Luntu takes the one you choose, then the template of the checkpoint or earlier step, then the detected
  one, and it warns when it differs from the model's own. When nothing decides it, choose one in the selector; the start is
  refused until you do.
- KTO needs a global batch of at least 2.

**Early stopping.** Set "Stop early after" (`early_stop_interval`) to stop after that many evaluations in a row without a better
evaluation loss. It needs an evaluation: hold out a share of the data or choose a validation dataset. The step then
evaluates as often as it saves, so every checkpoint is scored and the best one can be found.

**Presets.** The preset selector lists built-in presets first: DoRA, rsLoRA and, for fine-tuning only, NEFTune. They
cannot be changed or deleted. Your own presets follow. *Import preset file* in the Advanced drawer applies the values of a
preset file for the step's training type; see [Presets](#presets).

**Several steps.** A step can be queued behind an earlier step of the same training that is queued, running, retrying, waiting or
succeeded (`after`). With the model set to the result of the previous step, the step starts from that step's
best checkpoint when it evaluated, else from its last one, and the run records which. This is how SFT then DPO runs
unattended; the DPO step then uses the SFT adapter as its reference. The step waits (status `waiting`, no progress) and
starts when the earlier step succeeds. If that step fails or is cancelled, the waiting step is cancelled with that reason.
A waiting step survives a restart of Luntu and of the runner, and can be cancelled but not deleted. A waiting step is also
cancelled when its account is blocked or loses the permission to run, or when its model or dataset is gone.

**Runs.** "Start" queues the run. A run is queued, running, retrying or finished, and it lists its attempts. The live view
shows the plots of MS-SWIFT's training log (loss with the evaluation loss, token accuracy, learning rate, gradient norm, GPU
memory and speed; a plot without data is left out), the step, the progress and the log; Luntu keeps the last 2000 log lines. "Cancel" stops a queued or
running run. Each run keeps its folder `ui/luntu/ACCOUNT/PROJECT/RUN/`, with its checkpoints.

After a run ends:

- **Best checkpoint.** The checkpoint with the best evaluation of the run is marked, and Release and the export offer it
  first; without an evaluation the last checkpoint is offered.
- **Resume.** A failed or cancelled training can be resumed: a new run trains with the same settings and continues the
  steps, learning-rate schedule and data order from the newest checkpoint that holds the optimizer state. To change the
  settings, start a new step from the checkpoint instead. Without such a checkpoint, repeat the run.
- **Train again** repeats a training from its start as a new run with the same model, datasets and settings; the
  checkpoints of the old run stay. For a step that never started (it was cancelled or failed while waiting), the button
  is "Queue again": the step waits for the same earlier step again, or for its newest repetition. When that step failed,
  train it again first.
- **Notes.** Each run has a text note (up to 4000 characters) that its owner can edit. It is deleted with the run.
- **Compare.** Tick two trainings in the Runs list and press Compare. The page shows them side by side: status, model, datasets, final and best
  scores, notes, and only the settings that differ. With `r.all`, runs of other accounts can be compared, read only.
- A dataset, project, run or checkpoint that a running or waiting step needs cannot be deleted: cancel the step first.

### Presets

The Presets page (Resources → Presets) makes a preset for every training type at once: one name and description, a shared
part, and the values that differ for continued pre-training (`pt`), fine-tuning (`sft`) and preference tuning (`rlhf`).
Luntu keeps one preset row per training type under that name, so the Preset selector of a step offers the values of its
own type. A preset of your own replaces the step's advanced settings; choose the recipe that the page names, so that
method and values match.

- **Guided** asks what the model should learn (the training type), the model (a research model or a size in billions of
  parameters), optionally one of your datasets of that type, the GPU (the free memory that the runner reports, a typed
  amount, the CPU, or unknown) and the aim: *quick check*, *balanced* or *thorough*. Every answer works the values out
  again: each value with its reason, the memory at batch 1 with *fits* or *does not fit*, the optimizer steps and the
  warnings. The other training types get values too, without the dataset.
- **Expert** starts from the same values and shows the form of the Advanced drawer for each training type. Every group
  of arguments starts folded, even when the preset sets values in it; its header says how many it sets (*3 set*). A
  search opens the groups that match, and a group that you open or close stays so. Luntu checks every change against
  the pinned MS-SWIFT schema and estimates the memory again; a refused value is marked and blocks saving and the
  download.

Both save the preset to your account (a preset of the same name is replaced after a question) or download it as a file.
*My presets* lists the saved ones; each can be edited, downloaded or deleted. *Edit* opens the values of every training
type of the preset in the expert mode under its name; saving under that name replaces it, under a new name it becomes
a new preset. *Built-in presets* lists DoRA, rsLoRA and NEFTune with their training types; they cannot be changed, but
*Edit a copy* opens their values in the expert mode with a free name such as *rsLoRA (copy)* and their description, and
saving makes the copy a preset of your own.

**The rules.** They are rules of thumb, the same for the same answers; the plan of the step then checks them with your
model and data.

- *Method*: full training only for a thorough aim on a model of up to 1.5 billion parameters when it fits; else LoRA when it
  fits; else QLoRA (not on the CPU, and only when the worker image has bitsandbytes). When nothing fits, the max length
  halves down to 256 tokens; when that does not help either, a warning says so. Without a GPU amount the method is LoRA
  and there is no verdict.
- *Memory*: Luntu's estimate of the batch plan at batch 1 with the model's own shape (or a typical model of that size), the
  max length or the longest row when it is shorter, and for preference tuning two sequences and a reference copy for full
  DPO and KTO. It fits when it is at most 90 % of the free memory.
- *LoRA*: rank 8, 16 or 32 for quick, balanced and thorough, doubled for continued pre-training; alpha twice the rank; all
  linear layers.
- *Learning rate*: 1e-4 for LoRA and QLoRA of `pt` and `sft`, 5e-5 for preference tuning; full training 2e-5 (`pt`),
  1e-5 (`sft`) and 5e-6 (`rlhf`); halved for models of 30 billion parameters or more.
- *Preference*: beta 0.1 for DPO, ORPO, CPO and KTO; SimPO beta 2.0 with gamma 0.5 and CPO alpha 0; CPO alpha 1 for CPO.
- *Epochs* for fewer than 1000 rows, up to 10000 rows and more (without a dataset the middle one): quick 1; balanced 2/1/1
  (`pt`), 3/2/1 (`sft`), 2/1/1 (`rlhf`); thorough 3/2/1, 5/3/2 and 3/2/1. A quick check also stops after 30 steps.
- *Max length*: from the dataset's rows, estimated without the tokenizer from at most the first 20000 rows: 95 of 100 rows fit
  (quick, balanced) or the longest row (thorough), rounded up to 256 tokens; at most 1024 (quick), 4096 (balanced) or 8192
  (thorough), for `pt` 1024, 2048 or 4096, where longer documents are split; never above the model's context. Without a
  dataset the recipe's length.
- *Evaluation*: about 100 rows are held out (1 to 10 %); with fewer than 50 rows none, with a warning. With known steps the
  warm-up is about 10 steps (3 to 10 %), and the step saves and evaluates about 1, 4 or 8 times.
- *Gradient checkpointing* stays on unless the run without it needs at most half of the free memory.

Every value is checked against the MS-SWIFT schema of the worker image; a value that this version lacks is left out with a
warning. The global batch stays the recipe's (32, 16 or 8) and Luntu plans the batch per GPU itself.

**The preset file** `<name>.loaf-preset.json` is JSON:

```json
{"format": "loaf-preset", "version": 1, "name": "Balanced fine-tuning 8B", "description": "...",
 "created": "2026-12-28T10:00:00Z", "swift_version": "4.6.2",
 "shared": {"tuner_type": "lora", "target_modules": ["all-linear"], "gradient_checkpointing": true},
 "commands": {"pt": {"lora_rank": 32, "max_length": 2048}, "sft": {"lora_rank": 16, "max_length": 1536},
              "rlhf": {"rlhf_type": "dpo", "beta": 0.1}},
 "inputs": {"kind": "sft", "aim": "balanced", "size": 8, "gpu_mib": 16000, "dataset": null}}
```

The values of a training type are `shared` with its own part of `commands`; a type without a part is not in the preset.
`inputs` records the answers and is not read back. *Import file* on the Presets page and *Import preset file* in the
Advanced drawer check the file against the pinned schema of every type in it: the format, version 1, a name of up to
80 characters that is no built-in preset name, a description of up to 500 characters, no other keys, at most 100 kB per
type and 400 kB in all, and the same rules as the Advanced drawer for each value. A refused file shows every reason and
nothing is saved. The drawer applies the values of the step's type and can save the whole file as your preset; the Presets
page opens it in the expert mode. A file of another MS-SWIFT version is accepted when every value passes, with a note.
A saved preset keeps its values per type, not its description or answers.

The API is `POST /api/presets/generate` (the answers: `kind` pt, sft, dpo, orpo, simpo, cpo or kto; `aim`; `model` or
`size`; `dataset`; `gpu_mib`, 0 for the CPU), `POST /api/presets/check` (`inputs` and `commands`), `POST
/api/presets/import` (`file`, with `save` true to keep it or `command` for the values of one type), `GET
/api/presets/file?name=NAME` and `DELETE /api/presets?name=NAME` for every type of a preset.

### Lotse

Lotse is a set of collateral-aware training modules for MS-SWIFT: they limit what fine-tuning or continued
pre-training forgets of what the model knew, measured on a reference text of general language, while it keeps what the
step learns. `[luntu] lotse = true` (with `[luntu] enabled`) lets a training step choose modules and a training backend
under **Lotse** below its settings; the worker then runs
`python -m lotse train COMMAND --config FILE [--backend NAME] -- ARGUMENTS` with the same MS-SWIFT arguments, and a step
without modules on MS-SWIFT runs MS-SWIFT as before. Off, a step, repeat or resume with modules or another backend is
refused with that reason; it never runs as plain MS-SWIFT.

loaf carries one Lotse release, pinned by version and SHA-256 (`python-package/src/loaf/data/lotse/release.json`;
`scripts/vendor-lotse.py SOURCE` vendors a release). While research is enabled, every start of Luntu copies it without
network into the `lotse/` folder of the training volume, with the files of `[luntu] lotse_plugins`; workers of the
unchanged `loaf/swift` image mount that folder read-only, and the modules of one account share a statistics cache at
`ui/lotse-cache/ACCOUNT`. A step with modules is refused when the worker image's MS-SWIFT version is not the one that
the release names.

A Lotse release with its speed settings (from 2027-01-01) trains on a GPU with Liger-Kernel and without PEFT's float32
input cast by default, with or without modules (`LOTSE_LIGER`, `LOTSE_PEFT_INPUT_CAST` in Lotse's CLI reference). A GPU
variant of the worker image built before liger-kernel was added refuses such a training and names the reason: rebuild it
with `loaf build swift`.

The runner reads the slots, modules, parameters, pros and cons from `python -m lotse manifest` in a probe worker without
a network, also while Lotse is off (`GET /api/lotse/manifest`, with `enabled`); Luntu hard-codes no module. Luntu reads
manifest format 3 only and refuses another format, naming it as the reason. A module that the installed Lotse does not
list is refused like any unknown module. A plugin is one `<id>.py` with a literal `MANIFEST` in the plugin folder: Lotse
lists it without running it, and the Configuration page names each broken plugin with the reason. A plugin runs only in
a training whose step chose it.

**Change…** or **Choose…** on the step's Lotse line opens the panel, which draws the training loop with one tile per
module. Experimental modules are listed after **Show experimental modules** (kept per browser) or while chosen; planned
ones are never listed. A tile shows a line on model size, `Helps: … · tested …`, with ✓ or ✗ for a test that passed or
failed, or `not tested`. A click on the tile opens the sidebar with the module's settings, its probable advantages and
disadvantages, and under **Model size** what it helps, what Lotse tested, the evidence rating (`not rated` without one)
and a link to the source. All of these come from the manifest (`pros`, `cons`, `scale`).

**Trained by** in the panel chooses the backend of the step, which runs its training loop; what modules do before and
after training runs in Python on every backend. Each step of a training chooses its own.

| Backend | Switch | Needs |
| --- | --- | --- |
| MS-SWIFT (default) | always on | the MS-SWIFT worker image |
| TRL | `[luntu] lotse_trl` | the TRL image, which this release does not build |
| Lotse engine | `[luntu] lotse_engine` | an NVIDIA GPU and an engine build in `[luntu] lotse_engine_dir` |
| vLLM (text generation, no training) | `[luntu] lotse_vllm` | an NVIDIA GPU and a GPU variant of the worker image |

The [configuration guide](../loaf/configuration.md) describes the settings. The Lotse release that loaf carries marks TRL, the
Lotse engine and vLLM as planned, so only MS-SWIFT can be chosen, whatever the switches say. A backend that is not ready
or does not run the step's type or method is disabled with one reason. Modules that the chosen backend does not run are
disabled with the reason; changing the backend switches chosen ones off, names them and switches them on again on the way
back. The sidebar of a backend shows its state, what it trains and which modules it does not run. Where the manifest
names a module that generates text, its sidebar offers **Text generation**: the model's own generation or vLLM.

A step never falls back to another backend. A chosen backend that is not available stays chosen, the Lotse line names
why, and the step does not start until it is ready or you click **Train on MS-SWIFT**. The runner checks again when a
waiting or queued step begins. Only a change of the training type to one that the backend cannot run moves a step to
MS-SWIFT, with a notice.

A step's `lotse` block,
`{"modules": {ID: {SETTING: VALUE}}, "reference": DATASET_ID, "backend": NAME, "phases": {PHASE: CHOICE}}`, goes with
`POST /api/runs/plan` and `POST /api/runs`; `backend` is left out for MS-SWIFT, `phases` for the first choice of each.
The job carries the block, with the reference text's path and name; it names no image, and the runner takes its own
image for the backend. Luntu and the runner check it against the manifest for the step's type and method (one module per
slot, the parameter ranges, unknown and planned modules, the reference text, which must be a research dataset other than
the step's own training and validation datasets), and the backend against its state, the command, method, model type,
arguments, start checkpoint and chosen modules, and name every problem; the plan answers `lotse.text` with the extra
work that the modules add. Repeat and resume carry the block unchanged. The run manifest (`manifest.json`) records it
with Lotse's version and SHA-256, the backend and its version (for the Lotse engine also the engine build's SHA-256),
the reference text's id, name and SHA-256, and the SHA-256 of every plugin file that the run used. The Compare page
notes when two steps used different backends. A checkpoint that a module changed after training holds `lotse.json` and
is marked in its run. A preset may hold a block per type, with its backend; a preset file carries it without the
reference text, and its import checks it against the manifest. A preset without a backend leaves the step's backend as
it is.

### GPUs

`[luntu] gpus` decides which GPUs the runner gives to training jobs: `all` (default), `none` (training on the CPU) or
the indices of the GPUs to use, such as `0,1`. The runner runs one training job at a time in total, on the GPUs it assigns to that job.

On a Windows host with WSL, set the NVIDIA Control Panel's global setting "CUDA - Sysmem Fallback Policy" to "Prefer No
Sysmem Fallback". With the default, the driver lets CUDA allocate system memory beyond the card, and a batch that is too
large trains several times slower instead of running out of memory, so the automatic retry with a smaller batch never
starts. The run view marks the step from which the memory that MS-SWIFT reserves exceeds the GPU's total memory.

### Evaluation

The train step offers three evaluation choices. The default holds out a share of the dataset (`split_dataset_ratio`:
5 % for the SFT recipes, 2 % for the pt recipes) and MS-SWIFT evaluates it every 100 steps. A validation dataset of the
research datasets (messages or query and response rows) replaces the hold-out: MS-SWIFT then scores every saved
checkpoint offline with EvalScope's `general_qa` (Rouge-L-R, up to 50 samples). Choosing none (ratio 0) trains
without evaluation, and the stage then asks you to add one. The default hold-out does use that reserved share of the
training dataset as its validation split; a chosen validation dataset scores its own rows instead. The Evaluate stage
and the Evaluation page list each checkpoint with its step, epoch, train loss, training token accuracy, learning rate,
gradient norm, every evaluation score, the evaluation step, time and samples per second, and whether the scores came
from the hold-out share or a validation dataset. The evaluation is a training-time check. Evaluate real work on
examples kept out of training, and measure the exported model as below, before the administrator grants access to it.

### Release

The Release stage of a training lists its training steps and checkpoints; choose the checkpoint to export as a chat
model. Choose the model name (default `<source model>-<training name>`), optionally choose the GGUF quantization (`Q8_0` by
default, `Q6_K`, `Q5_K_M`, `Q4_K_M` or `F16`) and an MS-SWIFT chat template, and press Export. Luntu checks the name in
Ollama while you type: a
new name starts right away, a name whose model was created by the last export of that same name offers "Replace and
export", and a kept version (EXP-9) or a model from another source asks for another name. The export runs as a typed
`export` job, appears in the project's Release list with status, progress, phase and errors, and appears in the Runs
screen; follow its log and progress on its run page. Conversion and registration are the same as `loaf research export`
[described above](#export-a-checkpoint): the worker converts the checkpoint without a network and registers the GGUF
through Ollama's HTTP API over `research-llm` while chat serving keeps running. When the export succeeds, Open WebUI
shows the new model to its administrator, who grants access to users (REL-1).

### Downloads

With `[online] enabled = true`, the shipped value, Luntu's Downloads box starts a download of a Hugging Face repository by its
`OWNER/NAME`, optionally at a revision (`main` by default). With `enabled = false`, the box says "Downloads are off" and
Luntu refuses the request with 403. Changing the setting recreates Luntu.

The dataset field (Datasets → Add data → Hugging Face) and the model field (System → Models) also take the link of a
repository page, such as `https://huggingface.co/datasets/OWNER/NAME/tree/REV/…` or `hf.co/OWNER/NAME:Q4_K_M` for a chat
model; a `…/tree/REV` or `…/blob/REV` part sets the revision of a dataset or research model download. While you type, both
fields suggest public repositories by downloads (↑/↓ and Enter choose, Escape closes), with what Hugging Face knows of
their size: parameters for models and the size of a research model's safetensors, the row class of the dataset card and
the size of its files for datasets. The search needs the permission to download (`m.download`) and runs, like the
download, in a disposable worker with a route out; one search per pause in typing, at most 20 results, and a mirror in
`HF_ENDPOINT` that does not know the size fields is searched without them.

| Download | Location |
| --- | --- |
| Models, and the raw files of datasets | `hub/` of the `loaf-models-research` volume |
| Datasets, prepared for training | `hub/` of the `loaf-research-datasets` volume |

A download runs in its own worker on a network with a route out, only for the download. Luntu itself stays offline. A download is pinned to the resolved commit of the repository and records the repository,
the commit and the SHA-256 of every file in `loaf-download.json`; unlike `loaf download` it is not checked against a
digest you chose beforehand. The models that loaf imported stay read-only.

Checkpoints of a downloaded model can be exported and made into a research model like those of an imported one: the worker
first checks every file of the base model against `loaf-download.json`.

## Measure an exported model through Ollama

With `[luntu]` enabled, the internal `research-llm` network, without a route out, connects the measurement and
export registration workers to the stock Ollama (`http://ollama-offline:11434` in both serving profiles; measurement uses
`/v1`). The registration worker uses Ollama's HTTP API (`/api/blobs/sha256:...`, `/api/create`), and measurement uses
its OpenAI-compatible API. Ollama has no sign-in of its own, so only the research services on that network reach it.
After the export, measure the model that Ollama serves with the same dataset and metrics:

```bash
loaf research measure qwen-facts --dataset qa.jsonl --limit 20
```

In Luntu, Publish to Chat shows each export's latest measurement and has a Measure action with the same dataset,
type and limit choices. `loaf research measure` and the Luntu action read datasets from the loaded settings layers'
`research/datasets/` folders, so the same `qa.jsonl` is available to both.

The command holds the project lock, refuses unless Ollama runs, serves exactly the export's GGUF and joins `research-llm` (`[luntu]
enabled`, then `loaf run`). A disposable read-only worker without capabilities reads the dataset read-only and writes
only `measure-<UTC time>/` into the export's folder: `measurement.json` (dataset and its SHA-256, chat model, GGUF
SHA-256, EvalScope and MS-SWIFT versions, limit, scores) and EvalScope's report. `loaf research list` and Luntu's Publish to Chat page show the
latest score below the export; when Ollama replaced the model while the worker ran, loaf discards the measurement and
says so. The checkpoint's line shows the checkpoint's evaluation score. Compare both on the
same dataset before the administrator grants access to the chat model.

`--type` selects the format of the dataset; without it, records with the fields `A`, `B` and `answer` are measured as
multiple choice, all others as questions and answers. Two formats are measured, with the default metrics (BLEU and Rouge for
questions and answers, accuracy for multiple choice; the worker image carries NLTK's `punkt_tab`, so nothing is downloaded):

| Dataset | One JSON line | Metrics |
| --- | --- | --- |
| `general_qa` | `{"question": "Which tool serves chat models?", "answer": "Ollama."}` (or `query`, or `messages`, with the target in `answer` or `response`) | BLEU, Rouge |
| `general_mcq` | `{"id": "1", "question": "Which tool serves chat models?", "A": "Ollama", "B": "MS-SWIFT", "answer": "A"}` (choices A to J) | accuracy |

### Tell knowledge from style

BLEU and Rouge say how similar a text is, not whether it is right. For `general_qa`, a measurement also stores three shares from
0 to 1, which `loaf research measure` prints and Luntu shows:

| Score | Share of |
| --- | --- |
| `exact_match` | Questions whose reply is the answer, apart from case and punctuation. Ask for short answers |
| `abstention` | Questions without an answer in your data for which the model says so |
| `false_abstention` | Questions with an answer for which the model says that it does not know |

Mark a question that the model should not answer with `"abstain": true`, and give the sentence that says so as its answer. Any
such sentence of the dataset counts, wherever it stands in the reply:

```json
{"question": "Which torque does the 2031 model need?", "answer": "I do not know.", "abstain": true}
```

The train step has to teach the same sentence, or the question has to name it.

### Questions that were in the training data

A model that has seen a question shows its memory, not its knowledge. After a measurement, loaf compares the dataset with the
training data of the checkpoint's training step, on this host and without network. A question counts when a training text
equals it, or when it or its answer shares 13 words in a row with one. The result names the first 20 lines; leave them out
for a fair score. loaf does not see:

- the same question in other words,
- data of earlier training steps that the step continued from, and datasets that are not JSON lines, which it names as not compared.

## Export and import

Transfer settings and images with the research data for disconnected use. The `models-research`,
`datasets-hub`, `datasets-own` and `models-training` types carry the safetensors models, the datasets, and Luntu's runs with the
exports; the `accounts` and `projects` types carry its accounts and ledger and belong to their deployment ([Storage](#storage)). Luntu's System → Backups page creates, restores and deletes such exports and pauses Luntu while its own data is restored ([Backups in Luntu](../loaf/transfer.md#backups-in-luntu)). The worker image is in the `swift`
group of `images`. Insight types are described in [Insight](../loaf/insight.md#export-and-import). [Archive types](../loaf/transfer.md#select-archive-types)

Archives of the removed live research controller, with its `research` and `research-runs` types, are imported with the
release that created them. [Upgrade](../loaf/upgrade.md#remove-the-research-controller)

## Acceptance check

The worker gate trains a tiny model with the MS-SWIFT commands that Luntu's runner starts, exports its LoRA and full-parameter checkpoints with
the worker image, then answers a chat request from the exported GGUF in a disposable Ollama container. It downloads its
model once at its pinned revision, so it needs Hugging Face access once:

```bash
loaf test cpu test_docker_swift -vv
```

`loaf test cpu` runs it with the other CPU workflows.
[Test suite](../specification/testing.md)

## Limits

- Check each exported model against held-out prompts before use. [Research platform summary](../proposals/done/llm-research/README.md)
