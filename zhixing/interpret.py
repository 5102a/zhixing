"""Choose a memory operation from intent, then prove it using this item's history."""

import re
from dataclasses import replace

from . import evidence, intent, revisit
from .decisions import MODEL, shareable
from .sources import AMOUNT, DATE, compact, mentions, occurrence
from .subscription import PRIVATE, Unavailable


# Material explicitly added through the import/record interface stays local for
# all subsequent turns, even when the original has since been excluded.
def protected(events):
    return any(
        e.get("private") or (e["kind"] == "fragment" and "utterance" not in e)
        for e in events
    )


def infer(raw, events, provider, ranker, *, query, editing):
    """Never send past text, generated summaries, app state or identifiers."""
    if not events or not (query or editing):
        return
    s = compact(raw).strip("。！!")
    if (
        not s
        or PRIVATE.search(raw)
        or len(raw) > 240
        or "\n" in raw
        or re.search(
            r"撤回|撤销|暂停|停下|关闭|授权|批准|付款|发送|删除|登录|凭据|仅限本人|本机|联网|离线",
            s,
        )
        or revisit.MISREAD.match(s)
        or revisit.REPORT.fullmatch(s)
        or events[-1].get("awaitingScope")
        or events[-1].get("pending")
    ):
        return
    if not any(e["kind"] in ("decision", "goal", "fragment", "fact") for e in events):
        return
    if provider and not protected(events) and shareable(raw):
        try:
            return provider.predict(raw)
        except Unavailable as e:
            # Never fall through to a different paid service.
            return replace(
                intent.classify(raw, ranker if query else None), failure=e.code
            )
    return intent.classify(raw, ranker if query else None)


def trace(response, prediction, role):
    if prediction is None:
        return response
    trace = {"model": prediction.model, "intent": prediction.intent, "role": role}
    if prediction.failure:
        trace["fallback"] = prediction.failure
    return dict(response, interpretation=trace)


def handled(raw, events, decision, *, query, editing):
    """Model output selects a read or veto. It cannot supply arguments to a write."""
    if not decision:
        return
    label = decision.intent
    s = compact(raw).strip("。！？!?")
    hosted = decision.model.startswith(MODEL)
    if editing:
        if label == "consider" or query:
            return evidence.hold(raw, "先当作讨论，不改原安排。")
        if decision.failure or (hosted and not decision.commit):
            return evidence.hold(
                raw, "这是想先讨论，还是确定要改？原安排还没动。", clarify=True
            )
        # The existing literal edit validator alone can resolve an exact value,
        # object and date. A positive decision is never sufficient.
        return
    if not query or label not in ("fit", "availability", "reason", "review", "resume"):
        return
    # An explicit topic constrains interpretation. Never replace an outcome
    # review with a capacity check (or a booking inquiry) on model confidence.
    if (
        (revisit.REVIEW.fullmatch(s) and label != "review")
        or (revisit.CHECK.fullmatch(s) and label != "fit")
        or (revisit.CONTINUE.fullmatch(s) and label != "resume")
        or re.search("为何|为什么|原因|理由|动机|缘由|怎么会", s)
        or (
            label != "availability"
            and re.search(
                "预约|预订|有空|档期|订好|可订|订妥|获批|许可|留着|留位|留座|空不空", s
            )
        )
    ):
        return
    # Do not collapse multiple questions, a named alternative, a hypothetical
    # number or a historical cutoff into a query about the current plan.
    if (
        re.search(
            "[?？。！；;]|只看|仅看|第.场|按当时|补充|为什么.*(?:换|改)|有没有依据", s
        )
        or DATE.search(s)
        or AMOUNT.search(re.sub("凑一块|一块儿|一次(?=性|坐|进|装|办|容纳)", "", s))
        or occurrence(s)
    ):
        return
    ctx = evidence.Answer(events)
    if any(mentions(n, s) for n in ctx.names):
        return
    if label in ("fit", "review", "reason") and intent.unrelated(raw, label):
        ctx.add("unknown", None, "还不能确定你想核对哪一点，能再具体一点吗？")
        return ctx.response(raw)
    # A new venue must not be silently resolved to the only known venue.
    if re.search(
        r"[A-Za-z]|[\u4e00-\u9fff]{2,}(?:厅|室|馆|楼|阁|园区|校区)", s
    ) and not re.search(
        r"(?:原来|原先|上次|以前|那|这|原定)(?:的|间|个|座|家)*(?:教室|会议室|厅|馆|楼|房间|校区)",
        s,
    ):
        return
    if label == "review":
        return revisit.review(raw, ctx)
    if label == "reason":
        if not ctx.choices:
            return
        if len(ctx.choices) != 1:
            ctx.add("reason", None, "你想回看哪一次选择？")
        else:
            ctx.explain(ctx.choices[0], s)
        return ctx.response(raw)
    if label == "availability":
        if not ctx.choices:
            return
        ctx.add("availability", None, "现有记录还不能确认档期或预订情况。")
        return ctx.response(raw)
    if re.search(
        "当时|过去|当年|原先为什么|上次为什么|那时|当初|以前怎么|哪天|位置在哪|多少人|多少位|多少页|上限|下限|可订|预约|预订|空档|有空|空闲|档期|已订|获批|许可",
        s,
    ):
        return
    if label == "resume" and not revisit.CONTINUE.fullmatch(s):
        return
    if not ctx.docs or not ctx.choices:
        return
    options = list(revisit.plans(ctx))
    if ctx.cancelled or len(options) != 1:
        if label == "fit" and len(options) > 1:
            ctx.add("date", None, "要核对的是哪一天的哪项安排？")
            return ctx.response(raw)
        return
    # The classifier may identify a seating question, but a different object's
    # weight or budget must never provide its answer.
    if (
        label == "fit"
        and re.search("座|位子|挤|坐|大家|到场", s)
        and not any(r.name == options[0][0] and r.unit == "人" for r in ctx.rules)
    ):
        ctx.add("fits", None, "还缺这个场地能容纳多少人的依据。")
        return ctx.response(raw)
    revisit.assess(ctx, options[0], asked=label == "fit")
    if ctx.points:
        if label == "fit" and re.search("椅子|凳子|桌椅", s):
            ctx.add("inventory", None, "仅凭人数上限，不能确认现场桌椅是否足够。")
        return dict(ctx.response(raw), recheck=True)
