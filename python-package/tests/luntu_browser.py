"""Browser check of the Luntu frontend (not a unittest; run it by hand against a served build).

    python3 luntu_browser.py URL [--out DIR] [--offline]

URL is Luntu or the fixture server of `npm run mock` in docker/luntu/web (with MOCK_ONLINE=0 for --offline).
It walks the project page, the Release export form, the advanced drawer, the run view and the export job list in light
and dark theme, saves screenshots, and fails on console errors, requests that leave the origin, more than five settings
on a step card, a missing autobatch chip, a host-folder file that cannot be imported, a validation dataset that does not
reach the plan, a wrong export check or chart dots/line, or a theme that does not change the page.
"""

import argparse
import pathlib
import sys

from playwright.sync_api import sync_playwright


def check(page, ok: bool, text: str, failures: list[str]) -> None:
    print(("ok   " if ok else "FAIL ") + text)
    if not ok:
        failures.append(text)


def no_overflow(page) -> bool:
    """Neither the document nor the scrolling main area is wider than the window."""
    return page.evaluate("""() => {
        const d = document.scrollingElement, m = document.querySelector('main');
        return d.scrollWidth <= d.clientWidth && (!m || m.scrollWidth <= m.clientWidth);
    }""")


def walk(browser, url: str, theme: str, out: pathlib.Path, offline: bool, failures: list[str]) -> str:
    context = browser.new_context(viewport={"width": 1280, "height": 860}, color_scheme="light")
    context.add_init_script(f"localStorage.setItem('luntu-theme', '{theme}')")
    page = context.new_page()
    problems: list[str] = []
    origin = url.split("/", 3)[0] + "//" + url.split("/", 3)[2]
    page.on("console", lambda m: m.type == "error" and problems.append("console: " + m.text))
    page.on("pageerror", lambda e: problems.append("pageerror: " + str(e)))
    page.on("request", lambda r: not r.url.startswith((origin, "data:")) and problems.append("external: " + r.url))
    page.on("dialog", lambda d: d.accept())

    page.request.post(url + "api/mock/reset")  # the fixture server forgets what the previous pass changed (Luntu itself: 404, ignored)
    page.goto(url)
    # A new training opens the step-kind picker directly and offers no default step card.
    page.get_by_test_id("new-project").click()
    page.get_by_test_id("project-name").fill("fresh")
    page.get_by_test_id("project-create").click()
    page.get_by_test_id("stage-train").click()
    page.get_by_test_id("recipe-picker").wait_for(timeout=30000)
    check(page, page.locator(".step").count() == 0,
          "a new training opens the recipe picker without a default step", failures)
    page.get_by_role("link", name="pcb-assistant").first.click()
    page.get_by_role("button", name="Train", exact=True).click()
    page.wait_for_selector("text=Add training step")
    page.locator("section.stack .runcard .link").first.click()
    page.wait_for_selector("[data-testid=selected-run] [data-testid=run-log]")
    check(page, "#/trainings/p1" in page.url and page.get_by_test_id("run-log").count() == 1,
          "selecting a previous training step stays on the training and shows its detail inline", failures)
    check(page, page.get_by_test_id("selected-run").locator("button", has_text="Close").count() == 1,
          "the selected training job has one close button", failures)
    page.get_by_test_id("selected-run").locator("button", has_text="Close").first.click()
    page.screenshot(path=str(out / f"{theme}-project.png"))
    check(page, page.evaluate("document.documentElement.dataset.theme") == theme, f"{theme}: theme applied before paint", failures)

    # The other stages: evaluation scores, release export form, dataset upload with validation
    page.get_by_role("button", name="Evaluate", exact=True).click()
    page.wait_for_selector("text=eval loss")
    eval_text = page.locator("section.stack").inner_text()
    check(page, all(label in eval_text for label in ("Epoch", "Train token acc", "Learning rate", "Grad norm",
                                                    "Evaluation data", "holdout 5% of training data"))
          and "general_qa score" in eval_text and "eval token acc" in eval_text,
          "the evaluation lists training and evaluation statistics and the evaluation data source", failures)
    check(page, page.get_by_test_id("checkpoint-delete").count() >= 1,
          "the training's Evaluate stage offers checkpoint deletion", failures)
    page.get_by_role("button", name="Release", exact=True).click()
    name_input = page.get_by_test_id("export-name")
    page.wait_for_function("() => document.querySelector('[data-testid=export-name]')?.value.length > 0")
    default_name = name_input.input_value()
    check(page, default_name == "qwen3-4b-pcb-assistant",
          f"the release form defaults to <source model>-<project name> (got {default_name!r})", failures)
    checkpoints_select = page.get_by_test_id("export-checkpoint")
    check(page, checkpoints_select.locator("option").count() >= 2, "the release form lists its checkpoints", failures)
    older = checkpoints_select.locator("option").first.get_attribute("value")
    checkpoints_select.select_option(older)
    page.wait_for_timeout(100)
    check(page, checkpoints_select.input_value() == older, "a checkpoint can be selected for release", failures)
    checkpoints_select.select_option(checkpoints_select.locator("option").last.get_attribute("value"))
    page.wait_for_selector("[data-testid=export-check][data-reason=new]")
    export_status = page.get_by_test_id("export-check")
    export_start = page.get_by_test_id("export-start")
    check(page, export_start.is_enabled() and "New model name" in export_status.inner_text(),
          "a new model name is checked and exportable", failures)

    name_input.fill("kept-model")
    page.wait_for_selector("[data-testid=export-check][data-reason=kept]")
    check(page, not export_start.is_enabled() and "never replaced" in export_status.inner_text(),
          "a kept version blocks the export", failures)

    name_input.fill("other-model")
    page.wait_for_selector("[data-testid=export-check][data-reason=other]")
    check(page, not export_start.is_enabled() and "another source" in export_status.inner_text(),
          "another source's model blocks the export", failures)

    name_input.fill("replace-model")
    page.wait_for_selector("[data-testid=export-check][data-reason=replace]")
    check(page, export_start.is_enabled() and export_start.inner_text().strip() == "Replace and export"
          and "last export" in export_status.inner_text(),
          "a replaceable export says so and changes the button", failures)
    page.screenshot(path=str(out / f"{theme}-release.png"))

    name_input.fill("new-model")
    page.wait_for_selector("[data-testid=export-check][data-reason=new]")
    export_start.click()
    page.wait_for_selector("[data-testid=export-jobs] [data-testid=run-card]")
    export_jobs = page.get_by_test_id("export-jobs")
    export_job = export_jobs.get_by_test_id("run-card").first
    check(page, "Export model to ollama" in export_job.inner_text() and "new-model:latest" in export_job.inner_text()
          and export_job.get_attribute("data-status") in ("queued", "running", "succeeded"),
          "starting an export shows an export job with status", failures)
    export_href = export_job.locator("a").first.get_attribute("href")
    page.screenshot(path=str(out / f"{theme}-release-jobs.png"))
    page.get_by_role("button", name="Data", exact=True).click()
    page.set_input_files("input[type=file]", files=[{"name": "qa.jsonl", "mimeType": "application/json", "buffer": b'{"messages": []}\n'}])
    page.get_by_role("button", name="Upload").click()
    page.wait_for_selector("text=Needs fixes")
    page.screenshot(path=str(out / f"{theme}-data.png"))
    # The dataset sources are listed read-only: a JSONL folder is imported into the project, another one is prepared
    host = page.get_by_test_id("dataset-sources")
    check(page, host.get_by_text("boards-qa").count() == 1 and host.get_by_text("neorv32").count() == 1,
          "the dataset sources list their folders", failures)
    check(page, host.get_by_text("first.jsonl").count() == 1, "a loose JSONL file is listed", failures)
    host.get_by_role("row").filter(has_text="boards-qa").get_by_role("button", name="Import").click()
    page.wait_for_selector("text=Imported")
    check(page, host.get_by_role("row").filter(has_text="neorv32").get_by_role("button", name="Prepare").count() == 1,
          "a folder with other files offers Prepare", failures)
    host.get_by_role("row").filter(has_text="neorv32").get_by_role("button", name="Prepare").click()
    page.wait_for_selector("text=Preparing neorv32")
    page.get_by_role("button", name="Train", exact=True).click()

    # A draft step card: at most five settings
    page.get_by_role("button", name="Add training step").click()
    check(page, page.get_by_test_id("recipe-picker").count() == 1, "the recipe picker opens", failures)
    page.screenshot(path=str(out / f"{theme}-picker.png"))
    page.get_by_role("button", name="Close", exact=True).click()
    check(page, page.get_by_test_id("recipe-picker").count() == 0 and page.locator(".step").count() == 0, "the x closes the picker without a step", failures)
    page.get_by_role("button", name="Add training step").click()
    page.keyboard.press("Escape")
    check(page, page.get_by_test_id("recipe-picker").count() == 0 and page.locator(".step").count() == 0, "Escape closes the picker without a step", failures)
    page.get_by_role("button", name="Add training step").click()
    page.get_by_role("button", name="Fine-tuning (SFT, LoRA)").click()
    card = page.locator(".step").last
    check(page, card.get_by_test_id("step-drag").get_attribute("draggable") == "true",
          "a draft step has a drag anchor", failures)
    card.get_by_test_id("step-retype").click()
    picker = page.get_by_test_id("recipe-picker")
    check(page, picker.count() == 1 and picker.get_by_test_id("recipe-pt-lora").count() == 1
          and picker.locator(".opt").first.get_attribute("data-testid") == "recipe-pt-lora"
          and picker.locator(".stat").count() == 16,
          "the step type name reopens the picker with cycle order and example stats", failures)
    page.get_by_test_id("picker-close").click()
    card.locator("select").nth(0).select_option(index=1)
    # Several datasets: the project's own seeds the step, a second one is added as a chip, the validation choice excludes both
    chips = card.get_by_test_id("dataset-chip")
    if chips.count() == 0:
        card.get_by_test_id("step-dataset").select_option(label="pcb-qa v2")
    check(page, chips.count() == 1, "the step starts with one dataset chip", failures)
    card.get_by_test_id("step-dataset").select_option(label="pcb-val.jsonl")
    check(page, chips.count() == 2, "a second dataset is added as a chip", failures)
    check(page, card.get_by_test_id("step-eval").locator("optgroup option").filter(has_text="pcb-val.jsonl").count() == 0,
          "the validation choice excludes the chosen datasets", failures)
    check(page, card.get_by_test_id("step-dataset").locator("option", has_text="pcb-qa v2").count() == 0, "a chosen dataset is not offered again", failures)
    check(page, card.get_by_test_id("step-dataset").locator("option:disabled", has_text="pcb-corpus").count() == 1, "a dataset of another format is disabled", failures)
    plans: list[str] = []
    page.on("request", lambda r: r.url.endswith("api/runs/plan") and plans.append(r.post_data or ""))
    page.wait_for_timeout(600)
    check(page, any('"datasets":["d2","samples:pcb-val.jsonl"]' in body for body in plans), "all chosen datasets reach the plan as datasets", failures)
    page.screenshot(path=str(out / f"{theme}-step-two-datasets.png"))
    card.get_by_role("button", name="Remove dataset pcb-val.jsonl").click()
    check(page, chips.count() == 1, "a chip is removed with its x", failures)
    chip = card.locator(".chip")
    page.wait_for_function("[...document.querySelectorAll('.step .chip')].some((c) => c.textContent.includes('auto:'))")
    check(page, "auto: " in chip.last.inner_text() and " × " in chip.last.inner_text(), "autobatch chip shows 'auto: a × b on ...'", failures)
    check(page, card.locator("select, input").count() + card.locator(".chip").count() <= 5, "a step card shows at most five settings", failures)
    card.get_by_test_id("step-eval").select_option(label="pcb-val.jsonl")
    page.wait_for_function("[...document.querySelectorAll('.step .chip')].some((c) => c.textContent.includes('auto:'))")
    page.wait_for_timeout(600)
    check(page, any('"val_dataset":"samples:pcb-val.jsonl"' in body for body in plans), "a validation dataset id reaches the plan as val_dataset", failures)
    chip.last.click()
    page.screenshot(path=str(out / f"{theme}-step.png"))

    # Advanced drawer: form, search, YAML
    card.get_by_role("button", name="Advanced").click()
    page.wait_for_selector("dialog[open] .group")
    page.get_by_label("Search settings").fill("lora")
    check(page, page.locator("dialog[open] .f").count() > 0, "drawer search finds settings", failures)
    check(page, page.locator("dialog[open] #f-external_plugins, dialog[open] #f-push_to_hub").count() == 0, "refused fields are not offered", failures)
    page.get_by_label("Search settings").fill("")
    page.screenshot(path=str(out / f"{theme}-advanced.png"))
    page.get_by_role("tab", name="YAML").click()
    page.screenshot(path=str(out / f"{theme}-yaml.png"))
    page.keyboard.press("Escape")

    # Run view with the live stream
    page.goto(url + "#/jobs/r2")
    page.wait_for_selector("svg[aria-label='Loss over steps']")
    page.mouse.move(1, 1)
    page.wait_for_timeout(1500)
    check(page, "loss" in page.locator(".log").inner_text(), "run view shows streamed log lines", failures)
    spill = page.get_by_test_id("run-memory-spill")
    check(page, spill.count() == 1 and "spills into system memory" in spill.inner_text(),
          "run view warns when reserved memory exceeds the GPU", failures)
    page.screenshot(path=str(out / f"{theme}-run.png"))
    charts = page.get_by_test_id("run-charts")
    page.wait_for_function("document.querySelectorAll('[data-testid=run-charts] svg').length >= 5")
    check(page, charts.locator("svg").count() >= 5 and charts.get_by_text("Gradient norm").count() == 1
          and charts.get_by_text("Token accuracy").count() == 1, "the run view shows the MS-SWIFT chart grid", failures)
    check(page, charts.locator("circle.mark").count() >= 1, "the loss chart keeps its evaluation markers", failures)
    check(page, page.get_by_test_id("run-eta").count() >= 1 and "ETA" in page.get_by_test_id("run-eta").inner_text(),
          "a running training shows an ETA beside its progress bar", failures)
    loss_svg = page.locator("svg[aria-label='Loss over steps']")
    loss_dots = loss_svg.locator("circle.dot")
    loss_line = loss_svg.locator("polyline.series")
    check(page, loss_line.count() == 1 and loss_dots.count() >= 5, "the loss chart has a line and dots for its points", failures)
    line_count = len((loss_line.get_attribute("points") or "").split())
    check(page, line_count == loss_dots.count(), f"the loss line connects every point ({line_count} points, {loss_dots.count()} dots)", failures)
    before_dots = loss_dots.count()
    page.wait_for_function("(n) => { const svg = document.querySelector('[data-testid=run-charts] svg'); return !!svg && svg.querySelectorAll('circle.dot').length > n; }",
                           arg=before_dots, timeout=5000)
    after_dots = loss_dots.count()
    after_points = len((loss_line.get_attribute("points") or "").split())
    check(page, after_dots > before_dots and after_points == after_dots,
          "a live metric appends both a dot and its line segment", failures)
    for width in (1280, 800):
        page.set_viewport_size({"width": width, "height": 860})
        page.wait_for_timeout(300)
        check(page, no_overflow(page), f"{theme}: the run page does not scroll sideways at {width} px", failures)
        page.screenshot(path=str(out / f"{theme}-run-{width}.png"), full_page=False)
    page.set_viewport_size({"width": 1280, "height": 860})
    page.goto(url + "#/jobs/r3")  # a failed run with a long unbroken error
    page.wait_for_selector(".card.error")
    check(page, no_overflow(page), f"{theme}: a failed run with a long error does not scroll sideways", failures)
    page.screenshot(path=str(out / f"{theme}-run-failed.png"))
    # A prepare run shows its phase and bar
    page.goto(url + "#/jobs/r8")
    page.wait_for_selector("[data-testid=run-phase]")
    check(page, "Converting documents" in page.get_by_test_id("run-phase").inner_text()
          and page.get_by_role("progressbar").count() == 1, "a prepare run shows its progress bar and phase", failures)
    check(page, page.get_by_test_id("run-charts").count() == 0, "a prepare run has no charts", failures)
    # An export job shows its name, checkpoint, status and log, without training charts or checkpoints
    page.goto(url + export_href)
    page.wait_for_selector("[data-testid=run-export-name]")
    check(page, "new-model:latest" in page.get_by_test_id("run-export-name").inner_text()
          and "checkpoint-300" in page.get_by_test_id("run-export-checkpoint").inner_text(),
          "an export run shows its model name and checkpoint", failures)
    check(page, page.get_by_test_id("run-charts").count() == 0 and page.get_by_test_id("run-checkpoints").count() == 0,
          "an export run has no training charts or checkpoints", failures)
    page.wait_for_function("() => document.querySelector('.log')?.textContent?.includes('exporting')")
    check(page, "exporting" in page.locator(".log").inner_text(), "an export run shows its log", failures)
    page.screenshot(path=str(out / f"{theme}-run-export.png"))
    # The runs screen lists export jobs too
    page.goto(url + "#/jobs")
    page.wait_for_selector("table")
    export_row = page.locator("tr").filter(has_text="new-model:latest")
    check(page, export_row.count() == 1 and "Export model to ollama" in export_row.inner_text()
          and export_row.locator(".pill.succeeded, .pill.running, .pill.queued, .pill.retrying, .pill.failed").count() == 1,
          "the runs screen lists export jobs with a generic title, model name and status", failures)
    headers = page.locator("[data-testid=runs-table] thead").inner_text()
    check(page, all(label in headers for label in ("Name", "Type", "Training", "Status", "Started")),
          "the runs screen shows name, type, training and status columns", failures)
    page.wait_for_function("() => document.querySelectorAll('[data-testid=run-row]').length >= 5")
    table_text = page.get_by_test_id("runs-table").inner_text()
    check(page, all(label in table_text for label in ("Training", "Export", "Prepare", "Download")),
          "the runs screen labels run types as Training, Export, Prepare and Download", failures)
    training_row = page.locator("[data-run-id=r1]").inner_text()
    check(page, "Continued pre-training" in training_row and "Qwen3-4B" in training_row and "pcb-corpus" in training_row
          and "LoRA" not in training_row,
          "training runs use the generic title with the model and dataset names below it", failures)
    prepare_row = page.locator("[data-run-id=r8]").inner_text()
    check(page, "Prepare dataset" in prepare_row and "datasheets" in prepare_row,
          "prepare runs use the generic title with the dataset name below it", failures)
    page.get_by_test_id("runs-filter-type").select_option("export")
    page.wait_for_timeout(150)
    export_rows = page.get_by_test_id("run-row")
    check(page, export_rows.count() >= 1 and all("Export model to ollama" in export_rows.nth(i).inner_text() for i in range(export_rows.count())),
          "filtering runs by type Export keeps only export jobs", failures)
    page.get_by_test_id("runs-filter-clear").click()
    page.get_by_test_id("runs-filter-name").fill("qwen2.5")
    page.wait_for_timeout(150)
    check(page, page.get_by_test_id("run-row").count() == 1
          and "Fine-tuning" in page.get_by_test_id("run-row").inner_text()
          and "qwen2.5-0.5b-instruct" in page.get_by_test_id("run-row").inner_text(),
          "filtering runs by name keeps matching runs", failures)
    page.get_by_test_id("runs-filter-clear").click()
    page.get_by_test_id("runs-filter-project").select_option("p2")
    page.wait_for_timeout(150)
    check(page, page.get_by_test_id("run-row").count() == 1 and "vhdl-helper" in page.get_by_test_id("run-row").inner_text(),
          "filtering runs by project keeps that project's runs", failures)
    page.get_by_test_id("runs-filter-clear").click()
    page.get_by_test_id("runs-filter-status").select_option("failed")
    page.wait_for_timeout(150)
    check(page, page.get_by_test_id("run-row").count() == 1 and "failed" in page.get_by_test_id("run-row").inner_text(),
          "filtering runs by status keeps runs with that status", failures)
    page.get_by_test_id("runs-filter-clear").click()
    page.get_by_test_id("runs-sort-name").click()
    page.wait_for_timeout(100)
    first_name = page.get_by_test_id("run-row").first.inner_text()
    page.get_by_test_id("runs-sort-name").click()
    page.wait_for_timeout(100)
    last_name = page.get_by_test_id("run-row").first.inner_text()
    check(page, "Continued pre-training" in first_name and "Prepare dataset" in last_name,
          "clicking the name header sorts runs in both directions", failures)
    for column, testid in (("type", "runs-sort-type"), ("training", "runs-sort-project"), ("status", "runs-sort-status")):
        page.get_by_test_id(testid).click()
        page.wait_for_timeout(100)
        check(page, ("Training".title() if column == "training" else column.title())
              in page.locator("th[aria-sort=ascending], th[aria-sort=descending]").first.inner_text(),
              f"clicking the {column} header sorts runs by {column}", failures)
    page.screenshot(path=str(out / f"{theme}-runs.png"))

    # The datasets page offers the dataset sources
    page.goto(url + "#/datasets")
    page.wait_for_selector("text=Dataset sources")
    check(page, page.get_by_test_id("dataset-sources").get_by_role("button", name="Import").count() >= 1, "the datasets page can import sources", failures)
    bar = page.get_by_test_id("dataset-sources").get_by_role("row").filter(has_text="datasheets").get_by_test_id("prepare-progress")
    check(page, bar.count() == 1 and bar.get_by_role("progressbar").get_attribute("aria-valuenow") == "48"
          and "Converting documents" in bar.inner_text() and "2 failed (10.5 % now, 5 % total)" in bar.inner_text(),
          "a source being prepared shows its progress bar, phase and failed-file percentage", failures)
    page.screenshot(path=str(out / f"{theme}-datasets.png"))

    # An error belongs to the page where it happened
    seen = len(problems)
    page.goto(url + "#/trainings/does-not-exist")
    page.wait_for_selector("[role=alert]")
    page.goto(url + "#/datasets")
    page.wait_for_selector("text=Dataset sources")
    page.wait_for_timeout(300)
    check(page, page.locator("[role=alert]").count() == 0, "an error banner does not follow to the next page", failures)
    del problems[seen:]  # the refused request of this check is expected

    # Downloads exist only when online
    page.goto(url + "#/models")
    page.wait_for_selector("text=Research models")
    has_form = page.get_by_placeholder("owner/name").count() == 1
    check(page, has_form != offline, f"download form is {'hidden' if offline else 'shown'}", failures)
    check(page, page.get_by_test_id("ollama-skeleton").count() == 1,
          "the models page shows skeleton placeholders while Ollama models load", failures)
    page.wait_for_selector("[data-testid=ollama-models]")
    check(page, page.get_by_test_id("ollama-skeleton").count() == 0
          and "granite-4.0-h-350m:latest" in page.get_by_test_id("ollama-models").inner_text(),
          "the models page lists the models available in Ollama", failures)
    check(page, page.get_by_test_id("checkpoint-group-table").count() == 0
          and page.get_by_test_id("checkpoint-group-toggle").count() >= 1,
          "checkpoints are grouped under a collapsed training row", failures)
    page.get_by_test_id("checkpoint-group-toggle").first.click()
    page.wait_for_selector("[data-testid=checkpoint-group-table]")
    check(page, "checkpoint-300" in page.get_by_test_id("checkpoint-group-table").inner_text(),
          "expanding the training row shows its checkpoints", failures)
    check(page, page.get_by_test_id("checkpoint-group-table").get_by_test_id("checkpoint-delete").count() >= 1,
          "the Models page checkpoint list offers deletion", failures)
    page.get_by_test_id("checkpoint-group-table").get_by_test_id("checkpoint-delete").first.click()
    page.wait_for_function("() => !document.querySelector('[data-testid=checkpoint-group-table]')?.innerText.includes('checkpoint-200')")
    check(page, "checkpoint-200" not in page.get_by_test_id("checkpoint-group-table").inner_text()
          and "checkpoint-300" in page.get_by_test_id("checkpoint-group-table").inner_text(),
          "a checkpoint can be deleted from the Models page", failures)
    page.wait_for_selector("[data-testid=promote-name]")
    page.get_by_test_id("promote-name").fill("promoted-tiny")
    page.get_by_test_id("promote-start").click()
    page.wait_for_selector("[data-testid=promote-jobs] [data-testid=run-card]")
    check(page, "Create research model" in page.get_by_test_id("promote-jobs").inner_text(),
          "the Models page creates a research model from a checkpoint", failures)
    page.wait_for_function("() => document.querySelector('[data-testid=research-models]')?.innerText.includes('promoted-tiny')",
                           timeout=6000)
    check(page, "promoted-tiny" in page.get_by_test_id("research-models").inner_text(),
          "the promoted research model appears in the Luntu model list", failures)
    page.get_by_test_id("checkpoint-group-toggle").first.click()
    page.wait_for_selector("[data-testid=model-export-check][data-reason=new]")
    check(page, page.get_by_test_id("model-export-training").locator("option").count() >= 1
          and page.get_by_test_id("model-export-checkpoint").locator("option").count() >= 1,
          "the workspace export flow selects a training and then a checkpoint", failures)
    page.get_by_test_id("model-export-training").select_option("p1")
    page.wait_for_timeout(400)
    page.get_by_test_id("model-export-checkpoint").select_option(
        page.get_by_test_id("model-export-checkpoint").locator("option").first.get_attribute("value"))
    page.wait_for_timeout(400)
    page.get_by_test_id("model-export-start").click()
    page.wait_for_selector("[data-testid=model-export-jobs] [data-testid=run-card]:has-text('qwen3-4b-pcb-assistant')")
    export_job = page.get_by_test_id("model-export-jobs").get_by_test_id("run-card").filter(has_text="qwen3-4b-pcb-assistant").first
    check(page, "Export model to ollama" in export_job.inner_text(),
          "the workspace export flow starts an export job for a training checkpoint", failures)
    models_table = page.get_by_test_id("ollama-models")
    replace_row = models_table.locator("tr").filter(has_text="replace-model:latest")
    replace_row.get_by_test_id("ollama-rename").click()
    page.get_by_test_id("ollama-rename-input").fill("renamed-model:latest")
    page.get_by_test_id("ollama-rename-input").press("Enter")
    page.wait_for_function("() => document.querySelector('[data-testid=ollama-models]')?.innerText.includes('renamed-model:latest')")
    renamed_row = page.get_by_test_id("ollama-models").locator("tr").filter(has_text="renamed-model:latest")
    check(page, "replace-model:latest" not in page.get_by_test_id("ollama-models").inner_text(),
          "an Ollama model can be renamed from the models page", failures)
    renamed_row.get_by_test_id("ollama-delete").click()
    page.wait_for_function("() => !document.querySelector('[data-testid=ollama-models]')?.innerText.includes('renamed-model:latest')")
    check(page, "granite-4.0-h-350m:latest" in page.get_by_test_id("ollama-models").inner_text(),
          "an Ollama model can be deleted from the models page", failures)
    page.screenshot(path=str(out / f"{theme}-models.png"))
    page.goto(url + "#/no-such-place")
    page.wait_for_selector("[data-testid=error-title]")
    check(page, "Wrong pier" in page.get_by_test_id("error-title").inner_text() and "423" not in page.get_by_test_id("error-title").inner_text(),
          "an unknown page shows the funny Luntu error page", failures)
    page.goto(url + "#/checkpoints")
    page.wait_for_selector("text=Checkpoints")
    check(page, page.get_by_test_id("evaluation-repeat").count() >= 1,
          "checkpoints list a repeat action for their training step", failures)
    check(page, page.get_by_test_id("checkpoint-delete").count() >= 1,
          "the Checkpoints page offers checkpoint deletion", failures)
    page.goto(url + "#/evaluation")
    page.wait_for_selector("text=Evaluation")
    check(page, page.get_by_test_id("model-evaluation").count() == 1
          and page.get_by_test_id("evaluation-open").count() >= 1,
          "the Evaluation page owns model and checkpoint evaluation", failures)
    sidebar = page.locator("nav.side").text_content() or ""
    check(page, all(word in sidebar for word in ("Training", "Resources", "Checkpoints", "Evaluation", "Jobs"))
          and "GPU 93 %" in sidebar and "CPU 14 %" in sidebar,
          "the sidebar groups Training and Resources and shows GPU and CPU figures", failures)
    page.goto(url + "#/datasets")
    page.wait_for_selector("text=pcb-qa v2")
    check(page, page.get_by_test_id("dataset-rename").count() >= 1
          and page.get_by_test_id("dataset-delete").count() >= 1,
          "user datasets offer pencil and trash actions", failures)
    more = page.get_by_test_id("training-menu").first.bounding_box()
    check(page, more is not None and more["width"] <= 36, "the training action button uses only its own small width", failures)
    page.get_by_test_id("training-menu").first.click()
    page.wait_for_selector(".tmenu")
    menu_box = page.locator(".tmenu").bounding_box()
    check(page, menu_box is not None and menu_box["width"] <= 80,
          f"the training actions dropdown is icon-sized (got {menu_box and round(menu_box['width'])} px)", failures)
    page.locator("main").click(position={"x": 20, "y": 80})
    page.wait_for_timeout(100)
    check(page, page.locator(".tmenu").count() == 0, "the training actions dropdown closes on an outside click", failures)

    check(page, not problems, f"{theme}: no console errors or external requests {problems[:3]}", failures)
    background = page.evaluate("getComputedStyle(document.body).backgroundColor")
    context.close()
    return background


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("url")
    parser.add_argument("--out", default=".")
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    failures: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        colors = {t: walk(browser, args.url.rstrip("/") + "/", t, out, args.offline, failures) for t in ("light", "dark")}
        # System theme (the default) follows the browser's color scheme; the account menu switches it.
        context = browser.new_context(color_scheme="dark")
        page = context.new_page()
        page.goto(args.url)
        page.wait_for_selector("text=Training")
        system = page.evaluate("getComputedStyle(document.body).backgroundColor")
        check(page, system == colors["dark"], "system theme follows prefers-color-scheme: dark", failures)
        page.get_by_role("button", name="anna").click()
        page.get_by_role("radio", name="Light").click()
        check(page, page.evaluate("getComputedStyle(document.body).backgroundColor") == colors["light"], "account menu switches to light", failures)
        page.locator("main").click(position={"x": 30, "y": 60})
        page.wait_for_timeout(100)
        check(page, page.get_by_role("link", name="Sign out").count() == 0, "the account menu closes on an outside click", failures)
        page.locator(".who").click()
        page.wait_for_selector("text=Light")
        check(page, page.evaluate("localStorage.getItem('luntu-theme')") == "light", "the choice is stored", failures)
        check(page, page.get_by_role("link", name="Sign out").get_attribute("href") == "/loaf/logout", "sign out links to the gate", failures)
        side = page.locator("nav.side")
        before = side.bounding_box()
        resizer = page.locator(".resizer")
        rb = resizer.bounding_box()
        page.mouse.move(rb["x"] + 3, rb["y"] + 80)
        page.mouse.down()
        page.mouse.move(rb["x"] + 63, rb["y"] + 80)
        page.mouse.up()
        after = side.bounding_box()
        check(page, before and after and after["width"] >= before["width"] + 50,
              "the left sidebar can be resized with the mouse", failures)
        context.close()
        browser.close()
    check(None, colors["light"] != colors["dark"], f"themes differ: {colors}", failures)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
