"""Synthetic local benchmark, including SQLite read, answer and commit."""

import statistics
import tempfile
import time
import uuid
from pathlib import Path

from zhixing.store import Store


def measure(path, n):
    s = Store(path)
    item = str(uuid.uuid4())
    s.command(
        {"action": "create", "item": item, "title": "虚构计时", "text": "找回旧信息"}
    )
    with s.transaction() as db:
        for i in range(n):
            text = (
                "光照不足时从高架通道进入。"
                if i == 0
                else f"第{i}份样张的装饰纹理采用斜线。"
            )
            s.append(
                db, item, i + 2, {"kind": "fragment", "text": text, "private": True}
            )
    elapsed = []
    for i in range(6):
        start = time.perf_counter()
        if not i:
            s = Store(path)
        s.command(
            {
                "item": item,
                "rev": n + i + 1,
                "action": "say",
                "text": "光照不足时从哪里进？",
            }
        )
        elapsed.append(1000 * (time.perf_counter() - start))
        row = s.read(item)["events"][-1]
        assert row["claims"][0]["value"] == "高架通道" and row["refs"] == [2]
    print(
        f"{n}: first {elapsed[0]:.1f} ms, repeat median {statistics.median(elapsed[1:]):.1f} ms, 6/6"
    )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as root:
        for count in [20, 200, 2000]:
            measure(Path(root) / f"{count}.db", count)
