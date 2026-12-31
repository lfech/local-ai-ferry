# Lotse in Luntu: layout in the workflow and drafted specification

[Project overview](../../README.md) · [Advanced training](advanced-training.md) ·
[Requirements](../specification/requirements.md#9-research) · [Research guide](../research.md#trainings-and-their-stages)

2026-12-31 · **System engineer decision and drafted specification wording, awaiting the author's review.** This file does
not change the requirements: [the drafted wording](#drafted-specification-wording) goes into `requirements.md` only after
the author approves it. Lotse is the optional training backend in the separate project `lotse`
(`python-package/src/lotse`, design in `docs/proposals/collateral-aware-training.md` of that project).

## The author's decisions that this builds on

As relayed by the team lead on 2026-12-31. They are not in [resolutions](../issues/resolutions.md); this file does not add
them there.

| Id | Decision |
| --- | --- |
| D1 | loaf can load Lotse's modules, and admins of a loaf installation can provide their own plugins (a folder named by `LOTSE_PLUGINS`; each plugin file has a literal `MANIFEST`; plugins are marked `"source": "plugin"`, `"plugin": "<file>"`). Specification changes as far as necessary are approved. |
| D2 | Lotse is mounted into the existing MS-SWIFT image (no new image) and installed without rebuilding big images. |
| D3 | Lotse is off by default: `[luntu] lotse = false`. |
| D4 | Presets include the Lotse options. They stay editable while Lotse is disabled on the server, and the UI shows that it is disabled. |
| D5 | The reference text (the general text that measures forgetting) is a configurable dataset chosen from Luntu's datasets. Khan Academy (cosmopedia) is only an example in the docs. |
| D6 | Luntu offers the modules that Lotse marks `ready`; experimental ones are behind a toggle. Each module shows its probable advantages and disadvantages as short info text (manifest `pros`, `cons`). Lotse decides which modules are ready. |
| R1 to R4 | Accepted recommendations: R1 a Lotse line on the step card that opens a panel shaped like the training loop; R2 modules that do not fit the training type are shown disabled with the reason, never removed silently; R3 jobs carry a `lotse` block that survives repeat and resume and is recorded in the run manifest (RUI-14); R4 the metrics view learns the `lotse_*` metrics. |

## Decision

**System engineer decision (2026-12-31), for the author's review.** Lotse has **one place to choose** and many places
that only show what was chosen and what happened:

1. **Choose in the Train stage, on the step card.** A quiet *Lotse* line sits between the step's settings and its plan
   text and opens the *Lotse panel*. This is the only place to choose modules for a step. The preset editor uses the
   same line and panel for a preset, and Configuration holds the server switch and the plugin folder. Nothing else
   edits Lotse.
2. **Training type first, modules second.** The recipe picker never filters by modules. The panel offers what fits
   the type. Changing the type removes the modules that no longer fit and names each one with its reason.
3. **Show, never hide silently.** Lotse's stage decides what is listed: `ready` always, `experimental` after the
   toggle, `planned` never. Fit decides what can be chosen: a listed module that does not fit stays visible, disabled,
   with the reason.
4. **Off adds nothing to a plain step.** While Lotse is off on the server, only steps and presets that already hold
   modules show Lotse, marked *off on this server*. Such a step does not start until its modules are removed or an
   admin switches Lotse on.
5. **What runs is what is shown.** A job either runs its modules or is refused. Every run, checkpoint, chart and
   comparison that Lotse touched says so.

### Where Lotse appears, stage by stage

| Place | What it shows | Reuses |
| --- | --- | --- |
| Data stage (`DatasetsPanel`) | Nothing new. A dataset's preview lists, under where it is used, the steps that use it as reference text. | `loadUses` in `DatasetsPanel.svelte` |
| Train stage, recipe picker (`RecipePicker`) | Only when it changes the type of a step that holds modules, the buttons that would drop modules say so (`drops Damped output head`), like `over your GPU`. | `.small.warn` inside `.opt` |
| Train stage, planned step (`TrainStep`) | The Lotse line: modules, reference text, *experimental* and *off on this server* marks, Change… and an info symbol. Under it, the notice of modules taken out. In the plan text, one line on what Lotse adds (statistics before, pull-back after). Lotse's refusals go into the step's problem list, so Start greys out as for any plan error. | `.lotse` row, `.notice`, `.facts`, `problems` with `Offer` |
| Lotse panel (`LotsePanel`, in `Modal`) | The loop as a flow: *Reference text* → *Before training* → *Every step* → *After training* (→ *Across runs*). Each module is a tile with a switch at its slot; a click opens its summary, parameters, pros and cons, papers and the reference text in a sidebar on the left. | `Modal`, `fieldset` groups, `DatasetOptions` |
| Advanced drawer (`AdvancedDrawer`) | No Lotse fields. A note says that a saved preset also keeps the step's Lotse modules. | existing note |
| Presets page, Expert | Each command tab (pre-training, fine-tuning, preference tuning) starts with the same Lotse line and panel. | `TrainStep`'s line as a shared snippet or component, `LotsePanel` |
| Presets page, lists | My presets and Built-in presets show one read-only line per command that holds a block. Editing goes through Edit. | `.row.saved`, `.pill` |
| Run card (`RunCard`), Jobs page, Checkpoints page | A pill `Lotse 3` in the detail line, with the module names as its title. | `.pill` |
| Run detail (`RunDetail`) | Facts: `Lotse 3 modules`. Progress phase: `Lotse: measuring the reference statistics`. A *Forgetting* chart second, after Loss. A *Lotse* card between Training and Log. The changed checkpoint is marked. | `.facts`, `phase`, `Chart`, `.card`, `CheckpointTable` |
| Evaluate stage (`CheckpointTable`), evaluation form | A *KL* column when a checkpoint has `lotse_kl`. The *changed by Lotse* mark. The evaluation form offers the step's reference text first, as `reference text of step N: shows forgetting`. | `CheckpointTable` columns, dataset select |
| Release stage | The checkpoint that Lotse changed after training is the default, labelled `(changed by Lotse)`, with a one-line note. | `export-checkpoint` select, `.small.muted` |
| Compare page | The side cards name the modules. A *Forgetting* chart is added. Finals show the KL at the end. *Settings that differ* gets one row per slot and one for the reference text. | `compare-side`, `Chart`, `compare-finals`, `compare-arguments` |
| Repeat and resume confirmations | A fact line with the modules and the reference text, and a note when the installed Lotse version differs from the run's. | `confirmAction` `facts` |
| System → Configuration → Research | `lotse` (switch) and `lotse_plugins` (folder), greyed through `depends`. Under the folder: the installed Lotse version, the plugins offered and the plugins left out, each with its reason. | generated settings rows |
| Sidebar, Overview, Images | Nothing. Lotse is neither a service nor an image nor a page. | — |

### Wireframes

**W1: the step card with modules** (Lotse on, `TrainStep`). The line has the quiet typography of the row above it.

```text
┌ ⠿ 4  Fine-tuning (SFT, LoRA) ──────────────────────────────────────────────────────────────── ✕ ┐
│ Base model ⓘ          Datasets ⓘ            Evaluation ⓘ              Epochs ⓘ   Batch ⓘ          │
│ [Result of step 3 ▾]  [pcb-qa v2 ✕][Change] [Hold out 5 % of the data▾] [3]      [auto: 4 × 8 …]  │
│ Learning rate [1e-4]  Max length [2048]  Global batch [16]  LoRA rank [8]  Stop early after [off] ⓘ│
│ ┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄ │
│ Lotse  Protected input directions · Fisher pull-back · Side-effect monitor                         │
│        on cosmopedia-khan.jsonl  [experimental]                                       [Change…] ⓘ │
│ 387 steps, about 5.19 M tokens, about 15.4 GiB per GPU, about 44 min.                              │
│ Lotse measures the reference statistics first (cached for this model and text) and pulls the      │
│ change back after training.                                                                        │
│ Takes the best checkpoint when the step evaluates, else the last one of step 3.                    │
│ [⚙ Advanced (2)]  or  [Preset ▾]                                                          [Start] │
└────────────────────────────────────────────────────────────────────────────────────────────────────┘
```

- The line lists the modules that take slots and the chosen instruments in loop order, then `on <reference text>` when
  a module reads it. The automatic instruments (statistics) and the module count are left out; the panel shows them.
- `[experimental]` appears once when any chosen module is experimental, `[Admin plugin]` when any is a plugin.
- `ⓘ` opens a new help topic `step.lotse`, not `step.advanced`.

**W2: the other states of the line**

```text
Lotse on, no module:          Lotse  Plain MS-SWIFT                                     [Choose…] ⓘ
Lotse on, nothing ready yet:  Lotse  Plain MS-SWIFT                                     [Choose…] ⓘ   (panel: W4)
Type changed:                 ⚠ Taken out for fine-tuning with LoRA: Damped output head (needs full
                                training); Old module (no longer offered by Lotse 0.2.0).            ✕
Reference text missing:       Lotse  Protected input directions · Fisher pull-back
                                     reference text: choose one                          [Change…] ⓘ
                              ✕ The reference statistics need reference text: choose it under Lotse.   (problem list)
Lotse off, step with modules: Lotse  Protected input directions · Fisher pull-back  [off on this server] [Change…] ⓘ
                              ✕ Lotse is off on this server, so this step cannot start with its modules.
                                Choose Plain MS-SWIFT under Lotse, or ask an administrator to switch Lotse on.
                                [Open Configuration]                                (Offer kind config, admins only)
Lotse off, step without:      (no Lotse line)
```

**W3: the Lotse panel, a flow of the training loop** (`LotsePanel` in `Modal`, about 1180 px wide). Layout chosen by
the author on 2026-12-31: every module is a tile at its place in the loop, with its own switch; a click opens all
about it in a sidebar on the left. The example is a fine-tuning step with LoRA, the experimental modules shown and
M3 open.

```text
┌ Lotse · step 4 · Fine-tuning (SFT, LoRA)        [x] Show experimental modules (14)   Lotse 0.1.0   ✕ ┐
│ MS-SWIFT's training loop from left to right; each tile is a module where it works. A place holds one   │
│ module, so switching one on switches the other off. Greyed tiles do not fit fine-tuning with LoRA. ⓘ  │
├──────────────────────┬──────────────────────────────────────────────────────────────────────────────┤
│ M3 Protected input ✕ │ REFERENCE TEXT    BEFORE TRAINING      EVERY STEP          AFTER TRAINING      │
│ Update direction ·   │ ┌ M0 Reference ┐  ┌ Data ──────────┐   ┌ Loss ──────────┐   ┌ Result ────────┐  │
│ every step [exper.]  │ │ statistics ◉ │→ │ M6a … ○        │ → │ M10 … ○        │ → │ M17 … ○        │  │
│ (◉) On               │ │ On khan.jsonl│  │ Only for pt    │   │ M9 … ○ (greyed)│   └────────────────┘  │
│ Keeps the LoRA down  │ │ auto, for M1,│  ├ Where to train ┤   ├ Update dir. ───┤   ┌ Pull-back ─────┐  │
│ factor A orthogonal… │ │ M3, M5       │  │▐M1 Placement ◉ │   │▐M3 Protected ◉▌│   │▐M5 Fisher …  ◉ │  │
│ SETTINGS             │ └──────────────┘  │ P Freeze … ○   │   │ M14 … ○        │   └────────────────┘  │
│ Protected energy 0.95│                   │   [Admin plugin]│  ├ Optimizer ─────┤   ┌ Target model ──┐  │
│ + May cut forgetting │                   ├ Adapter start ─┤   │ Classical: AdamW│  │ M4 Grafting ○  │  │
│ − May learn less     │                   │ M11 … ○        │   │ M2 … (greyed:  │   └────────────────┘  │
│ PAPERS arXiv …       │                   └────────────────┘   │ needs full)    │                       │
│                      │ ┄ Instruments ┄ M7 Side-effect monitor ○ ┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄  │
├──────────────────────┴──────────────────────────────────────────────────────────────────────────────┤
│ 4 modules chosen, the reference statistics added automatically.   [Plain MS-SWIFT] [Cancel] [Apply]  │
└─────────────────────────────────────────────────────────────────────────────────────────────────────┘
```

- **Stages:** Reference text → Before training → Every step → After training, with arrows; *Across runs* only when it
  holds a listed module. Below 900 px the stages stack with ↓ arrows.
- **Places come from the manifest only:** a stage's groups are the manifest's `slots` of that phase in manifest
  order; a module without a slot is placed by its `hooks`. No module id appears in the layout, so admin plugins and
  modules of other repos land at their place, marked `[Admin plugin]`. A group shows "Classical: …" while none of its
  tiles is on.
- **A tile:** a button (number, title, `[experimental]`, `[Admin plugin]`, a two-line subtitle: the summary, or the
  reason when it does not fit) and a real checkbox switch. A tile that does not fit stays visible, greyed and
  disabled. Switching a tile on in a group that holds one module switches the other off with the existing notice.
  The automatic statistics tile opens the loop; its switch is disabled and its subtitle names the reference text and
  the modules that need it.
- **Sidebar:** a click on a tile opens, on the left of the panel, where the module works, its switch, the reason if it
  does not fit, the summary, its parameters with `ⓘ`, range and default, every `pros` (+) and `cons` (−) line, its
  cost, what it needs and fits, every paper as a link and, for a plugin, `Provided by an admin of this server as
  <file>`. The tile stays highlighted. The same tile, ✕ or Escape closes the sidebar and returns focus to the tile;
  the next Escape closes the panel. Below 900 px the sidebar is a full-width sheet over the diagram.
- **Reference text:** its own first stage. The selector is in the sidebar of the statistics tile and of every module
  whose manifest marks `reads_reference`. Rules under [Reference text](#reference-text).
- **Instruments:** a choosable instrument (the monitor) is a tile on the dotted line under the flow; an instrument that
  a module needs is added automatically.
- **Experimental:** the header toggle shows or hides experimental tiles; a chosen one stays visible. Planned modules
  are never shown.
- **Footer:** Apply checks everything first (unchanged). Plain MS-SWIFT empties the choice; Cancel keeps the old one.

**W4: panel states.** The body shows one message instead of the flow when nothing is listed. The off band sits
under the header.

```text
Nothing listed:  No module of Lotse 0.1.0 is marked ready yet. 14 experimental modules can be tried:
                 [Show experimental modules]
Lotse off:       ⚠ Lotse is off on this server. You can choose modules and keep them in the step and in presets;
                   a step starts with modules only after an administrator switches Lotse on. [Open Configuration]
```

**W5: changing the type of a step with modules** (`RecipePicker` with `change`).

```text
│ Fine-tuning (SFT)   The core step          QLoRA            LoRA             Full              │
│                                            [from 6.1 GiB]   [from 8.6 GiB]   [from 19 GiB]     │
│                                            drops Damped     drops Damped                       │
│                                            output head      output head                        │
```

**W6: presets.** The Expert tab and a row of My presets.

```text
Every argument ⓘ
[Continued pre-training 3] [Fine-tuning 5] [Preference tuning 0]
Lotse  Protected input directions · Fisher pull-back  on cosmopedia-khan.jsonl  [experimental]
       [off on this server]                                                       [Change…] ⓘ
Fits: about 15.4 GiB of 16 GiB …
▸ Model (3)   ▸ Training (5)   …                                        (SchemaForm, unchanged)

My presets
  Protect my facts   pre-training, fine-tuning                       [✎ Edit] [⤓] [🗑]
     Lotse · fine-tuning: Protected input directions · Fisher pull-back  [experimental] [off on this server]
```

**W7: System → Configuration → Research.** These rows are generated from the settings, like `sources_dir` and
`prepare`.

```text
lotse           [false ▾]  Offer Lotse's training modules in training steps. Builds no image. Off: steps
                           with modules do not start; presets keep their modules.
lotse_plugins   [        ] Host folder of admin plugins for Lotse: one <id>.py with a literal MANIFEST each.
                           Blank: none.
                           Lotse 0.1.0 · 1 plugin offered: freeze-early-layers (freeze_early_layers.py)
                           ⚠ 1 plugin left out: bad_loss.py: MANIFEST lacks slot
```

**W8: run detail** (`RunDetail`) of a finished step with modules.

```text
pcb-assistant / Run r7
Fine-tuning (SFT, LoRA)  ⓘ        [succeeded]                         [Train again] [🗑]
Model Qwen3-0.6B · Dataset pcb-qa v2 · batch 4 × 8 on 1 GPU · Lotse 3 modules
┌ Training ──────────────────────────────── step 387, epoch 3, loss 1.21 ┐
│ [Loss]   [Forgetting: KL to the start model on the reference text]     │
│          measured ── predicted ·                                       │
│ [Token accuracy]  [Learning rate]  [Gradient norm]  [GPU memory] …     │
└────────────────────────────────────────────────────────────────────────┘
┌ Lotse 0.1.0 ───────────────────────────────────────────────────────────┐
│ Reference text  cosmopedia-khan.jsonl  sha256 3f2a1c…  statistics from │
│                 the cache                                              │
│ Update direction  M3 Protected input directions  energy 0.95           │
│ Pull-back         M5 Fisher pull-back            kept share 0.5,       │
│                                                  applied to            │
│                                                  checkpoint-387        │
│ Instruments       M7 Side-effect monitor (last KL 0.021, predicted     │
│                   0.018) · M0 Reference statistics (auto)              │
└────────────────────────────────────────────────────────────────────────┘
Log …
Checkpoints   checkpoint-387 [changed by Lotse: pull-back]  eval loss 1.23 (before the change)
```

- While the job runs, the phase line shows Lotse's own phases: `Lotse: measuring the reference statistics`,
  `Lotse: pull-back`.
- Charts: `lotse_kl` (line) and `lotse_predicted_kl` (marks, label `predicted`) make one chart, second after Loss.
  Every other `lotse_*` key of the log gets a chart after the built-in ones. It is titled by the manifest's label once
  Lotse provides one, else by the key without its prefix.

**W9: compare, repeat, release**

```text
Compare, side card:    Lotse  Protected input directions · Fisher pull-back      (or: Lotse  none)
Compare, settings:     Lotse · Update direction   classical                 Protected input directions (0.95)
                       Lotse · Pull-back          classical                 Fisher pull-back (0.5)
                       Lotse · reference text     not set                   cosmopedia-khan.jsonl
Compare, finals:       KL to the start model at the end   0.41   0.03  [better]   (only with the same reference text)
Train again, facts:    Lotse: Protected input directions · Fisher pull-back; reference text cosmopedia-khan.jsonl
                       Lotse 0.1.0 ran it; 0.2.0 is installed: the modules may train differently.
Release, checkpoint:   [checkpoint-387 (changed by Lotse) ▾]
                       Lotse changed this checkpoint after training (pull-back); it is the result of the step.
                       Its evaluation values are from before the change: evaluate it again to compare.
```

### Rules for the implementation

#### Listing and fit

1. **Listing.** A module is listed when its stage is `ready`, when it is `experimental` and the toggle is on, or when
   it is chosen. `planned` modules are never listed, also not disabled. The toggle is kept per browser
   (`luntu-lotse-experimental`) and shared by the step panel and the preset panel.
2. **Fit.** A listed module that does not fit the step's command or method (from the recipe and its `tuner_type` and
   quantization overrides) is disabled with Lotse's reason. The rule is the same in every panel. A test runs every
   recipe of the mock against the real manifest: no fitting module may be disabled and no unfit module enabled. This
   class of bug made every type show "off".
3. **Type change.** `fitChoice` names every module that it takes out, also unknown and planned ones (`no longer offered
   by Lotse X`). It never drops one silently.

#### Reference text

4. The reference picker offers the datasets that the step's dataset picker offers (valid, imported, any format).
   The step's training and validation datasets are listed disabled, as `trains in this step` and `validates this
   step`. The step stores the dataset **id**, like `val_dataset`, so a rename keeps it. The run manifest records id,
   name and SHA-256.
5. When a module that reads reference text is chosen and the step has none, the panel suggests the reference text of
   the nearest earlier step (planned or run) of the same training, otherwise nothing. It never suggests the first
   dataset of the list.
6. Which modules read reference text comes from the manifest (see the [notes for Lotse](#notes-for-the-lotse-developer)).
   Until the manifest says so, it is every module that requires `statistics`.

#### Presets

7. **Applying a preset.** A preset without a `lotse` block leaves the step's modules alone. A preset with a block
   replaces them if it is an own preset, or adds its modules if it is built in (same slot: the preset's module wins),
   as both kinds already do with arguments. Saving a preset from a step always writes the block, empty included.
8. **Built-in presets** carry only `ready` modules. Luntu does not list a built-in preset whose modules are not all
   `ready`, so the mock's *Protect knowledge* (all experimental) is not listed with today's manifest.
9. **Preset files** carry the block per command without the reference text. On import the block is checked against
   the manifest, and the step then asks for the reference text.

#### Server off and refusals

10. **Off.** The manifest answers also while Lotse is off (`enabled: false`). A plan or job with modules gets the
    error `Lotse is off on this server, …` (W2). `offers.ts` maps it to the existing `config` offer. Repeat and resume
    of such a run get the same refusal.

#### Runs and checkpoints

11. **Changed checkpoints.** A module that changes or writes the final checkpoint after training (estimator,
    pull-back, transfer) leaves `lotse.json` in it. Luntu then marks that checkpoint, greys its training-time
    evaluation values with `before the change`, and makes it the step's result and the Release default instead of the
    best-evaluated one.
12. **Plan text.** The plan answer gets one `lotse.text` line, shown in `.facts`. It names the extra work before and
    after training and the extra passes per step that some modules add.

#### Separation and help

13. **No Lotse in the Advanced drawer or its YAML.** The drawer stays MS-SWIFT's schema (RUI-12). *Copy settings* in
    the run detail stays MS-SWIFT only.
14. **Help:** new topics `step.lotse` (the line), `lotse.panel` (panel header) and `lotse.reference`, and a guide
    section. Module texts come only from the manifest.

### Why

- The step card is where the training type, the model and the data are decided, and modules only make sense against
  those three. One line keeps the card's five settings (RUI-12) and makes the modules visible at a glance, because
  they change the result as much as the data does.
- One edit place per object (step, preset, server) follows the project's rule to explain and change each thing in one
  place, and it keeps validation in one component.
- The stage filter follows D6. Disabled-with-reason follows R2. Refusing to start while off follows the run manifest
  (RUI-14), which must record what ran. Hiding Lotse on plain steps while off keeps every default installation
  unchanged (D3, SYS-5's spirit).
- Every element reuses an existing Luntu pattern (quiet row, notice, problem list with Offer, Modal, fieldset groups,
  `i` popover, pill, facts, Chart, CheckpointTable column, confirm facts, generated settings rows). No new visual
  language is needed.

### Rejected alternatives

- Lotse as a sixth field of the step grid: it breaks the five settings of RUI-12 and squeezes several modules into one field.
- A Lotse button beside Advanced: it hides which modules run.
- Lotse settings in the Advanced drawer and its YAML (the Lotse proposal's idea): two edit places, and the drawer is MS-SWIFT's schema.
- A Lotse page in the sidebar: it shows modules away from the training type that decides their fit.
- Hiding a slot whose modules do not fit (the Lotse proposal's idea): it removes modules silently, against R2.
- Listing planned modules disabled: clutter. D6 offers ready modules.
- Running a step with modules as plain MS-SWIFT while Lotse is off (the current mock): the run would differ from its card and manifest.
- A Lotse line marked off on every step: it changes every default installation, because Lotse is off by default.
- Pros and cons folded under *About* (the current panel): D6 asks that each module shows them.
- Only the first pro and con visible: it cuts Lotse's text, and Lotse already keeps it at two lines each.
- The experimental toggle as a server setting or per account: it is a view filter, kept per browser like the sidebar (RUI-24).
- *Change…* on every row of My presets (the current mock): a second edit path besides Edit.
- A deployment-wide default reference text: datasets are private to their account (RUI-8). It is asked as [Q1](#questions-for-the-author).
- Suggesting the first dataset as reference text (the current panel): it can be the training data, which defeats the measurement.

### Risks

- **Nothing is `ready` yet** except the statistics instrument. The default panel shows the empty state (W4) until Lotse
  promotes modules. This is honest, and the toggle is one click away.
- **Plugins declare their own stage.** An admin plugin marked `ready` is listed without the toggle. It carries the
  *Admin plugin* mark, and the admin is responsible for it. This reads D6 as "the manifest decides".
- **Long panel** with experimental modules shown (about 6 tiles per stage). The stages scroll inside the Modal; with the sidebar open the flow scrolls sideways.
- **Memory estimate** (RUI-11) does not know Lotse's extra passes (M9, M13) or snapshots (M17). Out-of-memory retries
  cover it; the plan text names the extra work.
- **Two meanings of "reference":** the DPO reference model and Lotse's reference text. Luntu always says
  *reference text* for Lotse.
- **Changed checkpoints** carry stale evaluation values. Rule 11 marks them, and the Release default follows the change.
- **MS-SWIFT coupling:** Lotse uses MS-SWIFT 4.6's extension maps and trainer internals. The drafted LTS-2 refuses a
  job when the worker's MS-SWIFT version differs from the one that the Lotse release names.
- **Resume with a start module** (M11 curvature start) must not start the adapters again. That is Lotse's to handle;
  Luntu carries the block unchanged.

### How to verify

- **Mock** (`node mock/server.mjs`, `?lotse-demo`): `MOCK_LOTSE=0` shows the off states of W2 and W4 and blocks
  Start with the Offer. The default run shows W1 and W3.
- **Browser checks** (Playwright in the Luntu web tests):
  1. Every recipe against the real manifest checks listing and fit (rules 1 and 2).
  2. A type change names each module that it takes out, and the picker shows `drops …` first.
  3. The reference picker disables the step's own datasets and suggests only an earlier step's reference text.
  4. Presets: the Expert line, the read-only rows, the off pill, a built-in preset hidden unless all its modules are
     `ready`, and a preset file without the reference text.
  5. Run detail: the Lotse card, the Forgetting chart and the changed checkpoint. Compare rows and repeat facts.
- **A test keeps `mock/lotse-manifest.json` equal** to `python -m lotse manifest` of the pinned release, so the mock
  never drifts from Lotse.
- **Backend** (after the mock): the runner refuses a `lotse` block while off, for a planned or unknown module, an unfit
  module or a value out of range. The run manifest holds the fields of LTS-4.

## Drafted specification wording

**Drafted by the system engineer on 2026-12-31 for the author's review; not in force.** Minimal amendments of four
requirements and a new section 9.5 with eight requirements. Changed words are in bold.

### Amendments

- **RES-2** MS-SWIFT owns training and checkpoint evaluation (EvalScope during training); Luntu launches MS-SWIFT's
  command line with generated configurations, **or, for a step with Lotse modules, Lotse's launcher, which takes the
  same arguments and runs MS-SWIFT's own pipeline (LTS-1)**; loaf adds no training code of its own**: Lotse is a
  separate, pinned project that loaf only installs and mounts**; the CLI keeps only `loaf research measure` for the
  exported model, until MS-SWIFT's `swift eval` works offline without `opencompass` (then it is removed). *(D1, D2)*
- **SYS-7** Integration, not reimplementation: upstream features are used through configuration and thin glue, never by
  forking or patching upstream code. Luntu, loaf's own research UI, drives pinned upstream tools only through their
  command lines and configuration files**; Lotse (LTS-1) extends MS-SWIFT only at run time through its documented
  extension maps (optimizer, callback and loss) and changes none of its files**. *(D1, D2)*
- **RUI-10**, two insertions: "validates them against the pinned MS-SWIFT schema and a denylist **and their Lotse block
  against the Lotse manifest (LTS-4)**"; and after "and the job's output folder below `ui/`": "**; a training job with
  Lotse modules also mounts the installed Lotse release with the admin plugins read-only and the account's Lotse
  statistics cache below `ui/` writable (LTS-2)**". *(D1, D2; the mounts would otherwise be outside the worker template)*
- **RUI-27**, one insertion: "where an import refuses unknown or invalid arguments, built-in names, other keys **than a
  valid Lotse block (LTS-5)** and more than 100 kB per command". *(D4; a preset file with a `lotse` key would otherwise
  be refused)*

### New section

```markdown
### 9.5 Lotse

Lotse (Loaf Optional Training Steering Extensions) is a separate project of training modules for MS-SWIFT: each takes
over one step of the training loop or measures it. loaf installs one pinned release, and Luntu offers its modules
with the training type.

- [ ] **LTS-1** `[luntu] lotse` (default `false`; needs `[luntu] enabled`) switches Lotse. On, a training step may choose Lotse modules, and its worker runs `python -m lotse train COMMAND` with the MS-SWIFT arguments unchanged; a step without modules runs MS-SWIFT as before. Off, no job runs Lotse, a job with modules is refused with that reason, and a step without modules shows nothing of Lotse.
- [ ] **LTS-2** loaf carries one Lotse release, pinned by version and SHA-256, in its own release files and, while research is enabled, copies it without network into the `lotse/` subpath of the training volume before each start; training workers of the existing `loaf/swift` image mount it read-only, and a job's modules share a statistics cache per account below `ui/`. No image is built, rebuilt or patched for Lotse; switching it recreates only the Luntu services that read the switch; a `models-training` export carries the copy. A job with modules is refused when the worker's MS-SWIFT version is not the one that the release names.
- [ ] **LTS-3** Administrators add their own modules as plugins: each `<id>.py` with a literal `MANIFEST` in the host folder `[luntu] lotse_plugins` (blank by default: none; a relative path resolves like `sources_dir`). loaf copies these files with the release (LTS-2) into Lotse's `LOTSE_PLUGINS` folder and removes the copies of files that left the host folder. Lotse lists a plugin without running it and marks it `"source": "plugin"` with its file name; a broken plugin is left out, and the Configuration page names it with the reason. A plugin runs only in a training worker whose job chose it, with that job's rights.
- [ ] **LTS-4** A training job carries its modules, their non-default settings and its reference text (a dataset id) as a `lotse` block beside its arguments. The runner checks the block against the manifest for the job's command and method (one module per slot, parameter ranges; unknown and `planned` modules refused) and names every problem; repeat and resume carry it unchanged; the run manifest (RUI-14) records it with the Lotse version and SHA-256, the reference text's name and SHA-256, and the SHA-256 of every plugin file that the job uses.
- [ ] **LTS-5** A preset holds, per command, an optional `lotse` block: without one it leaves a step's modules as they are, an empty one takes them out, and a built-in preset adds its modules like its arguments and carries only modules that the manifest marks `ready`. Presets with a block stay editable while Lotse is off, and Luntu marks the block as off on this server. A preset file carries the block without the reference text, and its import checks the block against the manifest.
- [ ] **LTS-6** The reference text, the general text on which modules measure and limit forgetting, is one research dataset that the dataset picker offers the account, chosen per step or per preset; the step's own training and validation datasets cannot be it. Luntu suggests only the reference text of the nearest earlier step of the same training; loaf and Lotse neither build in nor download one.
- [ ] **LTS-7** Luntu takes the slots, modules, parameters with their ranges and help, and each module's `pros` and `cons` only from the manifest that the installed Lotse prints with its plugins, also while Lotse is off, and hard-codes no module. It lists the modules marked `ready`; those marked `experimental` after the switch "Show experimental modules", kept per browser, and while chosen; `planned` ones never. A listed module that does not fit the step's command or method is shown disabled with the reason. Every listed module shows its pros and cons, and a plugin is marked as an admin plugin.
- [ ] **LTS-8** A training step shows a Lotse line below its settings with its modules and reference text; the line opens a panel shaped like the training loop, with a column per phase and in it a group per slot that names MS-SWIFT's classical step first. The training type is chosen first and is never restricted by the modules; changing it takes out the modules that no longer fit and names each with the reason. Lotse is edited only there and in the preset editor, not in the Advanced drawer. A run with modules shows them, its reference text and the Lotse version in its card and detail; its charts add every `lotse_*` metric of the training log, `lotse_kl` with `lotse_predicted_kl` after the loss; the comparison of two steps lists their modules among the settings that differ; and a checkpoint that a module changed after training is marked, with its earlier evaluation values marked as measured before the change.
```

### Traceability

| Requirement | Author decision or accepted recommendation |
| --- | --- |
| RES-2, SYS-7 amendments | D1, D2 |
| RUI-10 amendment | D1, D2 |
| RUI-27 amendment | D4 |
| LTS-1 switch | D3, D1 |
| LTS-2 install without image rebuild | D2 |
| LTS-3 plugin folder | D1 |
| LTS-4 job field | R3, D1 |
| LTS-5 presets | D4, D6 |
| LTS-6 reference text | D5 |
| LTS-7 module offering | D6, D1, R2 |
| LTS-8 UI layout | R1, R2, R3, R4 |

Left open to the developers on purpose:

- **How Luntu reads the manifest.** A networkless probe worker of the runner keeps RUI-5 unchanged; a read-only mount
  for Luntu would need an RUI-5 amendment.
- **Where the release files sit** in each delivery channel.

## Questions for the author

1. **Q1, reference text default.** Is the choice per step and per preset enough (drafted), or should an administrator
   also set a deployment-wide default from the shared downloaded datasets in Configuration? Meanwhile everything goes
   on per step and per preset. A default setting can be added later without changing the rest.
2. **Approval.** May the four amendments (RES-2, SYS-7, RUI-10, RUI-27) and LTS-1 to LTS-8 go into `requirements.md`
   as drafted, in a new section 9.5?

## Notes for the Lotse developer

These are not author decisions; the manifest should carry them so that Luntu hard-codes nothing:

- **Reference text.** A per-module flag saying that a module reads the reference text. M14 self-probe reads it
  without requiring `statistics`, and `config.resolve` checks the reference only for the statistics.
- **Metrics.** Labels and units for each module's `lotse_*` metrics.
- **MS-SWIFT version.** The MS-SWIFT version that the release supports.
- **Cost.** Optionally, a short cost hint for the plan text: extra passes per step, work before and after training.
- **Pros and cons.** Keep them at two short lines each, because Luntu shows them all.
