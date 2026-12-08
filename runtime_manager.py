"""Firefly portable-first engine manager. Does not download or install software."""
import atexit
import os
import shutil
import subprocess
import time
import threading
import json
from pathlib import Path
from urllib.request import build_opener, ProxyHandler

_opener = build_opener(ProxyHandler({}))

ROOT = Path(__file__).resolve().parent
RUNTIME = ROOT / 'runtime'
ENDPOINTS = {'ollama': 'http://127.0.0.1:11434/api/tags', 'voicevox': 'http://127.0.0.1:50021/speakers'}
owned = {}
states = {}
_locks = {name: threading.RLock() for name in ENDPOINTS}
_stop = threading.Event()
_monitor = None
_monitor_lock = threading.Lock()


def healthy(name):
    try:
        with _opener.open(ENDPOINTS[name], timeout=1.5) as response:
            if response.status != 200:
                return False
            data = json.load(response)
            return isinstance(data, dict) and isinstance(data.get("models"), list) if name == "ollama" else isinstance(data, list)
    except (OSError, ValueError, TypeError):
        return False


def executable(name):
    if name == 'ollama':
        options = [RUNTIME/'ollama/ollama.exe', RUNTIME/'ollama/ollama', os.getenv('FIREFLY_OLLAMA_EXE'), Path(os.getenv('LOCALAPPDATA') or ROOT)/'Programs/Ollama/ollama.exe', shutil.which('ollama')]
    elif name == 'voicevox':
        options = [RUNTIME/'voicevox/run.exe', RUNTIME/'voicevox/voicevox_engine.exe', RUNTIME/'voicevox/run', os.getenv('FIREFLY_VOICEVOX_ENGINE_EXE')]
    else:
        raise ValueError('Unknown engine: ' + str(name))
    for item in options:
        if item and Path(item).is_file():
            return str(Path(item).resolve())
    return None


def portable_models_dir():
    # Support the actual portable layout, while retaining compatibility with older packages.
    for directory in (RUNTIME/'models', RUNTIME/'models'/'ollama'):
        if (directory/'manifests').is_dir() and (directory/'blobs').is_dir():
            return directory
    return None


def start(name, wait=None):
    with _locks[name]:
        return _start(name, wait)


def _start(name, wait=None):
    if _stop.is_set():
        return "stopped"
    if healthy(name):
        states[name] = 'ready'
        return 'ready'
    existing = owned.get(name)
    if existing is not None and existing.poll() is None:
        states[name] = "unresponsive"
        return states[name]
    exe = executable(name)
    if not exe:
        states[name] = 'missing'
        print(f'[FIREFLY {name.upper()}] Executable not found', flush=True)
        return 'missing'
    wait = wait if wait is not None else (25 if name == 'ollama' else 60)
    try:
        env = os.environ.copy()
        if name == 'ollama':
            env['OLLAMA_HOST'] = '127.0.0.1:11434'
            models = portable_models_dir()
            if models:
                env['OLLAMA_MODELS'] = str(models)
                print(f'[FIREFLY OLLAMA] Using portable models: {models}', flush=True)
            elif env.get('OLLAMA_MODELS'):
                print('[FIREFLY OLLAMA] Using configured OLLAMA_MODELS', flush=True)
            else:
                print('[FIREFLY OLLAMA] WARNING: Portable models absent; using Ollama default store', flush=True)
        flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0
        cmd = [exe, 'serve'] if name == 'ollama' else [exe]
        print(f'[FIREFLY {name.upper()}] Starting {exe}', flush=True)
        log_dir = RUNTIME / 'logs'
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / (name + '.log')
        if log_path.exists() and log_path.stat().st_size > 5 * 1024 * 1024:
            log_path.replace(log_path.with_suffix('.log.old'))
        with log_path.open('ab') as log:
            log.write(('\n--- startup ' + time.strftime('%Y-%m-%d %H:%M:%S') + ' ---\n').encode())
            log.flush()
            proc = subprocess.Popen(cmd, cwd=str(Path(exe).parent), env=env,
                                    stdout=log, stderr=subprocess.STDOUT,
                                    creationflags=flags)
        owned[name] = proc
        states[name] = 'starting'
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline and not _stop.is_set():
            if healthy(name):
                states[name] = 'ready'
                break
            if proc.poll() is not None:
                states[name] = f'exited ({proc.returncode})'
                break
            _stop.wait(.5)
        if states[name] == 'starting':
            states[name] = 'timeout'
        print(f'[FIREFLY {name.upper()}] {states[name]}', flush=True)
    except OSError as exc:
        states[name] = f'error: {exc}'
        print(f'[FIREFLY {name.upper()}] {states[name]}', flush=True)
    return states[name]


def start_all():
    global _monitor
    result = {name: start(name) for name in ENDPOINTS}
    with _monitor_lock:
        if not _stop.is_set() and (_monitor is None or not _monitor.is_alive()):
            _monitor = threading.Thread(target=_watch, daemon=True, name='FireflyRuntimeWatch')
            _monitor.start()
    return result


def _watch():
    # Restart only after confirmed loss of API and exit of any owned process.
    # Never terminate an external server or an engine that is merely busy.
    delay = 5
    while not _stop.wait(delay):
        try:
            if healthy('ollama'):
                delay = 5
                continue
            if _stop.wait(2):
                break
            result = start('ollama')
            delay = 5 if result == 'ready' else min(delay * 2, 60)
        except Exception as exc:
            print('[FIREFLY OLLAMA] Monitor:', exc, flush=True)
            delay = min(delay * 2, 60)


def status():
    result = {}
    for name in ENDPOINTS:
        exe = executable(name)
        proc = owned.get(name)
        result[name] = {
            'state': 'ready' if healthy(name) else ('unavailable' if states.get(name) == 'ready' else states.get(name, 'unavailable')),
            'managed': proc is not None and proc.poll() is None,
            'bundled': bool(exe and Path(exe).is_relative_to(RUNTIME)),
        }
    return result


def stop_owned():
    _stop.set()
    for name in ENDPOINTS:
        with _locks[name]:
            proc = owned.pop(name, None)
            if proc is not None and proc.poll() is None:
                try:
                    proc.terminate()
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=3)
                except OSError:
                    pass

atexit.register(stop_owned)
