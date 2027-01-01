"""The Lotse modules as data: slots of the training loop, modules, their parameters and where they fit.

Pure and free of torch, so that `lotse manifest` and the checks of a configuration run anywhere, and so that Luntu
can read the same rules as JSON without importing Lotse. It imports nothing at import time, so that it also works
loaded alone from another place (loaf vendors it); only `plugins()` needs the package. The backends are here as data
too (`BACKENDS`, also the planned ones), with the phases of a training and each module's generated `needs`,
`backends`, `lacks` and `sets` (document format 3).

A **slot** is one step of the classical training loop that a module can take over. A slot holds at most one module:
modules of one slot are alternatives, modules of different slots combine. An **instrument** (statistics, monitor)
replaces nothing; it measures, and other modules may need it.
"""

COMMANDS = ("pt", "sft", "rlhf")
METHODS = ("lora", "qlora", "full")
# ready: implemented and tested; experimental: implemented, not yet measured against the plain run; planned: declared
# so that the interface is fixed, not implemented.
STAGES = ("ready", "experimental", "planned")
PHASES = ("before", "step", "after", "outer")

# In the order of the loop. `classical` names what MS-SWIFT does when the slot is left empty.
SLOTS = [
    {"id": "data", "phase": "before", "title": "Data", "classical": "Every row of the chosen datasets"},
    {"id": "placement", "phase": "before", "title": "Where to train",
     "classical": "LoRA on every linear layer (all-linear)"},
    {"id": "init", "phase": "before", "title": "Adapter start", "classical": "Random A, zero B"},
    {"id": "batch", "phase": "step", "title": "Batch", "classical": "Shuffled rows, fixed replay share"},
    {"id": "loss", "phase": "step", "title": "Loss", "classical": "Cross-entropy, every token alike"},
    {"id": "gradient", "phase": "step", "title": "Update direction", "classical": "The update as the optimizer makes it"},
    {"id": "optimizer", "phase": "step", "title": "Optimizer", "classical": "AdamW, one learning rate and epsilon"},
    {"id": "estimator", "phase": "after", "title": "Result", "classical": "The weights of the last step"},
    {"id": "pullback", "phase": "after", "title": "Pull-back", "classical": "The change stays as trained"},
    {"id": "transfer", "phase": "after", "title": "Target model", "classical": "The change stays on the trained model"},
    {"id": "target", "phase": "step", "title": "Training target", "classical": "The tokens of the data"},
    {"id": "stopping", "phase": "step", "title": "Stopping",
     "classical": "Every trained matrix trains for every planned step"},
    {"id": "merge", "phase": "outer", "title": "Runs", "classical": "Keep the best run"},
]
SLOT_IDS = tuple(slot["id"] for slot in SLOTS)

ALL = list(COMMANDS)
LORA = ["lora", "qlora"]


def _p(name, kind, default, label, help_text, low=None, high=None, choices=None):
    """One parameter of a module; `kind` is int, float, bool or choice."""
    parameter = {"name": name, "type": kind, "default": default, "label": label, "help": help_text}
    if low is not None:
        parameter["min"] = low
    if high is not None:
        parameter["max"] = high
    if choices is not None:
        parameter["choices"] = list(choices)
    return parameter


# Every module: `requires` names instruments that Lotse adds by itself; `hooks` says where it plugs into the training
# (pre: before the run, optimizer: the optimizer, callback: a trainer callback, loss: the loss function, post: on the
# final checkpoint after the run), through the plugin API of `lotse.api`.
MODULES = [
    # ---- instruments ----
    {"id": "statistics", "number": "M0", "slot": None, "title": "Reference statistics", "stage": "ready",
     "summary": "Measures, on general reference text, which input directions and output gradients each linear layer "
                "uses: the price list of side effects that other modules read.",
     "commands": ALL, "methods": list(METHODS), "requires": [], "hooks": ["pre"],
     "papers": ["2612.02912"],
     "params": [_p("rank", "int", 256, "Directions kept", "Eigen-directions stored per factor; the rest is kept as a "
                   "diagonal.", 4, 512),
                _p("tokens", "int", 200000, "Reference tokens", "Tokens of reference text that are measured.",
                   1000, 20000000),
                _p("fisher", "choice", "sampled", "Fisher", "sampled: gradients of labels drawn from the model "
                   "(true Fisher); empirical: of the reference text's own next tokens.",
                   choices=("sampled", "empirical"))]},
    {"id": "monitor", "number": "M7", "slot": None, "title": "Side-effect monitor", "stage": "experimental",
     "summary": "Logs the predicted side effects per layer and the measured KL divergence to the start model on "
                "reference text, so that a run shows what it costs while it trains.",
     "commands": ALL, "methods": list(METHODS), "requires": ["statistics"], "hooks": ["callback"],
     "papers": ["2612.02912", "2610.37719"],
     "params": [_p("every", "int", 0, "Every N steps", "How often to measure; 0 follows logging_steps.", 0, 100000),
                _p("kl_tokens", "int", 1024, "KL tokens", "Reference tokens for the measured KL divergence.",
                   64, 65536)]},
    {"id": "lean-loss", "number": "M22", "slot": None, "title": "Lean cross-entropy", "stage": "experimental",
     "summary": "Computes the training cross-entropy from the final hidden states a chunk of positions at a time, "
                "recomputing each chunk in the backward pass, so the positions × vocabulary logits are never held "
                "(the idea of Cut Cross-Entropy, 2411.09009, in plain PyTorch). The same loss and gradients as "
                "MS-SWIFT's; frees the memory that gradient checkpointing would otherwise buy. Combines with the "
                "loss modules, which use it for their own losses. Reports the token accuracy as lotse_token_acc "
                "instead of MS-SWIFT's token_acc. Not for weighted loss scales, DFT or channel loss, a head "
                "trained by an adapter, or ZeRO-3.",
     "commands": ["pt", "sft"], "methods": list(METHODS), "requires": [], "hooks": ["pre", "loss", "callback"],
     "papers": ["2411.09009"],
     "params": [_p("chunk", "int", 0, "Positions per chunk", "Positions whose logits are formed at once; 0 chooses "
                   "from the free memory (on a GPU an eighth of it, at most 1 GiB).", 0, 1048576),
                _p("checkpointing", "choice", "off", "Gradient checkpointing", "off: lean-loss switches MS-SWIFT's "
                   "gradient checkpointing off, which the saved memory pays for; keep: leave it as the run sets it.",
                   choices=("off", "keep"))]},
    # ---- before the run ----
    {"id": "curvature-init", "number": "M11", "slot": "init", "title": "Curvature-whitened adapter start",
     "stage": "experimental",
     "summary": "Starts LoRA's A along the input directions of the training rows' gradient whitened by the reference "
                "curvature T^(-α/2) ∇W S^(-α/2) (ULoRA, 2607.26247), with B at 0, so training starts at the base "
                "model. Deviations: the paper also sets B and starts one step away from the base, a step that the "
                "reference statistics made hundreds of times too large; S and T are the reference Σ and G, not the "
                "initialization batch's; the rest of the spectrum is kept at its mean instead of dropped; no "
                "cross-entropy correction; no ULoRA-Auto.",
     "commands": ["pt", "sft"], "methods": LORA, "requires": ["statistics"], "hooks": ["pre", "callback"],
     "papers": ["2607.26247"],
     "params": [_p("alpha", "float", 1.0, "Whitening α", "0: raw gradient (LoRA-One), 1: inverse square root "
                   "whitening (CG-LoRA), 2: natural gradient; the paper's best per task lay between 0 and 2.",
                   -1.0, 3.0),
                _p("beta", "float", 0.0, "Diagonal β", "Adam-like scaling by the diagonals; the paper tested 0 to "
                   "1.", 0.0, 2.0),
                _p("damping", "float", 0.01, "Damping", "Added to S and T as a share of their mean eigenvalue.",
                   1e-6, 10.0),
                _p("rows", "int", 64, "Data rows", "Training rows whose mean gradient starts the adapters.", 1,
                   4096)]},
    # ---- every step ----
    {"id": "replay", "number": "M20", "slot": "batch", "title": "Replay of general text",
     "stage": "experimental",
     "summary": "Mixes rows of the reference text into the training data, a share of the training rows: the plain, "
                "published way to forget less in continued pre-training (2403.08763), and the baseline the other "
                "modules must beat.",
     "commands": ["pt"], "methods": list(METHODS), "requires": [], "hooks": ["pre"],
     "papers": ["2403.08763"],
     "params": [_p("share", "float", 0.1, "Replay share", "Reference rows as a share of the training rows; the "
                   "paper used 5 % for a weak shift and 25 % or more for a strong one.", 0.01, 1.0)]},
    {"id": "spaced-replay", "number": "M6b", "slot": "batch", "title": "Spaced repetition of replay rows",
     "stage": "planned",
     "summary": "Schedules replay rows by an SM-2 rule from their own loss instead of a fixed share.",
     "commands": ["pt", "sft"], "methods": list(METHODS), "requires": [], "hooks": ["callback"],
     "papers": ["2608.17530"], "params": []},
    {"id": "replay-on-demand", "number": "M16", "slot": "batch", "title": "Replay on demand",
     "stage": "planned",
     "summary": "New rows by what they can still teach and replay rows by how much they were forgotten compete for "
                "each batch.",
     "commands": ["pt", "sft"], "methods": list(METHODS), "requires": [], "hooks": ["callback"],
     "papers": ["2609.40089"], "params": []},
    {"id": "input-projection", "number": "M3", "slot": "gradient", "title": "Protected input directions",
     "stage": "experimental",
     "summary": "Keeps the LoRA down factor A orthogonal to the main input directions of general text, before training "
                "and after every step, so ordinary inputs pass the adapter unchanged (2612.02912). For full training "
                "the update of each step is projected the same way, which is Lotse's extrapolation.",
     "commands": ["pt", "sft", "rlhf"], "methods": list(METHODS), "requires": ["statistics"],
     "hooks": ["optimizer"], "papers": ["2606.31092", "2612.02912"],
     "params": [_p("energy", "float", 0.9, "Protected energy", "Share of the reference input energy whose directions "
                   "are protected, limited by the directions kept by the statistics.", 0.0, 0.999),
                _p("max_directions", "int", 512, "At most", "Upper limit of protected directions per layer; the "
                   "statistics keep `rank` directions.", 0, 4096)]},
    {"id": "dual-null", "number": "M15", "slot": "gradient", "title": "Dual-null LoRA",
     "stage": "planned",
     "summary": "Keeps LoRA updates in the null space that leaves the chat behaviour of an instruct model unchanged.",
     "commands": ["sft"], "methods": LORA, "requires": [], "hooks": ["optimizer"],
     "papers": ["2612.25563"], "params": []},
    {"id": "head-epsilon", "number": "M2", "slot": "optimizer", "title": "Damped output head",
     "stage": "experimental",
     "summary": "A higher Adam epsilon for the output projection only (with tied embeddings the shared table): rows "
                "of tokens that the new data never uses get no amplified noise updates (2610.09835).",
     "commands": ["pt", "sft"], "methods": ["full"], "requires": [], "hooks": ["optimizer"],
     "papers": ["2610.09835"],
     "params": [_p("epsilon", "float", 1e-4, "Head epsilon", "Adam epsilon of the output projection; the paper used "
                   "1e-4 and tested 1e-5 to 1e-3.", 1e-10, 1e-2)]},
    {"id": "proximal-distillation", "number": "M8", "slot": "target", "title": "Information-proximal self-distillation",
     "stage": "planned",
     "summary": "Trains toward the closest distribution within a budget of teacher information. Research only.",
     "commands": ["sft"], "methods": list(METHODS), "requires": [], "hooks": ["loss"],
     "papers": ["2609.24646", "2612.08430"], "params": []},
    {"id": "speculative-distillation", "number": "M19", "slot": "target", "title": "Speculative self-distillation",
     "stage": "planned",
     "summary": "A teacher that sees the source document corrects the closed-book student only where they diverge.",
     "commands": ["sft"], "methods": list(METHODS), "requires": [], "hooks": ["loss"],
     "papers": ["2611.12016"], "params": []},
    # ---- after the run ----
    {"id": "settle-stop", "number": "M21", "slot": "stopping", "title": "Stop settled matrices",
     "stage": "experimental",
     "summary": "Freezes each trained matrix once its gradient has settled and ends the run when all have (GradES, "
                "2509.01842, with a scale-free threshold); with the monitor it also ends the run when the measured "
                "forgetting passes a budget.",
     "commands": ALL, "methods": list(METHODS), "requires": [], "hooks": ["pre", "callback"],
     "papers": ["2509.01842"],
     "params": [_p("ratio", "float", 0.1, "Settled at", "A matrix settles when its smoothed mean absolute gradient "
                   "falls below this share of its largest value.", 0.0, 1.0),
                _p("start", "float", 0.55, "Earliest", "No matrix freezes before this share of the run (the paper's "
                   "α); the forgetting budget is checked from the monitor's first reading on.", 0.0, 1.0),
                _p("smoothing", "float", 0.9, "Smoothing", "Weight of the past in the smoothed gradient.", 0.0,
                   0.999),
                _p("every", "int", 0, "Every N steps", "How often to decide; 0 follows logging_steps.", 0, 100000),
                _p("kl_budget", "float", 0.0, "Forgetting budget", "End the run when the monitor's measured KL passes "
                   "this many nats per token; 0 is off. Needs the monitor.", 0.0, 100.0)]},
    {"id": "terminal-averaging", "number": "M17", "slot": "estimator", "title": "Terminal shrinkage averaging",
     "stage": "experimental",
     "summary": "Returns a blend of the last weights and the average of the last snapshots instead of the raw last "
                "step.",
     "commands": ALL, "methods": list(METHODS), "requires": [], "hooks": ["callback"],
     "papers": ["2609.25482"],
     "params": [_p("blend", "float", 0.55, "Blend", "0 keeps the last weights, 1 returns the snapshot average; the "
                   "paper used 0.4 to 0.7.", 0.0, 1.0),
                _p("snapshots", "int", 8, "Snapshots", "How many snapshots are averaged, the last weights included.",
                   1, 64),
                _p("spacing", "float", 0.01, "Spacing", "Steps between snapshots as a share of the run.", 0.001,
                   0.2)]},
    {"id": "fisher-pullback", "number": "M5", "slot": "pullback", "title": "Fisher pull-back",
     "stage": "experimental",
     "summary": "Pulls the whole change back where the reference text is sensitive, in closed form, until the "
                "chosen share of its size is kept (2612.44069). Full training: the paper's diagonal Fisher form. "
                "LoRA: a Kronecker product form that keeps the adapter's rank (Lotse's heuristic).",
     "commands": ALL, "methods": list(METHODS), "requires": ["statistics"], "hooks": ["post"],
     "papers": ["2612.44069"],
     "params": [_p("keep", "float", 0.5, "Kept share", "Share of the size of the change that stays; the paper "
                   "used 0.5 and 0.25.", 0.01, 1.0),
                _p("form", "choice", "auto", "Form", "auto: diagonal for full training, kronecker for adapters.",
                   choices=("auto", "diagonal", "kronecker"))]},
    {"id": "graft", "number": "M4", "slot": "transfer", "title": "Grafting onto the instruct model",
     "stage": "experimental",
     "summary": "Adds the change learned on a base model, scaled, to its post-trained sibling, so that continued "
                "pre-training does not wear off the chat training.",
     "commands": ["pt", "sft"], "methods": list(METHODS), "requires": [], "hooks": ["post"],
     "papers": ["2610.05872"],
     "params": [_p("target", "path", "", "Instruct model", "Folder of the post-trained model of the same family.",),
                _p("scale", "float", 1.0, "Scale", "Factor of the grafted change.", 0.0, 4.0)]},
    {"id": "mix-merge", "number": "M18", "slot": "merge", "title": "Merge across data mixtures",
     "stage": "planned",
     "summary": "Averages the checkpoints of runs that differ only in their data mixture instead of keeping one.",
     "commands": ALL, "methods": list(METHODS), "requires": [], "hooks": ["post"],
     "papers": ["2612.34421"], "params": []},
]
# Probable advantages and disadvantages of every module, for Luntu's info text: short, plain, and grounded in the
# module's paper or in Lotse's own measurements, which say how weak they are.
NOTES = {
    "statistics": {
        "pros": [
            "Measured once per model and reference text, then cached and shared by other modules",
            "May show where an update is likely to disturb ordinary text",
        ],
        "cons": [
            "Extra compute and disk before the first run",
            "Only as good as the reference text: skills it does not cover may stay unprotected",
        ],
    },
    "monitor": {
        "pros": [
            "May show side effects while a run trains, so a bad run can be stopped early",
            "In our null test the result matched the plain run exactly",
        ],
        "cons": [
            "KL checks and statistics cost extra time",
            "Low KL on the reference text does not prove that other skills are intact",
        ],
    },
    "lean-loss": {
        "pros": [
            "The same loss and gradients, without holding the logits of the whole vocabulary",
            "Lets a run train without gradient checkpointing, so the model is not recomputed",
        ],
        "cons": [
            "The output head runs once more per step, in the backward pass",
            "Not for weighted loss scales or ZeRO-3; token_acc becomes lotse_token_acc",
        ],
    },
    "curvature-init": {
        "pros": [
            "May learn faster or better than a random start",
            "May steer the start away from directions general text relies on",
        ],
        "cons": [
            "Needs a gradient pass over training rows before training",
            "Paper targets task accuracy, not forgetting; not yet measured by us",
        ],
    },
    "replay": {
        "pros": [
            "The established way to forget less in continued pre-training, confirmed by several groups",
            "Simple: no statistics, no extra passes",
        ],
        "cons": [
            "More rows, so a longer run",
            "Only for continued pre-training so far",
        ],
    },
    "settle-stop": {
        "pros": [
            "May end a run early once nothing changes any more, saving its time",
            "Attention matrices settle first, so they stop costing first",
        ],
        "cons": [
            "One paper so far, with a scale-dependent threshold; Lotse's threshold is its own",
            "Not for runs across several GPUs",
        ],
    },
    "spaced-replay": {
        "pros": [
            "May lose less old knowledge than uniform replay by reviewing what is forgotten",
        ],
        "cons": [
            "Planned, not available yet",
            "Needs replay data and per-row bookkeeping",
        ],
    },
    "replay-on-demand": {
        "pros": [
            "May remove the need to tune a fixed replay share",
        ],
        "cons": [
            "Planned, not available yet",
            "Scores extra candidates each step and needs a specialist model trained first",
        ],
    },
    "input-projection": {
        "pros": [
            "May cut forgetting strongly: KL 1.17 to 0.20 in our single pilot",
            "The paper saw about ninefold less loss increase on general text with LoRA",
        ],
        "cons": [
            "May learn less: gain fell from 0.38 to 0.24 nats in our pilot",
            "For full training it is an untested extrapolation",
        ],
    },
    "dual-null": {
        "pros": [
            "May keep an instruct model's safety behaviour during LoRA fine-tuning",
        ],
        "cons": [
            "Planned, not available yet",
            "Restricting updates may limit learning; tested on few datasets",
        ],
    },
    "head-epsilon": {
        "pros": [
            "May reduce forgetting from rarely used tokens at almost no cost",
            "Paper: 39 to 68% less forgetting in seven stable settings",
        ],
        "cons": [
            "Full training only; a frozen LoRA head has nothing to protect",
            "May do little if the new data adds no new vocabulary",
        ],
    },
    "proximal-distillation": {
        "pros": [
            "May learn from demonstrations with less forgetting than copying the teacher fully",
        ],
        "cons": [
            "Planned, research only",
            "Needs a teacher pass and an information budget to tune",
        ],
    },
    "speculative-distillation": {
        "pros": [
            "May teach facts from documents with fewer supervised tokens and less forgetting",
        ],
        "cons": [
            "Planned, not available yet",
            "Needs source documents and text generation during training",
        ],
    },
    "terminal-averaging": {
        "pros": [
            "May smooth out noise from the last training steps",
            "Cheap: no extra passes",
        ],
        "cons": [
            "No measurable effect in our pilot",
            "Keeps extra weight snapshots in memory",
        ],
    },
    "fisher-pullback": {
        "pros": [
            "Best pilot result: KL 1.17 to 0.004, gain 0.38 to 1.05 nats (one seed)",
            "Runs after training; the kept share sets how far the change is pulled back",
        ],
        "cons": [
            "Adds a short step after training; slow without a GPU",
            "The LoRA form is our own heuristic; the weak pilot result may not repeat",
        ],
    },
    "graft": {
        "pros": [
            "May add new knowledge to an instruct model while keeping its chat behaviour",
        ],
        "cons": [
            "Needs matching base and instruct models; training happens on the base model",
            "Paper used full training and an optional mask we lack; LoRA is untested",
        ],
    },
    "mix-merge": {
        "pros": [
            "May get a better model from runs that would otherwise be thrown away",
        ],
        "cons": [
            "Planned, not available yet",
            "Needs several comparable runs; shown for large-scale pre-training only",
        ],
    },
}
# What a module costs beyond the plain run, in a few words for the plan text.
COSTS = {
    "statistics": "Once per model and reference text, then cached",
    "monitor": "Forward passes over the reference chunks on every log step",
    "lean-loss": "The head's matrix product once more per step; no gradient checkpointing",
    "curvature-init": "A gradient pass before training",
    "replay": "More training rows: the share longer",
    "settle-stop": "Negligible: one norm per matrix every step",
    "spaced-replay": "Bookkeeping per replayed row",
    "replay-on-demand": "Scores extra candidates every step",
    "input-projection": "A small projection after every step",
    "dual-null": "Projections every step",
    "head-epsilon": "Negligible",
    "proximal-distillation": "A teacher pass every step",
    "speculative-distillation": "Text generation during training",
    "terminal-averaging": "Negligible",
    "fisher-pullback": "A closed-form step after training, seconds on a GPU",
    "graft": "Writes a complete model after training",
    "mix-merge": "Several complete runs",
}
# For which model sizes a module helps, for Luntu's selector: `helps` the parameter range where outside evidence shows
# it (the paper the size comes from is `source`), `tested` what Lotse measured, `rating` the outside evidence as
# docs/reports/evidence.md rates it (strong, medium, weak, contradicted; none for instruments, which it does not rate).
# Compiled from evidence.md, c1.md, r1.md and triage-1.md; no range is guessed.
SCALE = {
    "statistics": {"helps": "no outside evidence (an instrument)", "tested": "0.6B LoRA: serves M3, M5, M11 (C1)",
                   "rating": "none", "source": "https://arxiv.org/abs/2612.02912"},
    "monitor": {"helps": "no outside evidence (an instrument)", "tested": "0.6B LoRA: fails (R1)",
                "rating": "none", "source": "https://arxiv.org/abs/2610.37719"},
    "lean-loss": {"helps": "2B, memory (Gemma 2); speed only on large multi-GPU setups",
                  "tested": "0.6B LoRA: passes, same loss, 0.71× step time (C1)", "rating": "strong",
                  "source": "https://arxiv.org/abs/2411.09009"},
    "curvature-init": {"helps": "size not stated (ULoRA, preprint)", "tested": "0.6B LoRA: passes (C1)",
                       "rating": "weak", "source": "https://arxiv.org/abs/2607.26247"},
    "replay": {"helps": "405M–9.6B, full training", "tested": "0.6B LoRA: passes (R1)", "rating": "strong",
               "source": "https://arxiv.org/abs/2403.08763"},
    "spaced-replay": {"helps": "size not stated", "tested": "not built (planned)", "rating": "weak",
                      "source": "https://arxiv.org/abs/2608.17530"},
    "replay-on-demand": {"helps": "size not stated", "tested": "not built (planned)", "rating": "weak",
                         "source": "https://arxiv.org/abs/2609.40089"},
    "input-projection": {"helps": "1B LoRA (Llama-3.2, authors only)", "tested": "0.6B LoRA: passes (C1)",
                         "rating": "medium", "source": "https://arxiv.org/abs/2612.02912"},
    "dual-null": {"helps": "1.7B–3B, instruct-model safety only", "tested": "not built (planned)", "rating": "medium",
                  "source": "https://arxiv.org/abs/2612.25563"},
    "head-epsilon": {"helps": "160M–12B, full training (authors only)", "tested": "not tested yet (T3)",
                     "rating": "weak", "source": "https://arxiv.org/abs/2610.09835"},
    "proximal-distillation": {"helps": "size not stated; doubtful at 0.6B", "tested": "not built (planned)",
                              "rating": "weak", "source": "https://arxiv.org/abs/2609.24646"},
    "speculative-distillation": {"helps": "size not stated; doubtful at 0.6B", "tested": "not built (planned)",
                                 "rating": "weak", "source": "https://arxiv.org/abs/2611.12016"},
    "settle-stop": {"helps": "8B–14B LoRA, about 10 % less time (authors only)", "tested": "0.6B LoRA: fails (R1)",
                    "rating": "weak", "source": "https://arxiv.org/abs/2509.01842"},
    "terminal-averaging": {"helps": "size not stated (pre-training from scratch)", "tested": "0.6B LoRA: fails (R1)",
                           "rating": "weak", "source": "https://arxiv.org/abs/2609.25482"},
    "fisher-pullback": {"helps": "1B, full training (authors only)", "tested": "0.6B LoRA: passes (C1)",
                        "rating": "weak", "source": "https://arxiv.org/abs/2612.44069"},
    "graft": {"helps": "4B and up; small or none at 1B (Shadow-FT)", "tested": "not tested yet (T4)",
              "rating": "strong", "source": "https://arxiv.org/abs/2505.12716"},
    "mix-merge": {"helps": "large scale only, size not stated", "tested": "not built (planned)", "rating": "weak",
                  "source": "https://arxiv.org/abs/2612.34421"},
}
SCALE_RATINGS = ("strong", "medium", "weak", "contradicted", "none")
# An admin plugin that states nothing about model sizes.
PLUGIN_SCALE = {"helps": "not stated by the plugin", "tested": "not tested by Lotse", "rating": "none", "source": ""}
# Backend features that a module needs beyond what its hooks, methods and commands imply (`needs` below adds those;
# `complete` generates each module's `needs` and `backends`): optimizer_regroup changes the optimizer's parameter
# groups or reads its state, model_forward runs the model inside a step (the monitor for its measured KL).
NEEDS = {"head-epsilon": ["optimizer_regroup"], "monitor": ["model_forward"]}
# Modules that read the reference text themselves; a module that requires the statistics reads it through them.
READS_REFERENCE = {"statistics", "monitor", "replay"}
# The values that modules add to MS-SWIFT's training log.
METRICS = {
    "lotse_kl": {"label": "Forgetting, measured", "unit": "nats per token", "module": "monitor",
                 "help": "KL divergence from the start model on the tune part of the reference text, which the "
                         "evaluation does not read"},
    "lotse_predicted_kl": {"label": "Forgetting, predicted", "unit": "nats per token", "module": "monitor",
                           "help": "Predicted from the reference statistics: ½ tr(G ΔW Σ ΔWᵀ), summed over the layers"},
    "lotse_token_acc": {"label": "Token accuracy", "unit": "share", "module": "lean-loss",
                        "help": "Next tokens the model ranks first, as MS-SWIFT's token_acc"},
    "lotse_averaged_snapshots": {"label": "Averaged snapshots", "unit": "count", "module": "terminal-averaging",
                                 "help": "Snapshots in the final average"},
    "lotse_frozen_share": {"label": "Settled matrices", "unit": "share", "module": "settle-stop",
                           "help": "Share of the trained matrices frozen because their gradient settled"},
    "lotse_protected_directions": {"label": "Protected directions", "unit": "per layer", "module": "input-projection",
                                   "help": "Input directions kept free of updates, mean over the layers"},
}
SWIFT = "4.6.2"  # the MS-SWIFT version that this release is tested with

# ---------------------------------------------------------------- backends

FORMAT = 3  # of the manifest document
# The features a backend may have and a module may need (lotse-backend.md, section 3.5.3).
FEATURES = ("autograd_loss", "token_weights", "optimizer_regroup", "model_forward", "full", "qlora", "rlhf",
            "multi_gpu", "generate")
DEFAULT_BACKEND = "swift"
# The keys of a backend that its shim declares as CAPABILITIES (tests/test_backends.py keeps them equal); the others
# describe it for Luntu.
CAPABILITY_KEYS = ("title", "package", "commands", "arguments", "hooks", "features")
# What Luntu sends to every training besides the modules' own (lotse-in-luntu.md, "What Lotse provides first", L3).
_LORA_RUN = ["model", "model_type", "template", "dataset", "val_dataset", "split_dataset_ratio", "output_dir",
             "tuner_type", "adapters", "lora_rank", "lora_alpha", "lora_dropout", "target_modules", "target_regex",
             "max_length", "truncation_strategy", "per_device_train_batch_size", "per_device_eval_batch_size",
             "gradient_accumulation_steps", "num_train_epochs", "max_steps", "learning_rate", "lr_scheduler_type",
             "warmup_ratio", "warmup_steps", "weight_decay", "adam_beta1", "adam_beta2", "adam_epsilon",
             "max_grad_norm", "seed", "data_seed", "save_steps", "save_total_limit", "logging_steps", "eval_steps",
             "torch_dtype", "gradient_checkpointing", "add_version", "check_model", "report_to"]
# Every backend, also the planned ones: as data, so that the manifest reads them without importing a shim. `stage` as
# for modules; `kind` training or generation; `image` the kind of image it runs in (the runner maps it to its pinned
# image); `package` what must be installed; `arguments` the MS-SWIFT names it takes ("all", or a list; BKD-4) and
# `ignored` those it takes without effect; `model_types` "all" or the `model_type`s of config.json it trains.
BACKENDS = {
    "swift": {
        "title": "MS-SWIFT", "kind": "training", "stage": "ready", "image": "swift", "package": "swift",
        "versions": {"ms-swift": SWIFT},
        "summary": "ModelScope's training framework, which Luntu trains with today; runs every Lotse module.",
        "pros": ["Every module, method and command", "MS-SWIFT's own templates, evaluation and export"],
        "cons": ["Its training loop is generic Python: the slowest of the backends per step"],
        "commands": ["pt", "sft", "rlhf"], "methods": ["lora", "qlora", "full"], "model_types": "all",
        "arguments": "all", "ignored": [],
        "hooks": ["pre", "optimizer", "callback", "loss", "post"],
        "features": ["autograd_loss", "token_weights", "optimizer_regroup", "model_forward", "full", "qlora", "rlhf",
                     "multi_gpu"],
    },
    "trl": {
        "title": "TRL", "kind": "training", "stage": "planned", "image": "trl", "package": "trl",
        "versions": {"trl": "1.21.0", "transformers": "5.27.1", "peft": "0.22.0", "torch": "2.16.0"},
        "summary": "Hugging Face's trainer library with its own image; every module that keeps to Lotse's plugin API.",
        "pros": ["A stable public API and a large community", "Newer transformers and PEFT than MS-SWIFT allows"],
        "cons": ["Conversations use the tokenizer's chat template, not MS-SWIFT's", "No preference training yet"],
        "commands": ["pt", "sft"], "methods": ["lora", "qlora", "full"], "model_types": "all",
        "arguments": _LORA_RUN + ["quant_bits", "quant_method", "freeze_parameters_regex", "packing"],
        "ignored": ["add_version", "check_model"],
        "hooks": ["pre", "optimizer", "callback", "loss", "post"],
        "features": ["autograd_loss", "token_weights", "optimizer_regroup", "model_forward", "full", "qlora",
                     "multi_gpu"],
    },
    "lotse": {
        "title": "Lotse engine", "kind": "training", "stage": "planned", "image": "swift", "package": "lotse_engine",
        "versions": {},
        "summary": "Lotse's own training loop in Rust and CUDA: LoRA on one GPU, the modules' Python before and after.",
        "pros": ["Faster steps: fused LoRA, loss and optimizer kernels"],
        "cons": ["LoRA on one GPU and Qwen3 models only", "No resume: it writes no optimizer state",
                 "Modules that change the loss by autograd or run the model inside a step do not run"],
        "commands": ["pt", "sft"], "methods": ["lora"], "model_types": ["qwen3"],
        "arguments": list(_LORA_RUN),
        "ignored": ["add_version", "check_model", "report_to", "gradient_checkpointing"],
        "hooks": ["pre", "optimizer", "callback", "loss", "post"],
        "features": ["token_weights"],
    },
    "vllm": {
        "title": "vLLM", "kind": "generation", "stage": "planned", "image": "swift", "package": "vllm",
        "versions": {"vllm": "0.34.0"},
        "summary": "Generates and scores text for modules, with LoRA adapters from checkpoint folders; does not train. "
                   "No current module uses it.",
        "pros": ["Much faster text generation than the model's own"],
        "cons": ["Shares the one GPU with the training: runs only before, after or between steps"],
        "commands": [], "methods": [], "model_types": "all", "arguments": [], "ignored": [],
        "hooks": [], "features": ["generate"],
    },
}
# Why a module does not run on a backend, as the end of "Not on <backend>: …", for each hook or feature it lacks.
LACKS = {"pre": "prepares the training", "optimizer": "acts on the optimizer", "callback": "acts in the training loop",
         "loss": "replaces the loss", "post": "works on the checkpoint",
         "autograd_loss": "computes its loss through autograd", "token_weights": "weights the tokens of the loss",
         "optimizer_regroup": "changes the optimizer's parameter groups",
         "model_forward": "runs the model inside a training step", "full": "needs full training",
         "qlora": "needs QLoRA", "rlhf": "needs preference training", "multi_gpu": "needs several GPUs",
         "generate": "generates text"}
# The MS-SWIFT arguments that a module's `prepare` may set (tests/test_backends.py reads them from the sources; a
# plugin's are read from its file), so that Luntu refuses an argument the backend does not take before the start.
SETS = {"lean-loss": ["gradient_checkpointing"], "replay": ["dataset"]}
# Modules that generate text: the phase "generate" offers them a choice of generator. None yet; the phase and the vllm
# backend give a generating module or plugin its place.
GENERATES = ()


def training_backends() -> list:
    return [name for name, backend in BACKENDS.items() if backend["kind"] == "training"]


def needs(entry: dict) -> list:
    """The features that a module needs: its declared `needs` (NEEDS, or a plugin's own), `autograd_loss` for a loss
    hook unless it declares the `token_weights` form, and the method or command it is limited to (`full`, `qlora`,
    `rlhf`)."""
    found = list(entry.get("needs", []))
    if "loss" in entry["hooks"] and "token_weights" not in found:
        found.append("autograd_loss")
    methods = entry["methods"]
    if "lora" not in methods and len(methods) == 1:
        found.append(methods[0])
    if entry["commands"] == ["rlhf"]:
        found.append("rlhf")
    return sorted(set(found))


def missing(entry: dict, backend: str) -> list:
    """The hooks and features of a module that the backend lacks; empty when the module runs there."""
    capability = BACKENDS[backend]
    return ([h for h in entry["hooks"] if h not in capability["hooks"]]
            + [f for f in needs(entry) if f not in capability["features"]])


def complete(entry: dict) -> dict:
    """The module with its generated `needs`, `backends` (the training backends whose hooks and features cover it),
    `lacks` (each other training backend: why not) and `sets`, and a `scale` if it has none (a plugin)."""
    entry.setdefault("scale", dict(PLUGIN_SCALE))
    entry["needs"] = needs(entry)
    entry["backends"], entry["lacks"] = [], {}
    for name in training_backends():
        lacking = missing(entry, name)
        if lacking:
            entry["lacks"][name] = " and ".join(LACKS[x] for x in lacking)
        else:
            entry["backends"].append(name)
    entry["sets"] = sorted(set(entry.get("sets", [])) | set(SETS.get(entry["id"], [])))
    return entry


def backends_table() -> dict:
    """The manifest's top-level `backends`, in the order Luntu offers them: each backend's description, capabilities
    and whether it is installed here (a planned backend never is)."""
    import importlib.util
    return {name: {"id": name, **backend, "available": backend["stage"] != "planned"
                   and importlib.util.find_spec(backend["package"]) is not None}
            for name, backend in BACKENDS.items()}


def phases() -> list:
    """The phases of a training and where each runs: `launcher` (Lotse's Python before or after the backend's
    training, the same on every backend), `backend` (the step's backend) or `module` (inside a module, by the first of
    its `choices` unless the step chooses another). `modules` names those that use the phase besides its slots'."""
    python = [{"id": "python", "title": "Python", "backend": None}]
    found = []
    for phase, title in (("before", "Before training"), ("step", "Every step"), ("after", "After training"),
                         ("outer", "Across runs")):
        step = phase == "step"
        found.append({"id": phase, "title": title, "slots": [s["id"] for s in SLOTS if s["phase"] == phase],
                      "runs": "backend" if step else "launcher", "modules": [],
                      "choices": [{"id": n, "title": BACKENDS[n]["title"], "backend": n} for n in training_backends()]
                      if step else python})
    found.append({"id": "generate", "title": "Text generation", "slots": [], "runs": "module",
                  "modules": list(GENERATES),
                  "choices": [{"id": "model", "title": "The model's own generation", "backend": None},
                              *({"id": n, "title": b["title"], "backend": n} for n, b in BACKENDS.items()
                                if "generate" in b["features"])]})
    return found


def sets_in(path: str) -> list:
    """The literal argument names of the `step.set(...)` calls in a plugin's file, read without running it."""
    import ast
    with open(path, encoding="utf-8") as stream:
        tree = ast.parse(stream.read())
    return sorted({node.args[0].value for node in ast.walk(tree) if isinstance(node, ast.Call)
                   and isinstance(node.func, ast.Attribute) and node.func.attr == "set"
                   and isinstance(node.func.value, ast.Name) and node.func.value.id == "step" and node.args
                   and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)})


for _module in MODULES:
    _module["source"] = "lotse"
    _module["pros"], _module["cons"] = NOTES[_module["id"]]["pros"], NOTES[_module["id"]]["cons"]
    _module["cost"] = COSTS[_module["id"]]
    _module["scale"] = SCALE[_module["id"]]
    _module["reads_reference"] = _module["id"] in READS_REFERENCE
    _module["needs"] = list(NEEDS.get(_module["id"], []))
    complete(_module)
BY_ID = {module["id"]: module for module in MODULES}
INSTRUMENTS = tuple(module["id"] for module in MODULES if module["slot"] is None)


def plugins(value: str | None = None) -> tuple[dict, dict, list]:
    """`(entries, paths, problems)` of the admin plugins in LOTSE_PLUGINS (see `lotse.plugins`), each entry with its
    generated `needs` and `backends`. This file loaded alone, outside the package, offers no plugins."""
    try:
        from . import plugins as found
    except ImportError:
        return {}, {}, []
    entries, paths, problems = found.discover(BY_ID, SLOT_IDS, COMMANDS, METHODS, STAGES, INSTRUMENTS, value)
    for module_id, entry in entries.items():
        entry["sets"] = sets_in(paths[module_id])
        complete(entry)
    return entries, paths, problems


def by_id() -> dict:
    """Every module that this Lotse offers: its own and the valid admin plugins."""
    entries, _paths, _problems = plugins()
    return {**BY_ID, **entries} if entries else BY_ID


def manifest(version: str) -> dict:
    """The document that `lotse manifest` prints and Luntu reads; `plugin_problems` lists the plugins that were left
    out and why, for the admin."""
    entries, _paths, problems = plugins()
    return {"format": FORMAT, "lotse": version, "swift": SWIFT, "commands": list(COMMANDS), "methods": list(METHODS),
            "slots": SLOTS, "phases": phases(), "modules": MODULES + list(entries.values()), "metrics": METRICS,
            "backends": backends_table(), "default_backend": DEFAULT_BACKEND, "plugin_problems": problems}
