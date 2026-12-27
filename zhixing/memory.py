"""Local recall. Only user-selected evidence can inform a new, private reminder."""

import re
import unicodedata

from .model import RECORDS, SHAREABLE
from .sources import invalidated, restrictions
from .validation import Conflict, require, value

SEARCHABLE = (*RECORDS, "fragment", "confirm", "feedback", "dismiss", "reject")
REVIEWABLE = (*SHAREABLE, "fragment")
ACTIONS = (
    "recall",
    "past",
    "later",
    "fragment",
    "exclude",
    "restore",
    "remind",
    "unsuitable",
    "stop",
)
FIELDS = {
    "text": "原文",
    "reason": "背景与依据",
    "scope": "适用条件",
    "source": "来源",
    "suggestion": "建议",
}
PAGE = 20


def exclusions(events):
    hidden = set()
    for e in events:
        if e["kind"] == "exclude":
            hidden.add(e["target"])
        elif e["kind"] == "restore":
            hidden.discard(e["target"])
    for e in events:
        if hidden.intersection(e.get("depends", [])):
            hidden.add(e["id"])
    return hidden


def project(events, hidden):
    """Replacement edges and record bodies are derived solely from this prefix."""
    successor = {e["replaces"]: e["id"] for e in events if e.get("replaces")}
    rows = {}
    for e in events:
        seq = e["id"]
        if seq in hidden or e["kind"] not in SEARCHABLE:
            continue
        row = {k: e[k] for k in ("id", "at", "kind", *FIELDS) if k in e}
        for key, target in (("prior", e.get("replaces")), ("next", successor.get(seq))):
            if target and target not in hidden:
                row[key] = target
        row["superseded"] = seq in successor
        row["eligible"] = e["kind"] in REVIEWABLE and seq not in successor
        rows[seq] = row
    return rows


def normalize(text):
    return unicodedata.normalize("NFKC", text).casefold()


def match(query, row):
    """Substring first, then overlapping Chinese pairs or complete word tokens."""
    if not query:
        return 1, "按记录时间排列"
    if re.fullmatch(r"#[0-9]+", query):
        return (1000, "原记录编号匹配") if int(query[1:]) == row["id"] else (0, "")
    terms = set(re.findall(r"[a-z0-9]+", query))
    terms.update(re.findall(r"(?=([一-鿿]{2}))", query))
    best = 0
    why = ""
    for field, label in FIELDS.items():
        content = normalize(row.get(field, ""))
        if query in content:
            return 1000, f"{label}含「{query}」"
        hits = sorted(t for t in terms if t in content)
        if len(hits) > best:
            best = len(hits)
            phrases = []
            for term in hits:
                if len(term) == 2 and term[0] in query:
                    i = query.index(term)
                    while (
                        i + len(term) < len(query)
                        and term + query[i + len(term)] in content
                    ):
                        term += query[i + len(term)]
                phrases.append(term)
            distinct = [
                t
                for t in phrases
                if not any(t != other and t in other for other in phrases)
            ]
            why = f"{label}匹配「{'、'.join(distinct[:4])}」"
    return best, why


def reminders(events, item, history):
    """Return only pointers and applicability. Never import another item's text."""
    stopped = {e["target"] for e in events if e["kind"] == "stop"}
    # The most recent explicit verdict supersedes earlier reminders on this source.
    latest = {
        (e["origin"]["item"], e["origin"]["id"]): e["id"]
        for e in events
        if e["kind"] in ("remind", "unsuitable")
    }
    cache = {item: events}
    result = []
    for e in events:
        if e["kind"] != "remind" or e["id"] in stopped:
            continue
        ref = e["origin"]
        other = ref["item"]
        if latest[(other, ref["id"])] != e["id"]:
            continue
        if other not in cache:
            cache[other] = history(other)
        outdated = any(
            x.get("replaces") == ref["id"]
            or (x["kind"] == "exclude" and x["target"] == ref["id"])
            for x in cache[other][ref["rev"] :]
        )
        outdated = outdated or invalidated(cache[other], ref["id"])
        result.append({"id": e["id"], "outdated": outdated})
    return result


def handle(d, events, source, history):
    action = d["action"]
    hidden = exclusions(history)
    local = source == d["item"]
    target = d.get("target")
    if action == "fragment":
        require(local)
        value(d, "text", 5000)
        result = {
            "kind": "fragment",
            "text": d["text"],
            "source": value(d, "source", 100, False) or "本人记录",
            "reason": value(d, "reason", 1200, False),
            "scope": value(d, "scope", 100, False),
        }
        if d.get("document") is True:
            result.update(private=True, source="本机资料")
            if "amends" in d:
                i = d["amends"]
                lines = d.get("lines")
                require(
                    type(i) is int
                    and 1 <= i <= len(events)
                    and i not in hidden
                    and events[i - 1]["kind"] == "fragment"
                )
                require(
                    isinstance(lines, list)
                    and lines
                    and all(
                        type(j) is int
                        and 1 <= j <= len(events[i - 1]["text"].split("\n"))
                        for j in lines
                    )
                )
                result["amendment"] = {"id": i, "lines": lines}
        if target is not None:
            require(
                type(target) is int
                and 1 <= target <= len(events)
                and events[target - 1]["kind"] == "fragment"
                and target not in hidden
                and not any(e.get("replaces") == target for e in events),
                "原片段已更新或已关闭召回",
            )
            require(result["reason"], "请说明更正原因")
            result["replaces"] = target
            if events[target - 1].get("private"):
                result["private"] = True
        if hidden:
            result["blocks"] = restrictions(
                events + [dict(result, id=len(events) + 1)], hidden
            )
        return result

    if action == "recall":
        mode = d.get("mode", "history")
        require(mode in ("history", "guide"))
        q = normalize(value(d, "query", 120, False))
        offset = d.get("offset", 0)
        require(type(offset) is int and offset >= 0)
        rows = project(history, hidden)
        reviewed = {
            e["origin"]["id"]: e["kind"]
            for e in events
            if e["kind"] in ("remind", "unsuitable") and e["origin"]["item"] == source
        }
        found = []
        for row in rows.values():
            if (
                mode == "guide"
                and row["kind"] == "fragment"
                and invalidated(history, row["id"])
            ):
                continue
            if not local and history[row["id"] - 1].get("private"):
                continue
            row["judgment"] = reviewed.get(row["id"])
            if mode == "guide" and (
                not row["eligible"] or row["judgment"] == "unsuitable"
            ):
                continue
            score, why = match(q, row)
            if score:
                found.append(dict(row, score=score, why=why))
        found.sort(key=lambda r: (r["score"], r["id"]), reverse=True)
        return {
            "rows": found[offset : offset + PAGE],
            "total": len(found),
            "sourceRev": len(history),
            "offset": offset,
            "page": PAGE,
        }

    require(type(target) is int and 1 <= target <= len(history), "记录编号无效")
    if action in ("exclude", "restore", "stop"):
        require(local)
        current = events[target - 1]
        if action == "stop":
            require(
                current["kind"] == "remind"
                and not any(
                    e["kind"] == "stop" and e["target"] == target for e in events
                )
            )
            return {"kind": "stop", "text": "已停止沿用此提醒", "target": target}
        require(
            current["kind"] in SEARCHABLE
            and (target in hidden) == (action == "restore")
        )
        remaining = hidden ^ {target}
        blocks = restrictions(events, remaining)
        return {
            "kind": action,
            "blocks": blocks,
            "target": target,
            "text": "恢复这条记录的召回"
            if action == "restore"
            else "从记忆检索和回看中排除这条记录",
        }

    if type(d.get("sourceRev")) is not int or d["sourceRev"] != len(history):
        raise Conflict("来源已有变化，请重新检索和核对。")
    require(
        target not in hidden and history[target - 1]["kind"] in SEARCHABLE, "来源不可用"
    )
    require(local or not history[target - 1].get("private"), "来源不可用")
    if not local:
        hidden.update(e["id"] for e in history if e.get("private"))
    if action == "past":
        # Only today's privacy exclusions are retroactive. No future edge or label.
        rows = project(history[:target], hidden)
        return {"rows": list(reversed(rows.values()))}
    rows = project(history, hidden)
    if action == "later":
        return {"rows": [r for i, r in rows.items() if i > target]}
    require(
        action in ("remind", "unsuitable") and rows[target]["eligible"],
        "只可核对未被替代的原始材料、用户陈述、初衷、决定或已确认经验",
    )
    require(d.get("checked") == "yes", "请先核对来源、适用条件和当前情况")
    return {
        "kind": action,
        "origin": {"item": source, "id": target, "rev": len(history)},
        "text": value(d, "text") if action == "remind" else "本次不适用",
        "scope": value(d, "scope", 100),
        "reason": value(d, "reason"),
    }
