"""Run the API and the UI together, for a single container or a quick local start.

The API listens only on this machine. Only the UI is reachable from outside. If either
process stops, both are stopped, so that the host can restart them together.

PORT sets the UI port (default 8501) and API_PORT the API port (default 8000).
"""

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
STARTUP_SECONDS = 180


def wait_for_api(api: subprocess.Popen, url: str) -> bool:
    deadline = time.monotonic() + STARTUP_SECONDS
    while time.monotonic() < deadline and api.poll() is None:
        try:
            if httpx.get(f"{url}/health", timeout=2).is_success:
                return True
        except httpx.HTTPError:
            time.sleep(1)
    return False


def stop(processes: list[subprocess.Popen]) -> None:
    for process in processes:
        process.terminate()
    for process in processes:
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()


def main() -> int:
    port = os.getenv("PORT", "8501")
    api_port = os.getenv("API_PORT", "8000")
    api_url = f"http://127.0.0.1:{api_port}"
    environment = os.environ | {"API_URL": api_url}

    def run(*arguments: str) -> subprocess.Popen:
        return subprocess.Popen([sys.executable, "-m", *arguments], cwd=ROOT, env=environment)

    # A container is stopped with SIGTERM. Exiting normally lets the cleanup run.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))

    api = run("uvicorn", "app.api.main:app", "--host", "127.0.0.1", "--port", api_port)
    processes = [api]
    try:
        if not wait_for_api(api, api_url):
            print("The API did not start. See the messages above.", file=sys.stderr)
            return 1
        ui_options = ["--server.port", port, "--server.address", "0.0.0.0"]
        processes.append(
            run("streamlit", "run", "ui/streamlit_app.py", "--server.headless", "true", *ui_options)
        )
        while all(process.poll() is None for process in processes):
            time.sleep(1)
        return 1
    finally:
        stop(processes)


if __name__ == "__main__":
    sys.exit(main())
