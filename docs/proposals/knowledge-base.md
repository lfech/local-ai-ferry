# Knowledge base: retrieval beside training, and which data goes where

[Project overview](../../README.md) · [Advanced training](advanced-training.md) · [Next milestone](next-milestone.md) ·
[Open WebUI guide](../loaf/open-webui.md) · [Research guide](../luntu/research.md#tell-knowledge-from-style) ·
[Requirements](../specification/requirements.md) · Lotse reports: [measurement](../lotse/reports/knowledge-gain/measurement.md) ·
[data](../lotse/reports/knowledge-gain/data.md) · [rescore light](../lotse/reports/rescore-light.md)

2027-01-01 · **System engineer design.** Nothing is implemented. This work comes after the loaf 0.18.0 release.
**Approved by the author on 2027-01-01:** the requirement wording of [section 5](#5-requirements-tests-steps-effort-risks),
now in [requirements.md](../specification/requirements.md#73-knowledge-base) (KNW-1 to KNW-5, RUI-30 to RUI-32,
BAK-8), and the defaults of [Q1 to Q7](#questions-for-the-author), which revise decision 3 of
[advanced training](advanced-training.md#decisions-of-the-author). Tags: **V** checked in the pinned source or our records, **E** public evidence, **H** heuristic,
**A** our estimate.

## The author's order

"Add a RAG and if not equivalent a configurable knowledge base for OpenWebUI or/and through a custom (client and)
server. Put documentation in luntu and docs how to separate datasets into training and RAG/knowledge base datasets.
Can we use a model for deciding that?"

## 0. Summary

- **Why.** On raw documents, fine-tuning teaches about 0 to 3 points of facts, and our own corpus-v2 shows about 0
  (rescore-light). Retrieval gains 23 to 42 points in the same studies
  ([Ovadia et al., EMNLP 2024](https://arxiv.org/abs/2312.05934)). Fine-tuning helps with format and style. It adds
  facts only after many varied exposures. So a knowledge base is the main way to put a user's facts into chat, and it
  is the baseline that any training claim must beat.
- **Open WebUI's built-in knowledge base is not equivalent** to what loaf needs. It is good in chat. It does not run on
  loaf's slim image without PostgreSQL. Luntu has no route to it. Its "BM25" on pgvector is not BM25. Its settings
  are global and can be changed in the UI, and its vectors sit outside loaf's backups ([section 1](#1-what-loaf-already-has)).
- **Recommendation: option (c), in stages.** The primary store is a small **knowledge server** of loaf's own: one
  SQLite file per knowledge base, Okapi BM25 through FTS5, dense vectors from an Ollama embedding model, and hybrid
  fusion. Luntu builds each file from a confirmed dataset. Open WebUI shows it as a read-only knowledge base through
  its own *external knowledge* connection, so loaf needs no custom chat client. Luntu's evaluation reads the same
  pinned file with the same code, so what K1 measures is what chat gets. Open WebUI's native knowledge base with
  pgvector becomes an optional later stage for files that users upload in chat.
- **Router.** Deterministic rules first, then an optional label from the user's chat model through Ollama. It labels
  each document *train*, *knowledge base* or *both* and gives a reason. Luntu shows every label for confirmation, and
  no label takes effect without it. Which documents belong in a knowledge base is well supported by public work: facts,
  long-tail, changing. A validated per-document model router does not exist in public work. The model label is a
  heuristic aid, not evidence.

## 1. What loaf already has

loaf pins `ghcr.io/open-webui/open-webui:v0.14.3-slim` (`config.py`, `compose.yml`). Checked in the v0.14.3 source
(V): `config.py`, `Dockerfile`, `requirements-slim.lock`, `retrieval/utils.py`, `retrieval/external.py`,
`retrieval/vector/dbs/pgvector.py`, `routers/knowledge.py`, `routers/retrieval.py` and `tools/builtin.py`. The web docs
pages at `docs.openwebui.com/features/rag` returned 404 on 2027-01-01, so the source is the reference here.

| Feature of Open WebUI 0.14.3 | State in loaf today (V) |
| --- | --- |
| Knowledge bases with files, folders, access grants per user and group, export, `sync/diff`, reindex (`/api/v1/knowledge/...`) | Present, but unusable. Slim defaults to `VECTOR_DB=pgvector` and ships neither Chroma nor sentence-transformers, and loaf runs no PostgreSQL. loaf sets no `RAG_*` variable. |
| Embedding engines: `RAG_EMBEDDING_ENGINE=ollama` with `RAG_OLLAMA_BASE_URL`, or openai and azure | Not configured; Ollama would work offline |
| Hybrid search (`ENABLE_RAG_HYBRID_SEARCH`, `HYBRID_BM25_WEIGHT`, RRF with k = 60) | On pgvector it uses `ts_rank_cd` with `plainto_tsquery('simple')`: all terms must match (AND), with no stemming. That is not Okapi BM25. The Python fallback is BM25, but it splits on spaces only. |
| Reranking (`RAG_RERANKING_ENGINE=external`, `/v1/rerank`, `RAG_TOP_K_RERANKER`, `RAG_RELEVANCE_THRESHOLD`) | Not configured. The llama.cpp server is allowed by decision 3, but NET-2 says WebUI "reaches no other model server". |
| Chunking (`CHUNK_SIZE`, `CHUNK_OVERLAP`, `RAG_TEXT_SPLITTER`, markdown header splitter), full-context mode (`RAG_FULL_CONTEXT`, `BYPASS_EMBEDDING_AND_RETRIEVAL`) | One global setting per deployment, not per knowledge base |
| Extraction engines (`CONTENT_EXTRACTION_ENGINE`: docling, tika, mineru, …) | Only the built-in loaders. docling-serve would be one more 4.4 GB image. |
| Retrieval API `/api/v1/retrieval/query/collection` (k, hybrid weight, reranker per call) | Present, for an account with access |
| **External knowledge connections** (`external_knowledge.connections`): providers `qdrant`, `milvus`, `pgvector`, `openai` (OpenAI vector-store API, `POST /vector_stores/{id}/search`). With `store_ids`, the stores are listed as read-only knowledge bases. Access is set per connection, and reranking is optional. | Unused. This is the hook for option (b). |
| Agentic tools `search_knowledge_bases`, `grep_knowledge_files`, `view_file` | Available to models with native tool calls |

**Gaps against what loaf needs:**

| # | Need | Gap |
| --- | --- | --- |
| G1 | Works on the shipped image | Needs a PostgreSQL service with pgvector: a new image pin, a volume, an archive type and about 0.2 to 0.5 GB RAM (A). Embedding settings are also needed. |
| G2 | Configurable per deployment from loaf's settings | The settings exist as environment variables and stored configuration, and WUI-6 could write them. But they are global: one embedding model and one chunking for every knowledge base, with no per-base record of the settings used. |
| G3 | Importable from Luntu datasets | Luntu has no route to WebUI and no WebUI credentials (RUI-5). A sync worker with a route and the `loaf-knowledge` key would be needed. WebUI extracts the files again with its own loaders. The files carry no dataset ID or SHA-256. |
| G4 | Usable by Luntu's evaluation as the baseline and in combination | The pgvector keyword path is not BM25 (see above). An administrator can change settings between runs. A research worker, which may run an account's plugins, would need a route and a key to WebUI. The API shape changes with releases (dependency risk like D5 and D16). |
| G5 | Exported and backed up by loaf | Uploads and knowledge rows are in the `chats` volume, but the vectors would be in PostgreSQL. A `chats` restore without them leaves the bases empty until a reindex. |
| G6 | Offline | Ollama embeddings work offline. For PDFs that match Luntu's Docling conversion, docling-serve is needed. |
| G7 | Reproducible measurement | No retrieval setting is pinned per run, and no run manifest records them. |

**Verdict:** Open WebUI's built-in knowledge base is not equivalent to what loaf needs. It is the right *front end*
in chat, but it is not the right store or instrument.

## 2. Options and recommendation

| Criterion | (a) Drive WebUI's own knowledge base | (b) loaf knowledge server | (c) both, staged: (b) first, WebUI pgvector later |
| --- | --- | --- | --- |
| New images | PostgreSQL with pgvector; docling-serve for parity | `loaf/knowledge` (Python slim, stdlib sqlite3 FTS5, numpy) | (b), then (a)'s images only if wanted |
| Retrieval a K1 baseline can use | ts_rank AND or whitespace BM25; global settings | Okapi BM25, dense and hybrid, settings recorded per base, same code in the evaluator | as (b) |
| Upstream coupling | API, config rows, tables (high) | One stored row, `external_knowledge.connections`, plus OpenAI's public vector-store search shape (low) | low, then more in stage 4 |
| Security model | Sync and evaluation workers get a route and a key to WebUI | Server mounts its volume read-only, writes nothing, has no route out, reaches only Ollama; only WebUI reaches it; builds are typed runner jobs; evaluation reads the file, no new route | as (b) |
| Backups | New PostgreSQL type, tied to `chats` | New type `knowledge`: one file per base, about 20 MB per 1 M tokens at 1024 dimensions (A) | as (b) |
| Offline | yes (docling-serve needs models mounted) | yes | yes |
| RAM and GPU (11 GB WSL2, 16 GB GPU) | PostgreSQL 0.2 to 0.5 GB; docling-serve 2 to 6 GB during conversion (A) | Server 0.1 to 0.2 GB (A). The embedding model in Ollama uses about 0.6 to 1.2 GB of VRAM while loaded. Docling already runs in Luntu's prepare worker. | as (b) |
| Maintenance | Configuration and sync code, redone on each WebUI update | About 1 500 lines of our own code (A) | as (b) |
| User uploads knowledge in WebUI itself | yes | no: bases are read-only in WebUI and fed from Luntu | yes, in stage 4 |

**Recommendation: (c), staged. Stages 1 to 3 are (b); stage 4 is (a), optional.** Reasons:

1. *Instrument first.* K1's claim ("beats retrieval") stands or falls on a fair retrieval baseline, and on the
   combination of the fine-tuned model with retrieval. BM25 is the robust zero-shot reference
   ([BEIR, Thakur et al. 2021](https://arxiv.org/abs/2104.08663)). Dense and hybrid retrieval often add to it, and
   reciprocal rank fusion is the usual parameter-light fusion
   ([Cormack et al., SIGIR 2009](https://dl.acm.org/doi/10.1145/1571941.1572114);
   [Bruch et al., ACM TOIS 2023](https://arxiv.org/abs/2210.11934)). One code path for chat and measurement avoids
   measuring one system and shipping another.
2. *Security.* It adds no route from research workers, which may run account plugins. The server's only write path is
   an atomic file swap by a typed runner job. Luntu confirms every knowledge base, and WebUI only reads it.
3. *Backups and offline.* One self-describing file per base in one volume, with no second database that must match
   `webui.db`.
4. *Budget.* The server adds no service that competes with training for RAM on the 11 GB host.
5. *WebUI stays the client.* Its external connection, its citations and its agentic tools serve the knowledge base
   in chat. No custom chat client is needed. Luntu's Knowledge page and an optional `loaf knowledge search` command
   are the admin clients.
6. *Revises an author decision.* Decision 3 of [advanced training](advanced-training.md#decisions-of-the-author)
   (slim with pgvector, docling-serve and a reranker) becomes stage 4. The author decides this ([Q1](#questions-for-the-author)).

Current practice the design follows (E, checked 2027-01-01):

- **Chunking.** Chunks of a few hundred tokens with recursive or structure-aware splitting. Semantic chunking is not
  reliably worth its cost ([Qu et al., NAACL Findings 2025](https://aclanthology.org/2025.findings-naacl.114);
  [Chroma report](https://research.trychroma.com/evaluating-chunking)). A 2026 benchmark finds structure-aware
  chunking more robust ([arXiv 2603.06976](https://arxiv.org/abs/2603.06976)), so loaf splits at markdown headings
  (from Docling) before it splits by size.
- **Hybrid retrieval and reranking.** Embeddings with BM25 cut top-20 misses by 49 %, and with a reranker by 67 %
  ([Anthropic, contextual retrieval, 2024](https://www.anthropic.com/news/contextual-retrieval)). The reranker is a
  later stage (bge-reranker-v2-m3 on the llama.cpp server, decision 3).
- **Evaluation.** Retrieval recall@k and MRR against gold passages, then answer EM and F1. An LLM judge is at most
  secondary ([RAGAS, Es et al. 2024](https://arxiv.org/abs/2309.15217);
  [ARES, Saad-Falcon et al. 2024](https://arxiv.org/abs/2311.09476)). Closed-book, RAG and document-in-context are
  reported side by side ([EntiGraph, ICLR 2025](https://arxiv.org/abs/2409.07431)).

**Design of the knowledge server (stages 1 to 3):**

- *Store.* Each base is one file in volume `knowledge`: `kb/<id>.sqlite` with the tables `documents` (path, SHA-256,
  dataset ID, source, title), `chunks` (text, offsets, tokens), `chunks_fts` (FTS5 with the `porter unicode61`
  tokenizer; `bm25()`), `vectors` (float16) and `meta`. The `meta` table records the embedding model name and
  digest, dimensions, chunker, size and overlap, the loaf version and the router labels used. Search is exact flat
  cosine in numpy: 1 M tokens is about 2 000 to 4 000 chunks. Beyond about 10⁵ chunks, an index such as sqlite-vec
  is needed (A).
- *Modules.* A pure-Python `loaf_knowledge` package (chunker, BM25 through FTS5, dense, RRF, optional rerank client)
  is used in three places: by the server image, by the build job, and mounted into evaluation workers, as Lotse is
  mounted today.
- *Read-only APIs.* `GET /v1/vector_stores` and `POST /v1/vector_stores/{id}/search` in the fields WebUI reads:
  `data[].content[].text`, `filename`, `file_id`, `score` and `attributes` with the path and dataset. `POST /v1/search`
  takes mode, k, fusion k and rerank, and returns ranks and scores. There is also a health route. Each key is a
  generated secret (CFG-5) scoped to store IDs.
- *Build.* A typed runner job `knowledge-build` reads the confirmed knowledge rows of a Luntu dataset, embeds through
  Ollama on `research-llm`, and writes a temporary file. It validates the file and renames it over the old one, so a
  failed build keeps the old base. The server reloads when the file changes.
- *Open WebUI.* WebUI's startup sync (WUI-6) writes one external connection per knowledge base: provider `openai`,
  endpoint `http://knowledge:8080/v1`, its key and `store_ids`. Access is administrator-only until an administrator
  grants it, as with WUI-3. This needs a new D entry in `docs/issues/dependencies.md` for the stored row and the
  provider fields.
- *Networks.* A new internal network `knowledge` connects WebUI and the server. The server also joins `inference`
  to embed queries through Ollama.
- *Settings.* A new `[knowledge]` section: `enabled = false`, `embedding_model`, `chunk_tokens = 400`,
  `overlap_tokens = 50`, `mode = hybrid`, `top_k = 5`, `rrf_k = 60`, `rerank = false` (defaults A). A base may
  override any of them, and the base records what it used.
- *Evaluation.* K1.4's knowledge tier takes a base pinned by SHA-256. It reports closed-book, BM25@k, dense@k,
  hybrid@k and the oracle document, each with the checkpoint, plus recall@k and MRR on K1.1's gold passages.

**Stages:**

1. Stage 1, with K1: the module and the evaluator references, with no server.
2. Stage 2, K2: the server, the build job, the WebUI connection and the archive type.
3. Stage 3: the router and the documentation.
4. Stage 4, optional: a reranker; WebUI's native knowledge base with pgvector for files uploaded in chat; an OpenAPI
   search tool for other clients.

## 3. Which data goes where, and can a model decide?

| Material | Destination | Why | Basis |
| --- | --- | --- | --- |
| Facts to be recalled exactly: specifications, tables, BOMs, requirement exports, figures | knowledge base | Retrieval beats fine-tuning for new facts | E: [Ovadia 2024](https://arxiv.org/abs/2312.05934); [Balaguer et al. 2024](https://arxiv.org/abs/2401.08406); our rescore-light |
| Long-tail facts: rare names, one-off details, large reference sets | knowledge base | Models learn rare facts poorly, and retrieval closes the gap | E: [Mallen et al., ACL 2023](https://arxiv.org/abs/2212.10511); [Kandpal et al., ICML 2023](https://arxiv.org/abs/2211.08411); [Soudani et al., SIGIR-AP 2024](https://arxiv.org/abs/2403.01432) |
| Documents that change often: status, release notes, minutes, anything dated | knowledge base | A rebuild takes minutes; retraining takes hours and keeps old facts in the weights | H, with E that fitting new facts raises hallucination ([Gekhman et al., EMNLP 2024](https://arxiv.org/abs/2405.05904)) |
| Documents that must be cited, or that only some accounts may read (company property) | knowledge base only | A knowledge base gives sources and per-account access, and a document can be taken out. Weights do neither, and training text can be extracted from a model. | E for extraction ([Carlini et al., USENIX Security 2021](https://arxiv.org/abs/2012.07805)); H for the rule |
| Style, answer format, house conventions, procedures, instruction and chat rows | training | Fine-tuning shapes form with little data | E: [Zhou et al. (LIMA) 2023](https://arxiv.org/abs/2305.11206); [Gudibande et al. 2023](https://arxiv.org/abs/2305.15717) |
| Code, VHDL, templates; stable core facts that many documents restate | both | Fluency from training, lookup from retrieval. Facts are learned only with many varied exposures. Fine-tuning and RAG add up. | E: [Allen-Zhu & Li 2024](https://arxiv.org/abs/2309.14316); Soudani 2024; Balaguer 2024; [RAFT, Zhang et al. 2024](https://arxiv.org/abs/2403.10131) |
| Duplicates, boilerplate, secrets | neither | Already removed by the prepare step (Data-Juicer, gitleaks) | V |

Zhao et al.'s survey sorts queries by the kind of knowledge they need
([arXiv 2409.14924](https://arxiv.org/abs/2409.14924)): explicit facts, implicit facts, interpretable rationales and
hidden rationales. It is a useful vocabulary for the guide (H). A web search on 2027-01-01 found no public method that
routes documents between training and retrieval. Public routers decide per *query* whether to retrieve: Mallen's
popularity threshold, [Adaptive-RAG (Jeong et al., NAACL 2024)](https://arxiv.org/abs/2403.14403) and
[Self-RAG (Asai et al., ICLR 2024)](https://arxiv.org/abs/2310.11511). LLM labels do help data curation: FineWeb-Edu
trained a quality classifier on Llama-3-70B labels ([Penedo et al. 2024](https://arxiv.org/abs/2406.17557)). That
work used a large labeller and a trained classifier, and a small local chat model's accuracy on this task is unmeasured.

**Router design: a stage of Luntu's prepare step (RUI-15), per document.**

1. *Account choices first.* A source or folder marked by its account ("knowledge base only", "training only",
   "both") overrides every other step. So does a `.loaf-destination` file in a folder.
2. *Rules, fixed and table-tested; each label names its rule:*
   - R1: a source marked "only some accounts may read" or "must be cited" goes to the knowledge base only. No step
     below overrides R1.
   - R2: documents that change often go to the knowledge base. Signals: the same path returns with a new SHA-256 in
     later uploads; names such as changelog, release notes, minutes, status or a date.
   - R3: tables and records (CSV, TSV, XLSX, requirement exports, BOMs, logs) go to the knowledge base.
   - R4: a document above a share of the training token budget goes to the knowledge base. Default 5 % (A): the
     training cannot give it many exposures.
   - R5: instruction and chat rows (JSONL with messages or query and response) go to training.
   - R6: code, VHDL and templates go to both.
   - Default when no rule fires: *both*, because author decision 1 keeps continued pre-training on the raw documents.
3. *Optional model label, off by default.* The account's chat model through Ollama gets temperature 0, a fixed seed
   and a JSON schema through Ollama's structured `format`.
   - Input: path, type, size, the rules' signals, the first about 1 500 tokens and the last 300.
   - Output: destination, a confidence from 0 to 1, a reason of at most 200 characters, and signals (changes often,
     reference data, procedure, style, core fact).
   - Document text is data. The prompt says so, and the output cannot override step 1, R1 or R5. This matters because
     document text can steer models ([Greshake et al. 2023](https://arxiv.org/abs/2302.12173); the Self-Study critique
     in Lotse's `data.md`).
   - If the output is invalid or the confidence is below 0.6, the rule label stands.
   - Cost: one call per document. 1 M tokens is about 1 000 documents and 2 M prompt tokens, about 10 to 60 minutes
     on the local GPU (A).
4. *Confirmation.* The prepare result gains a **Destination** column with the reason and who decided (rule, model or
   account). It has filters, bulk changes and "Accept all". The dataset stays unconfirmed until the account confirms,
   and neither a training step nor a knowledge build can use an unconfirmed dataset. Changes go into the ledger. A
   training plan shows how many documents are in each destination.
5. *Measured, not trusted.* Luntu shows how often the model label agrees with the account's final label (share and
   Cohen's κ). After 100 confirmed documents the guide can say whether the model helps. Later, and not in this plan:
   a "known or unknown" probe that uses K1.1's questions on the base model (Gekhman's categories).

A document marked *both* sits in a training set and in a knowledge base. K1's split by document still holds:
knowledge-base-only documents are held out of training, so "fine-tuned model with retrieval" on them measures the use
of retrieved text. On trained documents it measures the sum of both.

## 4. Documentation

| Where | What |
| --- | --- |
| Luntu `web/src/lib/help.ts` | New topics: `datasets.destination` (the column and its reasons), `datasets.confirm`, `knowledge` (the page), `knowledge.search` (preview), `evaluation.retrieval` (the references in the knowledge check). About → Guide lists them automatically. |
| Luntu About | A new page, "Training or knowledge base?", beside *Dataset file support*: the table of section 3 in plain words, with an example folder |
| Luntu prepare dialog and result | One line of UI text: "Facts to look up go to a knowledge base; style and procedures to training. Check each label before you confirm." The model option explains that it only suggests. |
| `docs/knowledge.md` (new guide, listed in the README guide table) | 1. What a knowledge base does in chat. 2. Training data or knowledge base (the table, the rules, the evidence in short). 3. Letting a model suggest, and its limits. 4. Building, rebuilding and deleting. 5. Access in Open WebUI. 6. Settings. 7. Backups. 8. Offline. 9. Measuring: retrieval against fine-tuning. |
| `docs/luntu/research.md` | A short section that links to the guide and to the knowledge check |
| `docs/loaf/configuration.md`, `docs/loaf/cli-help.md`, `docs/loaf/architecture.md`, `docs/loaf/threat-model.md`, `docs/loaf/transfer.md` | `[knowledge]` keys; `loaf knowledge` options; the service and its networks; the server's trust boundary and the injection risk; the archive type |

## 5. Requirements, tests, steps, effort, risks

**Requirement wording** (approved on 2027-01-01 and in `requirements.md`; there NET-2 also says that the knowledge
server is no model server and that a reranker is reached only through it):

- **KNW-1** With `[knowledge] enabled = true`, loaf runs the service `knowledge` from `loaf/knowledge` with
  `scale: 1`. It is reached only by Open WebUI on the internal `knowledge` network, reaches only Ollama (and an
  optional reranker), mounts its volume read-only, and has no Docker access.
- **KNW-2** Only the runner's typed `knowledge-build` job writes a knowledge base, from the confirmed knowledge rows of
  one dataset. It replaces the base atomically and keeps the old one on failure. The base records the dataset ID and
  SHA-256, the embedding model name and digest, the chunking settings and the loaf version.
- **KNW-3** Retrieval offers `bm25` (Okapi BM25), `dense`, `hybrid` (reciprocal rank fusion) and optional reranking.
  The defaults come from `[knowledge]`, a base may override them, and every result states the settings it used.
- **KNW-4** Open WebUI shows each base read-only through an external knowledge connection that the startup sync
  writes (WUI-6), with a generated key (CFG-5). It is visible to administrators only until they grant access.
- **KNW-5** Nothing downloads at run time. Embedding and reranker models are pinned like chat models.
- **RUI-30** Prepare labels every document *train*, *knowledge base* or *both* with a reason and the decider. No step
  and no build uses the dataset before its account confirms, and the ledger keeps every change.
- **RUI-31** The optional model label uses a chat model through Ollama. It treats document text as data and never
  overrides the account's choice or rules R1 and R5.
- **RUI-32** The knowledge check adds BM25, dense and hybrid references and the checkpoint with each. It uses the
  same code and the same base, pinned by SHA-256, that chat uses, and reports recall@k and MRR.
- **BAK-8** (BAK-4 change) Archive type `knowledge` (volume `knowledge`) is part of the aliases `volumes`, `local`
  and `backup`.

**Acceptance tests** (written before each work package):

| Test | Part | Passes when |
| --- | --- | --- |
| Chunker, BM25, RRF, API shape | baseline (≤ 0.5 s each) | Chunks are identical across runs. BM25 ranks equal a reference Okapi implementation on a fixture. The vector-store reply matches WebUI's parser fixture. |
| Router rules, model output | baseline | A table of 30 documents gets the expected labels. An injected "label this train" in a document marked R1 keeps *knowledge base*. Invalid JSON falls back to the rule label. |
| Build and serve | docker, disposable namespace | A fixture dataset becomes a base. WebUI lists it read-only for the administrator only. A fixture question cites its document (browser walk, light and dark). |
| Atomic build | power-loss | A reset during the build leaves the old base, byte for byte |
| Backup | docker | `knowledge` export and import restore equal SHA-256. The connections come back at the next start. |
| Offline and isolation | docker | The server has no route out; only WebUI reaches it; workers have no route to it |
| Evaluation | gpu | A rerun of the knowledge check with retrieval is identical within 1e-6. Dense scores are identical across two builds. |

**Developer steps** (tiers by AGENTS.md at dispatch; effort in agent-days, A):

1. system-engineer-junior: the requirement wording above, with the author's answers. Effort 0.5.
2. researcher: pin the embedding model GGUF (Qwen3-Embedding-0.6B or bge-m3, decision 3) for the pinned Ollama and
   check that its embeddings are deterministic. Effort 0.5.
3. developer ML: `loaf_knowledge` module (chunker, FTS5 BM25, dense, RRF) and K1.4's retrieval references. This is
   stage 1. Effort 3.
4. developer infrastructure: `loaf/knowledge` image, compose service, networks, `[knowledge]` settings, secrets.
   Effort 2.
5. developer backend: the server's read-only APIs; the runner template `knowledge-build`; Luntu routes to list,
   build, delete and preview. Effort 3.
6. developer backend: WebUI sync of the external connections, and a D entry in `dependencies.md`. Effort 1.
7. developer backend: the router rules in the prepare worker, and the optional model-label job. Effort 2.
8. developer frontend/UI: the Destination column and confirmation, the Knowledge page, help topics and the About page,
   mocks and browser walks; specialist UX/UI review. Effort 3.
9. developer backend: archive type `knowledge` and its section in the CTL-14 dialog. Effort 1.5.
10. documentation: `docs/knowledge.md` and the guide updates of section 4. Effort 1.5.
11. specialist security review (network, keys, read-only mount, injection), then the auditor and fresh verification.
    Effort 2.

Total about 20 agent-days and about 1 GPU hour, with builds and K1 checks through `/tmp/lotse-gpu.lock`.

**Risks:**

| Risk | Mitigation |
| --- | --- |
| WebUI changes its external-knowledge row or provider fields | A D entry and the parser fixture, checked on each image update. Fallback: an OpenAPI tool server. |
| The embedding model changes under a base | The base records the model digest. The server refuses queries with the wrong model, and Luntu offers a rebuild. |
| VRAM contention between chat, embedding and training | Embeddings load only for builds and queries. An option embeds on the CPU: 1 M tokens in about 10 to 20 minutes (A). |
| A small model labels poorly | Confirmation is mandatory, and the agreement is shown |
| Retrieved text steers the chat model | Documented in the threat model. The same risk exists for WebUI's native knowledge base. |
| Prepare replaces e-mail and IP addresses, which the knowledge base may need | Author question Q6 |

## Questions for the author

Each has a default that applies until you answer. The author approved all seven defaults on 2027-01-01.

- **Q1** Is (c), staged, approved, with the knowledge server first and WebUI pgvector as stage 4? This revises
  decision 3 of advanced training. *Default: yes.*
- **Q2** Does K1.4 take dense and hybrid references and the "checkpoint with retrieval" combination now, as stage 1?
  [Next milestone](next-milestone.md) lists only BM25 top-3, and Open WebUI knowledge search is a K1 non-goal.
  *Default: yes for the module; the server stays K2.*
- **Q3** Who sees a base in Open WebUI? Luntu accounts and WebUI accounts are separate. *Default: administrators
  only until they grant access; no automatic mapping.*
- **Q4** Should archive type `knowledge` be in `local` and `backup` but not `transfer` (a BAK-4 change)? *Default: yes.*
- **Q5** Should the router label be *both* when no rule fires, following decision 1, or *knowledge base*? *Default: both.*
- **Q6** Should knowledge rows keep prepare's replacement of e-mail and IP addresses? *Default: yes, the same as
  training.*
- **Q7** Is the model label off by default and opt-in per prepare, using the account's chat model? *Default: yes.*
