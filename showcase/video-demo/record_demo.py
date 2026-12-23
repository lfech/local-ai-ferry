import asyncio, json, pathlib, shutil, sys, time
from demo_env import DemoEnv
from demo_driver import *
from timeline import SEQUENCE, XFADE
from playwright.async_api import async_playwright

OUT = pathlib.Path(__file__).resolve().parent / 'build' / 'recordings'
OUT.mkdir(parents=True, exist_ok=True)

# Minimum clip lengths (timeline.py); stage-only clips need no app.
TARGETS = {source: minimum for _, source, minimum, _ in SEQUENCE}
HOLD = 0.35  # seconds that the last state of a scene stays on screen before the crossfade
MANIFEST = []

# Names that every scene, the stage and the thumbnail use alike.
BASE_MODEL = 'Qwen3-4B'
PROJECT = 'pcb-assistant'
CHAT_MODEL = 'qwen3-4b-pcb-assistant:latest'  # Luntu's default export name: <source model>-<project>


async def start_stage(browser, record_dir):
    ctx = await make_context(browser, record_dir=record_dir)
    await init_context(ctx)
    page = await ctx.new_page()
    page.on('pageerror', lambda e: print('  PAGEERROR', e))
    page.on('console', lambda m: print('  CONSOLE', m.type, m.text) if m.type == 'error' else None)
    t_page = time.monotonic()
    return ctx, page, t_page


async def finish_clip(name, ctx, page, video, t_page, t_ready, trim_start=0.0):
    actions = time.monotonic() - t_ready
    # A scene whose actions ran long gets longer instead of losing its last highlight to the crossfade.
    target = TARGETS[name] if name == 'stinger' else max(TARGETS[name], round(actions + HOLD + XFADE, 2))
    print(f'    · actions end @ +{actions:.2f}s / length {target}s (minimum {TARGETS[name]}s)', flush=True)
    extra = (t_ready + target + 0.9) - time.monotonic()
    if extra > 0:
        await page.wait_for_timeout(int(extra * 1000))
    await ctx.close()
    src = pathlib.Path(await video.path())
    dest = OUT / f'{name}.webm'
    shutil.copy(src, dest)
    MANIFEST.append({
        'name': name, 'file': str(dest), 'target': target,
        'trim_start': round(trim_start, 3),
        'wall_scene_ready': round(t_ready - t_page, 3),
        'size': dest.stat().st_size,
    })
    print(f'[clip] {name}: target={target}s trim={trim_start:.2f}s size={dest.stat().st_size // 1024}KB', flush=True)
    await asyncio.sleep(0.08)


async def reset_state_ctx(browser):
    ctx = await make_context(browser)
    page = await ctx.new_page()
    await page.request.post(APP_URL + 'api/mock/reset')
    await ctx.close()


async def app_scene(browser, name, opts, url, wait_selector):
    recdir = OUT / f'_raw_{name}'
    shutil.rmtree(recdir, ignore_errors=True)
    ctx, page, t_page = await start_stage(browser, recdir)
    await open_stage(page, 'app', opts, app_url=APP_URL + url)
    frame = await get_luntu_frame(page)
    await inject_app_css(frame)
    await frame.wait_for_selector(wait_selector, timeout=15000)
    await page.wait_for_timeout(450)
    t_ready = time.monotonic()
    trim_start = max(0.0, (t_ready - t_page) - 0.08)
    return ctx, page, frame, t_page, t_ready, trim_start


async def scene_terminal(browser):
    opts = {'step': 1, 'title': 'Start Luntu', 'sub': 'loaf run starts Luntu alone; everything else is operated from there.', 'url': 'terminal · loaf'}
    recdir = OUT / '_raw_02-terminal'
    shutil.rmtree(recdir, ignore_errors=True)
    ctx, page, t_page = await start_stage(browser, recdir)
    await open_stage(page, 'terminal', opts)
    t_ready = time.monotonic()
    await page.wait_for_selector('#term-body.done', timeout=9000)
    await page.wait_for_timeout(250)
    await stage_highlight(page, '.term-ready', 'Luntu is ready · open it in the browser', pad=8, opts={'place': 'right'}, wait_ms=260)
    await page.wait_for_timeout(900)
    await finish_clip('02-terminal', ctx, page, page.video, t_page, t_ready)


async def record_overview(browser):
    opts = {'step': 1, 'title': 'Start the chat services', 'sub': 'Luntu\'s Overview starts Ollama, Open WebUI and the training runner, offline.', 'url': 'localhost:3002/luntu/'}
    ctx, page, frame, t_page, t_ready, trim = await app_scene(browser, '02b-overview', opts, '#/system/overview', '[data-testid=service-row]')
    start = frame.get_by_test_id('start-all')
    await frame_cursor_to(page, frame, start, move_ms=300, instant=True)
    await page.wait_for_timeout(420)
    await frame_cursor_to(page, frame, start, click=True, move_ms=20, click_wait=90)
    await frame.wait_for_selector('[data-testid=confirm]', timeout=5000)
    await page.wait_for_timeout(950)
    yes = frame.get_by_test_id('confirm-yes')
    await frame_cursor_to(page, frame, yes, click=True, move_ms=360)
    await page.wait_for_timeout(200)
    await page.evaluate("() => demo.cursorTo(1720, 600)")
    await frame.wait_for_function("() => ['ollama', 'webui'].every((id) => /running/i.test(document.querySelector(`[data-testid=service-row][data-service=${id}]`)?.textContent ?? ''))", timeout=9000)
    await page.wait_for_timeout(350)
    await frame_highlight(page, frame, frame.get_by_test_id('services-chat'), 'Ollama + Open WebUI running · offline', pad=6, opts={'place': 'top'}, wait_ms=300)
    await page.wait_for_timeout(1100)
    await finish_clip('02b-overview', ctx, page, page.video, t_page, t_ready, trim)


async def record_project(browser):
    opts = {'step': 2, 'title': 'Create a training project', 'sub': 'Open Luntu and create a new project for the PCB assistant.', 'url': 'localhost:3002/luntu/'}
    ctx, page, frame, t_page, t_ready, trim = await app_scene(browser, '03-project', opts, '', '[data-testid=new-project]')
    newp = frame.get_by_test_id('new-project')
    await page.wait_for_timeout(350)
    await frame_cursor_to(page, frame, newp, move_ms=300, instant=True)
    await page.wait_for_timeout(260)
    await frame_cursor_to(page, frame, newp, click=True, move_ms=20, click_wait=90)
    await frame.wait_for_selector('[data-testid=project-name]')
    await page.wait_for_timeout(420)
    await zoom_app(page, 1.15, 950, 500)
    await page.wait_for_timeout(950)
    name_in = frame.get_by_test_id('project-name')
    await frame_cursor_to(page, frame, name_in, click=True, move_ms=320)
    await name_in.press_sequentially('pcb-assistant', delay=32)
    await page.wait_for_timeout(180)
    desc_in = frame.locator('dialog input').nth(1)
    await frame_cursor_to(page, frame, desc_in, click=True, move_ms=300)
    await desc_in.press_sequentially('PCB layout Q&A assistant', delay=17)
    await page.wait_for_timeout(220)
    await frame_cursor_to(page, frame, frame.get_by_test_id('project-create'), click=True, move_ms=320)
    await frame.wait_for_selector('[data-testid=dataset-upload]', timeout=10000)
    await page.wait_for_timeout(320)
    await reset_app_zoom(page)
    await page.wait_for_timeout(950)
    await frame_highlight(page, frame, frame.locator('.title-block').first, f'Project created · {PROJECT}', pad=10, opts={'place': 'right'}, wait_ms=360)
    await page.wait_for_timeout(600)
    await finish_clip('03-project', ctx, page, page.video, t_page, t_ready, trim)


async def record_data(browser):
    opts = {'step': 3, 'title': 'Bring in training data', 'sub': 'Upload a text corpus for pre-training and a messages dataset for SFT.', 'url': 'localhost:3002/luntu/'}
    ctx, page, frame, t_page, t_ready, trim = await app_scene(browser, '04-data', opts, '#/trainings/p1', '[data-testid=dataset-upload]')
    host = frame.get_by_test_id('dataset-host-path')
    upload = frame.locator('[data-testid=dataset-upload] button')
    await frame_cursor_to(page, frame, host, move_ms=300, instant=True)
    await page.wait_for_timeout(240)
    await frame_cursor_to(page, frame, host, click=True, move_ms=20, click_wait=90)
    await host.press_sequentially('/var/lib/loaf/datasets/pcb-corpus.jsonl', delay=9)
    await page.wait_for_timeout(140)
    await frame_cursor_to(page, frame, upload, click=True, move_ms=290)
    await page.wait_for_timeout(620)
    await frame_cursor_to(page, frame, host, click=True, move_ms=280)
    await host.press_sequentially('/var/lib/loaf/datasets/pcb-qa.jsonl', delay=9)
    await page.wait_for_timeout(140)
    await frame_cursor_to(page, frame, upload, click=True, move_ms=270)
    await page.wait_for_timeout(780)
    # zoom to the dataset table and highlight the two imported datasets
    await zoom_app(page, 1.10, 830, 445)
    await page.wait_for_timeout(920)
    table = frame.get_by_test_id('datasets-table')
    await frame_highlight(page, frame, table, '2 datasets · 22,360 rows ready', pad=10, opts={'place': 'top'}, wait_ms=260)
    await page.wait_for_timeout(1200)
    await clear_highlight(page)
    await reset_app_zoom(page)
    await page.wait_for_timeout(900)
    rows = frame.get_by_test_id('dataset-row')
    preview_btn = rows.nth(1).get_by_text('Preview')
    await frame_cursor_to(page, frame, preview_btn, click=True, move_ms=360)
    await frame.wait_for_selector('[data-testid=dataset-preview]', timeout=6000)
    await page.wait_for_timeout(600)
    modal = frame.locator('[data-testid=dataset-preview]')
    await frame_highlight(page, frame, modal, 'Sample rows · messages format', pad=11, opts={'place': 'top'}, wait_ms=260)
    await page.wait_for_timeout(1300)
    await finish_clip('04-data', ctx, page, page.video, t_page, t_ready, trim)


async def record_plan(browser):
    opts = {'step': 4, 'title': 'Plan the training pipeline', 'sub': 'Chain continued pre-training and LoRA fine-tuning, each starting from the previous result.', 'url': 'localhost:3002/luntu/'}
    ctx, page, frame, t_page, t_ready, trim = await app_scene(browser, '05-plan', opts, '#/trainings/p1', '[data-testid=recipe-picker]')
    pt = frame.get_by_test_id('recipe-pt-lora')
    await frame_cursor_to(page, frame, pt, move_ms=300, instant=True)
    await page.wait_for_timeout(280)
    await frame_cursor_to(page, frame, pt, click=True, move_ms=20, click_wait=70)
    await frame.wait_for_selector('[data-testid=train-step] [data-testid=step-plan]', timeout=8000)
    await page.wait_for_timeout(700)
    add = frame.get_by_test_id('add-step')
    await frame_cursor_to(page, frame, add, click=True, move_ms=340)
    await frame.wait_for_selector('[data-testid=recipe-sft-lora]', timeout=5000)
    await page.wait_for_timeout(260)
    sft = frame.get_by_test_id('recipe-sft-lora')
    await frame_cursor_to(page, frame, sft, click=True, move_ms=390)
    await frame.wait_for_function("() => document.querySelectorAll('[data-testid=train-step]').length === 2 && document.querySelectorAll('[data-testid=step-plan]').length === 2", timeout=8000)
    await page.wait_for_timeout(700)
    await zoom_app(page, 1.10, 780, 500)
    await page.wait_for_timeout(950)
    step2 = frame.get_by_test_id('train-step').nth(1)
    await frame_highlight(page, frame, step2, 'Continues from step 1 result · SFT on pcb-qa', pad=7, opts={'place': 'top'}, wait_ms=260)
    await page.wait_for_timeout(850)
    await clear_highlight(page)
    await reset_app_zoom(page)
    await page.wait_for_timeout(900)
    await smooth_scroll(frame, '[data-testid=start-all]', offset=560, duration=500)
    await page.wait_for_timeout(250)
    start = frame.get_by_test_id('start-all')
    await frame_highlight(page, frame, start, 'Runs both stages in order', pad=13, opts={'place': 'top'}, wait_ms=200)
    await page.wait_for_timeout(500)
    await frame_cursor_to(page, frame, start, click=True, move_ms=320)
    await frame.wait_for_function("() => document.querySelectorAll('[data-testid=run-card]').length === 2", timeout=8000)
    await page.wait_for_timeout(800)
    cards = frame.get_by_test_id('run-card')
    await frame_highlight(page, frame, cards.nth(0), 'Pipeline started · step 2 waits for step 1', pad=6, opts={'place': 'top'}, wait_ms=260)
    await page.wait_for_timeout(900)
    await finish_clip('05-plan', ctx, page, page.video, t_page, t_ready, trim)


async def record_train(browser, name, step, title, sub, card_index, best_label, pre_highlight=None):
    opts = {'step': step, 'title': title, 'sub': sub, 'url': 'localhost:3002/luntu/'}
    ctx, page, frame, t_page, t_ready, trim = await app_scene(browser, name, opts, '#/trainings/p1', '[data-testid=run-card]')
    cards = frame.locator('[data-testid=run-card]')
    card = cards.nth(card_index)
    link = card.locator('a.link')
    await frame_cursor_to(page, frame, link, move_ms=300, instant=True)
    await page.wait_for_timeout(220)
    if pre_highlight:
        await frame_highlight(page, frame, card, pre_highlight, pad=7, opts={'place': 'top'}, wait_ms=260)
        await page.wait_for_timeout(950)
        await clear_highlight(page)
        await page.wait_for_timeout(150)
    await frame_cursor_to(page, frame, link, click=True, move_ms=20, click_wait=90)
    await page.wait_for_timeout(380)
    await zoom_app(page, 1.12, 830, 470)
    await page.evaluate("() => demo.cursorTo(1700, 330)")
    await frame.wait_for_function("() => document.querySelector('[data-testid=selected-run] [data-testid=run-status]')?.textContent?.trim() === 'succeeded'", timeout=12000)
    await page.wait_for_timeout(420)
    await smooth_scroll(frame, '[data-testid=run-checkpoints]', offset=340, duration=620)
    await page.wait_for_timeout(480)
    rows = frame.locator('[data-testid=run-checkpoints] [data-testid=checkpoint-row]')
    best_row = rows.filter(has=frame.locator('[data-testid=checkpoint-best]')).first
    await frame_highlight(page, frame, best_row, best_label, pad=6, opts={'place': 'top'}, wait_ms=300)
    await page.wait_for_timeout(1400)
    await finish_clip(name, ctx, page, page.video, t_page, t_ready, trim)


async def record_evaluate(browser):
    opts = {'step': 7, 'title': 'Evaluate checkpoints', 'sub': 'Compare train loss, token accuracy and held-out eval scores; the best checkpoint wins.', 'url': 'localhost:3002/luntu/'}
    ctx, page, frame, t_page, t_ready, trim = await app_scene(browser, '08-evaluate', opts, '#/trainings/p1', '[data-testid=run-card]')
    ev = frame.get_by_test_id('stage-evaluate')
    await frame_cursor_to(page, frame, ev, move_ms=330, instant=True)
    await page.wait_for_timeout(260)
    await frame_cursor_to(page, frame, ev, click=True, move_ms=20, click_wait=90)
    await frame.wait_for_selector('[data-testid=checkpoint-table]', timeout=8000)
    await page.wait_for_timeout(500)
    await zoom_app(page, 1.13, 820, 360)
    await page.wait_for_timeout(950)
    rows = frame.locator('[data-testid=checkpoint-row]')
    await frame_cursor_to(page, frame, rows.nth(0).locator('td').nth(1), move_ms=460)
    await page.wait_for_timeout(260)
    best = rows.filter(has=frame.locator('[data-testid=checkpoint-best]')).filter(has_text='300').first.locator('[data-testid=checkpoint-best]')
    await frame_cursor_to(page, frame, best, move_ms=520)
    await page.wait_for_timeout(240)
    best_row = rows.filter(has=frame.locator('[data-testid=checkpoint-best]')).filter(has_text='300').first
    await frame_highlight(page, frame, best_row, 'Best overall · SFT step 300 · eval loss 0.63 · token acc 0.86', pad=7, opts={'place': 'top'}, wait_ms=300)
    await page.wait_for_timeout(1400)
    await finish_clip('08-evaluate', ctx, page, page.video, t_page, t_ready, trim)


async def record_release(browser):
    opts = {'step': 8, 'title': 'Release to chat', 'sub': 'Export the best SFT checkpoint to GGUF Q4_K_M and register it in Ollama.', 'url': 'localhost:3002/luntu/'}
    ctx, page, frame, t_page, t_ready, trim = await app_scene(browser, '09-release', opts, '#/trainings/p1', '[data-testid=run-card]')
    rel = frame.get_by_test_id('stage-release')
    await frame_cursor_to(page, frame, rel, move_ms=330, instant=True)
    await page.wait_for_timeout(260)
    await frame_cursor_to(page, frame, rel, click=True, move_ms=20, click_wait=90)
    await frame.wait_for_selector('[data-testid=export-start]', timeout=8000)
    await frame.wait_for_function("() => { const b=document.querySelector('[data-testid=export-start]'); return b && !b.disabled && document.querySelector('[data-testid=export-check]')?.dataset.reason === 'new'; }", timeout=8000)
    await page.wait_for_timeout(420)
    await zoom_app(page, 1.10, 840, 310)
    await page.wait_for_timeout(920)
    q = frame.get_by_test_id('export-quantization')
    await frame_cursor_to(page, frame, q, click=True, move_ms=340, click_wait=70)
    await q.select_option('Q4_K_M')
    await page.wait_for_timeout(320)
    start = frame.get_by_test_id('export-start')
    await frame_cursor_to(page, frame, start, click=True, move_ms=320)
    await frame.wait_for_selector('[data-testid=export-jobs] [data-testid=run-card]', timeout=8000)
    await page.wait_for_timeout(240)
    card = frame.locator('[data-testid=export-jobs] [data-testid=run-card]').first
    await frame_cursor_to(page, frame, card.locator('a.link'), click=True, move_ms=300, click_wait=90)
    await frame.wait_for_selector('[data-testid=selected-run]', timeout=5000)
    await page.wait_for_timeout(220)
    await reset_app_zoom(page)
    await page.wait_for_timeout(860)
    await smooth_scroll(frame, '[data-testid=selected-run]', offset=250, duration=540)
    await page.evaluate("() => demo.cursorTo(1700, 330)")
    await frame.wait_for_function("() => document.querySelector('[data-testid=selected-run] [data-testid=run-status]')?.textContent?.trim() === 'succeeded'", timeout=10000)
    await page.wait_for_timeout(450)
    await frame_highlight(page, frame, frame.locator('[data-testid=selected-run]'), f'{CHAT_MODEL} · Q4_K_M · ready in Ollama', pad=6, opts={'place': 'top'}, wait_ms=300)
    await page.wait_for_timeout(1500)
    await finish_clip('09-release', ctx, page, page.video, t_page, t_ready, trim)


async def scene_chat(browser):
    opts = {'step': 9, 'title': 'Chat with your model', 'sub': f'In Open WebUI, {CHAT_MODEL} answers from the knowledge it just learned.', 'url': 'localhost:3000'}
    recdir = OUT / '_raw_10-chat'
    shutil.rmtree(recdir, ignore_errors=True)
    ctx, page, t_page = await start_stage(browser, recdir)
    await open_stage(page, 'chat', opts)
    t_ready = time.monotonic()
    await page.wait_for_function("() => window.demo.chatCompletedAt !== undefined", timeout=12000)
    await page.wait_for_timeout(280)
    wbox = await page.locator('.chat-window').bounding_box()
    mbox = await page.locator('.msg.assistant').bounding_box()
    ox = (mbox['x'] + mbox['width'] / 2) - wbox['x']
    oy = (mbox['y'] + mbox['height'] / 2) - wbox['y']
    await page.evaluate("([s, x, y]) => demo.zoomChat(s, x, y)", [1.07, ox, oy])
    await page.wait_for_timeout(900)
    await stage_highlight(page, '.msg.assistant', f'Served by Ollama on this host · {CHAT_MODEL}', pad=10, opts={'place': 'bottom'}, wait_ms=280)
    await page.wait_for_timeout(1200)
    await finish_clip('10-chat', ctx, page, page.video, t_page, t_ready)


# The intro, stinger and outro are pure CSS animation. A live screen recording drops frames on their large blurred
# gradients, so they are rendered frame by frame instead: Playwright's fake clock drives the page timers, every CSS
# animation is paused and set to the frame's time, and each frame is a screenshot. The result is evenly spaced frames.
CINEMATIC_FPS = 50
SYNC_ANIMATIONS = """(t) => {
  for (const a of document.getAnimations()) {
    if (a.__t0 === undefined) a.__t0 = t;
    a.pause();
    a.currentTime = t - a.__t0;
  }
}"""


async def render_cinematic(browser, name, scene):
    frames = OUT / f'_frames_{name}'
    shutil.rmtree(frames, ignore_errors=True)
    frames.mkdir(parents=True)
    ctx = await make_context(browser)
    await init_context(ctx)
    page = await ctx.new_page()
    page.on('pageerror', lambda e: print('  PAGEERROR', e))
    await page.clock.install(time=0)
    await page.goto(STAGE_URL, wait_until='load')
    await page.evaluate("() => document.fonts.ready.then(() => !!window.demo)")
    await page.evaluate("(s) => demo.scene(s)", scene)
    length = TARGETS[name] + 0.5
    count = round(length * CINEMATIC_FPS)
    step = 1000 / CINEMATIC_FPS
    for i in range(count):
        if i:
            await page.clock.run_for(round(step))
        await page.evaluate(SYNC_ANIMATIONS, i * step)
        await page.screenshot(path=str(frames / f'{i:05d}.png'), animations='allow')
    await ctx.close()
    MANIFEST.append({'name': name, 'frames': str(frames), 'fps': CINEMATIC_FPS, 'target': TARGETS[name], 'trim_start': 0.0})
    print(f'[clip] {name}: {count} frames at {CINEMATIC_FPS} fps', flush=True)


async def scene_intro(browser):
    await render_cinematic(browser, '01-intro', 'intro')


async def scene_stinger(browser):
    await render_cinematic(browser, 'stinger', 'stinger')


async def scene_outro(browser):
    await render_cinematic(browser, '11-outro', 'outro')


async def scene_state(browser):
    ctx = await make_context(browser); pg = await ctx.new_page()
    resp = await pg.request.get(APP_URL + 'api/models'); models = (await resp.json())['ollama']
    print('[state] ollama models:', [m['name'] for m in models], flush=True)
    await ctx.close()


# Recorded in this order; app scenes build on the mock state that the scenes before them leave.
SCENES = [
    ('01-intro', scene_intro), ('stinger', scene_stinger), ('02-terminal', scene_terminal), ('02b-overview', record_overview),
    ('03-project', record_project), ('04-data', record_data), ('05-plan', record_plan),
    ('06-pt', lambda b: record_train(b, '06-pt', 5, 'Stage 1: continued pre-training', f'{BASE_MODEL} reads the PCB corpus; the loss falls and the best checkpoint is kept.', 0, 'Best checkpoint · step 570 · eval loss 0.91')),
    ('07-sft', lambda b: record_train(b, '07-sft', 6, 'Stage 2: LoRA fine-tuning', 'SFT on the Q&A pairs starts from the best PT checkpoint and evaluates while it trains.', 1, 'Best checkpoint · step 300 · eval loss 0.63, not the last one', pre_highlight='Starts from the result of step 1')),
    ('08-evaluate', record_evaluate), ('09-release', record_release), ('10-chat', scene_chat), ('11-outro', scene_outro),
]


async def _main(selected):
    names = [n for n, _ in SCENES]
    unknown = [n for n in selected if n not in names]
    if unknown:
        raise SystemExit(f'unknown scene(s) {unknown}; choose from {names}')
    async with async_playwright() as p:
        browser = await p.chromium.launch(args=['--no-sandbox'])
        await reset_state_ctx(browser)
        for name, fn in SCENES:
            if selected and name not in selected:
                continue
            await fn(browser)
            if name == '09-release':
                await scene_state(browser)
        await browser.close()
    manifest_path = OUT / 'manifest.json'
    merged = {c['name']: c for c in (json.loads(manifest_path.read_text()) if selected and manifest_path.exists() else [])}
    merged.update({c['name']: c for c in MANIFEST})
    manifest_path.write_text(json.dumps([merged[n] for n in names if n in merged], indent=2))
    print('WROTE', manifest_path)


if __name__ == '__main__':
    with DemoEnv():
        # Optional scene names record only those (and merge them into the manifest); app scenes need the ones before them.
        asyncio.run(_main(sys.argv[1:]))
