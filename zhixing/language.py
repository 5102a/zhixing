"""Advisory retrieval only. The adapter cannot suggest writes or tool calls."""

import json
import math
import subprocess
import sys
from pathlib import Path
from typing import Protocol


class Ranker(Protocol):
    def __call__(self, question: str, candidates: list[str]) -> list[float]: ...


class AppleRanker:
    def __call__(self, question, candidates):
        return self._query(question, candidates, False)

    def vectors(self, examples):
        return self._query("", examples, True)

    def _query(self, question, candidates, vectors):
        if sys.platform != "darwin":
            return []
        path = Path(__file__).with_name("Language.swift")
        request = {
            "question": question[:200],
            "vectors": vectors,
            "evidence": [s[:280] for s in candidates],
        }
        # This fixed script runs via the local Swift toolchain, never a shell.
        result = subprocess.run(
            ["/usr/bin/swift", str(path)],
            cwd="/",
            input=json.dumps(request, ensure_ascii=False),
            encoding="utf-8",
            capture_output=True,
            timeout=2,
            check=True,
            env={"PATH": "/usr/bin:/bin", "HOME": str(Path.home())},
        )
        return json.loads(result.stdout)


def nearest(ranker, question, candidates):
    if not candidates or ranker is None:
        return None
    try:
        scores = ranker(question, candidates)
        if len(scores) != len(candidates) or not all(
            type(n) in (int, float) and math.isfinite(n) and 0 <= n <= 2 for n in scores
        ):
            return None
        best = min(range(len(scores)), key=scores.__getitem__)
        if scores[best] < 0.30:
            return best
    except (OSError, ValueError, TypeError, subprocess.SubprocessError, RuntimeError):
        pass
    return None
