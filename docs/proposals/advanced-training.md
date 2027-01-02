# Advanced training: open items

[Project overview](../../README.md) · [Implemented research platform](done/llm-research/README.md) ·
[Research guide](../luntu/research.md) · [Requirements](../specification/requirements.md#9-research)

Status: in development. The parts that needed no decision are done in v0.17.0: exact-match and abstention scores, and the
comparison of an evaluation dataset with the training data ([research guide](../luntu/research.md#tell-knowledge-from-style)). The
author decided the open questions on 2026-12-28 ([decisions](#decisions-of-the-author)).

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
- Ingestion into Open WebUI knowledge bases uses a dedicated Open WebUI account `loaf-knowledge` that loaf creates
  with a generated password, listed with the secrets; the administrator shares its knowledge bases (author, 2026-12-28).
- A read-only mount of source folders for tools (Open Terminal, MCPO) or ingestion of repositories into knowledge
  bases, so code can be looked up (G6).
- Structured lookup of requirement, trace, test and BOM tables in one SQLite file offered through MCPO.
- A tuned embedding model can be served only if its GGUF conversion works with the pinned llama.cpp (G9).

### 2. Evaluation set and measurement

- Experts write 200 to 500 questions with reference answers and source passages, frozen and split by document.
- `loaf research measure` covers BLEU, Rouge, exact-match and abstention scoring, and names questions that the training data
  also holds. Missing: retrieval recall@k, a run through Open WebUI's retrieval API and VHDL fixtures checked with GHDL (G7).
- A split by document, so that no source document of the evaluation set is in the training data. loaf compares the texts only.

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

A 7 to 8B continued pre-training needs about 80 GB of GPU memory. The author's host has 16 GB. Hardware is not rented:
every feature is built and tested at small sizes (0.5 to 1.5B) on the 16 GB host, and the author tests the large sizes on
their own hardware later.

### 6. Collaboration and repeated learning

- Roles beyond administrator and researcher (reviewer, data owner), file routing per owner, review queue, knowledge
  index and release requests (old LUN-1 to LUN-15).
- Shared resources between accounts and organizational groups with access rules; learning consent per account.
- Repeated learning from approved corrections: opt-in per account, a lineage ledger, a candidate compared with the
  base and cheaper alternatives, human approval, rollback.
- Dynamic adapter loading and unloading in the serving runtime. The pinned Ollama refuses new LoRA adapters and loads
  each adapter model with its own copy of the base. The llama.cpp server can: it loads the base once and applies
  adapters per request (`/lora-adapters`), so it would be a second serving runtime beside Ollama, the same image as the
  reranker.
- Memory preflight from measured profiles and support for more than one GPU lease per job.
- SEAL-style experiments (self-edit and bounded learning directives), only as a research lead.

## Decisions of the author

Taken on 2026-12-28.

1. **Goal:** both exact fact recall and domain fluency for code and VHDL. Continued pre-training on the raw documents
   stays in either way.
2. **Hardware:** nothing is rented. Development tests at small sizes on the 16 GB host; the author tests the large sizes
   on their own hardware.
3. **Knowledge search:** the slim image with pgvector and docling-serve, an embedding model in Ollama and the optional
   llama.cpp server as reranker with bge-reranker-v2-m3. loaf may run the llama.cpp server image, also for dynamic
   adapter loading (item 6). Research of 2026-12-28 for this path: `pgvector/pgvector` (PostgreSQL 17, about 156 MB, by
   digest), docling-serve 1.43.0 (MIT, CPU image 4.4 GB, models mounted offline), an embedding model that Ollama serves
   (Qwen3-Embedding-0.6B, Apache-2.0, or bge-m3, MIT, about 0.64 GB each) and, as the optional reranker, the llama.cpp
   server image (`ghcr.io/ggml-org/llama.cpp:server`, 0.32 GB, pinned by digest) with bge-reranker-v2-m3 (Apache-2.0)
   on its `/v1/rerank` API, which Open WebUI's external reranker speaks. The full image builds its reranker in only
   as a build argument and downloads its CUDA models on first use, which does not work offline.
   *Revised on 2027-01-01 by the author:* this path becomes the optional stage 4 of the
   [knowledge base](knowledge-base.md#2-options-and-recommendation); a knowledge server of loaf's own comes first
   (KNW-1 to KNW-5). The text above stays as the decision of 2026-12-28.
4. **Data preparation:** both. loaf adds the SFT worker stages of item 3 and still accepts finished datasets.
5. **Code policy:** all code may be used for training, including third-party, contractor and copyleft code. loaf keeps
   no policy for labelled files.
6. **Converters:** Marker and MinerU are weighed against Docling by benefit and complexity; one that is added later is
   optional. Result of the comparison (2026-12-28): none is added now. Marker's model weights carry a revenue limit and a
   no-compete clause, so Marker is out. MinerU (4.5.x) scores higher on tables and formulas (OmniDocBench v1.6) and its
   VLM weights are Apache-2.0, but its code licence adds conditions, it releases several times a week and its better
   tiers need a GPU. It would come as an optional image of its own only if Docling fails on tables or formulas of real
   documents. The author decided not to add MinerU now.
7. **Reference model family:** the most suitable base and instruct pair under Apache-2.0 is chosen by research. Result
   (2026-12-28): Qwen3, Apache-2.0 at every size with one tokenizer; MS-SWIFT 4.6.2 registers it, the pinned llama.cpp
   converts it and the pinned Ollama serves it with tools. The author chose the 0.6B as the pilot (`Qwen/Qwen3-0.6B-Base`
   and `Qwen/Qwen3-0.6B`), with the 1.7B as the next step and later `Qwen/Qwen3-8B-Base` and `Qwen/Qwen3-8B`. The post-trained checkpoints are hybrid thinking models;
   there is no plain instruct at these sizes. Runner-up Qwen2.5-Coder (0.5B, 1.5B, 7B; its 3B is not Apache). Granite
   4.x has no MS-SWIFT model type, OLMo lacks the sizes. Qwen3's pre-training data is not open, so the replay corpus
   is separate. The author chose the smaller one: the pinned Khan Academy slice of HuggingFaceTB/cosmopedia
   (Apache-2.0, synthetic, 49 MB) rather than HuggingFaceFW/fineweb-edu (ODC-By, natural text, samples of many GB).
8. **Collaboration:** every feature of item 6 goes in, with its specification changes.
9. **Training arguments that Luntu sets (RUI-12):** Luntu fills in `reward_funcs` and `teacher_model` itself. An
   account may override them: Luntu warns, and the account's value is used. Each such field has a button "Return to
   Luntu values" that restores Luntu's value. An account may add its own `external_plugins` beside the ones Luntu
   sets.

## Rough order

1. Decisions 1, 3 and 7; evaluation set and baseline measurement on a base instruct model (items 2 and 1).
2. Retrieval baseline in Open WebUI with pgvector (item 1); this sets the bar. Since 2027-01-01 the retrieval
   baseline is the knowledge server of the [knowledge base](knowledge-base.md), and pgvector is its stage 4.
3. Special converters, RAFT assembly, checks and review (item 3); SFT run and measurement.
4. CPT pilot at 0.5 to 1.5B with replay and the manual chain to SFT; automate the chain only if it proves useful.
5. Methods (item 4) one at a time, each with a comparable control, only for demonstrated needs.
6. Scale-up and collaboration features (items 5 and 6) after the pilot gate.

Each step needs the author's approval before specification, image or archive type changes.
