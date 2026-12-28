"""One browser step of test_browser_workflow.py, run inside the Playwright image: workflow_browser.py STEP '{"key": "value"}'.

Each step uses the web pages as a person does and saves a screenshot, also when it fails. It prints one JSON line.
"""

import json
from pathlib import Path
import re
import sys

from playwright.sync_api import Error as PlaywrightError, expect, sync_playwright

SHOTS = Path("/shots")


# Luntu: sign in at the gate, open or create the project, and start one training step from the Train stage.
# The base model and the dataset come from the step's lists, `arguments` (MS-SWIFT names and values) through the
# Advanced drawer's YAML tab. The step returns once the run is running or finished.
def train(page, ui, account, password, model, dataset, arguments, project="workflow"):
    page.goto(ui)
    shell = page.get_by_test_id("new-project")
    page.locator("input[name=account]").or_(shell).first.wait_for(timeout=60000)
    if not shell.count():
        page.locator("input[name=account]").fill(account)
        page.locator("input[type=password]").fill(password)
        page.locator("button[type=submit]").click()
        shell.wait_for(timeout=60000)

    existing = page.get_by_test_id("project-link").filter(has_text=project)
    if existing.count():
        existing.first.click()
    else:
        shell.click()
        page.get_by_test_id("project-name").fill(project)
        page.get_by_test_id("project-create").click()
    # A raw file of the host folder is imported first; the step then trains on the project's frozen copy.
    page.get_by_test_id("stage-data").click()
    host = page.get_by_test_id("dataset-sources")
    host.get_by_role("row").filter(has_text=dataset).get_by_role("button", name="Import").click()
    host.get_by_role("status").get_by_text("Imported").wait_for(timeout=30000)
    page.get_by_test_id("stage-train").click()
    page.locator('[data-testid="recipe-sft-lora"], [data-testid="add-step"]').first.wait_for(timeout=30000)
    # A new project opens the recipe picker directly; later steps are added after picking.
    if not page.get_by_test_id("train-step").count():
        if page.get_by_test_id("add-step").count():
            page.get_by_test_id("add-step").click()
        page.get_by_test_id("recipe-sft-lora").click()
    card = page.get_by_test_id("train-step").last

    card.get_by_test_id("step-model").select_option(model)
    # The imported copy is listed by its file name. A new card starts with a dataset of the project chosen: keep or
    # add this step's own and remove every other one.
    stem = dataset.rsplit(".", 1)[0]
    chips = card.get_by_test_id("dataset-chip")
    options = card.get_by_test_id("step-dataset").locator("option")
    # The lists load after the card appears.
    chips.or_(options).filter(has_text=stem).first.wait_for(state="attached", timeout=30000)
    if not chips.filter(has_text=stem).count():
        value = next(o.get_attribute("value") for o in options.all() if stem in o.inner_text() and o.get_attribute("value"))
        card.get_by_test_id("step-dataset").select_option(value)
    while (others := chips.filter(has_not_text=stem)).count():
        others.first.get_by_role("button").click()
    expect(chips).to_have_count(1)

    card.get_by_test_id("step-advanced").click()
    page.get_by_test_id("drawer-tab-yaml").click()
    yaml = page.get_by_test_id("drawer-yaml")
    # The first plan of a deployment waits for several probe workers of the MS-SWIFT image.
    yaml.wait_for(timeout=180000)
    # The resolved arguments come first; replace their lines of the same name and add the others.
    lines = [line for line in yaml.input_value().splitlines() if line.split(":")[0] not in arguments]
    yaml.fill("\n".join(lines + [f"{key}: {value}" for key, value in arguments.items()]) + "\n")
    page.get_by_test_id("drawer-apply").click()
    page.get_by_test_id("drawer-done").click()

    card.get_by_test_id("step-start").click()
    run = page.get_by_test_id("run-card").last
    run.wait_for(timeout=60000)
    expect(run).to_have_attribute("data-status", re.compile("running|retrying|succeeded|failed"), timeout=120000)
    expect(run).to_have_attribute("data-status", re.compile("succeeded|failed"), timeout=300000)
    errors = [text for text in page.locator("[role=alert]").all_inner_texts() if text.strip()]
    if run.get_attribute("data-status") == "failed":
        errors.append("The run failed.")
    return {"errors": errors, "run": run.get_attribute("href"), "status": run.get_attribute("data-status"),
            "text": run.inner_text()}


# Wait for Open WebUI's main page; a fresh browser occasionally stalls before its first API call.
def wait_for_chat(page, webui):
    try:
        page.locator("#chat-input").wait_for(timeout=30000)
    except PlaywrightError:
        page.goto(webui + "/")
        page.locator("#chat-input").wait_for(timeout=60000)


# Open WebUI: sign in, on a fresh deployment by creating the administrator.
def enter(page, webui, email, password):
    page.goto(webui + "/auth")
    # A fresh deployment shows a welcome page first.
    email_field, start = page.locator("input#email"), page.get_by_text("Get started")
    email_field.or_(start).first.wait_for(timeout=60000)
    if start.count():
        start.click()
    email_field.wait_for(timeout=60000)
    if page.locator("input#name").count():
        page.locator("input#name").fill("Workflow")
    page.locator("input#email").fill(email)
    page.locator("input#password").fill(password)
    page.locator("button[type=submit]").click()
    wait_for_chat(page, webui)
    page.wait_for_timeout(2000)
    # The release notes open once.
    if (notes := page.get_by_role("button", name="Okay, Let's Go!")).count():
        notes.click()


# The models that the model menu offers.
def models(page, **account):
    enter(page, **account)
    page.locator("#model-selector-model-button").click()
    page.wait_for_timeout(2000)
    found = [item.get_attribute("aria-label") for item in page.locator("[id^=model-option-]").all()]
    return {"models": sorted(label.removeprefix("Select ").removesuffix(" model") for label in found)}


# Ask one question in a new chat, on request with the web search switch on, and return the answer with its tool lines.
def chat(page, model, question, search=False, **account):
    enter(page, **account)
    page.goto(f"{account['webui']}/?models={model}")
    box = page.locator("#chat-input")
    box.wait_for(timeout=60000)
    try:
        expect(page.locator("#model-selector-model-button")).to_contain_text(model.split(":")[0], timeout=30000)
    except (AssertionError, PlaywrightError):
        page.reload()
        expect(page.locator("#model-selector-model-button")).to_contain_text(model.split(":")[0], timeout=60000)
    if search:
        page.locator("#input-menu-button").click()
        page.get_by_role("menuitemcheckbox", name="Web Search").click()
        page.get_by_role("button", name="Continue").click()
        page.keyboard.press("Escape")
    box.click()
    page.keyboard.type(question)
    page.keyboard.press("Enter")
    answer = page.locator(".chat-assistant").last
    answer.wait_for(timeout=120000)
    # The copy button appears below a finished answer.
    page.locator(".copy-response-button").last.wait_for(timeout=180000)
    # A collapsed line holds the input and output of each tool call, whether or not the model repeats them.
    for call in answer.get_by_text(re.compile(r"^(Ran |Searched the web|View Result from )")).locator("visible=true").all():
        call.click()
    page.wait_for_timeout(1500)
    return {"answer": answer.inner_text().strip()}


def main():
    step, options = sys.argv[1], json.loads(sys.argv[2])
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1500, "height": 1300})
        try:
            result = {"train": train, "models": models, "chat": chat}[step](page, **options)
        finally:
            page.screenshot(path=SHOTS / f"{step}.png")
            browser.close()
    print(json.dumps(result))


if __name__ == "__main__":
    main()
