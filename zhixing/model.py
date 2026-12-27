"""Read model. No execution or approval capabilities."""

import time

LABELS = {
    "turn": "对话",
    "goal": "初衷",
    "decision": "阶段决定",
    "fact": "用户陈述",
    "fragment": "原始片段",
    "exclude": "关闭召回",
    "restore": "恢复召回",
    "remind": "核对后的提醒",
    "unsuitable": "本次不适用",
    "stop": "停用提醒",
    "guess": "推测",
    "question": "待澄清",
    "feedback": "反馈",
    "confirm": "确认经验",
    "dismiss": "不采纳建议",
    "pause": "暂停事项",
    "resume": "恢复事项",
    "grant": "单次授权",
    "revoke": "撤回授权",
    "result": "执行结果",
    "accept": "采纳结果",
    "reject": "退回纠正",
}
RECORDS = ("goal", "decision", "fact", "guess", "question")
SHAREABLE = ("goal", "decision", "fact", "confirm")


def snapshot(events, now=None):
    inactive = {e["replaces"] for e in events if e.get("replaces")}
    current = [e for e in events if e["id"] not in inactive]
    last = events[-1]
    paused = next(
        (
            e["kind"] == "pause"
            for e in reversed(events)
            if e["kind"] in ("pause", "resume")
        ),
        False,
    )
    previous = next((e for e in reversed(events) if e["kind"] != "turn"), last)
    grant = last if last["kind"] == "grant" else None
    expired = bool(grant and grant["until"] <= (time.time() if now is None else now))
    return {
        "rev": last["id"],
        "paused": paused,
        "expired": expired,
        "grant": grant if not expired and not paused else None,
        "review": previous if previous["kind"] == "result" else None,
        "active": [e["id"] for e in current if e["kind"] in (*RECORDS, "confirm")],
        "pending": [
            e["id"] for e in current if e["kind"] == "feedback" and e["suggestion"]
        ],
    }


def example():
    return [
        {
            "kind": "goal",
            "text": "让第一次参加的朋友也能安心开口，享受一次轻松的共读。",
            "reason": "上次人多，有几位新人一直没说话。",
            "scope": "本场读书会",
        },
        {
            "kind": "decision",
            "text": "暂定周六下午两点，限六人。",
            "reason": "当时以为周日没有空房，小组也更方便每个人发言。",
            "scope": "本场读书会",
        },
        {
            "kind": "guess",
            "text": "组织者可能更偏好在周六办活动。",
            "reason": "仅从第一次选时推断，尚未向组织者核实。",
            "scope": "本场选时",
            "source": "系统推测 · 示例",
        },
        {
            "kind": "fact",
            "text": "周日下午有空房，两位新朋友只有那时能参加。",
            "reason": "组织者更正了先前的空房信息，尚未预订。",
            "scope": "本周场地",
        },
        {
            "kind": "decision",
            "text": "改到周日下午两点，人数仍限六人。",
            "reason": "周日有空房，两位新人都能来。小组规模有助于大家开口。",
            "scope": "本场读书会",
            "replaces": 2,
        },
        {
            "kind": "decision",
            "text": "我来写邀请函开头，只整理后半段，先留作草稿。",
            "reason": "我想亲自欢迎新朋友，发出前再检查全文。",
            "scope": "本次邀请函",
        },
    ]
