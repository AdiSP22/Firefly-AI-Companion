"""Windows desktop host with switchable Full and Floating companion windows."""
import threading
import socket
from pathlib import Path
import random
import os
import subprocess
import shutil as shellshutil
import ctypes
import ctypes.wintypes
import time
import json
import requests
import uvicorn
import webview
import runtime_manager

HOST = 'http://127.0.0.1:8000'
ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)
STARTUP_ERROR = []
windows = {}
roam = {'enabled': False, 'moving': False, 'speed': 52, 'dx': 0, 'dy': 0, 'motion_seq': 0}
roam_lock = threading.Lock()
services = {}
shutdown_requested = threading.Event()
backend_server = None
window_closed = {'full': False, 'floating': False}


def local_service(url):
    try:
        return requests.get(url, timeout=1.3).ok
    except requests.RequestException:
        return False

def ensure_local_services():
    services.update(runtime_manager.start_all())


def desktop_area():
    # Primary monitor bounds. Supports negative coordinates when user manually drags.
    if os.name != 'nt': return (0,0,1920,1080)
    u = ctypes.windll.user32
    try: u.SetProcessDPIAware()
    except Exception: pass
    return (0,0,int(u.GetSystemMetrics(0)),int(u.GetSystemMetrics(1)))

def floating_hwnd():
    """Find native pywebview window without relying on stale webview geometry."""
    if os.name != 'nt': return None
    user32 = ctypes.windll.user32
    found = []
    callback_type = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def callback(hwnd, _):
        if not user32.IsWindowVisible(hwnd): return True
        n = user32.GetWindowTextLengthW(hwnd)
        if n < 1: return True
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        if buf.value == 'Firefly Floating Companion': found.append(hwnd)
        return True
    cb = callback_type(callback)
    user32.EnumWindows(cb, 0)
    return found[0] if found else None


def roam_worker():
    """Move native HWND with Win32 SetWindowPos, report diagnostics to UI."""
    target = None
    last_hwnd = None
    last_log = 0
    last_tick = time.monotonic()
    while not shutdown_requested.is_set():
        if shutdown_requested.wait(0.02):
            break
        now = time.monotonic()
        dt = min(0.10, max(0.005, now-last_tick))
        last_tick = now
        if not roam['enabled']:
            roam['moving'] = False
            target = None
            continue
        try:
            if os.name != 'nt':
                raise RuntimeError('Desktop roaming hanya mendukung Windows.')
            user32 = ctypes.windll.user32
            hwnd = floating_hwnd()
            if not hwnd:
                roam['moving'] = False
                roam['detail'] = 'Menunggu Floating Window terlihat (native HWND tidak ditemukan).'
                if time.monotonic() - last_log > 5:
                    print('[FIREFLY ROAMING] ' + roam['detail'], flush=True)
                    last_log = time.monotonic()
                continue
            rect = ctypes.wintypes.RECT()
            if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                raise ctypes.WinError()
            x, y = rect.left, rect.top
            width, height = rect.right-x, rect.bottom-y
            left, top, right, bottom = desktop_area()
            maxx, maxy = max(left, right-width), max(top, bottom-height)
            if hwnd != last_hwnd:
                target = None
                last_hwnd = hwnd
            if target is None or abs(target[0]-x)+abs(target[1]-y) < 8:
                target = (random.randint(left,maxx), random.randint(top,maxy))
                roam['moving'] = False
                roam['detail'] = 'Memilih tujuan baru'
                time.sleep(random.uniform(0.4,1.0))
                continue
            dx, dy = target[0]-x, target[1]-y
            distance = (dx*dx+dy*dy)**0.5
            step = min(distance, max(0.5, roam['speed'] * dt))
            nx = max(left,min(maxx,round(x+dx/distance*step)))
            ny = max(top,min(maxy,round(y+dy/distance*step)))
            SWP_NOSIZE = 0x0001
            SWP_NOZORDER = 0x0004
            SWP_NOACTIVATE = 0x0010
            if not user32.SetWindowPos(hwnd,0,nx,ny,0,0,SWP_NOSIZE|SWP_NOZORDER|SWP_NOACTIVATE):
                raise ctypes.WinError()
            roam['moving'] = True
            roam['dx'], roam['dy'] = nx-x, ny-y
            roam['motion_seq'] += 1
            roam['detail'] = f'Bergerak: {nx}, {ny} menuju {target}'
            roam['error'] = ''
        except Exception as exc:
            roam['moving'] = False
            roam['enabled'] = False
            roam['error'] = f'{type(exc).__name__}: {exc}'
            roam['detail'] = 'Gagal'
            print('[FIREFLY ROAMING ERROR]', roam['error'], flush=True)
            target = None


def serve():
    global backend_server
    try:
        from app.main import app
        config = uvicorn.Config(app, host='127.0.0.1', port=8000, log_level='warning')
        backend_server = uvicorn.Server(config)
        backend_server.run()
    except (Exception, SystemExit) as exc:
        STARTUP_ERROR.append(f'{type(exc).__name__}: {exc}')


def request_shutdown():
    """Idempotent stop for Firefly-owned workers; do not kill shared engines."""
    if shutdown_requested.is_set():
        return
    shutdown_requested.set()
    roam['enabled'] = False
    roam['moving'] = False
    try:
        from app import proactive_companion, pc_awareness
        proactive_companion.stop()
        pc_awareness.stop()
    except Exception as exc:
        print('[FIREFLY SHUTDOWN] Worker stop warning:', exc, flush=True)
    if backend_server is not None:
        backend_server.should_exit = True


def window_was_closed(name):
    window_closed[name] = True
    if name == 'full':
        request_shutdown()
        if not window_closed['floating'] and 'floating' in windows:
            try: windows['floating'].destroy()
            except Exception: pass
    elif all(window_closed.values()):
        request_shutdown()


def js_string(value):
    return json.dumps(str(value), ensure_ascii=False)


class CompanionBridge:
    def begin_manual_drag(self):
        if os.getenv('FIREFLY_CREATOR_MODE') != '1' or os.name != 'nt':
            return {'ok': False}
        hwnd = floating_hwnd()
        if not hwnd:
            return {'ok': False}
        u = ctypes.windll.user32
        point = ctypes.wintypes.POINT()
        rect = ctypes.wintypes.RECT()
        if not u.GetCursorPos(ctypes.byref(point)) or not u.GetWindowRect(hwnd, ctypes.byref(rect)):
            return {'ok': False}
        roam['enabled'] = False
        roam['moving'] = False
        def drag():
            while u.GetAsyncKeyState(1) & 0x8000 and not shutdown_requested.wait(.016):
                pos = ctypes.wintypes.POINT()
                if u.GetCursorPos(ctypes.byref(pos)):
                    u.SetWindowPos(hwnd, 0, rect.left + pos.x-point.x, rect.top + pos.y-point.y, 0, 0, 0x15)
        threading.Thread(target=drag, daemon=True).start()
        return {'ok': True}

    def switch_mode(self, mode):
        if mode == 'floating':
            windows['floating'].show()
            roam['visible'] = True
            windows['full'].hide()
            try: windows['floating'].evaluate_js('window.ffRefreshFloating?.()')
            except Exception: pass
        elif mode == 'full':
            windows['full'].show()
            roam['enabled'] = False
            windows['floating'].hide()
            roam['visible'] = False
        return {'mode': mode}

    def set_roaming(self, enabled, speed=52):
        roam['enabled'] = bool(enabled)
        roam['error'] = ''
        roam['detail'] = 'Roaming diaktifkan' if enabled else 'Roaming dihentikan'
        print('[FIREFLY ROAMING]', roam['detail'], flush=True)
        roam['speed'] = max(15, min(120, int(speed)))
        return self.get_companion_status()

    def get_motion_status(self):
        """Fast bridge endpoint, deliberately avoids Ollama/VOICEVOX network probes."""
        return {'enabled': bool(roam['enabled']), 'moving': bool(roam['moving']),
                'dx': roam.get('dx', 0), 'dy': roam.get('dy', 0),
                'seq': roam.get('motion_seq', 0)}

    def get_companion_status(self):
        return {'roaming': roam['enabled'], 'moving': roam['moving'], 'error': roam.get('error', ''), 'detail': roam.get('detail', 'Belum mulai'),
                'ollama': runtime_manager.status()['ollama']['state'],
                'voicevox': runtime_manager.status()['voicevox']['state'], 'runtime': runtime_manager.status()}

    def check_hermes_gateway(self):
        """Read-only Hermes transport check through the desktop bridge, no HTTP login."""
        try:
            from app.hermes_bridge import gateway_direct_check
            result = gateway_direct_check()
            return {'bridge_version': '3F.6.2c', 'gateway': result,
                    'execution_enabled': False, 'approval_mode': 'B'}
        except Exception as exc:
            return {'bridge_version': '3F.6.2c', 'gateway': {
                'ok': False, 'reason': 'Pemeriksaan gagal: ' + type(exc).__name__,
                'task_executed': False}, 'execution_enabled': False}

    def send_message(self, message):
        message = str(message).strip()[:8000]
        if not message:
            return {'ok': False}
        script = f'''(function(){{const i=document.getElementById('input');const b=document.getElementById('send');if(i&&b){{i.value={js_string(message)};b.click();}}}})();'''
        windows['full'].evaluate_js(script)
        return {'ok': True}

    def mirror_message(self, who, message):
        if who not in ('user', 'ai'):
            return {'ok': False}
        script = f'window.receiveFireflyMessage?.({js_string(who)}, {js_string(message)});'
        try:
            windows['floating'].evaluate_js(script)
        except Exception:
            pass
        return {'ok': True}


def install_gateway_check_ui():
    """Add a small read-only check control to the main desktop window."""
    script = r"""
(function () {
  if (document.getElementById('firefly-hermes-gateway-check')) return;
  const button = document.createElement('button');
  button.id = 'firefly-hermes-gateway-check';
  button.type = 'button';
  button.textContent = 'Cek Hermes Gateway';
  button.setAttribute('aria-label', 'Periksa koneksi Hermes Gateway');
  Object.assign(button.style, {
    position: 'fixed', right: '14px', bottom: '14px', zIndex: '2147483647',
    padding: '8px 12px', borderRadius: '10px', border: '1px solid #8b91b8',
    background: '#24273b', color: '#fff', fontSize: '12px', cursor: 'pointer',
    boxShadow: '0 2px 12px #0005'
  });
  const output = document.createElement('div');
  output.id = 'firefly-hermes-gateway-result';
  output.setAttribute('role', 'status');
  Object.assign(output.style, {
    display: 'none', position: 'fixed', right: '14px', bottom: '56px',
    zIndex: '2147483647', maxWidth: '340px', padding: '12px',
    borderRadius: '10px', background: '#24273b', color: '#fff',
    fontSize: '12px', whiteSpace: 'pre-wrap', overflowWrap: 'anywhere',
    boxShadow: '0 2px 16px #0008'
  });
  button.onclick = async function () {
    button.disabled = true;
    button.textContent = 'Memeriksa...';
    output.style.display = 'block';
    output.textContent = 'Menghubungi Hermes Gateway (maksimal sekitar 18 detik)...';
    try {
      const result = await window.pywebview.api.check_hermes_gateway();
      const g = result.gateway || {};
      output.textContent = g.ok
        ? 'Gateway terhubung.\nACP source: ' + !!g.acp_source +
          '\nApproval capability: ' + !!g.approval_capability +
          '\nEksekusi tools: NONAKTIF'
        : 'Gateway belum terhubung.\n' + (g.reason || 'Alasan tidak tersedia');
    } catch (error) {
      output.textContent = 'Pemeriksaan gagal. Pastikan aplikasi Firefly telah siap.';
    } finally {
      button.disabled = false;
      button.textContent = 'Cek Hermes Gateway';
    }
  };
  document.body.appendChild(output);
  document.body.appendChild(button);
})();
"""
    try:
        windows['full'].evaluate_js(script)
    except Exception as exc:
        print('[FIREFLY GATEWAY UI] Tidak dapat menampilkan tombol:', type(exc).__name__, flush=True)


if __name__ == '__main__':
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            if os.name == 'nt':
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            probe.bind(('127.0.0.1', 8000))
    except OSError:
        message = 'Port 8000 masih digunakan. Tutup Firefly dan server web lama, lalu coba lagi. Tidak ada proses yang dihentikan otomatis.'
        if os.name == 'nt': ctypes.windll.user32.MessageBoxW(None, message, 'Firefly Startup', 0x10)
        raise SystemExit(message)
    worker = threading.Thread(target=serve, daemon=True)
    worker.start()
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        if STARTUP_ERROR or not worker.is_alive(): break
        try:
            response = requests.get(HOST + '/api/auth/runtime-check', timeout=1)
            if response.ok and response.json() == {'version': '2.1.1', 'pid': os.getpid()}:
                break
        except (requests.RequestException, ValueError):
            pass
        time.sleep(.25)
    else:
        STARTUP_ERROR.append('Timeout verifikasi backend')
    if STARTUP_ERROR or not worker.is_alive():
        message = 'Backend Firefly gagal: ' + ('; '.join(STARTUP_ERROR) or 'Server berhenti')
        request_shutdown()
        if os.name == 'nt': ctypes.windll.user32.MessageBoxW(None, message, 'Firefly Startup', 0x10)
        raise SystemExit(message)
    threading.Thread(target=ensure_local_services, daemon=True).start()
    threading.Thread(target=roam_worker, daemon=True).start()

    bridge = CompanionBridge()
    windows['full'] = webview.create_window('Firefly AI Companion', HOST, width=1250, height=820, min_size=(860, 600), background_color="#091b2b", js_api=bridge)
    windows['floating'] = webview.create_window('Firefly Floating Companion', HOST + '/static/floating.html', width=370, height=690, frameless=True, easy_drag=os.getenv("FIREFLY_CREATOR_MODE") != "1", transparent=os.getenv("FIREFLY_FLOATING_TRANSPARENT", "0") == "1", background_color="#091b2b", on_top=True, hidden=True, js_api=bridge)
    windows['full'].events.loaded += install_gateway_check_ui
    windows['full'].events.closed += lambda: window_was_closed('full')
    windows['floating'].events.closed += lambda: window_was_closed('floating')
    try:
        devtools = os.environ.get('FIREFLY_DEVTOOLS', '').strip().lower() in ('1', 'true', 'yes')
        webview.start(gui='edgechromium', debug=devtools)
    finally:
        request_shutdown()
        runtime_manager.stop_owned()
