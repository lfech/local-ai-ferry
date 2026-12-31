"""The Lotse modules as data: slots of the training loop, modules, their parameters and where they fit.

Pure and free of torch, so that `lotse manifest` and the checks of a configuration run anywhere, and so that Luntu
can read the same rules as JSON without importing Lotse.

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


# Every module: `requires` names instruments that Lotse adds by itself; `hooks` says where it plugs into MS-SWIFT
# (pre: before the run, optimizer: the optimizer callback, callback: a trainer callback, loss: the loss function,
# post: on the final checkpoint after the run).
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
    {"id": "fisher-selection", "number": "M6a", "slot": "data", "title": "Fisher-guided data selection",
     "stage": "experimental",
     "summary": "Scores every row by its gradient in two views of the reference Fisher (anchor: where general text "
                "is sensitive; frontier: where it is not) and trains on the share of rows that greedily maximizes "
                "the paper's two log-determinant objective (2610.02593). Deviations: full-layer gradients at the "
                "start model instead of LoRA gradients after a warm-up, the K-FAC diagonal of the statistics as "
                "Fisher, a per-layer random sign projection, offline greedy instead of sieve streaming, no "
                "perplexity gate, views scaled to unit mean norm.",
     "commands": ["pt"], "methods": list(METHODS), "requires": ["statistics"], "hooks": ["pre"],
     "papers": ["2610.02593"],
     "params": [_p("share", "float", 0.5, "Share of rows", "Share of the rows MS-SWIFT would take (a file's #N, "
                   "else all) that is kept; the paper gives a token budget, not a share.", 0.01, 1.0),
                _p("frontier_weight", "float", 1.0, "Frontier weight", "α: weight of the frontier term; the paper "
                   "used 1 and tested 0.5 to 4.", 0.0, 10.0),
                _p("scale", "float", 20.0, "Scale", "β = γ: scale of both covariance sums; the paper used 20 and "
                   "tested 5 to 50.", 0.1, 1000.0),
                _p("dimension", "int", 8192, "Projected size", "Coordinates the views are projected to; the paper "
                   "used 8192 and tested 1024 to 16384.", 64, 65536),
                _p("layers", "choice", "attention", "Layers", "attention: the q, k, v and o projections, as the "
                   "paper's LoRA; all: every linear layer.", choices=("attention", "all")),
                _p("score", "choice", "fisher", "Scoring", "fisher: the paper's objective; random: the same number "
                   "of rows at random by the run's seed, nothing measured (the control).",
                   choices=("fisher", "random"))]},
    {"id": "cost-placement", "number": "M1", "slot": "placement", "title": "Placement by side-effect cost",
     "stage": "experimental",
     "summary": "Ranks every linear layer by how much of the training signal it can carry per predicted side effect, "
                "cross-fitted on two halves of the data, and trains LoRA only on the best ones.",
     "commands": ["pt", "sft"], "methods": LORA, "requires": ["statistics"], "hooks": ["pre"],
     "papers": ["this study"],
     "params": [_p("share", "float", 0.25, "Share of layers", "Share of the linear layers that get an adapter.",
                   0.01, 1.0),
                _p("rows", "int", 64, "Data rows", "Training rows whose gradients are measured.", 4, 4096),
                _p("choose", "choice", "cost", "Choice", "cost: the layers with the best cross-fitted cost; random: "
                   "the same number of layers at random by the run's seed, without measuring (the control).",
                   choices=("cost", "random"))]},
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
    {"id": "tfidf-loss", "number": "M10", "slot": "loss", "title": "Information-weighted loss",
     "stage": "experimental",
     "summary": "Weights each token's loss by tf·idf: its count in its own sequence times its inverse document "
                "frequency in the training data, normalized to mean 1 per batch. Measured against memorization of "
                "spans, not against forgetting (2609.11029).",
     "commands": ["pt", "sft"], "methods": list(METHODS), "requires": [], "hooks": ["pre", "loss"],
     "papers": ["2609.11029"],
     "params": [_p("strength", "float", 1.0, "Strength", "Exponent of the weights: 1 as in the paper, 0 is plain "
                   "cross-entropy (Lotse's variant).", 0.0, 4.0),
                _p("clip", "float", 0.0, "Largest weight", "No token weighs more than this many times the mean; 0 "
                   "clips nothing, as in the paper.", 0.0, 100.0)]},
    {"id": "masked-input", "number": "M9", "slot": "loss", "title": "Masked-input regularization",
     "stage": "experimental",
     "summary": "Adds λ times the next-token loss of a second forward pass on the batch with randomly masked inputs, "
                "each token masked with a rate drawn per sequence from U(r_min, r_max), for small corpora read for "
                "many epochs (2606.06888). Deviations: the tokenizer's mask, padding or end-of-text token instead "
                "of a new [MASK] token; tested by the paper in pre-training from scratch, not in continued "
                "pre-training. Costs a second forward pass per step.",
     "commands": ["pt"], "methods": list(METHODS), "requires": [], "hooks": ["loss", "callback"],
     "papers": ["2606.06888"],
     "params": [_p("weight", "float", 0.4, "Weight λ", "Weight of the masked-input loss; the paper used 0.4, 0 is "
                   "plain cross-entropy.", 0.0, 4.0),
                _p("rate_min", "float", 0.0, "Lowest mask rate", "r_min; the paper used 0.", 0.0, 1.0),
                _p("rate_max", "float", 0.5, "Highest mask rate", "r_max; the paper used 0.5.", 0.0, 1.0)]},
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
    {"id": "self-probe", "number": "M14", "slot": "gradient", "title": "Self-probe gradient scaling",
     "stage": "experimental",
     "summary": "Shrinks, coordinate by coordinate and smoothed over steps, the parts of each update that would raise "
                "the loss of reference-text anchors and of the start model's own greedy answers to probe texts it "
                "wrote after two anchors (CPLUS, 2609.32771); the preservation gradient is measured at the start of "
                "every epoch. Lotse's adaptation: anchors are chunks of the reference text instead of question-"
                "answer pairs, probes and answers have fixed token lengths, and the gradient is measured without "
                "dropout. Needs reference.dataset.",
     "commands": ["pt", "sft"], "methods": list(METHODS), "requires": [], "hooks": ["pre", "optimizer"],
     "papers": ["2609.32771"],
     "params": [_p("anchors", "int", 32, "Anchors", "Chunks of reference text whose loss is protected; the paper "
                   "swept 4 to 128 without a default.", 2, 4096),
                _p("probes", "int", 512, "Self-probes", "Probe texts the start model writes and answers; the paper "
                   "used 512.", 1, 8192),
                _p("context", "int", 2, "Anchors per probe", "Anchors shown to the start model before it writes a "
                   "probe; the paper used 2.", 1, 16),
                _p("temperature", "float", 0.8, "Temperature", "Sampling temperature of the probe texts; the paper "
                   "used 0.8.", 0.05, 2.0),
                _p("probe_tokens", "int", 64, "Probe length", "Tokens of each probe text (Lotse's choice).", 4,
                   1024),
                _p("answer_tokens", "int", 16, "Answer length", "Tokens of the start model's greedy answer to each "
                   "probe (Lotse's choice).", 1, 1024),
                _p("blend", "float", 0.5, "Anchor weight", "λ in λ·g_anchors + (1 − λ)·g_probes; the paper used 0.5.",
                   0.0, 1.0),
                _p("smoothing", "float", 0.9, "Mask smoothing", "β of the moving average of the keep/drop mask; the "
                   "paper used 0.9.", 0.0, 0.999)]},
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
    {"id": "component-lr", "number": "M12", "slot": "optimizer", "title": "Per-component learning rates",
     "stage": "experimental",
     "summary": "Gives every rank-one component of a LoRA adapter its own effective learning rate (AnLR-LoRA, "
                "2609.05885): after each Adam step its change is scaled up when the component moves slowly and its "
                "Adam signal-to-noise ratio is high, with mean 1 per layer. The paper does not state its EMA "
                "coefficient and warmup; Lotse uses 0.9 and 500 steps from the paper's sweeps. Needs an Adam-type "
                "optimizer.",
     "commands": ["pt", "sft", "rlhf"], "methods": LORA, "requires": [], "hooks": ["optimizer"],
     "papers": ["2609.05885"],
     "params": [_p("alpha", "float", 2.0, "Velocity weight", "α: how strongly slow components gain; the paper used "
                   "2.0.", 0.0, 10.0),
                _p("beta", "float", 1.0, "SNR weight", "β: how strongly components with a reliable Adam direction "
                   "gain; the paper used 1.0.", 0.0, 10.0),
                _p("kappa", "float", 3.0, "Clamp", "κ: no multiplier leaves [1/κ, κ] before the mean "
                   "normalization; the paper used 3.0.", 1.0, 100.0),
                _p("ema", "float", 0.9, "Velocity EMA", "ρ of the velocity's moving average; the paper swept 0.9 to "
                   "0.999 without stating its value.", 0.0, 0.9999),
                _p("warmup", "int", 500, "Warmup steps", "Steps with every multiplier 1; the paper swept 500 to 4000 "
                   "without stating its value.", 0, 1000000)]},
    {"id": "step-search", "number": "M13", "slot": "optimizer", "title": "Step-size search",
     "stage": "experimental",
     "summary": "Keeps the optimizer's step direction and chooses its length in [0, bound] times the step from a "
                "quadratic model of the loss on the same batch (ZFO, 2610.02190). MS-SWIFT gives no closure, so "
                "the batch is captured from the training forward and replayed: three extra forward passes per step "
                "instead of the paper's two, and the slope is a central difference instead of the backward pass's "
                "(the trainer's gradient is clipped). Third-order models are left out. Needs float32 trained "
                "weights.",
     "commands": ["pt", "sft"], "methods": list(METHODS), "requires": [], "hooks": ["optimizer"],
     "papers": ["2610.02190"],
     "params": [_p("bound", "float", 3.0, "Search bound", "β: the longest step in multiples of the optimizer's; "
                   "the paper's simple initial choice is 3.", 0.01, 100.0),
                _p("epsilon", "float", 1e-3, "Probe distance", "ε: distance of the two probes along the unit "
                   "direction; the paper used 1e-3.", 1e-7, 1.0),
                _p("model", "choice", "taylor2", "Local model", "taylor2: the quadratic model (the authors' code "
                   "default); pade2: its [1/1] Padé form, endpoints only.", choices=("taylor2", "pade2"))]},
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
                   "α).", 0.0, 1.0),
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
    "fisher-selection": {
        "pros": [
            "May adapt with less forgetting by training on fewer, better chosen rows",
            "The paper reports large token savings on medical continued pre-training",
        ],
        "cons": [
            "Needs a gradient pass over the candidate rows before training",
            "Drops data; our simplified version is not yet measured",
        ],
    },
    "cost-placement": {
        "pros": [
            "Fewer adapters: smaller files and fewer layers to disturb",
        ],
        "cons": [
            "Worse in our pilot (share 0.25): less gain and more forgetting",
            "Needs statistics and a gradient pass first; no published support",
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
    "tfidf-loss": {
        "pros": [
            "May reduce word-for-word memorization of training text",
            "Almost free in compute",
        ],
        "cons": [
            "In our pilot the gain was clearly worse than plain training",
            "The paper did not show less forgetting",
        ],
    },
    "masked-input": {
        "pros": [
            "May generalize better when a small corpus is read for many epochs",
        ],
        "cons": [
            "A second forward pass every step costs time",
            "Tested in pre-training from scratch only; not yet measured by us",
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
    "self-probe": {
        "pros": [
            "May reduce forgetting even when only little reference data is available",
        ],
        "cons": [
            "Anchor gradients and probe generation cost extra compute",
            "May slow learning by shrinking updates; our variant is not yet measured",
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
    "component-lr": {
        "pros": [
            "May use the LoRA rank better and be less sensitive to the learning rate",
        ],
        "cons": [
            "Aims at task quality, not at less forgetting",
            "No effect in the first 500 steps by default; not yet measured by us",
        ],
    },
    "step-search": {
        "pros": [
            "May reduce learning-rate tuning by choosing each step's length",
        ],
        "cons": [
            "Three extra forward passes per step: clearly slower",
            "Fits the current batch only, so it may not reduce forgetting",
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
    "fisher-selection": "A gradient pass over the training rows before training",
    "cost-placement": "A gradient pass over sample rows before training",
    "curvature-init": "A gradient pass before training",
    "replay": "More training rows: the share longer",
    "settle-stop": "Negligible: one norm per matrix every step",
    "spaced-replay": "Bookkeeping per replayed row",
    "replay-on-demand": "Scores extra candidates every step",
    "tfidf-loss": "Negligible",
    "masked-input": "A second forward pass every step",
    "input-projection": "A small projection after every step",
    "self-probe": "Probe answers before training, anchor gradients every epoch, a mask every step",
    "dual-null": "Projections every step",
    "head-epsilon": "Negligible",
    "component-lr": "Negligible: vector operations every step",
    "step-search": "Three extra forward passes every step",
    "proximal-distillation": "A teacher pass every step",
    "speculative-distillation": "Text generation during training",
    "terminal-averaging": "Negligible",
    "fisher-pullback": "A closed-form step after training, seconds on a GPU",
    "graft": "Writes a complete model after training",
    "mix-merge": "Several complete runs",
}
# Modules that read the reference text themselves; a module that requires the statistics reads it through them.
READS_REFERENCE = {"statistics", "monitor", "self-probe", "replay"}
# The values that modules add to MS-SWIFT's training log.
METRICS = {
    "lotse_kl": {"label": "Forgetting, measured", "unit": "nats per token", "module": "monitor",
                 "help": "KL divergence from the start model on the test part of the reference text"},
    "lotse_predicted_kl": {"label": "Forgetting, predicted", "unit": "nats per token", "module": "monitor",
                           "help": "Predicted from the reference statistics: ½ tr(G ΔW Σ ΔWᵀ), summed over the layers"},
    "lotse_token_acc": {"label": "Token accuracy", "unit": "share", "module": "lean-loss",
                        "help": "Next tokens the model ranks first, as MS-SWIFT's token_acc"},
    "lotse_masked_loss": {"label": "Masked-input loss", "unit": "nats per token", "module": "masked-input",
                          "help": "Next-token loss on the inputs with masked tokens"},
    "lotse_component_lr_spread": {"label": "Learning-rate spread", "unit": "ratio", "module": "component-lr",
                                  "help": "Largest over smallest component multiplier"},
    "lotse_step_multiplier": {"label": "Step length", "unit": "× the optimizer's step", "module": "step-search",
                              "help": "The step length that the search chose"},
    "lotse_self_probe_conflicts": {"label": "Conflicting updates", "unit": "share", "module": "self-probe",
                                   "help": "Share of update coordinates scaled down for conflicting with the probes"},
    "lotse_averaged_snapshots": {"label": "Averaged snapshots", "unit": "count", "module": "terminal-averaging",
                                 "help": "Snapshots in the final average"},
    "lotse_frozen_share": {"label": "Settled matrices", "unit": "share", "module": "settle-stop",
                           "help": "Share of the trained matrices frozen because their gradient settled"},
    "lotse_protected_directions": {"label": "Protected directions", "unit": "per layer", "module": "input-projection",
                                   "help": "Input directions kept free of updates, mean over the layers"},
}
SWIFT = "4.6.2"  # the MS-SWIFT version that this release is tested with

for _module in MODULES:
    _module["source"] = "lotse"
    _module["pros"], _module["cons"] = NOTES[_module["id"]]["pros"], NOTES[_module["id"]]["cons"]
    _module["cost"] = COSTS[_module["id"]]
    _module["reads_reference"] = _module["id"] in READS_REFERENCE
BY_ID = {module["id"]: module for module in MODULES}
INSTRUMENTS = tuple(module["id"] for module in MODULES if module["slot"] is None)


def plugins(value: str | None = None) -> tuple[dict, dict, list]:
    """`(entries, paths, problems)` of the admin plugins in LOTSE_PLUGINS (see `lotse.plugins`)."""
    from . import plugins as found
    return found.discover(BY_ID, SLOT_IDS, COMMANDS, METHODS, STAGES, INSTRUMENTS, value)


def by_id() -> dict:
    """Every module that this Lotse offers: its own and the valid admin plugins."""
    entries, _paths, _problems = plugins()
    return {**BY_ID, **entries} if entries else BY_ID


def manifest(version: str) -> dict:
    """The document that `lotse manifest` prints and Luntu reads; `plugin_problems` lists the plugins that were left
    out and why, for the admin."""
    entries, _paths, problems = plugins()
    return {"format": 1, "lotse": version, "swift": SWIFT, "commands": list(COMMANDS), "methods": list(METHODS),
            "slots": SLOTS, "modules": MODULES + list(entries.values()), "metrics": METRICS,
            "plugin_problems": problems}
