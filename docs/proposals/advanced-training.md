# Advanced training: open items

[Project overview](../../README.md) · [Implemented research platform](done/llm-research/README.md) ·
[Research guide](../research.md) · [Requirements](../specification/requirements.md#9-research)

Status: proposal, for the author's decision. Nothing here is implemented or scheduled.

## Goal

Let a team adapt a local model to an internal engineering knowledge base (documents, code, VHDL, requirements tables)
and show that the result beats a plain retrieval baseline, without data leaving the host. The first platform steps
are done; this proposal collects the techniques and workflow parts that remain.

## Current state

Luntu trains continued pre-training and SFT (LoRA, QLoRA, full) and preference tuning (DPO, ORPO, SimPO, CPO, KTO)
with MS-SWIFT, prepares a document folder into a pre-training corpus (Docling, Data-Juicer, gitleaks), generates SFT
data with a teacher model, evaluates checkpoints, and exports and measures models through Ollama
([summary](done/llm-research/README.md)). What is missing is mostly the evidence layer (evaluation set, retrieval
baseline), data stages beyond the pre-training corpus, further training methods and the collaboration features.

## Open items

### 1. Retrieval baseline and knowledge search

Without it no training gain can be judged: fine-tuning on facts is only worth the cost when it beats retrieval.

- Open WebUI knowledge search on the slim image needs PostgreSQL with pgvector, an extraction service (docling-serve)
  and an embedding model in Ollama; reranking needs a server beside Ollama or the full image (old gap G5).
- A read-only mount of source folders for tools (Open Terminal, MCPO) or ingestion of repositories into knowledge
  bases, so code can be looked up (G6).
- Structured lookup of requirement, trace, test and BOM tables in one SQLite file offered through MCPO.
- A tuned embedding model can be served only if its GGUF conversion works with the pinned llama.cpp (G9).

### 2. Evaluation set and measurement

- Experts write 200 to 500 questions with reference answers and source passages, frozen and split by document.
- `loaf research measure` covers BLEU/Rouge-style scoring through EvalScope. Missing: exact-match and abstention
  scoring, retrieval recall@k, a run through Open WebUI's retrieval API and VHDL fixtures checked with GHDL (G7).
- Held-out and contamination checks (documents of the evaluation set never in training data).

### 3. Data pipeline stages beyond the pre-training corpus

- Special converters: PCB exports through `kicad-cli`, requirements export (CSV/XLSX) as structured records, repository
  secret scan over history. The prepare worker today routes and converts documents and scans files only.
- Quarantine decisions by the data owner for flagged files, with an inventory of every source file.
- RAFT-style SFT assembly (question, golden passage among distractors, answer that quotes the source), automatic
  checks and filters, and a human review queue of 100 to 300 samples per template.
- Replay mixing: general text mixed into CPT and SFT data, pinned slices that transfer with the backups (G8).
- Generation at scale: Ollama's parallelism is not configurable and shares the chat GPU; a batch teacher run with
  `swift infer` and vLLM in a disposable worker is the candidate (G10).

### 4. Method gaps

- GRPO with verifiable rewards (for example VHDL that GHDL accepts) and bounded distillation (GKD) with explicit
  teacher and student resources; qualify GRPO before its variants.
- Adapter variants (DoRA, LoRA+, RS-LoRA, PiSSA, GaLore, ReFT) only where MS-SWIFT, the device and the export path
  support them; outputs that Ollama cannot run stay research-only.
- DeepSpeed and flash-attn for packing and larger CPT runs (QLoRA is done through bitsandbytes).
- Merging and editing (MergeKit task arithmetic/TIES/DARE, the instruction residual to restore chat ability after
  CPT; EasyEdit, MEMIT) only for a concrete experiment. A manual path from a CPT checkpoint to an SFT run exists
  through the promotion helper; an automatic CPT, merge, SFT, export chain does not.
- Benchmarks for regression: LiveCodeBench subset, GPQA, with KL and calibration measures defined before use.

### 5. Scale-up

A 7 to 8B continued pre-training needs about 80 GB of GPU memory. The author's host has 16 GB. Options are an
on-premises server or a rented GPU that sees only data every reader may see. Worth deciding only after the 0.5 to 1.5B
pilot shows a gain over SFT alone.

### 6. Collaboration and repeated learning

- Roles beyond administrator and researcher (reviewer, data owner), file routing per owner, review queue, knowledge
  index and release requests (old LUN-1 to LUN-15).
- Shared resources between accounts and organizational groups with access rules; learning consent per account.
- Repeated learning from approved corrections: opt-in per account, a lineage ledger, a candidate compared with the
  base and cheaper alternatives, human approval, rollback.
- Dynamic adapter loading and unloading in the serving runtime (not possible with Ollama today).
- Memory preflight from measured profiles and support for more than one GPU lease per job.
- SEAL-style experiments (self-edit and bounded learning directives), only as a research lead.

## Decisions needed from the author

1. Goal: exact fact recall, domain fluency for code and VHDL, or both. Fact recall alone does not need CPT.
2. Is a 7 to 8B CPT on rented or bought hardware acceptable, or does everything stay on the 16 GB host?
3. Knowledge search: slim image plus pgvector and docling-serve, or the full image; is a reranker server acceptable?
4. Does data preparation for SFT stay in loaf (more worker stages) or does loaf accept finished datasets?
5. Policy for third-party, contractor and copyleft code, and who decides on files with confidentiality labels.
6. Acceptable converter licences: Docling alone, or also Marker and MinerU.
7. Reference model family (a base and an instruct checkpoint under Apache-2.0).
8. Which of the collaboration features (item 6) are wanted at all; they change the specification.

## Rough order

1. Decisions 1, 3 and 7; evaluation set and baseline measurement on a base instruct model (items 2 and 1).
2. Retrieval baseline in Open WebUI with pgvector (item 1); this sets the bar.
3. Special converters, RAFT assembly, checks and review (item 3); SFT run and measurement.
4. CPT pilot at 0.5 to 1.5B with replay and the manual chain to SFT; automate the chain only if it proves useful.
5. Methods (item 4) one at a time, each with a comparable control, only for demonstrated needs.
6. Scale-up and collaboration features (items 5 and 6) after the pilot gate.

Each step needs the author's approval before specification, image or archive type changes.
