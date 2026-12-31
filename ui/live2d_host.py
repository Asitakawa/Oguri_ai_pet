"""WebView2 host process for the Live2D renderer."""
from __future__ import annotations

import argparse
import json
import os
import socketserver
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


class _AssetHandler(SimpleHTTPRequestHandler):
    def __init__(self, request, client_address, server, *, model_dir: Path, vendor_dir: Path, root_dir: Path):
        self.model_dir = model_dir
        self.vendor_dir = vendor_dir
        super().__init__(request, client_address, server, directory=str(root_dir))

    def translate_path(self, path: str) -> str:
        if path.startswith("/__model__/"):
            relative = path.removeprefix("/__model__/").split("?", 1)[0]
            candidate = (self.model_dir / relative).resolve()
            if candidate == self.model_dir.resolve() or str(candidate).startswith(str(self.model_dir.resolve()) + os.sep):
                return str(candidate)
        if path.startswith("/__vendor__/"):
            relative = path.removeprefix("/__vendor__/").split("?", 1)[0]
            candidate = (self.vendor_dir / relative).resolve()
            if candidate == self.vendor_dir.resolve() or str(candidate).startswith(str(self.vendor_dir.resolve()) + os.sep):
                return str(candidate)
        return super().translate_path(path)

    def log_message(self, *_args) -> None:
        pass


class _ControlServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


class _HostApi:
    """Small pywebview bridge used to report page failures to Python."""

    def __init__(self) -> None:
        self.window = None

    def report(self, status: str, message: str = "") -> None:
        status = str(status).lower()
        message = str(message)
        if status == "error":
            print(f"ERROR page: {message}", flush=True)
            if self.window is not None:
                try:
                    self.window.destroy()
                except Exception:
                    pass


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model-dir", required=True)
    parser.add_argument("--vendor-dir", required=True)
    parser.add_argument("--x", type=int, default=100)
    parser.add_argument("--y", type=int, default=100)
    parser.add_argument("--width", type=int, default=360)
    parser.add_argument("--height", type=int, default=520)
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    try:
        import webview
    except Exception as exc:
        print(f"ERROR pywebview unavailable: {exc}", flush=True)
        return 2

    project_root = Path(__file__).resolve().parents[1]
    model_dir = Path(args.model_dir).resolve()
    vendor_dir = Path(args.vendor_dir).resolve()
    model_file = next((p for p in (
        model_dir / "model.model3.json",
        model_dir / "model3.json",
        model_dir / "oguri.model3.json",
    ) if p.is_file()), None)
    if model_file is None:
        discovered = sorted(model_dir.glob("*.model3.json"))
        model_file = discovered[0] if discovered else None
    if model_file is None:
        print(f"ERROR model missing: {model_dir}", flush=True)
        return 3

    # Only expose the renderer page. The previous project-root server could
    # accidentally serve source files over the loopback asset port.
    web_root = project_root / "web" / "live2d"
    handler = partial(_AssetHandler, model_dir=model_dir, vendor_dir=vendor_dir, root_dir=web_root)
    asset_server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=asset_server.serve_forever, daemon=True, name="live2d-assets").start()
    asset_url = (
        f"http://127.0.0.1:{asset_server.server_address[1]}"
        "/index.html?model=/__model__/" + model_file.name + "&vendor=/__vendor__"
    )

    host_api = _HostApi()
    window = webview.create_window(
        "Oguri Live2D",
        asset_url,
        width=args.width,
        height=args.height,
        x=args.x,
        y=args.y,
        resizable=False,
        frameless=True,
        easy_drag=True,
        shadow=False,
        on_top=True,
        transparent=True,
        background_color="#000000",
        zoomable=False,
        js_api=host_api,
    )
    host_api.window = window
    loaded = threading.Event()
    window.events.loaded += lambda: loaded.set()

    class ControlHandler(socketserver.BaseRequestHandler):
        def handle(self) -> None:
            buffer = b""
            while True:
                chunk = self.request.recv(4096)
                if not chunk:
                    return
                buffer += chunk
                while b"\n" in buffer:
                    line, buffer = buffer.split(b"\n", 1)
                    try:
                        command = json.loads(line.decode("utf-8"))
                        if command.get("type") == "position":
                            window.move(int(command.get("x", args.x)), int(command.get("y", args.y)))
                            continue
                        script = _command_to_script(command)
                        if script:
                            loaded.wait(timeout=8)
                            window.evaluate_js(script)
                        if command.get("type") == "close":
                            window.destroy()
                            return
                    except Exception:
                        continue

    control = _ControlServer(("127.0.0.1", 0), ControlHandler)
    threading.Thread(target=control.serve_forever, daemon=True, name="live2d-control").start()
    print(f"READY {control.server_address[1]}", flush=True)
    try:
        webview.start(gui="edgechromium", debug=False)
    finally:
        control.shutdown()
        control.server_close()
        asset_server.shutdown()
        asset_server.server_close()
    return 0


def _command_to_script(command: dict) -> str:
    payload = json.dumps(command, ensure_ascii=False)
    return f"window.oguriLive2d && window.oguriLive2d.command({payload});"


if __name__ == "__main__":
    raise SystemExit(main())

