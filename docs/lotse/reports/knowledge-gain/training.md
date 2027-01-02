# Knowledge gain: optimisation, parametrisation and default settings

2027-01-01 · Researcher (Opus 5.5) · read-only, nothing run. Question (author): how do we raise **knowledge
acquisition** (learning new facts from a user's documents) efficiently, with default settings or Lotse plugins,
according to public research as of today? Forgetting is out of scope (covered). Sibling reports on the data side
(restatement, QA share, context distillation) are in [quality.md](../next-steps/quality.md) §3–4 and are not repeated
here; this report covers the update, the objective, the schedule and the parametrisation.

Ratings as in [evidence.md](../evidence.md): **strong** (independently replicated or widely adopted with
measurements), **medium** (peer-reviewed or strong lineage, not replicated), **weak** (one preprint or our own idea),
**contradicted**. "Held-out" means the source measured questions or paraphrases that were not the training text, not
training-format loss. Most papers were read as abstract plus selected sections (HTML); where numbers come from the
full text this is said. Our setting: Qwen3-0.6B-Base, LoRA r16, α 32 (scale 2), all-linear, batch 16, max_length 256,
1–2 epochs, cosine or constant, lr 1e-4…4e-4, MS-SWIFT defaults otherwise (weight decay 0.1, LoRA dropout 0.05).

## 1. Why our knowledge part is ≈ 0: the literature predicts it

[rescore-light.md](../rescore-light.md): true-answer gain minus permuted-answer gain ≈ 0 for every arm; the 2.8–3.1
nats of cloze gain are answer format. Four independent lines of work say this is the expected first phase of fact
learning, not a failure of the modules.

| Finding | Source (venue, scale, replicated?) | What it means for us |
| --- | --- | --- |
| Fact learning has three phases: first the **marginal distribution of attribute values** (the "no-knowledge baseline"), then a plateau, then individual-specific recall. The plateau is **nearly proportional to the number of individuals**; new individuals in fine-tuning need "numerous training steps" | [Zucchet et al., COLM 2025](https://arxiv.org/abs/2503.21676) (HTML read), 44M–400M from scratch, phases persist across sizes; one group | Our permuted-answer control measures exactly phase 1 vs phase 3. 1 000 entities × ~3 exposures per epoch is on the plateau. |
| Full storage needs ~1 000 exposures per fact; ~2 bits/parameter; junk data lowers capacity, a domain-name prefix restores it | [Allen-Zhu and Li, Physics of LMs 3.3](https://arxiv.org/abs/2404.05405) (ICLR 2025), from scratch; lineage widely cited, capacity figure reproduced for adapters ([2607.21351](https://arxiv.org/abs/2607.21351): LoRA 2–3.4 bits/trainable parameter, preprint) | Exposures, not capacity, bind: r16 on 0.6B has ≈10.1 M LoRA parameters ≈ 20 Mbit, corpus-v2 ≈ 1e5 bits of facts. |
| Facts are acquired by small probability increments per exposure and then forgotten by a power law; duplication speeds forgetting; larger batches forget acquired facts more slowly | [Chang et al., NeurIPS 2024](https://arxiv.org/abs/2406.11813), OLMo checkpoints, full training | 3 exposures per epoch give increments too small to survive the rest of the epoch. |
| Fact-injection studies on pretrained models train **tens of epochs**: Qwen3-4B QLoRA, 100 epochs at 2e-4; 3 000 unknown facts not learned in 10 epochs (Llama-3.1-8B LoRA); 30–50 epochs at 2e-5/1e-4 | [2608.25677](https://arxiv.org/abs/2608.25677) (EMNLP 2026 Findings, HTML read, 5 seeds); [Pletenev et al., NAACL 2025 Findings](https://aclanthology.org/2025.findings-naacl.243/); [2607.08393](https://arxiv.org/abs/2607.08393) (preprint) | Our 1–2 epochs are one to two orders of magnitude below what any knowledge paper uses. |

**Consequence:** no update-side module can be judged on knowledge until plain training leaves the plateau. The first
experiment (§4, K1) measures where that happens on our setup; it is cheap and decides everything else.

## 2. Levers, one by one

"Fit" says where it would live: **default** (a setting of plain), **plugin** (a Lotse module in a slot), or **none**.
Cost is on the RTX 4070 Ti SUPER 16 GB at 0.6B unless said otherwise.

### 2.1 Exposures, learning rate, schedule (the main lever)

| Lever | Evidence on held-out knowledge | Rating | Cost | MS-SWIFT/PEFT | Fit |
| --- | --- | --- | --- | --- | --- |
| **More epochs** (10–30) over the same documents | §1 table; all four lines agree that facts need many exposures; paraphrase QA rises with training in 2608.25677 (numbers in Table 2 there) | **strong** (direction); amount at 0.6B LoRA unknown | linear in epochs: corpus-v2 ≈ 100 s/epoch (188 steps × 0.53 s) | `num_train_epochs` | default, with a stopping rule |
| **Higher constant LR** for long runs | [LoRA Without Regret](https://thinkingmachines.ai/blog/lora/) (Thinking Machines, 2025-09-29, blog; reproduced by [HF TRL](https://huggingface.co/docs/trl/main/en/lora_without_regret)): LoRA's optimal LR ≈ 10× full FT, ≈ 15× for runs under ~100 steps, nearly rank-independent with α fixed; measured on loss, not knowledge. Fact papers use 2e-4 (QLoRA, 4B) to 5e-4 | medium for knowledge | free | `learning_rate`, `lr_scheduler_type constant_with_warmup` or `warmup_stable_decay` (transformers, via `lr_scheduler_kwargs`) | default (sweep) |
| **Schedule shape** (WSD vs cosine vs constant) | At 188–376 steps second order ([Pareja et al., ICLR 2025](https://arxiv.org/abs/2412.13337)); WSD matches cosine and allows branching at several epoch counts ([Hägele et al., NeurIPS 2024](https://arxiv.org/abs/2405.18392)). No knowledge-specific fine-tuning study found | medium (as a sweep tool) | free | as above | default |
| **Weight decay 0** on LoRA (MS-SWIFT default 0.1) | Decoupled decay pulls A, B to 0 each step; forgetting of seen examples is tied to cumulative AdamW decay ([Bordt et al. 2410.03249](https://arxiv.org/abs/2410.03249), preprint, pre-training). Per epoch at 4e-4: ~0.75 % shrink, ~20 % over 30 epochs. No fine-tuning knowledge study | weak | free | `weight_decay 0` | default candidate, inside K2 |
| **Batch size** | LoRA tolerates large batches worse than FFT, gap independent of rank (LoRA Without Regret, loss); larger batches forget acquired facts more slowly (Chang et al.). Opposite pulls | medium (each), net unknown | free | `per_device_train_batch_size` | already in phase-2 screening |

### 2.2 LoRA vs full fine-tuning, rank, α, modules

| Lever | Evidence (held-out?) | Rating | Cost | Fit |
| --- | --- | --- | --- | --- |
| **Full FT instead of LoRA** | Mixed. LoRA learns less in CPT, even at r256 ([Biderman et al., TMLR 2024](https://arxiv.org/abs/2405.09673), code/maths, 7B). But on new facts FFT (lr 2e-5) reached only ~76 % paraphrase EM vs 85–94 % for QLoRA r16–32 ([2608.25677](https://arxiv.org/html/2608.25677v1), Qwen3-4B, held-out paraphrases); FFT ≈ LoRA on a book MC test ([MiCA paper](https://arxiv.org/html/2604.01694), 7B). LoRA limits forgetting (Biderman; [WikiBigEdit](https://proceedings.mlr.press/v267/thede25a.html)) | medium, no winner for knowledge | 0.6B full FT fits 16 GB (≈10 GB weights+AdamW states+grads, plus activations with checkpointing; 8-bit Adam if needed); 1.7B needs 8-bit Adam; ≥4B no | comparison arm only (`tuner_type full` exists) |
| **Rank** | 2608.25677: higher rank → more paraphrase acquisition at fixed steps, much more forgetting (r64 OOD 28 vs 71). But they set **α = 2r**, which raises the effective step with rank; LoRA Without Regret shows learning curves are rank-invariant early with α fixed. Our reading: that frontier is partly an effective-LR frontier. Capacity saturates with rank ([2609.03900](https://arxiv.org/abs/2609.03900)); "rank must grow with corpus size" ([2607.21861](https://arxiv.org/abs/2607.21861), single-author preprint) | medium | r64 ≈ 4× adapter memory (≈40 M params, still small) | default only when facts approach capacity: keep r16 while 2 bits × LoRA params ≫ estimated fact bits |
| **α / rsLoRA** | α fixed with 1/r scaling gives rank-invariant optimal LR (LoRA Without Regret); rsLoRA ([2312.03732](https://arxiv.org/abs/2312.03732)) changes the LR with rank. At fixed rank both are only an LR rescale | medium | free | setting: keep α = 32 fixed in rank sweeps, or sweep LR per rank |
| **MLP vs attention** | MLP LoRA memorises new facts better than attention LoRA ([Ge et al., ACL 2024 short](https://aclanthology.org/2024.acl-short.53/), editing-style QA); attention-only underperforms MLP-only even at matched parameters, attention adds nothing on top (LoRA Without Regret, loss); MLP adapters store more bits than attention adapters of equal size (2607.21351) | medium–strong (consistent, three groups) | MLP-only r≈22 ≈ same params as all-linear r16 | setting (`target_modules gate_proj up_proj down_proj`); already in phase-2 screening — add the knowledge metric to it |

### 2.3 LoRA variants claimed better for knowledge

| Variant | Claim and evidence | Rating | Fit |
| --- | --- | --- | --- |
| DoRA, PiSSA | contradicted under tuned/faithful settings ([AACL 2026 audit](https://aclanthology.org/2026.aacl-long.291.pdf); [2602.04998](https://arxiv.org/abs/2602.04998): 9 variants within 0.43 % on Qwen3-0.6B) | contradicted | none (`use_dora`, `init_weights pissa` exist) |
| LoRA+, LoRA-GA | faster convergence, not knowledge; advantage vanishes under tuning (2602.04998); LoRA+ ratio brittle ([2610.32142](https://arxiv.org/abs/2610.32142)) | weak | none |
| MoRA (square high-rank update) | better on UUID memorisation and CPT ([2405.12130](https://arxiv.org/abs/2405.12130), authors only, 7B) | weak | none (not in PEFT core; custom module) |
| MiCA (minor singular directions) | "up to 5.9×" knowledge; full text: 61.3 vs 58.3 (LoRA) on 300 MC questions, 39.2 vs 29.4 on 102 questions, configs chosen on the test set, q/v only, no error bars ([2604.01694](https://arxiv.org/html/2604.01694), preprint, 7B) | weak (selection bias) | none; also conflicts with M3's logic (it trains where the weights are weak, M3 where general inputs are weak) |

### 2.4 Memory layers and sparse memory fine-tuning

- [Sparse memory fine-tuning](https://arxiv.org/abs/2510.15103) (Meta, preprint 2025) on [memory-layer models](https://arxiv.org/abs/2412.09764): learns TriviaQA facts as well as full FT, NQ drop 11 % vs 89 % (FFT) and 71 % (LoRA). Needs a model pretrained with memory layers.
- Retrofits to Qwen2.5-0.5B exist ([2604.05248](https://arxiv.org/abs/2604.05248), [2605.03229](https://arxiv.org/abs/2605.03229); one student group, preprints): replace 3 FFNs by memory layers plus a healing stage. On MedMCQA the acquisition was **smaller** than LoRA's (+2.5 points), forgetting smaller.
- Rating: medium (Meta, original), weak (retrofits). Its benefit is forgetting, which we cover. Cost: architecture change,
  healing run, no MS-SWIFT or PEFT support, no merge into a plain checkpoint. **Fit: none.**

### 2.5 Objective and token-level loss

| Lever | Evidence (held-out?) | Rating | Cost | Fit |
| --- | --- | --- | --- | --- |
| **Demasking objective**: a masked copy of the document in context (mask ratio ~U(0.05, 0.95)), the model writes the original; loss on the original only | [Pan et al., 2510.09885](https://arxiv.org/html/2510.09885v7) (preprint v7, HTML read; 3–8B instruct models, Llama and Qwen): without paraphrases, forward/backward QA (ROUGE-1 recall) on fictitious biographies 0.106/0.001 (plain) → 0.898/0.643; Wiki 2025 events 0.478/0.321 → 0.778/0.762; at equal FLOPs; less MMLU/GSM8K/IFEval drop than plain in 19 of 21 cells. ROME/MEMIT/UnKE stayed near zero | weak (authors only; large held-out effect; LoRA vs full not stated in the part read) | 2× tokens per row; at equal FLOPs half the passes | **plugin** (data slot: row transform; base-model form needs a plain-text prompt instead of a chat template) |
| **Fact-span up-weighting / role-balanced loss** | [GB-SFT, 2611.29127](https://arxiv.org/abs/2611.29127) (preprint): in legal QA citations take 81 % of loss weight, answers 5 %; balancing matches "mask all but the knowledge payload" and beats token-reweighting baselines; label-free partitions recover ≤ 1/3 of the gain | weak | free | **plugin** (loss slot); corpus-v2's generator knows the attribute spans; real corpora need a tagger |
| Rho-1 selective LM (excess loss vs a reference model) | [NeurIPS 2024](https://arxiv.org/abs/2404.07965), maths CPT, authors; no independent replication found; a Marin SFT pilot predicts no gain ([issue](https://github.com/marin-community/marin/issues/13381)) | weak; for knowledge it down-weights exactly the surprising fact tokens | 1 reference forward | none |
| Salient-span masking | +closed-book QA for T5 ([Roberts et al., EMNLP 2020](https://arxiv.org/abs/2002.08910)); encoder-decoder only; demasking is its autoregressive successor | medium (lineage) | — | via demasking |
| Loss on answer spans only (QA rows) | Plain fine-tuning with a conditional (answer-only) loss is competitive with MEMIT for mass edits ([2402.11078](https://arxiv.org/abs/2402.11078), preprint) | weak | free | setting (MS-SWIFT `loss_scale default` already masks the prompt for `sft`); relevant only with a QA share (quality.md §3.3) |

### 2.6 Packing, curriculum

- **Packing:** MS-SWIFT packs padding-free; with `--attn_impl flash_attn` packed rows do not see each other
  ([MS-SWIFT docs](https://swift.readthedocs.io/en/latest/Instruction/Command-line-parameters.html)). Cross-document
  attention hurts ([Zhao et al., ACL 2024](https://aclanthology.org/2024.acl-long.427)), so packing is safe only with
  that mask. Grouping related documents raised "knowledge memorisation" +9.8 % there (pre-training, BM25Chunk), but
  our own inference is that packing the **same entity's** documents into one context lets later documents copy facts
  from context instead of storing them ([in-context pre-training](https://arxiv.org/abs/2310.10638) is the lineage).
  Keep one document per row or packing with the intra-document mask; do not group by entity.
- **Entity curriculum:** training first on a subset of individuals, or sampling individuals with an inverse power law
  (exponent 0.6–0.8), shortens the plateau and improves final knowledge (Zucchet et al., from scratch). Free; a
  batch-slot plugin. Rating weak for the target case (not shown for fine-tuning).

### 2.7 Knowledge editing instead of training

- AlphaEdit ([ICLR 2025](https://proceedings.iclr.cc/paper_files/paper/2025/hash/29c8c615b3187ee995029284702d3f43-Abstract-Conference.html), oral; award per NUS) and MEMIT edit (subject, relation, object) triples.
- Against them as a route for documents: under real QA evaluation editing success falls from ~96 % to ~40 %, MEMIT
  degrades sharply in sequential use ([Mirage of Model Editing, ACL 2025](https://aclanthology.org/2025.acl-long.745/));
  LoRA fine-tuning beats MEMIT and WISE at scale ([WikiBigEdit, ICML 2025](https://proceedings.mlr.press/v267/thede25a.html));
  on document knowledge ROME/MEMIT/UnKE stay near pre-training accuracy (2510.09885).
- Rating: strong against editing for documents; medium for ≤ ~100 clean triples. **Fit: none** for Lotse's use
  (users bring documents, not triples).

### 2.8 Optimiser

Muon learns tail associations better than Adam ([2509.26030](https://arxiv.org/abs/2509.26030), controlled tasks;
theory [2610.02798](https://arxiv.org/abs/2610.02798)), but for fine-tuning Adam-pretrained models no reliable gain
([evidence.md](../evidence.md) finding 6), and Muon on LoRA factors is not what those papers test. Rating weak for us.
**Fit: none now.**

## 3. Ranked shortlist

| # | What | Fit | Rating | Expected effect on the knowledge part | Cost | Cheapest experiment |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | **Exposures: 8–32 epochs**, constant or WSD LR, stopping on a knowledge probe | default (epochs, scheduler) + the existing stopping slot | strong (direction) | the only lever the literature says moves phase 1 → 3; size at 0.6B LoRA unknown; expect forgetting to grow, handled by replay/M3 | 1× per epoch (≈100 s on corpus-v2) | **K1** below |
| 2 | **LR × epochs grid with weight decay 0** | default | medium | decides the operating point; higher LR shortens the plateau in step count if it stays stable | free per run | **K2** |
| 3 | **Demasking plugin** | plugin (data) | weak (large reported held-out effect, reversal too) | largest per-exposure gain reported without a generator model; at 0.6B base untested | 2× tokens/row | **K3** |
| 4 | **Entity curriculum / power-law sampling** | plugin (batch) | weak | shorter plateau (from-scratch evidence) | free | **K4** |
| 5 | **Fact-span loss weighting** (role-balanced) | plugin (loss) | weak | more gradient on the fact tokens, less on the 36 % filler; overlaps boilerplate masking (quality §3.4) | free | **K5** |

Conditional: MLP-only adapters and rank only once a corpus approaches adapter capacity; full FT as one comparison arm
in K1 (0.6B only). All of this respects D7 (no default change before the real-corpus check): K1–K5 are measurements.

**Experiments** (plain LoRA r16, α 32, all-linear, seed 1 to screen, 3 seeds to keep; judged on the knowledge part =
true minus permuted, cloze and exact match; light tier on log-spaced epochs 1, 2, 4, 8, 16, 32). The harness needs an
evaluation subset restricted to the trained entities.

- **K1, onset curve:** subsets of 100, 300 and 1 000 entities, constant 4e-4 after 5 % warmup, 32 epochs, plus one
  full-FT arm (1e-5…4e-5) at 300. Tests Zucchet's prediction (onset ∝ number of entities) on our model. GPU ≈ 1.3 h
  (training 100 + 300 + 1 000 entities ≈ 5 + 16 + 53 min) plus ≈ 20 min evaluation. If even 100 entities show no
  onset by epoch 32, the instrument or LoRA's step size is the problem, not the modules.
- **K2, LR and decay:** at the subset where K1 shows onset, {2e-4, 4e-4, 8e-4, 1.6e-3} × weight decay {0, 0.1},
  WSD with decay branches at 4, 8, 16 epochs. ≈ 1 h.
- **K3, demasking:** the same subset, document → "masked copy \n\n original" with loss on the original, at equal
  FLOPs (half the epochs) and at equal epochs. ≈ 0.5 h. Reversal check: questions from attribute to entity.
- **K4, curriculum:** first 25 % of the steps on 20 % of the entities, then all; and Zipf(0.7) row sampling. ≈ 0.5 h.
- **K5, loss weight:** ×3 on attribute-value tokens (spans from the corpus generator) vs ×1, with and without
  boilerplate mask. ≈ 0.5 h.

Everything from K2 on runs at the epoch count K1 picks, with replay-25 as in E1 once plain is characterised, because
forgetting rises with epochs.

## 4. Hype or unreplicated

- **MiCA "5.9× more knowledge"**: configurations picked on the test set, 102–300 MC items, q/v only, no error bars.
- **MoRA, DoRA, PiSSA, LoRA+, LoRA-GA for knowledge**: authors-only or contradicted; vanish under a tuned baseline.
- **"Higher rank learns more facts"** (2608.25677): real, but confounded with α = 2r (a larger effective step); test
  LR first.
- **Sparse memory fine-tuning for Qwen**: retrofits are student preprints; acquisition below LoRA; its benefit is
  forgetting.
- **Muon learns facts better**: theory and controlled tasks, not LoRA fine-tuning of a pretrained model.
- **Knowledge editing as a substitute for training on documents**: evaluation mirage; fails on documents.
- **Rho-1 for knowledge**: no independent replication; it selects away from the fact tokens.
- **Demasking** is also unreplicated (one group); it is ranked only because its held-out effect is large and K3 is
  cheap.

## Assumptions

- Time per epoch from C1 (188 steps, 0.53 s/step); evaluation at ~1 min per light checkpoint (next-steps §2).
- Full FT memory at 0.6B is estimated (bf16 weights, fp32 AdamW states, bf16 grads), not measured.
- Whether Qwen3-0.6B-Base follows a plain-text demasking prompt without a chat template is untested.
