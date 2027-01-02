# Next milestone: the merge into loaf main (M0), then K1 "knowledge you can measure, on your own data"

[Project overview](../../README.md) · [Lotse in Luntu](done/lotse-in-luntu.md) · [Advanced training](advanced-training.md) ·
[Lotse's next steps](../lotse/proposals/next-steps.md)

2027-01-01 · **System engineer decision (senior), for the author's review.** Every decision below is the senior system
engineer's, not the author's. None of it changes the specification or an author decision. Where one would have to
change, it is listed under [questions](#questions-only-the-author-can-answer) with a default. **V** = verified in the
repositories or at a cited source, **A** = assumption or estimate.

## 1. Where we stand (V unless marked)

- loaf `lotse-integration` is 2 commits ahead of `main` (e7be3f4, 9c6747f; 148 files, +13 372). Uncommitted on the branch:
  the Architecture page, the model-size display, record entries, the Lotse release pin.
- `/prj/loaf` `main` has **staged, uncommitted** work from another session (Activity count in the sidebar, records,
  `docs/luntu/research.md`) in files that the branch also changes: `Sidebar.svelte`, `help.ts`, `luntu_browser.py`,
  `docs/luntu/research.md`, both records. Once committed, the fast-forward is gone and a tested merge is needed.
- Docker-free suite on the branch plus its uncommitted files: 1806 run, 1075 ok, 731 skipped, 0 failed (team lead).
  No verification record entry or audit exists for the branch yet. v0.17.0's gate ran every group (1757 of 1757, 1 h 59 min).
- The drafted wording (amendments RES-2, SYS-7, RUI-10, RUI-27; LTS-1 to LTS-11; Q1, Q2, B-Q1 to B-Q4) is not in
  `requirements.md`, but the code implements it. The branch also changes `docs/specification/development.md` (workflow steps 3, 6, 7).
- The vendored Lotse is 0.1.0 = commit 7860d82 plus an uncommitted `manifest.py` (`release.json`: `commit: null`). Lotse
  has no tag, its `__version__` is still 0.1.0, and Lotse `main` (ed79e73) is 6 commits behind branch `lotse`; fast-forward works.
  Lotse's `requirements.md` still describes the closed subspace study. Its `resolutions.md` is empty, so D1 to D7 and
  the R1 removals are relayed, not recorded.
- **Cross-component blocker:** Lotse's working tree turns `LOTSE_LIGER` on by default and *refuses* a GPU run when
  liger-kernel cannot be imported (`shims/swift.py`). `loaf/swift` in both checkouts has no liger-kernel. The author
  decided to add liger-kernel 0.8.7 to `loaf/swift` (in progress), which touches D2 and the drafted LTS-2.
- Evidence that sets the direction: cloze gain measures answer format, not knowledge (permuted 3.041 against true
  3.033, exact match 0.100 in both). Unscaled plain training damages general ability (tinyMMLU 0.51 → 0.34, ARC-Easy
  0.70 → 0.41, 83 % of generations drift). Replay is the strongest lever. Scaled checkpoints dominate unscaled ones.
  So today Luntu's loss, BLEU and Rouge could report success for a training that damaged the model.

## 2. M0: definition of done for the merge

Blocking unless marked. Order: Lotse release first, then loaf main, then the merged-state gate.

| # | Item | Accepted when | Owner |
| --- | --- | --- | --- |
| L1 | Running Lotse work closed: light rescoring of the 342 checkpoints; removal of M17, M7 and M21's budget form (M21 freeze stays); speed-ups on by default; lean-loss numerics check | each has a record entry and a result file. D1 to D3 are judged by their written rules. The GPU lean test is green, or its tolerance comes from a plain-against-plain rerun and the author accepts it. | team lead, verification |
| L2 | Lotse suite and gate | `cargo test --release`, `sh scripts/test-python.sh`, and `--swift` on the GPU under the lock all pass; verification record entry; fresh audit with findings closed or accepted | verification, auditor |
| L3 | Lotse release 0.2.0 | `__version__` 0.2.0; manifest `scale` entries regenerated without M7 and M17; the author commits, tags `v0.2.0` and fast-forwards Lotse `main` | author |
| L4 | Author decisions recorded | D1 to D7, the R1 removals, the tune split and Liger in the image are recorded where the author keeps decisions (not by an engineer) | author, team lead |
| F1 | main's staged work committed, then main merged into the branch | the author commits it; by workflow step 1 the merge is tested; conflicts in the 5 shared files are resolved; `loaf test` has 0 failures | author, team lead |
| F2 | Vendored from the tag | `scripts/vendor-lotse.py` on tag `v0.2.0`: `release.json` has the commit and `modified: false`, and the digest matches; `mock/lotse-manifest.json` equals `python -m lotse manifest` (existing test) | developer (backend) |
| F3 | Liger in `loaf/swift` | liger-kernel 0.8.7 in the CUDA hash lock; a D-entry in `docs/issues/dependencies.md` with a licence check; images rebuilt. A GPU step with a module trains with Liger on. CPU records Liger as null. The ROCm recipe runs, or its runner sets `LOTSE_LIGER=off`. | developer (infrastructure) |
| F4 | Specification | The author approves, amends or rejects the drafted wording, with D2 and LTS-2 reconciled for Liger (question A4). Approved wording goes into `requirements.md`. The change to `development.md` is confirmed. | author |
| F5 | Merged-state gate | images built from the merged state in a disposable namespace (`rc18`). `loaf test --badges` passes every group, including GPU, browser in light and dark, the offline wheel check, and Debian 12 and 13. Real GPU run of a step with modules. Refusal paths hold: Lotse off, unknown module, MS-SWIFT mismatch, backend unavailable. The default namespace is untouched. | verification (fresh) |
| F6 | Audit | fresh auditor; risks first: plugins as mounted code with the job's rights, the Lotse copy in `models-training` archives, the probe worker's lack of egress, data loss on repeat and resume | auditor (fresh) |
| F7 | Records and docs | development and verification records; `quality-assurance.md` traceability for LTS-*; `docs/luntu/research.md` Lotse section (being updated; the Architecture page stays out of the docs); the README guide row points at the guide, not the proposal; README stats; `cli-help.md` only if options changed | documentation |
| F8 | Clean tree, release | no build output in the package tree; the author commits, bumps loaf to 0.18.0, fast-forwards `main`, tags, pushes with the gh scripts, and retires the worktree | author |

## 3. K1: the next milestone

**Goal.** A Luntu user continues pre-training Qwen3-0.6B (1.7B as a probe) on their own documents with an
evidence-based default recipe. At the checkpoint and scale they release, Luntu reports three things: the knowledge
gained beyond format, how that compares with retrieval and with the document in context, and what general ability
was lost. Recipe and measure are validated on one real, post-cutoff corpus of about 1 M tokens. Releases: loaf 0.19.0 and Lotse 0.3.0.

**Why this one.** The product goal is to beat plain retrieval on an internal knowledge base
([advanced training](advanced-training.md#goal)). Without a measure of knowledge, that claim cannot be judged, and
Lotse's P1-E shows that the current measures reward format. Every Lotse default waits for the real-corpus check
(D7). TRL and the engine add backends and speed, not correctness, and the engine is paused (D4).
*Rejected:* "TRL and engine first" fixes no wrong answer a user gets today. "Retrieval stack first" (pgvector,
docling-serve, reranker) needs three new images and still needs this measure to judge it. "v1.0.0 now" would freeze
contracts that K1 still has to change.

**Success is an honest measurement, not a positive result.** If no recipe shows knowledge beyond format on the real
corpus, Luntu says so, and the default falls back by next-steps phase 3's rule (EXP-3).

**Milestone acceptance** (thresholds fixed in the phase-3 spec before its run; the proposals below are A):

1. On the real corpus, the default recipe's released checkpoint shows knowledge beyond format. That is exact match on
   questions about trained documents minus questions about held-out documents, with the paired 95 % interval above 0
   over 3 seeds (5 where it decides). Its lower bound on each gated benchmark is ≥ −2 points against the base model.
2. Reported, not gated: the same score for BM25 retrieval and for the document in context. Also reported: the
   false-answer rate on held-out-document questions.
3. End to end in Luntu on an offline host, in a disposable namespace with a real GPU run: default recipe, knowledge
   check, choice of scale, export to Ollama. The exported model reproduces the check within tolerance.

**Non-goals:** engine M2 to M6 (D4); the vLLM shim V1; the knowledge server and its Open WebUI connection (K2, [knowledge base](knowledge-base.md) stage 2); generator-based restatement
of user documents (D6: scoped after phase 3); 1.7B training beyond the timing probe; 8B; instruct and chat (T4);
GRPO; multi-GPU; collaboration features; v1.0.0 itself.

### Work packages

Tiers per AGENTS.md. By the author's rules, research and evaluation agents run on `claude-opus-5-5` (default tier,
high) and verification on `claude-opus-5-6` (strongest, high). GPU hours are estimates (A); one job at a time.

| WP | Deliverable (repo) | Roles, tier | Needs | GPU h | Accepted when (measurable) |
| --- | --- | --- | --- | --- | --- |
| K1.1 | Real corpus and question set (Lotse `data/`) | researcher (default, high) for source and licence; developer ML (default, high); specialist-engineer ML evaluation (default, high) reviews before any run | M0 | 1.0 | About 1 M tokens from documents created after 2025-06-01, licence recorded, pinned by SHA-256, never packaged. Split by document 80/20. ≥ 600 short-answer questions on trained documents and ≥ 150 on held-out ones, each with 2 held-out phrasings. Base Qwen3-0.6B-Base exact match ≤ 10 % on both (facts unknown), checked before any training. |
| K1.2 | Lotse phase 2 as in next-steps §2: E1 = plain + replay-25, M3 family, screening | developer ML (default, high); specialist ML evaluation writes the specs before the runs | M0, L1 | 9 | next-steps phase 2's written acceptance (FΔ rule, Holm, ≤ 0.35 s per step within EQ1) |
| K1.3 | Lotse phase 3 on K1.1's corpus: restatement on corpus-v2-aug, QA share and questions first, loss mask, WSD epochs, 1.7B timing probe | as K1.2; overseer (strongest) at the gate | K1.1, K1.2, K1.4 | 10.5 | next-steps phase 3's written acceptance, plus milestone item 1 |
| K1.4 | Knowledge tier of `lotse.evaluator` (Lotse Python) | developer ML (default, high); specialist ML evaluation reviews the diff | M0 | 1.0 | It reports: exact match and gold-answer log-likelihood on trained and held-out questions, their difference with a bootstrap 95 % interval, and the false-answer rate. It also reports BM25 top-3, dense and hybrid retrieval and oracle-document references, the checkpoint with each retrieval reference, recall@k and MRR ([knowledge base](knowledge-base.md) stage 1, RUI-32), general-ability pack deltas, KL probes and drift share, and stores prompts and outputs. On corpus-v2 plain 2e-4 seed 1 it reproduces P1-E (exact match 0.100, permuted ≈ true). For the base model the difference interval contains 0. A rerun is bit-identical. ≤ 3 min per checkpoint at 0.6B, 4 scales in one load. |
| K1.5 | Knowledge check in Luntu (Luntu, images and packaging) | developer backend (default, high); developer frontend/UI (default, medium); specialist UX/UI review (default, high) | K1.4, F4 | 0.5 | A new evaluation kind on a checkpoint or exported model takes a question set split by document. Results page shows each score with its interval. Packs are pinned by SHA-256 and carried by `loaf prepare` and transfer. A run on a host without network passes. Results equal the Lotse CLI's within 1e-6. Browser walk passes in light and dark. Drafted wording goes to the author. |
| K1.6 | Release at a scale (Luntu, Lotse) | developer ML (default, high) | K1.4, K1.5 | 0.5 | The check scores ×0.25, 0.5, 0.75 and 1.0. Luntu shows the knowledge-versus-loss frontier. Export writes an adapter copy with `lora_alpha` × s, whose logits equal in-memory scaling within 1e-5 relative. The Ollama model reproduces the check within 2 points of exact match. The run manifest records s. |
| K1.7 | Default recipe (D3, D7) in Lotse and Luntu `pt` steps; replay text = the pinned cosmopedia Khan slice (advanced-training decision 7); presets generator | developer backend (default, medium); specialist data and ML (default, high) review | K1.3 | 0 | The default follows phase 2 and 3's written rules. Luntu's plan shows it. The author approves the switch (question A7). |
| K1.8 | TRL backend T1 and T2 in Lotse, image in Lotse (lotse-backend §6) | developer backend and infrastructure (default, high); specialist release (strongest, high) reviews the lock | M0 | 1.0 | lotse-backend T1 and T2 acceptance. Luntu adoption only by B-Q1. Lowest priority: runs only in GPU and build gaps. |
| K1.9 | Specifications and the v1.0.0 contract | system-engineer-junior (strongest, high) drafts; documentation (light, medium) writes the guides | M0 | 0 | Drafts of the Lotse `requirements.md` rewrite (lotse-backend §8 plus evaluation requirements) and of loaf wording for K1.5 and K1.6, both approved by the author before K1.10. `v1.0.0.md` lists stable contracts (CLI, `luntu.ini` keys, `lotse` block, manifest, run manifest, export layout) apart from experimental ones (modules marked experimental, engine). Guide section "Knowledge check". |
| K1.10 | Gate and release | verification (strongest, high, fresh); overseer (strongest); auditor (strongest, high, fresh) | all | 3 | All test groups on the merged state. Milestone acceptance 1 to 3. Audit closed. The author releases loaf 0.19.0 and Lotse 0.3.0. |

**Order and GPU budget.** Start K1.1, K1.4, K1.8 and K1.9 right after M0. K1.2 needs L1's rescoring, then K1.3, then
K1.7. K1.5 and K1.6 follow K1.4. The queue holds about 27 GPU hours (A), one job at a time through
`/tmp/lotse-gpu.lock`. Order: K1.2 → K1.1's question generation → K1.4's checks → K1.3 → K1.5 and K1.6 → K1.10;
K1.8 fills gaps. Builds never run beside a training of a model above 4B (11 GiB RAM). At most 4 implementing agents
are alive, as AGENTS.md sets.

**Risks.**
- Facts leak from pre-training: post-cutoff filter, plus the base-model screen in K1.1.
- Teacher-written questions are noisy: answer-in-source check, held-out phrasings, a 100-row review.
- Exact match sits at the floor at 0.6B: gold-answer log-likelihood as a continuous co-measure, plus 3-shot prompts.
- Spec approval again lags the code: K1.9 drafts come before code, and K1.5's wording is drafted with the package.
- Liger or ROCm refusals: F3 tests them.
- The real corpus confirms nothing: that is a valid result, and the fallback is written down.

## 4. Validation against the web: what changed, and why

Internal draft first; each change below is a senior system engineer decision, backed by the cited source.

1. **Control by held-out documents and a post-cutoff corpus** (K1.1, K1.4). Published injection studies measure new
   knowledge on facts the model cannot have seen: current events in
   [Ovadia et al.](https://arxiv.org/abs/2312.05934), recent news in [Abonizio et al. 2025](https://arxiv.org/abs/2508.06178),
   and news after the cutoff in [RING, News-2025](https://arxiv.org/abs/2608.01630). A permuted-answer control
   needs typed attributes, which real documents rarely have. Questions about held-out documents work on any corpus,
   and they subtract format learning, which [Gudibande et al.](https://arxiv.org/abs/2305.15717) show can pass
   non-expert rating without factual gain.
2. **Retrieval and oracle references in the same check** (K1.4). RAG beats unsupervised fine-tuning for new facts
   ([Ovadia](https://arxiv.org/abs/2312.05934)). EntiGraph reports closed-book, RAG and document-in-context oracle
   side by side ([Yang et al., ICLR 2025](https://arxiv.org/abs/2409.07431)). BM25 is a robust zero-shot baseline
   ([BEIR](https://arxiv.org/abs/2104.08663)) and needs no new image. The knowledge server stays K2; dense and hybrid references come with its module in K1.4.
3. **False-answer rate on held-out questions** (K1.4). Fitting new facts by fine-tuning raises hallucination
   linearly ([Gekhman et al., EMNLP 2024](https://arxiv.org/abs/2405.05904)).
4. **Release at a scale** (K1.6, new). Weight interpolation toward the start model improves robustness at no cost
   ([WiSE-FT](https://arxiv.org/abs/2109.01903)). This matches triage 1's finding that scaled checkpoints dominate.
   LoRA's forgetting depends on rate and rank ([Biderman et al.](https://arxiv.org/abs/2405.09673)).
5. **Report practice** (K1.4). Store prompts and outputs and give intervals: reproducibility lessons of the
   lm-eval-harness authors ([Biderman, Schoelkopf et al.](https://arxiv.org/abs/2405.14782)).
6. **Kept as planned, now with outside support:** restatement, QA share and questions first in phase 3. Without
   augmentation, knowledge is memorized but not extractable
   ([Allen-Zhu and Li, ICML 2024](https://arxiv.org/abs/2309.14316)). Questions before documents add 17.8 %
   ([Jiang et al., ACL 2024](https://arxiv.org/abs/2402.12847)). Diverse rephrasings help at small data
   ([Abonizio](https://arxiv.org/abs/2508.06178); [SPA](https://arxiv.org/abs/2603.22213)). Replay and the schedule
   matter in continued pre-training ([Ibrahim et al.](https://arxiv.org/abs/2403.08763)). This raises the value of
   D6's generator-based restatement, but D6 stands (question A8).
7. **v1.0.0 = a stability contract, not a feature count** (K1.9). TRL 1.0 put a semantic-versioned stable core
   beside an experimental tier, and spread its breaking changes across 0.x on purpose
   ([TRL v1 blog](https://huggingface.co/blog/trl-v1)). Lotse's ready, experimental and planned stages map onto that.
   Comparable tools treat a post-training benchmark check as table stakes: LLaMA-Factory's built-in MMLU
   ([repo](https://github.com/hiyouga/LLaMA-Factory)) and Axolotl's lm-eval plugin
   ([docs](https://axolotl-ai-cloud.github.io/axolotl/docs/custom_integrations.html)). K1.5's general-ability pack
   covers this. None of them needs several training backends for 1.0, so TRL stays lowest priority.
8. **No dependency on torchtune.** Its development stopped in 2025, and the successor torchforge focuses on RL
   ([issue 2883](https://github.com/meta-pytorch/torchtune/issues/2883)). This confirms Lotse issue 6.

Not changed: OpenRLHF ([repo](https://github.com/OpenRLHF/OpenRLHF)) is multi-GPU RL on Ray, outside the one-GPU scope.

## Questions only the author can answer

Each has a default that applies until you answer.

- **A1** Is K1 the next milestone, with K2 = the Open WebUI retrieval baseline (advanced-training rough order 2)? *Default: yes.*
- **A2** Source of the real corpus? *Default: English Wikipedia articles created after 2025-06-01 on engineering and
  technology topics, CC BY-SA 4.0, kept under `data/`. If you prefer, provide an internal corpus instead.*
- **A3** Who writes the questions? *Default: a local teacher model through Luntu's generator, an automatic
  answer-in-source check, a 100-row agent review, and 30 rows checked by you.*
- **A4** D2 ("no new image, installed without rebuilding big images") and drafted LTS-2 ("No image is built, rebuilt or
  patched for Lotse") against liger-kernel in `loaf/swift`? *Default wording for LTS-2: "No image is built or patched
  for Lotse; `loaf/swift` carries liger-kernel among its own pins." Until then F3 goes on as you decided.*
- **A5** Does the merge wait until the drafted wording is in `requirements.md`? *Default: yes (F4 blocks).*
- **A6** Lotse `lotse` → `main`, tag `v0.2.0`; loaf 0.18.0 for the merge? *Default: yes.*
- **A7** Should Luntu's `pt` default switch to the K1.3 recipe (replay on) after a separate approval? *Default: yes, separate approval.*
- **A8** Should D6 be pulled forward, so that generator-based restatement of user documents enters K1? *Default: no; K2 candidate.*
- **A9** B-Q1, the TRL image for loaf? *Default as drafted: no `loaf/trl`; Lotse builds `lotse/trl`; Luntu keeps TRL unavailable.*
