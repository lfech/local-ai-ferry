"""One browser step of test_browser_workflow.py, run inside the Playwright image: workflow_browser.py STEP '{"key": "value"}'.

Each step uses the web pages as a person does and saves a screenshot, also when it fails. It prints one JSON line.
"""

import json
from pathlib import Path
import re
import sys

from playwright.sync_api import expect, sync_playwright

SHOTS = Path("/shots")


# Fill a Gradio dropdown that accepts typed values, or with listed choose the value from its list.
def choose(page, field, value, listed=False):
    box = page.locator(f"#llm_train #{field} input").first
    box.click()
    box.fill(value)
    if listed:
        page.get_by_role("option", name=value).first.click()
    else:
        box.press("Enter")
    page.wait_for_timeout(1500)


# MS-SWIFT: sign in at the gate, fill in the training form and begin.
def train(page, ui, account, password, model, dataset, epochs, other):
    page.goto(ui)
    page.locator("input[name=account], input[type=text]").first.fill(account)
    page.locator("input[type=password]").fill(password)
    page.locator("button[type=submit], input[type=submit]").first.click()
    page.locator("#llm_train #submit").wait_for(timeout=60000)
    page.wait_for_timeout(3000)
    choose(page, "model", model, listed=True)
    page.wait_for_timeout(3000)
    choose(page, "dataset", dataset)
    page.locator("#llm_train #hyper_param > button").click()
    page.locator("#llm_train #learning_rate input, #llm_train #learning_rate textarea").first.fill("5e-4")
    page.locator("#llm_train #num_train_epochs input, #llm_train #num_train_epochs textarea").first.fill(epochs)
    page.locator("#llm_train #extra_params > button").click()
    page.locator("#llm_train #more_params textarea").first.fill(other)
    page.locator("#llm_train #more_params textarea").first.press("Tab")
    page.wait_for_timeout(1000)
    page.locator("#llm_train #submit").click()
    page.wait_for_timeout(15000)
    return {"errors": page.locator(".toast-body.error").all_inner_texts()}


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
    page.locator("#chat-input").wait_for(timeout=60000)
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
    expect(page.locator("#model-selector-model-button")).to_contain_text(model.split(":")[0], timeout=30000)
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
    for call in answer.get_by_text(re.compile(r"^(Ran |View Result from )")).locator("visible=true").all():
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
