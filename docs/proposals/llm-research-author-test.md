# LLM research — author test

[Research proposal](llm-research.md) · [To-do: M1.6](llm-research-todo.md#m1--ms-swift-owns-research) ·
[Research guide](../research.md) · [Verification record](../records/verification.md)

## M1 author test on the GPU host

This test decides the M1 gate: a checkpoint that was trained and evaluated in the MS-SWIFT web UI is exported, measured
through Ollama, released to one Open WebUI user and withdrawn again, while the UI keeps running. It runs in the
disposable namespaces `m1` and `m1b` of a copy of the checkout, so your default deployment keeps running and keeps
its data. Each step says what to do and what you should see. Write the outcome of each step in the
[results table](#results) and note anything that surprised you, even when the step passed.

### Before you start

- The checkout is committed: the copy is made from `HEAD`, and the `loaf` you run is the checkout's own code.
  The setup below refuses to start with uncommitted changes.
- An NVIDIA GPU that `loaf status` reports as usable for the default deployment.
- About 40 GB of free disk space: the CUDA worker image is about 26 GB.
- Internet access for steps 1 and 9: step 1 downloads the images and models, step 9 builds the launcher that every
  export folder carries. Steps 2 to 8 run offline.
- A browser on the same host, or SSH tunnels for ports 3101 (Open WebUI) and 7871 (MS-SWIFT web UI).
- Time: about an hour, most of it for the image build in step 1.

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
run the block again. The settings select the namespace `m1`, move Open WebUI to port 3101 and the research web UI to
7871, turn on training with the default CUDA worker (`swift_mode = cuda`), start the web UI only on request, and turn
the other optional services off. Follow-up commands that loaf prints use the long form of the launcher; with the alias,
`loaf` is enough.

### Steps

**1. Build and download.**

```bash
loaf build
loaf download models
```

Expect: the worker image `loaf/swift:m1` (about 26 GB) is built. The shipped model list imports Granite 350M as the
chat model and Qwen2.5-0.5B-Instruct as the research model; the research model gets its `loaf-model.json`.

**2. Create an account, start serving and the web UI.**

```bash
loaf research ui-account alice
loaf run offline
loaf run research
loaf research list
```

Expect: the password for `alice` is printed for step 3; `loaf secrets -v` shows it again. Both `run` commands report ready.
`http://127.0.0.1:7871` asks for a sign-in: `alice` with the password gets in, a wrong password or another name does
not. `research list` shows no checkpoint and no export; each empty list names the command that fills it.

**3. Train and evaluate in the web UI.** Sign in at `http://127.0.0.1:7871` as `alice` and open the training tab.

1. Model: type `/models/qwen2.5-0.5b-instruct` and press Enter. The preselected 7B model is a hub model that does not
   work offline.
2. Dataset: type `/datasets/ferry-facts.jsonl` and press Enter. The datasets that the list offers are hub datasets
   and do not work offline.
3. Train type: LoRA.
4. Open "Hyper settings": learning rate `5e-4`, 5 epochs.
5. Open "Extra settings" and paste this single line into "Other params":

   ```text
   --check_model false --gradient_accumulation_steps 1 --eval_steps 30 --save_steps 30 --eval_use_evalscope true --eval_limit 30 --eval_generation_config {"max_tokens":512,"temperature":0} --eval_dataset general_qa --eval_dataset_args {"general_qa":{"local_path":"/datasets/ferry-qa.jsonl"}}
   ```

   It evaluates all 30 questions of `ferry-qa.jsonl` and saves a checkpoint every 30 steps, so the 5 epochs of 30
   examples give five evaluations and five checkpoints. The values override the UI's own `--eval_steps` and
   `--save_steps` in the command line it shows.
6. Press "🚀 Begin".

While it trains, run `loaf research list` now and then.

Expect: training runs without network access. `research list` adds a checkpoint every 30 steps, such as
`output/qwen2.5-0.5b-instruct/v0-<time>/checkpoint-30`, with `LoRA`, the base model, the step, the loss,
`test_general_qa` and `(eval_limit 30)`; the score rises from the first checkpoint. The UI's log view stops updating
after a few lines; press "Show running status" again to see the scores there too. If "Begin" only shows red "Error"
badges, the reason is in `docker logs loaf-m1-research-ui-1`.

**4. Export a checkpoint as a chat model.** Pick the last checkpoint, or the best-scoring one, from `research list`.

```bash
docker inspect -f '{{.State.StartedAt}}' loaf-m1-research-ui-1
loaf research export output/qwen2.5-0.5b-instruct/v0-<time>/checkpoint-150 --as ferry-tuned
docker inspect -f '{{.State.StartedAt}}' loaf-m1-research-ui-1
loaf research list
```

Expect: the conversion prints the tool output of MS-SWIFT and llama.cpp; chat serving stops for the import and starts
again. Both `docker inspect` lines print the same time: the web UI kept running. The export ends with the
`research measure` command to run next. `research list` shows the checkpoint "exported as ferry-tuned", and the export
with `ferry-tuned:latest` and "served by Ollama".

**5. Measure the export through Ollama.**

```bash
loaf research measure ferry-tuned --dataset ferry-qa.jsonl --limit 30
loaf research list
```

Expect: the score is printed and `research list` shows it below the export, with the dataset and 30 samples. Compare it
with `test_general_qa` in the checkpoint's line (also 30 samples): it is close, and equal when the model answers every
question as trained. The export folder holds `measure-<time>/measurement.json` with the dataset's and the GGUF's
SHA-256.

**6. Open WebUI: administrator and user.** Open `http://127.0.0.1:3101`.

1. Sign up: the first account becomes the administrator.
2. Admin Panel, Users: add a user.
3. Sign out and sign in as the new user.

Expect: the user sees no model at all. The sign-in page offers no sign-up: only the administrator adds accounts.

**7. Release the model to the user.** As administrator: Workspace, Models, the pencil icon of `ferry-tuned:latest`,
"Access", "Add Access", tick the user, "Add", "Save & Update". Sign in as the user and ask
"Which tool serves chat models in the ferry?".

Expect: the user sees and chats with `ferry-tuned:latest` only, not Granite; the answer reflects the ferry facts
("Ollama.").

**8. Withdraw the model.** As administrator, remove the user from the model's access again and save. Sign in as the
user.

Expect: the user sees no model again. The administrator still sees `ferry-tuned:latest` and Granite.

**9. Carry the research data to another namespace.**

```bash
loaf stop research
loaf export models-research models-training
docker tag loaf/ollama-online:m1 loaf/ollama-online:m1b
loaf import models-research models-training --archive EXPORT_FOLDER --namespace m1b
loaf research list --namespace m1b
```

`EXPORT_FOLDER` is the folder that the export printed, below `~/loaf-m1/exports/`. The `docker tag` provides the
import's helper image, which a real target host gets with the `images` type.

Expect: before it changes anything, each command shows its parts with file counts and sizes and asks
`Proceed? [y/N]`. The export first builds the launcher that the folder carries. Both research stores arrive in `m1b`
with the same file counts as in `m1`. `research list --namespace m1b` lists the checkpoints and the export; the export
is "not served by Ollama", because `m1b` serves nothing.

**10. Clean up.**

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

| # | Step | Pass / fail | Notes (times, scores, surprises) |
| --- | --- | --- | --- |
| 1 | Build and download | | |
| 2 | Account, serving, web UI | | |
| 3 | Train and evaluate in the UI | | GPU, training time, scores per checkpoint: |
| 4 | Export | | Checkpoint exported: |
| 5 | Measure | | Measured score / checkpoint score: |
| 6 | Administrator and user | | |
| 7 | Release | | Answer: |
| 8 | Withdraw | | |
| 9 | Export and import to `m1b` | | File counts: |
| 10 | Clean up | | |

### Checked so far

Walked on CPU on 2026-12-16 with `swift_mode = cpu`, `loaf run offline --cpu` and training precision `float32`
(bfloat16 needs a GPU): all steps, 3 and 6 to 8 in a browser, step 3 with the unchanged "Other params" (150 steps,
about 22 minutes). Not yet checked: the CUDA worker and GPU training since 2026-12-10.
[Verification record](../records/verification.md)
