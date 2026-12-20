"""SwingTrainer desktop app: starts the local server and opens it in a desktop window.

    .venv\\Scripts\\pythonw.exe app.py            desktop window (server stops when you close it)
    .venv\\Scripts\\python.exe  app.py --server   server only, e.g. for the range (Ctrl+C to stop)
"""
import argparse
import socket
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PORT = 8765

if sys.stdout is None:   # started with pythonw (no console): log to a file instead
    (ROOT / "data").mkdir(exist_ok=True)
    sys.stdout = sys.stderr = open(ROOT / "data" / "app.log", "a", buffering=1, encoding="utf-8")


def port_open(host, port):
    with socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex((host, port)) == 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", action="store_true", help="run the server without a window")
    ap.add_argument("--host", default="0.0.0.0", help="use 127.0.0.1 to block phones and other devices")
    ap.add_argument("--port", type=int, default=PORT)
    args = ap.parse_args()
    url = f"http://127.0.0.1:{args.port}/"

    server = None
    if not port_open("127.0.0.1", args.port):   # reuse a server that is already running
        import uvicorn
        from server import app
        server = uvicorn.Server(uvicorn.Config(app, host=args.host, port=args.port, log_level="warning"))
        if args.server:
            print(f"SwingTrainer server on {url}  (Ctrl+C to stop)")
            server.run()
            return
        threading.Thread(target=server.run, daemon=True).start()
        for _ in range(100):
            if port_open("127.0.0.1", args.port):
                break
            time.sleep(0.1)
    elif args.server:
        print(f"SwingTrainer is already running on {url}")
        return

    import webview
    webview.create_window("SwingTrainer", url, width=1440, height=920, min_size=(900, 600))
    webview.start()
    if server:
        server.should_exit = True


if __name__ == "__main__":
    main()
