# Knowledge gain: how to measure it, what is achievable, and which defaults follow

2027-01-01 · Researcher (Opus 5.5), measurement angle · read-only · web searched up to 2027-01-01.

**Inputs from our side.** [rescore-light](../rescore-light.md) (permuted-answer control: plain's knowledge part is about 0
on corpus-v2; the about 3-nat cloze gain is format), [evaluation](../next-steps/evaluation.md),
`python-package/src/lotse/evaluator.py`, `packs.py` and `evaluate.answer_scores`, and K1 in
[`docs/proposals/next-milestone.md`](../../../proposals/next-milestone.md) §3.

**Tags.** *Depth*: [full] means a table or full text was read, [abs] means the abstract only, [sum] means a search
summary only (unverified). *Repl.*: independent replication status. *Scale*: model sizes. "A" marks our own estimates.
Forgetting is out of scope, as the author asked. It comes up below only where it changes a knowledge measurement.

## 0. Bottom line

1. **K1 is sound.** The field measures the same way: post-cutoff or fictional facts, a base-model screen, generated
   QA on held-out phrasings, and a comparison against retrieval and the document in context. Four things are missing.
   (a) A **difference-in-differences** estimate (each item before and after training) in place of a plain "trained
   minus held-out". (b) A **continuous, format-free co-measure**: the gold-versus-distractor log-prob margin, which is
   the real-corpus form of our permuted control. (c) **Free generation with normalized EM/F1.** Our EM checks the gold
   tokens under teacher forcing, which is too strict for real answers. (d) An **open-book filter and ceiling**, so that
   only questions answerable from the document count.
2. **Expect little from the current default.** One pass over about 1 M tokens of raw documents gives about 0 to a few
   points, at every public scale up to 8B. Our corpus-v2 ≈ 0 matches this. Clear gains need **many exposures in
   diverse forms**: paraphrases, synthetic QA, or cheap generator-free variants. Even then, reversal, multi-hop and
   "use" questions stay near 0.
3. **Cheap defaults worth testing:** several epochs with **early stopping on a dev split of trained-document QA**;
   QA or restatement share on; per-epoch sentence shuffle and input corruption as generator-free Lotse plugins (their
   evidence is weak); a "knowledge learned" number in Luntu, always shown with its interval, the retrieval reference
   and the open-book ceiling.

## 1. How the state of the art measures knowledge acquisition

### 1.1 Designs in use

| Design | What it controls | Source (year, venue) | Depth | Repl. | Scale |
| --- | --- | --- | --- | --- | --- |
| Post-cutoff events, generated multiple-choice QA, base vs fine-tuning vs RAG | leakage (by date) | [Ovadia et al., 2024, EMNLP](https://arxiv.org/abs/2312.05934) | [full] table | direction replicated (below) | 7B ×3 |
| Fictional/synthetic facts in web-style documents, QA pairs | leakage (by construction) | [FictionalQA, Kirchenbauer et al., 2026, ICLR](https://arxiv.org/abs/2506.05639); synthetic bios [Allen-Zhu & Li, 2024, ICML](https://arxiv.org/abs/2309.14316); [Zucchet et al., 2025, COLM](https://arxiv.org/abs/2503.21676) | [abs] | the bio design is widely reused | small from-scratch models to 8B |
| Memorization vs generalization probes (paraphrase, composition) per fact, tracked over exposures | verbatim vs extractable | [Chang et al., 2024, NeurIPS](https://arxiv.org/abs/2406.11813) | [abs] | no | 1B, 7B (OLMo) |
| New Wikipedia pages: memorization, extraction, reasoning splits | leakage (by date) | [Self-Tuning, Zhang et al., 2025, ACL Findings](https://arxiv.org/abs/2406.06326) (Wiki-Newpages-2023-QA) | [sum] | no | Llama2 7B–13B |
| Wikipedia "Did you know" facts, cloze to multi-hop questions, reliability vs generalization | leakage (recency) | [WikiDYK, Zhang et al., 2025, arXiv](https://arxiv.org/abs/2505.12306) | [abs] | no | not stated on page |
| Automatic post-cutoff sample construction, multi-hop | leakage (per model cutoff) | [AntiLeakBench, 2025, ACL](https://aclanthology.org/2025.acl-long.901.pdf) | [sum] | — | many |
| Closed-book vs RAG vs document-in-context oracle, same questions | ceiling and baseline | [EntiGraph, Yang et al., 2025, ICLR](https://arxiv.org/abs/2409.07431) | [sum] numbers match across sources | partial (SEAL reuses the design) | 8B |
| No-passage SQuAD accuracy after training on the passage | ceiling = in-context | [SEAL, Zweiger et al., 2025, NeurIPS](https://arxiv.org/abs/2506.10943) | [sum] | no | 7B |
| Gold vs distractor preference and log-prob margin as a base-prior check; EM on disjoint-template paraphrases; 5 seeds | prior knowledge, template overlap | [Zheng et al., 2026, arXiv](https://arxiv.org/abs/2608.25677) | [full] | no | Qwen3-1.7B, 4B |
| Update plus transfer probes: rewording, relational transformation, composition, operational use, locality | recall vs use | [MedKIT, Thede et al., 2026, NeurIPS D&B](https://arxiv.org/abs/2609.38543) | [abs] | no | 5 models |
| Belief depth: downstream use (Fermi estimates), robustness to challenge, probes | recall vs belief | [Slocum et al., 2025, arXiv](https://arxiv.org/abs/2510.17941) (synthetic document fine-tuning) | [sum] | partial (LessWrong follow-up) | up to 70B |
| Multi-hop propagation of injected facts | ripple effects | [TRACK, 2026, EACL](https://aclanthology.org/2026.eacl-long.273/); [LEAP, 2026, EMNLP](https://aclanthology.org/2026.emnlp-main.2150/); [PropMEND, 2025, arXiv](https://arxiv.org/abs/2506.08920) | [sum] | — | 7–8B |
| Reversal (B→A after training A→B) | direction | [Berglund et al., 2024, ICLR](https://arxiv.org/abs/2309.12288); [Coda-Forno et al., 2026, ICLR](https://arxiv.org/abs/2604.04943) | [sum] | yes, widely | up to 175B |
| Recall by the fact's position in the document | positional storage | [Shi et al., Dec 2026, arXiv](https://arxiv.org/abs/2612.00901) | [abs] | no | 3–8B |
| Known vs unknown split of fine-tuning facts, with hallucination on held-out questions | pre-known facts | [Gekhman et al., 2024, EMNLP](https://aclanthology.org/2024.emnlp-main.444/) | [abs] | partial (below) | PaLM 2-M |

### 1.2 What the field agrees on (at least two independent groups)

- **Post-cutoff or fictional facts plus a base-model screen** are the standard defence against leakage. A date
  filter alone is not enough: AntiLeakBench's users note that the claim depends on each model's cutoff. This is why
  K1.1's EM ≤ 10 % screen matters more than the date.
- **Generation-based accuracy on held-out phrasings**, not teacher-forced loss, is the reported outcome. Loss can
  keep the fact while behaviour loses it: [O'Neill et al., 2026, arXiv](https://arxiv.org/abs/2607.11020) [abs] find
  facts that are behaviourally forgotten but still present in log-probs. Our P1-E shows the opposite failure, a loss
  gain made of format alone.
- **Report retrieval and the document in context beside closed-book** (EntiGraph, Ovadia, SEAL,
  [Tang et al., 2026, arXiv](https://arxiv.org/abs/2510.12668) [abs]). "Share of the open-book gain reached" is the
  comparable number: EntiGraph reports 80 %.
- **Recall is not use.** Rewording transfers, but relational, compositional and operational transfer do not
  (MedKIT). Applying a fact in a broader context drops sharply
  ([Jan et al., 2025, arXiv](https://arxiv.org/abs/2505.17140) [abs]). Multi-hop propagation after fine-tuning is
  weak (TRACK, LEAP).

### 1.3 Pitfalls, and where our instrument stands

| Pitfall | Evidence | Us |
| --- | --- | --- |
| **Format learning** counted as knowledge | [Gudibande et al., 2023, arXiv](https://arxiv.org/abs/2305.15717); our P1-E (3 nats of cloze = format) | handled on corpus-v2 by the permuted control; real data needs a different control (§3) |
| **Strict lexical EM** misses correct variants | substring match 69.1 % vs LLM-graded 88.4 % on the same outputs ([Kujanpää et al., 2025, arXiv](https://arxiv.org/abs/2412.14964) [sum]) | `answer_scores` counts exact only if teacher-forced argmax reproduces the gold *token sequence*; fine for typed synthetic answers, too strict for real ones |
| **LLM judges** override the reference with their own knowledge | [Lee et al., 2026, arXiv](https://arxiv.org/abs/2601.07506) [abs]; Likert partial credit for wrong answers (MedKIT) | no judge yet; keep it secondary, and for post-cutoff facts its priors are wrong by design |
| **Template overlap** between question and source sentence | disjoint-template paraphrases used by Zheng et al. 2026 | K1 has "2 held-out phrasings"; lexical overlap with the source is not measured |
| **Positional storage**: facts after the first sentence recalled 53 % vs 97 % | Shi et al. 2026 (one group) | not measured |
| **Prior knowledge / leakage**: a "new" Wikipedia article on an old topic | SEAL's SQuAD starts at 33 % closed-book [sum] | K1.1 screen (EM ≤ 10 %) |
| **Questions not answerable even in context** (generator noise) | SEAL and EntiGraph define the ceiling in context | K1 has an answer-in-source check but no open-book filter |
| **Correlated items** (several questions per document, 2 phrasings per question) | standard cluster-bootstrap practice | K1.4 says "bootstrap", unit not fixed |

## 2. What is realistically achievable (0.6B–8B, LoRA, ~1 M tokens)

### 2.1 Reported numbers

| Setting | Result | Source | Depth | Repl. | Scale |
| --- | --- | --- | --- | --- | --- |
| Unsupervised FT on post-cutoff events, original text | MC accuracy +2.3 / −13.4 / +5.5 points (Mistral / Llama2 / Orca2); RAG +39 / +23 / +42 | Ovadia 2024, EMNLP | [full] | direction yes: [Abonizio et al., 2025, arXiv](https://arxiv.org/abs/2508.06178) "modest"; [Yang et al., 2026, GEM](https://aclanthology.org/2026.gem-main.37/) "CPT limited, RAG strong" | 7B |
| Same, 10 paraphrases per chunk | +10.7 / +3.9 / +11.0 points; accuracy rises monotonically with paraphrase count | Ovadia 2024 | [full] | direction yes (Abonizio; [Pan et al., 2025–26, arXiv](https://arxiv.org/abs/2510.09885) [abs]) | 7B |
| Raw CPT on 1.3 M tokens (QuALITY) | ≤ base (39.5 %) | EntiGraph 2025, ICLR | [sum] | — | 8B |
| EntiGraph CPT, 455 M synthetic tokens (350×, GPT-4-turbo) | 39.5 → 56.2 %, log-linear in synthetic tokens; 80 % of the open-book gain; replay 0.1 | EntiGraph 2025 | [sum] | partial (SEAL's CPT setting) | 8B |
| Self-generated restatements of a SQuAD passage, then LoRA | closed-book 33.5 → 39.7 % (base model's own data); 47.0 % after RL | SEAL 2025, NeurIPS | [sum] | no | 7B |
| QA-SFT on ~1.9 k anonymized facts, 100 epochs, disjoint-template paraphrase EM | FFT 75–76 %; QLoRA r16 79–93 % at retention 94–90 %; r64 ≈ 90 % at retention 37 %; LoRA r16 on 1.7B 79 % | Zheng et al. 2026, arXiv | [full] | no | 1.7B, 4B |
| LoRA on 1…3 000 unknown facts | ≤ 500 learned reliably; 3 000 not learned in 10 epochs; more confident, fewer refusals | [Pletenev et al., 2025, NAACL Findings](https://aclanthology.org/2025.findings-naacl.243/) | [sum] | no | 8B |
| Same facts, different task format | QA or fill-in-the-blank about 48 % retained, vs 17–20 % for translation or JSON mapping | Jan et al. 2025, arXiv | [abs] | no | several |
| Synthetic documents at 1 T tokens (Active Reading) | SimpleQA-Wiki 66 % vs about 16 % for vanilla FT | [Lin et al., 2026, ICLR](https://arxiv.org/abs/2508.09494) | [sum] | no | 8B |
| Sequential writes of invented facts | 1 % recall of earlier facts with repeated statements vs 46 % with varied examples | O'Neill et al. 2026, arXiv | [abs] | no | Qwen3 (size not stated) |
| Closed-form edit on Qwen3-0.6B | 6 facts: 100 % hold, 71 % of paraphrases; 100 facts: 5 % | [arXiv 2612.06650, Dec 2026](https://arxiv.org/abs/2612.06650) | [sum] | no | 0.6B, 4B |

**No public result covers our exact cell** (0.6B, LoRA, about 1 M real tokens, document CPT). The closest are 1.7B
(Zheng) and the 0.6B edit above.

### 2.2 Known limits that shape targets

- **New facts are learned slowly and need repeated, varied exposure.**
  - Unknown examples fit much later than known ones. Once fitted, hallucination rises linearly (Gekhman 2024).
    Partial replication: independent synthetic-data work finds that hallucinations emerge together with knowledge
    and that fine-tuning corrupts earlier memories (Zucchet 2025). A follow-up with Gekhman as co-author
    ([Kaplan et al., 2026, COLM](https://arxiv.org/abs/2604.15574) [abs]) traces the errors to interference between
    overlapping facts.
  - Capacity: about 2 bits per parameter at 1 000 exposures, about 1 at 100; junk data cuts capacity by up to 20× at
    100 exposures ([Allen-Zhu & Li, Part 3.3, 2024, arXiv](https://arxiv.org/abs/2404.05405) [full, results list]).
    [Morris et al., 2025–26, PMLR](https://arxiv.org/abs/2505.24832) [sum] find 3.6 bits per parameter in a different
    setup, which agrees in order of magnitude.
  - (A) Capacity does not bind at our scale. About 1 M tokens is about 10⁴–10⁵ facts, about 1 Mbit, and r16 LoRA on
    0.6B has about 10⁷ parameters. **Exposures and diversity** are the binding constraint.
- **Extractability needs diversity.** Facts from single-form documents are memorized but cannot be retrieved by
  questions (Allen-Zhu & Li 2024). Autoregressive models need paraphrases (Pan et al. 2025–26; Ovadia).
- **Rank is a dial between plasticity and retention.** Higher rank learns more and costs more retention
  (Zheng 2026). Full fine-tuning beats LoRA on pure memorization
  ([arXiv 2605.07111, 2026](https://arxiv.org/abs/2605.07111v1) [sum]).
- **Retrieval wins for new facts at 7B. Fine-tuning complements it; it does not replace it.** RAG beats both FT
  variants in Ovadia 2024. A hybrid (parametric plus in-context) is best in Tang et al. 2026 [abs]. "SFT beats RAG"
  (GEM 2026) refers to supervised QA training, not document CPT. The "surpasses RAG" claim of prompt distillation
  (Kujanpää, preprint) is not replicated.

### 2.3 Realistic targets for K1 (A)

**Knowledge part** = ΔEM on trained documents minus ΔEM on held-out documents, on questions that pass the open-book
filter, at Qwen3-0.6B-Base, LoRA r16.

| Recipe | Knowledge part, EM points | Share of open-book gain |
| --- | --- | --- |
| Raw documents, 1 epoch (today's `pt` default) | 0 to 3; interval likely contains 0 | < 10 % |
| Raw documents, 3 to 5 epochs with replay, early stopping | 2 to 8 | 10–20 % |
| Restatement or synthetic QA (about 10 forms per fact) plus questions first, multi-epoch | 10 to 30 on rephrased direct questions | 25–50 % |
| Any of the above: reversal, 2-hop, "use" questions | about 0 to 5 | — |

- BM25 top-3 should beat every closed-book row. A 0.6B model's open-book EM may itself be low, so the 1.7B open-book
  score is a useful second ceiling.
- A gate of "lower 95 % bound > 0" is right for honesty. A *useful* product claim needs about ≥ 5 points and ≥ 20 %
  of the open-book gain.

## 3. Recommendations for the evaluator (K1.4) and the question set (K1.1)

In order of value per cost. Items 1 to 4 should be written into the K1.4 acceptance.

1. **Difference-in-differences with item pairing.**
   - Knowledge = (EM_after − EM_before) on trained-document items minus the same on held-out-document items. The
     same applies to the log-prob margin.
   - Bootstrap by **document** (the cluster), not by question or phrasing.
   - (A) Power: with 600 vs 150 items at EM about 0.1, the unpaired 95 % half-width is about ±5.6 points; item
     pairing shrinks it because most items stay 0→0. Still, **raise held-out to ≥ 300 questions** if generation is
     cheap. Otherwise the K1 gate can detect only a gain of ≥ 5 points.
2. **Gold vs distractor log-prob margin** (the real-corpus permuted control).
   - Per question, take 3 to 5 distractors of the **same answer type** (date, number, person, organisation, place,
     other) drawn from *other* documents, matched in token length.
   - Score the margin log p(gold) − log-mean-exp log p(distractors) under the same few-shot prompt.
   - Format and answer-type priors shift gold and distractors alike, so they cancel. The measure stays continuous at
     the EM floor. It replaces the "gold-answer log-likelihood" co-measure in K1.4, which is exposed to format
     exactly as our cloze gain was. Use Zheng 2026's gold-vs-distractor check as the template.
3. **Free generation plus normalized EM and token F1.**
   - Greedy, up to 32 tokens, stopped at a newline, in the existing 3-shot prompt.
   - SQuAD-style normalization, plus an alias list per answer kept from the generator (numerals, dates, short forms).
   - Keep today's teacher-forced `exact` as a strict secondary; reproducing P1-E stays a regression check.
   - Optional LLM judge on a 100-item audit only, with the reference shown and the judge told to ignore its own
     knowledge (Lee 2026). Never gate on it.
4. **Open-book filter and ceiling** (K1.1).
   - Keep for the gate only questions the base model answers with the source document in context (at 0.6B; also
     record 1.7B). Report the others separately.
   - Report closed-book, BM25 top-3 and oracle-document scores, and the **share of the open-book gain**.
5. **Stratified reporting, not gated**, each with n and interval:
   - answer type;
   - position of the fact's sentence in its document (first sentence vs later; Shi 2026);
   - lexical overlap of the question with its source sentence (high vs low, by the ROUGE-L tertile);
   - plus about 100 **reverse** and about 100 **within-document 2-hop** questions in K1.1.
   Balance the answer-type mix between trained and held-out documents. Otherwise format learning is not cancelled.
6. **Hallucination as a real measure.**
   - A base model never abstains, so "false-answer rate" on held-out documents is about 1 − EM and adds nothing.
   - Report instead the **mean confidence** (log-prob of the model's own greedy answer) on held-out-document
     questions, before and after. Overconfidence shows as rising confidence with flat EM (Gekhman; Pletenev).
   - Add an **in-domain known-fact set**: about 100 questions on pre-2025 domain facts that the base model answers
     correctly. This is Gekhman's hallucination axis, not general forgetting.
7. **A dev split for training decisions.**
   - Split trained-document questions 50/50 into *dev* (early stopping, choice of scale) and *test* (report only).
   - Today K1.6 picks a scale on the same check it reports, which is selection on the test set (the same issue as
     the post-hoc M3 cells in rescore-light).
8. **Tiny sanity anchors.**
   - Base model: interval contains 0 (already in K1.4).
   - A **positive control**: the same check after training on the trained documents' *QA pairs themselves*, the
     ceiling of memorization. It must show a large gain. Otherwise the instrument cannot see knowledge at all.

## 4. Cheap defaults that the evidence suggests (for K1.3 and K1.7 to test, not to adopt blind)

| Default | Evidence | Strength |
| --- | --- | --- |
| Several epochs, **early stopping on dev-QA of trained documents** (knowledge part, not training loss) | slow learning of new facts plus rising hallucination (Gekhman; Zucchet); exposure effects (Allen-Zhu 3.3; Chang 2024) | medium; early stopping as a hallucination cure is Gekhman's full-text claim, not re-read here |
| **Restatement or QA share on by default** when a generator is available; QA or blank formats over mapping formats | Ovadia; Allen-Zhu 3.1; Abonizio; [Jiang et al., 2024, ACL](https://arxiv.org/abs/2402.12847) (questions first); Jan 2025; [Mecklenburg et al., 2024, arXiv](https://arxiv.org/abs/2404.00213) (even coverage per fact beats token count) | strong in direction, at 7–8B |
| **Generator-free diversity** as Lotse plugins: sentence shuffle per epoch, whole-sentence masking, random input-token corruption with unchanged labels, demasking objective | Shi 2026 [abs]; [KItCAT, 2026, EMNLP](https://arxiv.org/abs/2609.00082) [abs]; Pan 2025–26 [abs] | weak: single groups, no independent replication, none at 0.6B; cheap to screen |
| **Mix known facts and replay** with new ones | Pletenev 2025; EntiGraph replay 0.1 | medium |
| Keep **r16, no higher**, for knowledge on small data | Zheng 2026 (r≥32 costs a lot of retention) | one group, 4B |
| **Domain prefix token** on corpus documents when mixed with replay text | Allen-Zhu 3.3 (junk loss 20× → 2×) | synthetic only |
| **Luntu reports "knowledge learned"**: knowledge part with its interval, share of the open-book gain, BM25 reference, and confidence shift | K1 milestone item 2; EntiGraph and Ovadia reporting practice | strong as practice |
| Self-distillation variants (prompt or context distillation, MixSD) | [Kujanpää 2025](https://arxiv.org/abs/2412.14964); [MixSD 2026](https://arxiv.org/abs/2605.16865); Kaplan 2026 | preprints except Kaplan (COLM); mainly a retention benefit |

## 5. Hype or unreplicated

- **Active Reading** (66 % SimpleQA-Wiki): 1 T synthetic tokens, a Meta-scale generator. It says nothing about about
  1 M tokens on one GPU.
- **SEAL** (+14 points with RL): the SQuAD base is already at 33 % closed-book (leakage). RL over self-edits is far
  above our budget.
- **RING, DMoE, hypernetwork and parametric-RAG architectures:** custom models, not LoRA on MS-SWIFT. RING's abstract
  gives no numbers.
- **"Prompt distillation surpasses RAG"** (preprint), **GB-SFT**, **MixSD**, **RoCo-ACE**, **KItCAT**,
  **demasking**, **sentence shuffling**: one group each, no independent replication. The reported gains are on the
  authors' own benchmarks.
- **FineTuneBench figures** seen in blogs: secondhand, not checked.
- **"Fine-tuning beats RAG"** headlines: true only for supervised QA training on the target question distribution
  (GEM 2026). For document CPT the opposite holds in every source found.
- **Capacity numbers** (2 or 3.6 bits per parameter) come from synthetic data on models trained from scratch. Do not
  use them to promise what a LoRA can hold.

## 6. Proposed changes to K1 (for the system engineer; the author decides)

- K1.1: held-out ≥ 300 questions; answer-type labels and balance; alias lists; open-book filter; about 100 reverse
  and about 100 2-hop items; a dev/test split of trained-document questions; an in-domain known-fact set of about 100.
- K1.4: difference-in-differences with a document-cluster bootstrap; distractor margin in place of gold
  log-likelihood; free generation with normalized EM and F1; confidence shift in place of false-answer rate; a
  positive control; strata reported.
- Milestone item 1: phrase it as difference-in-differences, on filtered questions, with the scale chosen on dev.
  Report the share of the open-book gain beside it.
