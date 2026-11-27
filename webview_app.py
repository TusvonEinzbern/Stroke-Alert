import threading
import time
import urllib.request
import webview
import sys

import config
from main import main as start_flask_engine


def _run_backend():
    for flag in ('--dashboard', '--no-display'):
        if flag not in sys.argv:
            sys.argv.append(flag)
    start_flask_engine()


def wait_for_server(url: str, timeout_sec: float = 20.0) -> bool:
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1.0) as resp:
                if resp.status in (200, 401):
                    return True
        except Exception:
            time.sleep(0.5)
    return False


if __name__ == '__main__':
    backend_thread = threading.Thread(target=_run_backend, daemon=True)
    backend_thread.start()

    base_url = f"http://localhost:{config.DASHBOARD_PORT}"
    wait_for_server(f"{base_url}/api/status", timeout_sec=20.0)

    window = webview.create_window(
        'AI Stroke Detection System',
        base_url,
        width=1280,
        height=800,
        min_size=(1000, 600),
        background_color='#0a0e16'
    )

    webview.start(private_mode=False)
