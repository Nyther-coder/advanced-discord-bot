from __future__ import annotations

import json
import logging
import logging.handlers
import queue
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path

_CONSOLE_FORMAT = "%(asctime)s %(levelname)-8s %(name)s: %(message)s"
_FILE_FORMAT = "%(asctime)s %(levelname)-8s %(name)s [%(filename)s:%(lineno)d]: %(message)s"
_DATE_FORMAT = "%H:%M:%S"

_LEVELS = {
    "trace": logging.DEBUG,
    "debug": logging.DEBUG,
    "info": logging.INFO,
    "warning": logging.WARNING,
    "error": logging.ERROR,
    "critical": logging.CRITICAL,
}

_configured = False
_logs_dir: Path | None = None

_audit_queue: "queue.Queue[tuple[Path, str] | None]" = queue.Queue()
_audit_thread: threading.Thread | None = None


def setup_logging(level: str, logs_dir: Path, *, max_bytes: int = 5_000_000, backups: int = 7) -> None:
    """Attach console + rotating file handlers to the root logger exactly once."""
    global _configured, _logs_dir, _audit_thread
    if _configured:
        return

    resolved = _LEVELS.get(level.lower(), logging.INFO)
    logs_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    root = logging.getLogger()
    root.setLevel(min(resolved, logging.WARNING))

    console = logging.StreamHandler(sys.stdout)
    console.setLevel(resolved)
    console.setFormatter(logging.Formatter(_CONSOLE_FORMAT, _DATE_FORMAT))

    bot_file = logging.handlers.RotatingFileHandler(
        logs_dir / f"bot-{stamp}.log", maxBytes=max_bytes, backupCount=backups, encoding="utf-8"
    )
    bot_file.setLevel(resolved)
    bot_file.setFormatter(logging.Formatter(_FILE_FORMAT))

    error_file = logging.handlers.RotatingFileHandler(
        logs_dir / f"errors-{stamp}.log", maxBytes=max_bytes, backupCount=backups, encoding="utf-8"
    )
    error_file.setLevel(logging.ERROR)
    error_file.setFormatter(logging.Formatter(_FILE_FORMAT))

    for handler in (console, bot_file, error_file):
        root.addHandler(handler)

    for noisy in ("discord.http", "discord.gateway", "aiohttp.access"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    _logs_dir = logs_dir
    _audit_thread = threading.Thread(target=_audit_worker, name="audit-writer", daemon=True)
    _audit_thread.start()
    _configured = True


def shutdown_logging(timeout: float = 2.0) -> None:
    """Drain queued audit records and stop the writer thread."""
    global _audit_thread
    if _audit_thread is None:
        return
    _audit_queue.put(None)
    _audit_thread.join(timeout=timeout)
    _audit_thread = None


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)


def audit(event: str, **fields: object) -> None:
    """Queue one jsonl record. File work happens off the event loop."""
    if _logs_dir is None:
        raise RuntimeError("setup_logging() must run before audit()")

    record = {
        "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "event": event,
        **fields,
    }
    path = _logs_dir / f"audit-{datetime.now(timezone.utc):%Y-%m-%d}.jsonl"
    _audit_queue.put((path, json.dumps(record, ensure_ascii=False, default=str)))


def _audit_worker() -> None:
    while True:
        first = _audit_queue.get()
        if first is None:
            return

        batch = [first]
        stop = False
        while len(batch) < 128:
            try:
                nxt = _audit_queue.get_nowait()
            except queue.Empty:
                break
            if nxt is None:
                stop = True
                break
            batch.append(nxt)

        _flush(batch)
        if stop:
            return


def _flush(batch: list[tuple[Path, str]]) -> None:
    grouped: dict[Path, list[str]] = {}
    for path, line in batch:
        grouped.setdefault(path, []).append(line)
    for path, lines in grouped.items():
        try:
            with path.open("a", encoding="utf-8") as handle:
                handle.write("\n".join(lines) + "\n")
        except OSError:
            continue
