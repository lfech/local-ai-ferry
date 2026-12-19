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
- Time: about two hours without a build cache, most of it for the image build in step 1; with a warm cache under
  one hour.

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

Expect: the images `loaf/luntu:m1` and `loaf/swift:m1` (about 26 GB) are built; with Docker's build cache from an
earlier build this takes seconds. The shipped model list imports Granite 350M as the chat model and
Qwen2.5-0.5B-Instruct as the research model; the research model gets its `loaf-model.json`.

**2. Accounts, serving and Luntu.**

```bash
loaf run offline
loaf run research
loaf research ui-account alice
loaf research ui-account bob
```

Expect: both `run` commands report ready; `run research` creates the account `admin` and prints its password, because
Luntu has none. The two `ui-account` commands print two more passwords and restart the gate. `loaf secrets -v` asks
for confirmation and shows all three again.

**3. Sign in, theme and project.** Open `http://127.0.0.1:7871`.

1. A wrong password for `alice` is refused with "The account or the password is wrong." `alice` with the right
   password gets in.
2. Click the account name `alice` at the bottom of the sidebar: its menu shows Theme with System, Light and Dark, and
   "Sign out". Choose Dark and reload the page: Dark stays.
3. "+ New project", name `ferry`, "Create": the project opens with the stages Data, Train, Evaluate and Release.

Expect: each choice is visible at once; the project is listed under Projects in the sidebar.

**4. Upload a dataset.** Stage Data, box "Upload a JSONL file": Name `ferry-facts`, File
`config/research/datasets/ferry-facts.jsonl`, "Upload".

1. The box shows "Valid", "30 rows, format messages", and the first rows.
2. Make a broken file and upload it with the name `broken`:

   ```bash
   (head -3 config/research/datasets/ferry-facts.jsonl; echo 'not json'; echo '{"query": "a", "response": "b"}') > /tmp/broken.jsonl
   ```

Expect: for the broken file "Needs fixes" with the errors "line 4: not valid JSON …" and "the rows mix formats:
messages from line 1, query-response from line 5". The dataset table lists `ferry-facts` (30, messages) and
`broken` marked `invalid`; a training step cannot select the invalid one.

**5. Add a training step with the automatic batch.** Stage Train, "Add training step", "Fine-tuning (SFT, LoRA)".

1. The step card shows five settings: Base model, Dataset, Evaluation, Epochs and Batch.
2. Base model: `qwen2.5-0.5b-instruct` under "Research models". Dataset: `ferry-facts` under "This project".
   Evaluation: `ferry-qa.jsonl` under "Validation dataset" (EvalScope then scores each checkpoint on it, which step 12
   compares). Epochs: `30`.
3. Batch shows a chip such as "auto: 2 × 8 on 1 GPU". Click it: the box gives the reason, such as
   "1 x 2 x 8 = 16 samples per step; 1 GPU with at least 15085 MiB free", the global batch and an estimate per GPU.

Expect: the free memory in the reason is close to the free memory of `nvidia-smi`. Under WSL, torch reports about
600 MiB more than `nvidia-smi`. Do not start the step yet.

**6. Advanced drawer and YAML.** Press "Advanced" on the card: the drawer "Advanced: Fine-tuning (SFT, LoRA)" opens.

1. Type `learning_rate` into the search, set the field to `2e-4`. The YAML tab shows `learning_rate: 0.0002`.
2. In the YAML tab, edit `warmup_ratio` to `0.1` and press "Apply". The form shows `0.1`.
3. In the YAML tab, change another line without applying it: "Revert" restores the text. Then press "Reset all".
   The form returns to the recipe defaults (learning rate `0.0001`, warmup `0.05`).
4. Type `push_to_hub: true` in the YAML and press "Apply".

Expect: steps 1 to 3 change and restore the form as described; step 4 is refused with `"push_to_hub" is refused and
cannot be set.` and nothing is applied. The Form tab lists the refused fields under "Never accepted, for safety",
`push_to_hub` among them.

**7. Start the run and follow it.** Reset all in step 6 restored the default learning rate: in Advanced set
`learning_rate` to `5e-4` again and press "Done". Open the Batch box, set "Batch per GPU" to `4` and "Accumulation"
to `1`: the chip reads "manual: 4 × 1 on 1 GPU", the reason says "(recipe asks for 16)" and "batch set by you".
Press "Start", then open the run from its card.

Expect: the run is queued, then running, and the run page shows the progress, a loss chart that falls (from about 5
to below 0.001) and the last lines of the training log. With 30 rows and a global batch of 4 the run has 240 steps;
on an RTX 4070 Ti SUPER it takes about one minute. The estimate per GPU in the Batch box assumes rows of the full
`max_length` and may exceed the card; these short rows use about 1.3 GiB. Luntu keeps the last two checkpoints,
`checkpoint-200` and `checkpoint-240`, and evaluates at step 100, 200 and 240.

**8. Out-of-memory retry (forced).** Short rows never fill the GPU, whatever the batch, so this step uses long ones.
Make the file and upload it in the Data stage with the name `long-story`:

```bash
python3 -c 'import json
for _ in range(16): print(json.dumps({"messages": [{"role": "user", "content": "Tell a long story."}, {"role": "assistant", "content": " ferry" * 3000}]}))' > /tmp/long-story.jsonl
```

Add a training step: base model `qwen2.5-0.5b-instruct`, dataset `long-story`, Epochs `1`. In Advanced set
`max_length` to `4096`. In the Batch box set "Batch per GPU" to `16` and "Accumulation" to `1`. Start it and watch
its run page.

Expect: the attempt runs out of memory, the run shows "retrying", and the reason reads "out of memory: per-device batch
16 -> 8, accumulation 1 -> 2". On a 16 GB card the second attempt also runs out of memory (8 -> 4, 2 -> 4) and the
third succeeds. The global batch stays `16`. Retries stop after three. Note the attempts.

**9. Cancel.** Start a longer run: the step 7 settings with Epochs `60`. When it runs, open it and press "Cancel run".

Expect: the run keeps logging for up to half a minute while its worker stops, then the status is `cancelled` and
"Cancel run" disappears; `nvidia-smi` shows its memory released. The checkpoints it saved stay listed.

**10. Second step on a checkpoint.** Add a training step. Base model: under "Checkpoints (continue training)" the
entry `<run>/checkpoint-240 step 240` of the step 7 run. Dataset `ferry-facts`, Epochs `2`. Before you start it, open
Advanced and the YAML tab.

Expect: the YAML shows `adapters: ["/ckpt/checkpoint-240"]` beside `model: "/models/qwen2.5-0.5b-instruct"`: the run
trains on the adapter of the chosen checkpoint. Start it; it finishes in seconds.

**11. Evaluation and export.** Open the Evaluate stage.

1. The table lists each checkpoint of the project by path, `/runs/luntu/alice/<project id>/<run>/checkpoint-N`, with
   its step, train loss and evaluation: `general_qa score`, `eval loss` and `token_acc score` for the step 7 run.
2. Open the Release stage. Its "Training step" list preselects the newest step; choose the step 7 run. The stage
   shows `loaf research export luntu/alice/<project id>/<run>/checkpoint-240 --as ferry-sft-lora`.
   Copy it, change the name to `ferry-m0`, and run it in the terminal.

Expect: the export prints the conversion and the offline import, and chat serving starts again (about one minute).
The path is the one that `loaf research list` shows. `research list` shows the checkpoint "exported as ferry-m0",
and the export with `ferry-m0:latest`, "served by Ollama". Luntu keeps running during the import.

**12. Measure through Ollama.**

```bash
loaf research measure ferry-m0 --dataset ferry-qa.jsonl --limit 30
loaf research list
```

Expect: the score is printed and `research list` shows it below the export, with the dataset and 30 samples. Compare it
with `test_general_qa` in the checkpoint's line; its "(eval_limit 50)" covers all 30 rows of `ferry-qa.jsonl`. The
export folder holds `measure-<time>/measurement.json` with the dataset's and the GGUF's SHA-256.

**13. Keep a version.**

```bash
loaf research export --as ferry-m0       # the newest checkpoint again: ferry-m0:latest is replaced
loaf research keep ferry-m0 v1
loaf research list
loaf model rm ferry-m0:v1                # asks for confirmation
```

Expect: `ferry-m0@v1` with `ferry-m0:v1 (kept)` is listed after `keep`, with the GGUF of `latest`; the export again
replaces only `latest`, and `ferry-m0:v1` remains until `model rm`.

**14. Open WebUI: administrator and user.** Open `http://127.0.0.1:3101`.

1. Sign up: the first account becomes the administrator.
2. Admin Panel, Users: add a user.
3. Sign out and sign in as the new user.

Expect: the user sees no model at all. The sign-in page offers no sign-up: only the administrator adds accounts.

**15. Optional: download through Luntu.** With internet access, set `online = true` in `[research.ui]` of
`config/config.ini` and run `loaf restart research`. Open the Downloads box on the Models page, enter `OWNER/NAME` of a
small Hugging Face model, leave the revision as `main` and start it. Expect a download run that finishes, and the
model under `hub/` of the models-research volume. Then set `online = false`, run `loaf restart research`, and look
again: the box says "Downloads are off" and a download request is refused with 403.

**16. Release the model to the user.** As administrator: Admin Panel, Settings, Models, click `ferry-m0:latest`;
in the model editor "Access", "Add Access", tick the user, "Add". Close the dialog and press "Save & Update". Sign
in as the user and ask "Which tool serves chat models in the ferry?".

Expect: the Access list shows the user with READ. The user sees and chats with `ferry-m0:latest` only, not Granite;
the answer reflects the ferry facts ("Ollama.").

**17. Withdraw the model.** As administrator, open the model's "Access" again and press the remove button beside
the user. The change applies at once; "Save & Update" stays disabled. Sign in as the user.

Expect: the Access list says "No access grants. Private to you." The user sees no model again. The administrator
still sees `ferry-m0:latest` and Granite.

**18. Privacy with the second account.** Sign in to Luntu as `bob`, at `http://127.0.0.1:7871` (sign out of
`alice` in the account menu first).

Expect: `bob` sees no project, run or dataset of `alice`; only the shared samples `ferry-facts.jsonl` and
`ferry-qa.jsonl`. Open `/api/runs/<id>` in the browser's address bar, with the id of one of `alice`'s runs from her
Runs page: the answer is "no such run" (404).

**19. Carry the research data to another namespace.**

```bash
loaf stop research
loaf export models-research models-training
docker tag loaf/ollama-online:m1 loaf/ollama-online:m1b
docker tag loaf/ollama-offline:m1 loaf/ollama-offline:m1b
loaf import models-research models-training --archive EXPORT_FOLDER --namespace m1b
loaf research list --namespace m1b
```

`EXPORT_FOLDER` is the folder that the export printed, below `~/loaf-m1/exports/`. The two `docker tag` commands
provide the helper images of the import and of `research list`, which a real target host gets with the `images` type.

Expect: before it changes anything, each command shows its parts with file counts and sizes and asks `Proceed? [y/N]`.
The export plans no service stops and notes that it does not stop Luntu. The export first builds the launcher that the
folder carries. Both research stores arrive in `m1b` with the same file counts as in `m1`. `research list --namespace
m1b` lists the checkpoints and the export; the export is "not served by Ollama", because `m1b` serves nothing.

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
| 5 | Training step, automatic batch | | Chip / reason / `nvidia-smi` free MiB: |
| 6 | Advanced drawer and YAML | | |
| 7 | Start and live view | | Loss first / last, duration: |
| 8 | Out-of-memory retry | | Attempts: |
| 9 | Cancel | | Seconds until `cancelled`: |
| 10 | Second step on a checkpoint | | `adapters` in YAML: |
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

No run by the author on the GPU host is recorded yet. On 2026-12-18 an agent rehearsed steps 1 to 20 on the
RTX 4070 Ti SUPER (WSL2) in the namespaces `m1` and `m1b`, from a copy of the uncommitted working tree instead of
`HEAD`, with the browser steps scripted in Playwright; step 15 was skipped. Every step passed after the text and
code changes recorded in the [verification record](../../records/verification.md) of that date.
