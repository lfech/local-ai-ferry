"""Browser check of the Luntu frontend (not a unittest; run it by hand against a served build).

    python3 luntu_browser.py URL [--out DIR] [--offline]

URL is Luntu or the fixture server of `npm run mock` in docker/luntu/web (with MOCK_ONLINE=0 for --offline).
It walks the project page, the Release export form, the advanced drawer, the run view and the export job list in light
and dark theme, saves screenshots, and fails on console errors, requests that leave the origin, more than five settings
on a step card, a missing autobatch chip, a host-folder file that cannot be imported, a validation dataset that does not
reach the plan, a wrong export check or chart dots/line, steps that do not move while one is dragged, a sidebar that
does not hide and return, or a theme that does not change the page.
The control center is walked too, as several accounts (?as=NAME on the fixture server): the sidebar and its folding, locked
entries, the confirmation dialog, sorting, configuration edits, secrets, the account panel, a Viewer without changing buttons,
a Researcher without System, a missing worker image and a narrow window.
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


def reorder_steps(page, out: pathlib.Path, theme: str, failures: list[str]) -> None:
    """Drag the training steps like icons on a phone: the others make room during the drag, not only after it."""
    for name in ("Continued pre-training (LoRA)", "Preference tuning (DPO, LoRA)"):
        page.get_by_role("button", name="Add training step").click()
        page.get_by_test_id("recipe-picker").get_by_role("button", name=name).click()
    steps = page.get_by_test_id("train-step")
    titles = lambda: [t.strip() for t in page.get_by_test_id("step-retype").all_inner_texts()]
    numbers = lambda: [steps.nth(i).get_attribute("aria-label") for i in range(steps.count())]
    tops = lambda: [steps.nth(i).bounding_box()["y"] for i in range(steps.count())]
    page.wait_for_function("[...document.querySelectorAll('.step')].every((s) => s.textContent.includes('auto:'))")
    page.wait_for_timeout(600)  # the plans are loaded, so the cards keep their height
    before, labels = titles(), numbers()
    page.evaluate("document.querySelector('main').scrollTop = document.querySelector('[data-reorder]').offsetTop - 120")
    grip = steps.first.get_by_test_id("step-drag").bounding_box()
    x, y = grip["x"] + grip["width"] / 2, grip["y"] + grip["height"] / 2
    start = tops()
    reach = start[1] - start[0]
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 30, y + reach * 0.4, steps=4)
    page.mouse.move(x + 30, y + reach * 0.8, steps=4)
    page.wait_for_timeout(300)
    during = tops()
    check(page, abs(during[0] - start[0] - reach * 0.8) < 12, "a dragged step follows the pointer", failures)
    check(page, during[1] < start[1] - 50 and abs(during[2] - start[2]) < 3,
          "the passed step glides into the free place during the drag, the next one stays", failures)
    check(page, titles() == before and numbers() == [labels[1], labels[0], labels[2]],
          "the step numbers already show the new order during the drag", failures)
    page.screenshot(path=str(out / f"{theme}-step-drag.png"))
    page.keyboard.press("Escape")
    page.wait_for_timeout(350)
    check(page, titles() == before and all(abs(a - b) < 2 for a, b in zip(tops(), start)), "Escape puts the dragged step back", failures)
    page.mouse.up()
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x, y + reach * 0.8, steps=6)
    page.mouse.up()
    page.wait_for_timeout(350)
    check(page, titles() == [before[1], before[0], before[2]] and numbers() == labels, "a released step keeps its new place", failures)
    page.get_by_test_id("step-drag").nth(1).focus()
    page.keyboard.press("ArrowUp")
    page.wait_for_timeout(100)
    check(page, titles() == before, "an arrow key on the grip moves the step", failures)
    for _ in range(2):
        steps.last.get_by_role("button", name="Remove this step").click()


def hide_sidebar(page, out: pathlib.Path, theme: str, failures: list[str]) -> None:
    """The sidebar slides out with its button or a narrow window and returns with the menu button."""
    left = lambda: page.locator("nav.side").bounding_box()["x"]
    main = lambda: page.locator("main").bounding_box()
    settle = lambda: page.wait_for_timeout(400)
    wide = main()["x"]
    page.get_by_test_id("sidebar-hide").click()
    page.wait_for_timeout(110)
    brand = page.get_by_test_id("luntu-brand")
    check(page, -wide < left() < 0 and 0 < main()["x"] < wide and brand.is_visible() and "Luntu" in brand.inner_text()
          and brand.locator("svg").count() >= 1 and brand.evaluate("e => getComputedStyle(e).zIndex") == "40",
          "the sidebar slides out while the page widens and the Luntu brand stays in front", failures)
    settle()
    check(page, main()["x"] == 0 and not page.get_by_test_id("sidebar-hide").is_visible()
          and brand.is_visible() and brand.bounding_box()["x"] >= 0,
          "a hidden sidebar leaves the page the whole width while the Luntu brand stays visible", failures)
    page.screenshot(path=str(out / f"{theme}-sidebar-hidden.png"))
    page.reload()
    page.get_by_test_id("sidebar-show").wait_for()
    page.evaluate("document.querySelector('main').scrollTop = 400")
    page.wait_for_timeout(50)
    check(page, page.get_by_test_id("sidebar-show").bounding_box()["y"] >= 0, "the menu button stays in reach on a scrolled page", failures)
    check(page, main()["x"] == 0, "the sidebar stays hidden after a reload", failures)
    page.get_by_test_id("sidebar-show").click()
    settle()
    check(page, left() == 0 and main()["x"] == wide and not page.get_by_test_id("sidebar-show").is_visible(), "the menu button brings the sidebar back", failures)
    page.set_viewport_size({"width": 780, "height": 860})
    page.wait_for_timeout(110)
    check(page, -wide < left() < 0, "a narrow window slides the sidebar out", failures)
    settle()
    check(page, main()["x"] == 0 and page.get_by_test_id("luntu-brand").is_visible(),
          "a narrow window shows the page alone with the Luntu brand visible", failures)
    page.evaluate("document.querySelector('main').scrollTop = 0")
    menu, first = page.get_by_test_id("sidebar-show").bounding_box(), page.locator("main .page > *").first.bounding_box()
    check(page, menu["y"] + menu["height"] <= first["y"], "the menu button does not cover the page", failures)
    page.get_by_test_id("sidebar-show").click()
    settle()
    check(page, left() == 0 and main()["x"] == 0, "on a narrow window the sidebar opens over the page", failures)
    page.screenshot(path=str(out / f"{theme}-sidebar-narrow.png"))
    page.get_by_role("button", name="Close menu").click(position={"x": 700, "y": 400})
    settle()
    page.set_viewport_size({"width": 1280, "height": 860})
    settle()
    check(page, left() == 0 and main()["x"] == wide, "a wide window brings the sidebar back", failures)


def is_red_trash(page, testid: str) -> bool:
    """The first button of this test id shows an icon without text, in the theme's red."""
    return page.get_by_test_id(testid).first.evaluate("""(b) => {
        const probe = document.body.appendChild(document.createElement('i'));
        probe.style.color = 'var(--bad)';
        const red = getComputedStyle(probe).color;
        probe.remove();
        return b.querySelector('svg') !== null && b.textContent.trim() === '' && !!b.getAttribute('aria-label') && getComputedStyle(b).color === red;
    }""")


def resources_and_about(page, url: str, theme: str, out: pathlib.Path, failures: list[str]) -> None:
    """The popup of the sidebar's GPU field and the pages of the About section."""
    page.get_by_test_id("gpu-open").click()
    popup = page.get_by_test_id("resource-popup")
    popup.get_by_test_id("resource-gpu").wait_for()
    shown = {m.get_attribute("aria-label") + " " + m.get_attribute("aria-valuenow") for m in popup.get_by_role("meter").all()}
    check(page, shown == {"CPU 14", "Memory 42", "Utilization 93", "Memory 71"}, f"the resource popup shows its four meters (got {sorted(shown)})", failures)
    page.screenshot(path=str(out / f"{theme}-resources.png"))
    page.keyboard.press("Escape")
    page.wait_for_timeout(100)
    check(page, popup.count() == 0, "Escape closes the resource popup", failures)
    check(page, page.get_by_test_id("side-about").get_attribute("aria-expanded") == "false"
          and not page.get_by_test_id("side-licenses").is_visible(), "the About section starts folded", failures)
    page.get_by_test_id("side-about").click()
    page.get_by_test_id("side-dataset-support").click()
    page.get_by_test_id("support-formats").wait_for()
    support = page.get_by_test_id("support-formats").inner_text()
    check(page, page.get_by_test_id("support-files").count() == 2 and page.get_by_text(".docx", exact=True).count() == 1
          and all(name in support for name in ("KTO", "ORPO", "SimPO")) and no_overflow(page),
          "Dataset file support lists formats, file types and KTO/ORPO/SimPO", failures)
    page.screenshot(path=str(out / f"{theme}-file-support.png"))
    page.get_by_test_id("side-licenses").click()
    page.get_by_test_id("license-own").wait_for()
    rows = page.get_by_test_id("license-row")
    links = [a.get_attribute("href") for a in rows.get_by_role("link").all()]
    check(page, "Redistribution and use in source" in page.get_by_test_id("license-own").inner_text()
          and rows.count() > 30 and len(links) == rows.count() and all(h.startswith("https://") for h in links) and no_overflow(page),
          "Licenses shows loaf's full text and a link for every component", failures)
    page.screenshot(path=str(out / f"{theme}-licenses.png"))
    page.get_by_role("searchbox", name="Filter components").fill("AGPL")
    check(page, rows.count() == 1 and "SearXNG" in rows.first.inner_text(), "the component filter finds a license", failures)


def walk(browser, url: str, theme: str, out: pathlib.Path, offline: bool, failures: list[str]) -> str:
    context = browser.new_context(viewport={"width": 1280, "height": 860}, color_scheme="light")
    context.add_init_script(f"localStorage.setItem('luntu-theme', '{theme}')")
    page = context.new_page()
    problems: list[str] = []
    origin = url.split("/", 3)[0] + "//" + url.split("/", 3)[2]
    page.on("console", lambda m: m.type == "error" and problems.append(f"console: {m.text} {(m.location or {}).get('url', '')}"))
    page.on("pageerror", lambda e: problems.append("pageerror: " + str(e)))
    page.on("request", lambda r: not r.url.startswith((origin, "data:")) and problems.append("external: " + r.url))
    page.on("dialog", lambda d: d.accept())

    page.request.post(url + "api/mock/reset")  # the fixture server forgets what the previous pass changed (Luntu itself: 404, ignored)
    page.goto(url)
    # A new training opens the step-kind picker directly and offers no default step card.
    check(page, page.get_by_test_id("new-project").inner_text().strip() == "New project"
          and page.locator("nav.side .head").first.text_content() == "Training", "the Training section offers New project", failures)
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
    close = page.get_by_test_id("selected-run").get_by_role("button", name="Close details")
    check(page, close.count() == 1 and close.locator("svg").count() == 1,
          "the selected training job has one x close button", failures)
    close.click()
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
    card.get_by_test_id("step-retype").click()
    picker = page.get_by_test_id("recipe-picker")
    check(page, picker.count() == 1 and picker.get_by_test_id("recipe-pt-lora").count() == 1
          and picker.locator(".opt").first.get_attribute("data-testid") == "recipe-pt-lora"
          and picker.locator(".opt").count() == 11 and picker.locator(".stat").count() == 22
          and all(picker.get_by_test_id(f"recipe-{rid}").count() == 1 for rid in ("kto-lora", "orpo-lora", "simpo-lora")),
          "the step type name reopens the picker with cycle order, eleven recipes and 22 example stats", failures)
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
    check(page, card.locator("select:not(.preset-select), input").count() + card.locator(".chip").count() <= 5, "a step card shows at most five settings", failures)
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
    reorder_steps(page, out, theme, failures)
    hide_sidebar(page, out, theme, failures)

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

    # The datasets page shows all datasets and host-folder sources in one table, with a Source column.
    page.goto(url + "#/datasets")
    page.wait_for_selector("[data-testid=datasets-table]")
    check(page, page.get_by_role("row").filter(has_text="boards-qa").get_by_role("button", name="Import").count() >= 1,
          "the datasets table can import host-folder sources", failures)
    check(page, page.get_by_role("row").filter(has_text="Host folder").count() >= 1
          and page.get_by_role("row").filter(has_text="Docker volume").count() >= 1,
          "the datasets table has a Source column for host-folder and Docker-volume locations", failures)
    bar = page.get_by_test_id("datasets-table").get_by_role("row").filter(has_text="datasheets").get_by_test_id("prepare-progress")
    check(page, bar.count() == 1 and bar.get_by_role("progressbar").get_attribute("aria-valuenow") == "48"
          and "Converting documents" in bar.inner_text() and "2 failed (10.5 % now, 5 % total)" in bar.inner_text(),
          "a source being prepared shows its progress bar, phase and failed-file percentage", failures)
    page.screenshot(path=str(out / f"{theme}-datasets.png"))
    page.get_by_test_id("datasets-table").get_by_role("button", name="Preview").first.click()
    page.get_by_test_id("dataset-preview").wait_for()
    card, x = page.get_by_test_id("dataset-preview").bounding_box(), page.get_by_test_id("preview-close").bounding_box()
    check(page, card["x"] + card["width"] - (x["x"] + x["width"]) < 40, "the x of the dataset preview sits at its far right", failures)
    page.get_by_test_id("preview-close").click()
    check(page, page.get_by_test_id("dataset-preview").count() == 0, "the dataset preview closes with its x", failures)

    # An error belongs to the page where it happened
    seen = len(problems)
    page.goto(url + "#/trainings/does-not-exist")
    page.wait_for_selector("[role=alert]")
    page.goto(url + "#/datasets")
    page.get_by_test_id("datasets-table").wait_for()
    page.wait_for_timeout(300)
    check(page, page.locator("[role=alert]").count() == 0, "an error banner does not follow to the next page", failures)
    del problems[seen:]  # the refused request of this check is expected

    # Downloads exist only when online
    page.goto(url + "#/models")
    page.wait_for_selector("text=Research models")
    check(page, page.get_by_placeholder("owner/name").count() == 0,
          "the Models page has no Hugging Face download form (it lives in System Models)", failures)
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
    check(page, all(word in sidebar for word in ("Training", "Resources", "Checkpoints", "Jobs", "Publish", "Evaluation", "Publish to Chat"))
          and "GPU 93 %" in sidebar and "CPU 14 %" in sidebar,
          "the sidebar groups Training, Resources and Publish and shows GPU and CPU figures", failures)
    check(page, page.get_by_role("link", name="Models").first.get_attribute("href") == "#/system/models"
          and page.get_by_role("link", name="Publish to Chat", exact=True).get_attribute("href") == "#/models",
          "Resources Models opens System Models while Publish to Chat opens the research models/export page", failures)
    page.goto(url + "#/datasets")
    page.wait_for_selector("text=pcb-qa v2")
    check(page, page.get_by_test_id("dataset-rename").count() >= 1
          and page.get_by_test_id("dataset-delete").count() >= 1,
          "user datasets offer pencil and trash actions", failures)
    check(page, is_red_trash(page, "dataset-delete"), "a delete button is a red trash can", failures)
    form = page.get_by_test_id("dataset-upload")
    form.locator("input[type=file]").set_input_files(files=[{"name": "manuals.tar.gz", "mimeType": "application/gzip", "buffer": b"archive"}])
    form.get_by_role("button", name="Upload").click()
    page.get_by_test_id("source-uploaded").wait_for()
    uploaded = page.get_by_test_id("source-row").filter(has_text="manuals")
    check(page, uploaded.count() == 1 and "Docker volume" in uploaded.inner_text()
          and uploaded.get_by_role("button", name="Prepare").is_enabled(),
          "the Datasets page uploads an archive as a source that Prepare accepts", failures)
    page.screenshot(path=str(out / f"{theme}-datasets-upload.png"))
    seen = len(problems)
    form.locator("input[type=file]").set_input_files(files=[{"name": "manuals.tar", "mimeType": "application/x-tar", "buffer": b"archive"}])
    form.get_by_role("button", name="Upload").click()
    form.get_by_role("alert").wait_for()
    check(page, "exists already" in form.get_by_role("alert").inner_text(), "a second source of the same name is refused", failures)
    del problems[seen:]  # the refused request of this check is expected
    hosted = page.get_by_test_id("source-row").filter(has_not_text="manuals")
    check(page, uploaded.get_by_test_id("source-delete").count() == 1 and is_red_trash(page, "source-delete")
          and hosted.get_by_test_id("source-delete").count() == 0,
          "an uploaded source has a red trash can, a host folder none", failures)
    uploaded.get_by_test_id("source-delete").click()
    uploaded.wait_for(state="detached")
    check(page, page.get_by_test_id("source-row").filter(has_text="manuals").count() == 0,
          "deleting an uploaded source removes it from the list", failures)
    resources_and_about(page, url, theme, out, failures)
    page.goto(url + "#/datasets")
    page.wait_for_selector("text=pcb-qa v2")
    more = page.get_by_test_id("training-menu").first.bounding_box()
    check(page, more is not None and more["width"] <= 36, "the training action button uses only its own small width", failures)
    side = page.locator("nav.side").bounding_box()
    check(page, side["width"] == 248 and more["x"] + more["width"] <= side["width"],
          "the sidebar starts at its default width and does not cut off the training actions", failures)
    page.get_by_test_id("training-menu").first.click()
    page.wait_for_selector(".tmenu")
    menu_box = page.locator(".tmenu").bounding_box()
    check(page, menu_box is not None and menu_box["width"] <= 80,
          f"the training actions dropdown is icon-sized (got {menu_box and round(menu_box['width'])} px)", failures)
    page.locator("main").click(position={"x": 20, "y": 80})
    page.wait_for_timeout(100)
    check(page, page.locator(".tmenu").count() == 0, "the training actions dropdown closes on an outside click", failures)

    # Export → Export deletes a research model through loaf's typed command, as System → Models does.
    page.goto(url + "#/models")
    research = page.get_by_test_id("research-models")
    research.wait_for()
    row = research.get_by_role("row").filter(has_text="qwen2.5-0.5b-instruct")
    check(page, is_red_trash(page, "research-delete"), "research models have a red trash can on the Export page", failures)
    row.get_by_test_id("research-delete").click()
    page.get_by_test_id("confirm-yes").click()
    row.wait_for(state="detached", timeout=15000)
    check(page, research.get_by_role("row").filter(has_text="qwen2.5-0.5b-instruct").count() == 0,
          "a deleted research model leaves the Export page", failures)

    check(page, not problems, f"{theme}: no console errors or external requests {problems[:3]}", failures)
    background = page.evaluate("getComputedStyle(document.body).backgroundColor")
    context.close()
    return background


def settle(page, ms: int = 450) -> None:
    page.wait_for_timeout(ms)


def names(page, selector: str) -> list[str]:
    return [t.strip() for t in page.locator(selector).all_inner_texts()]


def open_page(page, url: str, name: str) -> None:
    page.goto(url + "#/system/" + name)
    page.wait_for_selector("main h1")
    settle(page, 300)


def confirm(page, verb: str | None = None) -> None:
    """Confirms the open command dialog with its verb button and waits until the running command is over."""
    page.get_by_test_id("confirm-yes").click()
    page.wait_for_selector("[data-testid=confirm]", state="detached")
    page.wait_for_selector("[data-testid=command-bar]", timeout=5000)
    page.wait_for_selector("[data-testid=command-bar]", state="detached", timeout=15000)
    settle(page, 300)


def changing_buttons(page) -> list[str]:
    """Enabled buttons of the page that change something: not the sorting, sections, inspection and kind choices."""
    return page.evaluate("""() => [...document.querySelectorAll('main button:not(:disabled)')]
        .filter((b) => !b.classList.contains('sort') && !b.classList.contains('link') && !/^(section-|volume-inspect|model-kind|leftovers-info|backup-info-open)/.test(b.dataset.testid ?? ''))
        .map((b) => b.textContent.trim() || b.getAttribute('aria-label') || b.dataset.testid)""")


def sidebar_and_dialogs(page, url: str, theme: str, out: pathlib.Path, failures: list[str]) -> None:
    """Sidebar order and folding, the confirmation dialog, running command bar and the Activity list."""
    page.goto(url)
    page.wait_for_selector("[data-testid=side-overview]")
    settle(page)
    check(page, "#/system/overview" in page.url, "the start page opens the Overview for an account that sees the system", failures)
    top = [page.get_by_test_id(f"side-{n}").bounding_box()["y"] for n in ("overview", "chat", "insight", "research", "system")]
    check(page, top == sorted(top), "the sidebar lists Overview, Chat (OpenWebUI), Insight (OpenLIT), Research and System in this order", failures)
    check(page, "Online" in page.get_by_test_id("side-overview").inner_text(), "Overview shows the mode pill", failures)
    for name, port in (("chat", "3000"), ("insight", "3001")):
        link = page.get_by_test_id(f"side-{name}")
        check(page, link.get_attribute("target") == "_blank" and "noopener" in (link.get_attribute("rel") or "")
              and link.get_attribute("href").endswith(port), f"{name} opens its service in a new tab with rel=noopener", failures)
    system = page.get_by_test_id("side-system")
    check(page, system.get_attribute("aria-expanded") == "true" and system.inner_text().strip() == "System"
          and page.get_by_role("link", name="Configuration").is_visible(), "System is unfolded and its button has no hide text", failures)
    check(page, [t for t in names(page, "#fold-system a")] == ["Configuration", "Models", "Secrets", "Images", "Volumes", "Exports / Backups", "Activity"],
          "System holds Configuration, Models, Secrets, Images, Volumes, Exports / Backups and Activity", failures)
    system.click()
    settle(page)
    check(page, system.get_attribute("aria-expanded") == "false" and not page.get_by_role("link", name="Configuration").is_visible(),
          "System folds with its chevron", failures)
    page.reload()
    page.wait_for_selector("[data-testid=side-system]")
    check(page, page.get_by_test_id("side-system").get_attribute("aria-expanded") == "false", "the folded state is kept per browser", failures)
    page.get_by_test_id("side-system").click()
    page.get_by_test_id("side-research").click()
    settle(page)
    check(page, page.get_by_test_id("side-research").get_attribute("aria-expanded") == "false"
          and page.get_by_test_id("new-project").count() == 1 and not page.get_by_test_id("new-project").is_visible(),
          "Research folds and hides the training list", failures)
    page.get_by_test_id("side-research").click()
    settle(page)
    check(page, page.get_by_test_id("new-project").is_visible(), "Research unfolds again", failures)
    check(page, page.locator("nav.side .scroll .item").nth(5).get_attribute("data-testid") != "new-project"
          and page.get_by_test_id("new-project").bounding_box()["y"] > page.get_by_test_id("project-link").last.bounding_box()["y"],
          "New project stays below the last training", failures)

    # The confirmation dialog: preview, collapsible Docker command, Escape and a click outside cancel.
    row = lambda sid: page.locator(f"[data-service={sid}]")
    row("telemetry").get_by_test_id("service-toggle").click()
    page.wait_for_selector("[data-testid=confirm]")
    dialog = page.locator("dialog[open]")
    check(page, "Stop Telemetry collector?" in dialog.inner_text() and "Its data stays" in dialog.inner_text()
          and "Its container is removed" in dialog.inner_text(), "the dialog shows the title and the text of the preview", failures)
    check(page, not page.locator("dialog[open] details").evaluate("d => d.open"), "the Docker commands start folded", failures)
    page.locator("dialog[open] summary").click()
    check(page, "docker compose rm --stop --force insight-telemetry" in dialog.locator("pre").inner_text(), "the Docker command is shown when unfolded", failures)
    danger = page.get_by_test_id("confirm-yes").evaluate("b => getComputedStyle(b).backgroundColor")
    ordinary = page.get_by_test_id("confirm-cancel").evaluate("b => getComputedStyle(b).backgroundColor")
    check(page, danger != ordinary and page.get_by_test_id("confirm-yes").inner_text() == "Stop", "a dangerous verb button is red", failures)
    page.screenshot(path=str(out / f"{theme}-confirm.png"))
    page.keyboard.press("Escape")
    settle(page, 150)
    check(page, page.locator("dialog[open]").count() == 0 and row("telemetry").inner_text().count("Running") == 1, "Escape cancels and changes nothing", failures)
    row("telemetry").get_by_test_id("service-toggle").click()
    page.wait_for_selector("[data-testid=confirm]")
    page.mouse.click(5, 5)
    settle(page, 150)
    check(page, page.locator("dialog[open]").count() == 0 and "Running" in row("telemetry").inner_text(), "a click outside cancels and changes nothing", failures)
    row("telemetry").get_by_test_id("service-toggle").click()
    page.get_by_test_id("confirm-yes").click()
    page.wait_for_selector("[data-testid=command-bar]")
    bar = page.get_by_test_id("command-bar")
    check(page, "Stop Telemetry collector" in bar.inner_text() and bar.get_by_role("link", name="Activity").count() == 1
          and " s" in bar.inner_text(), "a running command shows title, elapsed time and a link to Activity", failures)
    page.screenshot(path=str(out / f"{theme}-command-bar.png"))
    page.goto(url + "#/jobs")
    page.wait_for_selector("[data-testid=command-bar]", timeout=3000)
    check(page, page.get_by_test_id("command-bar").count() == 1, "the running command shows on every page", failures)
    page.wait_for_selector("[data-testid=command-bar]", state="detached", timeout=15000)
    page.goto(url + "#/system/overview")
    page.wait_for_selector("[data-service=telemetry]")
    check(page, "Stopped" in row("telemetry").inner_text() and row("telemetry").get_by_test_id("service-toggle").inner_text() == "Start",
          "the page shows the new state when the command has ended", failures)
    row("telemetry").get_by_test_id("service-toggle").click()
    confirm(page)
    check(page, "Running" in row("telemetry").inner_text(), "Start brings the service back", failures)
    open_page(page, url, "activity")
    rows = names(page, "[data-testid=activity-row]")
    check(page, any("service.stop telemetry" in r and "docker compose rm --stop --force insight-telemetry" in r for r in rows)
          and any("refused" in r for r in rows), "Activity lists commands with their Docker command, refused ones included", failures)
    long_row = page.locator("[data-testid=activity-row]", has_text="backup.create")
    check(page, long_row.get_by_test_id("activity-result-more").is_visible()
          and long_row.get_by_test_id("activity-result-more").inner_text() == "[...]",
          "a long Activity result shows [...] under its first two lines", failures)
    long_row.get_by_test_id("activity-result-more").click()
    page.wait_for_selector("dialog[open] [data-testid=command-detail]")
    check(page, "Fourth line of the result" in page.get_by_test_id("command-result").inner_text(),
          "[...] opens the command popup with the full result", failures)
    page.get_by_role("button", name="Close details").click()
    page.wait_for_timeout(200)
    first = page.locator("[data-testid=activity-row]", has_text="service.stop telemetry").first
    check(page, first.get_by_test_id("activity-title").inner_text().startswith("Stop"), "an Activity entry has a short description", failures)
    first.get_by_test_id("activity-open").click()
    page.wait_for_selector("dialog[open] [data-testid=command-detail]")
    check(page, "docker compose rm --stop --force insight-telemetry" in page.get_by_test_id("command-docker").inner_text()
          and "service.stop telemetry" in page.get_by_test_id("command-request").inner_text(), "the full command opens in a popup", failures)
    page.screenshot(path=str(out / f"{theme}-activity.png"))
    page.get_by_role("button", name="Close details").click()
    page.wait_for_timeout(200)
    check(page, page.locator("dialog[open]").count() == 0 and "?c=" not in page.url, "the command popup closes with its x", failures)


def sorting(page, url: str, theme: str, out: pathlib.Path, failures: list[str]) -> None:
    """Sorting by name, size and time; rows without a value stay last in both directions."""
    page.goto(url + "#/jobs")
    page.get_by_test_id("runs-sort-name").wait_for()
    page.get_by_test_id("runs-sort-status").click()
    check(page, page.locator("th[aria-sort=ascending]").inner_text().startswith("Status"), "Jobs sorts with the same marks", failures)
    open_page(page, url, "images")
    page.get_by_test_id("image-row").first.wait_for()
    page.locator("[data-image=swift]").get_by_test_id("image-delete").click()
    page.wait_for_selector("[data-testid=confirm]")
    check(page, page.get_by_test_id("confirm-yes").inner_text() == "Delete", "deleting an image asks first", failures)
    confirm(page)
    page.screenshot(path=str(out / f"{theme}-images.png"))
    heads = lambda: names(page, "[data-testid=image-row] th")
    check(page, page.locator("th[aria-sort=ascending]").inner_text().startswith("Image") and heads() == sorted(heads(), key=str.lower),
          "images start sorted by name", failures)
    page.get_by_test_id("images-sort-size").click()
    first = heads()
    check(page, page.locator("th[aria-sort=descending]").inner_text().startswith("Size") and first[0] == "Document preparation" and first[-1] == "MS-SWIFT worker",
          "size sorts largest first and an image without a size stays last", failures)
    page.get_by_test_id("images-sort-size").click()
    second = heads()
    check(page, second[0] == "Luntu" and second[-1] == "MS-SWIFT worker",
          "size sorts smallest first and an image without a size stays last", failures)
    page.get_by_test_id("images-sort-time").click()
    check(page, page.locator("th[aria-sort=descending]").inner_text().startswith("Last build") and heads()[-1] == "MS-SWIFT worker",
          "last build sorts newest first, unbuilt last", failures)
    page.get_by_test_id("images-sort-name").click()
    page.get_by_test_id("images-sort-name").click()
    check(page, heads()[0] == "Telemetry collector", "a second click on a column reverses it", failures)
    open_page(page, url, "volumes")
    page.get_by_test_id("volume-row").first.wait_for()
    page.get_by_test_id("volumes-sort-size").click()
    sizes = names(page, "[data-testid=volume-row] td:nth-child(3)")
    check(page, sizes[0] == "4.58 GB", f"volumes sort by size, largest first (got {sizes[:2]})", failures)
    page.get_by_test_id("volumes-sort-time").click()
    check(page, page.locator("th[aria-sort=descending]").inner_text().startswith("Created"), "volumes sort by creation time", failures)
    page.get_by_test_id("volumes-sort-name").click()
    check(page, names(page, "[data-testid=volume-row] th")[0] == "loaf-chats", "volumes sort by name", failures)
    open_page(page, url, "models")
    page.get_by_test_id("model-row").first.wait_for()
    page.get_by_test_id("models-chat-sort-size").click()
    check(page, names(page, "[data-testid=models-chat] [data-testid=model-row] th")[0].startswith("qwen2.5-0.5b-pcb"), "chat models sort by size", failures)
    page.get_by_test_id("models-research-sort-time").click()
    check(page, names(page, "[data-testid=models-research] [data-testid=model-row] th")[0] == "restored-checkpoint-model", "research models sort by time", failures)
    # The image comes back: the locked Research entry opens again.
    open_page(page, url, "images")
    page.locator("[data-image=swift]").get_by_test_id("image-build").click()
    confirm(page)


def locked_research(page, url: str, theme: str, out: pathlib.Path, failures: list[str]) -> None:
    """A missing worker image locks the Research entry with its reason, and Research pages link to the fix."""
    open_page(page, url, "images")
    page.locator("[data-image=swift]").get_by_test_id("image-delete").click()
    confirm(page)
    settle(page, 600)
    locked = page.get_by_test_id("side-research")
    check(page, locked.get_attribute("aria-disabled") == "true" and "worker image" in (locked.get_attribute("title") or "")
          and "Not built" in locked.inner_text() and locked.evaluate("e => e.tagName") == "DIV",
          "a missing image locks Research, with its reason as title and a short status on the row", failures)
    check(page, page.get_by_test_id("new-project").count() == 0, "the locked Research section has no training list", failures)
    page.goto(url + "#/jobs")
    page.wait_for_selector("[data-testid=research-locked]")
    check(page, "worker image" in page.get_by_test_id("research-locked").inner_text()
          and page.get_by_test_id("research-locked").get_by_role("link", name="Open Images").count() == 1,
          "a Research page names the reason and links to the System page that fixes it", failures)
    page.screenshot(path=str(out / f"{theme}-research-locked.png"))
    page.get_by_role("link", name="Open Images").click()
    page.locator("[data-image=swift]").get_by_test_id("image-build").click()
    confirm(page)
    settle(page, 600)
    check(page, page.get_by_test_id("side-research").evaluate("e => e.tagName") == "BUTTON", "Research opens again when the image is built", failures)


def configuration(page, url: str, theme: str, out: pathlib.Path, failures: list[str]) -> None:
    """Edit, discard, validate, save; greyed sections; edits survive the polling."""
    open_page(page, url, "config")
    page.get_by_test_id("settings").wait_for()
    page.get_by_test_id("section-ollama").click()
    field = page.get_by_label("Context length")
    check(page, field.input_value() == "16384" and page.get_by_test_id("edit-bar").count() == 0, "the section shows its values and no edit bar", failures)
    field.fill("8192")
    field.blur()
    page.get_by_test_id("edit-bar").wait_for()
    page.wait_for_selector("text=Applying recreates: Ollama")
    check(page, "1 change" in page.get_by_test_id("edit-bar").inner_text() and "1" in page.get_by_test_id("section-ollama").inner_text()
          and page.get_by_test_id("default-ollama.context_length").count() == 1, "an edit opens the bar, counts on its section and offers the default", failures)
    page.screenshot(path=str(out / f"{theme}-config.png"))
    page.wait_for_timeout(6000)  # a poll of the page must not undo the edit
    check(page, field.input_value() == "8192" and page.get_by_test_id("edit-bar").count() == 1, "an edit survives the polling", failures)
    page.get_by_test_id("discard").click()
    check(page, field.input_value() == "16384" and page.get_by_test_id("edit-bar").count() == 0, "Discard restores the values", failures)
    field.fill("abc")
    field.blur()
    page.wait_for_selector("[data-key='ollama.context_length'] .error")
    check(page, page.get_by_test_id("save-apply").is_disabled() and page.get_by_test_id("save-later").is_disabled(), "an invalid value blocks saving and names the problem", failures)
    field.fill("8192")
    field.blur()
    page.wait_for_selector("[data-key='ollama.context_length'] .error", state="detached")
    # Saving for later asks, then keeps the value, and the page says that it waits to be applied.
    page.get_by_test_id("save-later").click()
    page.wait_for_selector("[data-testid=confirm]")
    check(page, page.get_by_test_id("confirm-yes").inner_text() == "Save", "saving for later asks first", failures)
    confirm(page)
    page.wait_for_selector("[data-testid=pending-bar]")
    check(page, field.input_value() == "8192" and page.get_by_test_id("edit-bar").count() == 0, "a saved value stays and the edit bar closes", failures)
    page.reload()
    page.get_by_test_id("section-ollama").click()
    check(page, page.get_by_label("Context length").input_value() == "8192", "a saved value is still there after a reload", failures)
    page.get_by_test_id("apply-saved").click()
    confirm(page)
    page.wait_for_selector("[data-testid=pending-bar]", state="detached")
    # A reset to the default, then Save and apply names the services.
    page.get_by_test_id("default-ollama.context_length").click()
    check(page, page.get_by_label("Context length").input_value() == "16384", "Back to the default sets the default", failures)
    page.get_by_test_id("save-apply").click()
    page.wait_for_selector("[data-testid=confirm]")
    check(page, "Ollama" in page.locator("dialog[open]").inner_text(), "Save and apply names the services that it recreates", failures)
    confirm(page)
    # Greyed sections: a service that is switched off (also by an edit) greys its section.
    page.get_by_test_id("section-general").click()
    check(page, [t for t in names(page, "[data-testid^=config-group-]")] == ["Chats", "Research", "Insight"],
          "General groups its services as Chats, Research and Insight", failures)
    check(page, page.get_by_test_id("section-term").is_enabled(), "the section of a service that is on can be opened", failures)
    terminal = page.locator("[data-key='terminal_server.enabled']")
    terminal.get_by_role("button", name="Off", exact=True).click()
    check(page, page.get_by_test_id("section-term").is_disabled() and "Stops when you apply" in terminal.inner_text(),
          "switching a service off greys its section and says what happens", failures)
    page.screenshot(path=str(out / f"{theme}-config-general.png"))
    page.get_by_test_id("discard").click()
    check(page, page.get_by_test_id("section-term").is_enabled(), "Discard opens the section again", failures)
    check(page, page.get_by_test_id("section-mcpo").is_disabled(), "the section of a service that is off from the start is greyed", failures)
    # Luntu is recreated while an edit is open: Reconnecting shows, the edit stays.
    page.get_by_test_id("section-ollama").click()
    page.get_by_label("Startup timeout").fill("90")
    page.get_by_label("Startup timeout").blur()
    page.evaluate("fetch('api/system/commands', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({type: 'service.recreate', service: 'luntu'})})")
    page.wait_for_selector("[data-testid=reconnecting]", timeout=20000)
    page.screenshot(path=str(out / f"{theme}-reconnecting.png"))
    check(page, page.get_by_label("Startup timeout").input_value() == "90", "an edit survives while Luntu is recreated", failures)
    page.wait_for_selector("[data-testid=reconnecting]", state="detached", timeout=20000)
    check(page, page.get_by_label("Startup timeout").input_value() == "90" and page.get_by_test_id("edit-bar").count() == 1,
          "Reconnecting goes away and the edit is still there", failures)
    page.get_by_test_id("discard").click()


def secrets(page, url: str, theme: str, out: pathlib.Path, failures: list[str]) -> None:
    open_page(page, url, "secrets")
    page.get_by_test_id("secret-row").first.wait_for()
    row = page.locator("[data-secret=openlit-password]")
    check(page, "•" in row.get_by_test_id("secret-value").inner_text() and "mock" not in row.inner_text(), "a secret is listed redacted", failures)
    check(page, "Not stored" in page.locator("[data-secret=owui-admin]").inner_text() and page.locator("[data-secret=owui-admin]").get_by_test_id("secret-eye").count() == 0,
          "a secret that loaf does not store has no eye", failures)
    eye_box, copy_box = row.get_by_test_id("secret-eye").bounding_box(), row.get_by_test_id("secret-copy").bounding_box()
    check(page, eye_box["x"] < copy_box["x"] and row.get_by_test_id("secret-copy").locator("svg").count() == 1
          and row.get_by_test_id("secret-copy").inner_text().strip() == "" and row.get_by_test_id("secret-copy").is_enabled(),
          "the eye sits directly left of the icon-only copy button, which works without showing the value", failures)
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    row.get_by_test_id("secret-copy").click()
    page.wait_for_function("() => document.querySelector('[data-secret=openlit-password] [data-testid=secret-copy]')?.getAttribute('aria-label') === 'Copied OpenLIT password'")
    check(page, "mock" not in row.inner_text() and page.evaluate("navigator.clipboard.readText()") == "mock-openlit-password",
          "copy copies the hidden secret and shows a check for two seconds", failures)
    page.wait_for_timeout(2200)
    check(page, row.get_by_test_id("secret-copy").get_attribute("aria-label") == "Copy OpenLIT password",
          "the copy button returns to the copy icon after two seconds", failures)
    row.get_by_test_id("secret-eye").click()
    page.wait_for_selector("text=mock-openlit-password")
    check(page, row.get_by_test_id("secret-eye").get_attribute("aria-label") == "Hide OpenLIT password",
          "the eye shows the value and turns into Hide", failures)
    page.screenshot(path=str(out / f"{theme}-secrets.png"))
    row.get_by_test_id("secret-eye").click()
    check(page, "mock" not in row.inner_text(), "the eye hides the value again", failures)
    row.get_by_test_id("secret-eye").click()
    page.wait_for_selector("text=mock-openlit-password")
    page.goto(url + "#/jobs")
    open_page(page, url, "secrets")
    page.get_by_test_id("secret-row").first.wait_for()
    check(page, "mock" not in page.locator("main").inner_text(), "a shown value is hidden when the page is left", failures)
    row.get_by_test_id("secret-renew").click()
    page.wait_for_selector("[data-testid=confirm]")
    check(page, page.get_by_test_id("confirm-yes").inner_text() == "Renew", "renewing a secret asks first", failures)
    page.get_by_test_id("confirm-cancel").click()
    open_page(page, url, "activity")
    check(page, any("secret.show openlit-password" in r and "mock" not in r for r in names(page, "[data-testid=activity-row]")),
          "Activity notes a display without the value", failures)


def account_panel(page, url: str, theme: str, out: pathlib.Path, failures: list[str]) -> None:
    page.goto(url)
    page.get_by_test_id("account-open").click()
    panel = page.get_by_test_id("account-panel")
    panel.wait_for()
    check(page, panel.get_by_test_id("tab-mine").is_visible() and panel.get_by_test_id("tab-accounts").is_visible(), "the panel has My account and Accounts", failures)
    page.get_by_role("radio", name="Dark").click()
    check(page, page.evaluate("document.documentElement.dataset.theme") == "dark", "the theme buttons change the theme", failures)
    page.get_by_role("radio", name="System").click()
    check(page, page.evaluate("document.documentElement.dataset.theme") is None, "System follows the browser again", failures)
    page.get_by_role("radio", name=theme.capitalize()).click()
    page.get_by_label("Current password").fill("wrong")
    page.get_by_label("New password").fill("a-new-long-password")
    page.get_by_role("button", name="Change password").click()
    page.wait_for_selector("dialog[open] .error")
    check(page, "wrong" in page.locator("dialog[open] .error").inner_text(), "a wrong current password is reported", failures)
    page.get_by_label("Current password").fill("right-one")
    page.get_by_role("button", name="Change password").click()
    page.wait_for_selector("text=Your password is changed")
    page.screenshot(path=str(out / f"{theme}-account-mine.png"))
    page.keyboard.press("Escape")
    settle(page, 150)
    check(page, page.locator("dialog[open]").count() == 0, "Escape closes the panel", failures)
    page.get_by_test_id("account-open").click()
    page.mouse.click(5, 5)
    settle(page, 150)
    check(page, page.locator("dialog[open]").count() == 0, "a click outside closes the panel", failures)

    # Accounts: edit, role to permissions, close without saving, create, block, delete.
    page.get_by_test_id("account-open").click()
    page.get_by_test_id("tab-accounts").click()
    page.get_by_test_id("account-row").first.wait_for()
    check(page, len(page.get_by_test_id("account-row").all()) == 5 and "blocked" in page.get_by_test_id("account-row").last.inner_text(),
          "Accounts lists every account with its role and a blocked one", failures)
    page.screenshot(path=str(out / f"{theme}-accounts.png"))
    page.get_by_test_id("account-new").click()
    page.get_by_test_id("account-name").fill("bob")
    pressed = lambda: page.locator("[aria-label=Role] [aria-pressed=true]").inner_text()
    check(page, pressed() == "Researcher", "a new account starts as a Researcher", failures)
    box = lambda perm: page.get_by_test_id(f"perm-{perm}")
    check(page, box("r.run").is_checked() and not box("s.services").is_checked(), "the Researcher role selects its permissions", failures)
    page.get_by_role("button", name="Operator").click()
    check(page, box("s.services").is_checked() and not box("r.run").is_checked() and pressed() == "Operator", "the Operator role selects its permissions", failures)
    page.get_by_role("button", name="Viewer", exact=True).click()
    check(page, not box("s.services").is_checked() and box("s.view").is_checked() and box("r.all").is_checked(), "the Viewer role selects its permissions", failures)
    box("x.volumes").check()
    check(page, pressed() == "Custom" and box("s.view").is_checked(), "an own selection is Custom and a permission brings what it needs", failures)
    box("s.view").uncheck()
    check(page, not box("x.volumes").is_checked(), "taking a permission away drops what needs it", failures)
    page.get_by_role("button", name="Administrator", exact=True).click()
    check(page, pressed() == "Administrator" and all(c.is_checked() for c in page.locator("dialog[open] input[type=checkbox]").all()), "the Administrator role has every permission", failures)
    page.screenshot(path=str(out / f"{theme}-account-edit.png"))
    page.get_by_role("button", name="Close the panel").click()
    check(page, page.locator("dialog[open]").count() == 0, "Close leaves without saving", failures)
    page.get_by_test_id("account-open").click()
    page.get_by_test_id("tab-accounts").click()
    page.get_by_test_id("account-row").first.wait_for()
    check(page, len(page.get_by_test_id("account-row").all()) == 5, "nothing was created by closing", failures)
    page.get_by_test_id("account-new").click()
    page.get_by_test_id("account-name").fill("Bad Name")
    page.get_by_test_id("account-save").click()
    page.wait_for_selector("[data-testid=account-error]")
    check(page, "lower-case" in page.get_by_test_id("account-error").inner_text() and len(page.get_by_test_id("account-row").all()) == 0,
          "a bad name is refused and the form stays", failures)
    page.get_by_test_id("account-name").fill("bob")
    page.get_by_role("button", name="Operator").click()
    page.get_by_test_id("account-save").click()
    page.get_by_test_id("new-password").wait_for()
    password = page.get_by_test_id("new-password-value").inner_text()
    check(page, len(password) >= 10 and page.get_by_test_id("new-password").get_by_role("button", name="Copy").count() == 1,
          "a new account shows its generated password once, with a copy button", failures)
    page.screenshot(path=str(out / f"{theme}-account-password.png"))
    check(page, any(r.startswith("bob") and "Operator" in r for r in names(page, "[data-testid=account-row]")), "the new account is listed with its role", failures)
    page.get_by_role("button", name="Edit bob").click()
    page.get_by_role("button", name="Block sign-in").click()
    page.get_by_test_id("account-save").click()
    page.get_by_test_id("account-row").first.wait_for()
    check(page, any(r.startswith("bob") and "blocked" in r for r in names(page, "[data-testid=account-row]")), "a blocked account says so", failures)
    page.get_by_role("button", name="Edit bob").click()
    page.get_by_test_id("account-delete").click()
    page.wait_for_selector("[data-testid=confirm]")
    check(page, "trainings, datasets and checkpoints are deleted" in page.get_by_test_id("confirm").inner_text(), "deleting an account says what is lost", failures)
    page.get_by_test_id("confirm-yes").click()
    page.get_by_test_id("account-row").first.wait_for()
    check(page, not any(r.startswith("bob") for r in names(page, "[data-testid=account-row]")), "a deleted account is gone", failures)
    page.get_by_role("button", name="Edit anna").click()
    check(page, page.get_by_test_id("account-delete").is_disabled() and page.get_by_role("button", name="Block sign-in").is_disabled()
          and page.get_by_role("button", name="Viewer", exact=True).is_disabled(), "the last administrator cannot be demoted, blocked or deleted", failures)
    page.keyboard.press("Escape")


def limited(browser, url: str, out: pathlib.Path, failures: list[str]) -> None:
    """A Viewer sees everything and changes nothing; a Researcher has no System; an Operator no research."""
    def visit(account: str, size: tuple[int, int] = (1280, 860)):
        ctx = browser.new_context(viewport={"width": size[0], "height": size[1]})
        pg = ctx.new_page()
        pg.on("dialog", lambda d: d.accept())
        pg.goto(f"{url}?as={account}")
        pg.wait_for_selector("[data-testid=side-chat]")
        settle(pg)
        return ctx, pg

    ctx, page = visit("lea")
    check(page, "#/system/overview" in page.url, "a Viewer starts at the Overview", failures)
    check(page, page.get_by_test_id("new-project").count() == 0, "a Viewer has no New project entry", failures)
    for name in ("overview", "config", "models", "secrets", "images", "volumes", "backups", "activity"):
        open_page(page, url, name)
        page.wait_for_function("() => !document.querySelector('main')?.innerText.includes('Loading')")
        check(page, changing_buttons(page) == [], f"a Viewer has no changing button on {name}: {changing_buttons(page)}", failures)
    open_page(page, url, "secrets")
    check(page, page.locator("[data-testid=secret-eye]:not(:disabled)").count() == 0, "a Viewer cannot show a secret", failures)
    page.goto(url + "#/trainings/p1")
    page.get_by_test_id("training-title-input").wait_for()
    check(page, page.get_by_test_id("add-step").count() == 0 and page.get_by_role("button", name="Delete").count() == 0
          and page.get_by_test_id("training-title-input").is_disabled(), "a Viewer cannot change a training", failures)
    page.goto(url + "#/trainings/p3")
    page.wait_for_selector("text=Training of mira")
    page.goto(url + "#/jobs")
    page.get_by_test_id("run-row").first.wait_for()
    check(page, page.get_by_test_id("job-delete").count() == 0 and "mira" in page.locator("main").inner_text(),
          "a Viewer sees other accounts' jobs with the owner and cannot delete them", failures)
    page.goto(url + "#/datasets")
    page.wait_for_selector("text=mira-qa")
    check(page, page.get_by_test_id("dataset-rename").count() == 0 and page.get_by_test_id("dataset-delete").count() == 0
          and page.get_by_test_id("generate-start").count() == 0, "a Viewer cannot change datasets", failures)
    page.goto(url + "#/checkpoints")
    settle(page)
    check(page, page.get_by_test_id("evaluation-repeat").count() == 0 and page.get_by_test_id("checkpoint-delete").count() == 0,
          "a Viewer cannot repeat or delete checkpoints", failures)
    ctx.close()

    ctx, page = visit("mira")
    check(page, "#/trainings/" in page.url or page.get_by_test_id("project-link").count() >= 1, "a Researcher starts in Research", failures)
    check(page, page.get_by_test_id("side-system").count() == 0 and page.get_by_test_id("side-overview").count() == 0, "a Researcher has no System entries", failures)
    check(page, page.get_by_test_id("project-link").count() == 1 and page.get_by_test_id("new-project").count() == 1,
          "a Researcher sees only the own trainings", failures)
    page.goto(url + "#/system/config")
    page.get_by_test_id("no-access").wait_for()
    check(page, "may not open" in page.get_by_test_id("no-access").inner_text(), "a System page of a Researcher says that it may not be opened", failures)
    page.goto(url + "#/models")
    page.get_by_test_id("promote-model-form").wait_for()
    check(page, page.get_by_test_id("research-rename").count() == 0 and page.get_by_test_id("model-export-form").count() == 1
          and page.get_by_test_id("research-delete").count() == 0, "a Researcher publishes but cannot rename or delete models", failures)
    ctx.close()

    ctx, page = visit("tom")
    check(page, page.get_by_test_id("side-research").count() == 0 and page.get_by_test_id("side-system").count() == 1, "an Operator has System but no Research", failures)
    open_page(page, url, "images")
    check(page, page.locator("[data-testid=upgrade-all]").is_enabled() and page.get_by_test_id("volume-delete").count() == 0, "an Operator manages images", failures)
    open_page(page, url, "volumes")
    page.get_by_test_id("volume-row").first.wait_for()
    check(page, page.locator("[data-testid=volume-delete]:not(:disabled)").count() == 0, "an Operator cannot delete volumes", failures)
    open_page(page, url, "backups")
    page.get_by_test_id("backup-row").first.wait_for()
    check(page, page.get_by_test_id("backup-new").is_disabled() and page.locator("[data-testid=backup-delete]:not(:disabled)").count() == 0,
          "an Operator sees the backups but cannot change them", failures)
    ctx.close()


def narrow(browser, url: str, theme: str, out: pathlib.Path, failures: list[str]) -> None:
    ctx = browser.new_context(viewport={"width": 420, "height": 860}, color_scheme="light")
    ctx.add_init_script(f"localStorage.setItem('luntu-theme', '{theme}')")
    page = ctx.new_page()
    page.goto(url)
    page.wait_for_selector("[data-testid=sidebar-show]")
    for name in ("overview", "config", "models", "secrets", "images", "volumes", "backups", "activity"):
        open_page(page, url, name)
        page.wait_for_function("() => !document.querySelector('main')?.innerText.includes('Loading')")
        check(page, no_overflow(page), f"{theme}: {name} fits a narrow window", failures)
        page.screenshot(path=str(out / f"{theme}-narrow-{name}.png"))
    page.get_by_test_id("sidebar-show").click()
    settle(page)
    page.get_by_test_id("side-system").wait_for()
    check(page, page.get_by_test_id("account-open").is_visible(), "the narrow sidebar has the account button", failures)
    page.get_by_test_id("account-open").click()
    panel = page.get_by_test_id("account-panel")
    panel.wait_for()
    box = page.locator("dialog[open]").bounding_box()
    check(page, box["x"] >= 0 and box["x"] + box["width"] <= 420, "the account panel fits a narrow window", failures)
    page.screenshot(path=str(out / f"{theme}-narrow-account.png"))
    page.keyboard.press("Escape")
    open_page(page, url, "volumes")
    page.locator("[data-volume=tools]").get_by_test_id("volume-delete").click()
    page.wait_for_selector("[data-testid=confirm]")
    box = page.locator("dialog[open]").bounding_box()
    check(page, box["x"] >= 0 and box["x"] + box["width"] <= 420, "the confirmation dialog fits a narrow window", failures)
    page.screenshot(path=str(out / f"{theme}-narrow-confirm.png"))
    page.keyboard.press("Escape")
    ctx.close()


def image_versions(page, url: str, theme: str, out: pathlib.Path, failures: list[str]) -> None:
    """Images: a base image is pinned by tag and digest, MCPO by its release, which loaf locks online."""
    open_page(page, url, "images")
    page.locator("[data-image=mcpo]").get_by_test_id("image-pin").click()
    box = page.get_by_test_id("pin-box")
    box.wait_for()
    check(page, box.get_by_test_id("pin-version").input_value() == "0.0.21" and box.get_by_test_id("pin-lookup").count() == 0
          and box.get_by_test_id("pin-save").is_disabled(), "MCPO is pinned by its release, not by a digest", failures)
    box.get_by_test_id("pin-version").fill("0.0.20")
    check(page, box.get_by_test_id("pin-save").is_enabled() and "Lock" in box.get_by_test_id("pin-save").inner_text(),
          "another MCPO release can be locked and built", failures)
    page.screenshot(path=str(out / f"{theme}-image-mcpo.png"))
    box.get_by_test_id("pin-close").click()
    check(page, page.get_by_test_id("pin-box").count() == 0, "the version box closes with its x", failures)
    page.locator("[data-image=prep]").get_by_test_id("image-pin").click()
    box.wait_for()
    check(page, box.get_by_test_id("pin-releases").locator("[data-testid^=release-]").filter(has=page.locator("input")).count() == 3
          and box.get_by_test_id("pin-lookup").count() == 1, "dataprep pins its base and lists the releases it builds from", failures)
    box.get_by_test_id("release-docling").locator("input").fill("2.160.0")
    box.get_by_test_id("release-docling").get_by_test_id("release-lock").click()
    confirm(page)
    page.locator("[data-image=prep]").get_by_test_id("image-pin").click()
    box.wait_for()
    check(page, box.get_by_test_id("release-docling").locator("input").input_value() == "2.160.0"
          and box.get_by_test_id("release-docling").get_by_test_id("release-reset").is_enabled()
          and box.get_by_test_id("release-gitleaks").get_by_test_id("release-reset").is_disabled(),
          "a locked Docling release is kept and can go back to the shipped one", failures)
    page.screenshot(path=str(out / f"{theme}-image-dataprep.png"))
    box.get_by_test_id("pin-close").click()
    page.get_by_test_id("leftovers-info").click()
    info = page.get_by_test_id("leftovers")
    info.wait_for()
    check(page, info.get_by_test_id("leftover-image").count() == 3 and info.get_by_test_id("leftover-cache").count() == 3
          and "4.28 GB" in info.get_by_test_id("leftovers-images-freed").inner_text(),
          "More info lists the leftovers with the disk space that cleaning frees", failures)
    page.screenshot(path=str(out / f"{theme}-leftovers.png"))
    info.get_by_test_id("leftovers-close").click()
    page.wait_for_timeout(200)
    check(page, page.locator("dialog[open]").count() == 0, "the leftovers popup closes with its x", failures)


def stop_luntu(page, url: str, theme: str, out: pathlib.Path, failures: list[str]) -> None:
    """Overview: Luntu can be stopped after a warning that names the command that starts it again."""
    open_page(page, url, "overview")
    luntu = page.locator("[data-service=luntu]")
    luntu.get_by_test_id("service-toggle").click()
    page.wait_for_selector("[data-testid=confirm]")
    check(page, "unavailable" in page.get_by_test_id("confirm").inner_text() and "run" in page.get_by_test_id("confirm-restart").inner_text(),
          "stopping Luntu warns that the page goes away and names the command that brings it back", failures)
    page.get_by_test_id("confirm-yes").click()
    page.get_by_test_id("luntu-stopped").wait_for()
    check(page, "loaf --project-dir /srv/ferry run" in page.get_by_test_id("luntu-restart").inner_text(),
          "a stopped Luntu shows the command that starts it again", failures)
    page.screenshot(path=str(out / f"{theme}-luntu-stopped.png"))
    page.goto(url + "?as=anna&again=1#/system/overview")
    page.wait_for_selector("main h1")


def backups(page, url: str, theme: str, out: pathlib.Path, failures: list[str]) -> None:
    """System → Backups: create with a part tree, restore with a pause of Luntu, delete with the trash can (CTL-14)."""
    open_page(page, url, "backups")
    page.get_by_test_id("backups-table").wait_for()
    rows = page.get_by_test_id("backup-row")
    check(page, rows.count() == 3 and "Unreadable" in rows.nth(2).inner_text() and rows.nth(2).get_by_test_id("backup-restore-open").is_disabled()
          and "no launcher" in rows.nth(1).inner_text() and "files" in rows.nth(0).inner_text()
          and "data" in rows.nth(0).inner_text() and "Luntu · loaf 0.10.0 · format 3" in rows.nth(0).inner_text(),
          "Backups lists the export folders, an unreadable one and one without launcher", failures)
    rows.nth(0).get_by_test_id("backup-info-open").click()
    info = page.get_by_test_id("backup-info")
    info.wait_for()
    check(page, "Data size" in info.inner_text() and "Launcher" in info.inner_text()
          and info.get_by_test_id("backup-info-item-images").count() == 1
          and "loaf/ollama-offline:latest" in info.inner_text(),
          "backup info popup shows the manifest summary and item contents", failures)
    page.screenshot(path=str(out / f"{theme}-backup-info.png"))
    info.get_by_test_id("backup-info-restore").click()
    restore = page.get_by_test_id("backup-restore")
    restore.wait_for()
    check(page, "Created by" in restore.inner_text() and restore.get_by_test_id("restore-part-luntu").is_checked()
          and "Projects, runs and account names" in restore.inner_text() and "Selected" in restore.inner_text(),
          "the info popup's restore button opens the restore parts selector with the backup details", failures)
    page.screenshot(path=str(out / f"{theme}-backup-restore-select.png"))
    restore.get_by_test_id("backup-restore-cancel").click()
    page.wait_for_timeout(200)
    check(page, page.locator("dialog[open]").count() == 0, "the restore parts selector closes with Cancel", failures)
    page.get_by_test_id("backup-new").click()
    form = page.get_by_test_id("backup-create")
    form.wait_for()
    page.wait_for_function("() => /[0-9] (B|KB|MB|GB|TB)/.test(document.querySelector('[data-testid=backup-create]')?.innerText ?? '')")
    check(page, "Folder" in form.inner_text() and "Launcher" in form.inner_text() and "Selected" in form.inner_text()
          and "GB" in form.inner_text() and "MB" in form.inner_text(),
          "the new backup popup shows the destination, launcher, selected summary and part sizes", failures)
    part = lambda key: form.get_by_test_id(f"create-part-{key}")
    fold = lambda key: form.get_by_test_id(f"create-part-fold-{key}")
    check(page, part("config").count() == 0 and fold("project").get_attribute("aria-expanded") == "false"
          and "Selected 0 parts" in form.inner_text() and not part("project").is_checked() and fold("images").is_visible(),
          "the new export groups start folded with nothing selected", failures)
    fold("project").click()
    fold("volumes").click()
    check(page, not part("config").is_checked() and not part("installers").is_checked() and part("telemetry").is_disabled(),
          "the new export starts with the parts unselected and an unavailable part is off", failures)
    form.get_by_test_id("create-part-project-all").click()
    check(page, part("config").is_checked() and part("installers").is_checked() and part("source").is_checked(),
          "a meta section's all selects every part in it", failures)
    form.get_by_test_id("create-part-project-none").click()
    check(page, not part("config").is_checked() and not part("source").is_checked(), "a meta section's none clears its parts", failures)
    part("config").check()
    form.get_by_test_id("create-part-volumes-all").click()
    part("terminals").check()
    part("chats").uncheck()
    check(page, not part("terminals").is_checked(), "clearing a part clears the parts that need it", failures)
    part("terminals").check()
    check(page, part("chats").is_checked(), "a part checks the part that it needs", failures)
    fold("images").click()
    part("images").click()
    check(page, part("image:research").is_checked() and part("images").is_checked(), "a partly chosen group checks all its parts", failures)
    part("images").click()
    check(page, not part("image:ollama").is_checked() and not part("image:luntu").is_checked(), "a group clears all its parts", failures)
    page.screenshot(path=str(out / f"{theme}-backup-create.png"))
    page.get_by_test_id("backup-create-go").click()
    page.get_by_test_id("confirm-yes").click()
    page.wait_for_function("() => document.querySelectorAll('[data-testid=backup-row]').length === 4", timeout=15000)
    check(page, page.get_by_test_id("backup-create").count() == 0, "a created backup appears first and the form closes", failures)
    page.locator("[data-backup='20261212-0915_local-ai-ferry']").get_by_test_id("backup-delete").click()
    page.get_by_test_id("confirm-yes").click()
    page.wait_for_function("() => document.querySelectorAll('[data-testid=backup-row]').length === 3", timeout=15000)
    check(page, page.locator("[data-backup='20261212-0915_local-ai-ferry']").count() == 0 and is_red_trash(page, "backup-delete"),
          "a backup is deleted with its red trash can", failures)
    page.locator("[data-backup='20261220-1830_local-ai-ferry']").get_by_test_id("backup-restore-open").click()
    restore = page.get_by_test_id("backup-restore")
    restore.wait_for()
    check(page, restore.get_by_test_id("restore-part-luntu").is_checked() and restore.get_by_test_id("restore-part-installers").count() == 0,
          "restoring offers every part that the backup holds, checked", failures)
    page.get_by_test_id("backup-restore-go").click()
    page.get_by_test_id("confirm").wait_for()
    reminder = page.get_by_test_id("confirm-reminder").inner_text()
    replaces = page.get_by_test_id("confirm-replaces").inner_text()
    warning = page.get_by_test_id("confirm-warning").inner_text()
    check(page, "Final reminder" in reminder and "Luntu's settings, accounts and ledger" in replaces
          and "Luntu's settings, accounts and ledger" not in warning and "moved aside" in warning
          and not page.get_by_test_id("confirm-yes").evaluate("b => b.classList.contains('danger')"),
          "the final restore reminder separates the parts to restore from the warning and uses the normal blue button", failures)
    page.get_by_test_id("confirm-yes").click()
    page.get_by_test_id("restoring").wait_for(timeout=15000)
    check(page, page.locator("main [data-testid=backups-table]").count() == 0
          and "Restoring" in page.get_by_test_id("restoring").inner_text(), "a restore of Luntu's volume shows only its progress", failures)
    page.screenshot(path=str(out / f"{theme}-backup-restoring.png"))
    page.get_by_test_id("restoring").wait_for(state="detached", timeout=20000)
    page.get_by_test_id("backups-table").wait_for(timeout=20000)
    check(page, page.get_by_test_id("restoring").count() == 0, "Luntu loads again after the restore", failures)


def parity_controls(page, url: str, theme: str, out: pathlib.Path, failures: list[str]) -> None:
    """The parity controls: serving device, image flags, local models, backup inspect, publish tools."""
    open_page(page, url, "overview")
    serving = page.get_by_test_id("serving-device")
    serving.wait_for()
    gpu = serving.get_by_role("button", name="GPU", exact=True)
    cpu = serving.get_by_role("button", name="CPU", exact=True)
    check(page, gpu.is_visible() and cpu.is_visible(), "Overview has the Serving device GPU/CPU control", failures)
    cpu.click()
    page.wait_for_selector("[data-testid=confirm]")
    check(page, "Serve chat on the CPU?" in page.get_by_test_id("confirm").inner_text(),
          "switching the serving device to CPU opens its preview", failures)
    page.get_by_test_id("confirm-cancel").click()
    page.wait_for_selector("[data-testid=confirm]", state="detached")
    page.get_by_test_id("resources-clean").click()
    page.wait_for_selector("[data-testid=confirm]")
    check(page, "Clean up" in page.get_by_test_id("confirm").inner_text(), "Clean up opens its preview", failures)
    page.get_by_test_id("confirm-cancel").click()
    page.wait_for_selector("[data-testid=confirm]", state="detached")

    open_page(page, url, "images")
    page.get_by_test_id("images-table").wait_for()
    apt_label = page.locator("label", has=page.get_by_test_id("image-apt-repos"))
    check(page, page.get_by_test_id("image-no-cache").count() == 1
          and page.get_by_test_id("image-apt-repos").count() == 1
          and page.get_by_test_id("image-upgrade").count() == page.get_by_test_id("image-row").count()
          and "Open Terminal" in apt_label.inner_text(),
          "Images shows the build flags and an Upgrade button for every image", failures)

    open_page(page, url, "models")
    page.get_by_test_id("local-model-card").wait_for()
    import_button = page.get_by_test_id("local-import-start")
    check(page, import_button.is_disabled()
          and "/srv/ferry/project" in page.get_by_test_id("local-model-note").inner_text(),
          "System Models shows the local model card and its local_root", failures)
    page.get_by_test_id("local-import-path").fill("models/local-model")
    check(page, import_button.is_disabled(), "local Import stays disabled without a name", failures)
    page.get_by_test_id("local-import-name").fill("local-model")
    check(page, import_button.is_enabled(), "local Import enables when path and name are filled", failures)
    check(page, "new or empty folder" in page.get_by_test_id("local-export-form").inner_text().lower(),
          "the local export destination asks for a new or empty folder", failures)

    open_page(page, url, "backups")
    rows = page.get_by_test_id("backup-row")
    rows.first.wait_for()
    rows.nth(0).get_by_test_id("backup-info-open").click()
    info = page.get_by_test_id("backup-info")
    info.wait_for()
    page.wait_for_function("() => !document.querySelector('[data-testid=backup-info-loading]')")
    order = info.evaluate("""(el) => [...el.querySelectorAll('button[data-testid^="backup-info-"]')]
        .map((b) => b.dataset.testid)
        .filter((id) => ['backup-info-done', 'backup-info-verify', 'backup-info-restore'].includes(id))""")
    check(page, info.get_by_test_id("backup-info-verify").is_visible()
          and info.get_by_test_id("backup-info-error").count() == 0
          and order == ["backup-info-done", "backup-info-verify", "backup-info-restore"],
          "backup info inspects cleanly and keeps Close, Verify and Restore in order", failures)
    info.get_by_test_id("backup-info-done").click()
    page.wait_for_selector("[data-testid=backup-info]", state="detached")

    page.goto(url + "#/models")
    page.wait_for_selector("[data-testid=ollama-models]")
    table = page.get_by_test_id("ollama-models")
    page.wait_for_selector("[data-testid=ollama-measurement]")
    page.get_by_test_id("unserved-exports").wait_for()
    measurement = " ".join(table.get_by_test_id("ollama-measurement").first.inner_text().split())
    unserved = page.get_by_test_id("unserved-exports").inner_text()
    check(page, "measured 0.7500 on eval.jsonl (10 samples)" in measurement
          and "old-export" in unserved and "not imported" in unserved,
          "Publish shows measurements and exports not served", failures)
    replace_row = table.locator("tr").filter(has_text="replace-model:latest")
    replace_row.get_by_test_id("ollama-keep").click()
    keep_input = page.get_by_test_id("ollama-keep-input")
    keep_input.wait_for()
    save = page.get_by_test_id("ollama-keep-save")
    check(page, save.is_disabled(), "Keep version disables an empty version", failures)
    keep_input.fill("latest")
    check(page, save.is_disabled(), "Keep version disables latest", failures)
    keep_input.fill("v1")
    check(page, save.is_enabled(), "Keep version enables v1", failures)
    page.get_by_test_id("ollama-keep-cancel").click()
    fixed_row = table.locator("tr").filter(has_text="kept-model:v1")
    fixed_row.get_by_test_id("ollama-keep").click()
    keep_input.wait_for()
    keep_input.fill("v1")
    check(page, save.is_disabled(), "Keep version disables the current tag", failures)
    page.get_by_test_id("ollama-keep-cancel").click()

    replace_row.get_by_test_id("ollama-measure").click()
    page.get_by_test_id("measure-dialog").wait_for()
    submit = page.get_by_test_id("measure-submit")
    check(page, submit.is_disabled(), "Measure stays disabled until a dataset is chosen", failures)
    page.get_by_test_id("measure-dataset").select_option("eval.jsonl")
    limit = page.get_by_test_id("measure-limit")
    limit.fill("0")
    check(page, page.get_by_test_id("measure-limit-error").is_visible() and submit.is_disabled(),
          "Measure rejects a non-positive limit", failures)
    limit.fill("5")
    check(page, submit.is_enabled(), "Measure enables with a dataset and a valid limit", failures)
    page.get_by_test_id("measure-cancel").click()
    page.wait_for_selector("[data-testid=measure-dialog]", state="detached")


def control_center(browser, url: str, theme: str, out: pathlib.Path, failures: list[str]) -> None:
    context = browser.new_context(viewport={"width": 1280, "height": 860}, color_scheme="light")
    context.add_init_script(f"localStorage.setItem('luntu-theme', '{theme}')")
    page = context.new_page()
    problems: list[str] = []
    origin = url.split("/", 3)[0] + "//" + url.split("/", 3)[2]
    page.on("console", lambda m: m.type == "error" and problems.append(f"console: {m.text} {(m.location or {}).get('url', '')}"))
    page.on("pageerror", lambda e: problems.append("pageerror: " + str(e)))
    page.on("request", lambda r: not r.url.startswith((origin, "data:")) and problems.append("external: " + r.url))
    page.request.post(url + "api/mock/reset")
    page.goto(url + "?as=anna")
    steps = (sidebar_and_dialogs, sorting, locked_research, configuration, secrets, account_panel, image_versions, backups, stop_luntu)
    if theme == "light":
        steps = (parity_controls,) + steps
    for step in steps:
        try:
            step(page, url, theme, out, failures)
        except Exception as error:  # a step that cannot go on: report it, keep a screenshot, run the next step
            check(page, False, f"{theme}: {step.__name__} stopped: {str(error).splitlines()[0]}", failures)
            page.screenshot(path=str(out / f"{theme}-failed-{step.__name__}.png"))
            page.keyboard.press("Escape")
            page.goto(url + "#/system/overview")
    for name in ("overview", "config", "models", "volumes", "backups"):
        open_page(page, url, name)
        page.wait_for_function("() => !document.querySelector('main')?.innerText.includes('Loading')")
        page.screenshot(path=str(out / f"{theme}-{name}.png"))
    # Luntu is recreated during the walk (502), and a wrong password and an invalid account name are refused on purpose.
    # A restore pauses Luntu, which then answers 503.
    problems = [p for p in problems if "502" not in p and "503" not in p and not ("400" in p and p.endswith(("/api/me/password", "/api/accounts")))]
    check(page, not problems, f"{theme}: control center without console errors or external requests {problems[:3]}", failures)
    context.close()
    page = None
    if theme == "light":
        limited(browser, url, out, failures)
    narrow(browser, url, theme, out, failures)
    browser.new_context().new_page().request.post(url + "api/mock/reset")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("url")
    parser.add_argument("--out", default=".")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--control-only", action="store_true", help="walk only the control center (faster while working on it)")
    args = parser.parse_args()
    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    failures: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        base = args.url.rstrip("/") + "/"
        colors = {} if args.control_only else {t: walk(browser, base, t, out, args.offline, failures) for t in ("light", "dark")}
        for theme in () if args.offline else ("light", "dark"):
            control_center(browser, base, theme, out, failures)
        browser.new_context().new_page().request.post(base + "api/mock/reset")
        if not args.control_only:
            # System theme (the default) follows the browser's color scheme; the account menu switches it.
            context = browser.new_context(color_scheme="dark")
            page = context.new_page()
            page.goto(args.url)
            page.wait_for_selector("text=Training")
            system = page.evaluate("getComputedStyle(document.body).backgroundColor")
            check(page, system == colors["dark"], "system theme follows prefers-color-scheme: dark", failures)
            page.get_by_role("button", name="anna").click()
            page.get_by_role("radio", name="Light").click()
            check(page, page.evaluate("getComputedStyle(document.body).backgroundColor") == colors["light"], "the account panel switches to light", failures)
            check(page, page.evaluate("localStorage.getItem('luntu-theme')") == "light", "the choice is stored", failures)
            check(page, page.get_by_role("link", name="Sign out").get_attribute("href") == "/luntu/logout", "sign out links to the gate", failures)
            page.keyboard.press("Escape")
            page.wait_for_timeout(100)
            check(page, page.locator("dialog[open]").count() == 0, "Escape closes the account panel", failures)
            context.close()
        side = browser.new_page()
        side.goto(base)
        side.wait_for_selector("nav.side")
        before = side.locator("nav.side").bounding_box()
        resizer = side.locator(".resizer")
        rb = resizer.bounding_box()
        side.mouse.move(rb["x"] + 3, rb["y"] + 80)
        side.mouse.down()
        side.mouse.move(rb["x"] + 63, rb["y"] + 80)
        side.mouse.up()
        after = side.locator("nav.side").bounding_box()
        check(side, before and after and after["width"] >= before["width"] + 50,
              "the left sidebar can be resized with the mouse", failures)
        side.close()
        browser.close()
    if colors:
        check(None, colors["light"] != colors["dark"], f"themes differ: {colors}", failures)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
