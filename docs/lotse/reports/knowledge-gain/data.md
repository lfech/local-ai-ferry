# Knowledge gain from the data side: what public research says (to 2027-01-01)

Researcher (Opus 5.5), 2027-01-01. Read-only: no code changed, no GPU used. Question from the author: how can Lotse
raise **knowledge acquisition** (new facts from a user's documents) efficiently, by default settings or plugins?
Forgetting is out of scope.

Target case: Qwen3-0.6B-Base, LoRA r16, one RTX 4070 Ti SUPER 16 GB, a ~1 M-token user corpus (K1.1), and at most a
local generator (the user's chat model through Ollama) on the same GPU.

**Not repeated here** (already in [quality.md](../next-steps/quality.md) §3.2–3.5, §4.2,
[new-maths.md](../next-steps/new-maths.md) §5, [evaluation.md](../next-steps/evaluation.md) §1.4): Physics of LMs 3.1
(124M, permuted biographies), Ovadia et al., Mecklenburg et al., Zhu et al., Abonizio et al. basics, EntiGraph and
Active Reading headlines, pre-instruction-tuning (PIT), Knowledge-Instruct, Zucchet et al., context distillation
(Kujanpää; knowledge modules; DiSC), lowest-NLL restatements, duplicate masking. This report adds the 2025–2026 work,
the numbers at small scale, the costs and the fit to Lotse.

Ratings as in [evidence.md](../evidence.md): **strong** (independently replicated), **medium** (peer-reviewed or
several groups, not replicated for this claim), **weak** (one preprint). "Indep." = a different group reproduced it.
**(A)** = my estimate.

## 1. What our own evidence implies

- Plain LoRA on corpus-v2 learns **no entity knowledge**: true minus permuted gain ≈ 0 (±0.04 nats)
  ([rescore-light.md](../rescore-light.md)). The cloze gain is answer format.
- Each fact appears ~3 times per epoch in 3 fixed formats ([next-steps.md](../../proposals/next-steps.md) §1.3).
- Literature on how many exposures facts need: full storage at ~1 000 exposures, less capacity at 100
  ([Physics 3.3, ICLR 2025](https://arxiv.org/abs/2404.05405), GPT-2 / Llama-style from scratch, synthetic
  biographies). Capacity is not our limit. LoRA r16 on 0.6B has ~10 M parameters, so ~2·10^7 bits at 2 bits per
  parameter, against roughly 10^5–10^6 bits of facts in 1 M tokens (A). **Exposures and their diversity are the
  binding constraint.** Every method below is a way to buy exposures: by synthesis, by epochs, or by views of the
  same text.
- A related finding: prepending a domain name to the training data "significantly increases" capacity when the data
  is mixed with junk ([Physics 3.3](https://arxiv.org/abs/2404.05405), abstract).

## 2. Methods

### 2.1 Synthetic QA mixed with the documents (self-QA)

| Item | Finding |
| --- | --- |
| What | The generator writes question–answer pairs grounded in each document. They are trained **in the same run** as the documents, not as a second stage. |
| Measured gain | Llama-3.1-8B, SimpleWikiQA held-out questions: repeat 15.9 %, paraphrase 25.7 %, synthetic QA 47.9 %; FinanceBench: repeat 10.5 %, synthetic QA 17.2 % ([Active Reading, ICLR 2026](https://arxiv.org/abs/2508.09494), Table 1). Qwen2.5-7B SQuAD no-context: QA-only 89.6 % against base 31.3 % at 120 M synthetic tokens ([SPA, 2603.22213](https://arxiv.org/abs/2603.22213), preprint). |
| Order and mix | Mixed training generalises to unseen queries; two-stage training (facts, then queries) memorises the storage format. Shown at 2.8–4B ([Zhang et al., EACL 2027](https://arxiv.org/abs/2505.16178)). A QA:document ratio of 1:1 was best among 1:1, 1:8, 2:7 and 8:1, with 10 % replay ([Synthetic Mixed Training, 2603.23562](https://arxiv.org/abs/2603.23562), preprint, Llama-3.1-8B). |
| Generator | QA quality saturates early with generator size: a 70B generator gave +0.1 % over 8B at 88 M tokens ([2603.23562](https://arxiv.org/abs/2603.23562)). |
| Critique | [Self-Study Reconsidered (2606.32002)](https://arxiv.org/abs/2606.32002), preprint: question coverage saturates early on salient spans. Bad markup dominates the questions. The answering model obeys instructions embedded in the document (88 % compliance, 13 % after filtering such spans). Also: fitting new facts raises hallucination ([Gekhman et al., EMNLP 2024](https://arxiv.org/abs/2405.05904)). |
| Rating | **medium–strong**. Mixed > two-stage: several groups (Allen-Zhu & Li; PIT; EACL 2027; SMT). Synthetic QA > paraphrase: Active Reading, SPA, SMT. Nothing at ≤ 1B with LoRA. |
| Cost | Generation of about 1–3× the corpus in tokens (A), plus 2× training tokens per epoch at 1:1. It needs an instruct generator of ≥ 4–8B. No source shows a ≤ 1B base model writing useful QA. |
| Lotse fit | A `data`-slot module. The manifest already declares a `data` slot (phase "before"), which has no module yet. It reads documents, calls the Ollama HTTP API, filters the answers (answer span must be in the source; spans that look like instructions removed), and writes QA rows as plain text mixed 1:1. **Conflict:** the [K1 non-goals](../../../proposals/next-milestone.md) and D6 scope "generator-based restatement of user documents" after phase 3. This needs an author decision. |

### 2.2 Diverse synthetic restatements (Active Reading, SPA, EntiGraph, Focal Rewriting)

| Item | Finding |
| --- | --- |
| What | The generator rewrites each document in many forms, following study strategies: key concepts, mind map, implications, case study, teacher style, links between entities ([SPA](https://arxiv.org/abs/2603.22213): 7 prompts; [Active Reading](https://arxiv.org/abs/2508.09494): self-chosen strategies). Focal Rewriting conditions each rewrite on a generated question ([SMT](https://arxiv.org/abs/2603.23562)). |
| Measured gain | Active Reading 66.3 % SimpleWikiQA against 15.9 % for repetition, at 8B with ~4 B words. Self-generated 8B data was as good as 70B data for the 8B student ([2508.09494](https://arxiv.org/abs/2508.09494), Table 3). SPA at the largest scale: SQuAD 91.3 % (Active Reading 90.3, SEAL 74.2); QuALITY 57.0 % (EntiGraph 56.2) ([2603.22213](https://arxiv.org/abs/2603.22213)). SMT with Focal Rewriting beats RAG on QuALITY: 68.2 against 65.3 at 8B with 700 M tokens. |
| Replication | EntiGraph was reproduced by SPA from its codebase (56.64 against 56.22 reported). Active Reading was re-run as a baseline by SPA and SMT. **Indep.** Synthesize-on-Graph reports an EntiGraph plateau beyond 1.5× the corpus ([2505.00979](https://arxiv.org/abs/2505.00979)). SPA and SMT saw no plateau at 100–4 000×. The evidence conflicts. |
| **Scale warning** | SMT's Qwen3 size sweep: the synthetic tokens needed to reach RAG parity are 102× the corpus at 14B, 142× at 8B, 177× at 4B and **813× at 1.7B** (a projection beyond the tested 88 M tokens) ([2603.23562](https://arxiv.org/abs/2603.23562)). Smaller models are far less token-efficient. At 0.6B, expect worse (A). |
| Rating | **strong** for the direction at 7–8B, full fine-tuning (several groups, cross-reproduced). **weak** for 0.6B LoRA. |
| Cost | 10–100× the corpus in generated tokens. For 1 M tokens that is 10–100 M tokens. A local 4–8B model needs hours to days, depending on batching (A, unmeasured). Training time grows by the same factor. |
| Lotse fit | A `data`-slot module (`restate`) with a fixed prompt set (SPA's 7 prompts; its code is linked from the [arXiv abstract](https://arxiv.org/abs/2603.22213)). Same D6 conflict as 2.1. |

### 2.3 Sentence-order views and subject cues, without a generator

| Item | Finding |
| --- | --- |
| What | Each epoch shows every document in a new sentence order. Whole sentences are masked in half the samples. 15 % of samples show only the subject's name ("Anywhere"). |
| Why | Fine-tuning stores a fact by its **position** in the document. Under demasking, facts in the first sentence are recalled 97 % of the time, facts further in 53 %. Reversed questions fail for the same reason ([Lost After the First Sentence, 2612.00901](https://arxiv.org/abs/2612.00901), Dec 2026 preprint). |
| Measured gain | Qwen3-4B without paraphrases, accuracy on Wiki forward / backward questions: standard AR fine-tuning 35.3 / 21.3; **shuffling once, fixed** 66.4 / 41.9; Anywhere 74.1 / 69.8. On Biography, standard AR gets 3.7 / 0.0 and Anywhere 81.2 / 79.7. Under LoRA r64, sentence views beat demasking in all four directions (Bio backward 62.7 against 15.0). |
| Scale | 3–8B instruct models. Tiny data sets: 94 Wiki passages, 100 biographies. Very long training: 480–640 epochs, full fine-tuning in fp32. |
| Rating | **weak** (one preprint, one month old). The direction agrees with Physics 3.1's permutation result ([2309.14316](https://arxiv.org/abs/2309.14316)). |
| Cost | Free. Sentence masking adds a masked copy in context (about 2× tokens per row). |
| Lotse fit | A `data`-slot module (`sentence-views`). It writes E permuted copies for E epochs and prefixes each chunk with the document title or subject, which is the analogue of Physics 3.3's domain-name prefix. Real prose has pronouns, so a shuffle needs title prefixes per sentence or per chunk (A). **No generator, so no D6 conflict.** |

### 2.4 Demasking objective (reconstruct the text from a masked copy)

| Item | Finding |
| --- | --- |
| What | The input holds a masked copy of the document (mask ratio drawn from U(0.05, 0.95)), and the target is the original. Loss is taken on the target only ([Pan et al., 2510.09885](https://arxiv.org/abs/2510.09885), preprint). |
| Measured gain | Mean over 4 models of 3–8B, ROUGE-1 recall on forward / backward questions. Biography: AR without paraphrases 0.106 / 0.001; AR with paraphrases 0.881 / 0.002; demasking without paraphrases 0.898 / 0.643. Wiki: 0.478 / 0.321 → 0.778 / 0.762. Qwen3-4B on GPQA-diamond after CPT: 0.293 (AR) against 0.333, not significant at 99 questions. |
| Replication | **Indep.** reproduced by [2612.00901](https://arxiv.org/abs/2612.00901), which reaches similar numbers and beats them with 2.3. A counterpoint: reversal fixes store the forward and reverse directions as separate entries, not as one fact ([Illusion of Latent Generalization, ICLR 2026 workshop](https://arxiv.org/abs/2604.04943)). |
| Rating | **medium** (two groups; 3–8B; small data sets; many epochs). |
| Cost | About 2× tokens per step. No generator. Replaces paraphrasing that would cost ~0.1 M strong-LLM tokens per 94 articles. |
| Lotse fit | It can be written as data: SFT rows `query = masked document`, `response = document`, with MS-SWIFT's loss on the response only and no chat template for the base model. As a `data`-slot module with a fresh mask each epoch (E copies), it needs no training hook. |

### 2.5 Input corruption (KItCAT)

| Item | Finding |
| --- | --- |
| What | Each step replaces 10–30 % of the input tokens with random tokens and keeps the original next-token labels ([KItCAT, EMNLP 2026](https://arxiv.org/abs/2609.00082)). |
| Measured gain | Mistral-7B-Instruct, LoRA r128, up to 64 epochs, average LLM-judge accuracy: NTP 17.6, KItCAT-rand 27.7. On Companies, KItCAT on the original data (26.8) beats NTP on 9× GPT-4o rephrases (22.4). |
| Replication | **Indep.** [2612.00901](https://arxiv.org/abs/2612.00901) (Qwen3-4B): Biography forward 90.0 but backward **0.0** ("reciting the biography, not answering"), Wiki backward 18.6 (AR 21.3). No forgetting measured. |
| Rating | **medium** (peer-reviewed; an independent check shows forward gains only). |
| Cost | Negligible. It is a collator change. |
| Lotse fit | A `batch`-slot hook, because inputs and labels must differ, which a JSONL row cannot express. |

### 2.6 Reverse training, deductive closure, self-edits

| Method | Evidence | Verdict for us |
| --- | --- | --- |
| Entity-preserving reverse training ([Golovneva et al., 2403.13799](https://arxiv.org/abs/2403.13799), Meta) | Fictitious facts 0 % → 70–100 % on reversed questions; doubles tokens. In [2612.00901](https://arxiv.org/abs/2612.00901) it is well below demasking and sentence views | dominated by 2.3 and 2.4 |
| Deductive closure training ([Akyürek et al., Findings ACL 2024](https://aclanthology.org/2024.findings-acl.584)) | +12 % unsupervised, +26 % supervised; the model must judge implications itself | needs a strong reasoner; not a 0.6B or data-step fit |
| SEAL self-edits via RL ([Zweiger et al., NeurIPS 2025](https://arxiv.org/abs/2506.10943)) | Qwen2.5-7B SQuAD no-context 33.5 → 47.0 %. SPA finds RL-based generation loses diversity as data grows (74.2 against SPA's 91.3) ([2603.22213](https://arxiv.org/abs/2603.22213)) | RL loop over the generator; too costly; surpassed by plain prompting |
| Self-Tuning ([Zhang et al., Findings ACL 2025](https://aclanthology.org/2025.findings-acl.297)) | Llama-2, Qwen2 and Mistral at 7B; memorisation, comprehension and self-reflection tasks per document | an early form of 2.1; no ≤ 1B result |
| Latent paraphrasing, LaPael ([NeurIPS 2024](https://arxiv.org/abs/2411.00686)) | Noise in early layers, trained with GPT-4-turbo paraphrases; adds to data paraphrasing | needs a trained noise module; 2.5 is the cheaper analogue |

### 2.7 Document-to-LoRA, generative adapters, test-time training

| Method | Evidence | Verdict for us |
| --- | --- | --- |
| Doc-to-LoRA ([Sakana, 2602.15902](https://arxiv.org/abs/2602.15902), preprint) | A ~309M hypernetwork for gemma-2-2b-it, meta-trained ~5 days on 8 H200. SQuAD reaches 82.5 % of in-context; beats context distillation with 20 generated queries (0.814 against 0.689 relative); below oracle context distillation (0.866 against 0.988) | no hypernetwork exists for Qwen3-0.6B; meta-training is out of reach; approximates context distillation (quality §4.2) |
| Generative Adapter ([Chen et al., ICLR 2025](https://arxiv.org/abs/2411.05877)) | 7B; StreamingQA F1 19.5 (SFT) → 31.5 | same: needs a meta-trained generator per base model |
| Test-time training / parametric RAG ([DyPRAG, 2503.23895](https://arxiv.org/abs/2503.23895)) | Adapts at query time; with small data, in-context learning is cheaper | an inference-time product, not a training default; outside Lotse's scope |

### 2.8 Mixing, exposures, order

- **Mixing threshold.** Below a critical share of knowledge-dense data, a model memorises almost nothing, however long
  it trains. The critical share follows a power law in model size, and small models need a larger share
  ([Gu et al., NeurIPS 2025 spotlight](https://arxiv.org/abs/2505.18091), synthetic biographies). Replay-25 is our
  default, so the domain share is 75 %. That is safe, but a larger replay share would be a risk (A).
- **Known facts in the mix.** Mixing known with new facts gave the best LoRA results at 8B. Over-represented
  entities pulled the answers toward a few values, and the model refused less often
  ([Pletenev et al., 2502.14502](https://arxiv.org/abs/2502.14502), preprint).
- **Rank.** Qwen3-4B QLoRA r8–64 shows an acquisition–retention frontier. Higher rank generalises better to
  paraphrases of the same facts and costs more out of domain. Full fine-tuning keeps general ability well but does
  not reach the highest acquisition ([Zheng et al., Findings EMNLP 2026](https://arxiv.org/abs/2608.25677)). This
  supports the rank screen already in phase 2.
- **Order.** Mix QA with the documents, or put QA first (PIT). Never documents first, then QA
  ([2505.16178](https://arxiv.org/abs/2505.16178)). No study of spacing the exposures in LLM fine-tuning was found.
- **Exposures actually used** in the successful studies: 64 epochs (KItCAT), 480–640 epochs (demasking, Anywhere),
  or 2 epochs over 100–4 000× synthetic data (SPA, SMT). All are far beyond our ~3 per epoch.

## 3. Ranked shortlist for K1

Expected effects are (A), for the K1.4 measure: exact match on trained minus held-out documents.

| # | Method | Expected effect at 0.6B LoRA | Cost | Generator | Cheapest K1 experiment |
| --- | --- | --- | --- | --- | --- |
| 1 | **Sentence views + title prefix** (2.3), with more epochs | moderate to large; it turns epochs into diverse exposures | free; ×1–2 tokens per epoch | no | E1 against E1 + `sentence-views`, at equal steps and at 4 and 16 epochs, 3 seeds, one rate. Fits D6. |
| 2 | **Demasking rows** (2.4) | moderate to large, above all on reversed and held-out phrasings | ×2 tokens per step | no | The same grid as #1, plus #1+#2 combined. Written as SFT rows. |
| 3 | **Mixed self-QA, 1:1** (2.1), generator = user's ≥ 4B instruct model | large at 7–8B; unknown at 0.6B | ~1–3× corpus generated (A: hours on the local GPU); ×2 tokens per epoch | yes | Generate 20 QA per document, filter them, **deduplicate against K1.1's test questions**, then E1 against E1 + QA 1:1 at equal steps. Needs the author to lift the D6 restriction. |
| 4 | **Diverse restatements** (2.2), SPA's prompts | large at 8B; at 0.6B it likely needs ≥ 100× the corpus (SMT: 813× at 1.7B for RAG parity) | 10–100× corpus generated; training ×10–100 | yes | Only after #3 shows a gain: 10× restatements against 10 extra epochs of #1 at equal training tokens. |
| 5 | **Input corruption** (2.5) | small to moderate; forward recall only (indep.) | ≈ 0 | no | One arm on #1's grid, `batch` slot, 15 % corruption. Drop it if held-out phrasings do not gain. |

Notes for every arm:
- Judge only by K1.4's trained-minus-held-out exact match, with held-out phrasings, and report the false-answer
  rate. Arms #3 and #4 inflate the score if generated questions leak the test phrasings. That is the largest
  threat to validity.
- Arms #1 and #2 need no generator and no GPU sharing with Ollama, so they fit K1.3's current scope.
- Epochs were put in phase 3 "with diversity". #1 and #2 *are* that diversity, at no generation cost.

## 4. Hype or unreplicated

- **Doc-to-LoRA, hypernetworks, SEAL:** the hypernetworks approximate context distillation after meta-training far
  beyond our budget, and none exists for Qwen3-0.6B. SEAL is surpassed by plain prompting at scale.
- **KItCAT's "5–9× data multiplier":** the independent check finds recitation and no backward recall.
- **Anywhere and "Lost after the first sentence":** one month old, one group, 3–8B, hundreds of epochs. Promising,
  but unreplicated.
- **Headline Active Reading claims** (WikiExpert-8B beating a 405B model on SimpleQA): 1 T synthetic tokens. Not
  relevant at user-corpus scale.
- **Agentic adversarial QA** ([2602.18137](https://arxiv.org/abs/2602.18137)) and **PASTA**
  ([2606.28898](https://arxiv.org/abs/2606.28898), 0.02 → 0.82): single preprints, with a stronger expert model
  or DPO on top.
- **Small-model transfer in general:** no study found shows any of these methods at ≤ 1B with LoRA on real
  documents. The closest, SMT's 1.7B sweep, says small models gain least per synthetic token. Success at 0.6B is an
  open question, in line with K1's "honest measurement, not a positive result".

## Sources not read in full

Numbers for 2603.22213, 2603.23562, 2508.09494, 2609.00082, 2510.09885, 2612.00901 and 2602.15902 come from their
HTML pages, partly truncated. The other sources were read from abstracts or search summaries. "No replication found"
means a few searches found none.
