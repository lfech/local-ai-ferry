"""Browser check of the Luntu frontend (not a unittest; run it by hand against a served build).

    python3 luntu_browser.py URL [--out DIR] [--offline]

URL is Luntu or the fixture server of `npm run mock` in docker/luntu/web (with MOCK_ONLINE=0 for --offline).
It walks the project page, the advanced drawer and the run view in light and dark theme, saves screenshots, and fails
on console errors, requests that leave the origin, more than five settings on a step card, a missing autobatch
chip, a host-folder file that cannot be imported, a validation dataset that does not reach the plan, or a theme that does not change the page.
"""

import argparse
import pathlib
import sys

from playwright.sync_api import sync_playwright


def check(page, ok: bool, text: str, failures: list[str]) -> None:
    print(("ok   " if ok else "FAIL ") + text)
    if not ok:
        failures.append(text)


def walk(browser, url: str, theme: str, out: pathlib.Path, offline: bool, failures: list[str]) -> str:
    context = browser.new_context(viewport={"width": 1280, "height": 860}, color_scheme="light")
    context.add_init_script(f"localStorage.setItem('luntu-theme', '{theme}')")
    page = context.new_page()
    problems: list[str] = []
    origin = url.split("/", 3)[0] + "//" + url.split("/", 3)[2]
    page.on("console", lambda m: m.type == "error" and problems.append("console: " + m.text))
    page.on("pageerror", lambda e: problems.append("pageerror: " + str(e)))
    page.on("request", lambda r: not r.url.startswith((origin, "data:")) and problems.append("external: " + r.url))

    page.goto(url)
    page.get_by_role("link", name="pcb-assistant").first.click()
    page.get_by_role("button", name="Train", exact=True).click()
    page.wait_for_selector("text=Add training step")
    page.screenshot(path=str(out / f"{theme}-project.png"))
    check(page, page.evaluate("document.documentElement.dataset.theme") == theme, f"{theme}: theme applied before paint", failures)

    # The other stages: evaluation scores, release command, dataset upload with validation
    page.get_by_role("button", name="Evaluate", exact=True).click()
    page.wait_for_selector("text=eval loss")
    page.get_by_role("button", name="Release", exact=True).click()
    page.wait_for_selector("code:has-text('loaf research export')")
    page.screenshot(path=str(out / f"{theme}-release.png"))
    page.get_by_role("button", name="Data", exact=True).click()
    page.set_input_files("input[type=file]", files=[{"name": "qa.jsonl", "mimeType": "application/json", "buffer": b'{"messages": []}\n'}])
    page.get_by_role("button", name="Upload").click()
    page.wait_for_selector("text=Needs fixes")
    page.screenshot(path=str(out / f"{theme}-data.png"))
    # Raw files of the host folder are listed read-only and imported into the project
    host = page.get_by_test_id("host-datasets")
    check(page, host.get_by_text("first.jsonl").count() == 1, "the host folder lists its files", failures)
    host.get_by_role("button", name="Import").first.click()
    page.wait_for_selector("text=Imported")
    page.get_by_role("button", name="Train", exact=True).click()

    # A draft step card: at most five settings
    page.get_by_role("button", name="Add training step").click()
    page.get_by_role("button", name="Fine-tuning (SFT, LoRA)").click()
    card = page.locator(".step").last
    card.locator("select").nth(0).select_option(index=1)
    card.locator("select").nth(1).select_option(index=1)
    chip = card.locator(".chip")
    page.wait_for_function("[...document.querySelectorAll('.step .chip')].some((c) => c.textContent.includes('auto:'))")
    check(page, "auto: " in chip.last.inner_text() and " × " in chip.last.inner_text(), "autobatch chip shows 'auto: a × b on ...'", failures)
    check(page, card.locator("select, input").count() + card.locator(".chip").count() <= 5, "a step card shows at most five settings", failures)
    plans: list[str] = []
    page.on("request", lambda r: r.url.endswith("api/runs/plan") and plans.append(r.post_data or ""))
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
    page.goto(url + "#/runs/r2")
    page.wait_for_selector("svg[aria-label='Training loss over steps']")
    page.wait_for_timeout(1500)
    check(page, "loss" in page.locator(".log").inner_text(), "run view shows streamed log lines", failures)
    spill = page.get_by_test_id("run-memory-spill")
    check(page, spill.count() == 1 and "spills into system memory" in spill.inner_text(),
          "run view warns when reserved memory exceeds the GPU", failures)
    page.screenshot(path=str(out / f"{theme}-run.png"))

    # The datasets list offers the host folder for import
    page.goto(url + "#/datasets")
    page.wait_for_selector("text=Host folder")
    check(page, page.get_by_test_id("host-datasets").get_by_role("button", name="Import").count() >= 1, "the datasets page can import host files", failures)
    page.screenshot(path=str(out / f"{theme}-datasets.png"))

    # Downloads exist only when online
    page.goto(url + "#/models")
    page.wait_for_selector("text=Research models")
    has_form = page.get_by_placeholder("owner/name").count() == 1
    check(page, has_form != offline, f"download form is {'hidden' if offline else 'shown'}", failures)
    page.screenshot(path=str(out / f"{theme}-models.png"))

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
        page.wait_for_selector("text=Projects")
        system = page.evaluate("getComputedStyle(document.body).backgroundColor")
        check(page, system == colors["dark"], "system theme follows prefers-color-scheme: dark", failures)
        page.get_by_role("button", name="anna").click()
        page.get_by_role("radio", name="Light").click()
        check(page, page.evaluate("getComputedStyle(document.body).backgroundColor") == colors["light"], "account menu switches to light", failures)
        check(page, page.evaluate("localStorage.getItem('luntu-theme')") == "light", "the choice is stored", failures)
        check(page, page.get_by_role("link", name="Sign out").get_attribute("href") == "/loaf/logout", "sign out links to the gate", failures)
        context.close()
        browser.close()
    check(None, colors["light"] != colors["dark"], f"themes differ: {colors}", failures)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
