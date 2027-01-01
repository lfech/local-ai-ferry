"""One browser step of test_browser_workflow.py, run inside the Playwright image: workflow_browser.py STEP '{"key": "value"}'.

Each step uses the web pages as a person does and saves a screenshot, also when it fails. It prints one JSON line. The
first sign-in to Open WebUI saves the browser's storage state in the screenshots folder; later steps of the same account
start signed in and fall back to the sign-in form when the saved session no longer holds. Steps wait for elements, never
for a fixed time.
"""

import json
from pathlib import Path
import re
import sys
import time

from playwright.sync_api import Error as PlaywrightError, expect, sync_playwright

SHOTS = Path("/shots")
# Seconds since the step started at its milestones, which the test writes into its timings.
STARTED, MARKS = time.monotonic(), {}


def mark(name):
    MARKS[name] = round(time.monotonic() - STARTED, 1)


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
    # The imported copy is listed by its file name. A new card starts with a dataset of the project chosen: choose
    # this step's own in the picker and no other one.
    stem = dataset.rsplit(".", 1)[0]
    card.get_by_test_id("step-dataset").click()
    picker = page.get_by_test_id("dataset-picker")
    lines = picker.get_by_test_id("picker-dataset")
    # The lists load after the card appears.
    lines.filter(has_text=stem).first.wait_for(timeout=30000)
    lines.filter(has_text=stem).first.get_by_role("checkbox").check()
    for line in lines.filter(has_not_text=stem).all():
        line.get_by_role("checkbox").uncheck()
    picker.get_by_test_id("picker-done").click()
    chips = card.get_by_test_id("dataset-chip")
    expect(chips).to_have_count(1)
    expect(chips).to_contain_text(stem)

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

    mark("planned")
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


# The Open WebUI session of an account, saved by its first sign-in.
def saved_session(options):
    return SHOTS / f"webui-{options['email']}.json" if "email" in options else None


# Read a value until it stays the same for quiet seconds: a list or a text that the page fills in pieces.
def settled(read, quiet=0.5, limit=15):
    value, since, deadline = read(), time.monotonic(), time.monotonic() + limit
    while time.monotonic() < deadline:
        time.sleep(0.1)
        if (current := read()) != value:
            value, since = current, time.monotonic()
        elif time.monotonic() - since >= quiet:
            break
    return value


# Wait for Open WebUI's main page; a fresh browser occasionally stalls before its first API call.
def wait_for_chat(page, webui):
    try:
        page.locator("#chat-input").wait_for(timeout=30000)
    except PlaywrightError:
        page.goto(webui + "/")
        page.locator("#chat-input").wait_for(timeout=60000)


# Open WebUI: start signed in with the saved session, else sign in, on a fresh deployment by creating the administrator.
def enter(page, webui, email, password):
    page.goto(webui + "/")
    chat_input, email_field, start = page.locator("#chat-input"), page.locator("input#email"), page.get_by_text("Get started")
    # A saved session can leave the page at an error page or stalled after a restart: then it signs in afresh.
    failed = page.get_by_text(re.compile(r"^\d{3}: "))
    try:
        chat_input.or_(email_field).or_(start).or_(failed).first.wait_for(timeout=30000)
    except PlaywrightError:
        pass
    mark("page")
    if chat_input.count():
        return
    if not (email_field.count() or start.count()):
        page.context.clear_cookies()
        page.evaluate("localStorage.clear()")
        page.goto(webui + "/auth")
        email_field.or_(start).first.wait_for(timeout=60000)
        mark("fresh")
    # A fresh deployment shows a welcome page first.
    if start.count():
        start.click()
    email_field.wait_for(timeout=60000)
    if page.locator("input#name").count():
        page.locator("input#name").fill("Workflow")
    page.locator("input#email").fill(email)
    page.locator("input#password").fill(password)
    page.locator("button[type=submit]").click()
    wait_for_chat(page, webui)
    mark("signed in")
    page.context.storage_state(path=saved_session({"email": email}))


# The models that the model menu offers.
def models(page, **account):
    enter(page, **account)
    page.locator("#model-selector-model-button").click()
    options = page.locator("[id^=model-option-]")
    options.first.wait_for(timeout=30000)
    found = settled(lambda: [item.get_attribute("aria-label") for item in options.all()])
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
    mark("model")
    page.keyboard.type(question)
    page.keyboard.press("Enter")
    answer = page.locator(".chat-assistant").last
    answer.wait_for(timeout=120000)
    # The copy button appears below a finished answer.
    page.locator(".copy-response-button").last.wait_for(timeout=180000)
    mark("answer")
    # A collapsed line holds the input and output of each tool call, whether or not the model repeats them.
    for call in answer.get_by_text(re.compile(r"^(Ran |Searched the web|View Result from )")).locator("visible=true").all():
        call.click()
    return {"answer": settled(lambda: answer.inner_text().strip())}


def main():
    step, options = sys.argv[1], json.loads(sys.argv[2])
    session = saved_session(options)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_context(viewport={"width": 1500, "height": 1300},
                                   storage_state=session if session and session.exists() else None).new_page()
        # The release notes of Open WebUI open once, whenever they like; they are closed before the next action.
        page.add_locator_handler(page.get_by_role("button", name="Okay, Let's Go!"), lambda button: button.click())
        try:
            result = {"train": train, "models": models, "chat": chat}[step](page, **options)
            result["marks"] = MARKS
            # Open WebUI renews the session while it is used; the next step starts with the newest one.
            if session:
                page.context.storage_state(path=session)
        finally:
            page.screenshot(path=SHOTS / f"{step}.png")
            browser.close()
    print(json.dumps(result))


if __name__ == "__main__":
    main()
