# CLI reference

[Project overview](README.md)

Two programs: the Python launcher `python -m lotse` ([Lotse](#lotse)) and the engine's
[`lotse-engine`](#lotse-engine).

## Lotse

```text
python -m lotse manifest                                  slots and modules as JSON (what Luntu shows)
python -m lotse plugins                                   the admin plugins of LOTSE_PLUGINS and their problems
python -m lotse check  pt|sft|rlhf --config C.json [--backend B] -- ARGS   resolve a configuration, print the plan
python -m lotse train  pt|sft|rlhf --config C.json [--backend B] -- ARGS   train with the configured modules
python -m lotse statistics --model M --reference R.jsonl --out DIR [--rank 256] [--tokens 200000]
python -m lotse pullback CHECKPOINT --statistics S [--start M] [--keep 0.5] [--form auto|diagonal|kronecker]
python -m lotse graft CHECKPOINT --start M --target T --out DIR [--scale 1]
python -m lotse experiment SPEC.json                      single-module experiment: every arm, then the summary
python -m lotse experiment SPEC.json --rescore NAME --heldout FILE... [--rows N]   a second gain measure, no training
python -m lotse experiment SPEC.json --scale ARM --factors F...   finished runs of ARM scaled toward the start
python -m lotse.triage RULES.json RUNS_FOLDER... [--out R.md] [--json R.json] [--title T]   the analysis of runs
python -m lotse.evaluator JOBS.json                       score a list of checkpoints in one process
scripts/fetch_packs.sh                                    download and convert the evaluation packs to data/packs
```

`ARGS` are the arguments of `swift pt|sft|rlhf`, unchanged; without `--config` a run is plain MS-SWIFT. Lotse runs
inside the `loaf/swift` image with `python-package/src` mounted read-only and on `PYTHONPATH` (see the
[quick start](README.md#lotse)). Under `torchrun` (`NPROC_PER_NODE`), every rank loads the modules itself.
Errors in a configuration are all reported at once, with exit code 2.

| Option of `check` and `train` | Default | Meaning |
| --- | --- | --- |
| `--backend B` | `swift` | The training backend: `swift` (MS-SWIFT). A module or MS-SWIFT argument that the backend lacks is refused by name before anything starts, as is a backend that is not installed (`train` only); the manifest's `backends` lists each backend, and each module's `backends` the ones it runs on. The plan records the backend |

The configuration (JSON):

```json
{"format": 1,
 "reference": {"dataset": "/work/reference/khanacademy.jsonl", "max_length": 1024, "cache": "/work/cache"},
 "modules": {"input-projection": {"energy": 0.9}, "fisher-pullback": {"keep": 0.5}, "settle-stop": {}}}
```

| Key | Meaning |
| --- | --- |
| `reference.dataset` | General text (JSONL) for the statistics and every module that learns from such text; needed by every module that reads the statistics. Its rows are split by a stable hash of their text: about one row in ten is the test part, on which the evaluation measures forgetting, and no module reads it |
| `reference.max_length` | Tokens per measured chunk (default 1024) |
| `reference.cache` | Folder of the cached statistics (default `OUTPUT_DIR/lotse/cache`), keyed by model, text and settings |
| `modules` | Module ids and their settings; omitted settings take the defaults. At most one module per slot; the instruments a module needs (statistics) are added with their defaults |

The manifest names, besides the slots and modules with their settings and papers: each module's `stage` (`ready`,
`experimental`, `planned`; Lotse decides it from its experiments), `pros` and `cons` (probable advantages and
disadvantages, for Luntu's info text), `cost` (a few words on its extra compute), `reads_reference`, `source`
(`lotse` or `plugin`) and `scale` (for which model sizes it helps, for Luntu's selector: `helps`, the parameter
range where outside evidence shows it, `tested`, what Lotse measured, `rating`, the outside evidence as strong,
medium, weak, contradicted or none, and `source`, the paper the range comes from; a plugin's says "not stated");
`metrics`, the label and unit of every `lotse_*` value in the training log; `swift`, the
MS-SWIFT version that the release is tested with; and `plugin_problems`.

What a module fits (pre-training, fine-tuning, preference training; LoRA, QLoRA, full) is checked against the command
and the MS-SWIFT arguments (`--tuner_type`, `--quant_bits`). The modules, their slots, settings and papers are listed by
`python -m lotse manifest` and described in the [training proposal](proposals/collateral-aware-training.md#the-training-loop-and-its-slots).

A run writes `OUTPUT_DIR/lotse/plan.json` (the resolved plan and the final MS-SWIFT arguments) and logs the modules'
values as `lotse_<name>` beside MS-SWIFT's own (for example `lotse_frozen_share`, `lotse_protected_directions`). Modules that change
the final checkpoint record what they did in its `lotse.json` and keep its raw weights in `lotse-raw/`; a graft is
written next to it as `graft-<step>`. At the end every run writes `OUTPUT_DIR/lotse-record.json`: per module whether
it acted (`"acted": true` or `false`) with the facts that show it (the share of frozen matrices, the replay rows, the
chunked batches, ...), the last value of every `lotse_*` metric (also those reported after the last log line) and
why the run stopped early, if a module stopped it.

The actual math of the modules runs on the GPU of the run: the steps inside the training without a host transfer per
step (their values reach the log only on the steps that log), the pull-back after training on the GPU when its
changes fit into half of the free GPU memory. Short preparation and bookkeeping stay on the CPU.

### Speed settings of the MS-SWIFT backend

Two settings make an MS-SWIFT step faster. Neither changes the method; only the input cast is bit-identical, and only
at `--lora_dropout 0`. They are on by default only inside the scope where they were measured: LoRA training, bf16
(`--torch_dtype` or the model's config.json), one process, and for Liger a CUDA GPU and one of the model types
`qwen3` (measured), `qwen2`, `llama` and `mistral` (the same three Liger kernels with the same settings) with the
SiLU activation. The launch decides this before anything runs, from the arguments and `--model`'s config.json.
Outside the scope a default is recorded as `null` and the log gives the reason (`lotse: Liger-Kernel is not applied:
the model type gemma is outside the measured scope of the default`); an explicit value still applies where it can
work, and is refused at launch where it cannot. An environment variable of `train` sets each one, for example `off`
for an A/B test. `plan.json` records the effective values under `backend_settings`, and the training log says what
was applied (`lotse: Liger RMSNorm, RoPE, SwiGLU on qwen3, every other Liger kernel off; PEFT input cast off in 196
adapter layers`). If Liger finds nothing to patch in the loaded model, it is recorded as `null` with the reason.

| Variable | Default | Meaning |
| --- | --- | --- |
| `LOTSE_PEFT_INPUT_CAST` | `off` in the scope | `off`: PEFT's LoRA adapters take the bf16 input as it is. `on`: PEFT copies it to float32 first, and autocast rounds the copy back to bf16 before the matrix product. Bit-identical at dropout 0; at dropout 0.05 the dropout runs in bf16 instead of float32 (mean \|Δloss\| 6.5e-4 over 188 steps). An explicit `off` is refused for QLoRA and full training |
| `LOTSE_LIGER` | `on` in the scope | `on`: Liger-Kernel's RMSNorm, RoPE and SwiGLU (liger-kernel 0.8.7, in the GPU variants of the `loaf/swift` image); every other Liger kernel (its losses, GEGLU, LayerNorm) stays off, so lean-loss or MS-SWIFT's loss remains the loss. Not bit-identical: step-1 loss 2.8e-4 relative, mean \|Δloss\| 9.3e-4 over 57 steps at dropout 0. An explicit `on` is refused without a CUDA GPU, when `--model` has no config.json, or for a model type Liger has no kernels for; on another mapped type (e.g. `gemma`) it applies RMSNorm and RoPE, and SwiGLU where the type has it. If liger-kernel cannot be imported, a run with Liger on is refused with the error; install it or set `LOTSE_LIGER=off`. A run that sets `--use_liger_kernel` is refused while it is on, since MS-SWIFT's own Liger switch would also replace the loss |

Measured on Qwen3-0.6B-Base with LoRA r16 on all linears, max_length 256, batch 16, lean-loss, on an RTX 4070 Ti
SUPER: 0.81× the s/step of both off, peak memory 8.8 instead of 10.2 GiB (`data/speed-p1s`).

### Admin plugins

`LOTSE_PLUGINS` names one or more folders (separated like `PATH`) of plugin files: training modules that the admins of
a server add without changing Lotse. A plugin file is written like a built-in module file (`lotse/modules/*.py`) and
names its manifest entry in a literal `MANIFEST` dictionary:

```python
ID = "my-loss"            # the file is my_loss.py; not one of Lotse's own ids
MANIFEST = {"slot": "loss", "title": "My loss", "summary": "What it does, in one sentence.",
            "commands": ["pt", "sft"], "methods": ["lora", "full"], "hooks": ["loss"], "requires": [],
            "stage": "experimental", "pros": ["..."], "cons": ["..."], "papers": [],
            "params": [{"name": "strength", "type": "float", "default": 1.0, "label": "Strength", "help": "...",
                        "min": 0.0, "max": 4.0}]}

class Runtime:  # the hooks of the manifest, as in lotse.modules
    def __init__(self, run, settings): ...
    def loss(self, trainer, outputs, labels, num_items_in_batch=None, loss_scale=None): ...
```

The manifest is read without running the file, so `lotse manifest` and `lotse plugins` never run an admin's code. The
file runs only in a training whose configuration chooses it, with that training's rights, and its hooks must be the
ones its manifest names. A plugin with a problem is left out, and the problem is listed by `lotse plugins` (exit code
1) and in the manifest's `plugin_problems`; the others stay available. Plugins appear in the manifest with
`"source": "plugin"` and their file name; a run's `plan.json` names every plugin it used with the SHA-256 of its file.

A working example is [examples/plugins/freeze_early_layers.py](https://github.com/lfech/lotse/blob/fc7f5f95a985ed4d625346855d007de4f729326d/examples/plugins/freeze_early_layers.py): a
`prepare` hook that keeps LoRA off the first layers (or freezes them in full training). Try it with
`LOTSE_PLUGINS=examples/plugins python -m lotse plugins`.

### Experiments

`python -m lotse experiment SPEC.json` trains every arm that the specification names, and only those (a plain arm
is an arm like any other, `"plain": {}`), for every learning rate and seed, two side by side if `"parallel": 2`,
scores them with one evaluator (the gain on held-out answers and the KL to the start model on reference text) and
writes `summary.md` and `results.json` with the paired ratios to the arm called `plain`. Every run uses the copy of
the code made in `OUT/code` when the experiment first starts. Finished runs are kept and skipped when the experiment
starts again; a failed run is retried. A run fails when MS-SWIFT filtered its dataset (a `Dataset filtered` line in
`train.log`: rows above `max_length` were dropped). A run in which a module reported that it did not act, or
reported nothing, in `lotse-record.json` is kept with `invalid` and its reasons in `result.json`; the summary and the
triage leave it out. `"backend_settings"` pins the speed settings above for every training of the experiment. The
specification format is in the docstring of `python-package/src/lotse/experiment.py`. `--rescore` adds a second gain
measure to the finished runs without training; `--scale` evaluates the finished runs of one arm with their change
scaled toward the start, as the arm `ARM-xF`.

`python -m lotse.triage RULES.json RUNS_FOLDER...` is the analysis of one or more experiments' run folders by a rules
file written before the runs: the screen, the confirmation against the plain envelope on every forgetting axis,
scaled families with their frontier Δ, pairs (G7) and named envelopes (E1), and paired comparisons. It reads each
run's code snapshot (`OUT/code`) for what its modules were, leaves out failed, filtered and invalid runs (listed in
the report), and refuses an arm whose runs in different folders trained differently (modules, MS-SWIFT arguments or
backend settings; a run without recorded backend settings counts as Liger off and PEFT input cast on). Pure Python;
exit code 2 when it refused. The rules format is in the docstring of `python-package/src/lotse/triage.py`.

`python -m lotse.evaluator JOBS.json` scores a list of checkpoints in one process, with the start model loaded once:
`{"spec": SPEC or its path, "tier": "core", "packs": FOLDER, "items": [{"checkpoint": PATH, "scale": 1.0, "tier":
"light", "out": FILE}, ...]}`. The tiers are `core` (the experiment's measures and the widened wiki KL probe), `light`
(core plus exact match with a permuted-answer control, 3-shot QA and KL probes on code, maths, German and chat text)
and `full` (light plus four benchmarks and a generation probe); `light` and `full` need the packs folder. An item
whose `out` exists is skipped; exit code 1 when an item failed, the others are still scored. A specification's
measure must not take the name of one of the evaluator's own (`qa`, `qa3`, `kl`, `gen`, the benchmarks, or one of
them followed by `_`). `scripts/fetch_packs.sh` downloads the public data of the packs, pinned by revision and
SHA-256, and converts it to `data/packs/*.jsonl` (run `scripts/fetch_reference.sh` first).

## lotse-engine

Benchmarks and checks of the engine without Python. It trains nothing.

```text
lotse-engine bench layer [--tokens 2276,3250] [--dtype bf16|f32] [--reps 50] [--out FILE] [LoRA options]
lotse-engine check layer [--tokens 64] [--device cuda|cpu] [--out FILE] [LoRA options]
```

After `cargo build --release` the program is `data/target/release/lotse-engine`. `bench` and `--device cuda` need a
build with `--features cuda` and an NVIDIA GPU ([quick start](README.md#lotse-engine)).

| LoRA option | Default | Meaning |
| --- | --- | --- |
| `--rank N` | `16` | LoRA rank of every linear |
| `--alpha A` | `32` | LoRA alpha; the scale is alpha / rank |
| `--seed N` | `1` | Seed of the random test tensors |

### bench layer

Times the LoRA linears of one Qwen3-0.6B decoder layer, forward and backward.

| Option | Default | Meaning |
| --- | --- | --- |
| `--tokens LIST` | `2276,3250` | Token counts to measure, comma-separated |
| `--dtype T` | `bf16` | `bf16` or `f32` |
| `--reps N` | `50` | Timed repetitions; the median is reported |
| `--out FILE` | `data/bench/m1/engine-layer.json` | Result file (JSON) |

### check layer

Compares the layer with the CPU float32 reference by relative Frobenius error; bounds 1e-2 in bf16 and 1e-5 in float32.
It ends with an error if a bound is exceeded.

| Option | Default | Meaning |
| --- | --- | --- |
| `--tokens N` | `64` | Tokens of the test batch |
| `--device D` | `cuda` | `cuda` (bf16 and float32) or `cpu` (the stacked plan on the CPU) |
| `--out FILE` | none | Also write the reports here (JSON) |
