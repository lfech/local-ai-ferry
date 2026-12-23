#!/usr/bin/env python3
"""Render the 1280x720 YouTube thumbnail into repository data/showcase/."""
import asyncio, functools, http.server, threading
from pathlib import Path
from PIL import Image
from playwright.async_api import async_playwright

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
STAGE = HERE / 'stage'
OUT_DIR = REPO_ROOT / 'data' / 'showcase'
OUT_DIR.mkdir(parents=True, exist_ok=True)


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


async def render(port, png):
    async with async_playwright() as p:
        browser = await p.chromium.launch(args=['--no-sandbox'])
        ctx = await browser.new_context(viewport={'width': 1280, 'height': 720}, device_scale_factor=1)
        page = await ctx.new_page()
        await page.goto(f'http://127.0.0.1:{port}/thumbnail.html', wait_until='networkidle')
        await page.evaluate('() => document.fonts.ready.then(() => true)')
        await page.wait_for_timeout(250)
        info = await page.evaluate("""() => {
          const r = (s) => { const e = document.querySelector(s); if (!e) return null; const b = e.getBoundingClientRect(); return [Math.round(b.x), Math.round(b.y), Math.round(b.width), Math.round(b.height)]; };
          return { scroll: [document.documentElement.scrollWidth, document.documentElement.scrollHeight], left: r('.left'), logo: r('.logo-card'), steps: r('.steps'), pills: r('.pill-row'), own: r('.t-own'), tag: r('.corner-tag'), headline: r('.headline'), chips: [...document.querySelectorAll('.float-chip')].map(e => { const b = e.getBoundingClientRect(); return [Math.round(b.x), Math.round(b.y), Math.round(b.width), Math.round(b.height)]; }) };
        }""")
        await page.screenshot(path=str(png), type='png')
        await browser.close()
        return info


def main():
    handler = functools.partial(Quiet, directory=str(STAGE))
    httpd = http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    png = OUT_DIR / 'loaf-luntu-workflow-demo-thumbnail.png'
    jpg = OUT_DIR / 'loaf-luntu-workflow-demo-thumbnail.jpg'
    try:
        info = asyncio.run(render(port, png))
    finally:
        httpd.shutdown()
    im = Image.open(png).convert('RGB')
    im.save(jpg, 'JPEG', quality=93, subsampling=0, optimize=True)
    print('layout:', info)
    print('wrote', png, round(png.stat().st_size / 1024), 'KB')
    print('wrote', jpg, round(jpg.stat().st_size / 1024), 'KB')


if __name__ == '__main__':
    main()
