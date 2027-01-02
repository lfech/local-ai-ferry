# Next steps: training quality

Researcher, 2026-12-31 22:00 CET. Read-only: no GPU, no code changed. Question: what raises the domain gain at
equal forgetting, or lowers forgetting at equal gain, beyond M3+M11 (Δg +1.03 at 1e-4, [c1.md](../c1.md))?
Inputs: [evidence.md](../evidence.md), [triage-1.md](../triage-1.md) §7, [c1.md](../c1.md),
[method-triage](../../proposals/method-triage.md), [the module catalogue](../../proposals/collateral-aware-training.md),
the sibling [evaluation.md](evaluation.md), and `result.json` of `data/runs/{c1,c2,r1-replay,r1-const}`.

Ratings as in evidence.md: **strong** (independently replicated or widely adopted with measurements), **medium**
(peer-reviewed or a strong lineage, this claim not replicated), **weak** (one preprint or our own idea),
**contradicted** (independent results against it). "Target case": LoRA r16 on Qwen3-0.6B-Base, a small domain
corpus. "≤1B LoRA" says whether a source showed the effect with LoRA at ≤1B. Most papers were read as abstract
plus selected sections; where a number comes from the full text this is said. R1b and R1a are not judged yet, so
numbers from them are **preliminary**.

## Ranked shortlist

| # | What | Slot | Rating | ≤1B LoRA shown | Cost | With M3+M11 | First test (§ below) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | **Replay as the base of every run**, then modules on top; add the KL-to-base form and self-generated replay | data, loss | strong (replay); medium (KL and self-generated) | ours, prel. | 1.05 to 1.4× time | complementary, partly redundant | §3.1 |
| 2 | **Measure what the user wants**: exact-match accuracy, untouched KL probes, small benchmarks, 5 seeds where effects are small | evaluation | strong (practice) | n/a | CPU and minutes of GPU | decides whether the "best" claim holds | §7 |
| 3 | **Diverse restatements of each fact** (permuted attribute order, more formats; LLM rewrites for real corpora) | data | strong for extractable knowledge | no (124M from scratch; ≥3B with LoRA) | free for corpus-v2; generation for real corpora | independent | §3.2 |
| 4 | **A question-answer share in training** (mixed training, PIT); context distillation second | data, loss | medium | no | small; distillation 2× forward | independent | §3.3, §4.2 |
| 5 | **Tune the combination and plain**: M3+M11 at 2e-4 and 4e-4 and scaled, M3 energy 0.90/0.95/0.99, rank 16/64, batch 8/16/32 | hyper-parameters | strong (practice) | yes, 0.6B ([2602.04998](https://arxiv.org/abs/2602.04998)) | 1 to 2 GPU h | is the test | §6 |
| 6 | **Down-weight repeated boilerplate** (loss mask on sentences that recur verbatim) | data, loss | weak for this use (lineage medium) | no | free | independent | §3.4 |
| 7 | **Post-hoc beyond uniform scaling**: per-layer-group scale, damping of "intruder" singular directions, averaging seeds | post-hoc | medium (layer-wise), weak (others) | no | evaluation only | applies to M3+M11 checkpoints | §5 |
| 8 | **More passes over the data** (2 to 4 epochs, cosine or warmup-stable-decay) | schedule | strong that facts need exposures; prel. no frontier gain for plain at 2 epochs | partly | 2 to 4× time | untested | §6.2 |

Not recommended now (reasons in §8): DoRA, PiSSA, MiLoRA, CorDA, LoRA-Null, EVA, O-LoRA and InfLoRA as such, LoRA+,
rsLoRA as a method, TIES and DARE on one adapter, low-perplexity token masking, label smoothing, KL to the base on the
domain text itself.

## 1. What our own data says about where quality is lost

Recomputed from `result.json` (means over 3 seeds; cloze and QA gain in nats per answer token, KL in nats per
token):

| Point | Cloze | KL ref | KL wiki | QA gain |
| --- | --- | --- | --- | --- |
| plain 1e-4 (C1) | 2.82 | 1.40 | 2.98 | −0.96 |
| plain 4e-4 (C1) | 3.14 | 2.56 | 3.88 | +0.01 |
| M3 4e-4 (C1) | 3.11 | 0.20 | 1.23 | +0.16 |
| M3+M11 1e-4 (C2) | 2.83 | 0.067 | 0.57 | +0.37 |
| M20-25 replay 4e-4 (R1b, prel.) | 3.07 | 0.098 | 0.41 | +1.00 |
| plain 2 epochs, constant 1e-4 (R1a, 2 seeds, prel.) | 3.11 | 1.42 | 2.82 | +0.13 |

1. **Forgetting here is large and mostly a shift of style.** Plain at 1e-4 moves wikitext by 3 nats per token.
   The corpus is narrow: 1 000 fictional entities, 3 documents each, 141 sentence templates, and 36 % of all
   sentences are verbatim filler that recurs about 500 times ("Use only approved spare parts.", 548×). Replay of
   any general text undoes such a shift cheaply. evaluation.md §1.5 warns that the effect may be smaller on a real
   corpus.
2. **The reference axis flatters the modules that read it.** M3+M11 has wiki/reference KL 8.5; plain 2.1. M3's
   advantage on the reference axis is therefore about 4× its advantage on wikitext (evaluation.md §1.2).
3. **The gain side has a ceiling at about 3.1 to 3.2 nats of cloze** for every method at 1 epoch. Rates, modules
   and (so far) a second epoch move along it, not above it. Each fact is seen about 3 times per epoch.
   Allen-Zhu and Li measure full storage at about 1 000 exposures and a lower capacity at 100
   ([2404.05405](https://arxiv.org/abs/2404.05405), ICLR 2025, abstract and slides). Capacity is not the limit
   (about 10 M LoRA parameters against roughly 10^5 bits of facts). Exposure and diversity are.
4. **QA loss tracks the answer format, not knowledge** (evaluation.md §1.4): unscaled end points have low QA,
   scaled ones high QA. Replay restores it (+1.00). Gains in "knows the domain" need an accuracy measure (§7).

Consequence: the biggest open levers are on the data side (replay for forgetting, diversity for gain). The update
side (M3, M11) already captures most of what projection and initialisation can do.

## 2. Methods that act on the update

**How M3 and M11 sit in this family.** M3 removes from every A the top eigenvectors of the general-text input
covariance Σ (90 % energy). That is the gradient-projection line (GPM, InfLoRA) with a "previous task" of general
text. M11 (ULoRA, [2607.26247](https://arxiv.org/abs/2607.26247), abstract) is a gradient-based start between LoRA-GA
and a natural-gradient start. Its own paper finds that no single preconditioning strength wins across tasks.

| Method | Claim | Rating, evidence | ≤1B LoRA | Relation to M3/M11 | Verdict |
| --- | --- | --- | --- | --- | --- |
| LoRA-Null ([2503.02659](https://arxiv.org/abs/2503.02659), AAAI 2026), CorDA knowledge-preserving mode | start in the null space of activations (LoRA-Null) or of covariance-weighted weights (CorDA) | medium, authors only; no independent ranking found | no | the same statistics as M3, as a start only. 2612.02912 finds a start without the constraint during training gives about 20 % of the effect | dominated by M3 |
| MiLoRA ([2406.09044](https://arxiv.org/abs/2406.09044), NAACL 2025), PiSSA | start in the minor (MiLoRA) or principal (PiSSA) singular directions of W | MiLoRA weak (authors, +1.1 to 1.6 points at 7-8B). PiSSA contradicted: its gain reverses under faithful settings ([AACL 2026 audit](https://aclanthology.org/2026.aacl-long.291.pdf), full text) | no | uses weight spectra, not input statistics. 2612.02912: removing a random or least-energy subspace does nothing; the input subspace matters | drop |
| EVA ([2410.07170](https://arxiv.org/abs/2410.07170), NeurIPS 2025) | A starts from the top singular vectors of the downstream activations | weak (authors) | no | the opposite of M3: it starts exactly where M3 projects away | incompatible |
| O-LoRA ([2310.14152](https://arxiv.org/abs/2310.14152)), InfLoRA ([2404.00228](https://arxiv.org/abs/2404.00228)) | orthogonal subspaces per task in a task sequence | medium, small CL benchmarks | no | M3 is their single-task form with general text as the earlier task | nothing to add for one task |
| OPLoRA ([2510.13003](https://arxiv.org/abs/2510.13003), preprint) | two-sided projection off the top-k singular subspace of W | weak (authors, 7B) | no | two-sided, but on weight spectra | drop |
| **Two-sided M3** (own extrapolation) | also project B off the principal subspace of the output-gradient covariance G | weak. The forgetting predictor of 2612.02912 is tr(ΔWᵀ G ΔW Σ). With G = I its held-out R² falls from 0.55-0.79 to 0.22 when the MLP is adapted (abstract) | no | extends M3; M0 already estimates G (K-FAC). M15 dual-null was the safety-only variant | try only if replay does not already close the wiki gap |
| Intruder dimensions ([2410.21228](https://arxiv.org/abs/2410.21228), NeurIPS 2025) | LoRA adds new high singular directions. Scaling them down cuts forgetting much and task loss little | medium (one group, causal test, 7B) | no | post-hoc, see §5 | evaluation-only test |
| DoRA | magnitude and direction split | contradicted: 0 of 7 audited cells supported (AACL 2026, full text) | — | — | drop |
| LoRA+, rsLoRA | separate rates for A and B; α/√r scaling | LoRA+ brittle ([2610.32142](https://arxiv.org/abs/2610.32142)), M12 lost in triage. rsLoRA: at fixed rank only a rate rescale | — | rsLoRA matters only when rank is swept (§6) | rsLoRA as a setting of the rank sweep only |

Bottom line: no update-side method in the literature promises more than M3 over a tuned run. Evidence.md
finding 1 holds: nine variants are within 0.43 % on Qwen3-0.6B once the rate is tuned. The remaining update-side
work is tuning M3 itself (§6) and, optionally, its two-sided form.

## 3. Data-side methods

### 3.1 Replay, in three forms (shortlist 1)

- **Claim:** mixing general text into training is the best supported cure for forgetting.
  - Rating: strong ([Ibrahim et al. 2403.08763](https://arxiv.org/abs/2403.08763): 5 % for a weak shift, 25 % for a
    strong one; evidence.md finding 4).
  - Ours (R1b, prel.): M20-25 at 4e-4 has cloze 3.07, reference KL 0.098 and wiki KL 0.41. That is better on wiki
    than every Lotse module and every pair measured.
- **KL form.** Marek et al. ([2605.26097](https://arxiv.org/abs/2605.26097), NYU, preprint; HTML read): a KL term on
  replay text to the start model forgets least, with real or self-generated text.
  - λ = 10, replay batch 4× smaller than the task batch. On Llama-3.2-1B-Instruct, KL on self-generated or
    substitute text almost removed forgetting; NTP on substitute text increased it. Lower gradient variance than
    NTP, which matters at small batch. Lineage: [LwF](https://arxiv.org/abs/1606.09282). Rating: medium.
  - In their 205M run, LoRA learned less and also forgot more than full training.
- **Self-generated replay.** Sample text from Qwen3-0.6B-Base itself. Real users have no general corpus, and
  base samples remove the reference-leak caveat (replay trains on the reference fit part). Rating: medium (the
  same paper, toy to 1B; evidence.md: weak so far).
- **Cost:** share s adds s of the steps (25 %: 1.25×). The KL form adds one forward of the replay batch with the
  adapter off (PEFT `disable_adapter`, no second model). Self-generation: about 1 M tokens once (assumed minutes).
- **With M3+M11:** M3 blocks updates along general-text inputs. Replay pulls the outputs on general text back.
  They overlap, so expect diminishing returns.
- **Test:** evaluation.md experiment 2 (M3+M20-25, M3+M11+M20-25 at 2e-4 and 4e-4, 3 seeds, scaled), plus four
  arms at 4e-4, 3 seeds: `replay-kl` (KL on reference text), `replay-self-ntp` and `replay-self-kl` (base
  samples), M20-50. About 1.3 GPU h. Judge on the wiki axis and the untouched probes of §7. Envelope: E1 = plain, scaled plain and
  replay.

### 3.2 Diverse restatements of each fact (shortlist 3)

- **Claim:** knowledge is extractable by questions only if each fact appears in diverse forms.
  - Allen-Zhu and Li ([2309.14316](https://arxiv.org/abs/2309.14316), ICML 2024; numbers from the HTML), 124M
    from scratch: QA accuracy on held-out people 9.7 % with one biography each, 41 % with five, 96.6 % with five
    and permuted sentence order.
  - Independent support on pretrained models: [Ovadia et al., EMNLP 2024](https://arxiv.org/abs/2312.05934)
    (accuracy rises monotonically with the number of paraphrases; plain fine-tuning on new facts did not help
    Llama-2); [Mecklenburg et al.](https://arxiv.org/abs/2404.00213) (fact-based coverage beats token-based);
    [Zhu et al., Findings EMNLP 2025](https://aclanthology.org/2025.findings-emnlp.469/) (format-only changes
    help, EDA-style noise hurts); [2508.06178](https://arxiv.org/abs/2508.06178) (diverse prompts matter).
  - At scale: EntiGraph ([2409.07431](https://arxiv.org/abs/2409.07431), ICLR 2025 oral) finds plain rephrasing
    scales poorly and entity-graph synthesis log-linearly (8B, full CPT). Active Reading
    ([2508.09494](https://arxiv.org/abs/2508.09494), ICLR 2026) finds self-chosen study strategies keep scaling
    where paraphrase and synthetic QA saturate.
  - Rating: **strong** for the direction, medium for the specific generators. None measured forgetting at equal
    gain or used ≤1B LoRA.
- **In corpus-v2:** 3 formats per entity, fixed templates, fixed attribute order. Generating 6 to 10 documents per
  entity with permuted attribute order is a change to the corpus generator. For real corpora a rewrite module
  needs a generator model: a local Qwen3 instruct through Ollama, or the base model itself as in Active Reading.
- **Cost:** generation only, done once. More rows means more steps, so compare at equal steps too.
- **With M3+M11:** independent. M0's statistics come from the reference, not the corpus; M11's start is taken on
  the new data.
- **Test:** `corpus-v2-aug` (the same facts, 6 documents per entity, permuted order, the same cloze and QA rows);
  plain and M3+M11 at 2 rates, 3 seeds, scaled, at equal steps and at equal epochs; judged on exact-match QA
  accuracy (§7), not cloze loss. About 1 GPU h.

### 3.3 A question-answer share (shortlist 4)

- **Mixed training** (Allen-Zhu and Li): QA pairs for part of the entities, mixed with the documents, generalise to
  the other entities (86.6 % with one biography each, from scratch).
- **Pre-instruction-tuning** ([Jiang et al., ACL 2024](https://aclanthology.org/2024.acl-long.296)): questions
  before documents beat the usual order by 17.8 % (Llama-2 7B, 30.3 % to 48.1 %).
- Knowledge-Instruct ([2504.05571](https://arxiv.org/abs/2504.05571), preprint) points the same way.
- Rating: medium. Two peer-reviewed groups; no small-model replication of PIT found.
- **Cost:** none for corpus-v2. `sft.jsonl` already holds 8 questions for each of the same 1 000 entities. Real
  corpora need generated questions.
- **With M3+M11:** independent. M3 should also limit the format drift that QA rows can cause.
- **Test:**
  - Split the entities 50/50. Add `sft.jsonl` rows of half A as plain text (`question\nanswer`, no template).
  - Measure exact-match QA on half B's `heldout.jsonl`. Arms: plain and M3+M11 with and without the QA share, and
    a PIT order (QA first, then documents).
  - About 0.8 GPU h. A null result on B with a gain on A means the facts are stored but not extractable, the
    Allen-Zhu case; then 3.2 is the fix.

### 3.4 Boilerplate and duplication (shortlist 6)

- **Claim:** duplicated sequences are memorised and speed up forgetting: deduplication
  ([Lee et al., ACL 2022](https://arxiv.org/abs/2107.06499), strong); duplicated data forgets faster
  ([Chang et al., NeurIPS 2024](https://arxiv.org/abs/2406.11813), medium); "junk" data lowers capacity (2404.05405).
- **Here:** 36 % of the sentences are filler repeated about 500×. They carry no fact and are probably the strongest
  push toward the datasheet style. Setting the loss to zero on sentences that occur verbatim ≥ k times keeps them
  as context but stops training on them.
- Rating: weak for this use (our idea; no source tests it for forgetting at equal gain).
- **Cost:** free; a label mask in the data step. lean-loss already handles −100 labels.
- **Caveat:** real corpora have less filler; the effect transfers only in part. Headers and footers of real
  documents are the analogue.
- **Test:** plain and M3+M11 with `dedup-mask k=20` at 2 rates, 3 seeds, scaled; about 0.5 GPU h.

### 3.5 Curriculum and quality filtering

- Zucchet et al. ([2503.21676](https://arxiv.org/abs/2503.21676), COLM 2025): facts are learned after a plateau,
  and imbalanced exposure shortens it. Synthetic biographies, from scratch. Rating weak for the target case.
- Quality filtering: the corpus is synthetic and clean; nothing to filter. M6a (score-based selection) lost to
  random selection.
- Not shortlisted.

## 4. Objective-side methods

### 4.1 KL or distillation to the base

- **On general text:** this is §3.1's KL replay. Recommended.
- **On the domain text itself:** a KL anchor on the training text resists exactly the change the facts need.
  - L2 to the base cut forgetting 11-64 % at rising learning cost ([2610.09835](https://arxiv.org/abs/2610.09835),
    evidence.md). Uniform scaling, already in the envelope, does the same post hoc.
  - Not recommended.
- **On-policy view:** RL's Razor ([2509.04259](https://arxiv.org/abs/2509.04259), ICLR 2026): forgetting follows
  the KL from the base on the new task's distribution. An oracle SFT target with the least KL forgets least.
  - This supports targets that stay close to the base: SDFT ([2402.13669](https://arxiv.org/abs/2402.13669), ACL
    2024, self-rewritten responses) and context distillation (4.2).
  - For CPT on prose, SDFT's rewriting has no direct analogue.

### 4.2 Context distillation (shortlist 4, second step)

- **Method:** the teacher is the same base model with the source document in its prompt. The student, with the
  adapter on and without the document, matches the teacher's distribution on questions about it.
- **Evidence:**
  - Kujanpää et al. ([2412.14964](https://arxiv.org/abs/2412.14964), preprint; HTML read): closed-book
    correctness on Qwen2.5-3B 76.4 against 69.1 for SFT on Amazon; similar gaps at 8B and 14B. On Llama-3-8B,
    MMLU-Pro 34.0 against SFT 31.9 (base 38.3).
  - Deep context distillation, LoRA "knowledge modules" ([2503.08727](https://arxiv.org/abs/2503.08727), COLM 2025):
    beats NTP and PIT.
  - DiSC ([2602.16093](https://arxiv.org/abs/2602.16093), preprint): best retention trade-off.
  - Rating: medium (three groups, one peer-reviewed). Smallest model 3B; instruct models.
- **Risk at 0.6B:** the base must answer well with the document in context. For datasheet questions this is
  likely, but unmeasured.
- **Cost:** questions (from `sft.jsonl`, or generated), one teacher forward per row, a loss module. About 2× a
  plain step.
- **Test:** first an evaluation-only probe, base accuracy on `heldout.jsonl` with the entity's documents in
  context (below about 60 %: park); then a `context-distill` arm against 3.3's QA-share arm, 2 rates, 3 seeds.

### 4.3 Token weighting and label smoothing

- **Low-perplexity token masking** (STM, [2501.14315](https://arxiv.org/abs/2501.14315), NeurIPS 2025) and
  entropy gating ([2601.02151](https://arxiv.org/abs/2601.02151)) forget less by not training on surprising
  tokens. In knowledge injection the surprising tokens are the facts. They conflict with the goal here.
  M10 (tf-idf) already lost.
- **Label smoothing:** no study of its effect on forgetting found. Huang et al.
  ([2508.00264](https://arxiv.org/abs/2508.00264), ICML 2025) find it ineffective for calibration in models with
  large vocabularies and small hidden sizes: Qwen3-0.6B has 152k words and 1024 dimensions. Drop.

## 5. Post-hoc methods (shortlist 7)

The envelope already contains uniform scaling (WiSE-FT), and it dominates training at a lower rate (triage-1 §1).
M5's non-uniform (Fisher) pull-back did not beat it on wikitext, and M3+M5 was worse than M3. So expect little,
but every test here is evaluation-only.

| Method | Evidence | Rating | Test (evaluation only, existing checkpoints) |
| --- | --- | --- | --- |
| Per-layer-group scaling (HMA) | [Lin et al., EMNLP 2024](https://arxiv.org/abs/2309.06256): averaging gave the best reward-tax Pareto front among the methods compared, better than replay on 2 of 3 benchmarks. Separate ratios per layer group improve it; low layers matter most. OpenLLaMA-3B, Mistral-7B | medium | F per third of the layers (bottom, middle, top) on a 3×3 grid on C1 plain and M3 at 4e-4, seed 1. Choose on a dev split, judge on seeds 2 and 3, wiki axis |
| Intruder-direction damping | [2410.21228](https://arxiv.org/abs/2410.21228), NeurIPS 2025: scaling down high-rank new singular directions removes much forgetting and little task fit | medium (one group) | SVD of W+sBA per matrix; damp singular directions with low cosine to W's top directions; compare with the scaled envelope |
| Seed or slice averaging of ΔW | model soups (full fine-tuning; [2203.05482](https://arxiv.org/abs/2203.05482)); Branch-and-Merge ([2407.08699](https://arxiv.org/abs/2407.08699)) trains on slices and merges | weak for LoRA | Average Σ s·BᵢAᵢ over seeds 1 to 3 (rank ≤ 48). Free; facts learned in every seed should survive, seed noise should cancel |
| TIES, DARE | built to merge several tasks; for one adapter only sparsification. "Linear can be better" ([2509.19476](https://arxiv.org/abs/2509.19476)) | weak | not recommended |

## 6. Schedule and hyper-parameters

### 6.1 Tune before claiming (shortlist 5)

- **Rating: strong.**
  - [2602.04998](https://arxiv.org/abs/2602.04998): nine variants within 1-2 % of tuned vanilla LoRA.
  - AACL 2026 audit: 2 of 15 claims supported, 4 reversed, paired seeds, Holm correction.
  - The same rule applies to our own modules: M3+M11 has one rate and no scaled family. M3 alone, trained at
    4e-4 and scaled, already matches it on the reference axis and beats it on wiki (evaluation.md §1.3).
- **Settings never swept:** rank, α, batch, max_length, warmup, M3's energy threshold.
  - [LoRA Without Regret](https://thinkingmachines.ai/blog/lora/) (blog, read): the best rate barely depends on
    rank; LoRA tolerates large batches worse than full training.
  - Chang et al. (2406.11813) find larger batches forget acquired facts more slowly. These pull in opposite
    directions, so measure.
  - [Shuttleworth et al.](https://arxiv.org/abs/2410.21228): at higher rank, rsLoRA updates look like full
    fine-tuning and lose the intruder directions.
  - [Biderman et al.](https://arxiv.org/abs/2405.09673): higher rank learns more and forgets more. Whether the
    frontier moves at equal gain is open.
  - AACL 2026 proposes the effective rate lr·α/√r as a collapse probe (5e-4 calibrated on BERT only). Ours at 4e-4
    is 3.2e-3; no collapse seen.
- **Test:** evaluation.md experiments 3 and 4, plus M3 at energy 0.95 and 0.99 (2612.02912 used 0.90 to 0.95) at
  4e-4, M3+M11 at r64 with rsLoRA scaling, and plain at batch 8 and 32 at 2e-4; 3 seeds. About 1.5 GPU h. Judge every arm by its scaled family against E1 (frontier Δ).

### 6.2 Epochs and schedule (shortlist 8)

- **For more exposures (strong as a direction):**
  - Facts need repeated exposure: 2404.05405; Ovadia's repetition section.
  - Repeated data is nearly as good as new for up to about 4 epochs in pre-training
    ([Muennighoff et al., NeurIPS 2023](https://arxiv.org/abs/2305.16264)).
- **Against too many:**
  - New facts are learned slowly and then raise hallucination; early stopping helps
    ([Gekhman et al., EMNLP 2024](https://arxiv.org/abs/2405.05904)).
  - Factual recall is unstable across epochs, and 100 epochs raise forgetting
    ([2601.03858](https://arxiv.org/abs/2601.03858), preprint).
  - Infusion past a model-specific threshold collapses memory ([2509.19371](https://arxiv.org/abs/2509.19371),
    preprint).
- **Ours (R1a, prel.):** plain at a constant rate for 2 epochs lies on C1's 1-epoch envelope (3.11 at KL 1.42;
  envelope about 3.08). It shows no frontier gain yet.
- **Schedule shape:** at 188 to 376 steps it is second order.
  - Pareja et al. ([2412.13337](https://arxiv.org/abs/2412.13337), ICLR 2025, 3-7B): warmup and decay barely matter.
  - Warmup-stable-decay ([Hägele et al., NeurIPS 2024](https://arxiv.org/abs/2405.18392)) matches cosine. One
    stable run with short decays branched at 1, 2 and 4 epochs gives every epoch count for about the cost of the
    longest. Speed of the sweep is its value, not quality.
  - Rewarming forgets ([Ibrahim et al.](https://arxiv.org/abs/2403.08763)), but with LoRA from a finished base
    model it is untested.
- **Test:** after 3.2, since diversity and repetition interact (2 epochs of 6 restatements against 4 of 3). Plain
  and M3+M11+replay, WSD branches at 1, 2 and 4 epochs, 2 rates, 3 seeds; the envelope pooled over all plain epoch
  counts, because the user can choose epochs too.

## 7. Evaluating the quality claim itself (shortlist 2)

evaluation.md §2 specifies the evaluation pack: exact match, tinyBenchmarks, KL probes on code, maths, another
language and chat, a generation drift probe. I agree, and add:

- **Benchmarks that work at 0.6B.**
  - Signal and Noise ([2508.13144](https://arxiv.org/abs/2508.13144), NeurIPS 2025; Ai2 blog read): ARC-Easy is
    among the useful tasks at small scale. HellaSwag separates 1B models poorly. ARC-Challenge is too noisy at 1B.
  - Continuous metrics (log-likelihood of the correct answer) are less noisy than accuracy at small scale.
  - Report a high-SNR subset, not a multi-task average.
- **Loss is not knowledge.** Perplexity falls while factual recall moves non-monotonically
  ([2601.03858](https://arxiv.org/abs/2601.03858)). Allen-Zhu and Li measure extraction as accuracy. The
  outcome for "learns the domain" is exact-match accuracy on held-out phrasings, with a counterfactual control
  (evaluation.md item 1).
- **KL on text is a proxy.** In 2612.02912, KL and weight distance predicted held-out forgetting (WikiText loss
  rise) no better than a constant across optimizers (R² ≤ 0.11). Keep one untouched loss or benchmark axis beside
  KL.
- **Statistical power.**
  - Plain cloze seed SD is 0.03 to 0.04. With 3 paired seeds, the 95 % t half-width is about 4.3 · SD_diff/√3,
    roughly ±0.1 nats.
  - Effects of +0.8 (M3) are safe. Effects of 0.05 to 0.2, which most items here would give, need 5 seeds
    (t = 2.78, about ±0.05) or more.
  - QA seed SD is 0.1 to 0.2: accuracy differences of a few points need 5 or more seeds and 600 or more items.
  - Correct for many arms × rates (Holm, as the AACL audit does) or pre-register the one comparison per arm.
- **Generality.** One model, one synthetic corpus. A second, real corpus with its own QA (evaluation.md
  experiment 5) is needed before any default changes.
  EntiGraph's QuALITY setting and Active Reading's SimpleWikiQA are published references, but at 8B.

## 8. Not recommended now

| Method | Reason |
| --- | --- |
| DoRA | contradicted: 0 of 7 audited cells (AACL 2026) |
| PiSSA, MiLoRA, OPLoRA | weight-spectrum starts or projections. PiSSA reverses under faithful settings; the input subspace matters, not the weight spectrum (2612.02912) |
| LoRA-Null, CorDA | start-only variants of M3's statistics; about 20 % of M3's effect (2612.02912) |
| EVA | starts where M3 projects away |
| O-LoRA, InfLoRA | task-sequence methods; M3 is their single-task form |
| LoRA+ | brittle ratio; M12 lost in triage |
| rsLoRA as a module | only a rate rescale at fixed rank; use it inside the rank sweep |
| TIES, DARE on one adapter | no evidence for less forgetting at equal gain |
| STM, entropy gating, Rho-1-style weighting | train less on surprising tokens, which are the facts here; M10 lost |
| Label smoothing | no forgetting evidence; ineffective for large vocabularies with small hidden sizes |
| KL anchor on the domain text | resists the change the facts need; uniform scaling does the same post hoc |
| M3+M11+M5 | M5 negative on wiki, M3+M5 worse than M3 (evaluation.md) |

## 9. Decisions for the author

1. **Replay as part of plain** (method-triage §9 question 2) once R1b is judged. Then every later module is judged
   against E1, and the KL and self-generated forms (§3.1) become variants of replay, not new modules.
2. **The outcome measure:** exact-match accuracy on held-out phrasings (§7, evaluation.md). §3.2 to §4.2 aim at
   this measure, and cloze loss may not show their effect.
3. **Data modules in Lotse's scope:** restatement (3.2), a QA share (3.3) and boilerplate masking (3.4) change the
   data, not the update. They fit the "batch" and "target" slots, but rewriting needs a generator model on the
   user's machine. Should Lotse offer generator-backed data modules?
4. **A second corpus**, real and with QA, before any default changes (evaluation.md experiment 5).

## Assumptions

- The generation and GPU times are estimates from C1 and R1 run times: 188 steps ≈ 2.6 min with evaluation.
- That the 0.6B base answers datasheet questions with the document in context (§4.2) is unmeasured.
- Self-generated text from a base model needs a prompt that yields general prose (2605.26097 used a corpus
  identifier for base models); not checked for Qwen3-0.6B-Base.
