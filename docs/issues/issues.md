# Problems to resolve

### Problems to resolve (do not remove header)

No open problems. Issues 27–30 were fixed on 2026-12-18.

### Deferred items

+ [Deferred Ministral tool calls](../records/archive.tar.gz)

### Static analysis warnings

### Complexity audit

+ `cli.main` (836 lines) parses, validates, plans and dispatches every mode in one block, with the research UI
  preparation in two branches. Proposed: one handler per mode that receives Scope and Compose; locking in one wrapper.
+ `cli.plan` (155 lines) combines three tri-state service flags with stop/recreate sets. Proposed: one
  `OptionalServices` value computed once.
+ `transfer.py` (3186 lines) mixes archive validation, Docker volume I/O and review tables. Proposed: split into three
  modules.
+ `training.py` runs three Python programs from strings in the Ollama image, and `checkpoint_kind` repeats
  `export.py`'s checks. Proposed: ship them as files and share one checkpoint classifier with `export.py`.
