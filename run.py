"""Launcher for TubeBatch: optionally auto-updates dependencies, starts server, opens browser."""

from __future__ import annotations

import argparse
import socket
import threading
import time
import webbrowser

import updater


def find_free_port(preferred: int = 8765, host: str = "127.0.0.1") -> int:
    for port in range(preferred, preferred + 25):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.bind((host, port))
                return port
            except OSError:
                continue
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
        return int(sock.getsockname()[1])


def open_browser_when_ready(url: str) -> None:
    time.sleep(0.7)
    webbrowser.open(url)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run TubeBatch local web app.")
    parser.add_argument("--port", type=int, default=8765, help="Preferred localhost port")
    parser.add_argument("--no-browser", action="store_true", help="Do not auto-open browser")
    parser.add_argument(
        "--skip-auto-update",
        action="store_true",
        help="Skip startup dependency auto-update even if enabled in settings.json",
    )
    args = parser.parse_args()

    # Run startup auto-update BEFORE importing uvicorn/FastAPI/yt-dlp to avoid Windows file locks
    if not args.skip_auto_update:
        updater.maybe_auto_update_on_startup()

    import uvicorn
    from server import app

    host = "127.0.0.1"
    port = find_free_port(preferred=args.port, host=host)
    url = f"http://{host}:{port}"

    print("=" * 56)
    print(f"  TubeBatch is running at: {url}")
    print("  Close this window or click 'Quit' in the app to stop.")
    print("=" * 56)

    if not args.no_browser:
        threading.Thread(target=open_browser_when_ready, args=(url,), daemon=True).start()

    uvicorn.run(app, host=host, port=port, log_level="warning")


if __name__ == "__main__":
    main()
