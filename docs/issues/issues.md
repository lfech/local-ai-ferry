# Problems to resolve

### Problems to resolve (do not remove header)

27. **`loaf model rm` shows Ollama's terminal control codes** (author-test rehearsal 2026-12-18). Removing
    `ferry-m0:v1` printed `[?2026h[?25l…deleted 'ferry-m0:v1'`: the progress output of `ollama rm` reaches the
    terminal raw. Proposed fix: capture the output of `ollama rm` and print only its result line.

28. **`loaf model rm` of a kept export names `models.ini`** (same run). After removing `ferry-m0:v1` it says "An entry
    in models.ini would bring it back with the next loaf download", but the model came from `research keep`, not
    from `models.ini`. Proposed fix: print that hint only for names that `models.ini` lists.

29. **The batch estimate assumes rows of the full `max_length`** (same run). With 30 short rows the Batch box estimated
    21.2 GiB per GPU for batch 4 on a 16 GB card, while the run used 1.3 GiB, and the plan still reported
    `fits: true`. Proposed fix: estimate from the dataset's longest row (capped at `max_length`), or label the value
    "upper bound at max_length".

30. **Cancel waits for the worker's stop timeout** (same run). After "Cancel run" a training worker logged for about
    20 s before the status became `cancelled`; the cancel request blocks for that time. Proposed fix: check whether
    the worker ignores SIGTERM and shorten the stop timeout, or answer the request at once with a `cancelling` state.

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
