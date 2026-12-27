"""Pure document transformations. Reads one bounded job; owns no project state."""

import json
import sys

CAPABILITIES = {"brief": "行动简报", "reasons": "判断依据", "draft": "文稿排版"}
VERSION = "整理器 1.0"


def transform(job):
    mode, rows = job["mode"], job["rows"]
    if mode == "draft":
        lines = [line.strip() for line in job["text"].splitlines() if line.strip()]
        output = "\n\n".join(lines)
        check = f"保留 {len(lines)} 段原文，去除空行和首尾空格，统一段距"
    elif mode == "brief":
        output = "\n\n".join(
            f"{row['label']} · #{row['id']}\n{row['text']}\n适用范围：{row['scope']}"
            for row in rows
        )
        check = f"整理 {len(rows)} 条记录，逐条附来源和范围"
    elif mode == "reasons":
        output = "\n".join(f"#{row['id']} · {row['reason']}" for row in rows)
        check = f"提取 {len(rows)} 条判断依据，保留原文和来源"
    else:
        raise ValueError("Unsupported operation")
    return {"output": output, "check": check, "worker": VERSION}


if __name__ == "__main__":
    print(json.dumps(transform(json.load(sys.stdin)), ensure_ascii=False))
