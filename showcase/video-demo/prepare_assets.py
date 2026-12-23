#!/usr/bin/env python3
"""Copy the host fonts used by the Luntu stage and injected Luntu UI into stage/fonts/."""
import os, shutil, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
FONT_DIR = HERE / 'stage' / 'fonts'
SOURCE = Path(os.environ.get('LOAF_FONT_SOURCE', '/mnt/c/Windows/Fonts'))
FONTS = ['segoeui.ttf', 'seguisb.ttf', 'segoeuib.ttf', 'consolab.ttf', 'CascadiaMono.ttf']


def main():
    FONT_DIR.mkdir(parents=True, exist_ok=True)
    missing = []
    for name in FONTS:
        dst = FONT_DIR / name
        if dst.exists():
            continue
        src = SOURCE / name
        if src.exists():
            shutil.copy2(src, dst)
            print(f'copied {name}')
        else:
            missing.append(name)
    if missing:
        print('missing fonts:', ', '.join(missing))
        print(f'Set LOAF_FONT_SOURCE to a folder containing them (currently {SOURCE}).')
        print('The video was rendered with Segoe UI / Segoe UI Semibold / Segoe UI Bold, Consolas Bold and Cascadia Mono.')
        return 1
    print('all fonts present in', FONT_DIR)
    return 0


if __name__ == '__main__':
    sys.exit(main())
