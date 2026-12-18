# LLM research — author test

[Hub](README.md) · [Research proposal](platform.md) · [To-do](todo.md) ·
[Luntu](luntu.md) · [Research guide](../../research.md) · [Verification record](../../records/verification.md)

## Author test on the GPU host

This test checks the research path end to end on the author's GPU host: a researcher signs in to Luntu, the research web
UI, trains a research model in a project, follows the run, chains a second step on a checkpoint, and releases the newest
checkpoint with the export command that Luntu shows. The export is measured through Ollama, kept as a version, released
to one Open WebUI user and withdrawn again. It runs in the disposable namespaces `m1` and `m1b` of a copy of the
checkout, so your default deployment keeps running and keeps its data. Each step says what to do and what you should
see. Write the outcome of each step in the [results table](#results) and note anything that surprised you, even when the
step passed.

### Before you start

- The checkout is committed: the copy is made from `HEAD`, and the `loaf` you run is the checkout's own code.
  The setup below refuses to start with uncommitted changes.
- An NVIDIA GPU that `loaf status` reports as usable for the default deployment, and `nvidia-smi` in a second shell.
- About 40 GB of free disk space: the CUDA worker image is about 26 GB.
- Internet access for steps 1 and 15 only: step 1 downloads the images and models, step 15 is optional. The other steps run offline.
- A browser on the same host, or SSH tunnels for ports 3101 (Open WebUI) and 7871 (Luntu).
- Time: about two hours, most of it for the image build in step 1.

### Set up the test project

Run this in the checkout. It copies `HEAD` to `~/loaf-m1`, writes the test settings there and defines `loaf` as the
checkout's launcher for this shell. Run every later command in this shell, inside `~/loaf-m1`.

```bash
# The copy holds HEAD and the alias runs the checkout's code: both must be the same commit.
CHECKOUT=$PWD TEST=$HOME/loaf-m1
git diff --quiet HEAD && mkdir "$TEST" && git archive HEAD | tar -x -C "$TEST" && cd "$TEST" &&
cat > "$TEST/config/config.ini" <<'INI'
[launcher]
namespace = m1
system_config =
[webui]
port = 3101
[research.training]
enabled = true
[research.ui]
enabled = manual
port = 7871
[terminal_server]
enabled = false
[mcpo]
enabled = false
[web_search]
enabled = false
[insight.telemetry]
enabled = false
[insight.openlit]
enabled = false
INI
alias loaf="$CHECKOUT/.venv/bin/loaf"
```

If the first line prints nothing and you stay in the checkout, the checkout has uncommitted changes: commit them and
run the block again. The settings select the namespace `m1`, move Open WebUI to port 3101 and Luntu to port 7871, turn
on training with the default CUDA worker (`swift_mode = cuda`), start Luntu only on request, and turn the other optional
services off. Follow-up commands that loaf prints use the long form of the launcher; with the alias, `loaf` is enough.

### Steps

**1. Build and download.**

```bash
loaf build
loaf download models
```

Expect: the images `loaf/luntu` and `loaf/swift:m1` (about 26 GB) are built. The shipped model list imports Granite 350M
as the chat model and Qwen2.5-0.5B-Instruct as the research model; the research model gets its `loaf-model.json`.

**2. Accounts, serving and Luntu.**

```bash
loaf research ui-account alice
loaf research ui-account bob
loaf run offline
loaf run research
```

Expect: two passwords are printed; `loaf secrets -v` shows them again. Both `run` commands report ready.

**3. Sign in, theme and project.** Open `http://127.0.0.1:7871`.

1. A wrong password for `alice` is refused. `alice` with the right password gets in.
2. The sidebar shows the theme control: System, Light and Dark. Choose Dark and reload the page: Dark stays.
3. "+ New project", name `ferry`, "Create": the project opens with the stages Data, Train, Evaluate and Release.

Expect: each choice is visible at once; the project is listed under the account.

**4. Upload a dataset.** In the Data stage, "Upload a JSONL file": name `ferry-facts`, file `config/research/datasets/ferry-facts.jsonl`.

1. The preview shows the rows and the format `sft`, with 30 rows and no errors.
2. Upload a second file with a line that is not JSON, or with two formats mixed. Expect the errors listed and no upload.

Expect: `ferry-facts` is selected in the project; the errors name the line.

**5. Start a training step with the automatic batch.** Stage Train, "Add training step", "Fine-tuning (SFT, LoRA)".

1. Base model: `qwen2.5-0.5b-instruct` under "Research models". Dataset: `ferry-facts` under "This project".
2. Essentials: epochs `30`, learning rate `5e-4`, global batch `4`, LoRA rank `8`. Leave the other essentials as they are.
3. Batch: "Batch per GPU" shows a value and a reason such as "N GPUs with at least X MiB free".

Expect: the reason fits what `nvidia-smi` shows free on the GPU (within a few hundred MiB). Do not change the batch yet.

**6. Advanced drawer and YAML.** Open "Advanced: Fine-tuning (SFT, LoRA)".

1. Change a field in the form, for example the learning rate to `2e-4`. The YAML tab shows `learning_rate: 2e-4`.
2. In the YAML tab, edit `warmup_ratio` to `0.1` and press "Apply". The form shows `0.1`.
3. Press "Revert", then "Reset all". The form returns to the recipe defaults.
4. Type `push_to_hub: true` in the YAML and press "Apply".

Expect: steps 1 to 3 change and restore the form as described; step 4 is refused with a message, and the field is not
applied. The refused list in the drawer names `push_to_hub`.

**7. Start the run and follow it.** Reset all in step 6 restored the default learning rate, so set it to `5e-4` again,
keep the 30 epochs and the batch of step 5, and press "Start".

Expect: the run is queued, then running, and the page shows the step counter, the progress and a loss chart that falls.
The log view shows the last lines of the training log. Luntu runs one job per GPU at a time, so the next steps wait
until this run has finished (about 230 steps).

**8. Out-of-memory retry (forced).** After step 7 has finished, start a run in the same project with "Batch per GPU" set
to `512` and "Accumulation" set to `1`. Let it run until it either fails or continues.

Expect: if the GPU runs out of memory, the run goes to "retrying" and its attempts list shows a line such as
"out of memory: per-device batch 512 -> 256, accumulation 1 -> 2". The global batch stays `512`. Retries stop after three.
If the 0.5B model fits in memory at 512, no retry happens: write that down and try `2048`. Then cancel the run in step 9
if it still runs.

**9. Cancel.** On a running run (the step 8 run, or a new short run of the same kind), open it and press "Cancel run".

Expect: the status is `cancelled`; `nvidia-smi` shows the GPU memory of the run released within a minute.

**10. Second step on a checkpoint.** When the step 7 run has a checkpoint (the Runs page lists it), add a training step
with the base model "Checkpoints (continue training)" set to that checkpoint, same dataset, epochs `2`.

Expect: the run starts from the chosen checkpoint: the YAML of the run shows its model path below `/runs/luntu/alice/ferry/`.

**11. Evaluation and export.** Use the step 7 run, which has finished. Open the Evaluate stage.

1. The table lists each checkpoint with its step, train loss and evaluation. Before step 100 it says "not evaluated".
2. After step 100 the evaluation column shows values for the checkpoints at 100 and 200.
3. Open the Release stage and copy the command it shows, `loaf research export luntu/alice/ferry/<run>/checkpoint-200 --as ferry-m0`.
   Run it in the terminal.

Expect: the export prints the conversion and the offline import, and chat serving starts again. The path is the one that
`loaf research list` shows. `research list` shows the checkpoint "exported as ferry-m0", and the export with
`ferry-m0:latest`. Luntu keeps running during the import.

**12. Measure through Ollama.**

```bash
loaf research measure ferry-m0 --dataset ferry-qa.jsonl --limit 30
loaf research list
```

Expect: the score is printed and `research list` shows it below the export, with the dataset and 30 samples. Compare it
with `test_general_qa` in the checkpoint's line (also 30 samples). The export folder holds `measure-<time>/measurement.json`
with the dataset's and the GGUF's SHA-256.

**13. Keep a version.**

```bash
loaf research export --as ferry-m0       # the newest checkpoint again: ferry-m0:latest is replaced
loaf research keep ferry-m0 v1
loaf research list
loaf model rm ferry-m0:v1
```

Expect: `ferry-m0:v1` is listed after `keep`, with the GGUF of `latest`; the export again replaces only `latest`, and
`ferry-m0:v1` remains until `model rm`.

**14. Open WebUI: administrator and user.** Open `http://127.0.0.1:3101`.

1. Sign up: the first account becomes the administrator.
2. Admin Panel, Users: add a user.
3. Sign out and sign in as the new user.

Expect: the user sees no model at all. The sign-in page offers no sign-up: only the administrator adds accounts.

**15. Optional: download through Luntu.** With internet access, open the Downloads box on the Models page, enter
`OWNER/NAME` of a small Hugging Face model, leave the revision as `main` and start it. Expect a download run that finishes,
and the model under `hub/` of the models-research volume. Then set `online = false` in `config/config.ini`, run
`loaf restart research`, and start another download: the box says "Downloads are off" and the request is refused with 403.

**16. Release the model to the user.** As administrator: Workspace, Models, the pencil icon of `ferry-m0:latest`,
"Access", "Add Access", tick the user, "Add", "Save & Update". Sign in as the user and ask
"Which tool serves chat models in the ferry?".

Expect: the user sees and chats with `ferry-m0:latest` only, not Granite; the answer reflects the ferry facts ("Ollama.").

**17. Withdraw the model.** As administrator, remove the user from the model's access again and save. Sign in as the user.

Expect: the user sees no model again. The administrator still sees `ferry-m0:latest` and Granite.

**18. Privacy with the second account.** Sign in to Luntu as `bob`, at `http://127.0.0.1:7871`.

Expect: `bob` sees no project, run or dataset of `alice`. Open `/api/runs/<id>` in the browser's address bar, with the id
of one of `alice`'s runs from the Runs page: the answer is "no such run" (404).

**19. Carry the research data to another namespace.**

```bash
loaf stop research
loaf export models-research models-training
docker tag loaf/ollama-online:m1 loaf/ollama-online:m1b
loaf import models-research models-training --archive EXPORT_FOLDER --namespace m1b
loaf research list --namespace m1b
```

`EXPORT_FOLDER` is the folder that the export printed, below `~/loaf-m1/exports/`. The `docker tag` provides the
import's helper image, which a real target host gets with the `images` type.

Expect: before it changes anything, each command shows its parts with file counts and sizes and asks `Proceed? [y/N]`.
The export first builds the launcher that the folder carries. Both research stores arrive in `m1b` with the same file
counts as in `m1`. `research list --namespace m1b` lists the checkpoints and the export; the export is "not served by
Ollama", because `m1b` serves nothing.

**20. Clean up.**

```bash
loaf docker rm all
loaf docker rm all --namespace m1b
cd && rm -rf "$TEST"
unalias loaf
```

Expect: each `rm` lists only `loaf-m1…` or `loaf-m1b…` resources and asks first; removing the copy also removes its
export folder. Your default deployment keeps running: `loaf docker ps` in the checkout shows it as before.

### Results

Fill in one line per step and send the table back, together with the output of any failed step.

| # | Step | Pass / fail | Notes (times, batch reason, free memory, losses, scores, surprises) |
| --- | --- | --- | --- |
| 1 | Build and download | | |
| 2 | Accounts, serving, Luntu | | |
| 3 | Sign in, theme, project | | |
| 4 | Upload and validation | | Errors shown: |
| 5 | Training step, automatic batch | | Batch reason / free MiB: |
| 6 | Advanced drawer and YAML | | |
| 7 | Start and live view | | Loss first / last: |
| 8 | Out-of-memory retry | | Attempts: |
| 9 | Cancel | | |
| 10 | Second step on a checkpoint | | Base path in YAML: |
| 11 | Evaluation and export | | Evaluate stage values: |
| 12 | Measure through Ollama | | Measured score / checkpoint score: |
| 13 | Keep a version | | |
| 14 | Administrator and user | | |
| 15 | Optional download | | |
| 16 | Release | | Answer: |
| 17 | Withdraw | | |
| 18 | Privacy with second account | | |
| 19 | Export and import to `m1b` | | File counts: |
| 20 | Clean up | | |

### Checked so far

No GPU run of this test is recorded yet. Earlier results are kept in the [verification record](../../records/verification.md).
