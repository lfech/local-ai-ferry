#!/usr/bin/env python3
"""Render the channel banner, profile picture and combined logo into repository data/showcase/."""
import asyncio, functools, http.server, threading
from pathlib import Path
from playwright.async_api import async_playwright
from make_thumbnail import OUT_DIR, STAGE, Quiet

ARTS = [  # (query, width, height, file, transparent background)
    ('banner', 2560, 1440, 'channel-banner.png', False),
    ('avatar', 800, 800, 'channel-profile.png', False),
    ('lockup', 1400, 360, 'channel-logo.png', True),
]


async def render(port):
    async with async_playwright() as p:
        browser = await p.chromium.launch(args=['--no-sandbox'])
        for query, w, h, name, clear in ARTS:
            page = await browser.new_page(viewport={'width': w, 'height': h})
            await page.goto(f'http://127.0.0.1:{port}/channel.html?a={query}', wait_until='networkidle')
            await page.evaluate('() => document.fonts.ready.then(() => true)')
            await page.screenshot(path=str(OUT_DIR / name), omit_background=clear)
            await page.close()
            print('wrote', OUT_DIR / name)
        await browser.close()


def main():
    httpd = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Quiet, directory=str(STAGE)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        asyncio.run(render(httpd.server_address[1]))
    finally:
        httpd.shutdown()


if __name__ == '__main__':
    main()
