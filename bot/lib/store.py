from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

_NS_RE = re.compile(r"^[a-z0-9_:-]{1,64}$")


class StoreError(ValueError):
    pass


class Store:
    """Namespaced JSON documents with atomic replace."""

    def __init__(self, base: Path) -> None:
        self.base = base
        self.base.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    def read(self, namespace: str, default: dict[str, Any] | None = None) -> dict[str, Any]:
        path = self._path(namespace)
        with self._lock:
            try:
                with path.open("r", encoding="utf-8") as handle:
                    data = json.load(handle)
            except FileNotFoundError:
                return dict(default or {})
            except json.JSONDecodeError:
                backup = path.with_suffix(path.suffix + ".corrupt")
                os.replace(path, backup)
                return dict(default or {})
        if not isinstance(data, dict):
            return dict(default or {})
        return data

    def write(self, namespace: str, data: dict[str, Any]) -> None:
        path = self._path(namespace)
        payload = json.dumps(data, ensure_ascii=False, indent=2)
        with self._lock:
            handle = tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self.base,
                prefix=f".{path.stem}-",
                suffix=".tmp",
                delete=False,
            )
            try:
                with handle:
                    handle.write(payload)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(handle.name, path)
            except BaseException:
                try:
                    os.unlink(handle.name)
                except OSError:
                    pass
                raise

    def update(self, namespace: str, patch: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            data = self.read(namespace)
            data.update(patch)
            self.write(namespace, data)
            return data

    def mutate(
        self,
        namespace: str,
        default: dict[str, Any] | None,
        change: Callable[[dict[str, Any]], bool],
    ) -> bool:
        """Read, mutate, and atomically write one document under the store lock.

        ``change`` returns True when the document should be written. Holding the
        lock for the whole cycle prevents another store operation from
        interleaving with a read-modify-write cleanup.
        """
        with self._lock:
            data = self.read(namespace, default)
            changed = bool(change(data))
            if changed:
                self.write(namespace, data)
            return changed

    def delete(self, namespace: str) -> bool:
        path = self._path(namespace)
        with self._lock:
            try:
                path.unlink()
                return True
            except FileNotFoundError:
                return False

    def _path(self, namespace: str) -> Path:
        if not _NS_RE.match(namespace):
            raise StoreError(f"invalid namespace {namespace!r}; expected {_NS_RE.pattern}")
        # ':' is a namespace separator, not a legal filename character on Windows.
        return self.base / f"{namespace.replace(':', '__')}.json"
