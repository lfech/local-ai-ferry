# Lotse in Luntu: layout in the workflow and drafted specification

[Project overview](../../../README.md) · [Advanced training](../advanced-training.md) ·
[Requirements](../../specification/requirements.md#9-research) · [Research guide](../../luntu/research.md#trainings-and-their-stages)

2026-12-31 · **System engineer decision and drafted specification wording.** The author approved the wording on
2027-01-01; it is in `requirements.md` section 9.5 (LTS-1 to LTS-11) with the amendments, with four changes: LTS-2 and
LTS-9 say that `loaf/swift` carries liger-kernel among its own pins and that this release builds no TRL image (B-Q1
default), LTS-8 no longer names the removed monitor's metrics, and Q1 stays at the reference text per step and preset.
The text below is the draft as reviewed. Lotse is the optional training backend in the separate project `lotse`
(`python-package/src/lotse`, design in `docs/proposals/collateral-aware-training.md` of that project). The choice between
MS-SWIFT, TRL and the Lotse engine has [its own section](#choosing-the-training-backend-per-step).

## The author's decisions that this builds on

As relayed by the team lead on 2026-12-31. They are not in [resolutions](../../issues/resolutions.md); this file does not add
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

## Choosing the training backend per step

2026-12-31 · **System engineer decision and drafted wording, awaiting the author's review.** Nothing of this section is
built. It rests on the backend plan of the Lotse project (`docs/proposals/lotse-backend.md` there, sections 3 to 6).
Where it differs from the wireframes above, this section is newer. The details sidebar of the Lotse panel, for example,
is on the right since 2026-12-31, not on the left as in W3.

> **Author request (2026-12-31):** "Let me be able to enable all three backends and then choose even within one
> training which to use for which phase/step. Use a UX developer to integrate it."

### Decision on backends

1. **One backend per training step.** Each step of a training chooses MS-SWIFT, TRL or the Lotse engine. Steps with
   different backends can follow each other, because all of them read and write PEFT adapters.
2. **Within a step, the backend decides the *Every step* phase only.** What Lotse does before and after training is
   Python that is the same on every backend. "Statistics and pull-back in Python, the loop on the engine" is therefore
   what choosing the engine means, not a second setting. The panel shows for each phase where it runs.
3. **A phase gets a choice of its own as soon as it has two implementations.** The first will be text generation (the
   module's own, or vLLM). The data model and the panel take it from Lotse's manifest without a further redesign.
4. **MS-SWIFT is always on and is the default.** TRL, the Lotse engine and vLLM have a switch each, off by default.
5. **Unavailable is shown with its reason and never replaced.** TRL, the engine and vLLM cannot train or generate in
   Luntu today. A step whose backend is not available does not start, and never falls back to MS-SWIFT by itself.

### What exists today

Checked in both checkouts on 2026-12-31:

| Backend | State | What is missing |
| --- | --- | --- |
| MS-SWIFT (`swift`) | Works. In Lotse it runs through the plugin API (milestone A1). | The Lotse release that loaf carries (0.1.0, commit `9ff052b`) predates A1: it has no `--backend` and no `backends` in its manifest. |
| TRL (`trl`) | Not built (milestone T1). | The shim, its argument translation and the image. |
| Lotse engine (`lotse`) | Not built. One layer is measured (M1), there is no training loop yet (M3) and no module hooks (M4). | The loop, the shim and a build script. |
| vLLM (`vllm`) | Not built (milestone V1, lowest priority). It generates and scores text; it cannot train. | The shim. vLLM itself is in the GPU variants of `loaf/swift`. |

### Settings and what each backend needs

All rows stand in System → Configuration → Research, under *Lotse training modules*, and are greyed while
`[luntu] lotse` is off, because Lotse's launcher starts every backend except plain MS-SWIFT.

| Setting | Default | Turns on | Needs on the server |
| --- | --- | --- | --- |
| (none) | always on | MS-SWIFT | `loaf/swift`, as today. A switch would save nothing: Luntu takes its settings schema, evaluation, export and promotion from this image. |
| `[luntu] lotse_trl` | `false` | TRL | The image `loaf/trl` (TRL 1.x, PyTorch, PEFT; no MS-SWIFT). `loaf build` builds it only while the switch is on, from the Dockerfile and hash lock that the Lotse release carries, as it does for `loaf/dataprep`. MS-SWIFT pins `trl<1.0`, so both cannot share an image. |
| `[luntu] lotse_engine` | `false` | Lotse engine | An NVIDIA GPU and a build of the engine. No image: it runs in `loaf/swift`. |
| `[luntu] lotse_engine_dir` | `data/lotse-engine` | (folder) | The host folder with the engine build: `engine.json` and the files that it names. loaf copies it to `lotse/engine/` of the training volume with the Lotse release; workers mount that read-only. A missing folder makes the engine unavailable and never stops a start of loaf. |
| `[luntu] lotse_vllm` | `false` | vLLM for text generation | A GPU variant of `loaf/swift` (`cuda-slim` or `cuda`). |

`engine.json` names the engine version, the Lotse version that it belongs to, the platform and the SHA-256 of each file.
loaf copies only named regular files whose digest matches. The build is native code from the administrator and runs like
a plugin: only in a training worker, with that job's rights.

**States.** Luntu gives every backend one state and one sentence. The first row that applies wins, so nobody is told to
switch on something that does not exist. The sentences come from one function of Luntu's backend; the pages show them
unchanged.

| State | When | Sentence (example) | Offer |
| --- | --- | --- | --- |
| `planned` | Lotse's manifest has no such backend, or marks it `planned` | TRL: Lotse 0.2.0 does not have this backend yet. | — |
| `off` | the switch is off | TRL is off on this server; an administrator can switch it on under Research. | Open Configuration |
| `host` | the engine or vLLM without an NVIDIA GPU | The Lotse engine needs an NVIDIA GPU. | — |
| `missing` | no image, or no engine build | The TRL image is not built yet. / There is no engine build in `data/lotse-engine`. | Open Images / Open Configuration |
| `mismatch` | the versions differ | The engine build belongs to Lotse 0.3.0; this server has 0.2.0. | Open Configuration |
| `ready` | otherwise | Ready: TRL 1.21.0 | — |

A switch can be turned on while the backend is `planned`. It then says so, and the backend becomes available with the
Lotse release that brings it.

```text
Lotse training modules    [On |Off]
Lotse plugin folder       [                    ]
Training backends
  MS-SWIFT                always on     Ready: MS-SWIFT 4.6.2
  TRL                     [On |Off]     ⚠ Lotse 0.2.0 does not have this backend yet.
  Lotse engine            [On |Off]     ⚠ Lotse 0.2.0 does not have this backend yet.
    Engine folder         [data/lotse-engine   ]
  vLLM, generates text    [On |Off]     ⚠ Lotse 0.2.0 does not have this backend yet.
```

### Which phase runs where

What binds a module to the backend is the hook it uses, not the column in which the panel shows it:

| Hooks of the module | Runs | Choice |
| --- | --- | --- |
| only `pre` or `post` (statistics, placement, data selection, replay, pull-back, graft) | in Lotse's launcher, before or after the backend's training, as Python on files | none: one implementation for all backends |
| any of `optimizer`, `callback`, `loss` (protected directions, monitor, settle-stop, all loss modules) | inside the training loop of the backend | the step's backend |
| text generation that a module asks for | the module's own `model.generate`, later also vLLM | one choice until V1, then two |

*Terminal averaging* shows the difference. It stands under *After training*, but it takes its snapshots during the loop
through `callback`, so the backend must support it.

A module that only uses `pre` can still depend on the backend, because it may set training arguments
(`target_modules`, `dataset`). Lotse refuses such an argument today only after the module's work, for example after
minutes of measuring. The manifest therefore has to name the arguments that a module may set (`sets`), so that Luntu can
refuse before the start.

**Not offered: changing the backend inside the loop** ("epoch 1 on the engine, then TRL"). Two steps do this: the second
continues the first one's adapter. The optimizer state does not carry over, which the plan text says.

### Checks before the start

The plan, the runner at submission and the runner again when a waiting or queued step begins all use the same checks.
Every problem is named at once:

1. The backend is `ready`; otherwise its sentence.
2. It runs the command and the method: *The Lotse engine trains LoRA only.*
3. It supports the model, by `model_type` of the model's `config.json`: *The Lotse engine does not support gemma3 models.*
4. It takes every argument of the step and every argument in `sets` of the chosen modules:
   *TRL does not take neftune_noise_alpha (Advanced).* Arguments that Luntu sets itself are named as on the card
   ("a validation dataset"), not by their MS-SWIFT name.
5. It can continue the start checkpoint. The engine reads plain LoRA only, so an adapter with DoRA, rsLoRA or
   `modules_to_save` is refused.
6. It runs every chosen module: the reason from the manifest (`lacks`).

A backend without `multi_gpu` is no error: the automatic batch then plans one GPU and says so.

### Data model

The step's `lotse` block gets two optional fields:

```json
{"backend": "trl", "phases": {"generate": "vllm"}, "modules": {"monitor": {}}, "reference": "DATASET_ID"}
```

- `backend` is `swift`, `trl` or `lotse`. `phases` maps a phase other than the loop to one of the choices that the
  manifest lists for it. Only values that differ from the first choice are stored; with today's Lotse it is always empty.
- **A block without modules can now matter.** Every place that asks "has this step modules?" must ask "does this step
  need Lotse?": modules, or a backend other than MS-SWIFT. Otherwise a plain TRL step silently trains on MS-SWIFT. The
  places are `read_block`, `worker_spec`, `job_errors` and `file_block` in `lotse.py`; `runner.py` (three), `handlers.py`,
  `planning.py`, `routes_repeats.py`; `run_lotse` and `compare` in `backend.py`; and in the web UI `bodyOf` of the
  training page, `runLotse`, `showLotse` and `editedDraft`.

| Object | `backend` missing means | Written |
| --- | --- | --- |
| Planned step (browser draft) | MS-SWIFT | only when chosen |
| Job, run record | MS-SWIFT; all runs until now were | **always, by name**, so that a later change of the default never changes what a repeat does |
| Preset, preset file | leaves the step's backend alone | when the preset was saved from a step with another backend than MS-SWIFT, or chosen in the preset editor |

Built-in presets never set a backend. A preset file with an unknown backend is refused at import; one that this server
does not have is imported and marked.

**Dispatch.** The job names no image. The manifest gives each backend an image kind (`swift` or `trl`), and the runner
maps it to its own pinned image.

| Step | Image | Command in the worker | Added mounts |
| --- | --- | --- | --- |
| MS-SWIFT, no modules | `loaf/swift` | `swift COMMAND …` (unchanged) | none |
| MS-SWIFT with modules | `loaf/swift` | `python -m lotse train COMMAND --config FILE -- …` (unchanged) | Lotse, statistics cache |
| TRL | `loaf/trl` | the same with `--backend trl` | Lotse, statistics cache |
| Lotse engine | `loaf/swift` | the same with `--backend lotse` | Lotse with `engine/` on `PYTHONPATH`, statistics cache |

- The runner's Docker socket proxy must allow `loaf/trl` as a second worker image, and the guard's proxy must accept
  that variable, both as for `loaf/dataprep`. Without this every TRL job is refused.
- A probe in one image says nothing about another one. `loaf/swift` contains the old TRL 0.29.1, so "is a package
  called `trl` importable" would report TRL as installed there. The runner asks each backend in its own image, and Lotse
  compares the version.
- An out-of-memory retry keeps the backend. The batch estimate is MS-SWIFT's for all backends, and the card says so for
  the others.
- `measured_speed` compares only runs of the same backend. Otherwise the time estimate of an engine step comes from an
  MS-SWIFT run.

**Run record and repeat.** `manifest.json` adds the backend's name and version, the image that ran and, for the engine,
the SHA-256 of `engine.json`. Repeat and resume keep the backend and are refused with its sentence when it is not `ready`.
When its version differs, the confirmation says so, as for Lotse's version today. Resume needs `optimizer.pt`,
`scheduler.pt` and `trainer_state.json`; the engine writes no optimizer state at first, so Luntu does not offer it there.

**From one backend to the next.**

| Result of the earlier step | Next on MS-SWIFT | Next on TRL | Next on the engine |
| --- | --- | --- | --- |
| LoRA adapter (PEFT layout) | yes | yes | plain LoRA only |
| Adapter trained with QLoRA | yes | yes | yes, on the unquantized base model |
| Full checkpoint (Hugging Face layout) | yes | yes | yes, as the frozen base of a new adapter |

- Every backend must write `args.json` with MS-SWIFT's names (`model`, `tuner_type`, `model_type`, `template`). Luntu
  refuses a checkpoint without it.
- Every backend must accept `adapters` with one PEFT folder. That is how Luntu continues a LoRA checkpoint, and the
  argument list of the engine and TRL in the backend plan does not name it.
- TRL formats conversations with the tokenizer's chat template, MS-SWIFT with its own. When a fine-tuning step on TRL
  follows or precedes one on MS-SWIFT, the plan text says: *TRL uses the tokenizer's chat template; the step before used
  MS-SWIFT's qwen3 template.*

### Layout

**Chosen in the Lotse panel, shown on the step card.** This keeps one place to edit. In the panel, the user sees at once
which modules a backend lacks.

**B1: the panel.** The choice is a row above the diagram, because it decides which tiles below are greyed. It stays
visible while the diagram scrolls. Example: a later Lotse in which both backends exist.

```text
┌ Lotse · step 4 · Fine-tuning (SFT, LoRA)      [x] Show experimental modules (17)   Lotse 0.4.0  ✕ ┐
│ Trained by ⓘ                                                                                      │
│ ( ) MS-SWIFT          (•) Lotse engine [experimental]   ( ) TRL                                   │
│     Runs every module     Runs 11 of 18 modules             The TRL image is not built yet.       │
├──────────────────────────────────────────────────────────────────────┬────────────────────────────┤
│ REFERENCE TEXT   BEFORE TRAINING    EVERY STEP         AFTER TRAINING│ Lotse engine             ✕ │
│ in Python        in Python          on Lotse engine    in Python     │ Training backend           │
│ ┌ M0 … ──── ◉┐  ┌ Where to train ┐  ┌ Update dir. ──┐  ┌ Pull-back ┐ │ Ready: engine 0.1.0        │
│ │ khan.jsonl │→ │▐M1 Placement ◉ │→ │▐M3 Protec… ◉  │→ │▐M5 …    ◉ │ │ Trains LoRA on one GPU;    │
│ └────────────┘  └────────────────┘  │ M14 … ○ greyed│  └───────────┘ │ Qwen3 models.              │
│                                     │ Not on Lotse  │                │ + Faster steps             │
│                                     │ engine: runs  │                │ − No resume                │
│                                     │ the model in… │                │ Does not run: M2, M9, M10, │
│                                     └───────────────┘                │ M12, M13, M14, M22         │
├──────────────────────────────────────────────────────────────────────┴────────────────────────────┤
│ 3 modules chosen, trained by Lotse engine.                  [Plain MS-SWIFT] [Cancel] [Apply]     │
└───────────────────────────────────────────────────────────────────────────────────────────────────┘
```

- **Trained by** lists the training backends of the manifest in its order, MS-SWIFT first. Each has a radio button, its
  name as a button and one line: the reason when it cannot be chosen, else how many of the listed modules it runs. The
  name opens the backend in the existing right sidebar: state, what it trains, pros, cons, modules it does not run.
- **Phases:** one quiet line under each stage title, *in Python* or *on BACKEND*. When the manifest lists two choices
  for a phase, the line becomes a small select. vLLM never stands under *Trained by*; it appears as the choice *Text
  from [the model ▾]* on the sidebar of a module that generates text.
- **Modules that the backend lacks** are greyed like modules that do not fit the training type, with *Not on BACKEND:
  reason* as the line of the tile. Type reasons come first, because another backend would not help.
- **Changing the backend** switches off the modules that it lacks and names them in the existing notice line. Changing
  back before Apply switches them on again.
- **Plain MS-SWIFT** clears the modules and returns to MS-SWIFT. Switching off the last tile keeps the backend.
- The dialog keeps its widths: 1180 px, and 360 px more while the sidebar is open. Below 900 px the backends stand below
  each other.

**B2: the line on the step card.**

```text
Default server, nothing chosen:  Lotse  Plain MS-SWIFT                                              [Choose…] ⓘ
Engine with modules:             Lotse  [Lotse engine]  Protected input directions · Fisher pull-back
                                        on cosmopedia-khan.jsonl  [experimental]                    [Change…] ⓘ
TRL without modules:             Lotse  [TRL]  No modules                                           [Change…] ⓘ
Not available any more:          Lotse  [TRL: not available]  No modules                            [Change…] ⓘ
                                 ✕ The TRL image is not built yet.   [Open Images] [Train on MS-SWIFT]
Type changed to full training:   ⚠ Changed for fine-tuning with full training: back to MS-SWIFT (the Lotse engine
                                   trains LoRA only).                                                ✕
```

- The backend is a pill before the modules. It is left out for MS-SWIFT while no other training backend is `ready`, so a
  default server looks as it does today.
- A change of the training type first moves the step to MS-SWIFT when the backend cannot run the new type, then checks
  the modules. Both are named in one notice, and the recipe picker announces it (`back to MS-SWIFT`).
- An **unavailable** backend, by contrast, stays chosen: the server may get it back. *Train on MS-SWIFT* is the user's
  own click.

**Elsewhere.** All through the same title of the manifest:

| Place | Shows |
| --- | --- |
| Run card, Jobs, Checkpoints | pill `Lotse engine`, or `Lotse engine · 3 modules`; nothing for plain MS-SWIFT |
| Run detail, Lotse card | first row *Trained by*, with the version |
| Compare | a row *Trained by*; when it differs, the note *Different backends: loss and speed are not directly comparable.* |
| Train again, Resume | the backend among the facts, with the version note |
| Presets | the same line and panel; an unavailable backend is marked and does not prevent saving |
| Advanced drawer | arguments that the step's backend does not take are marked *not on TRL*; a set one can be reset there |

**Accessibility.**

- *Trained by* is a `fieldset` with a `legend` and native radio buttons. A backend that cannot be chosen has a disabled
  radio button, but its name button stays in the tab order and carries the reason through `aria-describedby`, as the
  module tiles do.
- Reasons are visible text, never only a tooltip or a colour. The notice after a change is the existing `role="status"`.
- Opening a backend moves the focus to the sidebar heading; Escape closes it and returns the focus, as for a tile.

### Rejected alternatives for backends

- **A backend per phase as three selects:** two of them would always have one entry.
- **One backend per training:** the request asks for the choice within a training.
- **A sixth field or a select on the step card:** it breaks the five settings of RUI-12, and modules would vanish from a
  card that does not show why.
- **Backend tiles inside *Every step*:** that column is already the longest, and the cause would stand beside its effects.
- **Hiding backends that are off or not built:** the setting would seem to do nothing.
- **Falling back to MS-SWIFT:** the run would differ from its card.
- **A new recipe per backend:** it multiplies the 13 training types.
- **A switch for MS-SWIFT:** its image stays necessary, and a server without a default backend could not train.

### What Lotse provides first

| Id | Lotse delivers | Why Luntu needs it | Blocks |
| --- | --- | --- | --- |
| L1 | In the manifest, per backend also when it is planned: `stage`, `kind` (`training`, `generation`), `image`, `versions`, `summary`, `pros`, `cons`, `methods`, `model_types`, `ignored`. Per module: `lacks` (backend → reason as a sentence part) and `sets`. A `phases` list with the choices of each phase. A new version number. | Luntu hard-codes no module and no capability. | U1 with real data; the mock can start before |
| L2 | `available` compares versions, not only whether the package is importable. | TRL 0.29.1 in `loaf/swift` | TRL |
| L3 | TRL and the engine take what Luntu always sends, or list it in `ignored`: `add_version`, `check_model`, `report_to`, `eval_steps`, `save_total_limit`, for pre-training `truncation_strategy`, and `adapters` for a chain. | The engine's list in the backend plan names none of `add_version`, `check_model`, `report_to`, `eval_steps`, `truncation_strategy` and `adapters`. By BKD-4 every Luntu step would be refused. | TRL, engine |
| L4 | The same outputs on every backend: MS-SWIFT's log line with `global_step/max_steps` and `train_speed(s/it)`, `trainer_state.json`, `args.json`, an exception named `OutOfMemoryError`, exit code 0 only on success. | Progress, charts, time left, the memory retry and chains read exactly these. | TRL, engine |
| L5 | Correct `needs` of the monitor (M7): it runs the model in `on_step_end` for the measured KL, but declares no `model_forward`. | The manifest would offer it on the engine, where it would fail during training. | engine |
| L6 | `scripts/build-engine.sh` writes a folder with `engine.json`. | the installation | engine |
| L7 | Dockerfile and hash lock of the TRL image in the Lotse release. | `loaf build` | TRL |

"Runs 11 of 18 modules" in B1 follows from today's `hooks` and `needs` and the engine's capabilities in the backend plan.
With L5 the monitor needs either a forward pass of the engine or leaves that list.

### Work packages

U1 to U4 go to **one UX developer** (`developer`, frontend/UI, with Luntu's backend), one after another, because they
share files. U5 goes to an infrastructure developer. No package changes `requirements.md`.

**U1 — Block, checks and dispatch.** Needs L1 for its last test.

- *Files:* `luntu/` `lotse.py`, `planning.py`, `runner.py`, `template.py`, `handlers.py`, `backend.py`, `routes_repeats.py`,
  `routes_settings.py`, `routes_presets.py`, `common.py`, `workers/train.py`; `tests/test_luntu_lotse.py`; the vendored release
  through `scripts/vendor-lotse.py`.
- *Accepted when* these tests pass with a manifest fixture in which TRL and the engine are ready:
  1. A step without modules on TRL keeps its block from the plan to the worker command, which contains `--backend trl`;
     the body uses the TRL image.
  2. The container body of a plain MS-SWIFT step is identical to the one before the change.
  3. Each of the six checks refuses with its sentence, in the plan and in the runner; also when the switch goes off
     while the step waits. No path starts MS-SWIFT instead.
  4. Each state is reported in the order of the table; `trl` importable in `loaf/swift` does not make TRL ready.
  5. A run records its backend by name; an old run without one repeats on MS-SWIFT; the speed of an MS-SWIFT run is
     not used for the engine.
  6. The old manifest without `backends` gives MS-SWIFT `ready` and the others `planned`.

**U2 — Choosing.** Can start on the mock before L1.

- *Files:* `web/src/lib/` `lotse.svelte.ts`, `LotsePanel.svelte`, `LotseLine.svelte`, `TrainStep.svelte`, `RecipePicker.svelte`,
  `drafts.ts`, `offers.ts`, `api.ts`; `routes/trainings/[id]/+page.svelte`; `web/mock/` `lotse.mjs`, `server.mjs`, new
  `lotse-backends.json`; `tests/luntu_browser.py`.
- *Mock:* `lotse-manifest.json` stays the output of the pinned Lotse. `lotse-backends.json` holds the simulated backends
  with the capabilities of the backend plan. `MOCK_LOTSE_BACKENDS=trl=ready,lotse=missing` sets their states, and
  `POST api/mock/lotse-backends` changes them during a walk; `api/mock/reset` restores them. Without either, the mock shows
  the truth: all but MS-SWIFT `planned`.
- *Accepted when* a new step `lotse_backends` of `luntu_browser.py` passes in light and dark. The file has no Lotse step
  yet, so it also covers opening the panel, its right sidebar and Apply:
  1. By default the card has no backend pill; the panel shows TRL and the engine disabled with their sentence, and a
     name opens the sidebar with the same sentence.
  2. With both ready: two steps of one training choose the engine and TRL; the plan requests carry them, also without
     modules; a reload keeps them.
  3. Choosing the engine greys exactly the modules that the fixture lacks, names those switched off, and choosing
     MS-SWIFT again restores them.
  4. Changing the step to full training returns it to MS-SWIFT with the notice.
  5. A backend that becomes `missing` blocks Start, stays chosen, and *Train on MS-SWIFT* clears the problem.
  6. By keyboard alone: choose a backend, open and close its details with the focus returning, Apply.
  7. At 1280 px with the sidebar open and at 390 px, no page or dialog overflow; the card still has at most five
     settings.

**U3 — Showing.**

- *Files:* `RunCard.svelte`, `RunDetail.svelte`, `AdvancedDrawer.svelte`, `SchemaForm.svelte`; `routes/compare/+page.svelte`,
  `routes/presets/+page.svelte`; `luntu/presetgen.py`, `tests/test_luntu_presets.py`; `web/mock/presets.mjs`, `fixtures.json`.
- *Accepted when* the browser steps `notes_and_compare`, `presets_page` and `lotse_backends` check: the pill of a plain engine
  run; the *Trained by* rows and the note in the comparison; the repeat facts; a preset file that keeps its backend, one
  with an unknown backend refused; a preset without one leaving the step's backend alone; *not on TRL* in the drawer.

**U4 — Switches and states in Configuration.**

- *Files:* `config.py`, `controls.py`, `system.py`, `lotse.py` (`report`), `cli.py` (the environment), `data/config/luntu.ini`,
  `data/compose.yml`; `routes/system/config/+page.svelte`, `web/src/lib/system.ts`, `web/mock/system.mjs`; `docs/loaf/configuration.md`;
  `tests/test_lotse.py`, `tests/luntu_browser.py`.
- *Accepted when* the switches are greyed while Lotse is off, a switch turned on for a planned backend shows its
  sentence, a change recreates only Luntu and its runner, the settings table test of `test_documentation` passes, and a
  start works with a missing engine folder.

**U5 — Installing TRL and the engine** (infrastructure).

- *TRL part*, after T1, L2 to L4, L7 and the author's answer to B-Q1: `services.py`, `training.py`, `insight.py`,
  `transfer.py`, `dockerproxy.py`, `proxypolicies.py`, a `compose.research-trl.yml`.
- *Engine part*, after M3, L3 to L6: the copy of the engine folder in `lotse.py`, and a compose file like
  `compose.research-lotse-plugins.yml` for a folder outside the project.
- *Accepted when*, in a disposable namespace on the GPU: a training of three steps on MS-SWIFT, TRL and the engine, each
  continuing the last adapter, finishes with charts and progress in Luntu; its result exports to Ollama; the runner's
  proxy still refuses any other image.

Order: L1 → U1 → U2 → U3 → U4, with U2 on the mock beside L1 if the developer is free. U1 to U4 can ship before any
other backend exists: a server then shows honestly what is not there yet.

### Drafted wording for backends

**Drafted by the system engineer on 2026-12-31 for the author's review; not in force.** It extends the
[drafted section 9.5](#new-section).

Amendments:

- **RES-2**, instead of the amendment above: "… or, for a step with Lotse modules **or another training backend**, Lotse's
  launcher, which takes the same arguments and runs MS-SWIFT's own pipeline**, TRL or the Lotse engine (LTS-9)**; loaf adds
  no training code of its own …"
- **LTS-1**: "a step without modules **on MS-SWIFT** runs MS-SWIFT as before"; "Off, no job runs Lotse, a job with modules
  **or another backend** is refused with that reason".
- **LTS-2**: "No image is built, rebuilt or patched for Lotse's **modules and its engine; only the TRL backend has an image
  of its own (LTS-9)**"; "… is not the one that the release names **for the job's backend**".
- **RUI-10**: "pinned local image" of a training worker is `loaf/swift` **or, for a step on TRL, `loaf/trl`**.

```markdown
- [ ] **LTS-9** MS-SWIFT is the default training backend and always on. `[luntu] lotse_trl`, `[luntu] lotse_engine` and `[luntu] lotse_vllm` (each default `false`; they need `[luntu] lotse`) switch on TRL, the Lotse engine, and vLLM as text generator for modules. TRL runs in the image `loaf/trl`, which `loaf build` builds only while its switch is on. The engine runs in `loaf/swift` from the build in the host folder `[luntu] lotse_engine_dir` (default `data/lotse-engine`), which loaf copies, checked against its `engine.json`, with the Lotse release (LTS-2). Luntu shows each backend as ready or with the one reason why it is not (not part of the installed Lotse, off, no GPU, not installed, another version); a backend that is not ready never stops loaf or the other backends.
- [ ] **LTS-10** Every training step chooses its backend; steps of one training may use different ones and continue each other's adapters. The backend runs the training loop; what modules do before and after it is the same on every backend, and a phase is offered a choice only where the manifest lists more than one. Luntu and the runner check the backend's state, command, method, model type, arguments, start checkpoint and modules against the manifest before the start and name every problem; a job never runs on another backend than the chosen one. The run manifest (RUI-14) records the backend, its version and its image; repeat and resume keep it.
- [ ] **LTS-11** The Lotse panel offers the backends above the training loop, marks at each phase where it runs, and shows backends that are not ready and modules that the backend lacks disabled with the reason. Changing the backend or the training type names every module and backend that it takes out. The step card, run, comparison and presets name the backend when it is not MS-SWIFT or when it differs.
```

### Risks of the backend choice

- **Nothing to choose at first.** Until T1 and M3 the panel lists two backends that cannot be used. This is the honest
  state; the row costs two lines.
- **Results differ between backends** through templates, dropout and precision. The backend plan's equivalence tests come
  first; until then the comparison carries its note, and the engine stays `experimental`.
- **Two PyTorch versions** (2.14 in `loaf/swift`, 2.16 planned for TRL) share one statistics cache. Its key holds the model,
  the text and the settings, not the version. The effect should be far below the sampling noise (assumed; T2 can check
  it).
- **Disk space:** `loaf/trl` is another large image. Its size is not measured; `loaf/swift` takes 9.3 GB here.

### Questions on backends

1. **B-Q1, the TRL image.** Decision D2 says "no new image". TRL 1.x cannot be installed beside MS-SWIFT 4.6.2. May loaf
   build `loaf/trl` while `[luntu] lotse_trl` is on? *Default until answered: no image is built; U1 to U4 go on, and TRL
   stays unavailable.*
2. **B-Q2, "all three".** Read as MS-SWIFT, TRL and the Lotse engine, with vLLM as a fourth switch for text generation,
   because vLLM cannot train. Is that what you meant? *Default: yes.*
3. **B-Q3, per phase.** Is it enough that a phase gets its own choice once it has a second implementation (first vLLM for
   generation)? *Default: yes.*
4. **B-Q4, wording.** May the amendments and LTS-9 to LTS-11 go into `requirements.md` together with LTS-1 to LTS-8?
   *Default: they stay here.*
