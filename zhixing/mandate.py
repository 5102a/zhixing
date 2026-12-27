"""The execution lease is distinct from the conversation sequence."""

import re

from .sources import TENTATIVE

PROGRESS = re.compile(
    r"(?:请问|看一下|查一下|看看|现在|目前|这次委托)*(?:进度(?:怎么样|如何|到哪了|怎样)?|做到哪(?:一步|里)?了|做完了吗|完成了吗|还在做吗|整理好了吗|查看进度)[？?。!！]*"
)
QUESTION = re.compile("可不可以|是否|能不能|能否|行不行|好不好|[?？吗呢]$")
STATUS = {
    "idle": "还没有委托。",
    "approved": "已经批准，还没开始。",
    "running": "正在本机整理，还没有交付。",
    "delivered": "整理好了，等你核对。",
    "accepted": "你已采纳这份结果。",
    "rejected": "这份结果已退回。",
    "changed": "要求有变化，旧稿不能再交付。",
    "expired": "授权已过期，旧稿不会再交付。",
    "revoked": "授权已撤回，旧稿不会再交付。",
    "paused": "已暂停，原授权不会恢复。",
    "interrupted": "整理中断了。旧稿不会交付，如需重做请重新委托。",
    "frozen": "先不交付。是要改变要求，还是保留原条件？",
}


def status(events, now, claim=None):
    version = 0
    grant = review = None
    phase = "idle"
    frozen = False
    for e in events:
        kind = e["kind"]
        if kind == "grant":
            version += 1
            phase = "approved"
            grant = e
            review = None
        elif kind == "result":
            grant = None
            review = e
            phase = "delivered"
        elif kind in ("freeze", "thaw") and grant:
            frozen = kind == "freeze"
        elif kind in ("pause", "revoke", "accept", "reject", "resume"):
            phase = {
                "pause": "paused",
                "revoke": "revoked",
                "accept": "accepted",
                "reject": "rejected",
                "resume": "idle",
            }[kind]
            grant = review = None
        elif kind == "turn" and not grant and not e.get("redirect"):
            continue
        elif grant or review:
            grant = review = None
            phase = "changed"
            version += 1
        if not grant:
            frozen = False
    running = False
    if grant:
        if grant["until"] <= now:
            grant = None
            phase = "expired"
        elif claim and claim[0] == grant["id"]:
            if not claim[1]:
                grant = None
                phase = "interrupted"
            else:
                phase = "running"
                running = True
        if frozen and grant:
            phase = "frozen"
    return {
        "status": phase,
        "grant": grant,
        "review": review,
        "expired": phase == "expired",
        "running": running,
        "jobVersion": version,
        "progress": STATUS[phase],
    }


def control(raw, state):
    """Only a completely recognised read or clarification gets an exception."""
    text = re.sub(r"\s+", "", raw).rstrip("。！!")
    if PROGRESS.fullmatch(text):
        return {"progress": state["progress"], "status": state["status"]}
    if not state["grant"] and re.fullmatch(
        r"(?:只是讨论[，,]?)?(?:原条件不变|保留原条件|原要求不变|按原要求继续)", text
    ):
        return {"progress": state["progress"], "status": state["status"]}
    if not state["grant"] and not state["review"]:
        return

    def event(kind, reply, **kw):
        return dict(
            kind=kind,
            utterance=raw,
            text=raw,
            reply=reply,
            via="local",
            fallback="control",
            **kw,
        )

    if re.search(
        r"(?:^|[，。！？,?])(?:请|先|马上|立即)*(?:暂停|停下|停一下|停止|别做|先别做)",
        text,
    ):
        return event("pause", STATUS["paused"])
    if state["review"] and re.fullmatch(
        r"(?:请|先)?(?:撤回|撤销|取消)(?:这次|本次|原来的)?(?:委托|任务|授权|稿件)?",
        text,
    ):
        return event(
            "revoke",
            "这份稿件已交付，现在只保留在历史中。",
            target=state["review"]["target"],
        )
    asking = QUESTION.search(text)
    if state["grant"]:
        if re.search(r"(?:^|[，。！？,?])(?:请|先|马上|立即)*(?:撤回|撤销|取消)", text):
            return event("revoke", STATUS["revoked"], target=state["grant"]["id"])
        if state["status"] == "frozen" and re.fullmatch(
            r"(?:只是讨论[，,]?)?(?:原条件不变|保留原条件|原要求不变|按原要求继续)",
            text,
        ):
            return event("thaw", "保留原条件，仍按原来的期限。")
        if (
            TENTATIVE.search(text)
            or asking
            or not re.search("改[为成到用]|换成|只要|更正|不要|调整|重新|变更", text)
        ):
            return event("freeze", STATUS["frozen"])
    if state["review"] and (
        TENTATIVE.search(text) or (asking and re.search("改|调整|换|更正", text))
    ):
        return event("turn", "先不改安排，原稿仍待你确认。", discussion=True)
    if state["grant"] or re.search(
        "改[为成到用]|换成|只要|更正|不要|调整|重新|变更", text
    ):
        return event(
            "turn",
            "按新要求另做。旧稿仅留作历史。"
            if state["review"]
            else "旧稿不会交付。按新要求整理前，需要重新委托。",
            redirect=True,
        )
