# Knowledge gain: what to measure, test and switch on in K1

Evaluator, 2027-01-01. Sources: [data](../reports/knowledge-gain/data.md) **[D]**,
[training](../reports/knowledge-gain/training.md) **[T]**, [measurement](../reports/knowledge-gain/measurement.md)
**[M]**; context: [rescore-light](../reports/rescore-light.md), [next steps](next-steps.md) (D1–D7, phases),
[next milestone](../../proposals/next-milestone.md) §3 (K1). Retrieval and the knowledge base are
designed in [knowledge base](../../proposals/knowledge-base.md) and not repeated here.
**(A)** = estimate. Forgetting is out of scope. Replay-25, M3 and the forgetting gates stay as decided.

The author asked how to raise knowledge acquisition with default settings or Lotse plugins. Later orders: do
everything proposed; generator-based methods (the user's own chat model through Ollama) are allowed. That lifts D6 and
answers A8 for K1. The team lead records it in `resolutions.md`.

## 1. Findings that decide the direction

1. **Exposures are the limit, not capacity.** r16 on 0.6B has ≈ 10 M LoRA parameters (≈ 2·10⁷ bits). A 1 M-token
   corpus holds 10⁵–10⁶ bits of facts (A). Each fact is seen about 3 times per epoch over 1–2 epochs. Fact-injection
   studies use tens to hundreds of epochs: 100 (Zheng, QLoRA 4B), 64 (KItCAT), 480–640 (demasking). Our knowledge
   part ≈ 0 is the predicted first phase of fact learning (Zucchet). It is not a failure of the modules.
   [T §1, §2.1; D §1, §2.8; M §2.2]
2. **The instrument is not ready for a real corpus.**
   - Teacher-forced EM is too strict: substring match 69.1 % against LLM-graded 88.4 %.
   - Gold-answer log-likelihood is exposed to format, the way our cloze gain was.
   - There is no open-book filter.
   - 600 against 150 unpaired items give a ±5.6-point half-width.
   - K1.6 picks the scale on the set it reports.
   [M §1.3, §3]
3. **Retrieval wins for new facts. Training complements it.**
   - At 7B, fine-tuning on the raw text gave +2.3 / −13.4 / +5.5 points and RAG +39 / +23 / +42.
   - Raw CPT on 1.3 M tokens stayed ≤ base.
   - Realistic targets at 0.6B (A): 0–3 points for 1 raw epoch, 2–8 for 3–5 epochs, 10–30 for about 10 forms per
     fact. Reversal, 2-hop and "use" questions stay near 0–5.
   - A useful product claim needs ≥ 5 points and ≥ 20 % of the open-book gain.
   [M §2.1–2.3]
4. **Generator-based diversity has the best evidence at 7–8B but transfers badly down.**
   - At 8B, self-QA reached 47.9 % against 15.9 % for repetition. SPA, Active Reading and SMT reproduce each other.
   - Mixed training beats two-stage training (2.8–4B). QA:document 1:1 was the best ratio.
   - An 8B generator was as good as a 70B one.
   - SMT's tokens to RAG parity: 102× the corpus at 14B, 813× at 1.7B (projected). Nothing exists at ≤ 1B with LoRA.
   [D §2.1, §2.2]
5. **Demasking and sentence views: cheap, promising, thinly evidenced.**
   - [D] rates demasking medium, because 2612.00901 reproduced it. [T] and [M] rate it weak. The two groups share one
     regime: 3–8B models, 94–100 documents, 480–640 epochs, full fine-tuning in fp32. Our reading: weak to medium.
   - Under LoRA r64, sentence views beat demasking in all four directions (biography backward 62.7 against 15.0).
     LoRA is our case, so sentence views go first.
   - Neither needs a generator. [D §2.3, §2.4; T §2.5; M §5]
6. **Settings: LR is the open lever. Rank is not, and LoRA stays.**
   - The rank gain in 2608.25677 comes with α = 2r, which raises the effective step. [M] reads that paper as "keep
     r16" (retention), [D] as support for the phase-2 rank screen. Since capacity does not bind, keep r16, α 32.
   - LoRA's optimal LR is ≈ 10× full fine-tuning's (blog, reproduced by TRL; measured on loss). Weight decay 0.1
     shrinks the adapter ≈ 0.75 % per epoch at 4e-4, ≈ 20 % over 30 epochs (weak).
   - Full FT against LoRA has no winner: 75–76 % against 79–93 % paraphrase EM at 4B, though LoRA learns less in
     CPT. Full FT would also bypass K1.6's adapter-scale export (A).
   - MLP targets: medium–strong, but they matter only near capacity.
   [T §2.1, §2.2; M §2.1, §2.2; D §2.8]

## 2. Staged plan inside K1

Each pass rule is written into the experiment spec before the run. The **knowledge part** is the
difference-in-differences of free-generation EM:
(after − before) on trained documents − (after − before) on held-out documents. Its 95 % interval comes from a
bootstrap by document. On corpus-v2, the untrained entities are the held-out documents (A).

**(a) Measurement first** (K1.1, K1.4; GPU +0.5 h over their 2.0 h, A).
- Score paired per question, with the document bootstrap.
- Gold-versus-distractor log-prob margin: 3–5 distractors of the same answer type. It replaces gold log-likelihood.
- Free generation (greedy, ≤ 32 tokens), SQuAD normalisation and aliases, EM and F1. Teacher-forced EM stays a strict
  secondary and the P1-E regression.
- Open-book filter at 0.6B (also recorded at 1.7B). Report closed-book, BM25 top-3, oracle document and the share of
  the open-book gain.
- ≥ 300 held-out questions. A 50/50 dev/test split of the trained-document questions; K1.6 chooses on dev.
- Confidence shift and about 100 in-domain known facts in place of the false-answer rate (≈ 1 − EM for a base model).
- A positive control: training on the trained documents' own QA pairs.
- *Pass:* positive control lower bound ≥ 30 points (A). Base-model interval contains 0. P1-E is reproduced (EM 0.100,
  permuted ≈ true). A rerun is bit-identical. After filtering, ≥ 300 test and ≥ 300 held-out questions remain.
  ≤ 3 min per checkpoint.
- *Decides:* whether any training result can be judged. If the positive control fails, (b)–(d) wait.

**(b) Exposure curve, the cheapest decisive experiment** (new WP before K1.3, and before K1.2's screening; GPU ≈ 2.5 h, A).
- Plain LoRA r16 on corpus-v2 subsets of 100, 300 and 1 000 entities. Constant 4e-4 after 5 % warmup, 32 epochs,
  checkpoints at epochs 1, 2, 4, 8, 16 and 32. Training ≈ 5 + 16 + 53 min [T §3].
- At 300 entities, also a replay-25 arm (×1.27–1.37 time) and a full-FT arm (1e-5…4e-5, ≈ 10 GB, estimated).
- Seed 1 everywhere; seeds 2–3 at 300 entities.
- *Rule:* e\* is the first epoch whose knowledge part (DiD, and true minus permuted) has a lower bound > 0.
  - No onset at 100 entities by epoch 32, for LoRA and full FT alike: stop (c) and (d) at 0.6B. The knowledge route
    is the knowledge base, and Luntu says so.
  - Full FT shows onset and LoRA does not: (c) starts with the LR grid.
  - e\* grows with the number of entities (Zucchet): a curriculum arm enters (c).
  - Replay-25's e\* > 2× plain's (A): revisit the replay share ([D] §2.8, mixing threshold).
- *Decides:* the epoch count for (c) and (d), whether LoRA stays, and whether phase 2's 1-epoch screens describe the
  operating point.

**(c) Generator-free plugins and settings** (corpus-v2 screen ≈ 4 h; real-corpus check inside K1.3's 10.5 h, whose
WSD 1/2/4-epoch branches it replaces; A).
- At the smallest subset with onset, E1 at e\*:
  - LR {2e-4, 4e-4, 8e-4, 1.6e-3} × weight decay {0, 0.1}, with WSD branches;
  - MLP-only at equal parameters, inside phase 2's screen;
  - `sentence-views`, `demask` and both, at equal steps and at equal epochs, 3 seeds;
  - reversal questions reported.
- Then E1 against the winner on K1.1's corpus, with early stopping on the dev split.
- *Pass:* the paired knowledge gain over E1 has its interval above 0 over 3 seeds (5 to adopt). Forgetting is
  non-inferior by phase 3's rule: wiki KL ratio ≤ 1.1 at equal cloze, gated benchmarks ≥ −2 points.
- *Decides:* the epoch, LR and decay defaults and the data plugins of K1.7's recipe (D7, A7).

**(d) Generator-based** (corpus-v2: phase 3's existing QA share from `sft.jsonl`, no generator; real corpus ≈ 3 h
training, A; generation time unmeasured, so first time 50 documents).
- `self-qa`: 20 QA per document from the user's ≥ 4B instruct model. Filters: answer in the source, instruction-like
  spans removed. Mixed 1:1 with the documents, against (c)'s winner at equal steps.
- Leakage dedup against every test question: drop shared 8-grams or ROUGE-L ≥ 0.5 (A).
- `restate` at 10×, only if `self-qa` passes. It runs against 10 extra epochs of sentence views at equal training
  tokens [D §3].
- *Pass:* (c)'s rule, plus a gain in the low-overlap stratum with its interval above 0, and zero test questions above
  the dedup threshold.
- *Decides:* whether Luntu offers a generator step, and whether more than 10× is worth its cost.

K1's queue grows from about 27 to about 35–37 GPU hours plus generation (A).

## 3. Proposed plugins and default changes

| Name | Kind | Evidence | Cost | Stage |
| --- | --- | --- | --- | --- |
| Knowledge tier: paired DiD, margin, free-generation EM/F1, open-book share, confidence shift | evaluator | strong as practice [M §1.2] | ≤ 3 min per checkpoint | a |
| More epochs, set from e\* | default | strong in direction; amount at 0.6B unknown [T §2.1] | ≈ 100 s per corpus-v2 epoch | b, c |
| `knowledge-stop`: early stop on dev-split knowledge | training hook (`stopping`) | medium [M §4] | 1 probe per epoch; needs a generated dev set on user corpora (A) | c |
| Constant or WSD schedule; LR grid | default | medium [T §2.1] | free | c |
| Weight decay 0 | default candidate | weak [T §2.1] | free | c |
| r16, α 32 kept; LR tuned per rank in phase 2 | default (kept) | medium [T §2.2] | free | c |
| MLP-only targets | default candidate | medium–strong; only near capacity [T §2.2] | free | c |
| Full fine-tuning | comparison arm only | medium, no winner [T §2.2] | ≈ 10 GB at 0.6B (est.) | b |
| Replay-25 (D3) | default (kept) | measured on forgetting | ×1.27–1.37 time | b |
| `sentence-views`: shuffle per epoch, title prefix, optional sentence masking | data plugin | weak [D §2.3] | free, ×1–2 tokens | c |
| `demask`: masked copy → original, fresh mask per epoch | data plugin | weak–medium [D §2.4] | ×2 tokens per row | c |
| Packing guard: one document per row or intra-document mask, no grouping by entity | default guard | medium plus own inference [T §2.6] | free | c |
| `self-qa`: 1:1 mix, filters, dedup | data plugin (generator) | medium–strong at 7–8B, none at ≤ 1B [D §2.1] | 1–3× corpus generated; ×2 training tokens | d |
| `restate`: SPA's 7 prompts, ≤ 10× | data plugin (generator) | strong at 8B, weak at 0.6B [D §2.2] | 10× generated and trained | d, conditional |
| Entity curriculum; fact-span loss weight | training hooks (`batch`, `loss`) | weak, from-scratch or one preprint [T §2.5, §2.6] | free | c, only if (b) triggers it |

## 4. Stop or do not pursue

- **Restatement at ≥ 100× the corpus, Active Reading at scale:** 1 T tokens. SMT projects 813× for RAG parity at
  1.7B. Out of budget.
- **Doc-to-LoRA, generative adapters:** they need a hypernetwork meta-trained for days on 8 H200s. None exists for
  Qwen3-0.6B.
- **SEAL:** an RL loop over the generator, surpassed by plain prompting. Its SQuAD base is at 33 % (leakage).
- **Knowledge editing (MEMIT, AlphaEdit) for documents:** success falls from ~96 % to ~40 % under real QA
  evaluation, and it fails on documents.
- **Input corruption (KItCAT):** the independent check found forward recall only (biography backward 0.0).
- **DoRA, PiSSA, LoRA+, LoRA-GA, MoRA, MiCA:** contradicted under tuning, or configurations chosen on the test set.
- **Higher rank for knowledge:** confounded with α = 2r, and capacity does not bind.
- **Memory layers, sparse memory fine-tuning:** an architecture change. The retrofits acquired less than LoRA; their
  benefit is forgetting.
- **Rho-1:** it down-weights the surprising fact tokens.
- **Muon:** not tested on LoRA fine-tuning.
- **Deductive closure, Self-Tuning:** they need a strong reasoner, and self-QA covers the rest.
- **Test-time training and parametric RAG:** inference-side; the knowledge base covers that need.
- **An LLM judge as a gate:** its priors override the reference on post-cutoff facts. Use it for an audit only.
- **Capacity figures (2–3.6 bits per parameter) as a product promise:** they come from synthetic data on models
  trained from scratch.

## 5. Decisions for the author

- **G1, K1 acceptance wording:** take (a) into K1.1 and K1.4. DiD replaces "trained minus held-out". The margin
  replaces gold log-likelihood and the confidence shift the false-answer rate. ≥ 300 held-out questions and a
  dev/test split. *Default: yes.*
- **G2, order:** stage (b) runs before K1.2's screening and K1.3, after L1's rescoring. *Default: yes.*
- **G3, generator in Luntu:** an opt-in step, used only when a ≥ 4B instruct model is configured, until (d) passes on
  the real corpus. *Default: opt-in.*
- **G4, question writer:** test questions come from a different prompt family than `self-qa`, with the dedup rule
  and the 30-row author check (A3). A different model where one is available. *Default: yes.*
- **G5, full fine-tuning:** a comparison arm only, with no Luntu path. *Default: yes.*
- **G6, budget:** K1 GPU queue ≈ 35–37 h plus generation (A). *Default: accept.*
