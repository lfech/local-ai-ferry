"""Browser check of the Luntu frontend (not a unittest; run it by hand against a served build).

    python3 luntu_browser.py URL [--out DIR] [--offline]

URL is Luntu or the fixture server of `npm run mock` in docker/luntu/web (with MOCK_ONLINE=0 for --offline).
It walks the project page, the Release export form, the advanced drawer, the run view and the export job list in light
and dark theme, saves screenshots, and fails on console errors, requests that leave the origin, more than five settings
on a step card, a missing autobatch chip, a host-folder file that cannot be imported, a validation dataset that does not
reach the plan, a wrong export check or chart line, steps that do not move while one is dragged, a sidebar that
does not hide and return, or a theme that does not change the page.
The control center is walked too, as several accounts (?as=NAME on the fixture server): the sidebar and its folding, locked
entries, the confirmation dialog, sorting, configuration edits, secrets, the account panel, a Viewer without changing buttons,
a Researcher without System, a missing worker image and a narrow window. Further steps cover the encrypted secrets, the new image pins of a release, a chain of
training steps with resume, notes and the comparison, the audit events, load errors, row errors and notes, the Presets
page with its preset file, the training backend of a step (Lotse panel), and the Hugging Face fields (links, suggestions with sizes, deleting a download). --only NAME runs one.
A deployment as after a year of work (POST api/mock/scale) checks that every page stays short, with its lists below its work,
searched and in pages. The Help tool is checked with disabled buttons, selections, dialogs and the keyboard, and the guide with it.
"""

import argparse
import json
import pathlib
import re
import sys
import time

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
    page.wait_for_function("[...document.querySelectorAll('.step')].slice(0, 2).every((s) => s.textContent.includes('auto:'))")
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
    # Hold the slide in the middle: a busy host would measure it only after its 280 ms are over.
    hide = page.get_by_test_id("sidebar-hide")
    hide.click(trial=True)
    held = hide.evaluate("""async (button) => {
        button.click();
        await new Promise((done) => setTimeout(done));
        const slides = document.getAnimations().filter((a) => a instanceof CSSTransition);
        for (const slide of slides) { slide.pause(); slide.currentTime = 110; }
        window.heldSlides = slides;
        return slides.map((slide) => slide.transitionProperty);
    }""")
    brand = page.get_by_test_id("luntu-brand")
    check(page, "margin-left" in held and -wide < left() < 0 and 0 < main()["x"] < wide and brand.is_visible() and "Luntu" in brand.inner_text()
          and brand.locator("svg").count() >= 1 and brand.evaluate("e => getComputedStyle(e).zIndex") == "40",
          "the sidebar slides out while the page widens and the Luntu brand stays in front", failures)
    page.evaluate("() => { for (const slide of window.heldSlides) slide.play(); }")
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
    # Hold the slide at 110 ms as soon as it starts, whatever the speed of the computer.
    page.evaluate("""() => {
        window.heldSlides = [];
        document.addEventListener('transitionrun', () => {
            for (const slide of document.getAnimations().filter((a) => a instanceof CSSTransition && !window.heldSlides.includes(a))) {
                slide.pause();
                slide.currentTime = 110;
                window.heldSlides.push(slide);
            }
        }, { signal: (window.stopHolding = new AbortController()).signal });
    }""")
    page.set_viewport_size({"width": 780, "height": 860})
    page.wait_for_function("() => window.heldSlides.length > 0")
    check(page, -wide < left() < 0, "a narrow window slides the sidebar out", failures)
    page.evaluate("() => { window.stopHolding.abort(); for (const slide of window.heldSlides) slide.play(); }")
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
    pause = popup.get_by_test_id("resource-pause")
    check(page, pause.input_value() == "5" and [o.strip() for o in pause.locator("option").all_inner_texts()] == [f"{n} seconds" for n in (2, 5, 10, 30, 60)],
          "the resources are updated every 5 seconds, and 2 to 60 can be chosen", failures)
    asked: list[float] = []
    count = lambda r: r.url.endswith("/api/gpus") and asked.append(time.monotonic())
    page.on("request", count)
    pause.select_option("2")
    page.wait_for_timeout(4600)
    fast = len(asked)
    pause.select_option("60")
    page.wait_for_timeout(300)
    asked.clear()
    page.wait_for_timeout(5500)
    page.remove_listener("request", count)
    check(page, fast == 3 and not asked, f"the choice sets the pace: at once and then every 2 seconds, or rarely (got {fast} and {len(asked)})", failures)
    check(page, page.evaluate("localStorage.getItem('luntu-resource-pause')") == "60", "this browser keeps the choice", failures)
    pause.select_option("5")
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
    page.get_by_test_id("stage-train").wait_for()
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
    check(page, "Learning rate" not in page.get_by_test_id("checkpoint-table").inner_text(), "the checkpoint table starts with the values that decide", failures)
    page.get_by_test_id("checkpoint-all-values").check()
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
    page.wait_for_selector("text=Preparing. Follow it in")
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
          and picker.locator(".opt").first.get_attribute("data-testid") == "recipe-pt-qlora"
          and picker.locator(".opt").count() == 13
          and picker.get_by_test_id("recipe-phase").evaluate_all("(all) => all.map((p) => p.dataset.command)") == ["pt", "sft", "rlhf"]
          and all(picker.get_by_test_id(f"recipe-{rid}").count() == 1 for rid in ("kto-lora", "orpo-lora", "simpo-lora")),
          "the step type name reopens the picker with three phases in cycle order and thirteen recipes", failures)
    size = picker.get_by_test_id("picker-size")
    need = lambda recipe="sft-full": picker.get_by_test_id(f"recipe-{recipe}").inner_text()
    amount = lambda: float(need("sft-lora").split()[1])
    check(page, size.input_value() == "1.7", "the picker starts with a model of 1.7 billion parameters", failures)
    check(page, {"0.6", "1.7", "8", "70"} <= set(picker.get_by_test_id("picker-sizes").locator("option").evaluate_all("(all) => all.map((o) => o.value)")),
          "the list offers the usual model sizes", failures)
    picker.get_by_test_id("picker-sizes").select_option("0.6")
    small, low = need(), amount()
    picker.get_by_test_id("picker-sizes").select_option("8")
    large, high = need(), amount()
    check(page, size.input_value() == "8" and "over" not in small and "over" in large,
          f"the memory follows the model size and marks what exceeds the GPU (got {small!r}, {large!r})", failures)
    size.fill("3,35")
    check(page, low < amount() < high, f"any size can be typed (got {low}, {amount()}, {high})", failures)
    size.fill("abc")
    check(page, picker.get_by_test_id("picker-size-error").count() == 1 and "GiB" not in need(), "a size that is no number is refused with a hint", failures)
    size.fill("1.7")
    digits = picker.locator(".opt").evaluate_all("(all) => all.flatMap((o) => o.innerText.match(/[0-9.]+(?= GiB)/g) ?? [])")
    check(page, len(digits) == 13 - picker.locator(".opt:disabled").count() and all(len(d.replace(".", "").strip("0")) <= 3 for d in digits),
          f"the memory has at most three significant digits (got {digits})", failures)
    page.get_by_test_id("picker-close").click()
    card.locator("select").nth(0).select_option(index=1)
    # Several datasets: the project's own seeds the step, a second one is added as a chip, the validation choice excludes both
    chips = card.get_by_test_id("dataset-chip")
    if chips.count() == 0:
        pick(page, card.get_by_test_id("step-dataset"), "pcb-qa v2")
    check(page, chips.count() == 1, "the step starts with one dataset chip", failures)
    plans: list[str] = []
    page.on("request", lambda r: r.url.endswith("api/runs/plan") and plans.append(r.post_data or ""))
    pick(page, card.get_by_test_id("step-dataset"), "pcb-val.jsonl")
    check(page, chips.count() == 2, "a second dataset is added as a chip", failures)
    check(page, card.get_by_test_id("step-eval").locator("option").filter(has_text="pcb-val.jsonl").count() == 0,
          "the validation choice excludes the chosen datasets", failures)
    card.get_by_test_id("step-dataset").click()
    picker_box = page.get_by_test_id("dataset-picker")
    check(page, picker_box.get_by_role("checkbox", name="pcb-qa v2").is_checked() and "2 datasets, 4420 rows" in picker_box.get_by_test_id("picker-sum").inner_text(),
          "the picker marks what is chosen and adds up its rows", failures)
    check(page, picker_box.get_by_text("pcb-corpus", exact=True).count() == 0, "a dataset of another format is not offered", failures)
    picker_box.get_by_test_id("picker-unfit").check()
    corpus = picker_box.get_by_test_id("picker-dataset").filter(has_text="pcb-corpus")
    check(page, corpus.get_by_role("checkbox").is_disabled() and "format text" in corpus.inner_text(), "on request it is shown with the reason", failures)
    page.screenshot(path=str(out / f"{theme}-dataset-picker.png"))
    page.keyboard.press("Escape")
    picker_box.wait_for(state="detached")
    page.wait_for_timeout(600)
    check(page, any('"datasets":["d2","samples:pcb-val.jsonl"]' in body for body in plans), "all chosen datasets reach the plan as datasets", failures)
    page.screenshot(path=str(out / f"{theme}-step-two-datasets.png"))
    card.get_by_role("button", name="Remove dataset pcb-val.jsonl").click()
    check(page, chips.count() == 1, "a chip is removed with its x", failures)
    chip = card.locator(".chip")
    page.wait_for_function("[...document.querySelectorAll('.step .chip')].some((c) => c.textContent.includes('auto:'))")
    check(page, "auto: " in chip.last.inner_text() and " × " in chip.last.inner_text(), "autobatch chip shows 'auto: a × b on ...'", failures)
    main = card.locator(".fields")
    check(page, main.locator("select:not(.preset-select), input").count() + main.locator(".chip").count() <= 5, "a step card shows at most five settings in its first row", failures)
    check(page, card.get_by_test_id("step-more").locator("input, select").count() <= 5, "the other essentials stand in a second row of at most five", failures)
    card.get_by_test_id("step-eval").select_option(label="Validate on pcb-val.jsonl")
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
    drawn = lambda: len((loss_line.get_attribute("points") or "").split())
    before = drawn()
    check(page, loss_line.count() == 1 and before >= 5 and loss_dots.count() == 0,
          f"a long loss curve is a line without a dot for every point ({before} points)", failures)
    page.wait_for_function("(n) => (document.querySelector('[data-testid=run-charts] svg polyline.series')?.getAttribute('points') ?? '').split(' ').length > n",
                           arg=before, timeout=8000)
    check(page, drawn() > before, "a live metric appends its line segment", failures)
    loss_svg.hover()
    check(page, loss_dots.count() == 1, "the cursor marks the value under it", failures)
    page.mouse.move(1, 1)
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
          and "LoRA" in training_row,
          "training runs name their recipe, with the model and dataset names below it", failures)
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

    # The datasets page lists the files that wait for an import above the imported datasets, each with its Source.
    page.goto(url + "#/datasets")
    page.wait_for_selector("[data-testid=datasets-table]")
    check(page, page.get_by_role("row").filter(has_text="boards-qa").get_by_role("button", name="Import").count() >= 1,
          "the datasets page can import host-folder sources", failures)
    files = page.get_by_test_id("files-table")
    check(page, files.get_by_role("row").filter(has_text="Host folder").count() >= 1
          and page.get_by_test_id("datasets-table").get_by_role("row").filter(has_text="Docker volume").count() >= 1,
          "files and datasets say where they are: in a host folder or in the Docker volume", failures)
    bar = files.get_by_role("row").filter(has_text="datasheets").get_by_test_id("prepare-progress")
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
    page.wait_for_selector("[data-testid=ollama-skeleton], [data-testid=ollama-models]")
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
    page.get_by_role("button", name="the checkpoints of pcb-assistant").click()
    page.wait_for_selector("[data-testid=checkpoint-group-table]")
    check(page, "checkpoint-300" in page.get_by_test_id("checkpoint-group-table").inner_text(),
          "expanding the training row shows its checkpoints", failures)
    check(page, page.get_by_test_id("checkpoint-group-table").get_by_test_id("checkpoint-delete").count() >= 1,
          "the Models page checkpoint list offers deletion", failures)
    page.get_by_test_id("checkpoint-group-table").get_by_test_id("checkpoint-delete").first.click()
    page.wait_for_selector("[data-testid=confirm]")
    check(page, "checkpoint-200" in page.get_by_test_id("confirm").inner_text(), "deleting a checkpoint asks first and names it", failures)
    yes(page)
    page.wait_for_function("() => !document.querySelector('[data-testid=checkpoint-group-table]')?.innerText.includes('checkpoint-200')")
    check(page, "checkpoint-200" not in page.get_by_test_id("checkpoint-group-table").inner_text()
          and "checkpoint-300" in page.get_by_test_id("checkpoint-group-table").inner_text(),
          "a checkpoint can be deleted from the Models page", failures)
    unfold(page, "publish-promote")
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
    page.get_by_role("button", name="the checkpoints of pcb-assistant").click()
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
    page.wait_for_selector("[data-testid=confirm]")
    check(page, "renamed-model" in page.get_by_test_id("confirm").inner_text(), "deleting a chat model asks first and names it", failures)
    yes(page)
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
          "checkpoints list Train again for their training step", failures)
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
    yes(page)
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


def yes(page) -> None:
    """Confirms the open question; its dialog closes when the action has run."""
    page.get_by_test_id("confirm-yes").click()
    page.wait_for_selector("[data-testid=confirm]", state="detached")


def pick(page, button, *wanted: str) -> None:
    """Chooses datasets, or whole collections, in the picker that the button opens."""
    button.click()
    box = page.get_by_test_id("dataset-picker")
    for name in wanted:
        line = box.locator("[data-testid=picker-dataset], [data-testid=picker-collection]").filter(has=page.get_by_text(name, exact=True))
        line.get_by_role("checkbox").check()
    box.get_by_test_id("picker-done").click()
    box.wait_for(state="detached")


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


def unfold(page, testid: str) -> None:
    """Opens a folded section of a page; an open one stays open."""
    button = page.get_by_test_id(f"{testid}-fold")
    button.wait_for()
    if button.get_attribute("aria-expanded") != "true":
        button.click()


def changing_buttons(page) -> list[str]:
    """Enabled buttons of the page that change something: not the help, sorting, sections, inspection and kind choices."""
    return page.evaluate("""() => [...document.querySelectorAll('main button:not(:disabled)')]
        .filter((b) => !b.dataset.info && !b.classList.contains('sort') && !b.classList.contains('link') && !/-fold$|^(config-export$|section-|view-|volume-inspect|model-kind|leftovers-info|backup-info-open)/.test(b.dataset.testid ?? ''))
        .map((b) => b.textContent.trim() || b.getAttribute('aria-label') || b.dataset.testid)""")


def sidebar_and_dialogs(page, url: str, theme: str, out: pathlib.Path, failures: list[str]) -> None:
    """Sidebar order and folding, the confirmation dialog, running command bar and the Activity list."""
    page.goto(url)
    page.wait_for_selector("[data-testid=side-overview]")
    settle(page)
    check(page, "#/system/overview" in page.url, "the start page opens the Overview for an account that sees the system", failures)
    top = [page.get_by_test_id(f"side-{n}").bounding_box()["y"] for n in ("overview", "chat", "insight", "research", "system")]
    check(page, top == sorted(top), "the sidebar lists Overview, Chat (Open WebUI), Insight (OpenLIT), Research and System in this order", failures)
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
    working = page.get_by_test_id("activity-working")
    check(page, working.count() == 1 and working.inner_text() == "1", "Activity in the sidebar counts the running command", failures)
    page.wait_for_selector("[data-testid=command-bar]", state="detached", timeout=15000)
    check(page, working.count() == 0, "the count goes when the command has ended", failures)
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
    first.get_by_test_id("activity-title").click()
    page.wait_for_selector("dialog[open] [data-testid=command-detail]")
    check(page, "docker compose rm --stop --force insight-telemetry" in page.get_by_test_id("command-docker").inner_text()
          and "service.stop telemetry" in page.get_by_test_id("command-request").inner_text(), "the full command opens in a popup", failures)
    check(page, page.get_by_test_id("command-output").inner_text() == "none", "the output does not repeat the Docker command", failures)
    page.screenshot(path=str(out / f"{theme}-activity.png"))
    page.get_by_role("button", name="Close details").click()
    page.wait_for_timeout(200)
    check(page, page.locator("dialog[open]").count() == 0 and "?c=" not in page.url, "the command popup closes with its x", failures)


def audit_events(page, url: str, theme: str, out: pathlib.Path, failures: list[str]) -> None:
    """Activity: changes of the host's command line are marked, and sign-ins and account changes have their own list."""
    open_page(page, url, "activity")
    host = page.locator("[data-testid=activity-row]", has_text="loaf build open-webui")
    check(page, host.count() == 1 and host.get_by_test_id("activity-host").inner_text() == "command line" and "op (host)" in host.inner_text()
          and "failed" in host.inner_text() and page.get_by_test_id("activity-host").count() == 1,
          "a change made on the host is marked as one of the command line", failures)
    host.get_by_test_id("activity-title").click()
    page.get_by_test_id("command-detail").wait_for()
    check(page, "Command line on the host" in page.get_by_test_id("command-detail").inner_text()
          and page.get_by_test_id("command-request").inner_text() == "loaf build open-webui"
          and page.get_by_test_id("command-output").count() == 0, "its popup shows the command line once and no output", failures)
    page.get_by_role("button", name="Close details").click()
    page.get_by_test_id("activity-view").get_by_role("button", name="Accounts and sign-ins").click()
    page.get_by_test_id("audit-row").first.wait_for()
    settle(page)
    row = lambda kind: page.locator(f"[data-testid=audit-row][data-kind='{kind}']")
    check(page, page.get_by_test_id("activity-table").count() == 0 and "Sign-in failed" in row("sign-in").last.inner_text()
          and "unknown name (hidden)" in row("sign-in").last.inner_text() and "guest" not in page.locator("main").inner_text() and "Signed in" in row("sign-in").first.inner_text(),
          "sign-ins are listed, and a failed name that is no account is hidden", failures)
    check(page, "An import merged accounts" in row("accounts.merged").inner_text() and "added: eve" in row("accounts.merged").inner_text()
          and "kept: anna" in row("accounts.merged").inner_text(), "the accounts that an import merged are named", failures)
    check(page, "Created the account tom" in row("account.create").inner_text() and "anna" in row("account.create").inner_text()
          and "s.services" in row("account.create").inner_text() and "a-" not in " ".join(names(page, "[data-testid=audit-row] td:nth-child(2)")),
          "account changes name the account and who made them, not its number", failures)
    renamed = row("account.update").inner_text()
    check(page, "former" in renamed and "Changed the account oldname" in renamed and "name: newname" in renamed and "a-gone" not in renamed,
          "an event keeps the names of accounts that are gone, and shows a new name", failures)
    check(page, "Token create" in row("token.create").inner_text() and "scope: metrics" in row("token.create").inner_text(), "an unknown kind stays readable", failures)
    page.screenshot(path=str(out / f"{theme}-audit.png"))
    # Refused attempts are titled as such, and the list of commands rests while it is hidden.
    for path, password in (("seal", "wrong-one"), ("seal", "right-one"), ("openlit-password/show", "wrong-one")):
        page.request.post(f"{url}api/system/secrets/{path}", data={"password": password})
    asked: list[str] = []
    count = lambda r: asked.append(r.url) if "system/commands?" in r.url else None
    page.on("request", count)
    row("secret.show").wait_for()
    check(page, "Showing a secret failed" in row("secret.show").inner_text() and "wrong password" in row("secret.show").inner_text()
          and "Encrypting the secrets failed" in row("secrets.seal").last.inner_text() and "Encrypted the secrets" in row("secrets.seal").first.inner_text(),
          "a wrong password is listed as a failed attempt", failures)
    page.wait_for_timeout(5500)
    check(page, not asked, "the commands are not read while the sign-ins are shown", failures)
    page.get_by_test_id("view-commands").click()
    page.get_by_test_id("activity-row").first.wait_for()
    page.wait_for_timeout(300)
    check(page, len(asked) >= 1, "going back to the commands reads them at once", failures)
    page.remove_listener("request", count)
    page.request.post(url + "api/mock/reset")
    page.reload()
    page.wait_for_selector("main h1")


def keep_pins(page, url: str) -> None:
    """Keeps the new image pins of the fixtures, whose dialog would otherwise follow each sign-in (see pin_notice)."""
    page.request.post(url + "api/system/images/pins/keep", data={})


def sealing(page, url: str, theme: str, out: pathlib.Path, failures: list[str]) -> None:
    """The secrets of the deployment are encrypted with the Luntu password: asked after a sign-in and on Configuration."""
    page.goto(url + "?as=lea&signed-in")
    page.wait_for_selector("main h1")
    settle(page)
    check(page, page.get_by_test_id("seal-dialog").count() == 0, "an account that is no administrator is not asked", failures)
    page.goto(url + "?as=anna")
    page.wait_for_selector("main h1")
    keep_pins(page, url)
    settle(page)
    check(page, page.get_by_test_id("seal-dialog").count() == 0, "a visit without a sign-in does not open the dialog", failures)
    page.goto(url + "?signed-in")
    dialog = page.get_by_test_id("seal-dialog")
    dialog.wait_for()
    settle(page)
    text = dialog.inner_text()
    check(page, "signed-in" not in page.url and "Write the Luntu password of anna down" in text and "showing a secret needs this password" in text
          and "on the host only" in text and page.evaluate("document.activeElement.dataset.testid") == "seal-password",
          "a sign-in asks to keep the password, puts the cursor into the field and leaves a clean address", failures)
    check(page, page.get_by_test_id("seal-password").get_attribute("autocomplete") == "current-password" and page.get_by_test_id("seal-go").is_disabled(),
          "password managers know the field, and an empty one cannot be sent", failures)
    page.screenshot(path=str(out / f"{theme}-seal-dialog.png"))
    page.get_by_test_id("seal-password").fill("wrong-one")
    page.keyboard.press("Enter")
    dialog.get_by_test_id("seal-error").wait_for()
    check(page, "not the password of the Luntu account anna" in dialog.get_by_test_id("seal-error").inner_text()
          and page.get_by_test_id("seal-password").input_value() == "", "a wrong password is named inside the dialog and the field is emptied", failures)
    dialog.get_by_test_id("seal-later").click()
    check(page, dialog.count() == 0, "Later closes the dialog", failures)
    open_page(page, url, "config")
    banner = page.get_by_test_id("seal-banner")
    check(page, banner.count() == 1 and banner.get_by_test_id("seal-password").is_visible(), "Configuration asks at its top, with the field", failures)
    page.screenshot(path=str(out / f"{theme}-seal-banner.png"))
    page.get_by_test_id("seal-banner-close").click()
    page.reload()
    page.wait_for_selector("main h1")
    settle(page)
    check(page, banner.count() == 0, "a closed banner stays closed", failures)
    page.goto(url + "?signed-in")
    page.get_by_test_id("seal-later").click()
    open_page(page, url, "config")
    check(page, banner.count() == 1, "the next sign-in brings the banner back", failures)
    for _ in range(4):
        banner.get_by_test_id("seal-password").fill("wrong-again")
        banner.get_by_test_id("seal-go").click()
        page.wait_for_function("() => document.querySelector('[data-testid=seal-password]')?.value === '' && !document.querySelector('[data-testid=seal-password]').disabled")
    banner.get_by_test_id("seal-password").fill("right-one")
    banner.get_by_test_id("seal-go").click()
    page.wait_for_selector("text=Too many wrong passwords")
    check(page, banner.count() == 1, "too many wrong passwords are refused for a minute, in the banner", failures)
    page.request.post(url + "api/mock/reset")
    banner.get_by_test_id("seal-password").fill("right-one")
    banner.get_by_test_id("seal-go").click()
    page.get_by_test_id("seal-banner-done").wait_for()
    check(page, banner.count() == 0 and "anna" in page.get_by_test_id("seal-banner-done").inner_text(), "the banner encrypts too and confirms it", failures)
    page.get_by_test_id("seal-done-close").click()
    check(page, page.get_by_test_id("seal-banner-done").count() == 0, "its confirmation closes", failures)
    page.request.post(url + "api/mock/reset")
    keep_pins(page, url)
    open_page(page, url, "secrets")
    page.reload()
    page.get_by_test_id("secret-row").first.wait_for()
    check(page, "Not encrypted" in page.get_by_test_id("secrets-state").inner_text(), "Secrets says that the values are not encrypted", failures)
    page.get_by_test_id("seal-open").click()
    page.get_by_test_id("seal-password").fill("right-one")
    page.get_by_test_id("seal-go").click()
    page.get_by_test_id("seal-done").wait_for()
    page.screenshot(path=str(out / f"{theme}-seal-done.png"))
    page.get_by_test_id("seal-done").click()
    check(page, "anna" in page.get_by_test_id("secrets-state").inner_text() and page.get_by_test_id("seal-open").count() == 0,
          "Secrets names the account whose password encrypts them", failures)
    page.screenshot(path=str(out / f"{theme}-secrets-sealed.png"))
    row = page.locator("[data-secret=openlit-password]")
    row.get_by_test_id("secret-eye").click()
    page.get_by_test_id("secret-unlock").wait_for()
    page.get_by_test_id("secret-password").fill("wrong-one")
    page.get_by_test_id("secret-unlock-go").click()
    page.get_by_test_id("secret-unlock-error").wait_for()
    check(page, "mock" not in row.inner_text() and page.get_by_test_id("secret-password").input_value() == "",
          "an encrypted secret asks for the password, and a wrong one shows nothing", failures)
    page.screenshot(path=str(out / f"{theme}-secret-unlock.png"))
    page.get_by_test_id("secret-password").fill("right-one")
    page.keyboard.press("Enter")
    page.wait_for_selector("text=mock-openlit-password")
    check(page, page.get_by_test_id("secret-unlock").count() == 0, "the right password shows the value", failures)
    row.get_by_test_id("secret-eye").click()
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    row.get_by_test_id("secret-copy").click()
    page.get_by_test_id("secret-password").fill("right-one")
    page.get_by_test_id("secret-unlock-go").click()
    page.wait_for_function("() => document.querySelector('[data-secret=openlit-password] [data-testid=secret-copy]')?.getAttribute('aria-label') === 'Copied OpenLIT password'")
    check(page, "mock" not in row.inner_text(), "copy asks for the password each time and keeps the value hidden", failures)
    # Browsers allow copying only as the direct answer to the click: the copy starts before the server has answered.
    page.evaluate("() => { const c = navigator.clipboard, write = c.write.bind(c); window.copies = 0; c.write = (x) => { window.copies++; return write(x); }; }")
    held = []
    page.route("**/openlit-password/show", lambda route: held.append(route))
    row.get_by_test_id("secret-copy").click()
    page.get_by_test_id("secret-password").fill("right-one")
    page.get_by_test_id("secret-unlock-go").click()
    page.wait_for_timeout(300)
    check(page, len(held) == 1 and page.evaluate("window.copies") == 1, "an encrypted secret is given to the clipboard while its value is on the way", failures)
    held[0].continue_()
    page.get_by_test_id("secret-unlock").wait_for(state="detached")
    check(page, page.evaluate("navigator.clipboard.readText()") == "mock-openlit-password", "the value arrives in the clipboard", failures)
    page.unroute("**/openlit-password/show")
    # A browser that refuses to copy shows the value instead.
    page.evaluate("() => { navigator.clipboard.write = navigator.clipboard.writeText = () => Promise.reject(new Error('refused')); }")
    row.get_by_test_id("secret-copy").click()
    page.get_by_test_id("secret-password").fill("wrong-one")
    page.get_by_test_id("secret-unlock-go").click()
    page.get_by_test_id("secret-unlock-error").wait_for()
    page.get_by_test_id("secret-password").fill("right-one")
    page.get_by_test_id("secret-unlock-go").click()
    row.get_by_test_id("secret-error").wait_for()
    check(page, "mock-openlit-password" in row.inner_text() and "Select the value" in row.get_by_test_id("secret-error").inner_text()
          and page.get_by_test_id("secret-unlock").count() == 0, "without a clipboard the value is shown to be selected", failures)
    row.get_by_test_id("secret-eye").click()
    check(page, "mock" not in row.inner_text() and row.get_by_test_id("secret-error").count() == 0, "hiding it removes the hint too", failures)
    row.get_by_test_id("secret-renew").click()
    page.get_by_test_id("confirm").wait_for()
    check(page, page.get_by_test_id("secret-unlock").count() == 0, "renewing needs no password", failures)
    page.get_by_test_id("confirm-cancel").click()
    # An ended session shows the signed-out page at once, also from within a dialog.
    page.route("**/openlit-password/show", lambda route: route.fulfill(status=401, content_type="application/json", body="{}"))
    row.get_by_test_id("secret-eye").click()
    page.get_by_test_id("secret-password").fill("right-one")
    page.get_by_test_id("secret-unlock-go").click()
    page.get_by_test_id("signed-out").wait_for()
    check(page, page.locator("dialog[open]").count() == 0 and "Planned training steps stay" in page.get_by_test_id("signed-out").inner_text(),
          "an ended session closes the dialog and says what stays", failures)
    page.unroute("**/openlit-password/show")
    page.goto(url + "?signed-in")
    page.wait_for_selector("main h1")
    settle(page)
    check(page, page.get_by_test_id("seal-dialog").count() == 0, "with encrypted secrets a sign-in asks no more", failures)
    # The account whose password encrypts them cannot get another password here, and stays.
    page.get_by_test_id("account-open").click()
    page.get_by_test_id("tab-accounts").click()
    page.get_by_role("button", name="Edit anna").click()
    check(page, "loaf research ui-account anna" in page.get_by_test_id("account-encrypts").inner_text() and page.get_by_test_id("account-delete").count() == 0
          and page.get_by_role("button", name="Create a new password").count() == 0,
          "the encrypting account says why its password and the account can only be changed on the host", failures)
    page.screenshot(path=str(out / f"{theme}-account-encrypts.png"))
    page.get_by_role("button", name="Back to accounts").click()
    page.get_by_role("button", name="Edit tom").click()
    check(page, page.get_by_test_id("account-encrypts").count() == 0 and page.get_by_test_id("account-delete").count() == 1, "another account keeps both controls", failures)
    # The own password ends every session, this one included.
    page.get_by_test_id("tab-mine").click()
    page.get_by_test_id("password-current").fill("right-one")
    for field in ("new", "repeat"):
        page.get_by_test_id(f"password-{field}").fill("A-new-long-password-1")
    page.get_by_test_id("password-change").click()
    page.get_by_test_id("password-changed").wait_for()
    check(page, "sign in again" in page.get_by_test_id("account-panel").inner_text().lower(), "a changed password says that every session ended", failures)
    page.reload()
    page.get_by_test_id("signed-out").wait_for()
    check(page, page.get_by_test_id("signed-out").get_by_role("link").count() == 1, "an ended session shows a page with the way back to the sign-in", failures)
    page.screenshot(path=str(out / f"{theme}-signed-out.png"))
    page.request.post(url + "api/mock/reset")
    # While the account admin can encrypt them, no other administrator is asked.
    page.goto(url + "?as=anna")
    keep_pins(page, url)
    everything = page.request.get(url + "api/me").json()["permissions"]
    page.request.post(url + "api/accounts", data={"name": "admin", "permissions": everything})
    page.goto(url + "?signed-in")
    page.wait_for_selector("main h1")
    settle(page)
    check(page, page.get_by_test_id("seal-dialog").count() == 0, "another administrator than admin is not asked", failures)
    open_page(page, url, "config")
    check(page, page.get_by_test_id("seal-banner").count() == 0, "and gets no banner", failures)
    open_page(page, url, "secrets")
    page.get_by_test_id("secret-row").first.wait_for()
    check(page, "admin is asked to encrypt them" in page.get_by_test_id("secrets-state").inner_text() and page.get_by_test_id("seal-open").count() == 0,
          "Secrets names admin as the one who is asked", failures)
    page.goto(url + "?as=admin&signed-in")
    page.get_by_test_id("seal-dialog").wait_for()
    check(page, "of admin" in page.get_by_test_id("seal-dialog").inner_text(), "admin is asked", failures)
    page.request.post(url + "api/mock/reset")
    page.goto(url + "?as=anna")
    page.wait_for_selector("main h1")


def pin_notice(page, url: str, theme: str, out: pathlib.Path, failures: list[str]) -> None:
    """New image pins of a release: asked after a sign-in like the encryption, a banner on Images and Configuration, and a
    short hint in the image rows. Keep current and Adopt and rebuild end the notice."""
    page.request.post(url + "api/mock/reset")
    page.goto(url + "?as=lea&signed-in")
    page.wait_for_selector("main h1")
    settle(page)
    check(page, page.get_by_test_id("pin-dialog").count() == 0, "an account without the images permission is not asked", failures)
    open_page(page, url, "images")
    hint = page.locator("[data-image=swift]").get_by_test_id("image-new-pin")
    check(page, page.get_by_test_id("pin-banner").count() == 0 and hint.count() == 1
          and hint.evaluate("e => e.tagName") == "SPAN", "but sees the new pin in its row as plain text", failures)
    page.goto(url + "?as=anna&signed-in")
    page.get_by_test_id("seal-dialog").wait_for()
    page.get_by_test_id("seal-later").click()
    dialog = page.get_by_test_id("pin-dialog")
    dialog.wait_for()
    text = dialog.inner_text()
    check(page, "New image versions with loaf 0.18.0" in text and "MS-SWIFT worker" in text and "Docling 2.150.0 → 2.159.1" in text
          and "2 images" in text and "Open WebUI" not in text, "the pin dialog follows the seal dialog and lists both images", failures)
    page.screenshot(path=str(out / f"{theme}-pin-dialog.png"))
    dialog.get_by_test_id("pin-later").click()
    check(page, dialog.count() == 0, "Later closes the pin dialog", failures)
    open_page(page, url, "images")
    banner = page.get_by_test_id("pin-banner")
    swift = page.locator("[data-image=swift]")
    hint = swift.get_by_test_id("image-new-pin")
    check(page, banner.count() == 1 and "MS-SWIFT worker, Document preparation" in banner.inner_text() and banner.get_by_test_id("pin-review").count() == 0,
          "Images shows the banner without the way to itself", failures)
    check(page, hint.inner_text() == "New pin: 3.15-slim-trixie" and len(hint.evaluate("e => [...e.getClientRects()].map(r => r.top)")) == 1
          and hint.evaluate("e => e.tagName") == "BUTTON", "the row hint names the new tag on one line and is a link", failures)
    check(page, "New pin: Docling 2.159.1" in page.locator("[data-image=prep]").inner_text()
          and "Shipped: open-webui/open-webui:v0.14.3-slim" in page.locator("[data-image=webui]").get_by_test_id("image-own-pin").inner_text(),
          "a release is named with its label, and an own pin shows the shipped one", failures)
    page.screenshot(path=str(out / f"{theme}-image-new-pin.png"))
    hint.click()
    box = page.get_by_test_id("pin-box")
    box.wait_for()
    check(page, box.get_by_test_id("pin-unpin").inner_text() == "Use the new pin", "the hint opens Version, which offers the new pin", failures)
    box.get_by_test_id("pin-close").click()
    page.screenshot(path=str(out / f"{theme}-pin-banner.png"))
    banner.get_by_test_id("pin-banner-close").click()
    page.reload()
    page.wait_for_selector("main h1")
    settle(page)
    check(page, banner.count() == 0, "a closed pin banner stays closed", failures)
    page.goto(url + "?signed-in")
    page.get_by_test_id("seal-later").click()
    dialog.get_by_test_id("pin-later").click()
    open_page(page, url, "config")
    check(page, banner.count() == 1, "the next sign-in brings the pin banner back, on Configuration too", failures)
    banner.get_by_test_id("pin-review").click()
    page.wait_for_function("() => location.hash.startsWith('#/system/images')")
    page.wait_for_selector("[data-testid=image-row]")
    check(page, "Images" in page.locator("main h1").inner_text(), "Review on the Images page goes there", failures)
    banner.get_by_test_id("pin-keep").click()
    banner.wait_for(state="detached")
    check(page, "Kept · loaf ships 3.15-slim-trixie" in swift.get_by_test_id("image-kept-pin").inner_text() and hint.count() == 0,
          "Keep current ends the notice, and the row says what was kept", failures)
    page.request.post(url + "api/mock/reset")
    page.reload()
    page.wait_for_selector("[data-testid=image-row]")
    banner.get_by_test_id("pin-adopt").click()
    page.get_by_test_id("confirm").wait_for()
    asked = page.get_by_test_id("confirm").inner_text()
    check(page, "MS-SWIFT worker" in asked and "Document preparation, Docling" in asked and "Adopt and rebuild" in asked,
          "Adopt and rebuild confirms first, naming both images", failures)
    confirm(page)
    page.wait_for_selector("[data-testid=command-bar]", state="detached", timeout=10000)
    page.wait_for_function("() => !document.querySelector('[data-testid=pin-banner]') && !document.querySelector('[data-testid=image-new-pin]')")
    check(page, banner.count() == 0 and page.get_by_test_id("image-new-pin").count() == 0, "after adopting no banner and no hint are left", failures)
    page.request.post(url + "api/mock/reset")
    page.goto(url + "?as=anna")
    page.wait_for_selector("main h1")


def yaml_editor(page, url: str, theme: str, out: pathlib.Path, failures: list[str]) -> None:
    """The YAML of a step while its plan is on the way: it is never empty, and applying it keeps the other settings."""
    page.goto(url + "#/trainings/p1")
    page.get_by_test_id("stage-train").click()
    page.get_by_test_id("add-step").click()
    page.get_by_test_id("recipe-sft-lora").click()
    step = page.get_by_test_id("train-step").last
    step.get_by_test_id("step-cost").wait_for()
    setting = lambda name: step.locator(f"[data-setting={name}]")
    def fill(name: str, value: str) -> None:
        setting(name).fill(value)
        setting(name).blur()
    fill("num_train_epochs", "2")
    fill("max_length", "1024")
    fill("global_batch_size", "8")
    step.get_by_test_id("step-eval").select_option("none")
    page.wait_for_timeout(600)
    held: list = []
    plans = "**/api/runs/plan"
    def release() -> None:
        while held:
            held.pop(0).continue_()
        page.unroute(plans)
    text = page.get_by_test_id("drawer-yaml")
    def open_yaml() -> None:
        step.get_by_test_id("step-advanced").click()
        page.get_by_test_id("drawer-tab-yaml").click()
    # No plan yet: the page was just loaded.
    page.route(plans, lambda route: held.append(route))
    page.reload()
    step.wait_for()
    open_yaml()
    page.get_by_test_id("drawer-yaml-loading").wait_for()
    check(page, text.count() == 0, "without a plan the YAML waits instead of showing an empty document", failures)
    page.wait_for_timeout(400)
    release()
    text.wait_for()
    shown = text.input_value()
    check(page, all(line in shown.splitlines() for line in ("num_train_epochs: 2", "max_length: 1024", "global_batch_size: 8")) and "learning_rate: " in shown,
          "the YAML names every setting, the global batch included", failures)
    page.get_by_test_id("drawer-done").click()
    # An older plan: the field was edited a moment ago.
    page.route(plans, lambda route: held.append(route))
    fill("max_length", "3000")
    fill("learning_rate", "0.0000005")
    open_yaml()
    check(page, all(line in text.input_value().splitlines() for line in ("max_length: 3000", "learning_rate: 5.0e-7", 'target_modules: ["all-linear"]')), "the YAML has an edit that the plan does not know yet", failures)
    text.fill(text.input_value() + "save_steps: 10\n")
    page.get_by_test_id("drawer-apply").click()
    page.wait_for_timeout(400)
    asked = json.loads(held[-1].request.post_data)["overrides"]
    check(page, asked == {"num_train_epochs": 2, "max_length": 3000, "global_batch_size": 8, "split_dataset_ratio": 0, "learning_rate": 5e-7, "save_steps": 10},
          f"applying one line keeps the other settings (got {asked})", failures)
    release()
    page.wait_for_timeout(600)
    check(page, "save_steps: 10" in text.input_value().splitlines(), "the applied line stays in the YAML", failures)
    # The same setting changed in the form after the text was edited: nothing is replaced silently.
    text.fill(text.input_value().replace("max_length: 3000", "max_length: 2000").replace("save_steps: 10\n", ""))
    page.get_by_role("tab", name="Form").click()
    page.get_by_label("Search settings").fill("max_length")
    page.locator("#f-max_length").fill("2500")
    page.locator("#f-max_length").blur()
    page.get_by_test_id("drawer-tab-yaml").click()
    page.get_by_test_id("drawer-apply").click()
    page.get_by_test_id("drawer-yaml-errors").wait_for()
    check(page, '"max_length" was also changed' in page.get_by_test_id("drawer-yaml-errors").inner_text() and setting("max_length").input_value() == "2500",
          "a setting that changed meanwhile is not replaced", failures)
    page.screenshot(path=str(out / f"{theme}-yaml-clash.png"))
    page.get_by_test_id("drawer-revert").click()
    check(page, "max_length: 2500" in text.input_value().splitlines(), "Revert reads the current settings", failures)
    settle(page, 900)  # the plan of the form change is asked for first
    with page.expect_request(plans) as sent:
        text.fill(text.input_value().replace("save_steps: 10\n", ""))
        page.get_by_test_id("drawer-apply").click()
    asked = json.loads(sent.value.post_data)["overrides"]
    check(page, "save_steps" not in asked and asked["max_length"] == 2500 and asked["global_batch_size"] == 8, f"a removed line goes back to automatic (got {asked})", failures)
    page.get_by_test_id("drawer-done").click()
    step.get_by_role("button", name="Remove this step").click()


def training_chain(page, url: str, theme: str, out: pathlib.Path, failures: list[str]) -> None:
    """PT, SFT and DPO planned at once, kept, started together and following each other's result; resume, notes and compare."""
    end = lambda run, status: page.request.post(f"{url}api/runs/{run}/mock-finish", data={"status": status})
    listed = lambda: page.request.get(url + "api/runs").json()
    page.goto(url + "#/trainings/p2")
    page.get_by_test_id("stage-train").click()
    if page.get_by_test_id("recipe-picker").count() == 0:
        page.get_by_test_id("add-step").click()
    picker = page.get_by_test_id("recipe-picker")
    check(page, picker.get_by_test_id("recipe-dpo-qlora").is_disabled() and "bitsandbytes" in picker.get_by_test_id("recipe-reason").inner_text(),
          "a recipe that the worker image cannot run is listed with its reason", failures)
    page.screenshot(path=str(out / f"{theme}-recipes.png"))
    picker.get_by_test_id("recipe-pt-lora").click()
    for recipe in ("sft-lora", "dpo-lora"):
        page.get_by_test_id("add-step").click()
        page.get_by_test_id(f"recipe-{recipe}").click()
    steps = page.get_by_test_id("train-step")
    check(page, steps.count() == 3 and page.get_by_test_id("start-all").is_disabled()
          and "see the marked steps" in page.locator("main").inner_text(), "three steps are planned, and cannot start without data", failures)
    check(page, steps.nth(2).get_by_test_id("step-needs-data").count() == 1 or steps.nth(2).get_by_test_id("dataset-chip").count() == 0,
          "a preference step does not preselect data of another format", failures)
    first_model = steps.nth(0).get_by_test_id("step-model")
    first_model.select_option("/models/qwen2.5-0.5b-instruct")
    for i, data in enumerate(("pcb-corpus", "pcb-qa v2", "pcb-preference.jsonl")):
        if steps.nth(i).get_by_test_id("dataset-chip").count() == 0:
            pick(page, steps.nth(i).get_by_test_id("step-dataset"), data)
    chosen = [steps.nth(i).get_by_test_id("step-model").locator("option:checked").inner_text() for i in (1, 2)]
    check(page, all("step" in c.lower() for c in chosen), f"a later step starts from the result of the one before it (got {chosen})", failures)
    page.wait_for_function("document.querySelectorAll('[data-testid=step-cost]').length === 3")
    # A model whose chat template is ambiguous: the choice is needed, and later steps take it over.
    box = steps.nth(1).get_by_test_id("step-template-box")
    box.wait_for()
    check(page, "cannot tell which one" in box.inner_text() and page.get_by_test_id("start-all").is_disabled()
          and steps.nth(1).locator("ul.error").count() == 0 and steps.nth(0).get_by_test_id("step-template-box").count() == 0,
          "an ambiguous chat template asks for a choice, names the reason once and blocks the start", failures)
    page.screenshot(path=str(out / f"{theme}-template.png"), full_page=True)
    box.scroll_into_view_if_needed()
    page.screenshot(path=str(out / f"{theme}-template-view.png"))
    box.get_by_test_id("step-template").select_option("qwen2_5")
    page.wait_for_function("() => !document.querySelector('[data-testid=start-all]').disabled")
    check(page, "You chose" in box.inner_text() and steps.nth(2).get_by_test_id("step-template-box").count() == 0,
          "the chosen template unlocks the start and goes on to the next step", failures)
    first_model.select_option("/models/Qwen3-4B")
    page.wait_for_function("() => !document.querySelector('[data-testid=start-all]').disabled")
    facts = steps.nth(1).get_by_test_id("step-plan").inner_text()
    check(page, "steps" in facts and "tokens" in facts and "GiB" in facts, "a step names its steps, tokens and memory", failures)
    check(page, page.get_by_test_id("step-reference").count() == 0 and steps.nth(2).get_by_test_id("step-pending").count() == 1,
          "no reference model is named while the step before is only planned", failures)
    last_model = steps.nth(2).get_by_test_id("step-model")
    planned = last_model.input_value()
    last_model.select_option("/models/Qwen3-4B")
    steps.nth(2).get_by_test_id("step-reference").wait_for()
    check(page, page.get_by_test_id("step-reference").count() == 1, "only a preference step names its reference model", failures)
    last_model.select_option(planned)
    steps.nth(2).get_by_test_id("step-reference").wait_for(state="detached")
    page.wait_for_function("() => !document.querySelector('[data-testid=start-all]').disabled")
    rate = steps.nth(1).locator("[data-setting=learning_rate]")
    check(page, rate.input_value() == "0.0001" and rate.evaluate("e => e.scrollWidth <= e.clientWidth"), "the learning rate is not cut off", failures)
    long = steps.nth(1).get_by_test_id("step-long-rows")
    check(page, "left out of training" in long.inner_text(), "rows that are too long are named", failures)
    page.screenshot(path=str(out / f"{theme}-chain.png"), full_page=True)
    page.locator("main").evaluate("m => m.scrollTop = 500")
    page.screenshot(path=str(out / f"{theme}-chain-scrolled.png"))
    long.get_by_test_id("step-long-fix").click()
    long.wait_for(state="detached")
    check(page, steps.nth(1).locator("[data-setting=max_length]").input_value() == "2310", "one click sets the length that keeps every row", failures)
    stop = steps.nth(1).get_by_test_id("step-early-stop")
    steps.nth(1).get_by_test_id("step-eval").select_option("none")
    check(page, stop.is_disabled(), "early stopping needs an evaluation", failures)
    steps.nth(1).get_by_test_id("step-eval").select_option(index=0)
    stop.fill("3")
    stop.blur()
    steps.nth(1).get_by_text("Training stops after 3 evaluations").wait_for()
    # Built-in presets help and cannot be overwritten.
    steps.nth(1).get_by_test_id("step-preset").select_option(label="DoRA")
    check(page, "Weight-decomposed" in steps.nth(1).get_by_test_id("step-preset-help").inner_text(), "a built-in preset explains itself", failures)
    check(page, stop.input_value() == "3", "a built-in preset keeps the other settings of the step", failures)
    steps.nth(1).get_by_test_id("step-advanced").click()
    page.get_by_test_id("preset-name").fill("DoRA")
    check(page, page.get_by_test_id("preset-builtin").count() == 1 and page.get_by_test_id("preset-save").is_disabled()
          and page.get_by_test_id("preset-delete").count() == 0, "a built-in preset cannot be changed or deleted", failures)
    page.get_by_test_id("preset-name").fill("mine")
    page.get_by_test_id("preset-save").click()
    page.wait_for_selector("dialog[open]", state="detached")
    steps.nth(1).get_by_test_id("step-advanced").click()
    page.get_by_test_id("preset-delete").click()
    page.get_by_test_id("confirm").wait_for()
    page.screenshot(path=str(out / f"{theme}-preset-delete.png"))
    yes(page)
    page.wait_for_selector("text=Deleted preset")
    page.get_by_test_id("drawer-done").click()
    # The plan survives leaving the page and a reload.
    page.goto(url + "#/jobs")
    page.get_by_test_id("runs-table").wait_for()
    page.goto(url + "#/trainings/p2")
    steps.nth(2).wait_for()
    page.reload()
    steps.nth(2).wait_for()
    check(page, steps.count() == 3 and steps.nth(1).get_by_test_id("step-early-stop").input_value() == "3", "planned steps are kept with their settings", failures)
    page.wait_for_function("() => !document.querySelector('[data-testid=start-all]')?.disabled")
    page.get_by_test_id("start-all").click()
    steps.first.wait_for(state="detached")
    chain = [r for r in listed() if r.get("project") == "p2" and r["id"] != "r6"]
    by_id = sorted(chain, key=lambda r: int(r["id"][1:]))
    check(page, by_id[0]["status"] in ("queued", "running") and [r["status"] for r in by_id[1:]] == ["waiting", "waiting"] and by_id[2]["after"]["run"] == by_id[1]["id"],
          f"all steps start at once: the first runs, the others wait for it ({[r['status'] for r in by_id]})", failures)
    page.get_by_test_id("run-waiting").first.wait_for()
    texts = names(page, "[data-testid=run-waiting]")
    first_number = int(page.locator("[data-testid=run-card] .num").first.inner_text()) + page.get_by_test_id("run-card").count() - 3
    check(page, texts == [f"Starts when step {first_number + i} succeeds." for i in (0, 1)], f"waiting steps name the number of the step before them (got {texts})", failures)
    page.screenshot(path=str(out / f"{theme}-chain-waiting.png"))
    first, second, third = (r["id"] for r in by_id)
    end(first, "succeeded")
    page.goto(f"{url}#/jobs/{second}")
    page.get_by_test_id("run-result").wait_for()
    check(page, "checkpoint-40" in page.get_by_test_id("run-result").inner_text() and first in page.get_by_test_id("run-result").inner_text(),
          "the next step continues from the best checkpoint of the one before it", failures)
    page.goto(f"{url}#/jobs/{third}")
    page.get_by_test_id("run-waiting").wait_for()
    check(page, page.get_by_role("progressbar").count() == 0 and second in (page.get_by_test_id("run-waiting").get_by_role("link").get_attribute("href") or ""),
          "a waiting step has no progress and links to the step before it", failures)
    # Cancelling asks, and takes the waiting step along.
    page.goto(f"{url}#/jobs/{second}")
    page.get_by_test_id("run-cancel").click()
    page.get_by_test_id("confirm").wait_for()
    page.get_by_test_id("confirm-cancel").click()
    check(page, page.get_by_test_id("run-cancel").count() == 1, "cancelling a training asks first and can be left", failures)
    page.get_by_test_id("run-cancel").click()
    yes(page)
    state = {r["id"]: r for r in listed()}
    check(page, state[second]["status"] == "cancelled" and state[third]["status"] == "cancelled" and "was cancelled" in state[third]["error"],
          "a cancelled step cancels the step that waits for it", failures)
    page.goto(f"{url}#/jobs/{third}")
    page.get_by_test_id("run-error").wait_for()
    check(page, "did not start" in page.get_by_test_id("run-error").inner_text()
          and page.get_by_test_id("run-error").bounding_box()["y"] < 400, "a step that did not start says why, right under its title", failures)
    # A step that never started is queued again behind the step before it, once that one can give a result.
    check(page, page.get_by_test_id("run-resume").count() == 0, "a step that never started offers no Resume", failures)
    page.get_by_test_id("run-repeat").click()
    page.get_by_test_id("confirm-yes").click()
    page.get_by_test_id("confirm-error").wait_for()
    check(page, "Train that step again first" in page.get_by_test_id("confirm-error").inner_text(), "without a good earlier step the dialog says what to do first", failures)
    page.get_by_test_id("confirm-cancel").click()
    # A run without an origin can be a repetition by an earlier Luntu: it is taken while no origin leads to a newer step.
    def lookalike() -> str:
        same = page.request.get(f"{url}api/runs/{second}").json()
        return page.request.post(f"{url}api/runs", data={"project": same["project"], "recipe": same["recipe"], "model": same["model"],
                                                         "datasets": [d["id"] for d in same["datasets"]], "overrides": {}}).json()["id"]
    guessed = lookalike()
    page.get_by_test_id("run-repeat").click()
    yes(page)
    page.get_by_test_id("run-waiting").wait_for()
    check(page, guessed in page.get_by_test_id("run-waiting").inner_text(), "without an origin it waits for the newest run of the same step", failures)
    # The repetition failed too and was repeated: the origins lead to the newest one, not to the newer look-alike.
    failed = page.request.post(f"{url}api/runs/{second}/repeat", data={}).json()["id"]
    end(failed, "failed")
    again = page.request.post(f"{url}api/runs/{failed}/repeat", data={}).json()["id"]
    lookalike()
    page.goto(f"{url}#/jobs/{third}")
    page.get_by_test_id("run-repeat").click()
    yes(page)
    page.get_by_test_id("run-waiting").wait_for()
    check(page, again in page.get_by_test_id("run-waiting").inner_text(), "it then waits for the repeated earlier step", failures)
    end(first, "failed")
    page.goto(f"{url}#/jobs/{first}")
    page.get_by_test_id("run-resume").wait_for()
    check(page, page.get_by_test_id("run-repeat").inner_text() == "Train again" and "CUDA out of memory" in page.get_by_test_id("run-error").inner_text(),
          "a failed step offers Resume and Train again beside its error", failures)
    page.screenshot(path=str(out / f"{theme}-run-resume.png"))
    page.get_by_test_id("run-resume").click()
    yes(page)
    page.get_by_test_id("run-origin").wait_for()
    check(page, first in page.get_by_test_id("run-origin").inner_text() and "step 80" in page.get_by_test_id("run-origin").inner_text(),
          "a resumed step names where it comes from", failures)
    page.goto(url + "#/jobs/r6")
    page.get_by_test_id("run-repeat").wait_for()
    check(page, page.get_by_test_id("run-resume").count() == 0, "a step without a usable checkpoint offers only Train again", failures)
    page.goto(url + "#/trainings/p2")
    page.get_by_test_id("run-card").first.wait_for()
    shown = page.get_by_test_id("run-card").count()
    page.get_by_test_id("earlier-steps").click()
    check(page, page.get_by_test_id("run-card").count() > shown and page.get_by_test_id("earlier-steps").count() == 0,
          "a long training shows its last steps and those at work, and the earlier ones on request", failures)
    check(page, page.get_by_test_id("run-resume").count() == 0 and page.get_by_test_id("run-repeat").count() > 0, "a run card offers no Resume, its details do", failures)


def notes_and_compare(page, url: str, theme: str, out: pathlib.Path, failures: list[str]) -> None:
    """Notes of a step, the comparison of two steps, evaluating one checkpoint and copying a run's settings."""
    page.goto(url + "#/jobs/r1")
    page.get_by_test_id("run-notes").wait_for()
    check(page, "without the datasheets" in page.get_by_test_id("run-notes").inner_text() and "step 300" in page.get_by_test_id("run-best").inner_text(),
          "a step shows its notes and its best checkpoint", failures)
    page.get_by_test_id("run-notes-edit").click()
    page.get_by_test_id("run-notes-input").fill("mock-fail")
    page.get_by_test_id("run-notes-save").click()
    page.get_by_test_id("run-notes-error").wait_for()
    check(page, page.get_by_test_id("run-notes-input").input_value() == "mock-fail", "a failed save keeps the text and says so", failures)
    page.get_by_test_id("run-notes-input").fill("Rank 16 next.")
    page.get_by_test_id("run-notes-save").click()
    page.get_by_test_id("run-notes-input").wait_for(state="detached")
    page.reload()
    page.get_by_test_id("run-notes").wait_for()
    check(page, "Rank 16 next." in page.get_by_test_id("run-notes").inner_text(), "notes are saved", failures)
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    page.get_by_test_id("copy-settings").click()
    page.wait_for_timeout(200)
    copied = page.evaluate("navigator.clipboard.readText()")
    check(page, "# recipe: pt-lora" in copied and "\nlearning_rate: " in copied and "\nglobal_batch_size: 32" in copied and '\ntarget_modules: ["all-linear"]' in copied
          and not any(name in copied for name in ("adapters", "val_dataset", "per_device_train", "gradient_accumulation")),
          "the resolved settings of a run can be copied without its paths and batch split", failures)
    # Compare: chosen in Jobs.
    page.goto(url + "#/jobs")
    page.locator("[data-run-id=r1]").get_by_test_id("run-compare").check()
    check(page, page.get_by_test_id("compare-open").get_attribute("aria-disabled") == "true", "one step alone cannot be compared", failures)
    page.locator("[data-run-id=r2]").get_by_test_id("run-compare").check()
    page.get_by_test_id("compare-open").click()
    page.get_by_test_id("compare-finals").wait_for()
    page.wait_for_function("document.querySelectorAll('[data-testid=compare-charts] svg polyline').length >= 2")
    check(page, "learning_rate" in page.get_by_test_id("compare-arguments").inner_text() or page.get_by_test_id("compare-arguments").locator("tr").count() > 1,
          "the comparison lists the settings that differ", failures)
    check(page, page.get_by_test_id("compare-data-differs").count() == 1, "different data is named, because the losses then do not compare", failures)
    page.wait_for_timeout(800)
    for width in (1280, 780, 400):
        page.set_viewport_size({"width": width, "height": 860})
        page.wait_for_timeout(400)
        check(page, no_overflow(page), f"{theme}: the comparison does not scroll sideways at {width} px", failures)
        page.screenshot(path=str(out / f"{theme}-compare-{width}.png"))
    page.set_viewport_size({"width": 1280, "height": 860})
    settle(page)
    page.goto(url + "#/compare?a=r1&b=r1")
    page.get_by_test_id("compare-hint").wait_for()
    check(page, "two different" in page.get_by_test_id("compare-hint").inner_text(), "a step is not compared with itself", failures)
    page.goto(url + "#/compare?a=r1&b=r999")
    page.get_by_test_id("load-error").wait_for()
    check(page, "no such run" in page.get_by_test_id("load-error").inner_text(), "a missing step is named on the page", failures)
    # A checkpoint opens its evaluation; Train again asks.
    page.goto(url + "#/checkpoints")
    page.get_by_test_id("checkpoint-row").first.wait_for()
    check(page, page.locator("[data-testid=checkpoint-row]", has_text="checkpoint-300").get_by_test_id("checkpoint-best").count() == 1, "the best checkpoint of a step is marked", failures)
    page.locator("[data-testid=checkpoint-row]", has_text="checkpoint-200").get_by_test_id("checkpoint-evaluate").click()
    page.get_by_test_id("evaluation-form").wait_for()
    check(page, page.get_by_test_id("evaluation-checkpoint").input_value().endswith("checkpoint-200"), "Evaluate opens the form with that checkpoint", failures)
    page.goto(url + "#/checkpoints")
    runs = len(page.request.get(url + "api/runs").json())
    page.get_by_test_id("evaluation-repeat").first.click()
    page.get_by_test_id("confirm").wait_for()
    page.keyboard.press("Escape")
    check(page, len(page.request.get(url + "api/runs").json()) == runs, "Train again asks before it starts a training", failures)
    page.goto(url + "#/evaluation")
    page.get_by_test_id("model-evaluation").wait_for()
    target, base = page.get_by_test_id("model-evaluation-target"), page.get_by_test_id("model-evaluation-base")
    page.wait_for_function("document.querySelectorAll('[data-testid=model-evaluation-target] option').length > 1")
    check(page, target.input_value() != base.input_value(), "a model evaluation starts with two different models", failures)
    base.select_option(target.input_value())
    check(page, page.get_by_test_id("model-evaluation-same").count() == 1 and page.get_by_test_id("model-evaluation-start").is_disabled(),
          "a model is not compared with itself", failures)
    base.select_option(index=0)
    if base.input_value() == target.input_value():
        base.select_option(index=1)
    page.get_by_test_id("model-evaluation-prompts").fill("Which language? | VHDL")
    page.get_by_test_id("model-evaluation-start").click()
    page.get_by_test_id("model-evaluations").get_by_test_id("evaluation-difference").first.wait_for()
    check(page, "better" in page.get_by_test_id("model-evaluations").inner_text(), "the difference of an evaluation says which one is better", failures)
    page.get_by_test_id("model-evaluations").get_by_test_id("evaluation-more").first.click()
    check(page, "BLEU-1" in page.get_by_test_id("model-evaluations").get_by_test_id("evaluation-scores").first.inner_text(), "an evaluation unfolds all its metrics", failures)
    page.screenshot(path=str(out / f"{theme}-evaluation.png"))


def feedback(page, url: str, theme: str, out: pathlib.Path, failures: list[str]) -> None:
    """What the page says: load errors with Retry, a command that ended, kept edits, job ends, tab titles, row errors."""
    page.goto(url + "#/jobs/r999")
    page.get_by_test_id("load-error").wait_for()
    check(page, page.locator("text=Loading").count() == 0, "a job that does not exist says so instead of loading forever", failures)
    page.route("**/api/runs", lambda route: route.fulfill(status=500, content_type="application/json", body='{"error": "The runner does not answer."}'))
    page.goto(url + "#/jobs")
    page.get_by_test_id("load-error").wait_for()
    check(page, "The runner does not answer." in page.get_by_test_id("load-error").inner_text(), "a failed load shows its reason in place", failures)
    page.screenshot(path=str(out / f"{theme}-load-error.png"))
    page.unroute("**/api/runs")
    page.get_by_test_id("load-retry").click()
    page.get_by_test_id("runs-table").wait_for()
    created = {r["id"]: r["created"] for r in page.request.get(url + "api/runs").json()}
    first = page.get_by_test_id("run-row").first.get_attribute("data-run-id")
    check(page, created[first] == max(created.values()), f"Jobs lists the newest first (got {first})", failures)
    check(page, page.title().startswith("Jobs"), f"the tab names the page (got {page.title()!r})", failures)
    # An error of a row stays at the row.
    page.goto(url + "#/datasets")
    page.get_by_test_id("dataset-rename").first.wait_for()
    page.route("**/api/datasets/*/rename", lambda route: route.fulfill(status=409, content_type="application/json", body='{"error": "A dataset of this name exists already."}'))
    page.get_by_test_id("dataset-rename").first.click()
    page.get_by_test_id("dataset-rename-input").fill("other")
    page.get_by_test_id("dataset-rename-save").click()
    page.get_by_test_id("row-error").wait_for()
    check(page, "exists already" in page.get_by_test_id("row-error").inner_text(), "a refused rename says why at its row", failures)
    page.unroute("**/api/datasets/*/rename")
    # Configuration keeps edits; a command that ended says so.
    open_page(page, url, "config")
    page.get_by_test_id("section-ollama").click()
    page.get_by_label("Context length").fill("4096")
    page.get_by_label("Context length").blur()
    page.locator("nav.side").get_by_role("link", name="Jobs").click()
    page.get_by_test_id("runs-table").wait_for()
    page.locator("nav.side").get_by_role("link", name="Configuration").click()
    page.get_by_test_id("section-ollama").wait_for()
    check(page, page.get_by_test_id("edit-bar").count() == 1, "unsaved settings are still there after a visit to another page", failures)
    page.get_by_test_id("discard").click()
    open_page(page, url, "overview")
    page.locator("[data-service=telemetry]").get_by_test_id("service-toggle").click()
    page.get_by_test_id("confirm-yes").click()
    page.get_by_test_id("command-done").wait_for(timeout=15000)
    check(page, "Telemetry" in page.get_by_test_id("command-done").inner_text(), "a finished command says so", failures)
    page.screenshot(path=str(out / f"{theme}-command-done.png"))
    # A training that ends is noted on every page.
    page.goto(url + "#/datasets")
    for width in (780, 400):
        page.set_viewport_size({"width": width, "height": 860})
        page.wait_for_timeout(400)
        check(page, no_overflow(page), f"{theme}: Datasets does not scroll sideways at {width} px", failures)
    page.set_viewport_size({"width": 1280, "height": 860})
    page.wait_for_timeout(5000)
    page.request.post(url + "api/runs/r2/mock-finish", data={"status": "succeeded"})
    page.get_by_test_id("job-ended").wait_for(timeout=30000)
    check(page, page.get_by_test_id("job-ended").get_by_role("link").count() >= 1, "the end of an own training is noted with a link", failures)
    page.screenshot(path=str(out / f"{theme}-job-ended.png"))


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


def setup_images(page, url: str, theme: str, out: pathlib.Path, failures: list[str]) -> None:
    """A missing image offline: Overview and Images say that nothing can be built and lead online, then to the build."""
    open_page(page, url, "images")
    page.locator("[data-image=swift]").get_by_test_id("image-delete").click()
    confirm(page)
    open_page(page, url, "overview")
    card, following = page.get_by_test_id("setup-images"), page.get_by_test_id("setup-next")
    check(page, card.get_attribute("data-step") == "2" and following.inner_text() == "Build the image" and following.is_enabled(),
          "online, a missing image makes building it the next step", failures)
    page.get_by_role("button", name="Offline", exact=True).click()
    confirm(page)
    settle(page, 300)
    built = page.get_by_test_id("service-build")
    check(page, card.get_attribute("data-step") == "1" and "no image can be built" in page.get_by_test_id("setup-offline").inner_text()
          and following.inner_text() == "Go online", "offline, the Overview says that no image can be built and offers to go online", failures)
    check(page, built.count() >= 1 and all(b.is_disabled() and "offline" in (b.get_attribute("title") or "") for b in built.all()),
          "offline, a service without an image has a disabled build button with its reason", failures)
    page.screenshot(path=str(out / f"{theme}-setup-offline.png"))
    page.set_viewport_size({"width": 420, "height": 860})
    settle(page, 200)
    check(page, no_overflow(page), "the setup card fits a narrow window", failures)
    page.screenshot(path=str(out / f"{theme}-setup-narrow.png"))
    page.set_viewport_size({"width": 1280, "height": 860})
    open_page(page, url, "images")
    buttons = [page.get_by_test_id("build-missing"), page.get_by_test_id("upgrade-all"), page.locator("[data-image=swift]").get_by_test_id("image-build")]
    check(page, page.get_by_test_id("setup-offline").count() == 1 and all(b.is_disabled() for b in buttons),
          "offline, the Images page says so and builds nothing", failures)
    page.screenshot(path=str(out / f"{theme}-setup-offline-images.png"))
    following.click()
    confirm(page)
    settle(page, 300)
    check(page, card.get_attribute("data-step") == "2" and following.is_enabled(), "after going online the build is the next step", failures)
    page.screenshot(path=str(out / f"{theme}-setup-online-images.png"))
    following.click()
    confirm(page)
    settle(page, 600)
    check(page, card.count() == 0 and page.get_by_test_id("build-missing").is_disabled(), "the setup card goes when every image is built", failures)


def worker_variants(page, url: str, theme: str, out: pathlib.Path, failures: list[str]) -> None:
    """The worker's variants: shown with their size, switched with one control, and deleted one by one."""
    open_page(page, url, "images")
    switch, rows = page.get_by_test_id("variant-switch"), page.get_by_test_id("variant-row")
    state = lambda name: page.locator(f"[data-testid=variant-row][data-variant={name}]").locator("td").nth(3).inner_text()
    button = lambda name: switch.locator(f"[data-variant={name}]")
    check(page, rows.count() == 3 and [state(n) for n in ("cuda-slim", "cuda", "cpu")] == ["In use", "Not built", "Ready"]
          and button("cuda-slim").get_attribute("aria-pressed") == "true", "the worker's variants show which one is in use, built or missing", failures)
    page.screenshot(path=str(out / f"{theme}-variants.png"), full_page=True)
    button("cpu").click()
    check(page, page.get_by_test_id("confirm-yes").inner_text() == "Switch", "a built variant is switched to without a build", failures)
    confirm(page)
    settle(page, 300)
    check(page, state("cpu") == "In use" and state("cuda-slim") == "Ready", "the switch keeps the other variant", failures)
    page.locator("[data-testid=variant-row][data-variant=cuda-slim]").get_by_test_id("variant-delete").click()
    confirm(page)
    settle(page, 300)
    check(page, state("cuda-slim") == "Not built" and state("cpu") == "In use"
          and page.locator("[data-testid=variant-row][data-variant=cuda-slim]").get_by_test_id("variant-delete").is_disabled(),
          "a variant is deleted alone", failures)
    button("cuda-slim").click()
    check(page, page.get_by_test_id("confirm-yes").inner_text() == "Build and switch", "a missing variant is built first", failures)
    confirm(page)
    settle(page, 300)
    check(page, state("cuda-slim") == "In use", "the built variant is in use", failures)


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


def settings_file(page, url: str, theme: str, out: pathlib.Path, failures: list[str]) -> None:
    """All settings leave in one file; a loaded file fills the unsaved changes and saves nothing."""
    open_page(page, url, "config")
    with page.expect_download() as saved:
        page.get_by_test_id("config-export").click()
    text = pathlib.Path(saved.value.path()).read_text(encoding="utf-8")
    check(page, saved.value.suggested_filename == "loaf-settings.ini" and "[ollama]" in text and "context_length = 16384" in text,
          "the settings are exported to one file", failures)
    changed = text.replace("context_length = 16384", "context_length = 8192") + "\n[gone]\nkey = 1\n"
    page.get_by_test_id("config-file").set_input_files({"name": "mine.ini", "mimeType": "text/plain", "buffer": changed.encode()})
    page.get_by_test_id("edit-bar").wait_for()
    note = page.get_by_test_id("config-note").inner_text()
    check(page, "1 change" in page.get_by_test_id("edit-bar").inner_text() and "1 setting differs" in note and "1 unknown" in note,
          f"a loaded file shows what differs and what it left out ({note})", failures)
    page.screenshot(path=str(out / f"{theme}-config-file.png"))
    page.get_by_test_id("discard").click()
    check(page, page.get_by_test_id("edit-bar").count() == 0, "a loaded file is discarded like typed changes", failures)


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
    terminal = page.locator("[data-key='open_terminal.enabled']")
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
    exports = page.locator("[data-secret=export-password]")
    exports.get_by_test_id("export-derive-open").click()
    check(page, "Both administrators need the same password" in page.get_by_test_id("export-derive-warning").inner_text(),
          "using the Luntu password for exports warns that both administrators need the same one", failures)
    page.screenshot(path=str(out / f"{theme}-export-derive.png"))
    page.get_by_test_id("export-derive-password").fill("right-one")
    page.get_by_test_id("export-derive-go").click()
    page.wait_for_function("() => document.querySelector('[data-secret=export-password]')?.innerText.includes('Comes from the Luntu password of')")
    check(page, page.get_by_test_id("export-derive").count() == 0, "the page names the account that the export password comes from", failures)
    # The export passwords have a section of their own with the day of their creation, the present one first (Issue 35).
    table = page.get_by_test_id("export-passwords-table")
    lines = table.get_by_test_id("export-password-row")
    former = table.locator("[data-secret=export-password-20261201]")
    days = table.get_by_test_id("export-password-day").all_inner_texts()
    check(page, lines.count() == 3 and "Current" in lines.nth(0).inner_text() and all("Former" in lines.nth(n).inner_text() for n in (1, 2))
          and days[1:] == ["2026-12-18", "2026-12-01"] and len(days[0]) == 10
          and page.get_by_test_id("secrets-table").locator("[data-secret^=export-password]").count() == 0,
          f"a replaced export password stays in the section of the export passwords: {days}", failures)
    former.get_by_test_id("secret-eye").click()
    page.wait_for_function("() => document.querySelector('[data-secret=export-password-20261201]')?.innerText.includes('Loaf-q4rnd')")
    check(page, former.get_by_test_id("secret-renew").count() == 0, "a former export password can be shown but not renewed", failures)
    page.get_by_role("heading", name="Export passwords").scroll_into_view_if_needed()
    page.screenshot(path=str(out / f"{theme}-export-passwords.png"))
    newer = table.locator("[data-secret=export-password-20261218]")
    newer.get_by_test_id("secret-remove").click()
    page.wait_for_selector("[data-testid=confirm]")
    check(page, "former export password of 2026-12-18" in page.get_by_test_id("confirm").inner_text()
          and "loaf keeps no copy" in page.get_by_test_id("confirm").inner_text(), "removing a former export password says what is lost", failures)
    page.get_by_test_id("confirm-yes").click()
    newer.wait_for(state="detached")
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
    # A typed address reloads the page, and an address typed before that ends is lost.
    page.get_by_role("heading", name="Jobs", exact=True).wait_for()
    open_page(page, url, "secrets")
    page.get_by_test_id("secret-row").first.wait_for()
    check(page, "mock" not in page.locator("main").inner_text(), "a shown value is hidden when the page is left", failures)
    row.get_by_test_id("secret-renew").click()
    page.wait_for_selector("[data-testid=confirm]")
    check(page, page.get_by_test_id("confirm-yes").inner_text() == "Renew", "renewing a secret asks first", failures)
    page.get_by_test_id("confirm-cancel").click()
    open_page(page, url, "activity")
    page.get_by_test_id("activity-row").first.wait_for()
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
    page.get_by_test_id("password-current").fill("wrong")
    page.get_by_test_id("password-new").fill("a-new-long-password")
    page.get_by_test_id("password-repeat").fill("a-new-long-passwort")
    check(page, page.get_by_test_id("password-mismatch").is_visible() and page.get_by_test_id("password-change").is_disabled(),
          "two different new passwords are named and cannot be sent", failures)
    page.get_by_test_id("password-repeat").fill("a-new-long-password")
    page.get_by_test_id("password-change").click()
    page.wait_for_selector("dialog[open] .error")
    check(page, "not the password" in page.locator("dialog[open] .error").inner_text(), "a wrong current password is reported", failures)
    check(page, all(page.get_by_test_id(f"password-{n}").input_value() == "" for n in ("current", "new", "repeat")),
          "the password fields are empty after the request", failures)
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


def other_research(browser, url: str, theme: str, out: pathlib.Path, failures: list[str]) -> None:
    """Research of other accounts: with Change all research an account acts for the owner; without it nothing changes."""
    ctx = browser.new_context(viewport={"width": 1280, "height": 860}, color_scheme=theme)
    page = ctx.new_page()
    api = page.request
    api.post(url + "api/mock/reset")
    page.goto(f"{url}?as=anna")
    page.wait_for_selector("main h1")
    # The new permission brings the one that it needs.
    page.get_by_test_id("account-open").click()
    page.get_by_test_id("tab-accounts").click()
    page.get_by_test_id("account-new").click()
    page.get_by_role("button", name="Operator").click()
    page.get_by_test_id("perm-r.all.write").check()
    check(page, page.get_by_test_id("perm-r.all").is_checked() and "Change all research" in page.get_by_test_id("account-panel").inner_text(),
          "Change all research can be given and brings See all research", failures)
    page.get_by_test_id("perm-r.all").uncheck()
    check(page, not page.get_by_test_id("perm-r.all.write").is_checked(), "without See all research it goes too", failures)
    page.get_by_role("button", name="Close the panel").click()
    api.post(url + "api/mock/reset")
    page.goto(f"{url}?as=anna")
    page.wait_for_selector("main h1")
    base = ["r.view", "r.run", "r.publish", "r.all"]
    for name, permissions in (("eve", base), ("max", [*base, "r.all.write"])):
        api.post(url + "api/accounts", data={"name": name, "permissions": permissions})

    # Without the permission: visible, read only.
    page.goto(f"{url}?as=eve#/jobs/r10")
    page.get_by_test_id("run-status").wait_for()
    settle(page)
    check(page, page.get_by_test_id("run-repeat").count() == 0 and page.get_by_test_id("run-delete").count() == 0 and page.get_by_test_id("run-notes-edit").count() == 0
          and page.get_by_test_id("acting-for").count() == 0, "who may start jobs but not change all research has no action on another account's job", failures)
    check(page, api.post(url + "api/runs/r10/repeat", data={}).status == 404 and api.delete(url + "api/projects/p3").status == 404, "and the server refuses it", failures)
    page.goto(url + "#/models")
    page.get_by_test_id("model-export-form").wait_for()
    unfold(page, "publish-promote")
    settle(page)
    check(page, "writing-helper" not in page.get_by_test_id("model-export-training").inner_text() and "writing-helper" not in page.get_by_test_id("promote-training").inner_text(),
          "nor offers Publish to Chat that training", failures)
    page.goto(url + "#/datasets")
    page.wait_for_selector("text=mira-qa")
    check(page, page.get_by_test_id("dataset-delete").count() == 0, "nor can its dataset be deleted", failures)

    # With it: every action, each says for whom.
    page.goto(f"{url}?as=max#/jobs/r10")
    page.get_by_test_id("acting-for").wait_for()
    check(page, "For mira" in page.get_by_test_id("acting-for").inner_text(), "a job of another account says for whom one acts", failures)
    page.get_by_test_id("run-notes-edit").click()
    page.get_by_test_id("run-notes-input").fill("Checked by max.")
    page.get_by_test_id("run-notes-save").click()
    page.get_by_test_id("run-notes-input").wait_for(state="detached")
    page.screenshot(path=str(out / f"{theme}-other-run.png"))
    page.get_by_test_id("run-repeat").click()
    page.get_by_test_id("confirm").wait_for()
    check(page, "You do this for mira" in page.get_by_test_id("confirm").inner_text(), "the confirmation names the owner", failures)
    page.screenshot(path=str(out / f"{theme}-other-confirm.png"))
    yes(page)
    page.wait_for_function("() => !location.hash.endsWith('/r10')")
    page.get_by_test_id("run-cancel").wait_for()
    page.get_by_test_id("run-cancel").click()
    check(page, "You do this for mira" in page.get_by_test_id("confirm").inner_text(), "cancelling names the owner", failures)
    yes(page)
    page.get_by_test_id("run-delete").click()
    check(page, "You do this for mira" in page.get_by_test_id("confirm").inner_text(), "deleting names the owner", failures)
    yes(page)
    page.goto(url + "#/trainings/p3")
    page.get_by_test_id("training-owner").wait_for()
    check(page, "belongs to mira" in page.get_by_test_id("training-owner").inner_text(), "the training says that changes belong to its owner", failures)
    page.get_by_test_id("stage-data").click()
    page.get_by_test_id("data-of-owner").wait_for()
    page.wait_for_selector("text=mira-qa")
    check(page, page.get_by_test_id("dataset-upload").count() == 0 and page.get_by_test_id("source-row").count() == 0 and "pcb-corpus" not in page.get_by_test_id("datasets-table").inner_text(),
          "in it only the datasets of its owner and the shared ones are offered", failures)
    page.screenshot(path=str(out / f"{theme}-other-data.png"))
    page.get_by_test_id("stage-train").click()
    if page.get_by_test_id("recipe-picker").count() == 0:
        page.get_by_test_id("add-step").click()
    page.get_by_test_id("recipe-sft-lora").click()
    step = page.get_by_test_id("train-step")
    step.get_by_test_id("step-cost").wait_for()
    step.get_by_test_id("step-dataset").click()
    page.get_by_test_id("picker-unfit").check()
    options = page.get_by_test_id("dataset-picker").inner_text() + step.get_by_test_id("step-model").inner_text()
    page.keyboard.press("Escape")
    check(page, "pcb-qa" not in options and "r1/" not in options and "mira-qa" in step.inner_text(), "a step offers no dataset or checkpoint of a third account", failures)
    page.screenshot(path=str(out / f"{theme}-other-train.png"))
    page.wait_for_function("() => !document.querySelector('[data-testid=step-start]').disabled")
    step.get_by_test_id("step-start").click()
    step.wait_for(state="detached")
    newest = api.get(url + "api/runs?project=p3").json()[-1]
    check(page, newest["owner"]["name"] == "mira" and not newest["read_only"], "a step started in another account's training belongs to its owner", failures)
    page.goto(url + "#/evaluation?run=r10")
    page.get_by_test_id("evaluation-form").wait_for()
    acting = page.get_by_test_id("evaluation-form").inner_text()
    page.get_by_test_id("evaluation-dataset").click()
    offered = page.get_by_test_id("dataset-picker").inner_text()
    page.keyboard.press("Escape")
    check(page, "For mira" in acting and "pcb-qa" not in offered and "mira-qa" in offered, "an evaluation is for the owner and offers the owner's data", failures)
    page.goto(url + "#/models")
    unfold(page, "publish-promote")
    page.get_by_test_id("promote-training").select_option(label="writing-helper (mira)")
    page.get_by_test_id("promote-model-form").get_by_test_id("acting-for").wait_for()
    page.get_by_test_id("model-export-training").select_option(label="writing-helper (mira)")
    page.get_by_test_id("model-export-form").get_by_test_id("acting-for").wait_for()
    page.goto(url + "#/datasets")
    row = page.locator("[data-testid=dataset-row]", has_text="mira-qa")
    row.get_by_test_id("dataset-rename").click()
    page.get_by_test_id("dataset-rename-input").fill("mira-qa 2")
    page.get_by_test_id("dataset-rename-save").click()
    page.wait_for_selector("text=mira-qa 2")
    row.get_by_test_id("dataset-delete").click()
    check(page, "You do this for mira" in page.get_by_test_id("confirm").inner_text(), "deleting a dataset names the owner", failures)
    page.get_by_test_id("confirm-cancel").click()
    for width in (780, 400):
        page.set_viewport_size({"width": width, "height": 860})
        for path in ("jobs", "trainings/p3", "datasets", "models", "evaluation"):
            page.goto(f"{url}#/{path}")
            settle(page)
            check(page, no_overflow(page), f"{theme}: {path} with other accounts' research does not scroll sideways at {width} px", failures)
    page.set_viewport_size({"width": 1280, "height": 860})

    # Activity tells who did what for whom. Only admin reads names that are no account.
    page.goto(f"{url}?as=anna#/system/activity?view=accounts")
    events = page.locator("[data-testid=audit-row][data-kind='research.on-behalf']")
    events.first.wait_for()
    told = " | ".join(events.all_inner_texts())
    check(page, "Changed the research of mira" in told and "max" in told and all(done in told for done in ("changed the notes", "repeated a job", "cancelled a job",
          "deleted a job", "started a training step", "renamed a dataset")) and "/api/" not in told and "anna" not in told, f"Activity names the actor, the owner and the change ({told[:200]})", failures)
    page.screenshot(path=str(out / f"{theme}-other-activity.png"))
    everything = api.get(url + "api/me").json()["permissions"]
    api.post(url + "api/accounts", data={"name": "admin", "permissions": everything})
    page.goto(f"{url}?as=admin#/system/activity?view=accounts")
    page.get_by_test_id("audit-row").first.wait_for()
    check(page, "guest" in page.get_by_test_id("audit-table").inner_text() and "unknown name (hidden)" not in page.get_by_test_id("audit-table").inner_text(),
          "admin reads the name of a failed sign-in", failures)
    api.post(url + "api/mock/reset")
    ctx.close()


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
    check(page, page.locator("[data-testid=secret-eye]:not(:disabled)").count() == 0
          and page.locator("[data-testid=secret-remove]:not(:disabled)").count() == 0, "a Viewer cannot show or remove a secret", failures)
    check(page, page.get_by_test_id("project-link").count() == 3 and page.get_by_test_id("training-menu").count() == 0
          and "mira" in names(page, "[data-testid=project-link] [data-testid=owner]"), "a Viewer sees the trainings of every account with their owner, and no menu", failures)
    page.goto(url + "#/trainings/p3")
    page.get_by_test_id("training-owner").wait_for()
    check(page, "Training of mira, read only" in page.get_by_test_id("training-owner").inner_text() and page.get_by_test_id("add-step").count() == 0
          and page.get_by_role("button", name="Delete").count() == 0 and page.get_by_test_id("training-title-input").is_disabled(), "a Viewer cannot change a training", failures)
    page.get_by_test_id("stage-train").click()
    page.get_by_test_id("run-card").first.wait_for()
    check(page, page.get_by_test_id("run-card").get_by_test_id("owner").inner_text() == "mira" and page.get_by_test_id("run-repeat").count() == 0
          and page.get_by_test_id("run-delete").count() == 0, "the steps in it are read only too", failures)
    page.goto(url + "#/jobs")
    page.get_by_test_id("run-row").first.wait_for()
    check(page, page.get_by_test_id("job-delete").count() == 0 and page.get_by_test_id("job-cancel").count() == 0
          and "mira" in names(page, "[data-testid=run-row] [data-testid=owner]"), "a Viewer sees other accounts' jobs with the owner and cannot change them", failures)
    page.get_by_test_id("runs-filter-owner").select_option(label="mira")
    check(page, page.get_by_test_id("run-row").count() == 1 and page.locator("[data-run-id=r10]").count() == 1, "jobs can be filtered by account", failures)
    page.goto(url + "#/jobs/r10")
    owner = page.locator("main").get_by_test_id("owner").first  # the sidebar names owners too
    page.get_by_test_id("run-status").wait_for()
    settle(page)
    check(page, owner.inner_text() == "mira" and page.get_by_test_id("acting-for").count() == 0 and page.get_by_test_id("run-notes-edit").count() == 0
          and page.get_by_test_id("run-repeat").count() == 0, "a job of another account is read only", failures)
    page.goto(url + "#/compare?a=r1&b=r10")
    page.get_by_test_id("compare-finals").wait_for()
    check(page, page.get_by_test_id("load-error").count() == 0, "a Viewer compares trainings of other accounts", failures)
    refused = page.request.patch(url + "api/runs/r10", data={"notes": "x"})
    check(page, refused.status in (403, 404), "notes on a training of another account are refused", failures)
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
    unfold(page, "publish-promote")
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
    check(page, "1 running training (train-sft r2) stays: the next start of Luntu takes it over" in page.get_by_test_id("confirm").inner_text(),
          "stopping Luntu names the trainings that stay", failures)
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
    """System → Exports: export and restore in one dialog, with a pause of Luntu, delete with the trash can (CTL-14)."""
    open_page(page, url, "backups")
    page.get_by_test_id("backups-table").wait_for()
    rows = page.get_by_test_id("backup-row")
    check(page, rows.count() == 4 and "Unreadable" in rows.nth(3).inner_text() and rows.nth(3).get_by_test_id("backup-restore-open").is_disabled()
          and "no launcher" in rows.nth(1).inner_text() and "files" in rows.nth(0).inner_text()
          and "data" in rows.nth(0).inner_text() and "Luntu · loaf 0.10.0 · format 7" in rows.nth(0).inner_text(),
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
    check(page, "by the deployment loaf" in restore.inner_text() and restore.get_by_test_id("restore-part-accounts").is_checked()
          and restore.get_by_test_id("backup-restore-purpose-backup").is_checked() and restore.get_by_test_id("backup-restore-encryption").count() == 0
          and "Everything · 6 parts" in restore.get_by_test_id("backup-restore-summary").inner_text(),
          "the info popup's restore button opens the restore with everything that the export holds", failures)
    check(page, restore.get_by_test_id("restore-part-chats").is_checked() and restore.get_by_test_id("restore-part-tools").is_disabled()
          and "Not in this export" in restore.inner_text() and "adds its models, keeps the others" in restore.inner_text()
          and "Replaces 4 parts" in restore.inner_text(),
          "every part says what the restore does with it, and a missing one that it is not in the export", failures)
    restore.get_by_test_id("backup-restore-purpose-transfer").check()
    summary = restore.get_by_test_id("backup-restore-summary").inner_text()
    check(page, "Transfer · 2 parts" in summary and "loaf import transfer --archive /srv/ferry/exports/20261220-1830_local-ai-ferry --replace" in summary
          and not restore.get_by_test_id("restore-part-accounts").is_checked(), "a purpose chooses the parts of a restore and names its command", failures)
    restore.get_by_test_id("restore-part-only-models").click()
    check(page, "Replaces nothing on this deployment." in restore.get_by_test_id("backup-restore-summary").inner_text(),
          "restoring only chat models replaces nothing", failures)
    restore.get_by_test_id("backup-restore-back").click()
    page.screenshot(path=str(out / f"{theme}-backup-restore-select.png"))
    restore.get_by_test_id("backup-restore-cancel").click()

    # An encrypted export that the saved password does not open asks for its password in the same dialog.
    row = page.locator("[data-backup='20261212-0915_local-ai-ferry']")
    check(page, row.get_by_test_id("backup-encrypted").count() == 1 and page.get_by_test_id("backup-encrypted").count() == 2,
          "the list marks the encrypted exports", failures)
    # A padlock before the name tells whether a saved export password opens it (Issue 35).
    page.locator("[data-testid=backup-lock][data-lock=locked]").wait_for()
    shut, opened = row.get_by_test_id("backup-lock"), page.locator("[data-backup='20261205-0700_local-ai-ferry']").get_by_test_id("backup-lock")
    check(page, page.get_by_test_id("backup-lock").count() == 2 and shut.get_attribute("data-lock") == "locked"
          and shut.locator("[data-icon=lock]").count() == 1 and "No saved export password opens it" in shut.get_attribute("aria-label")
          and opened.get_attribute("data-lock") == "open" and opened.locator("[data-icon=unlock]").count() == 1
          and "former export password of 2026-12-01 opens it" in opened.get_attribute("title"),
          "a closed or an open padlock tells whether a saved export password opens the export", failures)
    lefts = page.locator("[data-testid=backup-row] th .mono").evaluate_all("nodes => nodes.map((n) => Math.round(n.getBoundingClientRect().left))")
    check(page, len(set(lefts)) == 1 and shut.bounding_box()["x"] + shut.bounding_box()["width"] <= lefts[0],
          f"the padlocks stand before the names, which stay aligned: {lefts}", failures)
    page.screenshot(path=str(out / f"{theme}-backup-padlocks.png"))
    # Its info popup asks for the password, too, when Verify needs it.
    row.get_by_test_id("backup-info-open").click()
    info = page.get_by_test_id("backup-info")
    info.wait_for()
    info.get_by_test_id("backup-info-verify").click()
    secret = info.get_by_test_id("backup-unlock-password")
    secret.wait_for()
    waits = info.get_by_test_id("backup-info-verify").is_disabled() and page.get_by_test_id("confirm").count() == 0
    secret.fill("wrong-one")
    info.get_by_test_id("backup-info-verify").click()
    info.get_by_test_id("backup-unlock-error").wait_for()
    check(page, waits and secret.input_value() == "" and page.get_by_test_id("confirm").count() == 0,
          "Verify asks for the password of an export that the saved one does not open", failures)
    page.screenshot(path=str(out / f"{theme}-backup-verify-password.png"))
    info.get_by_test_id("backup-info-done").click()
    row.get_by_test_id("backup-restore-open").click()
    secret = restore.get_by_test_id("backup-unlock-password")
    secret.wait_for()
    check(page, restore.get_by_test_id("backup-restore-go").is_disabled() and restore.get_by_test_id("restore-part-chats").is_enabled()
          and "No saved export password opens it" in restore.inner_text(),
          "the parts of an encrypted export can be chosen before its password is entered", failures)
    secret.fill("wrong-one")
    secret.press("Enter")
    page.get_by_test_id("backup-unlock-error").wait_for()
    check(page, "does not open the export" in page.get_by_test_id("backup-unlock-error").inner_text() and secret.input_value() == ""
          and page.get_by_test_id("confirm").count() == 0, "a wrong export password is named and the field is emptied", failures)
    page.screenshot(path=str(out / f"{theme}-backup-unlock.png"))
    for width in (780, 400):
        page.set_viewport_size({"width": width, "height": 860})
        page.wait_for_timeout(200)
        check(page, page.locator("dialog[open]").evaluate("d => d.scrollWidth <= d.clientWidth"), f"{theme}: the restore does not scroll sideways at {width} px", failures)
    page.set_viewport_size({"width": 1280, "height": 860})
    tests_it = restore.get_by_test_id("backup-unlock-check")
    blocked = tests_it.is_disabled()
    secret.fill("wrong-one")
    tests_it.click()
    page.get_by_test_id("backup-unlock-error").wait_for()
    refused = restore.get_by_test_id("backup-opened").count() == 0
    secret.fill("right-one")
    tests_it.click()
    restore.get_by_test_id("backup-opened").wait_for()
    page.screenshot(path=str(out / f"{theme}-backup-unlocked.png"))
    check(page, blocked and refused and secret.count() == 0 and page.get_by_test_id("confirm").count() == 0,
          "Check password tries the password without restoring", failures)
    restore.get_by_test_id("backup-restore-go").click()
    page.get_by_test_id("confirm").wait_for()
    check(page, "Restore 20261212-0915" in page.get_by_test_id("confirm").inner_text() and restore.get_by_test_id("backup-opened").count() == 1,
          "the right export password goes on to the confirmation", failures)
    page.get_by_test_id("confirm-cancel").click()
    restore.get_by_test_id("backup-restore-cancel").click()
    page.wait_for_timeout(200)
    check(page, page.locator("dialog[open]").count() == 0, "the restore parts selector closes with Cancel", failures)
    page.get_by_test_id("backup-new").click()
    form = page.get_by_test_id("backup-create")
    form.wait_for()
    page.wait_for_function("() => /[0-9] (B|KB|MB|GB|TB)/.test(document.querySelector('[data-testid=backup-create]')?.innerText ?? '')")
    part = lambda key: form.get_by_test_id(f"create-part-{key}")
    only = lambda key: form.get_by_test_id(f"create-part-only-{key}")
    purpose = lambda key: form.get_by_test_id(f"backup-create-purpose-{key}")
    summary = lambda: form.get_by_test_id("backup-create-summary").inner_text()
    check(page, "/srv/ferry/exports" in form.inner_text() and "with the launcher" in form.inner_text()
          and purpose("backup").is_checked() and "Full backup · 19 parts" in summary() and "loaf export backup" in summary()
          and "Holds everything that was made here, except: " in summary() and not part("secrets").is_checked()
          and not part("datasets-sources").is_checked() and part("telemetry").is_disabled(),
          "a new export starts as a full backup of every available part", failures)
    page.screenshot(path=str(out / f"{theme}-backup-create.png"))
    only("docker-images").click()
    check(page, part("image:swift").is_checked() and not part("installers").is_checked() and "loaf export images" in summary(),
          "the Docker images are a section of their own, apart from installers and source", failures)
    purpose("transfer").check()
    check(page, part("models").is_checked() and part("image:swift").is_checked() and part("datasets-hub").is_checked()
          and not part("datasets-own").is_checked()
          and not part("chats").is_checked() and not part("config").is_checked() and "Not a backup" in summary()
          and "Chat keeps running" in summary(), "Transfer takes what was downloaded or built and says what it leaves out", failures)
    purpose("local").check()
    check(page, part("chats").is_checked() and part("accounts").is_checked() and part("projects").is_checked() and not part("secrets").is_checked() and part("models-training").is_checked()
          and part("datasets-own").is_checked() and not part("datasets-hub").is_checked() and not part("models").is_checked()
          and "publish them again" in summary() and "Chat stops" in summary(), "Local data takes what was made here", failures)
    part("terminals").uncheck()
    check(page, not purpose("local").is_checked() and "Own selection" in summary() and part("webui").evaluate("b => b.indeterminate"),
          "changing a part makes it an own selection", failures)
    form.get_by_test_id("backup-create-back").click()
    check(page, purpose("local").is_checked() and part("terminals").is_checked(), "one click goes back to the purpose", failures)
    part("chats").uncheck()
    check(page, not part("terminals").is_checked(), "clearing a part clears the parts that need it", failures)
    only("terminals").click()
    check(page, part("chats").is_checked() and "2 parts" in summary(), "Only checks one part and the part that it needs", failures)
    only("config").click()
    check(page, part("config").is_checked() and "1 part ·" in summary() and "loaf export config" in summary(), "Only settings is one click", failures)
    part("model-store").check()
    check(page, part("models").is_checked() and part("models-research").is_checked() and part("config").is_checked(), "a group checks all its parts", failures)
    part("model-store").uncheck()
    part("image:ollama").check()
    check(page, not part("models").is_checked() and "takes all images or none" in summary(), "a group clears its parts, and single images have no command", failures)
    part("image:ollama").uncheck()
    part("config").uncheck()
    check(page, form.get_by_test_id("backup-create-go").is_disabled() and "Nothing selected" in summary(), "an export needs at least one part", failures)
    only("webui").click()

    # Passwords leave only encrypted.
    part("secrets").check()
    encrypts = form.get_by_test_id("backup-encrypt")
    check(page, encrypts.is_checked() and encrypts.is_disabled() and part("accounts").is_checked() and "--encrypt" in summary(),
          "passwords and secrets encrypt the export", failures)
    page.screenshot(path=str(out / f"{theme}-backup-secrets.png"))
    only("webui").click()
    check(page, not encrypts.is_checked() and encrypts.is_enabled(), "without them the choice is free again", failures)

    # The password is on the same page: the saved one, or one for this export only.
    form.get_by_test_id("backup-encrypt").check()
    check(page, form.get_by_test_id("backup-password-saved").is_checked() and "--encrypt" in summary()
          and form.get_by_test_id("backup-create-go").is_enabled(), "an encrypted export takes the saved password at first", failures)
    form.get_by_test_id("backup-create-go").click()
    page.get_by_test_id("confirm-yes").click()
    note = page.get_by_test_id("export-password")
    note.wait_for()
    if note.get_by_test_id("export-password-unlock").count():
        note.get_by_test_id("export-password-unlock").fill("wrong-one")
        note.get_by_test_id("export-password-show").click()
        note.get_by_test_id("export-password-error").wait_for()
        check(page, note.get_by_test_id("export-password-value").count() == 0, "a wrong Luntu password does not show the export password", failures)
        note.get_by_test_id("export-password-unlock").fill("right-one")
        note.get_by_test_id("export-password-show").click()
    value = note.get_by_test_id("export-password-value")
    value.wait_for()
    page.screenshot(path=str(out / f"{theme}-export-password.png"))
    check(page, len(value.inner_text()) > 8 and "only once" in note.inner_text(), "the saved export password is shown once, to be written down", failures)
    note.get_by_test_id("export-password-done").click()
    check(page, value.count() == 0, "the export password leaves the page with its dialog", failures)
    page.wait_for_function("() => document.querySelectorAll('[data-testid=backup-row]').length === 5", timeout=15000)
    page.get_by_test_id("backup-new").click()
    form.wait_for()
    only("webui").click()
    form.get_by_test_id("backup-encrypt").check()
    form.get_by_test_id("backup-password-own").check()
    first, second = form.get_by_test_id("backup-password"), form.get_by_test_id("backup-password-repeat")
    blocked = form.get_by_test_id("backup-create-go").is_disabled()
    first.fill("too-weak")
    second.fill("too-weak")
    weak = form.get_by_test_id("backup-create-go").is_disabled() and "12 to 256" in form.get_by_test_id("backup-password-note").inner_text()
    first.fill("Entered-Password-1")
    differs = form.get_by_test_id("backup-create-go").is_disabled() and "twice" in form.get_by_test_id("backup-password-note").inner_text()
    second.fill("Entered-Password-1")
    check(page, blocked and weak and differs and form.get_by_test_id("backup-create-go").is_enabled() and "--password-stdin" in summary(),
          "an own password must be strong and entered twice", failures)
    page.screenshot(path=str(out / f"{theme}-backup-password.png"))
    page.get_by_test_id("backup-create-go").click()
    page.get_by_test_id("confirm").wait_for()
    page.screenshot(path=str(out / f"{theme}-backup-create-confirm.png"))
    check(page, "Made here" in page.get_by_test_id("confirm-list").first.inner_text() and "/srv/ferry/exports" in page.get_by_test_id("confirm-facts").inner_text(),
          "the export confirmation lists its contents and where it goes", failures)
    check(page, "loaf does not keep" in page.get_by_test_id("confirm-warning").inner_text() and "Entered-Password-1" not in page.get_by_test_id("confirm").inner_text(),
          "the confirmation says that the entered password encrypts the export", failures)
    page.get_by_test_id("confirm-yes").click()
    page.wait_for_function("() => document.querySelectorAll('[data-testid=backup-row]').length === 6", timeout=15000)
    check(page, page.get_by_test_id("backup-create").count() == 0, "a created backup appears first and the form closes", failures)
    page.get_by_test_id("backup-row").first.get_by_test_id("backup-info-open").click()
    info.get_by_test_id("backup-info-verify").click()
    info.get_by_test_id("backup-unlock-password").fill("Entered-Password-1")
    info.get_by_test_id("backup-info-verify").click()
    page.get_by_test_id("confirm").wait_for()
    check(page, "Verify 2026" in page.get_by_test_id("confirm").inner_text() and info.get_by_test_id("backup-opened").count() == 1,
          "the entered password goes on to verify the export", failures)
    page.get_by_test_id("confirm-cancel").click()
    info.get_by_test_id("backup-info-done").click()
    page.locator("[data-backup='20261212-0915_local-ai-ferry']").get_by_test_id("backup-delete").click()
    page.get_by_test_id("confirm-yes").click()
    page.wait_for_function("() => document.querySelectorAll('[data-testid=backup-row]').length === 5", timeout=15000)
    check(page, page.locator("[data-backup='20261212-0915_local-ai-ferry']").count() == 0 and is_red_trash(page, "backup-delete"),
          "a backup is deleted with its red trash can", failures)
    page.locator("[data-backup='20261220-1830_local-ai-ferry']").get_by_test_id("backup-restore-open").click()
    restore = page.get_by_test_id("backup-restore")
    restore.wait_for()
    check(page, restore.get_by_test_id("restore-part-accounts").is_checked() and restore.get_by_test_id("restore-part-installers").is_disabled(),
          "restoring offers every part that the backup holds, checked", failures)
    page.get_by_test_id("backup-restore-go").click()
    page.get_by_test_id("confirm").wait_for()
    lists = page.get_by_test_id("confirm-list")
    replaces, adds = lists.filter(has_text="Replaces your current data").inner_text(), lists.filter(has_text="Adds").inner_text()
    page.screenshot(path=str(out / f"{theme}-backup-restore-confirm.png"))
    check(page, "Projects and run history" in replaces and "Chat models" not in replaces and "comes back" in replaces
          and "Chat models" in adds and "Accounts" in adds and "stays" in adds
          and not page.get_by_test_id("confirm-yes").evaluate("b => b.classList.contains('danger')"),
          "the restore confirmation lists what it replaces apart from what it adds and uses the normal blue button", failures)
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
    unfold(page, "local-model")
    page.get_by_test_id("local-model-card").wait_for()
    import_button = page.get_by_test_id("local-import-start")
    check(page, import_button.is_disabled()
          and "/srv/ferry/project/data/model-exports" in page.get_by_test_id("local-model-note").inner_text(),
          "System Models shows the local model card and its folders", failures)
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
    check(page, "not yet" in info.get_by_test_id("backup-info-verified").inner_text() and page.get_by_test_id("backup-verified").count() == 0,
          "an export without a check is not marked as verified", failures)
    info.get_by_test_id("backup-info-verify").click()
    page.get_by_test_id("confirm-yes").click()
    page.wait_for_function("() => document.querySelector('[data-testid=backup-info-verified]')?.innerText.includes('undamaged')", timeout=15000)
    page.screenshot(path=str(out / f"{theme}-backup-verified.png"))
    info.get_by_test_id("backup-info-done").click()
    page.wait_for_selector("[data-testid=backup-info]", state="detached")
    mark = rows.nth(0).get_by_test_id("backup-verified")
    check(page, mark.count() == 1 and page.get_by_test_id("backup-verified").count() == 1 and mark.inner_text() == "verified" and "undamaged" in mark.get_attribute("title"),
          "a verified export shows a green field beside its name", failures)
    page.screenshot(path=str(out / f"{theme}-backups-verified.png"))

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


def presets_page(page, url: str, theme: str, out: pathlib.Path, failures: list[str]) -> None:
    """The Presets page: answers give values with reasons and a memory verdict, the expert form changes them, the preset is
    saved and downloaded, a file with a built-in name is refused, a built-in preset is edited as a copy and an own preset
    again, the argument groups start folded with their counts, and a step's Advanced drawer imports the file."""
    page.goto(url + "#/presets")
    table = page.get_by_test_id("presets-values")
    table.wait_for()
    page.get_by_test_id("presets-gpu").select_option("typed")
    page.get_by_test_id("presets-gpu-gib").fill("2")
    page.wait_for_function("document.querySelector('[data-testid=presets-memory]')?.textContent.includes('does not fit')")
    check(page, table.locator("tbody tr").count() >= 5 and table.locator("tbody tr td:nth-child(3)").first.inner_text().strip() != "",
          "the guided mode lists values with a reason and says what does not fit", failures)
    page.get_by_test_id("presets-aim-quick").click()
    page.wait_for_function("document.querySelector('[data-testid=presets-values]')?.textContent.includes('max_steps')")
    page.screenshot(path=str(out / f"{theme}-presets.png"))
    page.get_by_test_id("presets-to-expert").click()
    editor = page.get_by_test_id("presets-editor")
    editor.get_by_role("searchbox").fill("max_length")
    editor.locator("#f-max_length").fill("512")
    editor.locator("#f-max_length").blur()
    page.wait_for_function("document.querySelector('[data-testid=presets-expert-memory]')?.textContent.includes('GiB')")
    page.get_by_test_id("presets-name").fill("browser preset")
    page.get_by_test_id("presets-save-button").click()
    page.get_by_test_id("presets-message").wait_for()
    check(page, page.get_by_test_id("presets-saved-row").filter(has_text="browser preset").count() == 1,
          "the expert mode saves the preset of every training type", failures)
    with page.expect_download() as saved:
        page.get_by_test_id("presets-download").click()
    document = json.loads(pathlib.Path(saved.value.path()).read_text(encoding="utf-8"))
    check(page, saved.value.suggested_filename == "browser-preset.loaf-preset.json" and document["format"] == "loaf-preset"
          and document["commands"]["sft"]["max_length"] == 512, "the preset downloads as a .loaf-preset.json file", failures)
    page.get_by_test_id("presets-file-input").set_input_files(files=[{"name": "dora.loaf-preset.json", "mimeType": "application/json",
                                                                      "buffer": json.dumps({**document, "name": "DoRA"}).encode()}])
    page.get_by_test_id("presets-error").wait_for()
    check(page, "built-in" in page.get_by_test_id("presets-error").inner_text(), "a file with a built-in name is refused", failures)

    # A built-in preset is edited as a copy under a free name; the groups start folded with what they set
    builtin = page.get_by_test_id("presets-builtin-row").filter(has_text="rsLoRA")
    check(page, builtin.count() == 1 and "pt, sft, rlhf" in builtin.inner_text()
          and page.get_by_test_id("presets-builtin-row").filter(has_text="NEFTune").inner_text().count("sft") == 1,
          "the built-in presets are listed with their training types", failures)
    page.set_viewport_size({"width": 420, "height": 860})
    check(page, page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
          and builtin.get_by_test_id("presets-builtin-copy").is_visible(), "the preset lists fit a narrow window", failures)
    page.set_viewport_size({"width": 1280, "height": 860})
    builtin.get_by_test_id("presets-builtin-copy").click()
    page.wait_for_function("document.querySelector('[data-testid=presets-name]')?.value === 'rsLoRA (copy)'")
    check(page, "copy of the built-in preset rsLoRA" in page.get_by_test_id("presets-editing").inner_text()
          and page.get_by_test_id("presets-description").input_value() != "",
          "Edit a copy loads the built-in preset with a free name and its description", failures)
    editor.get_by_role("searchbox").fill("")
    groups = editor.get_by_test_id("schema-group")
    lora = editor.locator("[data-testid=schema-group][data-group=LoRA]")
    lora.wait_for(state="attached")
    folded = lambda: page.evaluate("[...document.querySelectorAll('[data-testid=presets-editor] [data-testid=schema-group]')].every((d) => !d.open)")
    check(page, groups.count() >= 3 and folded() and lora.get_by_test_id("schema-group-set").inner_text() == "2 set"
          and all(page.get_by_test_id(f"presets-tab-{c}").inner_text().endswith("2") for c in ("pt", "sft", "rlhf")),
          "every argument group starts folded and says how many values it sets", failures)
    page.screenshot(path=str(out / f"{theme}-presets-expert.png"))
    editor.get_by_role("searchbox").fill("rslora")
    page.wait_for_function("document.querySelector('[data-testid=presets-editor] [data-group=LoRA]')?.open === true")
    check(page, groups.count() == 1, "a search opens the group that matches", failures)
    editor.get_by_role("searchbox").fill("")
    page.wait_for_function("[...document.querySelectorAll('[data-testid=presets-editor] [data-testid=schema-group]')].every((d) => !d.open)")
    lora.locator("summary").click()
    editor.locator("#f-lora_alpha").fill("12")
    editor.locator("#f-lora_alpha").blur()
    editor.get_by_role("searchbox").fill("lora")
    editor.get_by_role("searchbox").fill("")
    check(page, lora.evaluate("(d) => d.open") and groups.count() >= 3 and editor.locator("details[open]").count() == 1,
          "a group that the user opened stays open after a search", failures)
    page.get_by_test_id("presets-save-button").click()
    page.wait_for_function("document.querySelector('[data-testid=presets-message]')?.textContent.includes('Saved \"rsLoRA (copy)\"')")
    copy = page.get_by_test_id("presets-saved-row").filter(has_text="rsLoRA (copy)")
    check(page, copy.count() == 1 and "pt, sft, rlhf" in copy.inner_text()
          and page.get_by_test_id("presets-builtin-row").filter(has_text="rsLoRA").count() == 1,
          "the copy is saved as an own preset and the built-in stays", failures)

    # An own preset opens with the values of every training type and replaces itself
    page.get_by_test_id("presets-saved-row").filter(has_text="browser preset").get_by_test_id("presets-saved-edit").click()
    page.wait_for_function("document.querySelector('[data-testid=presets-name]')?.value === 'browser preset'")
    editor.get_by_role("searchbox").fill("max_length")
    check(page, "Editing your preset browser preset" in " ".join(page.get_by_test_id("presets-editing").inner_text().split())
          and editor.locator("#f-max_length").input_value() == "512"
          and all(not page.get_by_test_id(f"presets-tab-{c}").inner_text().endswith(" 0") for c in ("pt", "sft", "rlhf")),
          "Edit loads the own preset with its name and the values of every training type", failures)
    editor.locator("#f-max_length").fill("768")
    editor.locator("#f-max_length").blur()
    page.get_by_test_id("presets-save-button").click()
    page.get_by_test_id("confirm").wait_for()
    yes(page)
    page.wait_for_function("document.querySelector('[data-testid=presets-message]')?.textContent.includes('Saved \"browser preset\"')")
    own = page.get_by_test_id("presets-saved-row").filter(has_text="browser preset")
    with page.expect_download() as replaced:
        own.get_by_role("button", name="Download browser preset").click()
    stored = json.loads(pathlib.Path(replaced.value.path()).read_text(encoding="utf-8"))
    check(page, own.count() == 1 and {**stored["shared"], **stored["commands"]["sft"]}["max_length"] == 768,
          "saving the edited preset under its name replaces it", failures)
    page.goto(url + "#/trainings/p1")
    page.get_by_test_id("stage-train").click()
    page.get_by_test_id("add-step").click()
    page.get_by_test_id("recipe-sft-lora").click()
    step = page.get_by_test_id("train-step").last
    step.get_by_test_id("step-advanced").click()
    page.get_by_test_id("preset-file-input").set_input_files(files=[{"name": "browser-preset.loaf-preset.json", "mimeType": "application/json",
                                                                     "buffer": json.dumps(document).encode()}])
    page.get_by_test_id("preset-import-save").wait_for()
    page.get_by_test_id("drawer-done").click()
    check(page, f"({len(document['commands']['sft']) + len(document['shared'])})" in step.get_by_test_id("step-advanced").inner_text(),
          "the Advanced drawer imports the file's values of its training type", failures)


def lotse_backends(page, url: str, theme: str, out: pathlib.Path, failures: list[str]) -> None:
    """The training backend per step (lotse-in-luntu.md, U2): the Lotse panel, its right sidebar and Apply; TRL and the
    engine unavailable with their sentence, then simulated ready, missing; greyed modules, the move back to MS-SWIFT on a
    type change, Train on MS-SWIFT, the keyboard, and no overflow at 1280 and 390 px. U4: the switches in Configuration.
    U3: the backend of a run in its card, detail, repeat and comparison; the Advanced drawer; presets and their files."""
    project = "p1"
    states = lambda **wanted: page.request.post(url + "api/mock/lotse-backends", data=wanted)
    manifest = lambda: page.request.get(url + "api/lotse/manifest").json()
    steps = page.get_by_test_id("train-step")
    panel = page.get_by_test_id("lotse-panel")
    backend = lambda name: panel.locator(f"[data-testid=lotse-backend][data-backend={name}]")

    def add_step(recipe: str) -> None:
        if page.get_by_test_id("recipe-picker").count() == 0:
            page.get_by_test_id("add-step").click()
        page.get_by_test_id(f"recipe-{recipe}").click()
        step = steps.last
        step.get_by_test_id("step-model").select_option("/models/Qwen3-4B")
        if step.get_by_test_id("dataset-chip").count() == 0:
            pick(page, step.get_by_test_id("step-dataset"), "pcb-qa v2")
        step.get_by_test_id("step-plan").wait_for()

    def open_panel(i: int) -> None:
        steps.nth(i).get_by_test_id("step-lotse-change").click()
        panel.wait_for()

    def load(**wanted) -> None:
        states(**wanted)
        page.reload()
        page.get_by_test_id("stage-train").click()
        page.locator("[data-testid=train-step], [data-testid=add-step], [data-testid=recipe-picker]").first.wait_for()
        page.wait_for_timeout(300)

    states(trl="planned", lotse="planned")
    # The drafts are cleared before the navigation: one from another query string reloads the page and would end a script.
    open_page(page, url, "overview")
    page.evaluate(f"localStorage.removeItem('luntu-drafts-{project}'); localStorage.setItem('luntu-lotse-experimental', '1')")
    page.goto(url + f"#/trainings/{project}")
    load(trl="planned", lotse="planned")
    add_step("sft-lora")
    # 1. By default nothing changes on the card; the panel names why TRL and the engine cannot be chosen.
    check(page, steps.first.get_by_test_id("step-lotse-backend").count() == 0
          and steps.first.get_by_test_id("step-lotse-summary").inner_text().strip() == "Plain MS-SWIFT",
          "a default server shows no backend pill on the step card", failures)
    open_panel(0)
    lines = {b: backend(b).get_by_test_id("lotse-backend-line").inner_text() for b in ("trl", "lotse")}
    check(page, all(backend(b).get_by_test_id("lotse-backend-radio").is_disabled() and "does not have this backend yet" in lines[b] for b in lines)
          and backend("swift").get_by_test_id("lotse-backend-radio").is_checked(),
          f"TRL and the engine are disabled with their sentence, MS-SWIFT is chosen ({lines})", failures)
    backend("trl").get_by_test_id("lotse-backend-open").click()
    side = panel.get_by_test_id("lotse-side")
    check(page, side.get_attribute("data-backend") == "trl" and lines["trl"] in side.get_by_test_id("lotse-backend-state").inner_text(),
          "the name of a backend opens it in the right sidebar with the same sentence", failures)
    page.screenshot(path=str(out / f"{theme}-lotse-backends-planned.png"))
    page.keyboard.press("Escape")
    # Every tile says in one line for which model sizes it helps; the sidebar gives the full entry with its source.
    tiles, lines_ = panel.get_by_test_id("lotse-module"), panel.get_by_test_id("lotse-scale")
    m3 = panel.locator("[data-testid=lotse-module][data-module=input-projection]").first
    brief = " ".join(m3.get_by_test_id("lotse-scale").inner_text().split())
    m3.get_by_test_id("lotse-tile-open").click()
    full = side.get_by_test_id("lotse-scale-full")
    check(page, tiles.count() == lines_.count() and "Helps: 1B LoRA" in brief and "tested 0.6B" in brief and "✓" in brief
          and "1B LoRA (Llama-3.2, authors only)" in full.inner_text() and "0.6B LoRA: passes (C1)" in full.inner_text()
          and side.get_by_test_id("lotse-scale-rating").inner_text() == "medium"
          and full.get_by_role("link").get_attribute("href") == "https://arxiv.org/abs/2612.02912",
          f"each tile tells the model sizes it helps at ({brief}); the sidebar gives range, test, rating and source", failures)
    full.scroll_into_view_if_needed()
    page.screenshot(path=str(out / f"{theme}-lotse-scale.png"))
    page.keyboard.press("Escape")
    page.keyboard.press("Escape")
    panel.wait_for(state="detached")

    # 2. Both ready: two steps of one training choose the engine and TRL, without modules; the plans carry them.
    load(trl="ready", lotse="ready")
    add_step("sft-lora")
    asked: list[dict] = []
    page.on("request", lambda r: r.url.endswith("/api/runs/plan") and asked.append((r.post_data_json or {}).get("lotse") or {}))
    check(page, steps.first.get_by_test_id("step-lotse-backend").inner_text().strip() == "MS-SWIFT",
          "with another backend ready, the card names MS-SWIFT", failures)
    for i, name in ((0, "lotse"), (1, "trl")):
        open_panel(i)
        backend(name).get_by_test_id("lotse-backend-radio").check()
        panel.get_by_test_id("lotse-apply").click()
        panel.wait_for(state="detached")
    page.wait_for_timeout(900)
    check(page, {a.get("backend") for a in asked} >= {"lotse", "trl"} and all(not a.get("modules") for a in asked if a.get("backend")),
          f"the plan requests carry the backends, also without modules ({asked[-3:]})", failures)
    load(trl="ready", lotse="ready")
    pills = [steps.nth(i).get_by_test_id("step-lotse-backend").inner_text().strip() for i in (0, 1)]
    check(page, pills == ["Lotse engine", "TRL"] and steps.first.get_by_test_id("step-lotse-summary").inner_text().strip() == "No modules",
          f"a reload keeps each step's backend ({pills})", failures)

    # 3. The engine greys exactly the modules that it lacks, switches them off by name, and MS-SWIFT brings them back.
    data = manifest()
    open_panel(0)
    backend("swift").get_by_test_id("lotse-backend-radio").check()
    for module in ("lean-loss", "input-projection"):
        panel.get_by_test_id(f"lotse-switch-{module}").first.check()
    backend("lotse").get_by_test_id("lotse-backend-radio").check()
    shown = {t.get_attribute("data-module") for t in panel.get_by_test_id("lotse-module").all()}
    greyed = {t.get_attribute("data-module") for t in panel.locator("[data-testid=lotse-module].off").all()}
    fits = lambda m: "sft" in m["commands"] and "lora" in m["methods"]
    expected = {m["id"] for m in data["modules"] if m["id"] in shown and ("lotse" in m.get("lacks", {}) or not fits(m))}
    notice = panel.get_by_test_id("lotse-panel-notice").inner_text()
    check(page, greyed == expected and "Not on Lotse engine" in panel.locator("[data-module=lean-loss] .sub").first.inner_text(),
          f"the engine greys exactly the modules that it lacks or that do not fit ({sorted(greyed ^ expected)})", failures)
    check(page, "Lean cross-entropy" in notice, f"the switched-off module is named ({notice})", failures)
    check(page, [w.inner_text() for w in panel.get_by_test_id("lotse-stage-where").all()].count("on Lotse engine") == 1,
          "each stage says where it runs, the loop on the chosen backend", failures)
    page.screenshot(path=str(out / f"{theme}-lotse-backends-engine.png"))
    backend("swift").get_by_test_id("lotse-backend-radio").check()
    check(page, panel.get_by_test_id("lotse-switch-lean-loss").first.is_checked() and panel.get_by_test_id("lotse-switch-input-projection").first.is_checked(),
          "choosing MS-SWIFT again switches the module back on", failures)
    backend("lotse").get_by_test_id("lotse-backend-radio").check()
    panel.get_by_test_id("lotse-apply").click()
    panel.wait_for(state="detached")

    # 4. Full training: the engine trains LoRA only, so the step goes back to MS-SWIFT, announced in the picker and the card.
    steps.first.get_by_test_id("step-retype").click()
    moves = page.get_by_test_id("recipe-sft-full").get_by_test_id("recipe-moves")
    check(page, moves.count() == 1 and "back to MS-SWIFT" in moves.inner_text(), "the recipe picker announces the move back to MS-SWIFT", failures)
    page.get_by_test_id("recipe-sft-full").click()
    removed = steps.first.get_by_test_id("step-lotse-removed")
    removed.wait_for()
    check(page, "back to MS-SWIFT" in removed.inner_text() and "LoRA only" in removed.inner_text()
          and steps.first.get_by_test_id("step-lotse-backend").inner_text().strip() == "MS-SWIFT",
          f"a full-training step returns to MS-SWIFT with the notice ({removed.inner_text()})", failures)

    # 5. A backend that becomes missing stays chosen and blocks Start; Train on MS-SWIFT is the user's own click.
    load(trl="missing", lotse="ready")
    second = steps.nth(1)
    second.get_by_test_id("step-lotse-unavailable").wait_for()
    page.wait_for_timeout(700)
    check(page, "image is not built" in second.get_by_test_id("step-lotse-unavailable").inner_text()
          and second.get_by_test_id("step-start").is_disabled()
          and second.get_by_test_id("step-lotse-backend").inner_text().strip() == "TRL: not available",
          "a missing backend stays chosen, names why and blocks Start", failures)
    page.screenshot(path=str(out / f"{theme}-lotse-backends-missing.png"))
    second.get_by_test_id("step-lotse-plain").click()
    page.wait_for_function("() => !document.querySelectorAll('[data-testid=train-step]')[1].querySelector('[data-testid=step-start]').disabled")
    check(page, second.get_by_test_id("step-lotse-unavailable").count() == 0, "Train on MS-SWIFT clears the problem", failures)

    # 6. By keyboard alone: choose a backend, open and close its details with the focus returning, Apply.
    second.get_by_test_id("step-lotse-change").focus()
    page.keyboard.press("Enter")
    panel.wait_for()
    backend("swift").get_by_test_id("lotse-backend-radio").focus()
    page.keyboard.press("ArrowRight")  # TRL is missing, so its disabled radio is skipped
    check(page, backend("lotse").get_by_test_id("lotse-backend-radio").is_checked(), "the arrow keys choose the next available backend", failures)
    page.keyboard.press("Tab")
    page.keyboard.press("Enter")
    focused = lambda: page.evaluate("document.activeElement?.id || document.activeElement?.dataset.backend || ''")
    check(page, focused() == "lotse-side-title" and panel.get_by_test_id("lotse-side").get_attribute("data-backend") == "lotse",
          "Enter on the name opens the details and moves the focus to them", failures)
    page.keyboard.press("Escape")
    page.wait_for_timeout(100)
    check(page, panel.is_visible() and panel.get_by_test_id("lotse-side").count() == 0 and focused() == "lotse",
          "Escape closes the details and returns the focus to the backend's name", failures)
    panel.get_by_test_id("lotse-apply").focus()
    page.keyboard.press("Enter")
    panel.wait_for(state="detached")
    check(page, second.get_by_test_id("step-lotse-backend").inner_text().strip() == "Lotse engine", "Apply by keyboard keeps the chosen backend", failures)

    # 7. No overflow at 1280 px with the sidebar open, nor at 390 px; the card keeps at most five settings.
    dialog_fits = lambda: page.evaluate("() => { const d = document.querySelector('dialog[open]'); return !!d && d.scrollWidth <= d.clientWidth + 1 && d.getBoundingClientRect().right <= innerWidth; }")
    open_panel(1)
    backend("lotse").get_by_test_id("lotse-backend-open").click()
    check(page, dialog_fits() and no_overflow(page), "at 1280 px the panel with its sidebar fits", failures)
    page.screenshot(path=str(out / f"{theme}-lotse-backends-side.png"))
    page.keyboard.press("Escape")
    page.keyboard.press("Escape")
    page.set_viewport_size({"width": 390, "height": 844})
    open_panel(1)
    page.wait_for_timeout(300)
    check(page, dialog_fits() and no_overflow(page), "at 390 px the panel fits", failures)
    page.screenshot(path=str(out / f"{theme}-lotse-backends-narrow.png"))
    page.keyboard.press("Escape")
    check(page, all(steps.nth(i).locator(".fields > .fld").count() <= 5 for i in (0, 1)), "the step card still has at most five settings", failures)
    page.set_viewport_size({"width": 1280, "height": 860})
    page.evaluate(f"localStorage.removeItem('luntu-drafts-{project}'); localStorage.removeItem('luntu-lotse-experimental')")
    states(trl="planned", lotse="planned")

    # 8. Configuration (U4): the backends' switches stand under Lotse, show their state's sentence, and grey out while
    # Lotse is off.
    open_page(page, url, "config")
    page.get_by_test_id("section-general").click()
    page.get_by_test_id("settings").wait_for()
    rows = {key: page.locator(f"[data-key='luntu.{key}']") for key in ("lotse", "lotse_trl", "lotse_engine", "lotse_vllm")}
    check(page, all(r.count() == 1 for r in rows.values()) and "does not have this backend yet" in rows["lotse_trl"].inner_text(),
          "Configuration lists the backends' switches with their sentence", failures)
    rows["lotse"].get_by_role("button", name="Off", exact=True).click()
    check(page, all("greyed" in (rows[k].get_attribute("class") or "") for k in ("lotse_trl", "lotse_engine", "lotse_vllm")),
          "the backends' switches are greyed while Lotse is off", failures)
    page.screenshot(path=str(out / f"{theme}-lotse-backends-config.png"))
    page.get_by_test_id("discard").click()

    # 9. Showing (U3): a plain TRL run names its backend in its card, detail, comparison and repeat; the Advanced drawer
    # marks what TRL does not take; a preset keeps its backend, and one without leaves the step's backend alone.
    states(trl="ready", lotse="ready")
    trl = {"modules": {}, "reference": None, "backend": "trl"}
    started = page.request.post(url + "api/runs", data={"project": project, "recipe": "sft-lora", "model": "/models/Qwen3-4B",
                                                        "datasets": ["d2"], "overrides": {}, "lotse": trl})
    run = started.json().get("id")
    page.request.post(f"{url}api/runs/{run}/mock-finish", data={"status": "succeeded"})
    page.goto(url + f"#/jobs/{run}")
    page.get_by_test_id("run-lotse").wait_for()
    check(page, page.get_by_test_id("run-lotse-fact").inner_text().strip() == "TRL"
          and page.get_by_test_id("run-lotse-backend").inner_text().strip().startswith("TRL "),
          f"a plain TRL run names its backend with its version ({page.get_by_test_id('run-lotse-backend').inner_text()!r})", failures)
    page.get_by_test_id("run-repeat").click()
    page.get_by_test_id("confirm").wait_for()
    check(page, "Trained by" in page.get_by_test_id("confirm").inner_text() and "TRL" in page.get_by_test_id("confirm").inner_text(),
          "Train again names the backend among its facts", failures)
    page.keyboard.press("Escape")
    page.wait_for_selector("[data-testid=confirm]", state="detached")
    page.goto(url + f"#/compare?a=r1&b={run}")
    page.get_by_test_id("compare-arguments").wait_for()
    row = page.get_by_test_id("compare-backend")
    check(page, row.count() == 1 and "MS-SWIFT" in row.inner_text() and "TRL" in row.inner_text()
          and "not directly comparable" in page.get_by_test_id("compare-backend-differs").inner_text(),
          "the comparison has a Trained by row and says that losses of two backends do not compare", failures)
    page.screenshot(path=str(out / f"{theme}-lotse-backends-compare.png"))
    page.evaluate(f"localStorage.removeItem('luntu-drafts-{project}')")
    page.goto(url + f"#/trainings/{project}")
    load(trl="ready", lotse="ready")
    card = page.locator(f"[data-testid=run-card]:has(a[href='#/jobs/{run}'])")
    check(page, card.get_by_test_id("run-lotse-pill").inner_text().strip() == "TRL", "the run card names the backend of a plain TRL run", failures)
    swift_pill = page.locator("[data-testid=run-card]:has(a[href='#/jobs/r1'])").get_by_test_id("run-lotse-pill").inner_text().strip()
    check(page, re.fullmatch(r"Lotse \d+", swift_pill) is not None, f"a run on MS-SWIFT names only its modules ({swift_pill!r})", failures)
    page.request.post(url + "api/presets", data={"command": "sft", "name": "walk-plain", "overrides": {"max_length": 1024}})
    page.request.post(url + "api/presets", data={"command": "sft", "name": "walk-trl", "overrides": {}, "lotse": trl})
    load(trl="ready", lotse="ready")
    add_step("sft-lora")
    open_panel(0)
    backend("trl").get_by_test_id("lotse-backend-radio").check()
    panel.get_by_test_id("lotse-apply").click()
    panel.wait_for(state="detached")
    steps.first.get_by_test_id("step-preset").select_option("walk-plain")
    page.wait_for_timeout(400)
    check(page, steps.first.get_by_test_id("step-lotse-backend").inner_text().strip() == "TRL",
          "a preset without a backend leaves the step's backend alone", failures)
    steps.first.get_by_test_id("step-advanced").click()
    drawer = page.locator("dialog[open]")
    drawer.get_by_test_id("schema-group").first.wait_for()
    check(page, drawer.get_by_test_id("schema-not-on").count() > 0 and "not on TRL" in drawer.get_by_test_id("schema-not-on").first.inner_text(),
          "the Advanced drawer marks the arguments that TRL does not take", failures)
    check(page, "backend TRL" in drawer.get_by_test_id("preset-lotse-note").inner_text(), "a preset saved from the step keeps its backend", failures)
    page.screenshot(path=str(out / f"{theme}-lotse-backends-drawer.png"))
    page.keyboard.press("Escape")
    document = page.request.get(url + "api/presets/file?name=walk-trl").json()
    check(page, document.get("lotse", {}).get("sft", {}).get("backend") == "trl", "a preset file keeps its backend", failures)
    refused = page.request.post(url + "api/presets/import", data={"file": {**document, "name": "walk-other", "lotse": {"sft": {"modules": {}, "backend": "deepspeed"}}}})
    check(page, refused.status == 400 and "no training backend deepspeed" in refused.json().get("error", ""),
          "a preset file with an unknown backend is refused", failures)
    page.goto(url + "#/presets")
    pill = page.locator("[data-testid=presets-lotse-backend][data-backend=trl]")
    pill.first.wait_for()
    states(trl="planned", lotse="planned")
    page.reload()
    pill.first.wait_for()
    check(page, "not available" in pill.first.inner_text(), "a preset on a backend that this server lacks is marked", failures)
    page.request.delete(f"{url}api/runs/{run}")
    for name in ("walk-plain", "walk-trl"):
        page.request.delete(f"{url}api/presets?command=sft&name={name}")

    # 10. No module of this Lotse generates text: the vLLM switch says so.
    states(trl="planned", lotse="planned")
    open_page(page, url, "config")
    page.get_by_test_id("section-general").click()
    check(page, "No current module uses it." in page.locator("[data-key='luntu.lotse_vllm']").inner_text(), "the vLLM switch says that no current module uses it", failures)
    page.evaluate(f"localStorage.removeItem('luntu-drafts-{project}'); localStorage.removeItem('luntu-lotse-experimental')")


def hub_downloads(page, url: str, theme: str, out: pathlib.Path, failures: list[str]) -> None:
    """The Hugging Face fields of System > Models and Datasets: a pasted link is read, suggestions show their sizes and are
    chosen with the keyboard, and a downloaded dataset is deleted as a whole after a question, by a command of the
    command guard that Activity lists."""
    def suggestions(field: str, text: str):
        box = page.get_by_test_id(field)
        box.fill("")
        box.press_sequentially(text, delay=15)
        listbox = page.get_by_test_id(f"{field}-suggestions")
        listbox.wait_for()
        return box, listbox

    open_page(page, url, "models")
    box, listbox = suggestions("model-repo", "qwen")
    check(page, "4.2B params" in listbox.inner_text() and listbox.get_by_role("option").count() == 1
          and box.get_attribute("aria-expanded") == "true", "a chat model suggestion shows its parameters", failures)
    box.press("ArrowDown")
    box.press("Enter")
    check(page, box.input_value() == "ggml-org/Qwen3.5-4B-GGUF" and page.get_by_test_id("model-repo-suggestions").count() == 0,
          "Arrow down and Enter choose a model suggestion", failures)
    page.get_by_test_id("model-kind").nth(1).click()
    box, listbox = suggestions("model-repo", "qwen3.5")
    check(page, "4.2B params · 8.42 GB" in listbox.inner_text(), "a research model suggestion shows parameters and size", failures)
    page.screenshot(path=str(out / f"{theme}-model-suggestions.png"))
    box.press("Escape")
    check(page, page.get_by_test_id("model-repo-suggestions").count() == 0, "Escape closes the suggestions", failures)
    box.fill("https://huggingface.co/Qwen/Qwen3.5-4B/tree/v2/config.json?x=1")
    canonical = page.get_by_test_id("model-canonical")
    canonical.wait_for()
    check(page, "hf.co/Qwen/Qwen3.5-4B at v2" in canonical.inner_text() and page.get_by_test_id("model-download").is_enabled(),
          "the model field reads a full link with its revision", failures)

    page.goto(url + "#/datasets")
    page.get_by_test_id("add-download").click()
    box, listbox = suggestions("dataset-repo", "alpaca")
    sizes = listbox.get_by_test_id("suggestion-size")
    check(page, listbox.get_by_role("option").count() == 3 and sizes.count() == 2 and "10K–100K rows · 24" in sizes.first.inner_text(),
          "dataset suggestions show rows and size, and nothing when Hugging Face knows neither", failures)
    page.screenshot(path=str(out / f"{theme}-dataset-suggestions.png"))
    box.press("ArrowDown")
    box.press("ArrowDown")
    check(page, listbox.get_by_role("option").nth(1).get_attribute("aria-selected") == "true", "Arrow down moves through the suggestions", failures)
    box.press("Enter")
    check(page, box.input_value() == "yahma/alpaca-cleaned", "Enter chooses the dataset suggestion", failures)
    box.fill("https://huggingface.co/datasets/tatsu-lab/alpaca/tree/main/data?row=1")
    canonical = page.get_by_test_id("dataset-canonical")
    canonical.wait_for()
    check(page, "huggingface.co/datasets/tatsu-lab/alpaca at main" in canonical.inner_text(), "the dataset field reads a full link", failures)
    with page.expect_request(lambda r: r.url.endswith("/api/downloads") and r.method == "POST") as sent:
        page.get_by_role("button", name="Download", exact=True).click()
    check(page, sent.value.post_data_json == {"kind": "dataset", "repository": "tatsu-lab/alpaca", "revision": "main"},
          "a link downloads owner/name at its revision", failures)
    page.reload()
    rows = page.get_by_test_id("dataset-collection").filter(has_text="tatsu-lab/alpaca")
    rows.first.wait_for()
    check(page, rows.count() == 1 and "2 datasets" in rows.inner_text() and "read-only" not in rows.inner_text(), "the downloaded files are one line without a read-only mark", failures)
    rows.get_by_test_id("collection-toggle").click()
    inside = names(page, "[data-testid=dataset-row].inside")
    check(page, [t.split()[0] for t in inside] == ["train", "test"] and page.locator(".inside [data-testid=dataset-delete]").count() == 0, f"it unfolds to its files by their short names (got {inside})", failures)
    rows.get_by_test_id("collection-delete").click()
    question = page.get_by_test_id("confirm")
    question.wait_for()
    check(page, "tatsu-lab--alpaca" in question.inner_text() and "2 dataset files" in question.inner_text(),
          "deleting a download asks first and names all its files", failures)
    yes(page)
    page.wait_for_function("() => !document.querySelector('main')?.innerText.includes('tatsu-lab/alpaca')")
    check(page, rows.count() == 0,
          "the whole download is gone", failures)
    open_page(page, url, "activity")
    page.wait_for_function("() => document.querySelector('main')?.innerText.includes('Delete the download tatsu-lab--alpaca')")
    check(page, "dataset.delete tatsu-lab--alpaca" in page.locator("main").inner_text() or
          page.get_by_text("Delete the download tatsu-lab--alpaca").count() >= 1,
          "Activity lists the delete of the download, run by the command guard", failures)
    page.goto(url + "#/datasets")
    page.get_by_test_id("files-table").wait_for()
    host = page.get_by_test_id("host-read-only")
    check(page, host.count() == 0 or "mounts read-only" in (host.first.get_attribute("title") or ""),
          "a raw file of the host folder says why it is read-only", failures)


STEP_FLOW = ["step.batch", "step.forward", "step.loss", "step.backward", "step.gradient", "step.optimizer", "step.end"]


def architecture(page, url: str, theme: str, out: pathlib.Path, failures: list[str]) -> None:
    """About > Architecture: the maths of one training in four bands, four detail levels (an engineering analogy among
    them), a drawer per node that the keyboard opens and closes, the Lotse modules laid over the flow with their tested
    combinations, the state in the link, and one column on a phone."""
    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(url + "#/system/overview")
    page.wait_for_selector("main h1")
    if page.get_by_test_id("side-about").get_attribute("aria-expanded") == "false":
        page.get_by_test_id("side-about").click()
    page.get_by_test_id("side-architecture").click()
    page.get_by_test_id("maths-flow").wait_for()
    settle(page, 300)
    node = lambda id: page.locator(f"[data-testid=mf-node][data-node='{id}']")
    head = lambda id: node(id).locator("button.head")
    chip = lambda id: page.locator(f"[data-testid=mf-chip][data-module='{id}']")
    drawer = lambda id: page.locator(f"[data-testid=mf-drawer][data-node='{id}']")
    focused = lambda: page.evaluate("document.activeElement?.id")
    check(page, page.title() == "Architecture · Luntu" and "/about/architecture" in page.url
          and page.get_by_test_id("side-architecture").get_attribute("class").count("on") == 1,
          "Sidebar > About > Architecture opens the page, its tab says Architecture · Luntu", failures)
    bands = page.get_by_test_id("mf-band")
    step = page.locator("[data-testid=mf-band][data-band=band-step] [data-testid=mf-node]")
    order = step.evaluate_all("(all) => all.map((x) => x.dataset.node)")
    check(page, page.get_by_test_id("mf-node").count() == 18 and bands.count() == 4 and order == STEP_FLOW
          and page.locator("[data-band=band-step] [data-testid=mf-loop]").count() == 1,
          f"18 nodes in 4 bands; the step band holds its 7 nodes in flow order and the loop ({order})", failures)

    # The levels: Flow fits the window whole, Maths down to the end of the evaluation.
    page.locator("[data-testid=mf-level] [data-level=flow]").click()
    settle(page, 150)
    bottom = lambda sel: page.evaluate(f"document.querySelector({sel!r}).getBoundingClientRect().bottom")
    flow_bottom = bottom("[data-testid=mf-diagram]")
    check(page, flow_bottom <= 800 and not page.locator("[data-testid=mf-node] .f").count(),
          f"Flow: titles only, the whole flow fits 1280 x 800 (ends at {flow_bottom:.0f} px)", failures)
    page.screenshot(path=str(out / f"{theme}-architecture-flow.png"))
    page.locator("[data-testid=mf-level] [data-level=maths]").click()
    settle(page, 150)
    maths_bottom = bottom("[data-band=band-eval]")
    check(page, maths_bottom <= 800 and page.locator("[data-testid=mf-node] .f").count() == 18 and no_overflow(page),
          f"Maths: the formulas, the evaluation band whole at 1280 x 800 (ends at {maths_bottom:.0f} px), nothing wider than the window", failures)
    page.screenshot(path=str(out / f"{theme}-architecture-overview.png"))
    height = page.evaluate("document.querySelector('main').scrollHeight")
    page.set_viewport_size({"width": 1280, "height": height})
    settle(page, 150)
    page.screenshot(path=str(out / f"{theme}-architecture-overview-full.png"))
    page.set_viewport_size({"width": 1280, "height": 800})

    # A drawer by the keyboard: Enter opens it, its links focus other nodes, Escape closes it and gives the focus back.
    head("step.loss").focus()
    page.keyboard.press("Enter")
    loss = drawer("step.loss")
    loss.wait_for()
    text = loss.inner_text()
    check(page, head("step.loss").get_attribute("aria-expanded") == "true" and "cross-entropy" in text
          and "Reads ←" in text and "Feeds →" in text and loss.locator("[data-testid=mf-goto]").count() >= 3,
          "Enter on Loss opens its drawer with the details and the Reads and Feeds links", failures)
    check(page, node("step.forward").evaluate("(x) => x.classList.contains('related')"),
          "while the drawer is open, the nodes Loss reads from are outlined", failures)
    page.screenshot(path=str(out / f"{theme}-architecture-expanded.png"))
    loss.locator("[data-testid=mf-goto][data-node='step.backward']").click()
    settle(page, 200)
    check(page, focused() == "mf-h-step-backward", f"Feeds > Backward pass focuses Backward pass ({focused()})", failures)
    loss.locator("[data-testid=mf-goto]").first.focus()
    page.keyboard.press("Escape")
    settle(page, 100)
    check(page, loss.count() == 0 and head("step.loss").get_attribute("aria-expanded") == "false" and focused() == "mf-h-step-loss",
          f"Escape in the drawer closes it and the focus returns to Loss ({focused()})", failures)

    # The module overlay: M3 changes two nodes, brings M0 along and puts its results on the evaluation.
    chip("input-projection").click()
    settle(page, 150)
    status = page.get_by_test_id("mf-status").inner_text()
    changed = page.locator("[data-testid=mf-node][data-changed]").evaluate_all("(all) => all.map((x) => x.dataset.node)")
    gate = node("eval.gate").inner_text()
    check(page, chip("input-projection").get_attribute("aria-pressed") == "true"
          and chip("statistics").get_attribute("aria-pressed") == "false" and "auto" in chip("statistics").inner_text(),
          "chip M3 is pressed; M0 is on as auto, not pressed", failures)
    check(page, {"pre.adapter", "step.optimizer"} <= set(changed) and "A₀ ← A₀·(I − Q Qᵀ)" in node("pre.adapter").inner_text()
          and "M3" in node("step.optimizer").inner_text() and "+0.82" in gate and "M3" in gate,
          f"LoRA start and Optimizer show M3 and its formula; the evaluation shows M3's results ({changed})", failures)
    check(page, "Protected input directions changes" in status and "evaluation" in status,
          f"the live region names the change: {status[:110]}", failures)
    check(page, "only" not in node("before.statistics").inner_text() and node("before.statistics").get_attribute("data-changed") == "true",
          "with M0 on, Reference statistics takes its full style", failures)
    chip("curvature-init").click()
    settle(page, 150)
    combo = page.get_by_test_id("mf-combination")
    check(page, combo.count() == 1 and combo.get_attribute("data-verdict") == "kept" and "kept" in combo.inner_text(),
          "M3 + M11 shows the C2 combination: kept", failures)
    head("step.optimizer").click()
    drawer("step.optimizer").wait_for()
    first = drawer("step.optimizer").locator("[data-testid=mf-drawer-change]").first.get_attribute("data-module")
    check(page, first == "input-projection", f"the drawer lists the chosen module's change first ({first})", failures)
    page.set_viewport_size({"width": 1280, "height": 1180})
    page.locator("main").evaluate("(m) => m.scrollTo(0, 0)")
    settle(page, 150)
    page.screenshot(path=str(out / f"{theme}-architecture-overlay.png"))
    page.set_viewport_size({"width": 1280, "height": 800})
    head("step.optimizer").click()
    chip("curvature-init").click()
    chip("fisher-pullback").click()
    settle(page, 150)
    worse = combo.locator("strong")
    warn = page.evaluate("""() => { const p = document.createElement('span'); p.style.color = 'var(--warn)'; document.body.append(p);
        const c = getComputedStyle(p).color; p.remove(); return c; }""")
    check(page, combo.count() == 1 and combo.get_attribute("data-verdict") == "worse" and worse.evaluate("(x) => getComputedStyle(x).color") == warn,
          "M3 + M5 shows the combination as worse, in the warning tone", failures)

    # Details opens every drawer, Maths closes them; the link keeps the state over a reload.
    page.locator("[data-testid=mf-level] [data-level=details]").click()
    settle(page, 200)
    all_open = page.get_by_test_id("mf-drawer").count()
    page.locator("[data-testid=mf-level] [data-level=maths]").click()
    settle(page, 150)
    check(page, all_open == 18 and page.get_by_test_id("mf-drawer").count() == 0, f"Details opens all 18 drawers ({all_open}), Maths closes them", failures)
    sizes = page.get_by_test_id("mf-scale")
    check(page, sizes.count() == 9 and "helps 405M–9.6B, full training" in page.locator("[data-testid=mf-row][data-module=replay]").inner_text()
          and "Helps:" in (chip("input-projection").get_attribute("title") or ""),
          "the results table and the chips tell for which model sizes each module helps", failures)

    # The Analogy level tells the training as software engineering: an intro, the phases, every step, the modules.
    levels = page.locator("[data-testid=mf-level] button").all_inner_texts()
    maths_notice = combo.inner_text()
    page.locator("[data-testid=mf-level] [data-level=analogy]").click()
    settle(page, 150)
    told = lambda testid: page.get_by_test_id(testid).count()
    check(page, levels == ["Flow", "Analogy", "Maths", "Details"] and told("mf-intro") == 1 and told("mf-phase-analogy") == 5
          and page.locator("[data-testid=mf-node] .an").count() == 18 and page.locator("[data-testid=mf-node] .f").count() == 0
          and "z=analogy" in page.evaluate("location.hash"),
          f"Analogy, between Flow and Maths ({levels}): an intro, the 5 phases and all 18 steps in plain words, no formula", failures)
    check(page, "M3" in node("pre.adapter").locator("[data-testid=mf-module-analogy]").inner_text()
          and told("mf-row-analogy") == 9 and combo.inner_text() != maths_notice,
          "the chosen modules tell their analogy on the steps they change, in the table and in the combination notice", failures)
    page.screenshot(path=str(out / f"{theme}-architecture-analogy.png"))
    chip("fisher-pullback").click()
    head("pre.adapter").click()
    page.set_viewport_size({"width": 1280, "height": 1180})
    page.locator("main").evaluate("(m) => m.scrollTo(0, 0)")
    settle(page, 150)
    first_analogy = drawer("pre.adapter").evaluate("""(d) => { const a = d.querySelector('[data-testid=mf-drawer-analogy]'), f = d.querySelector('.formula');
        return !!a && !!(a.compareDocumentPosition(f) & Node.DOCUMENT_POSITION_FOLLOWING); }""")
    check(page, first_analogy, "a drawer tells the analogy above the formula", failures)
    page.screenshot(path=str(out / f"{theme}-architecture-analogy-overlay.png"))
    page.set_viewport_size({"width": 1280, "height": 800})
    page.locator("[data-testid=mf-level] [data-level=details]").click()
    settle(page, 200)
    check(page, page.get_by_test_id("mf-drawer-analogy").count() == 18, "Details: every drawer has its analogy above the formula", failures)
    page.locator("[data-testid=mf-level] [data-level=maths]").click()
    chip("fisher-pullback").click()
    settle(page, 150)
    chip("fisher-pullback").click()
    chip("curvature-init").click()
    head("step.loss").click()
    settle(page, 150)
    link = page.evaluate("location.hash")
    page.reload()
    page.get_by_test_id("maths-flow").wait_for()
    settle(page, 300)
    pressed = page.locator("[data-testid=mf-chip][aria-pressed=true]").evaluate_all("(all) => all.map((x) => x.dataset.module)")
    check(page, "m=input-projection,curvature-init" in link and "open=step.loss" in link and sorted(pressed) == ["curvature-init", "input-projection"]
          and drawer("step.loss").count() == 1 and page.evaluate("location.hash") == link,
          f"the hash query keeps level, modules and drawers over a reload ({link})", failures)

    # The theme: the module-only node is dashed, the accent stays readable on the cards.
    page.goto(url + "?as=anna#/about/architecture")  # another query: a fresh load
    page.get_by_test_id("maths-flow").wait_for()
    look = page.evaluate("""() => {
        const lum = (c) => { const [r, g, b] = c.match(/[\\d.]+/g).slice(0, 3).map((v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; });
            return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
        const n = document.querySelector('[data-node="before.statistics"]'), card = document.querySelector('[data-node="step.loss"]');
        const p = document.createElement('span'); p.style.color = 'var(--accent)'; document.body.append(p);
        const a = lum(getComputedStyle(p).color), b = lum(getComputedStyle(card).backgroundColor); p.remove();
        return { dashed: getComputedStyle(n).borderTopStyle, bg: getComputedStyle(document.body).backgroundColor,
                 contrast: (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05) };
    }""")
    dark = look["bg"] != "rgb(255, 255, 255)"
    check(page, look["dashed"] == "dashed" and dark == (theme == "dark") and look["contrast"] >= 3,
          f"{theme}: the background follows the theme, the accent is readable ({look['contrast']:.1f}:1), Reference statistics is dashed", failures)

    # A phone: one column, each drawer under its node, nothing wider than the window.
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(url + "#/about/architecture?open=step.batch")  # another query again
    page.get_by_test_id("maths-flow").wait_for()
    settle(page, 300)
    lefts = set(page.get_by_test_id("mf-node").evaluate_all("(all) => all.map((x) => Math.round(x.getBoundingClientRect().left))"))
    under = drawer("step.batch").evaluate("""(d) => { const n = d.previousElementSibling, a = n.getBoundingClientRect(), b = d.getBoundingClientRect();
        return n.dataset.node === 'step.batch' && b.top >= a.bottom && b.top - a.bottom < 30; }""")
    check(page, len(lefts) == 1 and under and no_overflow(page), f"390 px: one column ({lefts}), the drawer right under Batch, no sideways scrolling", failures)
    node("step.batch").evaluate("(n) => n.scrollIntoView({ block: 'start' })")
    page.locator("main").evaluate("(m) => m.scrollBy(0, -110)")
    page.screenshot(path=str(out / f"{theme}-architecture-narrow.png"))
    page.goto(url + "?as=anna#/about/architecture?z=analogy&open=step.loss")  # another query: a fresh load
    page.get_by_test_id("maths-flow").wait_for()
    settle(page, 300)
    pressed = page.locator("[data-testid=mf-level] [aria-pressed=true]").get_attribute("data-level")
    check(page, pressed == "analogy" and page.get_by_test_id("mf-intro").count() == 1 and drawer("step.loss").count() == 1 and no_overflow(page),
          f"390 px: the link opens the Analogy level ({pressed}) with the Loss drawer, no sideways scrolling", failures)
    page.locator("main").evaluate("(m) => m.scrollTo(0, 0)")
    page.screenshot(path=str(out / f"{theme}-architecture-narrow-analogy.png"))
    page.set_viewport_size({"width": 1280, "height": 860})
    page.goto(url + "#/system/overview")
    page.wait_for_selector("main h1")


def control_center(browser, url: str, theme: str, out: pathlib.Path, failures: list[str], only: str | None = None) -> None:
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
    steps = (sidebar_and_dialogs, audit_events, sorting, worker_variants, settings_file, setup_images, locked_research, configuration, secrets, account_panel, image_versions, backups,
             stop_luntu, yaml_editor, training_chain, notes_and_compare, feedback, sealing, pin_notice, presets_page, lotse_backends, hub_downloads, architecture)
    if theme == "light":
        steps = (parity_controls,) + steps
    if only:
        steps = [step for step in steps if step.__name__ in only.split(",")]
    for step in steps:
        try:
            step(page, url, theme, out, failures)
        except Exception as error:  # a step that cannot go on: report it, keep a screenshot, run the next step
            check(page, False, f"{theme}: {step.__name__} stopped: {str(error).splitlines()[0]}", failures)
            page.screenshot(path=str(out / f"{theme}-failed-{step.__name__}.png"))
            page.keyboard.press("Escape")
            open_page(page, url, "overview")
    for name in () if only else ("overview", "config", "models", "volumes", "backups"):
        open_page(page, url, name)
        page.wait_for_function("() => !document.querySelector('main')?.innerText.includes('Loading')")
        page.screenshot(path=str(out / f"{theme}-{name}.png"))
    # Luntu is recreated during the walk (502), and a wrong password and an invalid account name are refused on purpose.
    # A restore pauses Luntu, which then answers 503. The steps about failures get refused requests on purpose, 401 after the
    # own password changed included, and a preset file with a built-in name (409).
    refused = ("/api/me/password", "/api/accounts", "/secrets/seal", "/unlock", "/show", "/resume", "/api/runs", "/r999", "b=r999", "/api/runs/r1", "/rename", "/api/presets/import")
    problems = [p for p in problems if not any(code in p for code in ("502", "503", "401"))
                and not (any(f"status of {code}" in p for code in ("400", "404", "409", "429", "500")) and p.split("?")[0].endswith(refused) or "b=r999" in p or "/r999" in p)]
    check(page, not problems, f"{theme}: control center without console errors or external requests {problems[:3]}", failures)
    context.close()
    page = None
    if only:  # only the chosen steps
        return
    other_research(browser, url, theme, out, failures)
    if theme == "light":
        limited(browser, url, out, failures)
    narrow(browser, url, theme, out, failures)
    large_deployment(browser, url, theme, out, failures)
    help_tool(browser, url, theme, out, failures)
    browser.new_context().new_page().request.post(url + "api/mock/reset")


# The pages of a training deployment and the topic that the Help tool shows for each of them.
PAGES = {
    "trainings": "page.trainings", "trainings/ps1": "page.training", "datasets": "page.datasets", "checkpoints": "page.checkpoints",
    "presets": "page.presets",
    "jobs": "page.jobs", "jobs/rs1x1": "page.job", "compare": "page.compare", "evaluation": "page.evaluation", "models": "page.publish",
    "system/overview": "page.overview", "system/config": "page.config", "system/models": "page.models", "system/secrets": "page.secrets",
    "system/images": "page.images", "system/volumes": "page.volumes", "system/backups": "page.backups", "system/activity": "page.activity",
    "about/guide": "page.about", "about/architecture": "page.about",
}


def large_page(browser, url: str, theme: str, width: int = 1280):
    """A page of a deployment with many trainings, checkpoints, models, evaluations and exports."""
    ctx = browser.new_context(viewport={"width": width, "height": 900}, color_scheme="light")
    ctx.add_init_script(f"localStorage.setItem('luntu-theme', '{theme}')")
    page = ctx.new_page()
    page.request.post(url + "api/mock/reset")
    page.request.post(url + "api/mock/scale")
    page.goto(url + "?as=anna")
    page.wait_for_selector("main h1")
    settle(page, 700)
    return ctx, page


def visit(page, url: str, name: str) -> None:
    page.goto(f"{url}#/{name}")
    page.wait_for_function("(name) => location.hash.startsWith('#/' + name) && !!document.querySelector('main h1, main .title-input')", arg=name)
    page.wait_for_function("() => ![...document.querySelectorAll('main .muted')].some((x) => x.textContent.trim().startsWith('Loading'))")
    settle(page, 300)


def large_deployment(browser, url: str, theme: str, out: pathlib.Path, failures: list[str]) -> None:
    """After a year of work every page is still short: its work first, its lists below, searched and in pages."""
    ctx, page = large_page(browser, url, theme)
    seen: list[str] = []
    page.on("pageerror", lambda e: seen.append(str(e)))
    for name in PAGES:
        visit(page, url, name)
        height = page.evaluate("document.querySelector('main').scrollHeight")
        limit = 5000 if name in ("system/config", "about/guide") else 3200
        check(page, height <= limit and no_overflow(page), f"{theme}: {name} stays short with many rows ({height} px of {limit})", failures)
        page.screenshot(path=str(out / f"{theme}-large-{name.replace('/', '-')}.png"))

    # What is done on a page stands above what it lists.
    top = lambda testid: page.get_by_test_id(testid).first.bounding_box()["y"]
    for name, order in {
        "datasets": ("add-upload", "files-table", "datasets-table"),
        "evaluation": ("evaluation-models", "evaluation-runs"),
        "models": ("research-models", "publish-checkpoints", "publish-promote", "model-export-form", "ollama-models"),
        "system/images": ("image-no-cache", "images-table"),
    }.items():
        visit(page, url, name)
        places = [top(t) for t in order]
        check(page, places == sorted(places), f"{name} goes from its work down to its lists: {' > '.join(order)}", failures)

    # The sidebar lists few trainings and finds every one.
    visit(page, url, "jobs")
    links = page.get_by_test_id("project-link")
    check(page, 1 <= links.count() <= 8 and "(47)" in page.get_by_test_id("all-trainings").inner_text(), f"the sidebar lists few of 47 trainings (got {links.count()})", failures)
    page.get_by_test_id("training-find").fill("recipes assistant")
    settle(page, 200)
    check(page, links.count() >= 2 and all("recipes-assistant" in t for t in names(page, "[data-testid=project-link]")), "and finds any of them by name", failures)
    page.get_by_test_id("training-find").fill("")

    # All trainings: a search, the stage and pages.
    page.get_by_test_id("all-trainings").click()
    rows = page.get_by_test_id("training-row")
    rows.first.wait_for()
    first = rows.first.inner_text()
    pager = page.get_by_test_id("trainings-pages")
    check(page, "of 47 trainings" in pager.inner_text(), "the list of trainings says how many there are", failures)
    pager.get_by_role("button", name="Next page").click()
    check(page, rows.first.inner_text() != first and pager.get_by_role("button", name="Previous page").is_enabled(), "its next page shows others", failures)
    page.get_by_test_id("trainings-search").get_by_role("searchbox").fill("legal assistant 05")
    settle(page, 150)
    check(page, rows.count() == 1 and "legal-assistant-05" in rows.first.inner_text(), "a search finds one training from any page", failures)
    rows.first.get_by_role("link").first.click()
    page.get_by_test_id("stage-now").wait_for()
    check(page, page.url.endswith("#/trainings/ps4"), "and its name opens it", failures)

    # A long history of one training folds, and its links lead to its jobs.
    page.get_by_test_id("training-jobs").click()
    page.wait_for_function("() => location.hash.startsWith('#/jobs?training=')")
    settle(page)
    check(page, "training=ps4" in page.url and page.locator("main tbody tr").count() >= 5
          and all("legal-assistant-05" in t for t in names(page, "main tbody tr")), "a training links to exactly its jobs", failures)

    # Datasets: 111 of them in collections are four lines; a search looks into them.
    visit(page, url, "datasets")
    table = page.get_by_test_id("datasets-table")
    page.get_by_test_id("datasets-search").get_by_role("searchbox").fill("tiny_qa")
    settle(page, 200)
    lines = page.get_by_test_id("dataset-collection")
    check(page, lines.count() == 1 and "18 datasets" in lines.inner_text() and "text-label" in lines.inner_text() and table.get_by_test_id("dataset-row").count() == 0,
          "a benchmark of 18 files is one line", failures)
    page.get_by_test_id("datasets-search").get_by_role("searchbox").fill("tiny_qa pack_en")
    settle(page, 200)
    check(page, [t.split()[0] for t in names(page, "[data-testid=dataset-row]")] == ["pack_en_10", "pack_en_20", "pack_en_30", "pack_en_40"], "a search shows the parts that it means", failures)
    table.get_by_role("button", name="Preview").first.click()
    uses = page.get_by_test_id("dataset-uses")
    uses.wait_for()
    check(page, "0 training steps and 3 evaluations" in uses.inner_text(), f"the preview says where a dataset is used (got {uses.inner_text()})", failures)
    page.get_by_test_id("preview-close").click()
    page.get_by_test_id("datasets-search").get_by_role("searchbox").fill("support tickets")
    settle(page, 200)
    check(page, "2 trainings" in lines.inner_text() and "795" in lines.inner_text(), "an own collection adds up the rows of its trainings", failures)
    lines.get_by_test_id("collection-rename").click()
    page.get_by_test_id("collection-rename-input").fill("tickets by topic")
    page.get_by_test_id("collection-rename-save").click()
    page.get_by_test_id("datasets-search").get_by_role("searchbox").fill("tickets by topic")
    page.wait_for_function("() => document.querySelector('[data-testid=dataset-collection]')?.innerText.includes('tickets by topic')")
    lines.get_by_test_id("collection-toggle").click()
    check(page, page.get_by_test_id("dataset-row").count() == 20 and page.get_by_role("button", name="Show all 30").count() == 1, "a renamed collection keeps its datasets and unfolds the first of them", failures)
    first = page.get_by_test_id("dataset-row").first
    first.get_by_test_id("dataset-rename").click()
    page.get_by_test_id("dataset-collection-input").fill("")
    page.get_by_test_id("dataset-rename-save").click()
    page.wait_for_function("() => document.querySelector('[data-testid=dataset-collection]')?.innerText.includes('29 datasets')")
    check(page, True, "a dataset leaves its collection with the pencil", failures)
    page.screenshot(path=str(out / f"{theme}-large-datasets-collections.png"), full_page=True)

    # A step and an evaluation take a whole collection at once, or some of it.
    visit(page, url, "evaluation?run=rs4x2")
    form = page.get_by_test_id("evaluation-form")
    form.wait_for()
    form.get_by_test_id("evaluation-dataset").click()
    box = page.get_by_test_id("dataset-picker")
    check(page, box.get_by_test_id("picker-collection").count() >= 1 and box.locator(".line").count() <= 13, "the picker is short with many datasets", failures)
    box.get_by_role("searchbox").fill("tiny_qa")
    settle(page, 200)
    box.get_by_role("checkbox", name="All of vincentkoc/tiny_qa_benchmark_pp").check()
    box.get_by_role("searchbox").fill("ds4 corpus")
    box.get_by_role("searchbox").fill("")
    page.screenshot(path=str(out / f"{theme}-large-dataset-picker.png"))
    check(page, "18 datasets, " in box.get_by_test_id("picker-sum").inner_text(), "one click chooses a whole collection", failures)
    box.get_by_test_id("picker-done").click()
    chip = form.get_by_test_id("dataset-chip")
    check(page, chip.count() == 1 and "vincentkoc/tiny_qa_benchmark_pp (18)" in chip.inner_text() and form.get_by_test_id("evaluation-prompts").count() == 0
          and "Limit for each" in form.inner_text(), "and it is one chip in the form", failures)
    with page.expect_request(lambda r: r.url.endswith("/api/checkpoints/evaluate")) as sent:
        form.get_by_test_id("evaluation-start").click()
    check(page, len(sent.value.post_data_json["dataset_ids"]) == 18, "one evaluation gets all of them", failures)
    settle(page, 500)
    page.get_by_role("button", name="By training", exact=True).click()
    page.get_by_test_id("evaluation-training-choice").select_option("ps4")
    settle(page, 200)
    tiny = page.get_by_test_id("step-comparison-group").filter(has_text="tiny_qa").first
    check(page, "18 datasets · up to 20 rows each" in tiny.inner_text(), "a collection is compared as one dataset", failures)
    tiny.get_by_test_id("step-comparison-parts").click()
    heads = [" ".join(t.split()[:2]) for t in tiny.get_by_test_id("part-scores").locator("th").all_inner_texts()]
    check(page, heads == ["Dataset", "Start model", "Step 1", "Step 2", "Step 3", "Start to"] and tiny.get_by_test_id("part-row").count() == 10, f"and unfolds to each of them, a column per step (got {heads})", failures)
    tiny.get_by_role("button", name="Start to last step").click()
    changes = [float(t.split()[-2]) for t in names(page, "[data-testid=part-row]")]
    check(page, changes == sorted(changes) and changes[0] < 0, f"sorted by the change, the losses come first (got {changes})", failures)
    page.screenshot(path=str(out / f"{theme}-large-evaluation-parts.png"), full_page=True)
    check(page, no_overflow(page), "nothing leaves the page", failures)
    page.request.post(url + "api/mock/reset")
    page.request.post(url + "api/mock/scale")

    # Checkpoints: one row for a step, its table on request, in pages with a search.
    visit(page, url, "checkpoints")
    blocks = page.get_by_test_id("run-block")
    folded = blocks.count()
    page.locator("main").get_by_role("searchbox").first.fill("firmware assistant 07")
    settle(page, 200)
    check(page, 0 < blocks.count() < folded and all("firmware-assistant-07" in t for t in names(page, "[data-testid=run-block]")), "the checkpoints of a training are found by its name", failures)
    toggle = blocks.last.get_by_test_id("run-block-toggle")
    if toggle.get_attribute("aria-expanded") != "true":
        toggle.click()
    check(page, blocks.last.locator("tbody tr").count() == 4, "a step unfolds its checkpoints", failures)

    # Evaluations: a step that was scored forty times is still an overview, ranked per dataset.
    visit(page, url, "evaluation")
    page.get_by_test_id("evaluation-search").get_by_role("searchbox").fill("datasheet-assistant-03")
    settle(page, 200)
    busy = page.locator("[data-testid=run-block][data-run-id=rs2x2]")
    check(page, "24 checkpoints, 40 evaluations, best checkpoint-1700" in busy.inner_text(), "a step names its best result", failures)
    busy.get_by_test_id("run-block-toggle").click()
    group = busy.get_by_test_id("evaluation-group").filter(has_text="vhdl-tasks")
    lines = group.get_by_test_id("evaluation-result")
    scores = lambda box: [float(t) for t in box.locator(".value").all_inner_texts()]
    few = lines.count()
    check(page, few == 5 and "best" in lines.first.inner_text() and scores(group) == sorted(scores(group), reverse=True), "each dataset shows its best five results first", failures)
    text = busy.get_by_test_id("evaluation-group").filter(has_text="handbook-text")
    check(page, scores(text) == sorted(scores(text)) and "lower is better" in text.inner_text(), "a loss is ranked from the lowest", failures)
    group.get_by_test_id("evaluation-more").first.click()
    check(page, "vhdl_pass" in group.get_by_test_id("evaluation-scores").inner_text(), "a metric that Luntu does not know is shown too", failures)
    group.get_by_test_id("evaluation-rest").click()
    check(page, lines.count() == 13, f"and all of them on request (got {lines.count()})", failures)
    page.get_by_test_id("evaluation-search").get_by_role("searchbox").fill("")
    page.get_by_test_id("evaluation-only").select_option("open")
    settle(page, 200)
    check(page, all("not evaluated yet" in t for t in names(page, "[data-testid=run-block]")), "the steps without a result can be listed alone", failures)
    page.get_by_role("button", name="Results by dataset").click()
    ranking = page.get_by_test_id("evaluation-ranking")
    ranking.get_by_role("searchbox").fill("vhdl-tasks")
    settle(page, 200)
    check(page, ranking.get_by_test_id("evaluation-group").count() == 1 and "datasheet-assistant-03" in ranking.inner_text(), "results of all steps are ranked per dataset and name their training", failures)
    # One training: its steps in order, without those of others, and their comparison at the end.
    page.get_by_role("button", name="By training", exact=True).click()
    page.get_by_test_id("evaluation-training-choice").select_option("ps2")
    settle(page, 200)
    blocks = names(page, "[data-testid=evaluation-training] [data-testid=run-block]")
    check(page, len(blocks) == 3 and all(f"Step {i + 1}:" in t and "datasheet-assistant-03" in t for i, t in enumerate(blocks)),
          f"one training shows only its steps, in their order (got {[t[:40] for t in blocks]})", failures)
    final = page.get_by_test_id("step-comparison")
    tables = final.get_by_test_id("step-comparison-group")
    vhdl = tables.filter(has_text="vhdl-tasks").get_by_test_id("step-comparison-row")
    said = [" ".join(t.split()) for t in vhdl.all_inner_texts()]
    check(page, page.locator("[data-testid=evaluation-training] [data-testid=run-block]").last.bounding_box()["y"] < final.bounding_box()["y"] and len(said) == 3
          and "-0.04 worse" in said[0] and "+0.12 better" in said[1] and "+0.16 better" in said[1] and "best" in said[2] and "+0.21 better" in said[2] and "+0.09 better" in said[2],
          f"the final comparison shows each step against the start and the step before (got {said})", failures)
    text = tables.filter(has_text="handbook-text").get_by_test_id("step-comparison-row")
    check(page, "Not evaluated on this data" in text.nth(1).inner_text() and "against step 1" in text.nth(2).inner_text() and "-0.106 better" in " ".join(text.nth(2).inner_text().split()),
          "a step without a score is named, and the next one is compared with the one before it", failures)
    summary = page.get_by_test_id("step-comparison-summary").inner_text()
    check(page, "Step 3: Fine-tuning (LoRA) is best on 3 of 3 datasets (1 shared); Step 2: Fine-tuning (LoRA) is best on 1 of 3 datasets (1 shared)." in " ".join(summary.split()), f"the comparison says which step is best (got {summary})", failures)
    page.screenshot(path=str(out / f"{theme}-large-evaluation-training.png"), full_page=True)
    text.nth(1).get_by_test_id("step-comparison-evaluate").click()
    page.get_by_test_id("evaluation-form").wait_for()
    check(page, page.get_by_test_id("evaluation-limit").input_value() == "100" and page.locator("[data-testid=run-block]", has=page.get_by_test_id("evaluation-form")).get_attribute("data-run-id") == "rs2x1",
          "Evaluate there opens the form of that step with the same limit", failures)
    visit(page, url, "trainings/ps2")
    page.get_by_test_id("stage-evaluate").click()
    cps = page.get_by_test_id("checkpoint-row")
    cps.first.wait_for()
    check(page, cps.count() == 3 and page.get_by_test_id("checkpoint-best").count() == 3 and page.get_by_test_id("checkpoint-course").count() == 1,
          f"of many checkpoints the best one of each step is listed, with the course of the losses (got {cps.count()})", failures)
    page.get_by_test_id("checkpoint-rows").get_by_role("button", name="All 32").click()
    check(page, cps.count() == 12 and "of 32 checkpoints" in page.locator("main").inner_text(), "and all of them in pages on request", failures)

    # Publish: a checkpoint of the list goes into the form below with one click.
    visit(page, url, "models")
    page.get_by_test_id("checkpoint-group-search").get_by_role("searchbox").fill("support-assistant-12")
    page.get_by_role("button", name="Show the checkpoints of support-assistant-12").click()
    row = page.get_by_test_id("checkpoint-group-table").locator("tbody tr").nth(1)
    chosen = row.locator("td").first.get_attribute("title")
    row.get_by_test_id("checkpoint-publish").click()
    settle(page, 700)
    box = page.get_by_test_id("model-export-form").bounding_box()
    check(page, page.get_by_test_id("model-export-training").input_value() == "ps11" and page.get_by_test_id("model-export-checkpoint").input_value() == chosen
          and 0 <= box["y"] < 900, "Publish beside a checkpoint fills in the export form and shows it", failures)
    # A folded part stays folded in this browser.
    page.get_by_test_id("publish-checkpoints-fold").click()
    page.reload()
    page.get_by_test_id("publish-checkpoints-fold").wait_for()
    check(page, page.get_by_test_id("publish-checkpoints-fold").get_attribute("aria-expanded") == "false"
          and not page.get_by_test_id("checkpoint-group-toggle").first.is_visible(), "a folded part of a page stays folded", failures)

    # Every other long list has pages, and a search that says how much it found.
    for name, words in {"datasets": "firmware-assistant-07-qa", "jobs": "meeting-assistant-08", "evaluation": "vhdl-assistant-10",
                        "system/models": "legal-assistant-05", "system/backups": "202611", "system/activity": "backup"}.items():
        visit(page, url, name)
        pagers = page.locator("main nav.pager")
        before = page.evaluate("document.querySelector('main').innerText.length")
        fields = page.locator("main input[type=search]:visible")
        for i in range(fields.count()):
            fields.nth(i).fill(words)
        settle(page, 250)
        found = page.evaluate("document.querySelector('main').innerText")
        check(page, fields.count() >= 1 and words in found and len(found) < before, f"{name} finds {words}", failures)
        for i in range(fields.count()):
            fields.nth(i).fill("nothing-has-this-name")
        settle(page, 250)
        said = page.locator("main").inner_text()
        check(page, any(t in said for t in ("0 of ", "Nothing matches", "No jobs match")), f"{name} says when nothing matches", failures)
        for i in range(fields.count()):
            fields.nth(i).fill("")
        settle(page, 200)
        check(page, pagers.count() >= 1, f"{name} has pages", failures)
    check(page, not seen, f"{theme}: no script error with many rows {seen[:2]}", failures)
    ctx.close()

    for width in (800, 420):
        ctx, page = large_page(browser, url, theme, width)
        wide = []
        for name in PAGES:
            visit(page, url, name)
            if not no_overflow(page):
                wide.append(name)
            page.screenshot(path=str(out / f"{theme}-large-{width}-{name.replace('/', '-')}.png"))
        check(page, not wide, f"{theme}: every page with many rows fits {width} px {wide}", failures)
        ctx.close()
    browser.new_context().new_page().request.post(url + "api/mock/reset")


def help_tool(browser, url: str, theme: str, out: pathlib.Path, failures: list[str]) -> None:
    """The Help tool explains the next clicked element without using it, the small i explains its part, and the guide has it all."""
    ctx, page = large_page(browser, url, theme)
    seen: list[str] = []
    page.on("pageerror", lambda e: seen.append(str(e)))
    tool, layer, box = page.get_by_test_id("help-tool"), page.get_by_test_id("help-layer"), page.get_by_test_id("help-box")

    def click_on(target) -> None:
        """A real click at the place of the element: the layer above it catches it."""
        target.scroll_into_view_if_needed()
        place = target.bounding_box()
        page.mouse.move(place["x"] + min(place["width"] / 2, 60), place["y"] + place["height"] / 2)
        page.mouse.click(place["x"] + min(place["width"] / 2, 60), place["y"] + place["height"] / 2)

    def explain(target) -> str:
        """Arms the tool, clicks the element and returns the explanation, which it closes."""
        if not layer.count():
            page.keyboard.press("F1")
        layer.wait_for()
        click_on(target)
        box.wait_for()
        text = f"[{box.get_attribute('data-topic')}] {box.inner_text()}"
        page.keyboard.press("Escape")
        box.wait_for(state="detached")
        return text

    # The guide lists every topic; an element that names an unknown one would only get the text of its page.
    visit(page, url, "about/guide")
    topics = set(page.locator("[data-testid=guide-topic]").evaluate_all("(all) => all.map((x) => x.dataset.topic)"))
    unknown, silent = {}, []
    for name, topic in PAGES.items():
        visit(page, url, name)
        used = page.locator("[data-help]").evaluate_all("(all) => all.map((x) => x.dataset.help)") + page.locator("[data-info]").evaluate_all("(all) => all.map((x) => x.dataset.info)")
        if set(used) - topics - {""}:
            unknown[name] = sorted(set(used) - topics)
        text = explain(page.locator("main h1, main .title-input").first)
        if f"[{topic}]" not in text or len(text) < 60:
            silent.append(f"{name}: {text[:60]}")
    check(page, not unknown, f"every topic of a page is in the guide {unknown}", failures)
    check(page, not silent, f"the title of every page explains the page {silent}", failures)

    # One click explains and does nothing else; the next click works again.
    visit(page, url, "trainings")
    tool.click()
    layer.wait_for()
    check(page, tool.get_attribute("aria-pressed") == "true", "the Help tool shows that it waits for a click", failures)
    new = page.get_by_test_id("trainings-new").bounding_box()
    page.mouse.move(new["x"] + 10, new["y"] + 10)
    check(page, "New project" in layer.inner_text(), "it names what is under the pointer", failures)
    page.screenshot(path=str(out / f"{theme}-help-armed.png"))
    page.mouse.click(new["x"] + 10, new["y"] + 10)
    box.wait_for()
    page.screenshot(path=str(out / f"{theme}-help-box.png"))
    check(page, page.get_by_test_id("project-name").is_visible() is False and layer.count() == 0 and "New project" in box.inner_text(),
          "a click with the Help tool explains a button and does not press it", failures)
    page.get_by_test_id("help-again").click()
    check(page, layer.count() == 1 and box.count() == 0, "the explanation leads to the next one", failures)
    page.keyboard.press("Escape")
    check(page, layer.count() == 0 and box.count() == 0, "Escape ends the Help tool", failures)
    tool.click()
    tool_place = tool.bounding_box()
    page.mouse.click(tool_place["x"] + 10, tool_place["y"] + 10)
    check(page, layer.count() == 0 and box.count() == 0, "so does a second click on it", failures)
    page.get_by_test_id("trainings-new").click()
    page.get_by_test_id("project-name").wait_for()

    # In a dialog the field has the focus: ? is a letter there, F1 is the key.
    page.keyboard.press("?")
    check(page, page.get_by_test_id("project-name").input_value() == "?" and layer.count() == 0, "a question mark in a field is a letter", failures)
    text = explain(page.get_by_test_id("project-create"))
    check(page, "Create" in text and page.get_by_test_id("project-name").is_visible(), "F1 explains a button of an open dialog, which stays open", failures)
    page.keyboard.press("Escape")

    # Disabled buttons, selections, links and the keyboard.
    visit(page, url, "system/models")
    unfold(page, "local-model")
    text = explain(page.get_by_test_id("local-import-start"))
    check(page, "It is off at the moment" in text and "[models.local]" in text, f"a disabled button is explained too ({text[:90]!r})", failures)
    visit(page, url, "models")
    chosen = page.get_by_test_id("model-export-training").input_value()
    text = explain(page.get_by_test_id("model-export-training"))
    check(page, "Training" in text and page.get_by_test_id("model-export-training").input_value() == chosen, "a selection is explained and does not open", failures)
    text = explain(page.get_by_test_id("side-overview"))
    check(page, "#/models" in page.url and "[page.overview]" in text, "a link of the sidebar is explained and not followed", failures)
    page.locator("main h1").first.click()
    page.keyboard.press("?")
    layer.wait_for()
    page.get_by_test_id("side-system").focus()
    state = page.get_by_test_id("side-system").get_attribute("aria-expanded")
    page.keyboard.press("Enter")
    box.wait_for()
    check(page, page.get_by_test_id("side-system").get_attribute("aria-expanded") == state and "System" in box.inner_text(), "the keyboard explains the element with the focus", failures)
    page.keyboard.press("Escape")

    # A setting in the Advanced drawer is explained with its whole text.
    visit(page, url, "trainings/ps1")
    page.get_by_test_id("stage-train").click()
    if page.get_by_test_id("recipe-picker").count() == 0:
        page.get_by_test_id("add-step").click()
    page.get_by_test_id("recipe-sft-lora").click()
    page.get_by_test_id("step-advanced").click()
    field = page.locator("dialog[open] .f[data-note]:visible").first
    page.locator("dialog[open]").get_by_role("searchbox").fill("learning_rate")
    field.wait_for()
    page.get_by_test_id("drawer-help").click()
    layer.wait_for()
    text = explain(field.locator("input, select").first)
    check(page, "[step.advanced]" in text and field.get_attribute("data-note")[:30] in text, "a setting in the drawer is explained with its own text", failures)
    page.keyboard.press("Escape")

    # The small i explains its part; it stands at every main part of the pages.
    visit(page, url, "models")
    marks = page.locator("main [data-info]:visible")
    wanted = marks.nth(1).get_attribute("data-info")
    marks.nth(1).click()
    box.wait_for()
    check(page, marks.count() >= 4 and box.get_attribute("data-topic") == wanted, "the small i explains the part that it stands at", failures)
    inside = box.bounding_box()
    check(page, inside["x"] >= 0 and inside["x"] + inside["width"] <= 1280 and inside["y"] >= 0 and inside["y"] + inside["height"] <= 900, "the explanation fits the window", failures)

    # The guide opens at that topic and is searched.
    box.get_by_role("link", name="Open the guide").click()
    page.get_by_test_id("guide").wait_for()
    entry = page.locator(f"[data-testid=guide-topic][data-topic='{wanted}']")
    entry.locator(".text").wait_for()
    check(page, box.count() == 0 and entry.bounding_box()["y"] < 900, "the guide opens at the topic of the explanation", failures)
    page.screenshot(path=str(out / f"{theme}-guide.png"))
    page.get_by_test_id("guide-search").fill("quantization")
    settle(page, 150)
    found = page.get_by_test_id("guide-topic")
    check(page, 1 <= found.count() < len(topics) and all("quanti" in t.lower() for t in found.all_inner_texts()), "the guide is searched", failures)
    check(page, not seen, f"{theme}: no script error with the Help tool {seen[:2]}", failures)
    ctx.close()

    # A phone: a tap explains, and the explanation stays in the window.
    ctx = browser.new_context(viewport={"width": 420, "height": 780}, color_scheme="light")
    ctx.add_init_script(f"localStorage.setItem('luntu-theme', '{theme}')")
    page = ctx.new_page()
    page.goto(url + "#/models")
    page.get_by_test_id("model-export-form").wait_for()
    settle(page)
    page.get_by_test_id("help-tool").click()
    heading = page.locator("main h2").first.bounding_box()
    page.mouse.click(heading["x"] + 20, heading["y"] + 8)
    page.get_by_test_id("help-box").wait_for()
    inside = page.get_by_test_id("help-box").bounding_box()
    check(page, inside["x"] >= 0 and inside["x"] + inside["width"] <= 420 and inside["y"] + inside["height"] <= 780, "the explanation fits a narrow window", failures)
    page.screenshot(path=str(out / f"{theme}-help-narrow.png"))
    ctx.close()
    browser.new_context().new_page().request.post(url + "api/mock/reset")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("url")
    parser.add_argument("--out", default=".")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--control-only", action="store_true", help="walk only the control center (faster while working on it)")
    parser.add_argument("--only", help="run only these steps of the control center, separated by commas (implies --control-only)")
    args = parser.parse_args()
    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    failures: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        base = args.url.rstrip("/") + "/"
        colors = {} if args.control_only or args.only else {t: walk(browser, base, t, out, args.offline, failures) for t in ("light", "dark")}
        for theme in () if args.offline else ("light", "dark"):
            control_center(browser, base, theme, out, failures, args.only)
        browser.new_context().new_page().request.post(base + "api/mock/reset")
        if colors:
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
