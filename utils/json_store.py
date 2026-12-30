"""Small, defensive JSON repository used by the local data managers.

The application keeps user data as separate JSON documents.  This helper keeps
the file-system details in one place while leaving schema decisions to each
manager.  Reads never destroy a malformed document.  A malformed file is moved
aside with a timestamp so the application can start with defaults while the
original data remains recoverable.
"""
from __future__ import annotations

import json
import os
import time
from typing import Any, Callable, Generic, Optional, TypeVar

from utils.logger import get_logger
from utils.persistence import atomic_write_json

T = TypeVar("T")

log = get_logger("json_store")


class JsonStore(Generic[T]):
    """Read and write one JSON document with a caller-owned schema factory."""

    def __init__(self, path: str, default_factory: Callable[[], T], *, name: str = "") -> None:
        self.path = path
        self._default_factory = default_factory
        self.name = name or os.path.basename(path)

    def default(self) -> T:
        """Return a new default value instead of sharing mutable state."""
        return self._default_factory()

    def load(self, decoder: Optional[Callable[[Any], T]] = None) -> T:
        """Load and optionally validate/normalize a JSON value.

        A decoder may raise ``ValueError`` or ``TypeError`` when the document
        has the wrong shape.  In that case the malformed file is quarantined
        and a fresh default is returned.
        """
        try:
            with open(self.path, "r", encoding="utf-8") as handle:
                raw = json.load(handle)
            return decoder(raw) if decoder is not None else raw
        except FileNotFoundError:
            return self.default()
        except (OSError, UnicodeError, json.JSONDecodeError, TypeError, ValueError) as exc:
            log.warning("读取 JSON 数据失败（%s）：%s", self.name, exc)
            self._quarantine()
            return self.default()

    def save(self, value: T) -> None:
        """Persist a value using the shared crash-safe atomic writer."""
        atomic_write_json(self.path, value)

    def remove(self) -> None:
        """Delete the document if it exists."""
        try:
            os.remove(self.path)
        except FileNotFoundError:
            return

    def _quarantine(self) -> Optional[str]:
        if not os.path.isfile(self.path):
            return None
        stamp = time.strftime("%Y%m%d_%H%M%S")
        candidate = f"{self.path}.corrupt.{stamp}"
        counter = 1
        while os.path.exists(candidate):
            candidate = f"{self.path}.corrupt.{stamp}.{counter}"
            counter += 1
        try:
            os.replace(self.path, candidate)
        except OSError as exc:
            log.warning("无法保留损坏 JSON（%s）：%s", self.name, exc)
            return None
        log.warning("损坏的 JSON 已移至 %s", candidate)
        return candidate
