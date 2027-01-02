# Problems to resolve

[Resolutions](resolutions.md) · [Development workflow](../specification/development.md#issue-fixing)

Entry format: a numbered item under the heading with the problem, its evidence (file or command) and a proposed fix.

### Problems to resolve (do not remove header)

1. **(Moot: M13 step-search was withdrawn on 2026-12-31.) The bridge gives optimizer modules no closure over the batch.** M13 step-search (ZFO, 2610.02190) therefore
   captures the training forward's inputs with a forward pre-hook and evaluates φ(0) again, and takes the slope as a
   central difference, because the trainer's gradient is clipped and scaled for gradient accumulation. That costs one
   forward pass more per step than the paper and leaves out its third-order models. Evidence:
   `python-package/src/lotse/modules/step_search.py` (class docstring). Proposed fix: `swift_bridge` builds
   `run.batch_loss()` around `trainer.compute_loss(model, inputs, num_items_in_batch)` and passes the gradient norm before
   clipping to `before_step`; then step-search reuses φ(0) and the backward pass's slope.
2. **The screen's gain ratio is undefined where the plain run's gain is negative.** At the learning rate 5e-5 the
   first three plain runs of screen 1 lost 0.57 to 0.84 nats on the held-out answers; the rule "gain at least 0.97 ×
   plain" then has no meaning, and the harness gives no verdict for that rate. Evidence:
   `data/runs/screen-1/plain/lr5e-05/seed*/result.json`. Proposed fix, for the author to decide before the next screen:
   compare gains as differences (arm − plain ≥ −0.03 × |plain at its best rate|) instead of ratios.
3. **MS-SWIFT 4.6.2 pins `trl<1.0` and `transformers<5.27.0`.** A TRL 1.x backend could not share the `loaf/swift`
   image. Evidence: [backend survey](../reports/backend-survey.md#findings-for-the-issue-list). Proposed fix: decide
   on a second backend first (author), then give it its own image.
4. **MS-SWIFT changes behaviour in patch releases (4.6.1, 4.6.2).** Evidence: the same report. Proposed fix: pin the
   exact MS-SWIFT version in `loaf/swift` and name it in the manifest's tested version (ferry side; author approval
   needed for the ferry requirements).
5. **Licences of candidate backends.** Axolotl's plugin layer is under the Axolotl Community License, not Apache-2.0.
   Unsloth mixes AGPL-3.0 and LGPL-3.0 into its core. Evidence: the same report. Proposed fix: no dependency on either
   without a licence check against Local AI Ferry's [commercial use](../../loaf/commercial-use.md).
6. **torchtune is unmaintained and Megatron-Bridge is read-only (since 2026-12-21).** Evidence: the same report.
   Proposed fix: plan on neither.

7. **(Fixed 2027-01-01, P1-H: replay cuts its rows to `max_length`; a "Dataset filtered" line fails the run.) Replay rows longer than `max_length` are dropped silently.** MS-SWIFT's default `truncation_strategy delete`
   removed 41 of 45 and 213 of 225 replay rows in triage 1, so the nominal 5 % and 25 % replay were about 0.4 %
   and 1.3 %. Evidence: the triage-1 `train.log` of the M20 arms (found by the system engineer while designing R1).
   Proposed fix: `replay` cuts its rows to `max_length` itself, or sets `truncation_strategy right` for its rows;
   R1 works around it with a per-arm `truncation_strategy right`.
8. **(Closed 2027-01-01, P1-H2: settle-stop keeps only its freeze form.) settle-stop's stop on measured forgetting
   could not act before `start`.** The form and the instrument it read were removed by the author's decision.

9. **(Fixed 2027-01-01, P1-H: end-of-training metrics go to `lotse-record.json`.) A metric reported in `on_train_end` never reaches the training log.** A value reported after the last log line
   was missing from every R1a `train.log` and only in the checkpoint's `lotse.json`. Proposed fix: flush
   Lotse's metrics once at the end of training, or record end-of-run metrics in `lotse-timing.json`.

10. **Triage does not compare backend settings across an envelope.** `mixed_arms` compares only cells of the same arm name, so an experiment scored against another experiment's plain envelope with different `backend_settings` is not refused (triage.py:192-207). Proposed fix: refuse when the cells read against one envelope differ in backend settings. (Audit re-check, 2027-01-01.)
11. **No GPU test covers Liger's default path.** The `--swift` tests use a float32 tiny model, which is outside the default scope, so only the manual run in `data/p1-s3/` shows the default applying. Proposed fix: a bf16 Qwen3 GPU test with default settings that checks the "Liger RMSNorm, RoPE, SwiGLU" log line and `backend_settings` liger "on". (Audit re-check, 2027-01-01.)

### Deferred items
