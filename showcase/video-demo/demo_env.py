import os, shutil, signal, socket, subprocess, sys, time, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
WORKDIR = Path(os.environ.get('LOAF_DEMO_WORKDIR', HERE / '.work' / 'luntu-web'))
NODE_BIN = os.environ.get('NODE_BIN') or shutil.which('node')
NODE = Path(NODE_BIN) if NODE_BIN else None


WEB_SRC = REPO_ROOT / 'python-package' / 'src' / 'loaf' / 'data' / 'docker' / 'luntu' / 'web'
STAMP = WORKDIR / '.demo-source-stamp'


def _source_stamp():
    """Newest modification time and file count of the Luntu web source (without its mock): a changed app rebuilds."""
    files = [p for p in WEB_SRC.rglob('*') if p.is_file() and not ({'node_modules', 'build', '.svelte-kit', 'mock'} & set(p.relative_to(WEB_SRC).parts))]
    return f"{max((p.stat().st_mtime_ns for p in files), default=0)}:{len(files)}"


def prepare_workdir(log=print):
    """Build the current Luntu web app into WORKDIR when its source changed, and sync the demo mock files."""
    stamp = _source_stamp()
    built = (WORKDIR / 'build' / 'index.html').exists() and STAMP.exists() and STAMP.read_text() == stamp
    if not built or os.environ.get('LOAF_DEMO_REBUILD') == '1':
        log(f'[prepare] copying Luntu web source from {WEB_SRC}')
        WORKDIR.mkdir(parents=True, exist_ok=True)
        shutil.copytree(WEB_SRC, WORKDIR, dirs_exist_ok=True, ignore=shutil.ignore_patterns('node_modules', 'build', '.svelte-kit', 'mock'))
        npm = str(NODE.parent / 'npm') if NODE else shutil.which('npm')
        env = os.environ.copy()
        if NODE:
            env['PATH'] = str(NODE.parent) + os.pathsep + env.get('PATH', '')
        if not (WORKDIR / 'node_modules').exists():
            if not npm or not Path(npm).exists():
                raise RuntimeError('npm not found: put Node.js 22 + npm on PATH, set NODE_BIN, or provide node_modules in ' + str(WORKDIR))
            log('[prepare] npm ci')
            subprocess.run([npm, 'ci', '--no-audit', '--no-fund'], cwd=WORKDIR, env=env, check=True)
        log('[prepare] vite build')
        subprocess.run([str(NODE) if NODE else 'node', 'node_modules/vite/bin/vite.js', 'build'], cwd=WORKDIR, env=env, check=True)
        STAMP.write_text(stamp)
    mock_dir = WORKDIR / 'mock'
    mock_dir.mkdir(parents=True, exist_ok=True)
    for name in ('server-demo.mjs', 'fixtures-demo.json', 'system.mjs'):
        shutil.copy2(HERE / 'mock' / name, mock_dir / name)


class DemoEnv:
    """Starts the accelerated Luntu mock server and the stage asset server."""

    def __init__(self):
        self.procs = []

    def __enter__(self):
        if not NODE:
            raise RuntimeError('Node.js not found. Put node on PATH or set NODE_BIN=/path/to/node.')
        for port in (8787, 8899):
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                try:
                    probe.bind(('127.0.0.1', port))
                except OSError:
                    raise RuntimeError(f'port {port} is already in use; stop the process using it before recording')
        prepare_workdir()
        env = os.environ.copy()
        env['PORT'] = '8787'
        self.procs.append(subprocess.Popen(
            [str(NODE), 'mock/server-demo.mjs'], cwd=WORKDIR, env=env,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True))
        self.procs.append(subprocess.Popen(
            [sys.executable, '-m', 'http.server', '8899', '--bind', '127.0.0.1', '--directory', str(HERE / 'stage')],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True))
        for url in ['http://127.0.0.1:8787/luntu/', 'http://127.0.0.1:8899/index.html']:
            ok = False
            for _ in range(100):
                try:
                    with urllib.request.urlopen(url, timeout=0.5) as r:
                        if r.status == 200:
                            ok = True
                            break
                except Exception:
                    time.sleep(0.1)
            if not ok:
                self.__exit__()
                raise RuntimeError('server did not start: ' + url)
        return self

    def __exit__(self, *exc):
        for p in self.procs:
            try:
                os.killpg(p.pid, signal.SIGTERM)
            except Exception:
                pass
        for p in self.procs:
            try:
                p.wait(timeout=3)
            except Exception:
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except Exception:
                    pass
        self.procs = []
