# New image pins after a loaf upgrade: detection, notice, CLI and build precheck

[Project overview](../../../README.md) · [Configuration: pin image versions](../../loaf/configuration.md#pin-image-versions) ·
[Upgrade](../../loaf/upgrade.md) · [Requirements](../../specification/requirements.md)

2027-01-01 · **System engineer decision (senior system engineer), for the author's review.** The decisions below are
the system engineer's, not the author's. They implement the author's order for the re-tagged v0.18.0. One spec
change is drafted at the end (IMG-4 and a CTL-5 sentence); it needs the author's approval before it goes into
`requirements.md`. Implementation can go ahead meanwhile because the author ordered the feature itself.

**Status 2027-01-02:** WP1 to WP5 are implemented for v0.18.0 (developer), and the once-per-value note after
`run`/`restart` (`pins_reported`). The author approved the wording on 2027-01-02; IMG-4 and the CTL-5 sentence are in
`requirements.md`.

## Problem (found 2027-01-01)

The first start fills Luntu's settings database (volume `luntu`, `/luntu/settings/loaf.db`) from the packaged
`luntu.ini`, **including every `[images] *_image`, `*_image_hash` and `*_version`**. `Store.fill` adds only missing
names later ("stored values always stay", CFG-1). After a loaf upgrade the stored pins therefore override the new
release's pins (`config.py` `OLLAMA_IMAGE` and so on, `data/config/luntu.ini`), and `loaf build` keeps building the old
bases. On the local deployment the stored `swift_image` was `python:3.12`. The worker's hash locks
(`data/docker/swift/requirements-cpu.txt`, `-cuda-slim.txt`) are CPython 3.14 wheel-only locks, and the Dockerfile's
`cpu-wheels` stage is hard-wired to `python:3.14-slim-trixie`. So librosa 1.1.0 (Python >= 3.13) failed with a pip
error that did not explain anything. `upgrade.md` says nothing about it.

What exists already (verified in the code):

- `system.View.images()` already returns `changed` and `shipped` for each row. The Images page prints a muted
  `Shipped: X` under the reference when the two differ.
- `image.unpin` (`controls.shipped_settings`, the Version dialog's "Use the version loaf ships") resets one image to the
  shipped pin and rebuilds it. **Workaround for the local deployment right now:** Images > MS-SWIFT worker > Version >
  Use the version loaf ships.
- What is missing: loaf cannot tell a pin that was left at an older release's default from one the admin chose, it
  shows no notice, and the CLI says nothing.

## The author's order

"Show an info on the Images and Configuration page that a loaf upgrade pinned new image versions and whether to
upgrade. Show the info like the admin password encryption info on each new login and on the Images page, and put the
new image pins in the image lines as a short info that doesn't clutter the rows, at the appropriate place."

## Decision

### 1. Detection

**Pin groups.** A pin group is one value that is adopted or kept as a whole:

| Group (key = tag field) | Fields | Image row |
| --- | --- | --- |
| each `Image.base` (`ollama_image`, `webui_image`, `terminal_server_image`, `web_search_image`, `swift_image`, `dataprep_image`, `openlit_image`, `openlit_clickhouse_image`, `telemetry_image`) | `X_image` + `X_image_hash`, together | its image |
| `vllm_image` | `vllm_image` + `vllm_image_hash` | `swift` (label "vLLM base, cuda variant") |
| each `Image.versions` field (`mcpo_version`, `docling_version`, `datajuicer_version`, `gitleaks_version`) | the one field | `mcpo`, `dataprep` |

A group's **value** is `tag@sha256:hash` (just `tag` when the hash is empty) or the version text. The **shipped
value** comes from the packaged seed only: `config.layer_texts(assets.config_dir(), system=…)`, which is the same
source as `system.View.defaults()` and `controls.shipped_settings`. A project `config/luntu.ini` is a seed and does not
count.

**Two facts in the existing `facts` table** (no schema change):

- `pins_chosen`: a JSON list of group keys that the admin chose on purpose (Version dialog pin, or any save of a value
  other than the shipped one through a command).
- `pins_declined`: a JSON object `{group key: shipped value}`. It records "Keep current" for **that** shipped value.

**Classification** of each group whose stored value differs from the shipped value:

| State | Rule | Shown |
| --- | --- | --- |
| `offered` (new pin) | key not in `pins_chosen`, and `pins_declined[key]` is not the current shipped value | notice, accent hint in the row, CLI warning |
| `own` | key in `pins_chosen` | muted `Shipped: X` in the row (as today), listed in `config list` |
| `kept` | `pins_declined[key]` equals the current shipped value | muted `Kept · loaf ships X` in the row, listed in `config list` |

- **Migration:** a database without the facts, which includes every database from before this change, has nothing
  chosen, so every differing group is `offered` and the admin decides. This is what the team lead asked for. GEN-4
  would allow less, and this costs nothing.
- **Re-offer:** "Keep current" declines one shipped value. A later release that ships another pin offers it again.
  Own choices are never offered again, but their row keeps showing the shipped value.
- **Bookkeeping:** `pins.note(facts, changes, shipped)` runs after a *user-intended* save that touches a pin field. A
  value equal to the shipped one removes the key from both facts; any other value adds it to `pins_chosen` and removes
  it from `pins_declined`. It runs after `image.pin`, `image.unpin`, `images.adopt`, `config.save` and `config.apply`.
  It does not run for the rollback inside `_apply_image_changes`, which restores old values and must not mark them as
  chosen.
- A backup restore brings the database together with its facts, so the classification travels with it.

Rejected, one line each:

- *Recording the shipped value or loaf version beside every stored pin.* It needs a new column or per-key facts
  written on every fill and save. "Chosen" plus "declined" answers the same question with two facts and no change to
  `fill`.
- *Rewriting stored values that equal an older default at start.* That contradicts CFG-1 ("stored values always stay")
  and the author's "whether to upgrade".
- *No pins in the database at all (always shipped unless overridden).* It changes CFG-1 and the seed contract, which
  needs the author.

### 2. The notice: the same mechanism as the encryption request

Verified mechanism of the encryption info:

- The guard's `GET /me` (`guard.py` `me` → `_secrets_state`) returns `secrets: {sealed, account, ask}`, and
  `routes_control.py` `/api/me` passes it on.
- `app.svelte.ts` `loadMe` → `afterSignIn()`. The gate redirects to `/luntu/?signed-in` (`gate.py` line 519). On that
  mark, `afterSignIn` opens the **modal** `SealDialog.svelte` (`app.sealing`, rendered in `routes/+layout.svelte`),
  clears the banner's closed flag (`localStorage` `luntu-seal-closed`) and removes the mark from the URL.
- `SealBanner.svelte`, at the top of the Configuration page, shows while `ask` is true. Its x closes it until the next
  sign-in (`sealBanner.close`, `localStorage`).
- Only the accounts that can act are asked (`ask` needs the keeper account).

The pin notice reuses it one to one:

- **Data:** `GET /me` gets `pins: {release, offered: [{image, name, field, label, current, shipped}], ask}`, computed by
  the new `system.View.pins()`. `offered` is filled for accounts with `s.view`. `ask` is true when `offered` is not
  empty and the account holds `s.images`, the permission that already guards `image.pin`/`image.unpin`. Accounts
  without `s.images` never get the dialog or the banner. They still see the row hints, as information.
- **On each new sign-in:** `afterSignIn()` sets `app.pinning = pins.ask` beside `app.sealing`. The layout renders
  `{#if app.sealing}<SealDialog/>{:else if app.pinning}<PinDialog/>{/if}`, so the encryption request comes first and
  the pin dialog follows when it closes.
- **Banner** `PinBanner.svelte` at the top of the **Images** page and the **Configuration** page (below `SealBanner`).
  Its x closes it until the next sign-in (`localStorage` `luntu-pins-closed`, cleared on `?signed-in`, like
  `luntu-seal-closed`).
- **Reappears:** on every new sign-in while any `offered` group is left. "Later" or x only hide it for this sign-in.
- **Actions:**
  1. **Adopt and rebuild** runs the new command `images.adopt` (permission `s.images`) through the normal command
     preview and confirmation. It goes through the save-and-apply path: it computes the changes (shipped values of
     every offered group, tag and hash together), validates them with `view.check`, then runs
     `_run_config_apply({"changes": …})`, which calls `luntu.save_settings` and `cli.apply_settings`. That path builds
     the changed images that enabled services need and recreates what uses them. It also rebuilds the adopted images
     that exist on the host but that no enabled service needs (`cli.build_command`, mode build). Without that, a stale
     image of a disabled service would start later with the old base, because `apply_settings` compares against the
     applied values, which the adopt already moved. An image that is neither needed nor present needs nothing: its
     first build uses the new pin. The preview names the pins (old → new), the builds (`view.check(...)["builds"]`
     plus the present ones) and the recreated services. The success note points to the Images page. Offline the
     command is refused (`_require_online`) and the button is disabled with the offline title, as on the Images page.
  2. **Review on the Images page** is a link (left out on the Images page itself).
  3. **Keep current** calls `POST /system/images/pins/keep` (guard, `s.view` + `s.images`, audited as
     `images.pins.keep`). It writes `pins_declined` for every offered group and answers with the new `pins` state.
     There is no command and no preview, because it changes no setting. This is the same weight as closing the seal
     request.
  - **Later** or x: see above.
- After any command finishes, `finished()` in `app.svelte.ts` also calls `loadMe()`, so the notice disappears after
  adopt, pin or unpin.

### 3. Layout

**Sign-in dialog** (`PinDialog.svelte`, `Modal`, `data-testid="pin-dialog"`):

```
 New image versions with loaf 0.18.0                                         [x]
 This deployment still builds 2 images on the versions of an earlier release.
 loaf 0.18.0 was tested with these. Upgrade to them?
   MS-SWIFT worker   python:3.12-slim-bookworm  →  python:3.14-slim-trixie
   Open WebUI        v0.13.9-slim               →  v0.14.3-slim
 Adopting saves them like a setting, applies them and rebuilds these images;
 the services that use them restart. Keep current leaves them until a release
 ships another version.
 [Adopt and rebuild]  [Review on the Images page]  [Keep current]      Later
```

Versions are shown as tags, without the digest. The `title` attribute holds the full `tag@sha256:…`. Versions of
releases read as "Docling 2.150.0 → 2.159.1".

**Banner** (`PinBanner.svelte`, `data-testid="pin-banner"`, card with the `--warn` border like `.seal-banner`):

```
 loaf 0.18.0 ships new versions of 2 images: MS-SWIFT worker, Open WebUI.          [x]
 They still build on the versions of an earlier release.
 [Adopt and rebuild]  [Review on the Images page]*  [Keep current]
```

`*` appears on Configuration only. Image pins are not rows on Configuration (`controls.ELSEWHERE`). The banner is
everything Configuration shows about them, and there is no extra row.

**Image row**, "Pinned base" cell, in the one small line under the reference that already carries `Shipped: X`. The row
gets no new column, pill or button:

```
 Image            Pinned base                                   Size    Last build   State   
 MS-SWIFT worker  python:3.12-slim-bookworm@sha256:1a2b3c4d...  9.3 GB  2026-12-18   Ready   [Rebuild][Upgrade][Version][del]
                  New pin: 3.14-slim-trixie                      (accent, button styled as a link: opens Version)
 Document prep.   python:3.13-slim-trixie@sha256:8ecf205d...    10 GB   2026-12-18   Ready   [...]
                  New pins: Docling 2.159.1, gitleaks 8.30.1
 Open WebUI       ghcr.io/…/open-webui:v0.13.2-slim@sha256:…    709 MB  …            Ready   [...]
                  Shipped: ghcr.io/…/open-webui:v0.14.3-slim     (own pin: muted, as today)
 SearXNG          searxng/searxng:2026.12.1-…@sha256:…          277 MB  …            Ready   [...]
                  Kept · loaf ships 2027.1.1-d2cb973ba           (muted)
```

- The hint shows only the tag when the repository is unchanged, otherwise the full reference. Several groups of one
  image go into one line, comma-separated. The vLLM group is labelled "vLLM base".
- The hint is a link for `s.images` holders (opens the Version dialog) and plain text otherwise
  (`data-testid="image-new-pin"`).
- In the Version dialog the button "Use the version loaf ships" reads "Use the new pin" when the row has an `offered`
  group. Its behaviour stays `image.unpin`.

### 4. CLI

- **`loaf config list`**: after the settings, a section that appears only when a group differs:
  ```
  Image pins that differ from loaf 0.18.0:
    images.swift_image = python:3.12-slim-bookworm@sha256:1a2b…  ships python:3.14-slim-trixie@sha256:6d1e…  (new pin)
    images.webui_image = …v0.13.2-slim@sha256:…                  ships …v0.14.3-slim@sha256:89dc…          (your pin)
  Adopt or keep them on Luntu's Images page.
  ```
- **`loaf status`**: one header line after `Open WebUI`, only with `offered` groups:
  `Image pins  2 new in loaf 0.18.0, not adopted: MS-SWIFT worker, Open WebUI (Luntu > Images)`. It is information,
  not a preflight failure.
- **`loaf build` / `loaf upgrade`**: before the build, for each chosen image with an `offered` group, a note on stdout:
  `Note: MS-SWIFT worker builds on python:3.12-slim-bookworm ([images] swift_image), not on python:3.14-slim-trixie
  that loaf 0.18.0 ships. Adopt the new pin on Luntu's Images page, or keep yours there.`
- **`loaf run` / `restart`**: once per shipped value, after the start, the same note as `report_unused_settings`. A
  fact `pins_reported` holds the shipped values that were already named. This is optional and low cost.
- **No CLI write command.** Settings change only in Luntu (`config_command` refuses `set`, CFG-1). The CLI names the
  Images page.
- **Build precheck for the Python of the base**, cheap, in `cli.prepare_locks`. Both `build_command` and
  `apply_settings` call it, so the Luntu commands get it as well. The Python of a base is read only from official
  `python:` tags (`^(docker\.io/)?(library/)?python:(\d+)\.(\d+)`), and the required Python is the minor version of
  the shipped tag of the same field. There is no table to maintain.
  - `swift` in `cpu` or `cuda-slim` mode (base `swift_image`): a different minor version **refuses** with
    `config.ConfigError`:
    `The MS-SWIFT worker cannot build on python:3.12-slim-bookworm ([images] swift_image): its packaged hash locks are
    CPython 3.14 wheels, as on the shipped python:3.14-slim-trixie. Use the shipped pin on Luntu's Images page (MS-SWIFT
    worker > Version > Use the version loaf ships), then build again.`
  - `dataprep` with all its releases at the shipped values, so the packaged locks compiled with
    `--python-version 3.13` are in use: a different minor version only **warns**. A re-locked release resolves on the
    actual base (`prepare_locks` passes `base`), so it gets no check.
  - `cuda` mode (the vllm image) and tags that are not `python:` are not checked. Their Python is unknown without
    pulling the image.

### 5. Tests and docs

Covered by the work packages below. Every new test module is registered in `testgroups.py`. The baseline tests stay
Docker-free and under 0.5 s.

## Work packages (in order)

**WP1: pin model (backend).** Files: new `python-package/src/loaf/pins.py`, `store.py`, `luntu.py`,
`testgroups.py`, new `tests/test_pins.py` (group `config`).

- `pins.py`, pure functions with no Docker:
  - `Pin(image, name, field, hash, label)` and `PINS` derived from `services.IMAGES`: `base`, plus `vllm_image` for
    `swift`, plus `versions` with the `packagelocks.LOCKS` labels.
  - `CHOSEN = store.PINS_CHOSEN`, `DECLINED = store.PINS_DECLINED`.
  - `shipped_texts(system)`, `value(pin, texts)`, and `report(texts, shipped, facts) -> list[dict]` with `image, name,
    field, label, current, shipped, state`.
  - `offered(report)` and `adopt_changes(report, shipped) -> dict`, which gives tag and hash together.
  - `note(facts, changes, shipped) -> dict` (new fact texts) and `keep(facts, report) -> dict`.
  - `python_problem(image, settings, shipped_settings) -> (text, strict) | None`.
  - Unparsable facts count as empty.
- `store.py`:
  - constants `PINS_CHOSEN = "pins_chosen"`, `PINS_DECLINED = "pins_declined"`
  - `Store.probe() -> {"settings": settings(), "facts": {only those two}}`, added to `REMOTE`
- `luntu.py`:
  - `stored_settings` calls `remote(...,readonly=True).probe()`. On `unknown method` it falls back to `stored()` with
    empty facts. It caches the facts in `_PIN_FACTS_CACHE`, which `clear_settings_cache` clears as well.
  - New `pin_facts(project, namespace) -> dict`. In the guard it is `open_store(...).facts()`.
- Acceptance test, `test_pins`:
  - a fresh database offers nothing
  - an older default without facts is offered
  - a chosen key is `own`
  - declined with the same shipped value is `kept`, and with an older shipped value is offered again
  - the same tag with another hash is offered as one group
  - `docling_version` is offered
  - `note` adds and removes keys, and `keep` writes the shipped values
  - `python_problem`: `swift_image=python:3.12` in `cpu` mode is strict and names `swift_image` and 3.14. The `cuda`
    mode, non-python tags and `python:3` give `None`. `dataprep` with shipped releases is not strict.

**WP2: Luntu backend and commands (backend).** Files: `system.py`, `commands.py`, `guard.py`,
`data/docker/luntu/luntu/routes_control.py`, tests in `test_commands.py`, `test_guard.py`, `test_luntu_backend.py`.

- `system.py`:
  - `View.pins()` returns `{release: assets.release_version(), report: pins.report({**defaults, **store.settings()},
    defaults, store.facts())}`.
  - `View.images()` adds `"pins": [entries of that image]` to each row. `changed` and `shipped` stay.
- `commands.py`:
  - `_check_images_adopt`: `_require_online`; refuses "No new image pin is waiting." when nothing is offered; returns
    `{"changes": pins.adopt_changes(...)}` after `view.check`.
  - `_preview_images_adopt`: pins old → new, builds, recreates; verb "Adopt and rebuild".
  - `_run_images_adopt`: `_run_config_apply`, then `cli.build_command(mode build)` for adopted images that are present
    and not needed, then `runtime.store.set_facts(pins.note(...))`.
  - Register it as `Command("images.adopt", "s.images", …)`.
  - Call `pins.note` after success in `_run_image_pin`, `_run_image_unpin`, `_run_config_save` and
    `_run_config_apply`, for the pin fields of `changes` only.
- `guard.py`:
  - `me` adds `"pins"` (`offered` for `s.view`, `ask` for `s.images`) through `_view_call`
  - `keep_pins` handler plus `app.router.add_post("/system/images/pins/keep", …)`, with `_require` for `s.view` and
    `s.images`, `store.set_facts(pins.keep(...))` and `_audit("images.pins.keep", …)`
- `routes_control.py`:
  - add `("POST", "/system/images/pins/keep", True)` to the proxy table
  - `/api/me` passes on `"pins"` when it is a dict, as it does with `"secrets"`
- Acceptance tests:
  - `/me` has `ask` only with `s.images`
  - keep is refused without `s.images`, then writes `pins_declined` and audits
  - `images.adopt` is refused offline and when nothing is offered
  - its preview lists the pins and builds
  - its run saves the shipped tag and hash together through the apply path (mocked runtime) and clears the facts
  - `image.pin` of a non-shipped value adds to `pins_chosen`, and `image.unpin` removes it
  - the rollback of a failed pin leaves the facts unchanged
  - `/api/me` passes `pins` on

**WP3: CLI report and build precheck (backend).** Files: `cli.py` (`config_command`, `status_command`,
`build_command`, `prepare_locks`, `report_unused_settings` or a sibling `report_new_pins`), tests in
`test_launcher.py` or `test_config.py`. WP2 and WP3 have disjoint files and can run in parallel after WP1.

- `prepare_locks`: at its start, for each chosen image, run `pins.python_problem`. A strict problem raises
  `config.ConfigError`; a non-strict one prints a warning to stderr.
- `build_command`: the note for `offered` groups of the chosen images.
- `config_command`: the section from §4, using `luntu.pin_facts`.
- `status_command`: the `Image pins` line.
- Optional: the once-per-value note after `run`/`restart`, with the fact `pins_reported`.
- Acceptance tests:
  - `config list` with a stored old `swift_image` prints the section with `(new pin)`, and with a chosen fact
    `(your pin)`
  - `status` prints the line only with offered groups
  - `build` prints the note
  - `prepare_locks` with `swift_image=python:3.12` in `cpu` mode raises the message naming `swift_image` and 3.14
    before any Docker step

**WP4: Luntu web UI (frontend/UI).** Files under `python-package/src/loaf/data/docker/luntu/web/`:

- `src/lib/system.ts`:
  - `PinState {release; offered: PinRow[]; ask}` and `Me.pins?`
  - `ImageRow.pins?: {field; label; current; shipped; state}[]`
  - `keepPins: () => post<{pins: PinState}>('system/images/pins/keep', {})`
- `src/lib/app.svelte.ts`:
  - `app.pins` and `app.pinning`
  - `pinBanner` with `luntu-pins-closed`
  - `afterSignIn`: clear the key on `?signed-in` and set `app.pinning = !!app.pins?.ask`
  - `loadMe` sets `app.pins`, and `finished()` calls `loadMe()`
- New `src/lib/PinDialog.svelte` and `src/lib/PinBanner.svelte` (mockups in §3; test ids `pin-dialog`, `pin-banner`,
  `pin-adopt`, `pin-keep`, `pin-review`, `pin-later`, `pin-banner-close`).
- `src/routes/+layout.svelte`: the `{:else if app.pinning}` branch.
- `src/routes/system/images/+page.svelte`:
  - `<PinBanner />` above `SetupImages`
  - the row hint replaces the `{#if r.changed}` line: `offered` as a link with `image-new-pin`, `own` as the muted
    `Shipped:` line, `kept` as the muted `Kept` line
  - the Version button label
- `src/routes/system/config/+page.svelte`: `<PinBanner review />` below `<SealBanner />`.
- `src/lib/help.ts`: topic `images.pins`.
- Mocks:
  - `mock/system.mjs`: fixture state `pins`; `/me` returns `pins` with `ask` by `s.images`; `images()` rows carry
    `pins`; the route `POST system/images/pins/keep`; the command `images.adopt` with check, preview and run, which
    clears the offered pins; reset.
  - `mock/fixtures.json`: an offered `swift` base, an offered `prep` Docling release, one `own` pin (`webui`).
- Browser walk, new step `pin_notice` in `tests/luntu_browser.py`, called after `sealing`:
  - `lea`, without `s.images`, with `?signed-in` is not asked but sees the row hint as plain text
  - `anna` with `?signed-in`: the pin dialog follows the seal dialog's "Later" and lists both images; "Later" closes it
  - Images page: the banner is there and the row hint "New pin: 3.14-slim-trixie" fits on one line; the own row shows
    "Shipped:"
  - a closed banner stays closed after a reload; the next `?signed-in` brings it back
  - the Configuration banner's "Review on the Images page" navigates
  - "Keep current" removes the banner, and the row shows "Kept"; then reset
  - "Adopt and rebuild" shows the confirmation naming both images; after confirming, no banner and no hint are left
  - screenshots `{theme}-pin-dialog.png`, `{theme}-pin-banner.png`, `{theme}-image-new-pin.png`
  - run only with mocks (AGENTS.md frontend rule)

**WP5: documentation (documentation writer).** After WP2 to WP4. Files, at their new paths after the docs move:

- `docs/loaf/upgrade.md`: new section `## Upgrade to v0.18` at the top. The database keeps the image versions it was
  filled with. After the upgrade and `loaf build luntu`, Luntu asks on sign-in and on the Images and Configuration
  pages: Adopt and rebuild, or Keep current. `loaf config list` and `loaf status` name them. A worker base older than
  the lock's Python is refused by name. Adopt before `loaf build`.
- `docs/loaf/configuration.md` § *Pin image versions*: new pin, your pin and kept, with what each action does.
- `docs/loaf/cli-help.md`: `config` (the pins section), `status` (the `Image pins` line), `build`/`upgrade` (the note
  and the Python precheck).
- `docs/luntu/research.md`, the Images-page sentence: one clause on the new-pin hint.
- Run `tests.test_documentation`.

## Specification wording (approved by the author, 2027-01-02)

- New **IMG-4**: "After an upgrade loaf names every image pin of the settings database (`<name>_image` with its hash,
  `*_version`) that differs from the running release's shipped pin and that the admin did not choose or keep. Luntu
  asks on sign-in and on its Images and Configuration pages whether to adopt them, which saves and applies them and
  rebuilds the images, or to keep the current ones. The CLI names them in `config list`, `status` and `build`. loaf
  never changes a stored pin by itself (CFG-1). A build whose base image's Python does not fit the packaged hash lock
  is refused with the setting's name."
- CTL-5, append: "…; it marks the new pins of a release in each image's row."

## Risks

- **The guard's shipped pins are those of the Luntu image.** The notice appears only after the new release's Luntu
  image runs (`loaf build luntu`, which `loaf build` includes). Before that, the CLI of the new release already
  reports the pins, because it computes them on the host.
- **Variables override the database.** An exported `OLLAMA_IMAGE` or a `.env` with `docker_env_enable` overrides the
  database. The report compares database values only. `loaf status` already lists `.env`.
- **Adopting all pins can be a long build.** The MS-SWIFT worker is 9 GB or more. The preview names every build
  before confirmation, and per-image adoption stays available through the Version dialog.
- **Once-only offer for old own pins.** Pins that an admin chose before this change are offered once (no
  `pins_chosen` yet). "Keep current" settles them.

## Verification

- WP1 to WP3: `cd python-package && ../data/.venv/bin/python -m unittest -bv tests.test_pins tests.test_commands
  tests.test_guard tests.test_luntu_backend tests.test_launcher`, and `loaf test` stays green.
- WP4: `loaf test browser` (mock walk).
- Real check in a disposable namespace (`--namespace pins-NAME`):
  1. Seed a database, then store `images.swift_image = python:3.12-slim-bookworm` with a matching hash through
     `image.pin`.
  2. Delete `pins_chosen` to simulate a database from before this change.
  3. Confirm that the dialog and banners appear, that `loaf config list` says `(new pin)`, and that `loaf build swift`
     refuses with the Python message before any `docker compose build`.
  4. Adopt: confirm that `swift_image` and its hash equal the shipped values, that the facts are cleared and that the
     build succeeds.
  5. Keep on another image: confirm that it does not reappear after a new sign-in.
