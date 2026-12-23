import asyncio, base64, os, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
STAGE_DIR = HERE / 'stage'
FONT_DIR = Path(os.environ.get('LOAF_DEMO_FONT_DIR', STAGE_DIR / 'fonts'))
STAGE_URL = 'http://127.0.0.1:8899/index.html'
APP_URL = 'http://127.0.0.1:8787/luntu/'
SCALE = 1600 / 1440


def _font_faces():
    faces = [
        ('segoeui.ttf', 'Luntu Sans', '400'),
        ('seguisb.ttf', 'Luntu Sans', '500 600'),
        ('segoeuib.ttf', 'Luntu Sans', '700 900'),
        ('CascadiaMono.ttf', 'Luntu Mono', '400'),
        ('consolab.ttf', 'Luntu Mono', '700'),
    ]
    out = []
    for filename, family, weight in faces:
        path = FONT_DIR / filename
        if not path.exists():
            continue
        data = base64.b64encode(path.read_bytes()).decode()
        out.append(
            f"@font-face {{ font-family: '{family}'; src: url(data:font/ttf;base64,{data}) format('truetype'); "
            f"font-weight: {weight}; font-style: normal; font-display: block; }}"
        )
    return '\n'.join(out)


def _build_inject_css():
    return _font_faces() + r"""
:root { --sans: 'Luntu Sans', 'Segoe UI', sans-serif !important; --mono: 'Luntu Mono', 'Cascadia Mono', Consolas, monospace !important; }
body, button, input, select, textarea { font-family: var(--sans) !important; }
code, pre, .mono { font-family: var(--mono) !important; }
main .page { width: 91% !important; padding: 20px 24px 48px !important; gap: 14px !important; }
main::-webkit-scrollbar, .log::-webkit-scrollbar, .flush::-webkit-scrollbar { width: 8px; height: 8px; }
main::-webkit-scrollbar-thumb, .log::-webkit-scrollbar-thumb, .flush::-webkit-scrollbar-thumb { background: rgba(255,255,255,.14); border-radius: 4px; }
main::-webkit-scrollbar-track, .log::-webkit-scrollbar-track, .flush::-webkit-scrollbar-track { background: transparent; }
.panel > form.dl, [data-testid="dataset-generate"], .panel > p.muted.small { display: none !important; }
.up pre.sample, .up > p.muted.small { display: none !important; }
.up { gap: 8px !important; }
[data-testid="recipe-pt-qlora"], [data-testid="recipe-pt-full"], [data-testid="recipe-sft-qlora"], [data-testid="recipe-sft-full"], [data-testid="recipe-dpo-qlora"], [data-testid="recipe-dpo-full"], [data-testid="recipe-simpo-lora"], [data-testid="recipe-cpo-lora"], [data-testid="recipe-kto-lora"] { display: none !important; }
.page .next { display: none !important; }
"""


INJECT_CSS = _build_inject_css()


def make_context(browser, record_dir=None):
    kw = dict(viewport={'width': 1920, 'height': 1080}, color_scheme='dark', device_scale_factor=1)
    if record_dir:
        kw['record_video_dir'] = str(record_dir)
        kw['record_video_size'] = {'width': 1920, 'height': 1080}
    return browser.new_context(**kw)


async def init_context(context):
    await context.add_init_script("try{localStorage.setItem('luntu-theme','dark')}catch(e){}")


async def open_stage(page, scene, opts=None, app_url=None, navigate=True):
    if navigate:
        await page.goto(STAGE_URL, wait_until='load')
    await page.wait_for_function("() => !!window.demo")
    opts = dict(opts or {})
    if app_url:
        opts['appUrl'] = app_url
    await page.evaluate("([s, o]) => demo.scene(s, o)", [scene, opts])


async def get_luntu_frame(page, timeout=20.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        frames = [f for f in page.frames if '/luntu/' in f.url]
        if frames:
            f = frames[-1]
            try:
                ok = await f.evaluate("() => document.readyState === 'complete' && !!document.querySelector('main')")
                if ok:
                    return f
            except Exception:
                pass
        await asyncio.sleep(0.1)
    raise RuntimeError('Luntu frame did not load; frames=' + str([f.url for f in page.frames]))


async def inject_app_css(frame):
    await frame.add_style_tag(content=INJECT_CSS)
    await frame.evaluate("() => document.fonts.ready.then(() => true)")
    await frame.evaluate("() => { try { document.documentElement.dataset.theme = 'dark'; } catch (e) {} }")


async def frame_cursor_to(page, frame, locator, click=False, move_ms=380, instant=False, click_wait=140):
    # Playwright already reports iframe element boxes in the stage viewport,
    # including the iframe's CSS scale and any app zoom transform.
    box = await locator.bounding_box()
    if not box:
        raise RuntimeError('locator has no bounding box')
    x = box['x'] + box['width'] / 2
    y = box['y'] + box['height'] / 2
    await page.evaluate("([x, y, instant]) => demo.cursorTo(x, y, instant)", [x, y, instant])
    if not instant:
        await page.wait_for_timeout(move_ms)
    if click:
        await page.evaluate("([x, y]) => demo.clickAt(x, y)", [x, y])
        await locator.click()
        await page.wait_for_timeout(click_wait)


async def zoom_app(page, scale, iframe_x=720, iframe_y=405):
    # transform-origin is in app-window local coordinates (1600x900 for a 1440x810 iframe)
    ox = iframe_x * (1600.0 / 1440.0)
    oy = iframe_y * (1600.0 / 1440.0)
    await page.evaluate("([s, x, y]) => demo.zoomApp(s, x, y)", [scale, ox, oy])


async def reset_app_zoom(page):
    await page.evaluate("() => demo.resetZoom()")


async def frame_stage_rect(page, frame, locator, pad=0):
    # Bounding boxes from an iframe locator are already in stage viewport pixels.
    box = await locator.bounding_box()
    if not box:
        raise RuntimeError('locator has no bounding box')
    ibox = await page.locator('#app-frame').bounding_box()
    scale = ibox['width'] / 1440.0
    p = pad * scale
    return {'x': box['x'] - p, 'y': box['y'] - p, 'width': box['width'] + 2 * p, 'height': box['height'] + 2 * p}


async def frame_highlight(page, frame, locator, label='', pad=8, opts=None, wait_ms=260):
    r = await frame_stage_rect(page, frame, locator, pad)
    o = dict(opts or {})
    await page.evaluate("([x, y, w, h, label, o]) => demo.highlightRect(x, y, w, h, label, o)",
                        [r['x'], r['y'], r['width'], r['height'], label, o])
    if wait_ms:
        await page.wait_for_timeout(wait_ms)


async def stage_highlight(page, selector, label='', pad=8, opts=None, wait_ms=260):
    el = page.locator(selector).first
    box = await el.bounding_box()
    if not box:
        raise RuntimeError('stage locator has no bounding box: ' + selector)
    r = {'x': box['x'] - pad, 'y': box['y'] - pad, 'width': box['width'] + 2 * pad, 'height': box['height'] + 2 * pad}
    o = dict(opts or {})
    await page.evaluate("([x, y, w, h, label, o]) => demo.highlightRect(x, y, w, h, label, o)",
                        [r['x'], r['y'], r['width'], r['height'], label, o])
    if wait_ms:
        await page.wait_for_timeout(wait_ms)


async def clear_highlight(page):
    await page.evaluate("() => demo.clearHighlight()")


async def smooth_scroll(frame, selector=None, offset=0, duration=380, top=None):
    await frame.evaluate("""([sel, off, dur, topVal]) => new Promise(resolve => {
        const main = document.querySelector('main');
        if (!main) return resolve();
        let target = topVal;
        if (target === null || target === undefined) {
            const el = sel ? document.querySelector(sel) : null;
            if (!el) return resolve();
            const r = el.getBoundingClientRect();
            const mr = main.getBoundingClientRect();
            target = main.scrollTop + (r.top - mr.top) - off;
        }
        target = Math.max(0, Math.min(target, main.scrollHeight - main.clientHeight));
        const start = main.scrollTop, delta = target - start, t0 = performance.now();
        const ease = t => t < .5 ? 4*t*t*t : 1 - Math.pow(-2*t + 2, 3) / 2;
        if (dur <= 0 || Math.abs(delta) < 1) { main.scrollTop = target; return resolve(); }
        const step = now => {
            const p = Math.min(1, (now - t0) / dur);
            main.scrollTop = start + delta * ease(p);
            if (p < 1) requestAnimationFrame(step); else resolve();
        };
        requestAnimationFrame(step);
    })""", [selector, offset, duration, top])
