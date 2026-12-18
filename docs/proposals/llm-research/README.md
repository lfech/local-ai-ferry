# LLM research: proposals and evaluations

Hub for the research platform, its implementation to-do and author test, the research UI Luntu, and the evaluation of
training on an engineering knowledge base with its pilot to-do. Each topic is explained in one document; the other
documents link to it. The life-cycle records are the [development record](../../records/development.md) and the
[verification record](../../records/verification.md).

## Reading order

1. This hub: status, evidence marks, experiment host, glossary and open author decisions.
2. [Platform](platform.md): goal, services, roles, volumes and the requirement areas of the research platform.
3. [Luntu](luntu.md): the research web UI: evaluation, decisions, design, the first version (M0) and its contract.
4. [Implementation to-do](todo.md): milestones and phases with their checks.
5. [Author test](author-test.md): the Luntu test on the GPU host, step by step.
6. [Knowledge-base evaluation](knowledge.md): whether and how a local model can learn from an engineering knowledge base.
7. [Pilot to-do](pilot.md): steps S0 to S5 of the knowledge-base pilot.

## Status

| Document | Kind | Status on 2026-12-18 |
| --- | --- | --- |
| [platform.md](platform.md) | Design | In force. Researchers train in Luntu; MS-SWIFT is a command-line tool |
| [luntu.md](luntu.md) | Evaluation, decisions and design | Decided in part on 2026-12-18; M0 in implementation |
| [todo.md](todo.md) | Implementation to-do | Items with check marks; open items as marked |
| [devstate.md](devstate.md) | Development state of Luntu M0 | CPU-verified and audited 2026-12-18; waits for commit and the author test |
| [author-test.md](author-test.md) | Test procedure | Not yet run on the GPU host |
| [knowledge.md](knowledge.md) | Evaluation | For the author's decision; nothing implemented |
| [pilot.md](pilot.md) | To-do for the evaluation | Waits for the author's decisions (below) |

## Evidence marks

Every fact in these documents carries one of these marks, or cites its source.

| Mark | Meaning |
| --- | --- |
| **[P]** | Paper, official documentation or source read |
| **[A]** | Abstract, search result or third-party claim only |
| **[L]** | Checked locally: in the pinned images `loaf/swift` (MS-SWIFT 4.6.2) and `loaf/open-webui` (Open WebUI 0.13.4 slim), or in this repository |
| **[X]** | Experiment on the experiment host (below) in a separate `rx` namespace. No [X] result is recorded in these documents yet |
| **[E]** | Own estimate or calculation, to be measured |

## Experiment host

The experiment host is the development host with 4 CPUs, 7 GB RAM and no GPU. [X] experiments run there in a separate
`rx` namespace. The author's GPU host has an NVIDIA RTX 4070 Ti SUPER (16 GB); GPU figures marked [E] refer to it.
The [author test](author-test.md) runs on the GPU host in disposable namespaces of a copy of the checkout.

## Glossary

| Term | Meaning |
| --- | --- |
| loaf | The `loaf` CLI of this repository. It prepares, serves and transfers Ollama and Open WebUI with Docker Compose |
| Luntu | Loaf Unified Training UI: loaf's research web UI. A runner starts MS-SWIFT jobs from fixed templates |
| Runner | `luntu-runner`, the only research service that holds the Docker socket |
| Gate | `research-ui-gate`, the sign-in on loopback in front of Luntu |
| MS-SWIFT | ModelScope's training framework, pinned at 4.6.2 in `loaf/swift`. Used as a command line (`swift pt`, `swift sft`) |
| EvalScope | Evaluation library that `loaf research measure` uses |
| Ollama | The only chat engine. It serves GGUF chat models |
| Open WebUI | The chat application for users |
| OpenLIT | The dashboard for chat traces, for administrators |
| Research store | The `models-research` volume with the safetensors research models |
| GGUF, safetensors | The chat-model format served by Ollama, and the research-model format of MS-SWIFT and vLLM |
| CPT | Continued pre-training: next-token training on raw domain text (`swift pt`) |
| SFT | Supervised fine-tuning on instruction and answer examples (`swift sft`) |
| LoRA, QLoRA | Low-rank adapter training. QLoRA trains LoRA on a quantized base and needs bitsandbytes, which the worker lacks (G3) |
| RAFT | SFT format: the question, the golden document among distractors, and an answer that quotes the source |
| RAG | Retrieval-augmented generation: the model answers from chunks retrieved at query time |
| Replay | General text mixed into CPT or SFT data so that the model keeps its general ability |
| DPO, GRPO | Preference training and verifier-reward training (P3 methods) |
| Typed job | A request of a fixed type and schema (train `pt`, train `sft`, download). Luntu asks the runner for nothing else |
| Lease | The runner's rule that one training job at a time gets a GPU (RES-3) |
| Golden chunk, distractor | The source passage that answers a RAFT question, and a passage that does not |
| M0 | The first version of Luntu ([luntu M0](luntu.md#m0--first-version)) |
| P0 to P4 | Phases of the [implementation to-do](todo.md) |
| G1 to G10 | Gaps in loaf that the knowledge-base evaluation lists ([knowledge §12](knowledge.md#12-gaps-in-loaf-and-decisions-for-the-author)) |
| I12 | Author decision of 2026-12-14: an export stops chat serving only for the import. See the [resolutions](../../issues/resolutions.md) |

## Open author decisions

One line per open decision. The argument for each is in the linked section.

- **Goal of the knowledge base**: exact facts, domain fluency for code and VHDL, or both ([knowledge §12, question 1](knowledge.md#12-gaps-in-loaf-and-decisions-for-the-author)).
- **80 GB GPU** for a 7–8B CPT: rent or buy, given that data stays local ([knowledge §12, question 2](knowledge.md#12-gaps-in-loaf-and-decisions-for-the-author)).
- **Open WebUI image and reranker**: slim with pgvector and docling-serve, or the full image (G5) ([knowledge §12, question 3](knowledge.md#12-gaps-in-loaf-and-decisions-for-the-author)).
- **Data preparation and SFT generation**: inside loaf (G1, G2) or outside, with loaf accepting finished datasets ([knowledge §12, question 4](knowledge.md#12-gaps-in-loaf-and-decisions-for-the-author)).
- **Code and marking policy**: third-party, contractor and copyleft code, and files with classification markings ([knowledge §12, question 5](knowledge.md#12-gaps-in-loaf-and-decisions-for-the-author)).
- **Converter licences**: Docling alone, or also Marker's and MinerU's terms ([knowledge §12, question 6](knowledge.md#12-gaps-in-loaf-and-decisions-for-the-author)).
- **Reference model family**: base and instruct checkpoints of one Apache-2.0 family ([knowledge §12, question 7](knowledge.md#12-gaps-in-loaf-and-decisions-for-the-author) and [§11.7](knowledge.md#117-choice-of-model-family)).
- **Gaps G1 to G10**: which become loaf work ([knowledge §12](knowledge.md#12-gaps-in-loaf-and-decisions-for-the-author); the pilot's first step is [S0.1](pilot.md#s01--decisions)).
- **Luntu decisions 5 to 10**: teacher engine, knowledge publishing, OpenLIT, shipped defaults, licences, roles ([luntu §10](luntu.md#10-decisions-for-the-author)).
- **Luntu requirement changes not yet in the specification**: SRV-1, IMG-3, CFG-7, BAK-4 and RST-5 ([luntu §9](luntu.md#9-requirement-changes)).
- **Later Luntu requirements LUN-1 to LUN-15**: roles, file routing, review queue, knowledge index, release requests ([luntu §9](luntu.md#later-phase-proposals-lun-1-to-lun-15)).
- **First supported model, device and quantization combination**, the training GPU budget and the acceptance fixtures: [todo, before implementation](todo.md#before-implementation).
- **Shared resources and learning consent**: [todo P0.3](todo.md#p03--prove-the-privacy-boundary) and [P0.4](todo.md#p04--organizational-groups-and-resource-acls).
