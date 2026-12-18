# Evaluation to-do: training on the engineering knowledge base, step by step

To-do · 2026-12-17 · branch `llm-research` · executes the [evaluation](llm-research-local.md) ·
[Staged plan](llm-research-local.md#13-staged-plan) · [Gaps and decisions](llm-research-local.md#12-gaps-in-loaf-and-decisions-for-the-author) ·
[Research guide](../research.md)

This to-do turns the evaluation's staged plan into steps that an engineer executes. Each step states:

- what is executed;
- which tools it needs;
- what goes in and comes out;
- the effort, compute and disk it takes;
- when it is done.

Steps marked **needs G*n*** depend on a loaf gap that the author has to decide first
([gaps](llm-research-local.md#12-gaps-in-loaf-and-decisions-for-the-author)). Until then, the engineer runs
that part by hand outside loaf, in a disposable namespace, never in the default deployment.

**Estimates.** Effort is in person-days (PD) and compute in hours on the author's RTX 4070 Ti SUPER (16 GB).
All figures are estimates for the reference pilot below, unless a source is named; measure them in the first
run and replace them. They scale roughly linearly with the data size.

## Contents

- [Roles](#roles)
- [Reference pilot](#reference-pilot)
- [Toolset: one converter, one pipeline, special cases apart](#toolset-one-converter-one-pipeline-special-cases-apart)
- [Data flow](#data-flow)
- [Stage 0 — Decide and prepare](#stage-0--decide-and-prepare)
- [Stage 1 — Convert and clean, once for all uses](#stage-1--convert-and-clean-once-for-all-uses)
- [Stage 2 — Retrieval baseline](#stage-2--retrieval-baseline)
- [Stage 3 — SFT data and fine-tuning](#stage-3--sft-data-and-fine-tuning)
- [Stage 4 — CPT pilot](#stage-4--cpt-pilot)
- [Stage 5 — Scale-up (optional)](#stage-5--scale-up-optional)
- [Effort and resources in total](#effort-and-resources-in-total)

## Roles

| Role | Does |
| --- | --- |
| Engineer | Executes the steps, writes the glue scripts, runs conversion, generation, training and measurement |
| Domain experts (systems, software, FPGA, PCB) | Write the evaluation set and seed examples, review samples, grade answers |
| Data owner or security officer | Decides on quarantined files: markings, secrets, personal data, third-party content |
| Author / loaf administrator | Takes the decisions, changes the loaf deployment, releases models in Open WebUI |

## Reference pilot

| Item | Amount | Tokens (evaluation §5.3) |
| --- | --- | --- |
| Life-cycle documents (Word, Excel, PowerPoint, PDF, partly scanned) | 3,000 documents, about 90,000 pages | about 70M |
| Software repositories | 400,000 lines | about 4M |
| VHDL with testbenches and constraint files | 100,000 lines | about 1M |
| KiCad boards | 20 | Exported text only |
| Requirements module | 5,000 requirements with trace links | Part of the documents |

Hardware assumed for the offline host:

| Resource | Assumption |
| --- | --- |
| GPU | RTX 4070 Ti SUPER, 16 GB |
| CPU and memory | 8 or more cores, 64 GB RAM |
| Free disk | 1 TB |

A connected preparation host downloads images and models once.

## Toolset: one converter, one pipeline, special cases apart

The evaluation compared about twenty tools. The pilot needs two new tools and one small set of glue scripts.
Everything else is already part of loaf, or is needed only for one special kind of data.

| Tool | Role | Covers | Licence |
| --- | --- | --- | --- |
| [Docling](https://github.com/docling-project/docling) 2.159 with LibreOffice in the same container | **The one converter** | DOCX/XLSX/PPTX, legacy DOC/XLS/PPT/RTF (through LibreOffice), ODF, PDF with OCR for scans, images, HTML, Markdown, CSV, AsciiDoc, LaTeX, EPUB, e-mail → Markdown and lossless JSON | MIT; models Apache-2.0, MIT, CDLA-Permissive-2.0 |
| [Data-Juicer](https://github.com/datajuicer/data-juicer) 1.6.4, slim install | **The one pipeline** | Cleaning, regex redaction of e-mails, phones, IPs and keys, length and quality filters, MinHash near-dedup, chunking, Q&A generation and LLM judging through Ollama's OpenAI API, JSONL export | Apache-2.0 |
| Glue scripts (Python standard library, a few hundred lines, versioned with the pilot) | What no tool does | Inventory and collection into one JSONL; marking flagger and quote check as Data-Juicer custom operators; split by document; RAFT assembly; repository ordering for CPT; JSONL for MS-SWIFT | Own |
| Already in loaf | Serve, train, look up, release | Ollama (teacher and embedding model), MS-SWIFT (training, tokenizer counts), Open WebUI (knowledge bases), `loaf research export` and `measure` | — |

Special data gets a special path, used only if the pilot has that data:

| Data | Special handling | Why not the general path |
| --- | --- | --- |
| KiCad schematics and boards | `kicad-cli` exports the netlist, BOM, ERC and DRC; a glue script writes a text summary per sheet | Raw boards are coordinates at three times the token cost of code; netlists give exact answers |
| Altium designs | The PCB team exports netlist and BOM from Altium; else import into KiCad | Binary formats; no free reader |
| Git repositories | `gitleaks` scans files and history for secrets | Data-Juicer's redaction is regex-only and in beta; a leaked key in a model cannot be taken back |
| VHDL tasks in SFT | GHDL analyses, elaborates and runs generated VHDL and testbenches | Only a simulator can check generated HDL |
| Visio | The document owner exports to PDF; Docling then reads the PDF | Docling reads no Visio |
| Requirements database | Export the module as CSV or XLSX with ID, text, attributes and link columns; Docling and the glue read it | Avoids a ReqIF parser; ReqIF is not a Docling format |
| Source code, VHDL, TCL, XDC | Read as plain text by the glue, with a path header | Docling does not convert code; Data-Juicer does not know the HDL extensions |

The evaluation's other tools are not needed for the pilot:

| Not needed | Replaced by |
| --- | --- |
| pandoc, Tika, MarkItDown, olmOCR, PaddleOCR | Docling with its own OCR |
| Marker, MinerU | Docling; their licences were a blocker anyway |
| DataTrove, NeMo Curator, datasketch | Data-Juicer |
| sdg_hub, synthetic-data-kit, Augmentoolkit, distilabel | Data-Juicer's generation and judge operators plus the glue |
| docling-serve | Open WebUI ingests the converted Markdown, which it reads without an extractor |
| The `reqif` library | The CSV export |

Two limits remain, each with a fallback:

1. **Personal names.** Data-Juicer has no name detection. If names matter, add Presidio, or run Data-Juicer's
   `pii_llm_suspect_mapper` through Ollama with English output.
2. **Unpatched Data-Juicer.** The VHDL extensions are not added to Data-Juicer: patching upstream needs the
   author's approval. The glue wraps the files instead.

## Data flow

```mermaid
flowchart LR
  SRC[Sources: documents, repositories, PCB, requirements export] --> COL[collect: inventory, routing]
  COL -->|documents| DOC[Docling → Markdown, JSON]
  COL -->|code, VHDL, scripts| TXT[plain text with path header]
  COL -->|KiCad| KC[kicad-cli → netlist, BOM, ERC, DRC]
  COL -->|repositories| GL[gitleaks]
  DOC --> CORP[(corpus.jsonl: text + metadata)]
  TXT --> CORP
  KC --> CORP
  CORP --> DJ[Data-Juicer: clean, redact, flag, filter, dedup]
  DJ --> Q[Quarantine list → data owner]
  DJ --> SPLIT[split by document]
  SPLIT --> KB[Markdown → Open WebUI knowledge bases]
  SPLIT --> GEN[Data-Juicer: chunk, generate QA via Ollama, judge] --> RAFT[glue: RAFT assembly, checks] --> SFT[(sft.jsonl)]
  SPLIT --> CPT[glue: repository order, replay mix] --> CPTJ[(cpt.jsonl)]
  SFT --> MS[MS-SWIFT]
  CPTJ --> MS
  MS --> EXP[loaf research export, measure]
```

One record per source file runs through every stage:

```json
{"text": "...", "doc_id": "SDD-0042", "rev": "C", "baseline": "BL-2026-10", "path": "docs/sdd/SDD-0042.docx",
 "type": "design", "access_group": "project-x", "sha256": "..."}
```

The flow writes this record into `corpus.jsonl`. The metadata decides the knowledge base, the split, the
citation and the quarantine.

## Stage 0 — Decide and prepare

### S0.1 · Decisions

- [ ] **Executed.** The author answers the evaluation's
  [questions 1–7](llm-research-local.md#12-gaps-in-loaf-and-decisions-for-the-author):
  - the goal;
  - the GPU budget;
  - slim or full Open WebUI image;
  - data preparation inside or outside loaf;
  - the code and marking policy;
  - the converter licence;
  - the model family.
  The author also decides which gaps G1–G10 become loaf work.
- **Tools.** None.
- **Effort.** Author 1 PD, with one meeting with the experts.
- **Done when.** The decisions are written into the [resolutions](../issues/resolutions.md) or the
  proposal.

### S0.2 · Pilot scope and access groups

- [ ] **Executed.** Choose one system: its document folders, repositories, boards and requirements module,
  and its baseline. For each source, name the access group of its readers. Mark which documents are held out
  for evaluation (about 10 %, spread over all types) and the validation split (for checkpoint evaluation during training;
  own estimate: about 10 % more [E]). Freeze the train, validation and held-out lists by document and SHA-256 digest (P2.4).
- **Tools.** None; `scope.md` in the pilot folder.
- **In → out.** Source list → `scope.md` with path, owner, access group, baseline, held-out and validation flags.
- **Effort.** Engineer 1 PD; data owner 0.5 PD.
- **Done when.** Every source has an access group, and the data owner signed the scope.

### S0.3 · Preparation containers and models (connected host)

- [ ] **Executed.**
  1. **Docling image.**
     - Base: `python:3.12-slim`, with `docling-slim[standard,format-opendocument]` and CUDA or CPU PyTorch.
     - Add `libreoffice-core` (Debian) for DOC, XLS, PPT and RTF.
     - Run `docling-tools models download -o /models/docling`: layout, TableFormer, code/formula and picture
       classifier models plus RapidOCR, about 1.4 GB without OCR models.
     - Set `DOCLING_ARTIFACTS_PATH=/models/docling` and `HF_HUB_OFFLINE=1`.
  2. **Data-Juicer image.**
     - Base: `python:3.12-slim`, with `py-data-juicer==1.6.4` and the extras the recipes use (`ftfy`,
       `nltk`, `openai`).
     - Install it apart from `loaf/swift`: its `dill` and `multiprocess` pins conflict with the worker's.
     - Pre-stage the NLTK data and an own marking list under `DATA_JUICER_CACHE_HOME`. Without them,
       operators download assets from Aliyun OSS.
     - Install every dependency at build time: Data-Juicer installs missing packages at first use otherwise.
  3. **Special tools,** only if the pilot has that data: `kicad-cli` (KiCad 10 Debian package), `gitleaks`
     (static binary), `ghdl` (Debian package).
  4. **Models through loaf.**
     - Teacher: Qwen3.5-9B, Gemma 4 12B or gpt-oss-20b as GGUF in `models.ini`.
     - Embedding model: `qwen3-embedding-0.6b`, a `[models.chat.qwen3-embedding-0.6b]` entry in `models.ini` (alias
       `qwen3-embedding-0.6b:latest`, MOD-7). An off-the-shelf embedding GGUF is G5(a); G9 covers only tuned embedding models.
     - Base and instruct safetensors of the chosen family as research models.
  5. **Transfer.** Move the images with `docker save`/`docker load` (needs G1 for a loaf archive type). Move the models
     with `loaf export` (archive types `models` and `models-research`) and `config/research/datasets` (archive type `config`).
     `data_dir` and the replay slices have no archive type (G8) and are moved by hand.
- **Tools.** Docker, `loaf download`, `loaf export`.
- **Effort.** Engineer 2–4 PD the first time, 0.5 PD for updates.
- **Disk.**

  | Item | Size |
  | --- | --- |
  | Docling image | About 4–5 GB CPU (docling-serve-cpu is 4.4 GB for reference), about 9 GB CUDA |
  | Data-Juicer image | Under 2 GB (not measured; the official 17 GB image is unsuitable) |
  | Teacher model | 6–13 GB |
  | Embedding model | 0.6 GB |
  | Research models | 1–16 GB |

- **Done when.** On the offline host, each container converts or processes a sample with `--network none`,
  and the teacher answers through Ollama.

### S0.4 · Evaluation set (experts)

- [ ] **Executed.** Experts write 200–500 questions. Each question gets:
  - a gold answer;
  - the source document ID, section and revision;
  - a type tag: lookup, number or table, multi-hop, procedure, trace, code, VHDL, unanswerable, superseded
    revision.

  The set mixes questions on held-out documents (from S0.2) with new questions on training documents. Freeze
  the file and record its SHA-256.
- **Tools.** A spreadsheet, exported to JSONL; the evaluation's question types.
- **Effort.** Experts about 10–15 minutes per question: 300 questions are 7–10 expert PD.
- **Done when.** The frozen file is in `config/research/datasets/` in the `general_qa` or `general_mcq` format (S1.9), and no generated data has been made yet.

### S0.5 · Seeds, glossary, citation guide (experts)

- [ ] **Executed.** Experts write:
  - 50–300 seed Q&A per document family;
  - the glossary and acronym list;
  - a one-page citation and answer guide: answer shape, `[DOC-ID §section rev]`, units, ID conventions;
  - 50–100 unanswerable and superseded-revision cases.
- **Effort.** Experts 3–6 PD; engineer 0.5 PD to bring it into JSONL.
- **Done when.** The files are frozen beside the evaluation set.

**Stage 0 gate:** decisions taken, scope signed, containers run offline, evaluation set frozen.

## Stage 1 — Convert and clean, once for all uses

One run of this stage serves the knowledge base, SFT generation and CPT. Repeat it per baseline.

### S1.1 · Collect and inventory

- [ ] **Executed.** `collect.py` walks the sources from `scope.md` and records each file in `inventory.jsonl`:
  SHA-256, path, size, extension, repository and commit, baseline and access group. It routes each file:

  | Files | Route |
  | --- | --- |
  | Documents | Docling list |
  | Code, VHDL, TCL, XDC | Text route |
  | KiCad projects | `kicad-cli` list |
  | Visio, binaries, Gerbers, archives, media | Report of unsupported files |
  | `vendor/`, `third_party/`, generated and build output | Excluded by path rules |
- **Tools.** Glue, `git`.
- **Compute.** Under 1 h on CPU.
- **Effort.** Engineer 1–2 PD the first time.
- **Done when.** Every source file is routed, or is listed as unsupported or excluded.

### S1.2 · Secret scan of repositories (special)

- [ ] **Executed.** `gitleaks git --report-format json --report-path leaks.json REPO` per repository, history
  included. Remove or redact files with findings; the data owner reviews the hits.
- **Tools.** gitleaks.
- **Compute.** Minutes.
- **Effort.** Engineer 0.5 PD; data owner 0.5 PD.
- **Done when.** No unresolved finding is left in the text route.

### S1.3 · Convert documents with Docling

- [ ] **Executed.** Split PDFs over about 1,000 pages first: memory grows on very large PDFs. Then convert
  (sketch; check against `docling convert --help` of the pinned version):

  ```bash
  docling convert /pilot/staging/docs --to md --to json --output /pilot/converted \
    --table-mode accurate --heading-hierarchy --image-export-mode placeholder \
    --document-timeout 900 --device cuda --num-threads 8 --artifacts-path /models/docling
  ```

  Bad files do not stop the batch; the exit code reports them.
- **Spot checks.** Check 20–30 documents per type. Things to look for:
  - headings and their levels;
  - tables, including those spanning pages, which come out as separate tables;
  - revision tables;
  - headers and footers, which go to Docling's furniture and are omitted from Markdown;
  - diagrams, which stay placeholders unless picture description with a local model is turned on.

  Adjust the options and convert again where needed. Use `--ocr-mode full_page` only for scans.
- **Tools.** Docling with LibreOffice.
- **Compute.**

  | Device | Speed (Docling documentation) | Reference pilot (90,000 pages) |
  | --- | --- | --- |
  | GPU, without OCR | RTX 5070: 4.2 pages/s | About 5–8 h |
  | GPU, OCR on every page | No RTX 5070 OCR rate is published; [E] assumed 1 page/s, to be measured | About 25 h [E] |
  | CPU only, 8 threads | 0.3–1 pages/s; the published mean is 3.1 s/page with OCR and tables on 8 vCPUs | 1–4 days |

  The 4.2 pages/s figure is for the RTX 5070; assume about the same for the 4070 Ti SUPER [E].
- **Disk.** Markdown about 0.5 GB, JSON 2–5 times that.
- **Effort.** Engineer 2–3 PD including spot checks.
- **Done when.** Every document is converted or listed as failed, and the spot checks are accepted.

### S1.4 · PCB exports (special)

- [ ] **Executed.** For each KiCad project:

  ```bash
  kicad-cli sch export netlist --format kicadxml -o board.net.xml board.kicad_sch
  kicad-cli sch export bom -o board.bom.csv board.kicad_sch
  kicad-cli sch erc --format json -o board.erc.json board.kicad_sch
  kicad-cli pcb drc --format json -o board.drc.json board.kicad_pcb
  ```

  `pcb2text.py` writes a short text per sheet (components, values, footprints, nets). It also writes two
  tables: net → pins, and part → value, footprint and manufacturer number. These feed the lookup tool and the
  netlist Q&A. For Altium designs, the PCB team delivers netlist and BOM exports instead.
- **Tools.** `kicad-cli`, glue.
- **Compute.** Seconds per board.
- **Effort.** Engineer 1–2 PD for the first board family; PCB expert 0.5 PD to check one summary.
- **Done when.** Every board has a summary and tables. No raw `.kicad_pcb` file and no Gerber is in the
  corpus.

### S1.5 · Requirements export (special)

- [ ] **Executed.** Export the requirements module as CSV or XLSX: ID, text, type, status, baseline and
  link columns. `reqs.py` writes one record per requirement and a trace table (requirement → design section,
  test case).
- **Tools.** The requirements tool's export, glue.
- **Effort.** Engineer 1 PD.
- **Done when.** The trace table covers the module, and the IDs match the documents.

### S1.6 · One corpus file

- [ ] **Executed.** `collect.py --merge` writes `corpus.jsonl`: one record per source with the metadata of
  the [data flow](#data-flow). It holds:
  - Docling Markdown;
  - code and VHDL with a first line `// path: repo/dir/file.vhd @ commit`;
  - PCB summaries;
  - requirement records.

  One JSON file avoids Data-Juicer's limits: it reads only one file type per folder and does not know the HDL
  extensions.
- **Compute.** Minutes.
- **Effort.** Included in S1.1.
- **Done when.** The record count matches the inventory minus the excluded and failed files.

### S1.7 · Clean with Data-Juicer

- [ ] **Executed.** One recipe, `clean.yaml` (sketch; check the operator parameters in 1.6.4):

  ```yaml
  dataset_path: /pilot/corpus.jsonl
  export_path: /pilot/clean.jsonl
  np: 8
  custom_operator_paths: [/pilot/ops]
  process:
    - fix_unicode_mapper:
    - whitespace_normalization_mapper:
    - pii_redaction_mapper:              # e-mails, phones, IPs, keys; regex only (beta)
    - marking_flag_mapper:               # glue operator: regex phrases ("VS-NfD", "ITAR", ...) → field quarantine
        patterns_file: /pilot/markings.txt
    - text_length_filter:
        min_len: 200
    - maximum_line_length_filter:        # drops minified and generated files
        max_len: 1000
    - alphanumeric_filter:
        min_ratio: 0.25
    - document_minhash_deduplicator:     # keep the released baseline of near-identical revisions
        jaccard_threshold: 0.7
  ```

  Look at 50 dropped and 50 kept records per type, then adjust the thresholds.
- **Tools.** Data-Juicer, glue operator.
- **Compute.** Under an hour on 8 CPU cores for about 10,000 records [E]. Memory is a few GB.
- **Effort.** Engineer 1–2 PD.
- **Done when.** The stats file is reviewed and the quarantine list is written.

### S1.8 · Quarantine decisions

- [ ] **Executed.** The data owner decides for each flagged file:
  - included;
  - excluded;
  - only in a restricted knowledge base, never in training.

  Flags come from markings, secrets, personal data and third-party content.
- **Effort.** Data owner 1–3 PD, depending on the number of hits.
- **Done when.** No file is undecided. Restricted files carry their access group.

### S1.9 · Split and size

- [ ] **Executed.**
  1. `split.py` writes the train, validation and held-out document lists from the flags, and freezes each list by
     document and SHA-256 digest (P2.4 of the [research to-do](../proposals/llm-research-todo.md#p24--candidate-workflow-and-release-gate)).
     Everything generated later inherits the split of its source document. Evaluation and multiple-choice files must lie
     in `config/research/datasets/` in the `general_qa` or `general_mcq` format (`measure.py:30-31`, `training.py:562-564`,
     RUI-7), not in `data_dir`.
  2. Count tokens per type with the chosen model's tokenizer, in `loaf/swift`:
     `AutoTokenizer.from_pretrained('/models/NAME')`.
- **Effort.** Engineer 0.5 PD.
- **Compute.** Minutes.
- **Done when.** The size report exists. Below a few tens of millions of domain tokens, CPT (stage 4) needs
  rephrasing or is skipped.

**Stage 1 gate:** clean corpus with inventory, quarantine decided, split frozen, size known.

## Stage 2 — Retrieval baseline

### S2.1 · Knowledge search in Open WebUI (needs G5)

- [ ] **Executed.**
  1. Add PostgreSQL with pgvector (a service that loaf does not have yet, G5) and the embedding model in Ollama, as a
     `models.ini` entry (G5(a)).
  2. Configure Open WebUI. Environment-only settings need a Compose override: loaf's compose.yml has a fixed Open WebUI
     environment, so this is an author decision under G5 (SYS-4). The other settings are entered in the admin UI; which of
     them persist there after the first start is to be confirmed on 0.13.4 [E].

     | Setting | Value | Set in |
     | --- | --- | --- |
     | `VECTOR_DB` | `pgvector` | Environment |
     | `PGVECTOR_DB_URL` | URL of the pgvector service. **Must be set:** on slim it defaults to `DATABASE_URL`, which is SQLite | Environment |
     | `RAG_EMBEDDING_ENGINE` | `ollama` | Admin UI |
     | `RAG_EMBEDDING_MODEL` | `qwen3-embedding-0.6b:latest`, the alias of `[models.chat.qwen3-embedding-0.6b]` (MOD-7) | Admin UI |
     | `RAG_EMBEDDING_QUERY_PREFIX` | Qwen's instruction | Admin UI |
     | `RAG_EMBEDDING_BATCH_SIZE` | 32 | Admin UI |
     | `ENABLE_RAG_HYBRID_SEARCH` | `true` | Admin UI |
     | `CHUNK_SIZE` | 1500 | Admin UI |
     | `CHUNK_OVERLAP` | 150 | Admin UI |
     | `ENABLE_KB_EXEC` | `true`, for the code bases | Environment |

  3. Run `loaf run` in a separate namespace for the pilot.
- **Tools.** loaf, Open WebUI, Ollama.
- **Effort.** Engineer 1–2 PD by hand; the loaf work under G5 is extra.
- **Done when.** A test knowledge base answers a query with sources.

### S2.2 · Ingest

- [ ] **Executed.**
  1. Create one knowledge base per access group and baseline, with folders as in the source tree.
  2. `ingest.py` uploads through `POST /api/v1/files/` and `/knowledge/{id}/files/batch/add`:
     - the cleaned Markdown, from `clean.jsonl`, with the header `DOC-ID rev — title — section` on top;
     - the code as text files.

     Open WebUI reads Markdown and text without an extraction service.
  3. Grant each knowledge base to its group only after P0.4 is qualified (S2.3); until then keep sharing off.
- **Tools.** Glue (HTTP and JSON from the standard library), or `oikb` for folder sync.
- **Compute.** Embedding of about 70M tokens, about 200,000 chunks: about 1–4 h on the 4070 Ti SUPER [E].
  Measure the first 1,000 chunks.
- **Effort.** Engineer 1 PD.
- **Done when.** Every cleared document is in exactly one knowledge base of its group.

### S2.3 · Structured lookup (optional in the pilot; needs G6)

- [ ] **Executed.** Put the requirement, trace, test and BOM/netlist tables into one SQLite file. Offer it
  through a pinned read-only SQL MCP server in MCPO, chosen in S0.3, with the file mounted read-only. Group grants and MCPO tables rely on open items [P0.3](../proposals/llm-research-todo.md#p03--prove-the-privacy-boundary) and [P0.4](../proposals/llm-research-todo.md#p04--organizational-groups-and-resource-acls) of the research to-do: until they are qualified, MCPO tables hold only data every reader may see, and sharing stays disabled.
- **Effort.** Engineer 1–2 PD.
- **Done when.** A model answers "which tests verify REQ-1234?" from the table.

### S2.4 · Baseline measurement

- [ ] **Executed.** `evalrun.py` sends every evaluation question to an off-the-shelf 8–14B instruct model
  through Open WebUI's chat API, with the knowledge bases attached, at temperature 0. It records:
  - the answer and the retrieved sources;
  - recall@5 against the gold document;
  - exact match for IDs and numbers;
  - correct abstentions.

  Experts grade 20–30 % of the answers.
- **Compute.** 300 questions at 20–60 s each: 2–5 h on the GPU.
- **Effort.** Engineer 1 PD; experts 1–2 PD.
- **Done when.** The baseline report exists. It is the bar for stages 3 and 4.

**Stage 2 gate:** baseline numbers recorded. Possibly the knowledge base alone already meets the goal.

## Stage 3 — SFT data and fine-tuning

### S3.1 · Teacher

- [ ] **Executed.** Measure 100 generation requests to the teacher through Ollama before planning the run. loaf
  exposes no `OLLAMA_NUM_PARALLEL` setting: compose.yml sets only `OLLAMA_CONTEXT_LENGTH`, and CFG-2 lists the allowed
  overrides. The teacher shares the chat Ollama and the 16 GB GPU (RES-3; the admission item of P2.1 is open), so schedule
  generation apart from chat use. The throughput is to be measured [E]; the 4–11 h of S3.2 are estimates until then.
  Gap G10 covers the options.
- **Effort.** Engineer 0.5 PD.

### S3.2 · Generate grounded Q&A with Data-Juicer

- [ ] **Executed.** Recipe `generate.yaml` on the train split. Set the environment
  `OPENAI_BASE_URL=http://ollama-offline:11434/v1` and `OPENAI_API_KEY=unused`.
  1. `text_chunk_mapper`: split at Markdown headings, about 2,000 characters, 10 % overlap. The chunk keeps
     the document ID, section and revision.
  2. `generate_qa_from_text_mapper` with `api_model` set to the teacher. Replace its prompt with the house
     template: seeds, glossary, citation guide.
  3. Generate 1–3 Q&A per chunk on about 20,000 selected chunks, giving 30,000–50,000 candidates.

  Test the prompt on 200 chunks first.
- **Tools.** Data-Juicer, Ollama.
- **Compute.** 50,000 pairs are about 20M output tokens: 4–11 h on the 4070 Ti SUPER with a 9–12B model (to be measured in S3.1; G10).
  Reasoning models take 3–10 times longer. All figures [E].
- **Effort.** Engineer 2–3 PD.

### S3.3 · Generate special tasks (glue; GHDL)

- [ ] **Executed.**

  | Task | How | LLM |
  | --- | --- | --- |
  | Requirement → test case and design section | From the trace table | None |
  | Netlist and BOM questions | Answers computed from the PCB tables | None |
  | Unanswerable and superseded-revision items | From the S0.5 patterns | None |
  | Code and VHDL descriptions | The teacher describes; the description goes back into code | Teacher |
  | VHDL entity and testbench tasks | Kept only if `ghdl -a`, `-e` and `-r --assert-level=error` pass | Teacher |

  GHDL runs generated VHDL only in a `--network none`, read-only, resource-limited disposable container without secrets or
  host mounts (P2.4).
- **Tools.** Glue, Ollama, GHDL.
- **Compute.** GHDL seconds per item; teacher about 1–3 h.
- **Effort.** Engineer 2–4 PD.

### S3.4 · RAFT assembly

- [ ] **Executed.** `raft.py` turns each Q&A into one MS-SWIFT `messages` example:
  - the system prompt from the citation guide;
  - the question;
  - the golden chunk among 3–4 distractor chunks of other documents (keep the golden chunk in a share P of the examples; the best P depends on the dataset (40 %, 60 % or 100 % in RAFT §4.4);
    start with about 80 % and tune it on the validation split);
  - the answer, which quotes the source and cites `[DOC-ID §section rev]`, or abstains.
- **Effort.** Engineer 1 PD.

### S3.5 · Check and filter

- [ ] **Executed.** Recipe `check.yaml`:
  1. Glue operator `quote_check`: every quote occurs verbatim in the golden chunk, and every ID, number and
     unit of the answer occurs in it.
  2. `llm_condition_filter` with a judge of another model family through Ollama, asking: "Is the answer fully
     supported by the passage?"
  3. `document_minhash_deduplicator` on the questions.
  4. Glue: decontaminate against the evaluation set with Ollama embeddings and a similarity threshold.
- **Compute.** The judge takes about as long as the generation.
- **Effort.** Engineer 1–2 PD.

### S3.6 · Human review

- [ ] **Executed.** Experts review 100–300 samples per template.
  - Accept at 90–95 % correct or better (judgement).
  - Otherwise fix the prompt and repeat S3.2–S3.5 for that template.
- **Effort.** Experts 2–4 PD per round, at 1–2 minutes per sample.

### S3.7 · Mix and place

- [ ] **Executed.**
  1. Mix in general instruction data with tool-use examples, a licensed set prepared on the connected host.
     ChipNeMo used 1.4k domain examples within 128k general ones.
  2. Write `sft.jsonl` into `[research.ui] data_dir`.
  3. Record a manifest: SHA-256 of every file, source document list, teacher, judge and recipe versions.
- **Effort.** Engineer 0.5 PD.

### S3.8 · Train

- [ ] **Executed.** Use the MS-SWIFT web UI with Train Stage `sft` (the default):
  - LoRA on the instruct model, 1–2 epochs;
  - `max_length` at least 3,072. The slider defaults to 1024 and truncation to `delete`, which drops over-long rows without
    notice (`swift/ui/llm_train/dataset.py:69`). A RAFT example is about 2,000–2,500 tokens. In the training log, check that
    the encoded row count matches the input;
  - evaluation during training with `--eval_use_evalscope` on the validation split (S1.9), as a `general_qa` file in
    `config/research/datasets/`. The held-out set is used only in S2.4 and S3.9.

  On 16 GB:

  | Model | Tuning type | Condition |
  | --- | --- | --- |
  | 4B | LoRA on bf16 weights | Fits today |
  | 8B | QLoRA | **Needs G3**: bitsandbytes in the worker |
- **Compute.** About 30,000 examples × 2,500 tokens = 75M tokens per epoch. The earlier 1,500-token estimate (45M) is
  scaled by 2,500 / 1,500 = 5/3; 2,500 is the RAFT example of S3.4 [E]:

  | Model | Time per epoch [E] | 1–2 epochs [E] |
  | --- | --- | --- |
  | 1.5B | 7–18 h (4–11 h × 5/3) | 7–37 h |
  | 4B | 20–50 h (12–30 h × 5/3) | 20–100 h |

  The pilot totals use the 4B model.

- **Disk.** Adapters are small; keep 3–5 checkpoints.
- **Effort.** Engineer 1 PD plus monitoring.

### S3.9 · Export and measure

- [ ] **Executed.**
  1. `loaf research export --as kb-sft`.
  2. `loaf research measure kb-sft --dataset eval-mcq.jsonl` for the closed-book multiple-choice part (a `general_mcq` file
     in `config/research/datasets/`, S1.9).
  3. Repeat S2.4 with `kb-sft:latest` and the same knowledge bases.
  4. Run the general regression set (needs G7 for scoring inside loaf).
- **Compute.** Export under 1 h on CPU; measurement 2–5 h on GPU.
- **Effort.** Engineer 1 PD; experts 1–2 PD of grading.

**Stage 3 gate:** the SFT model with retrieval beats S2.4 on held-out documents, by more than the spread
between two runs, without a general regression. Then the administrator grants access in Open WebUI.

## Stage 4 — CPT pilot

### S4.1 · CPT corpus

- [ ] **Executed.** `cptbuild.py` takes the train split of `clean.jsonl` and builds `cpt.jsonl` from:
  - documents, each with a header line;
  - code concatenated per repository in dependency order, with path headers (imports, `use` and `library`
    clauses, packages before entities);
  - PCB summaries;
  - requirement records;
  - about 10 % replay: a FineWeb-Edu slice and a StarCoderData slice, pinned and transferred in S0.3.

  Each record is `{"messages": [{"role": "assistant", "content": "..."}]}`.
- **Optional rephrasing.** If the corpus is small, the teacher rephrases each document 1–2 times through
  Ollama (glue prompt). 70M tokens take about 30–80 h on 16 GB; plan a bigger GPU for this.
- **Effort.** Engineer 2–3 PD.

### S4.2 · Base model

- [ ] **Executed.** Add the 0.5–1.5B base checkpoint and its matching instruct checkpoint of the chosen
  family as research models, then `loaf download models`.
- **Effort.** Engineer 0.5 PD.

### S4.3 · Run CPT

- [ ] **Executed.** Run CPT in the MS-SWIFT web UI of the research namespace, which keeps the checkpoints below `ui/`:
  1. Training tab: Train Stage `pt`, base model `/models/BASE`, dataset `/data/cpt.jsonl`, `use_chat_template` unchecked.
  2. Fields: tuner full, dtype bfloat16, `max_length` 4096, learning rate 1e-5, warm-up ratio 0.01, 1 epoch, batch size 1,
     gradient accumulation 16, gradient checkpointing on.
  3. Other params, for the options that have no field: `--loss_scale all --truncation_strategy split`, and
     `--save_only_model true` if the pinned UI has no field for it. Check the field list against `swift pt --help` of
     4.6.2 [L].

  The equivalent command that the UI runs (sketch):

  ```bash
  swift pt --model /models/BASE --dataset /data/cpt.jsonl \
    --tuner_type full --torch_dtype bfloat16 --max_length 4096 --truncation_strategy split \
    --use_chat_template false --loss_scale all --learning_rate 1e-5 --warmup_ratio 0.01 \
    --num_train_epochs 1 --per_device_train_batch_size 1 --gradient_accumulation_steps 16 \
    --gradient_checkpointing true --save_only_model true --output_dir /runs/output/cpt-pilot
  ```

  Without flash-attn there is no packing (G3).
- **Compute.** About 85M tokens:

  | Model | Time [E] |
  | --- | --- |
  | 0.5B | 3–7 h |
  | 1.5B | 9–21 h |

- **Disk.** Each 1.5B full checkpoint is about 3 GB with `save_only_model`.
- **Effort.** Engineer 1–2 PD plus monitoring: loss, held-out perplexity.

### S4.4 · Restore chat, then SFT (needs G4)

- [ ] **Executed.**
  1. Compute the instruction residual: CPT base + (instruct − base). This needs a merge tool, or about 30
     lines of PyTorch with author approval.
  2. Register the result as a research model.
  3. Train the S3.8 SFT on it.
- **Compute.** The merge takes minutes on CPU; SFT as in S3.8.
- **Effort.** Engineer 1–2 PD.

### S4.5 · Compare

- [ ] **Executed.** Export and measure as in S3.9. Compare against the stage 3 model of the same size:
  - closed-book;
  - with the knowledge bases;
  - on code and VHDL tasks;
  - on the general regression set.
- **Effort.** Engineer 1 PD; experts 1–2 PD.

**Stage 4 gate:** CPT + SFT with retrieval beats SFT with retrieval by more than the spread between two runs,
without regression. Otherwise stop here and keep stage 3.

## Stage 5 — Scale-up (optional)

- [ ] **S5.1 · GPU.** An on-premises 80 GB GPU server. Use a rented cloud GPU only for data that every reader
  outside the organisation may see (SYS-2): training data leaves the offline perimeter. 8B × 300M tokens takes about
  1.5 GPU-days on A100-class GPUs (GPU time summed over the GPUs; wall-clock is shorter on 2–4 GPUs); full training of 8B needs 2–4 GPUs (evaluation §5.3).
- [ ] **S5.2 · Repeat S4.1–S4.5 at 7–8B.** Export to Q4_K_M (about 5 GB) or Q8_0 (about 8.5 GB) for the
  16 GB host.
- **Effort.** Engineer 5–8 PD; experts 2–3 PD.

## Effort and resources in total

Reference pilot, first pass. All figures [E].

| Stage | Engineer | Experts | Data owner, author | GPU (4070 Ti SUPER) | Calendar |
| --- | --- | --- | --- | --- | --- |
| 0 Decide and prepare | 4–6 PD | 10–16 PD | 1.5–2 PD | — | 2–3 weeks |
| 1 Convert and clean | 7–11 PD | 0.5 PD | 1.5–3.5 PD | 5–25 h (or 1–4 days CPU) | 2–3 weeks |
| 2 Retrieval baseline | 4–6 PD, plus G5 work | 1–2 PD | — | 3–9 h | 1–2 weeks |
| 3 SFT | 9–13 PD | 3–10 PD | Release | 31–130 h | 3–5 weeks |
| 4 CPT pilot | 6–9 PD | 1–2 PD | Approval of G4 | 10–40 h (+30–80 h rephrasing) | 2–4 weeks |
| **Pilot, stages 0–4** | **30–45 PD** | **16–31 PD** | **3–6 PD** | **about 50–205 h** | **about 10–17 weeks (2.5–4 months)** |

Stage 3 GPU: 11–30 h for generation, judging, teacher tasks and measurement (S3.2–S3.5, S3.9), plus 20–100 h of 4B
training for 1–2 epochs (S3.8). The pilot total is the sum of the stage ranges, rounded to 5 h.

Later baselines reuse the scripts, recipes and evaluation set. They cost about a third of the engineer
effort, plus the expert review of new samples.

[Evaluation](llm-research-local.md) · [Research to-do](../proposals/llm-research-todo.md) ·
[Development workflow](../specification/development.md)
