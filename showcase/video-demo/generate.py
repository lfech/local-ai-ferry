#!/usr/bin/env python3
"""Run the whole showcase video pipeline: fonts -> record -> soundtrack -> final video -> thumbnail."""
import os, subprocess, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def run(script, env=None):
    print(f'\n=== {script} ===', flush=True)
    subprocess.run([sys.executable, str(HERE / script)], cwd=HERE, env=env or os.environ.copy(), check=True)


def main():
    env = os.environ.copy()
    env.setdefault('FFMPEG', 'ffmpeg')
    env.setdefault('FFPROBE', 'ffprobe')
    # prepare_assets may return 1 when fonts are missing; continue so a user with
    # system fallback fonts can still render, but show the warning clearly.
    subprocess.run([sys.executable, str(HERE / 'prepare_assets.py')], cwd=HERE, env=env, check=False)
    run('record_demo.py', env)
    run('make_audio.py', env)
    run('build_video.py', env)
    run('make_thumbnail.py', env)


if __name__ == '__main__':
    main()
