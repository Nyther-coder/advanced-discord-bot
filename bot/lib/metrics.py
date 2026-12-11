from __future__ import annotations

from collections import defaultdict, deque

_WINDOW = 200


class Metrics:
    """Rolling per-command timings, cheap enough for the hot path."""

    def __init__(self) -> None:
        self._samples: dict[str, deque[float]] = defaultdict(lambda: deque(maxlen=_WINDOW))
        self._counts: dict[str, int] = defaultdict(int)
        self._errors: dict[str, int] = defaultdict(int)

    def record(self, name: str, ms: float, status: str = "ok") -> None:
        self._samples[name].append(ms)
        self._counts[name] += 1
        if status != "ok":
            self._errors[name] += 1

    def snapshot(self) -> dict[str, dict[str, float]]:
        result: dict[str, dict[str, float]] = {}
        for name, samples in self._samples.items():
            ordered = sorted(samples)
            result[name] = {
                "count": self._counts[name],
                "errors": self._errors[name],
                "last_ms": round(samples[-1], 2),
                "p50_ms": round(_percentile(ordered, 50), 2),
                "p95_ms": round(_percentile(ordered, 95), 2),
                "max_ms": round(ordered[-1], 2),
            }
        return dict(sorted(result.items()))


def _percentile(ordered: list[float], pct: float) -> float:
    if not ordered:
        return 0.0
    index = min(len(ordered) - 1, max(0, round(pct / 100 * len(ordered) + 0.5) - 1))
    return ordered[index]
