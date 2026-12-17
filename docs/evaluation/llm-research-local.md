# Evaluation: training a local model on an engineering knowledge base

Evaluation · 2026-12-17 · branch `llm-research` · for the author's decision; nothing implemented ·
[Research guide](../research.md) · [Research proposal](../proposals/llm-research.md) ·
[Research to-do](../proposals/llm-research-todo.md) · [Requirements §9](../specification/requirements.md#9-research)

This evaluation asks how an offline loaf deployment can learn from a large engineering knowledge base. The
knowledge base holds the life-cycle documents of systems (requirements, design descriptions, interface
documents, test specifications and reports, change and problem reports) and the code repositories of
software, VHDL and PCB designs. Four questions are evaluated:

- how to pre-train on the knowledge base;
- how to generate SFT data from it;
- what Open WebUI can look up as a knowledge base;
- what must be added to turn raw files into training data.

It also tests the working hypothesis against published projects and workflows. The hypothesis: continued
pre-training gives the abstract understanding, and an Open WebUI knowledge base provides the hard facts.

Evidence marks used below:

| Mark | Meaning |
| --- | --- |
| **[P]** | Paper, official documentation or source read |
| **[A]** | Abstract or search result only |
| **[L]** | Checked locally in the pinned images: `loaf/swift` with MS-SWIFT 4.6.2, `loaf/open-webui` with Open WebUI 0.13.4 slim |
| **[E]** | Own estimate or calculation, to be measured |

Version numbers and licences were read on 2026-12-17.

## Contents

1. [Summary](#1-summary)
2. [Starting point](#2-starting-point)
3. [The hypothesis against published evidence](#3-the-hypothesis-against-published-evidence)
4. [Which part of the knowledge base goes where](#4-which-part-of-the-knowledge-base-goes-where)
5. [Continued pre-training](#5-continued-pre-training)
6. [Turning raw files into training data](#6-turning-raw-files-into-training-data)
7. [Generating SFT data](#7-generating-sft-data)
8. [Knowledge bases in Open WebUI](#8-knowledge-bases-in-open-webui)
9. [Combined architecture](#9-combined-architecture)
10. [Evaluation and acceptance](#10-evaluation-and-acceptance)
11. [Related topics](#11-related-topics)
12. [Gaps in loaf and decisions for the author](#12-gaps-in-loaf-and-decisions-for-the-author)
13. [Staged plan](#13-staged-plan)
14. [Sources](#14-sources)

## 1. Summary

**Pre-train on the knowledge base offline.** Continued pre-training (CPT) is possible with MS-SWIFT's
`swift pt`, from the web UI (Train Stage `pt`) or the command line [L]. It pays off for non-public material that the base model has
never seen, such as in-house code, VHDL libraries and document conventions, and needs at least tens of
millions of tokens. A smaller corpus needs heavy rephrasing. The recipe:

1. Start from the base checkpoint, not the instruct one.
2. Mix in 5–25 % general data (replay).
3. Restore chat afterwards: merge with the original instruct model, or run SFT.

On the 16 GB RTX 4070 Ti SUPER, full CPT reaches about 1B parameters. Above that, LoRA "learns less" in CPT.
A 7–8B CPT needs the 80 GB GPU class. CPT is not the first step.

**Generate SFT questions and answers.** A local teacher model generates them through a free pipeline:

- Teacher models with Apache-2.0 licences: Qwen3.5, Gemma 4, gpt-oss-20b, Granite 4.1.
- Pipelines: sdg_hub, synthetic-data-kit, or Augmentoolkit for fact data in CPT style.

Generate RAFT-style examples: a question, the source chunk among distractors, and an answer that quotes the
source with its document ID. Check quotes, IDs and numbers against the source mechanically. Use VHDL
simulation where it applies. Split train and evaluation data by document. Existing trace links (requirement
to test, to design section) already give real input/output pairs.

**Add manually.** Experts add:

- the held-out evaluation set;
- 50–300 seed questions per document family;
- a style and citation guide;
- a glossary;
- unanswerable and superseded-version cases;
- a review of generated samples;
- later, preference pairs.

**What Open WebUI can look up.** Each kind of content needs its own lookup:

| Content | How Open WebUI looks it up |
| --- | --- |
| Prose: requirement text, design descriptions, test specifications and reports | Knowledge bases with hybrid search |
| Code, VHDL, exact IDs, values and versions | Exact search: Open WebUI's `grep_knowledge_files`/`kb_exec` tools, a read-only terminal or an MCP tool |
| Traceability and attributes | A structured lookup built from the ReqIF export |
| PCBs | Only as exported netlist and BOM text |

The pinned slim image first needs PostgreSQL with pgvector and an embedding model in Ollama [L]. An
extraction service is needed only for PDF and Office files uploaded in chats. Markdown converted beforehand
needs none.

**What conversion needs.** Two new tools and a set of glue scripts, plus special paths for special data:

- **Docling** (MIT) is the one converter for nearly every document type, scans included.
- **Data-Juicer** (Apache-2.0) is the one pipeline: cleaning, redaction, filters, near-duplicate removal,
  chunking, Q&A generation and judging through Ollama.
- **Glue scripts** of a few hundred lines collect everything into one JSONL with metadata, flag markings,
  check quotes, split by document and assemble the training formats.
- **Special paths:**
  - PCB files: `kicad-cli` exports, or CAD exports by the PCB team;
  - git history: `gitleaks`;
  - generated VHDL: GHDL;
  - Visio: PDF export;
  - requirements: CSV export instead of ReqIF.

Loaf has none of these stages yet. [Chosen toolset](#62-chosen-toolset-one-converter-one-pipeline) ·
[Step-by-step to-do](llm-research-todo.md)

**Verdict on the hypothesis "CPT for understanding, knowledge base for facts".**

- *Confirmed:* facts belong in retrieval. Models learn new facts from training slowly, hallucinate more
  afterwards, and lose exact IDs and numbers.
- *Corrected:* CPT gives domain fluency more than understanding: vocabulary, conventions, code idioms. It
  adds little on top of good retrieval in published numbers (+2.3 points in EntiGraph).
- *Cheaper levers come first:* a domain-tuned retriever, and SFT that teaches the model to read retrieved
  context (RAFT).

**Recommendation.**

1. Build a retrieval baseline with an expert evaluation set first.
2. Then RAFT-style SFT.
3. Then a CPT pilot on a small model.
4. Decide on a 7–8B CPT on an 80 GB GPU server only if the pilot measurably beats retrieval plus SFT.

[Staged plan](#13-staged-plan) · [Step-by-step to-do](llm-research-todo.md)

## 2. Starting point

What loaf offers today and what binds every option below:

- **Training.** The MS-SWIFT 4.6.2 web UI trains LoRA and full-parameter checkpoints on JSONL files that
  `[research.ui] data_dir` provides read-only at `/data`. Its training tab offers the train stages `pt` and `sft` (default `sft`)
  and the task types `causal_lm`, `seq_cls` and `embedding`. Options without a field, such as `loss_scale`,
  `packing`, `streaming` and `truncation_strategy`, go into "Other params" [L]. `loaf research export` merges a
  checkpoint whose base model is `/models/NAME`, converts it to GGUF and registers it in Ollama.
  `loaf research measure` scores the served model with EvalScope `general_qa` (BLEU, Rouge) or
  `general_mcq` (accuracy). [Research guide](../research.md)
- **Worker image.** `loaf/swift` (`swift_mode = cuda`) carries MS-SWIFT, PEFT, Transformers 5.22.2 and
  vLLM 0.34.0. It has no bitsandbytes, DeepSpeed or flash-attn [L]. QLoRA therefore cannot run in it today,
  although the planned `knowledge-adaptation` recipe is "SFT + QLoRA"
  ([to-do P2.3](../proposals/llm-research-todo.md#p23--research-recipe-catalog-and-no-code-usability)).
- **Chat.** Ollama 0.40.18 is the only model server for Open WebUI (NET-2). Open WebUI is
  `v0.13.4-slim`. [Open WebUI image](../open-webui.md#select-the-webui-image)
- **Tools.** MCPO runs pinned npm and Python MCP servers without access to host data. Open Terminal gives
  each chat a container with the account's own folders; the only shared host folder it mounts is the APT
  repository, read-only.
  [MCPO](../mcpo.md) · [Terminal server](../terminal-server.md)
- **Hardware.** The author's GPU host has an RTX 4070 Ti SUPER (16 GB). The first reference model is
  Qwen2.5-0.5B-Instruct.
- **Binding requirements.** These hold for every option:

  | ID | Requirement |
  | --- | --- |
  | SYS-1 | Offline after preparation |
  | SYS-2 | Data stays local |
  | SYS-7 | Integration, not reimplementation |
  | RES-2 | MS-SWIFT owns training |
  | REL-3, D1 | Training data only from the dataset folder; no chats without consent |
  | GEN-5 | No patching of upstream images without approval |

## 3. The hypothesis against published evidence

| Source | Setting | Finding | Meaning here |
| --- | --- | --- | --- |
| ChipNeMo, NVIDIA 2023 [P] | LLaMA2 7/13/70B, 24.1B-token blend (about 9 % public), 128 A100 | DAPT cost 2,620 A100 hours for 7B and 20,500 for 70B, under 1.5 % of the pre-training cost. DAPT on the chat model damaged alignment, so DAPT ran on the base model followed by SFT (1.4k expert plus 128k general examples). LoRA CPT scored 49.0–49.6 against 57.7 for full CPT. A retriever tuned on 3k generated samples gained about 30 % hit rate. Tokenizer extension gave 1.6–3.3 % fewer tokens and no accuracy change | CPT works with billions of tokens in a domain the model never saw; retriever tuning is cheap and strong |
| IBM, extended pre-training on in-house VHDL, 2025 [A] | Code explanation | Expert-rated quality 43 % (base), 69 % (CPT), 71 % (CPT and instruction tuning) | The closest precedent for VHDL: CPT helps for proprietary HDL |
| Ovadia et al. 2023 [P] | 7B models, current-events QA | Mistral-7B: base 0.481, fine-tuning 0.504, fine-tuning on 10 paraphrases 0.588, RAG 0.875, fine-tuning and RAG 0.830 | For facts, training on raw text loses to retrieval |
| Gekhman et al. 2024 [P] | PaLM 2-S, closed-book QA | Unknown facts are fitted slowly; once fitted they raise hallucination linearly | Never teach new facts as closed-book Q&A without care |
| Allen-Zhu & Li, Physics of LMs 3.1/3.3 [P] | Synthetic biographies | Knowledge is extractable only with paraphrase diversity in pre-training. Capacity is about 2 bits per parameter at about 1,000 exposures per fact, 1 bit at 100 | One pass over the documents does not make a model recall them |
| EntiGraph, Yang et al. 2024 [P] | 1.3M source tokens grown to 455M synthetic tokens, Llama 3 8B | Closed-book 39.5 → 56.2 %; plain CPT on the raw text scored below the base model; with RAG 62.6 against 60.4 % for base plus RAG | Small corpora need augmentation; CPT adds little on top of RAG |
| RAFT, Zhang et al. 2024 [P] | Llama2-7B | SFT with the golden document plus distractors and answers that quote the source: HotpotQA 35.3 against 4.4 for domain fine-tuning plus RAG | SFT should teach reading retrieved context |
| AdaptLLM 2023 [P] | 1.2–16.7B tokens CPT, LLaMA-7B | Raw CPT hurt prompting; appending reading-comprehension tasks to the text restored it | Turn raw text into tasks |
| Biderman et al. 2024 [P] | Llama-2-7B, 20B-token CPT | LoRA learns less and forgets less than full training | Full training for CPT, LoRA for SFT |
| Ibrahim et al. 2024 [P] | 405M–10B parameters, hundreds of billions of tokens | Re-warm and re-decay the learning rate; replay 5 % (weak shift) to 25 % (strong shift) | Mix general data back in |
| Yang et al. 2024, instruction residual [P] | Llama-3-8B, news CPT | CPT of the instruct model lost up to about 10 IFEval points; base CPT plus (instruct − base) restored chat without SFT | CPT the base model and merge back |
| Industrial systems-engineering studies 2025–2026 [A] | Automotive requirements, traceability, HIL test, rail, space | All used RAG, hybrid retrieval and partly fine-tuned embeddings; none used CPT. Automotive requirements: MRR 0.847 | The field puts life-cycle documents into retrieval |
| VHDL-RepoBench 2026 [A] | Repository-level VHDL | Best model 19.8 % pass@1 at repository level against 41.3 % for single modules | Cross-file context is the bottleneck: retrieval and agentic search matter |
| PCB studies 2026 (PCB-QA, PCBSchemaGen, DeepPCB) [A] | KiCad, datasheets | Text representation and tool use decide; 97 % of layouts were DRC-clean, only 31 % met all engineering criteria | Convert PCB data before any training; check results with tools |

**Verdict.** The hypothesis holds in direction, with three corrections.

1. **Facts from retrieval: confirmed.** Requirement IDs, versions, signal and pin names and parameter values are
   the worst case for weights. Even after paraphrase-heavy training, closed-book recall stays below retrieval.
2. **"Understanding" from CPT: only partly.** CPT shifts vocabulary, style, conventions and code idioms, which
   helps most where the base model knows nothing: in-house frameworks, VHDL libraries, house document
   structure. Reasoning about a concrete system still needs the facts in the context.
3. **Pre-training alone is not enough.** Raw-text CPT on an instruct model, without replay or augmentation,
   degrades the chat model (ChipNeMo, AdaptLLM, Yang). Pre-training from scratch is out of reach:
   BloombergGPT trained 50B parameters on 569B tokens.

The strongest levers per GPU hour are a domain-tuned retriever (ChipNeMo, HIL-GPT) and SFT that teaches how
to use retrieved documents (RAFT).

## 4. Which part of the knowledge base goes where

| Content | CPT corpus | SFT tasks | Knowledge base (vector + BM25) | Exact or structured tool |
| --- | --- | --- | --- | --- |
| Requirement text | Yes, as prose | Q&A with citation; requirement → test case; requirement review | Yes | Requirement ID, attributes, status, trace links from the ReqIF export |
| Design descriptions, architecture, interface prose | Yes | Explanation, Q&A | Yes | — |
| Interface tables, register maps, pin-outs, parameter lists | Little value | Only with the lookup in the prompt | Partly: tables chunk badly | Yes: the hard facts |
| Test specifications and procedures | Yes | Test steps from requirements, using real trace pairs | Yes | Test ID ↔ requirement |
| Test reports and results | Little (repetitive) | — | Yes, current baseline | Result and status per baseline |
| Change requests, problem reports, reviews | Yes (cause and fix patterns) | Report → analysis (ChipNeMo used 648 such examples) | Yes | Ticket ID lookup |
| Software repositories | Yes, repository-level with path headers | Explanation, docstrings, commit → diff, tests checked by execution | Weak | grep, read, symbols through `kb_exec`, a terminal or MCP |
| VHDL | Yes: public corpora hold little VHDL (8.6k usable entries, 48 MB in hdl2v) | Specification → entity, testbench, explanation, checked with GHDL | Weak | Entity, port and signal search |
| Build and constraint files (TCL, XDC, SDC), scripts | Yes | Few | No | grep |
| PCB (KiCad, Altium) | Raw files no; netlist and BOM text maybe | Q&A computed from netlists (exact answers) | BOM and notes | Netlist and BOM tables |
| Third-party datasheets and standards | Check the licence | — | Yes | — |
| Glossary, acronyms | Yes | Yes | Yes | Also in the system prompt |
| Images, scans, waveforms, Gerbers, binary EDA databases | No | No | Only after OCR or description | No |

Access rights cut across this table: content that not every user of the model may see never goes into
shared weights ([§11.1](#111-need-to-know-memorisation-and-classification)).

Group grants and MCPO tables rely on open items [P0.3](../proposals/llm-research-todo.md#p03--prove-the-privacy-boundary) and [P0.4](../proposals/llm-research-todo.md#p04--organizational-groups-and-resource-acls) of the research to-do: until they are qualified, MCPO tables hold only data every reader may see, and sharing stays disabled.

## 5. Continued pre-training

### 5.1 When it pays off

| Condition | Reason |
| --- | --- |
| The material is non-public and new to the base model: in-house frameworks and coding rules, VHDL libraries, house document structure | ChipNeMo and IBM gained where base models scored near zero |
| The corpus holds tens of millions of tokens or more, or is rephrased up to that size | Raw CPT on 1.3M tokens scored below the base model (EntiGraph) |
| The use needs fluency that retrieval cannot provide: in-house API completion, writing in the house style, reading in-house VHDL idioms | Facts alone are served better by retrieval (§3) |
| The model family publishes base and instruct checkpoints of the same version | CPT runs on the base model; the instruction residual needs both |
| The compute of [§5.3](#53-compute-and-memory) is available | Otherwise the run takes weeks on the 16 GB card |

If the goal is only to look up facts, skip CPT.

### 5.2 Recipe from the sources

1. **Base model.** Train the base checkpoint, never the instruct one (ChipNeMo, Yang).
2. **Mix.** Use 75–95 % domain data and 5–25 % general text and code as replay (Ibrahim; ChipNeMo used
   about 9 %). Start at about 10 %. Replay corpora come in licensed slices ([§6.5](#65-replay-data)).
3. **Augmentation for small corpora.** Generate paraphrases (10 per chunk helped in Ovadia) and
   entity-relation rewrites (EntiGraph). Append reading-comprehension tasks to each text (AdaptLLM).
   Augmentoolkit packages this.
4. **Schedule.** Use a low learning rate with warm-up and decay; ChipNeMo used 5e-6 for full training. Run
   about one epoch on large corpora and few epochs on small ones. Watch held-out perplexity and a general
   regression set.
5. **Tuning type.** Prefer full parameters. With LoRA:
   - use all linear modules and a high rank (Biderman: 256, alpha = 2·rank);
   - train `embed_tokens` and `lm_head` with a learning rate 2–10× smaller (Unsloth CPT guide).
6. **Restore chat.** Either merge with the original instruct model (instruction residual: CPT base +
   (instruct − base), or a TIES merge), or run SFT. Then run RAFT-style SFT (§7).
7. **Keep the tokenizer.** ChipNeMo's 9k added tokens saved only 1.6–3.3 % of tokens.
8. **Code ordering.** Concatenate files per repository with path headers, in dependency order
   ([§6.4](#64-code-vhdl-and-pcb)).

### 5.3 Compute and memory

Training FLOPs ≈ 6 × parameters × tokens [E]. Effective throughput is estimated as follows:

| GPU | Effective throughput | Basis |
| --- | --- | --- |
| RTX 4070 Ti SUPER | 10–25 TFLOPS | [E], unmeasured |
| A100 | about 107 TFLOPS | Implied by ChipNeMo's 2,620 hours for 24.1B tokens on a 7B model |
| H100 | about 300 TFLOPS | [E], 30 % of peak |

| Model | Tokens | RTX 4070 Ti SUPER 16 GB | 1× A100 80 GB | 1× H100 80 GB |
| --- | --- | --- | --- | --- |
| 0.5B | 100M | 3–8 h (full) | 1 h | 0.3 h |
| 1.5B | 300M | 1.3–3 days (LoRA) | 7 h | 2.5 h |
| 4B | 300M | 3–8 days (LoRA) | 19 h | 7 h |
| 8B | 300M | 7–17 days (QLoRA, slower still) | 1.5 GPU-days\* | 13 GPU-hours\* |
| 8B | 1B | 3–8 weeks | 5 GPU-days\* | 2 GPU-days\* |

\* Full training of 8B needs about 130 GB for weights, gradients and AdamW, so 2–4 GPUs with ZeRO-3 or
optimizer offload (DeepSpeed is not in the worker today [L]). Starred figures are GPU time summed over the GPUs, not wall-clock time.

On 16 GB [E], the size limits per tuning type are:

| Tuning type | Largest model on 16 GB | Condition |
| --- | --- | --- |
| Full training | About 0.5–1B | Gradient checkpointing |
| LoRA on bf16 weights | About 4B | — |
| QLoRA | About 8–14B at short context | Needs bitsandbytes in the worker |

Augmentation multiplies the tokens: EntiGraph went from 1.3M to 455M.

**Corpus size.** Measured with the Qwen2.5 tokenizer [L]:

| Content | Bytes per token | Tokens |
| --- | --- | --- |
| Code | 4.4 | About 10,000 per 1,000 lines |
| Markdown prose | 4.0 | About 600–1,000 per page |
| KiCad schematic | 1.9 | — |
| KiCad PCB | 1.4 | One 643 KB demo board = about 450k tokens |

Example [E]: 10,000 documents of 40 pages are about 300M tokens; 5M lines of code about 50M; 500k lines of
VHDL about 5M. Convert a sample and count with the chosen tokenizer before planning.

### 5.4 In MS-SWIFT 4.6.2 and loaf

| Topic | Finding |
| --- | --- |
| Command | `swift pt` is `swift sft` with `use_chat_template = False` and `loss_scale = 'all'` (`arguments/pretrain_args.py`) [L]. Megatron-SWIFT `megatron pt` exists for multi-GPU runs [P] |
| Data | JSONL with `{"messages": [{"role": "assistant", "content": "..."}]}` [P], or `{"text": "..."}`, which the preprocessor maps to the response [P, from source; not run]. Plain `.txt` loads one line per sample and does not suit multi-line documents |
| Long documents | The default `--truncation_strategy delete` drops over-long samples without notice. `split` cuts them into `max_length` pieces (text only) [P] |
| Packing | `--packing true` (bin-packing, padding-free) [P]. The upstream example drops it without flash-attn, which the worker lacks [L] |
| Large corpora | `--streaming true` needs `--max_steps` [P] |
| Replay mix | Several `--dataset` entries, with `--interleave_prob` when streaming [P] |
| Web UI | The training tab has a Train Stage dropdown with `pt` and `sft` (default `sft`; `swift/ui/llm_train/llm_train.py:253`) and a `use_chat_template` checkbox [L]. It has no fields for `loss_scale`, `packing`, `streaming` or `truncation_strategy`; these go into "Other params" (`more_params`) [L]. CPT therefore runs from the UI: Train Stage `pt`, checkbox off, `--loss_scale all --truncation_strategy split` in Other params. The end-to-end run is untested [E] |
| Fill-in-the-middle | No option; it would have to be written into the text with the base model's sentinel tokens [P, unverified] |
| Export of a CPT checkpoint | `loaf research export` accepts full-parameter checkpoints whose base is `/models/NAME` |
| Chaining CPT → merge → SFT → export | Not possible today. A SFT run on a CPT checkpoint, or on a merged model, has a base outside `/models/NAME`, which export refuses (EXP-2). The CPT result would first have to become a research model: copied out of the training volume and registered with `loaf model import`. [§12](#12-gaps-in-loaf-and-decisions-for-the-author) |
| Merge tooling | MergeKit is planned only for P4.3. MS-SWIFT merges LoRA adapters, not models |

## 6. Turning raw files into training data

### 6.1 Pipeline

```mermaid
flowchart LR
  RAW[Raw files] --> INV[Inventory: hash, path, owner, licence, access group, baseline]
  INV --> SCAN[Scan: markings, secrets, personal data]
  SCAN -->|cleared| CONV[Convert to Markdown or text]
  SCAN -->|flagged| QUAR[Quarantine: human decision]
  CONV --> CLEAN[Clean, filter, near-dedup]
  CLEAN --> SPLIT[Split by document: train / eval]
  SPLIT --> CPT[CPT corpus: repository-ordered code, documents, rephrasings, replay]
  SPLIT --> SFT[SFT generation, §7]
  SPLIT --> KB[Knowledge bases and tables, §8]
  CPT --> FMT[MS-SWIFT JSONL and manifest]
```

What each stage must add:

1. **Inventory and manifest.** Record per file the SHA-256, path, size, source repository and revision,
   baseline, licence or ownership, and access group. Record per derived record the converter, its version and
   the filter result. Wrap the result in a dataset card. This continues loaf's provenance rule (SYS-3)
   through to the data.
2. **Scan before anything else.**
   - Secrets with gitleaks, including git history.
   - Personal data with Presidio for prose. StarPII for code has restrictive terms: use it only for removal
     and never redistribute it.
   - Classification and export-control markings in body text, headers, footers and metadata (for example
     "VS-NfD", "ITAR", "EAR99", "CUI", "Proprietary"). No FOSS tool does this; it is a short in-house regex
     scan.
   - Flagged files go to quarantine for a human decision.
3. **Conversion** ([§6.2](#62-chosen-toolset-one-converter-one-pipeline)). Diagrams in PDFs become a caption or nothing:
   a known loss. Requirement databases need their own converter: ReqIF through the `reqif` library, SysML v2
   as text, DOORS through ReqIF or CSV. Each requirement becomes one record with ID, text, attributes and
   links.
4. **Cleaning.**
   - Remove headers and footers, tables of contents and revision boilerplate.
   - Normalise whitespace.
   - Apply length and symbol-ratio rules. Rule-based filters are safer than web-trained quality classifiers,
     whose value on engineering text is unverified.
   - Near-dedup with MinHash (5-grams, Jaccard 0.7 as in The Stack v2). Document families with many
     revisions are near-duplicates by nature: keep the released baseline.
5. **Split by document** into train, validation and held-out sets, frozen by digest, before any generation, so
   that evaluation questions never come from training sources.
6. **Format.** Write JSONL for `swift pt`. Put a header line with document ID, title, revision and section
   path before each document: a domain prefix also helps knowledge capacity (Physics of LMs 3.3).

### 6.2 Chosen toolset: one converter, one pipeline

The pilot needs two new tools. Special data gets its own path. The executing steps are in the
[to-do](llm-research-todo.md#toolset-one-converter-one-pipeline-special-cases-apart).

| Tool | Covers | Limits found |
| --- | --- | --- |
| Docling 2.159, with LibreOffice in its container | DOCX/XLSX/PPTX; legacy DOC/XLS/PPT/RTF through LibreOffice; ODF with the `format-opendocument` extra; PDF with OCR of scans; images, HTML, Markdown, CSV, AsciiDoc, LaTeX, EPUB, e-mail. Output: Markdown, lossless JSON, chunks with heading paths [P] | No Visio, no generic XML (ReqIF), no source code. Tables spanning pages come out split. Diagrams stay pictures unless a local vision model describes them. Very large PDFs grow in memory, so split them. Speed: 3.1 s per page on 8 x86 vCPUs with OCR and tables; 4.2 pages/s on an RTX 5070 without OCR [P]. No RTX 5070 OCR rate is published; a GPU OCR rate is [E] until measured |
| Data-Juicer 1.6.4 | Loads JSONL. Cleaning, regex redaction (`pii_redaction_mapper`, beta), filters, MinHash dedup, `text_chunk_mapper`. `generate_qa_from_text_mapper` and LLM filters against an OpenAI-compatible endpoint (`OPENAI_BASE_URL` set to Ollama). Custom operators in Python. JSONL export with `query`/`response`, which MS-SWIFT accepts [P] | Reads only one file type per folder and does not know `.vhd`, `.v`, `.sv`, `.tcl` or `.xdc`. No detection of personal names. `flagged_words_filter` matches single words only. Downloads assets and installs packages at first use unless they are staged beforehand. Its `dill`/`multiprocess` pins conflict with `loaf/swift`. The official image is 17 GB, so it needs a slim own image [P] |
| Glue scripts | Collect everything into one JSONL with metadata, which avoids both Data-Juicer limits; marking flagger and quote check as custom operators; split by document; RAFT assembly; repository order; PCB summaries | Own code, a few hundred lines |

Special paths:

| Data | Handling |
| --- | --- |
| KiCad | `kicad-cli` |
| Altium | Netlist and BOM exports by the PCB team |
| Git repositories | `gitleaks` |
| Generated VHDL | GHDL |
| Visio | PDF export by the owner |
| Requirements | CSV/XLSX export instead of ReqIF |

ms-swift 4.6.2 neither ships nor mentions Data-Juicer [L].

### 6.3 Tools compared

The comparison behind §6.2. Rows other than Docling, Data-Juicer, gitleaks and `kicad-cli` are fallbacks.

| Tool | Purpose | Licence | Offline and hardware | Assessment |
| --- | --- | --- | --- | --- |
| [Docling](https://github.com/docling-project/docling) 2.159 | PDF, DOCX, PPTX, XLSX, HTML and more → Markdown or lossless JSON, with tables, OCR and formulas | MIT (models carry their own licences; Granite-Docling is Apache-2.0) | `docling-tools models download` prefetches the models; `DOCLING_ARTIFACTS_PATH`; CPU works | Chosen converter (§6.2) |
| docling-serve 1.43 | REST container around Docling; an Open WebUI extraction engine | MIT | `-cpu` image 4.4 GB; models for layout, tables, picture classes and OCR built in; no LibreOffice [P] | Needed only for files uploaded in chats; not for converted Markdown |
| pandoc | DOCX, ODT, HTML, LaTeX → Markdown | GPL-2.0+ (output is unaffected) | Single binary | Exact for Word tables |
| Apache Tika 3.4 | Text from about 1,000 formats | Apache-2.0 | Java server, no models; use ≥ 3.4.0 or 4.2.0 after the December 2026 advisory | Plain text only; an Open WebUI engine |
| MarkItDown 0.1 | Office/PDF → Markdown | MIT | Offline without the OCR and LLM plug-ins | Simple, lower fidelity |
| olmOCR, PaddleOCR-VL | Scans and old documents | Apache-2.0 code | GPU (olmOCR: ≥ 12 GB) | Only for scans |
| Marker 2.2 | PDF → Markdown | Code Apache-2.0; **model weights under a modified Open Rail-M licence**, paid above 5M USD revenue | `--use_llm` defaults to a cloud model | Licence blocker for company use |
| MinerU 4.4 | PDF → Markdown | Custom "MinerU Open Source License" (not OSI) | GPU for the full mode | Licence review needed |
| Nougat | Scientific PDF | CC-BY-NC weights, unmaintained since 2023 | — | Avoid |
| [DataTrove](https://github.com/huggingface/datatrove) 0.11 | Readers, filters, MinHash, tokenisation on one machine | Apache-2.0 | `LocalPipelineExecutor`; stage fastText models | Best single-node pipeline |
| [Data-Juicer](https://github.com/datajuicer/data-juicer) 1.6 | 200+ operators, dedup, LLM operators | Apache-2.0 | One node or Ray | Chosen pipeline (§6.2) |
| NeMo Curator 1.4 | GPU-scale curation | Apache-2.0 | RAPIDS, CUDA 13, about 16 GB GPU memory | Too heavy for this corpus size |
| datasketch 2.0 | MinHash primitive | MIT | Pure Python | If only dedup is needed |
| gitleaks 8.x | Secrets in files and history | MIT | Static binary | Use |
| Presidio 2.2 | Personal data in prose | MIT | Stage a spaCy model wheel | Use |
| TruffleHog | Secret scanning | AGPL-3.0; verification calls remote services | — | Avoid in redistributed tooling |
| ScanCode 33 | Licence detection per file | — | Offline | For third-party code in repositories |
| [`kicad-cli`](https://docs.kicad.org/10.0/en/cli/cli.html) (KiCad 10) | Netlist (several formats), BOM as CSV, ERC and DRC as JSON | GPL (tool only) | Headless operation unverified | The PCB path; Altium via KiCad import (fidelity unverified) |
| `reqif` 0.1, StrictDoc 0.33 | ReqIF parsing and export | Apache-2.0 | Pure Python | Test with a real DOORS export first |
| tree-sitter-vhdl 2.1 | Entities and architectures | MIT | Pure Python wheel | Community grammar, "simplified" |

### 6.4 Code, VHDL and PCB

- **Published code pipelines.** StarCoder2/The Stack v2 and DeepSeek-Coder, reusable here:
  - one sample per repository;
  - files in dependency order (a topological sort over `import`/`include`/`use`), each with a path header;
  - near-dedup per file and per repository;
  - drop generated files, files with lines over 1,000 characters or under 25 % alphabetic, long
    base64/hex runs, and very large data files;
  - drop `vendor/`, `third_party/`, build output and lock files;
  - fill-in-the-middle at a rate of 0.5 for code completion.
- **VHDL.** Keep testbenches, tagged by path. Order packages before the entities that use them. Use the
  constraint and build scripts as context.
- **PCB.** Raw `.kicad_pcb` files cost about 3× as many tokens per byte as code and carry coordinates of
  little value. Removing `uuid` entries saves only 14–16 %. Export instead:
  - the netlist;
  - the BOM;
  - ERC and DRC reports;
  - a per-sheet text summary (component, value, nets).
  Netlists also give exact Q&A ("what connects to U3 pin 5") for SFT and for a lookup tool. Never train on
  Gerbers.
- **Licences inside repositories.** Third-party and contractor code needs a policy: keep, drop or mark. The
  Stack v2 kept only permissive and unlicensed files; for an internal corpus this is an author decision.

### 6.5 Replay data

| Corpus | Licence | Size | Use |
| --- | --- | --- | --- |
| [FineWeb-Edu](https://huggingface.co/datasets/HuggingFaceFW/fineweb-edu) | ODC-By | Subsets of 10B, 100B, 350B tokens | General English text replay; a slice of a few hundred million tokens suffices |
| [StarCoderData](https://huggingface.co/datasets/bigcode/starcoderdata) | Gated; every file keeps its own licence | 783 GB, about 250B tokens | Code replay; take a language slice |
| DCLM-baseline | CC-BY-4.0; the card restricts it to research | 4T tokens | Avoid for company use |
| The Stack v2 | Gated; bulk access through Software Heritage | 67.5 TB | Not practical offline |

Replay slices go through `loaf download`-like pinning (revision and SHA-256) on the connected host. No loaf
command does this for datasets yet.

## 7. Generating SFT data

### 7.1 What SFT should teach

SFT teaches behaviour and task formats, not facts (LIMA: 1k curated examples suffice for behaviour;
Gekhman). For this knowledge base:

| Task | Source of truth | Automatic check |
| --- | --- | --- |
| Grounded answer in RAFT format: question, golden chunk among 3–4 distractors, chain of thought quoting the source, answer with `[DOC-ID §section rev]` | Converted chunks | Quotes are verbatim in the chunk; every ID, number and unit in the answer occurs in the chunk |
| Abstain: question not answered by the given chunks → "not in the provided documents" | Chunks of other documents | Expected refusal |
| Superseded revision: two revisions of one document → answer for the asked baseline | Document history | Answer quotes the right revision |
| Requirement → test case or design section | **Real trace links** from ReqIF or the test management tool | Human pairs, no generation needed |
| Requirement review (ambiguity, testability, house rules) | Expert examples | Expert review |
| Problem report → analysis | Closed reports | Expert review |
| Code ↔ description, code explanation | Repositories (description back-translation, as in CodeV) | Round trip: regenerate the code from the description and compare |
| Commit message ↔ diff | Git history (OctoPack) | Diff applies, builds and tests pass |
| Unit tests for a function | Repositories (SelfCodeAlign) | Tests run in a sandbox |
| VHDL entity from a specification; testbench for an entity | VHDL repositories, specifications | GHDL analyse, elaborate, run, with self-checking asserts. A passing testbench can still be weak: check against the reference design (CodeV-R1) |
| Netlist and BOM questions | `kicad-cli` exports | Answer computed by a parser |
| Glossary, house style | Expert lists and templates | Expert review |

Keep the golden chunk in a share P of the examples; the best P depends on the dataset (40 %, 60 % or 100 % in
RAFT §4.4); start with about 80 % and tune it on the validation split.

### 7.2 Generation pipeline

1. Chunk converted documents along headings. Carry the document ID, revision and section path in every chunk.
2. Generate per task template with a local teacher model, few-shot from the expert seeds, with the glossary in
   the prompt.
3. Apply the mechanical checks of §7.1, then an LLM judge of another model family for faithfulness and
   relevance (judges prefer their own family's output).
4. Remove near-duplicates (MinHash) and decontaminate against the evaluation set with embeddings and an LLM
   check. n-gram filters miss rephrased items.
5. Human review: 100–300 samples per template and document type, with a go/no-go accuracy threshold before
   scaling. Repeat after every prompt change. This is a judgement; no published rate was found.
6. Mix with general instruction data so that the model keeps its chat ability. ChipNeMo mixed 1.4k domain
   examples into 128k general ones and saw overfitting above one epoch of domain data.
7. Write MS-SWIFT JSONL:
   - `messages` for SFT;
   - `rejected_response` for DPO;
   - Alpaca, ShareGPT and `query`/`response` are converted automatically [P].

### 7.3 Frameworks

| Framework | Purpose | Licence | Local endpoint | Status (2026-12) |
| --- | --- | --- | --- | --- |
| [sdg_hub](https://github.com/Red-Hat-AI-Innovation-Team/sdg_hub) 0.9 | YAML flows: document → summaries or atomic facts → questions → answers → faithfulness check; RAG-evaluation flows | Apache-2.0 | vLLM or any OpenAI-compatible endpoint (LiteLLM) | Active; successor of the archived InstructLab SDG |
| [synthetic-data-kit](https://github.com/meta-llama/synthetic-data-kit) | CLI ingest → create (QA, CoT, summary) → curate (judge) → save as OpenAI chat | MIT | vLLM or an OpenAI-style `api_base` | Stable, slow-moving |
| [Augmentoolkit](https://github.com/e-p-armstrong/augmentoolkit) 3.0 | Documents → factual SFT and CPT data with variation, RAG data | MIT | Fully local option (vLLM) | One maintainer; check its formats |
| distilabel 1.5 | General pipelines: Self-Instruct, Evol, Magpie, judges, preferences | Apache-2.0 | Ollama, vLLM, OpenAI client | Community maintenance, low activity |
| NeMo Data Designer 1.2 | Declarative columns, validators, judges | Apache-2.0 | vLLM; Ollama not confirmed | Active |
| Data-Juicer 1.6 | LLM mapper operators beside curation | Apache-2.0 | OpenAI-compatible | Active |
| Easy Dataset 1.7 | GUI: chunking, question trees, QA | **AGPL-3.0** | Ollama, OpenAI-compatible | Popular; AGPL matters when offered as a service |
| Kiln 1.3 | GUI: synthetic data, evals, fine-tuning | Libraries MIT; **desktop app under an EULA** | Ollama | Not FOSS as a whole |
| Argilla 2.8, Label Studio 1.23 | Human review and annotation | Apache-2.0 | Self-hosted | Argilla is in maintenance mode; Label Studio is active |
| RAGAS 0.4, DeepEval 4.x | Evaluation test-set generation and RAG metrics | Apache-2.0 | Local judge possible; malformed JSON from small judges is the common failure | Use for the evaluation set, not for SFT |
| InstructLab | Taxonomy and SDG | Apache-2.0 | — | **Archived 2026-03**; use sdg_hub |

Recommendation: Data-Juicer generates and judges the document Q&A, so no second pipeline tool is needed
(§6.2). Its operators are `text_chunk_mapper`, `generate_qa_from_text_mapper`, `llm_condition_filter` and
`llm_quality_score_filter`, run against Ollama. It has no RAFT or distractor operator. Glue scripts therefore
cover:

- the RAFT assembly;
- the quote check;
- the trace pairs;
- the VHDL and netlist tasks.

sdg_hub, synthetic-data-kit and Augmentoolkit remain fallbacks. Augmentoolkit is the only one that also
writes CPT data.

### 7.4 Teacher models

The teacher bounds the data quality. Teachers with permissive licences:

| Model | Licence | Fits |
| --- | --- | --- |
| Qwen3.5 9B / 27B / 35B-A3B / 122B-A10B | Apache-2.0 | 9B on 16 GB at 4-bit; 27B and 35B-A3B on 24 GB; 122B on 80 GB |
| Gemma 4 12B / 26B-A4B / 31B (256k context from 12B) | Apache-2.0 (Gemma 3 was not) | 12B (int4) on 16 GB; 31B on 24 GB |
| gpt-oss-20b / 120b | Apache-2.0 (read the usage policy too) | 20b in MXFP4 on 16 GB at short context [E]; 120b on 80 GB |
| Granite 4.1 8B / 30B | Apache-2.0 | 8B on 16 GB |
| Llama 3.3 / 4 | Llama licence | Models trained on its outputs and distributed must start their name with "Llama" |
| Qwen3.8-Flash-Next | Qwen Community License | Avoid as a teacher without legal review |

The teacher runs in loaf through Ollama's OpenAI-compatible API, which is already reachable from the
research network, or through vLLM in the CUDA worker, which is faster under concurrency.

**Volume** [E]: 50k Q&A pairs at about 400 output tokens each are 20M output tokens. That takes about 4–11 h
on the 16 GB card with a 9–12B model (to be measured; loaf sets no Ollama parallelism, see
[G10](#12-gaps-in-loaf-and-decisions-for-the-author)), and under an hour on one H100. Reasoning models multiply the output by
3–10. Measure first with `vllm bench serve`.

### 7.5 What experts add by hand

| Item | Amount (judgement) | Why |
| --- | --- | --- |
| Held-out evaluation set, partly written by hand | 200–500 questions, tagged by type ([§10](#10-evaluation-and-acceptance)) | Decides every stage; must not come from generated data |
| Seed Q&A with gold answers per document family | 50–300 | Few-shot examples steer the generators (Self-Instruct: 175 seeds; InstructLab: ≥ 5 per topic) |
| Style and citation guide | 1–2 pages | Answer shape, `[DOC-ID §x rev]`, units, ID conventions; also the system prompt |
| Glossary and acronyms | Complete | Generator prompts, system prompt, knowledge base |
| Unanswerable and superseded-version cases | 50–100 | Teaches abstention and baseline awareness |
| Review of generated samples | 100–300 per template | Go/no-go before scaling |
| Expert demonstrations for review and analysis tasks | 100–1,000 | ChipNeMo's whole domain SFT was 1,430 expert examples |
| Preference pairs (DPO), from reviewed model failures | Later, hundreds | Corrects recurring errors |

## 8. Knowledge bases in Open WebUI

### 8.1 What 0.13.4 slim can and cannot do

| Topic | Finding |
| --- | --- |
| Vector store | `VECTOR_DB` defaults to `pgvector` on slim (`config.py:478`) [L]. The image contains `pgvector` and `rank-bm25`, but no `chromadb`, `sentence-transformers` or `torch` [L]. Loaf's Compose files have no PostgreSQL service, so slim knowledge search needs a new service. `PGVECTOR_DB_URL` must be set: on slim it defaults to `DATABASE_URL`, which is SQLite [L]. `VECTOR_DB`, `PGVECTOR_DB_URL` and `ENABLE_KB_EXEC` are environment-only and need a Compose override, because loaf's compose.yml has a fixed Open WebUI environment (an author decision under G5, SYS-4). The other settings in this document can be entered in the admin UI; which of them persist there is to be confirmed on 0.13.4 [E] |
| Embeddings | Slim refuses the local engine; it needs `ollama`, `openai` or `azure_openai` (`routers/retrieval.py:516`) [L]. Ollama is called at `/api/embed`. `RAG_EMBEDDING_BATCH_SIZE` defaults to 1 (slow ingestion) [P] |
| Reranking | Slim needs an external reranker or none (`routers/retrieval.py:997`) [L]. Ollama has no rerank API; the PR is open and unmerged [P]. A reranker means the full image's local CrossEncoder or a second model server speaking `/v1/rerank` (llama.cpp `llama-server`, vLLM) |
| Extraction | Slim reads only text-like files (CSV, HTML, TXT, MD, RST, XML); PDF, DOCX, XLSX and PPTX return 503 without an external extractor [P]. Offline-capable engines: Tika, docling-serve, external, MinerU and PaddleOCR-VL in local mode [P] |
| Source code | 55 known code extensions, but not `.vhd`, `.vhdl`, `.v`, `.sv`, `.tcl`, `.xdc` or `.kicad_*`. These are accepted only when uploaded as `text/*` [P, untested] |
| Chunking | Recursive character splitter with markdown-header splitting; `CHUNK_SIZE` 1024 characters, overlap 100 [P]. The token splitter needs a tiktoken encoding that slim does not cache, so it fails offline [P] |
| Hybrid search | Off by default; BM25 weight 0.5. The generic path builds BM25 over all chunks of a collection per query. pgvector has a native hybrid search (`tsvector 'simple'`) [P]. Whether it splits identifiers such as `REQ-1234` usefully is untested |
| Full-context mode | `RAG_FULL_CONTEXT`; files under `RAG_FULL_TEXT_CHAR_THRESHOLD` (50,000 characters) are injected whole [P] |
| Agentic knowledge tools | With native tool calling, models get `list_knowledge_bases`, `search_knowledge_bases`, `query_knowledge_files` (semantic), `grep_knowledge_files` (exact or RE2 regex with line numbers), `search_knowledge_files` (file names) and `view_knowledge_file` [P]. `ENABLE_KB_EXEC=true` replaces them with a shell-like `kb_exec` (`ls`, `tree`, `cat`, `sed -n`, `grep`, `find`, `wc`, pipes) over the stored text, limited to 200 files per unscoped grep (`KB_EXEC_MAX_GREP_FILES`) [L]. Knowledge bases have directories, so a repository keeps its layout. These tools need a model that calls tools reliably |
| Access control | Read or write grants per knowledge base, for users or groups. Nothing per file or directory [P] |
| Bulk ingestion | `POST /api/v1/files/`, `/knowledge/{id}/files/batch/add` and a SHA-256 `sync/diff` [P]. `oikb` (MIT) syncs a folder through it; offline use is untested |
| Scale | The documentation warns that browser directory sync is slow for thousands of files. Users report Qdrant crashes at a few thousand files and good results with pgvector. No report of 100,000+ documents was found [A] |

### 8.2 Configuration for the life-cycle documents

1. **Extraction:** ingest the Markdown that Docling already converted, scanned and cleared
   ([§6.2](#62-chosen-toolset-one-converter-one-pipeline)). Open WebUI reads text-like files without an
   extractor, and the knowledge base and the training data then share one inventory. docling-serve is
   needed only for PDF and Office files that users upload in chats.
2. **Embeddings:** Qwen3-Embedding 0.6B or 4B through Ollama, as a `models.ini` entry (G5(a); Apache-2.0, 32k context). Set its query
   instruction with `RAG_EMBEDDING_QUERY_PREFIX` and raise `RAG_EMBEDDING_BATCH_SIZE`.
   bge-m3 (MIT, 8k context) is the alternative.
3. **Store:** PostgreSQL with pgvector (HNSW), set through the environment variables `VECTOR_DB` and
   `PGVECTOR_DB_URL` (§8.1). Turn hybrid search on so that IDs and part numbers also match
   lexically.
4. **Chunks:** split along Markdown headings. The document ID, revision and section path go into the chunk
   text, so the model can cite them.
5. **Partitioning:** one knowledge base per access group and per baseline, not one per project. Grants are
   only per knowledge base. Group grants and MCPO tables rely on open items [P0.3](../proposals/llm-research-todo.md#p03--prove-the-privacy-boundary) and [P0.4](../proposals/llm-research-todo.md#p04--organizational-groups-and-resource-acls) of the research to-do: until they are qualified, MCPO tables hold only data every reader may see, and sharing stays disabled.
6. **Reranker:** decide between the full image, no reranker, or a second model server
   ([§12](#12-gaps-in-loaf-and-decisions-for-the-author)).

### 8.3 Code and VHDL lookup

Coding agents moved away from embedding indexes for code:

- Claude Code and Cline use grep and file reads; reasons given are stale indexes and chunks that tear
  definitions apart.
- Sourcegraph Cody replaced embeddings with code search.
- Semantic search still helps for natural-language questions.
- AST-aware chunking with tree-sitter gained 4.3 Recall@5 points (cAST) [A].

Options in loaf:

| Option | Fit | Gap |
| --- | --- | --- |
| Repository files in a knowledge base with directories, searched through `grep_knowledge_files` or `kb_exec` | No new service; works on stored text | VHDL and other unknown extensions need `text/*` uploads; 200-file grep scope |
| Open Terminal with the repositories mounted read-only, using `rg`, `git` and `ctags` | Real tools, current files | No read-only data mount exists today; the tools in the image are unchecked |
| MCPO with `@modelcontextprotocol/server-filesystem --read-only` | Pinned like other MCP tools | MCPO has no data mount today. `mcp-server-git` has write tools and no read-only mode: only a `:ro` mount protects |

### 8.4 Hard facts from structured data

Exact grep, SQL or an ID → artefact table beat embeddings for IDs, versions and values: dense models blur
near-identical identifiers. Build tables from:

- the ReqIF export: requirement, attributes, links;
- test management: test ID, requirement, result per baseline;
- `kicad-cli` netlists and BOMs.

Offer them read-only as an MCP tool through MCPO. Group grants and MCPO tables rely on open items [P0.3](../proposals/llm-research-todo.md#p03--prove-the-privacy-boundary) and [P0.4](../proposals/llm-research-todo.md#p04--organizational-groups-and-resource-acls) of the research to-do: until they are qualified, MCPO tables hold only data every reader may see, and sharing stays disabled. GraphRAG (MIT) and LightRAG (MIT) need many extraction
calls with a model of about 20B parameters or more to be reliable. Try the existing trace links first.

### 8.5 Retriever tuning

ChipNeMo's largest RAG gain came from fine-tuning a small embedding model on 3k generated question–passage
pairs. MS-SWIFT trains embedding models (`--task_type embedding`, InfoNCE with hard negatives; the 4.6.2
training tab lists `embedding` [L]) and rerankers. The training pairs fall out of the SFT generation of §7.

Serving a tuned embedding model needs a GGUF in Ollama. `loaf research export` registers chat models only,
and the conversion path for embedding models is unverified.

## 9. Combined architecture

```mermaid
flowchart LR
  subgraph prep[Data preparation: new]
    RAW[Docs, code, VHDL, PCB] --> PIPE[Inventory, scan, convert, clean, split]
  end
  PIPE --> CPTD[(CPT corpus + replay)]
  PIPE --> GEN[SFT generation with teacher, checks, review] --> SFTD[(SFT set)]
  PIPE --> EVAL[(Held-out evaluation set)]
  PIPE --> KB[(Knowledge bases per access group and baseline)]
  PIPE --> TAB[(Tables: requirements, traces, tests, BOM, netlists)]
  CPTD --> SW[MS-SWIFT: CPT on base, merge, SFT]
  SFTD --> SW
  SW --> EXP[loaf research export → GGUF] --> OLL[Ollama]
  EVAL --> MEAS[Measure: closed book, with retrieval, regression]
  OLL --> MEAS
  KB --> WUI[Open WebUI: hybrid search, knowledge tools]
  TAB --> MCP[MCPO tool, read-only]
  MCP --> WUI
  OLL --> WUI
```

The model learns domain language and how to answer from retrieved sources. The knowledge bases and tables hold
the facts and enforce access per group. Every arrow out of the preparation stage carries the manifest of the
inputs it came from.

## 10. Evaluation and acceptance

- **Freeze first.** Hold out whole documents and repositories before generating anything. Freeze the train,
  validation (checkpoint evaluation during training) and held-out splits by document and digest. Keep a second set
  of new questions about training documents, partly written by experts.
- **Tag each question:** single-fact lookup, numeric or table value, multi-hop across documents, procedure,
  traceability, code or VHDL task, unanswerable, superseded revision.
- **Run every question under the same conditions** (greedy decoding, same quantization):

  | Condition | What it measures |
  | --- | --- |
  | Base model closed-book | Lower bound |
  | Base model with retrieval | The retrieval baseline |
  | SFT model with retrieval | The RAFT effect |
  | CPT + SFT closed-book | What the weights learned |
  | CPT + SFT with retrieval | The combined system |
  | Each candidate on the general regression set | Forgetting (MMLU-Pro is planned in P2.4) |

- **Metrics:**
  - exact match for IDs, numbers and units;
  - recall@k and MRR of retrieval against gold document IDs (no judge needed);
  - faithfulness by a judge of another family, with a hand-graded subset;
  - GHDL pass rates for VHDL and test pass rates for code;
  - rate of correct abstentions.
- **Loaf today:** `loaf research measure` covers the closed-book cells with `general_mcq` (accuracy) and
  `general_qa` (BLEU, Rouge). BLEU and Rouge say little about factual correctness. The cells with retrieval
  run in Open WebUI, outside loaf's measurement. [§12](#12-gaps-in-loaf-and-decisions-for-the-author)
- **Gate for CPT:** CPT + SFT with retrieval must beat SFT with retrieval on held-out reasoning, code and VHDL
  tasks by more than the run-to-run spread, without a general regression. Otherwise keep the smaller path.

## 11. Related topics

### 11.1 Need-to-know, memorisation and classification

- **Weights cannot enforce per-user access.** Training data can be extracted from a model (Carlini et al.
  2021), and no reliable unlearning exists. Train only on what every user of the resulting model may read.
- **A model inherits the most restrictive marking of its training data.** So do its exports: the
  `models-training` archive type carries checkpoints and the MS-SWIFT dataset cache `ui/.cache/`.
- **Restricted documents belong in knowledge bases granted to their group.** One base per access group,
  because grants work per base only.
- **Teacher prompts and generated data carry the marking of their source chunks.** This applies to the
  generated data, the logs and the OpenLIT traces.

### 11.2 Baselines and currency

Documents change per baseline, while weights freeze a snapshot. Therefore:

- index only released baselines, with the revision in every chunk;
- record the baseline in the training manifest;
- add superseded-revision questions to the evaluation set;
- when a CPT model answers from an old revision, retrieval with revision citations must win.

### 11.3 Licences

| Kind | What to watch |
| --- | --- |
| Models | Apache-2.0 families give the fewest obligations. Llama requires the name prefix for derivatives |
| Tools | AGPL: Easy Dataset, TruffleHog. Restricted weights: Marker. Custom: MinerU, Kiln's app. Use-limited: StarPII |
| Datasets | Non-commercial: RTLCoder data (CC BY-NC-SA), jina code embeddings (CC-BY-NC) |
| Corpus content | Third-party code and datasheets inside the corpus |

### 11.4 Long context instead of retrieval

Gemma 4 (12B and up) reads 256k tokens. On 16 GB the KV cache limits practical context to tens of thousands
of tokens. Open WebUI's full-context mode suits small, fixed document sets, such as one interface document
per chat. It does not replace retrieval over a corpus.

### 11.5 Tool-calling models

Agentic lookup (knowledge tools, `kb_exec`, MCP, terminal) needs a model that calls tools reliably. The
default 350M model is a test model. Candidates on 16 GB are the 8–20B Apache-2.0 models of §7.4. A CPT/SFT
model must keep tool calling: add tool-use examples to the SFT mix and test it.

### 11.6 Verifier-based training for VHDL

GHDL (GPL-2.0, 6.1) and Icarus give deterministic rewards. A GRPO run with simulator rewards matches the
planned P3 recipe `engineering-reasoning`. The simulator must run in a sandbox without network, as P2.4
requires.

### 11.7 Choice of model family

Pick one family with all of the following:

- base and instruct checkpoints of the same version;
- Apache-2.0 licence;
- reliable tool calling;
- llama.cpp/GGUF support;
- sizes from about 1B (pilot) to 8–14B (target).

Qwen3.5, Gemma 4 and Granite 4.1 are candidates. Check their base checkpoints and the llama.cpp
converter of the pinned commit before deciding.

### 11.8 Repeated learning

Each new baseline repeats inventory, conversion, generation and evaluation. Reproducibility therefore comes
from the manifests and the frozen evaluation set, not from the model. Retraining on new baselines is a repeated
CPT or SFT cycle that no proposal item covers yet (P4.2 covers per-account opt-in learning from corrections); only
documents, not chats, are the source (REL-3).

## 12. Gaps in loaf and decisions for the author

Each gap is an author decision. Changes to requirements, images or archive types need approval before work
starts.

| # | Gap | Options | Touches |
| --- | --- | --- | --- |
| G1 | No data preparation: conversion, scans, curation, manifests | (a) An optional data-preparation image with Docling and its models, LibreOffice, a slim Data-Juicer in its own environment, the glue scripts and the special tools (`kicad-cli`, gitleaks, GHDL), prepared on the connected host. (b) Leave preparation outside loaf and accept only the finished JSONL in `data_dir` | RES, IMG, BAK; SYS-5 (optional and off by default) |
| G2 | No generation runner for SFT data | (a) Data-Juicer generation recipes in the G1 image against Ollama over `research-llm`, writing to a dataset folder. (b) Outside loaf | RUI-6, REL-3/D1 (output must land in the dataset folder) |
| G3 | The worker cannot run QLoRA, DeepSpeed or packing with flash-attn [L] | Add bitsandbytes, DeepSpeed and flash-attn to the CUDA variants, pinned. Document the CPT settings for the web UI (Train Stage `pt`, flags in "Other params") after testing | RES-4, `knowledge-adaptation` recipe |
| G4 | CPT → merge → SFT → export cannot be chained: export needs the base in `/models/NAME` | (a) A command that promotes a checkpoint or merged folder into the research store with `loaf-model.json`. (b) A manual copy and `loaf model import`. A merge tool (MergeKit or the instruction residual) moves forward from P4.3 | EXP-1/EXP-2, MOD-5 |
| G5 | Knowledge search on slim needs PostgreSQL with pgvector, an extraction service and an embedding model in Ollama; reranking needs a non-Ollama server or the full image | (a) Optional pgvector and docling-serve services with embedding GGUFs in `models.ini`. (b) The full image (Chroma, local extraction and CrossEncoder, larger). (c) Both, with reranking only on the full image | NET-2 (Open WebUI reaches Ollama only; a reranker server violates it unless amended, and the Open WebUI Dockerfile sets `ENABLE_OPENAI_API=false`), MOD-1 (embedding GGUFs), SYS-5, SYS-6, IMG-3, BAK-4/RST-5 (a pgvector volume needs an archive type), WUI-1 (admin-UI settings persist in the `chats` volume) |
| G6 | No read-only data mount for code and document lookup by tools | (a) A read-only mount of `[research.ui] data_dir`-like folders into Open Terminal or MCPO. (b) Ingest repositories into knowledge bases and use `kb_exec`. Group grants and MCPO tables rely on open items [P0.3](../proposals/llm-research-todo.md#p03--prove-the-privacy-boundary) and [P0.4](../proposals/llm-research-todo.md#p04--organizational-groups-and-resource-acls) of the research to-do: until they are qualified, MCPO tables hold only data every reader may see, and sharing stays disabled. | NET/terminal and MCPO requirements, SYS-6, TRM-3 (a shared data mount into terminals crosses it) |
| G7 | Measurement covers only the closed-book model and BLEU/Rouge | Exact-match and abstention scoring; retrieval evaluation (recall@k) from the evaluation set; a RAG run through Open WebUI's API; GHDL fixtures | EXP-7/EXP-8, RES-2 (only `loaf research measure`), P2.4 fixtures |
| G8 | Replay corpora, teacher models and tool models are not pinned or transferred | Pin replay slices and teacher GGUF or safetensors like `models.ini` entries; carry them in an archive type | MOD-2/MOD-3, BAK-4 |
| G9 | Tuned embedding models cannot be served | Verify GGUF conversion of Qwen3-Embedding with the pinned llama.cpp; then export like chat models, hidden from chat | EXP, MOD-1 |
| G10 | SFT generation at scale has no engine: Ollama's parallelism is not configurable in loaf and it shares the chat GPU | (a) An Ollama parallelism setting (`OLLAMA_NUM_PARALLEL`) through CFG-2 and compose. (b) MS-SWIFT's own batch inference (`swift infer --infer_backend vllm`) in a disposable worker with a safetensors teacher from the research store. (c) Outside loaf. The [Luntu evaluation](llm-research-luntu.md#64-generating-sft-data) recommends (b) | CFG-2, OLL-2, RES-3, MOD-1 |

Questions for the author:

1. Is the goal exact fact recall, domain fluency for code and VHDL, or both? Fact recall alone does not need CPT.
2. Is renting or buying an 80 GB GPU acceptable for a 7–8B CPT, or does everything stay on the 16 GB host?
   Renting is limited by SYS-2 (data stays local): only data every reader may see could go to a rented GPU.
3. Slim image with pgvector and docling-serve, or the full image (G5)? Is a reranker server beside Ollama
   acceptable?
4. Does data preparation and SFT generation become part of loaf (G1, G2) or stay outside, with loaf accepting
   only finished datasets?
5. Which policy applies to third-party, contractor and copyleft code in the corpus, and who decides on files
   carrying classification or export-control markings?
6. Which converter licences are acceptable? Docling (MIT) alone, or also Marker's and MinerU's terms?
7. Which model family becomes the reference (base plus instruct, Apache-2.0)?

## 13. Staged plan

The [to-do](llm-research-todo.md) breaks each stage into steps, with the tools, effort, compute and disk per
step.

| Stage | Content | Gate |
| --- | --- | --- |
| 0. Decide and prepare (2–3 weeks) | Decisions 1–7. One pilot project with access groups and baselines. Preparation containers. Experts write the evaluation set (200–500 questions) and seed examples. Choose the model family | Evaluation set frozen; containers run offline |
| 1. Convert and clean (2–3 weeks) | Docling, `kicad-cli` and the requirements export into one corpus file; Data-Juicer cleaning, redaction, marking flags, dedup; quarantine decisions; split by document; token count | Clean corpus with inventory; corpus size known |
| 2. Retrieval baseline | Knowledge bases (pgvector, Qwen3-Embedding via Ollama, hybrid search) from the converted Markdown; code through `kb_exec` or a read-only tool; requirement tables through MCPO; an off-the-shelf 8–14B instruct model | Recall@k and answer accuracy measured. This is the bar for everything after it |
| 3. RAFT-style SFT | Generated, checked and reviewed data (§7); LoRA on the instruct model; export and measurement through Ollama; optional: a tuned embedding model (outside the to-do's effort figures) | Beats stage 2 with retrieval on held-out documents, without a regression |
| 4. CPT pilot | 0.5–1.5B base model, full CPT on in-house code, VHDL and documents with 10 % replay, chat restored, then the stage 3 SFT; optional: also as LoRA at about 4B (outside the to-do's effort figures) | Gain over the same model with stage 3 alone on reasoning, code and VHDL tasks |
| 5. Scale-up (optional) | 7–8B CPT on an 80 GB GPU server (on premises for restricted data), then SFT and export to the 16 GB host as a Q4–Q8 GGUF | Stage 4 showed a gain worth the cost; repeat the stage 4 gate at size |

The pilot takes about 30–45 engineer-days, 16–31 expert-days and about 50–205 GPU hours on the 16 GB card over
about 10–17 weeks (2.5–4 months) [E]. Stages 0–3 are a manual precursor of the planned `knowledge-adaptation` recipe
(SFT + QLoRA). They do not meet the no-code criterion of the P2 gate (P2.3: a researcher must not need to construct
shell commands). Stage 3 uses bf16 LoRA, because QLoRA needs G3. Stage 4 needs a new `domain-pretraining` recipe in the catalog
([to-do P2.3](../proposals/llm-research-todo.md#p23--research-recipe-catalog-and-no-code-usability)).

## 14. Sources

Papers. arXiv IDs from 2026 were read as abstracts only.

- ChipNeMo, [arXiv 2311.00176](https://arxiv.org/abs/2311.00176)
- BloombergGPT, [arXiv 2303.17564](https://arxiv.org/abs/2303.17564)
- Ovadia et al., Fine-Tuning or Retrieval?, [arXiv 2312.05934](https://arxiv.org/abs/2312.05934)
- Gekhman et al., [arXiv 2405.05904](https://arxiv.org/abs/2405.05904)
- Allen-Zhu & Li, Physics of LMs: [3.1](https://arxiv.org/abs/2309.14316), [3.3](https://arxiv.org/abs/2404.05405)
- EntiGraph, [arXiv 2409.07431](https://arxiv.org/abs/2409.07431)
- RAFT, [arXiv 2403.10131](https://arxiv.org/abs/2403.10131)
- AdaptLLM, [arXiv 2309.09530](https://arxiv.org/abs/2309.09530)
- Instruction Pre-Training, [arXiv 2406.14491](https://arxiv.org/abs/2406.14491)
- LoRA Learns Less and Forgets Less, [arXiv 2405.09673](https://arxiv.org/abs/2405.09673)
- Continual pre-training strategies, [arXiv 2403.08763](https://arxiv.org/abs/2403.08763)
- Instruction residual, [arXiv 2410.10739](https://arxiv.org/abs/2410.10739)
- CPT merging on SEC data, [arXiv 2406.14971](https://arxiv.org/abs/2406.14971)
- Small-corpus CPT, [arXiv 2508.06178](https://arxiv.org/abs/2508.06178)
- LIMA, [arXiv 2305.11206](https://arxiv.org/abs/2305.11206)
- AlpaGasus, [arXiv 2307.08701](https://arxiv.org/abs/2307.08701)
- Humpback, [arXiv 2308.06259](https://arxiv.org/abs/2308.06259)
- SelfCodeAlign, [arXiv 2410.24198](https://arxiv.org/abs/2410.24198)
- OctoPack, [arXiv 2308.07124](https://arxiv.org/abs/2308.07124)
- Benchmark contamination by rephrasing, [arXiv 2311.04850](https://arxiv.org/abs/2311.04850)
- Training data extraction (Carlini et al.), [arXiv 2012.07805](https://arxiv.org/abs/2012.07805)
- Docling, [arXiv 2501.17887](https://arxiv.org/abs/2501.17887) (throughput) and [arXiv 2408.09869](https://arxiv.org/abs/2408.09869)
- Code pipelines: StarCoder2, [arXiv 2402.19173](https://arxiv.org/abs/2402.19173); DeepSeek-Coder, [arXiv 2401.14196](https://arxiv.org/abs/2401.14196)
- cAST, [arXiv 2506.15655](https://arxiv.org/abs/2506.15655)
- HDL:
  - VeriGen, [arXiv 2308.00708](https://arxiv.org/abs/2308.00708)
  - RTLCoder, [arXiv 2312.08617](https://arxiv.org/abs/2312.08617)
  - CodeV, [arXiv 2407.10424](https://arxiv.org/abs/2407.10424)
  - CodeV-R1, [arXiv 2505.24183](https://arxiv.org/abs/2505.24183)
  - VHDL-Eval, [arXiv 2406.04379](https://arxiv.org/abs/2406.04379)
  - IBM VHDL extended pre-training, [arXiv 2505.09610](https://arxiv.org/abs/2505.09610)
  - hdl2v, [arXiv 2506.04544](https://arxiv.org/abs/2506.04544)
  - VHDL-RepoBench, [arXiv 2610.05380](https://arxiv.org/abs/2610.05380)
  - VHDLSuite, [arXiv 2606.13735](https://arxiv.org/abs/2606.13735)
- PCB:
  - PCB-QA, [arXiv 2606.23704](https://arxiv.org/abs/2606.23704)
  - PCBSchemaGen, [arXiv 2602.00510](https://arxiv.org/abs/2602.00510)
  - SchGen, [arXiv 2605.30345](https://arxiv.org/abs/2605.30345)
  - DeepPCB, [arXiv 2612.22897](https://arxiv.org/abs/2612.22897)
- Systems engineering:
  - automotive requirements RAG, [arXiv 2603.20534](https://arxiv.org/abs/2603.20534)
  - TVR, [arXiv 2504.15427](https://arxiv.org/abs/2504.15427)
  - HIL-GPT, [arXiv 2511.22584](https://arxiv.org/abs/2511.22584)
  - SysTemp, [arXiv 2506.21608](https://arxiv.org/abs/2506.21608)

Upstream documentation and source:

- MS-SWIFT:
  - [pre-training and fine-tuning](https://swift.readthedocs.io/en/latest/Instruction/Pre-training-and-Fine-tuning.html)
  - [custom datasets](https://swift.readthedocs.io/en/latest/Customization/Custom-dataset.html)
  - [command-line parameters](https://swift.readthedocs.io/en/latest/Instruction/Command-line-parameters.html)
  - [embedding training (v4.4)](https://swift.readthedocs.io/en/v4.4/BestPractices/Embedding.html)
  - [reranker training (v4.4)](https://swift.readthedocs.io/en/v4.4/BestPractices/Reranker.html)
  - source of 4.6.2 in `loaf/swift` [L]
- Open WebUI 0.13.4:
  - [knowledge bases](https://docs.openwebui.com/features/knowledge/knowledge-bases)
  - [document settings](https://docs.openwebui.com/features/knowledge/document-settings)
  - [document extraction](https://docs.openwebui.com/features/knowledge/document-extraction)
  - [files and knowledge API](https://docs.openwebui.com/reference/api/files-and-knowledge)
  - [offline mode](https://docs.openwebui.com/tutorials/maintenance/offline-mode/)
  - [knowledge base sync (oikb)](https://docs.openwebui.com/ecosystem/knowledge-base-sync)
  - source in `loaf/open-webui` [L]
- Ollama: [rerank request #3368](https://github.com/ollama/ollama/issues/3368)
- Tools: [sdg_hub](https://github.com/Red-Hat-AI-Innovation-Team/sdg_hub) ·
  [synthetic-data-kit](https://github.com/meta-llama/synthetic-data-kit) ·
  [Augmentoolkit](https://github.com/e-p-armstrong/augmentoolkit) ·
  [InstructLab (archived)](https://github.com/instructlab/instructlab) ·
  [Docling](https://github.com/docling-project/docling) ·
  [docling-serve](https://github.com/docling-project/docling-serve) ·
  [DataTrove](https://github.com/huggingface/datatrove) ·
  [Data-Juicer](https://github.com/datajuicer/data-juicer) ([operators](https://github.com/datajuicer/data-juicer/blob/main/docs/Operators.md)) ·
  [NeMo Curator](https://github.com/NVIDIA-NeMo/Curator) ·
  [Marker](https://github.com/datalab-to/marker) ·
  [MinerU](https://github.com/opendatalab/MinerU) ·
  [StarPII](https://huggingface.co/bigcode/starpii) ·
  [KiCad CLI](https://docs.kicad.org/10.0/en/cli/cli.html)
- Code-retrieval practice: [Cline on indexing](https://cline.bot/blog/why-cline-doesnt-index-your-codebase-and-why-thats-a-good-thing) ·
  [aider repository map](https://aider.chat/docs/repomap.html)
