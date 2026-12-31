"""Live2D renderer adapter.

The renderer is intentionally isolated from Tk.  A WebView2 child process owns
the transparent browser window, while this class translates pet actions into a
small JSON command protocol.  Tk remains the fallback when WebView2, pywebview,
or model assets are unavailable.
"""
from __future__ import annotations

import json
import os
import queue
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Optional

from core.paths import get_resource_path
from utils.logger import get_logger

log = get_logger("live2d_renderer")


class Live2DRenderer:
    """Control a Live2D WebView2 window through a loopback socket."""

    def __init__(self, model_dir: str | os.PathLike[str] | None = None) -> None:
        configured = model_dir or os.environ.get("OGURI_LIVE2D_MODEL_DIR")
        self.model_dir = Path(configured) if configured else Path(get_resource_path("resources/live2d/model"))
        self.process: Optional[subprocess.Popen[str]] = None
        self._socket: Optional[socket.socket] = None
        self._lock = threading.Lock()
        self.last_error = ""

    @property
    def model_file(self) -> Path:
        candidates = ("model.model3.json", "model3.json", "oguri.model3.json")
        for name in candidates:
            path = self.model_dir / name
            if path.is_file():
                return path
        discovered = sorted(self.model_dir.glob("*.model3.json"))
        if discovered:
            return discovered[0]
        return self.model_dir / candidates[0]

    @property
    def available(self) -> bool:
        return self.model_file.is_file()

    def validate_assets(self) -> dict:
        """Return a user-facing model/vendor health report without starting a window."""
        report = {
            "modelDir": str(self.model_dir),
            "modelFile": str(self.model_file),
            "modelFound": self.model_file.is_file(),
            "missing": [],
            "vendorDir": str(Path(os.environ.get(
                "OGURI_LIVE2D_VENDOR_DIR",
                str(Path(get_resource_path("resources/live2d/vendor"))),
            ))),
            "vendorFound": False,
            "healthy": False,
        }
        vendor_dir = Path(report["vendorDir"])
        vendor_files = ("pixi.min.js", "live2d.min.js", "live2dcubismcore.min.js", "index.min.js")
        report["vendorFound"] = all((vendor_dir / name).is_file() for name in vendor_files)
        if not report["modelFound"]:
            report["missing"].append("*.model3.json")
        else:
            try:
                data = json.loads(self.model_file.read_text(encoding="utf-8"))
                refs = data.get("FileReferences", {})
                for key in ("Moc", "Physics", "Pose", "Expressions"):
                    value = refs.get(key)
                    values = value if isinstance(value, list) else ([value] if value else [])
                    for item in values:
                        name = item.get("File") if isinstance(item, dict) else item
                        if name and not (self.model_file.parent / str(name)).is_file():
                            report["missing"].append(str(name))
                motions = refs.get("Motions", {})
                if isinstance(motions, dict):
                    for entries in motions.values():
                        if not isinstance(entries, list):
                            continue
                        for item in entries:
                            name = item.get("File") if isinstance(item, dict) else item
                            if name and not (self.model_file.parent / str(name)).is_file():
                                report["missing"].append(str(name))
                textures = refs.get("Textures", [])
                for name in textures if isinstance(textures, list) else []:
                    if name and not (self.model_file.parent / str(name)).is_file():
                        report["missing"].append(str(name))
            except (OSError, json.JSONDecodeError, TypeError, AttributeError) as exc:
                report["missing"].append(f"模型 JSON 无法解析：{exc}")
        report["missing"] = list(dict.fromkeys(report["missing"]))
        report["healthy"] = bool(report["modelFound"] and report["vendorFound"] and not report["missing"])
        return report

    def health(self) -> dict:
        report = self.validate_assets()
        report.update({"running": self.running, "lastError": self.last_error})
        return report

    @property
    def running(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def start(self, x: int, y: int, width: int, height: int) -> bool:
        if self.running:
            return True
        if not self.available:
            self.last_error = f"未找到 Live2D 模型：{self.model_dir}"
            return False
        try:
            command = [sys.executable]
            if getattr(sys, "frozen", False):
                command.append("--live2d-host")
            else:
                command.extend(["-m", "ui.live2d_host"])
            command.extend([
                "--model-dir",
                str(self.model_dir),
                "--vendor-dir",
                os.environ.get("OGURI_LIVE2D_VENDOR_DIR", str(Path(get_resource_path("resources/live2d/vendor")))),
                "--x",
                str(int(x)),
                "--y",
                str(int(y)),
                "--width",
                str(int(width)),
                "--height",
                str(int(height)),
            ])
            self.process = subprocess.Popen(
                command,
                cwd=str(Path(__file__).resolve().parents[1]),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            output: queue.Queue[str] = queue.Queue()

            def read_output() -> None:
                stream = self.process.stdout if self.process else None
                if stream is None:
                    return
                for line in stream:
                    output.put(line)

            threading.Thread(target=read_output, daemon=True, name="live2d-host-output").start()
            deadline = time.monotonic() + 8.0
            while time.monotonic() < deadline:
                if self.process.poll() is not None:
                    break
                try:
                    line = output.get(timeout=min(0.25, max(0.01, deadline - time.monotonic())))
                except queue.Empty:
                    continue
                if line.startswith("READY "):
                    port = int(line.split()[1])
                    self._socket = socket.create_connection(("127.0.0.1", port), timeout=2)
                    return True
                if line.startswith("ERROR "):
                    self.last_error = line.strip()[6:]
                    break
            self.last_error = self.last_error or "Live2D WebView2 窗口启动超时"
        except Exception as exc:
            self.last_error = str(exc)
            log.warning("Live2D 启动失败: %s", exc)
        self.close()
        return False

    def _send(self, payload: dict) -> bool:
        if not self.running or self._socket is None:
            return False
        try:
            body = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
            with self._lock:
                self._socket.sendall(body)
            return True
        except OSError as exc:
            self.last_error = str(exc)
            return False

    def show_action(self, action: str) -> bool:
        return self._send({"type": "action", "name": str(action)})

    def set_expression(self, expression: str) -> bool:
        return self._send({"type": "expression", "name": str(expression)})

    def set_position(self, x: int, y: int) -> bool:
        return self._send({"type": "position", "x": int(x), "y": int(y)})

    def resize(self, scale: float) -> bool:
        return self._send({"type": "scale", "value": float(scale)})

    def show_talk(self, text: str) -> bool:
        return self._send({"type": "talk", "text": str(text)})

    def hide_talk(self) -> bool:
        return self._send({"type": "hide_talk"})

    def close(self) -> None:
        try:
            if self._socket is not None:
                try:
                    self._send({"type": "close"})
                finally:
                    self._socket.close()
        except OSError:
            pass
        finally:
            self._socket = None
        process, self.process = self.process, None
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()

