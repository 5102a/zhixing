"""Item-local rechecks and retrospectives. Nothing here can change a mandate."""

import re
import time
from collections import defaultdict
from datetime import date

from .evidence import Answer, correction, hold, known
from .mandate import QUESTION
from .sources import (
    AMOUNT,
    DATE,
    TENTATIVE,
    applicable,
    canonical,
    compact,
    day,
    label,
    number,
    occurrence,
    ref,
    today,
)

CONTINUE = re.compile(
    r"(?:好[，,]?|那|现在|我们|接下来|帮我|请)*(?:继续|接着|接上|从上次继续)"
    r"(?:上次|昨天|之前|刚才|前面|先前|上回)?(?:的)?(?:这件事|那件事|这次|安排|计划|说|聊|做|来)?(?:吧)?"
)
CHECK = re.compile(
    r"(?:那|现在|这次|下次|我们|就|还|能|可以|能不能|可不可以){0,6}(?:按|照|沿用|继续用)"
    r"(?:原来|原定|上次|原|这个|之前)(?:的)?(?:安排|决定|计划|方案)?(?:继续|定下来|办|做|吗|好吗|行吗|可以吗|可行吗){0,4}"
)
REVIEW = re.compile(
    r"(?:请|帮我|回头|看看|我们|一起|这次|实际|最后|后来|那么|这件事|这个安排|到底){0,6}"
    r"(?:复盘(?:一下)?(?:这次|这件事|这次的结果)?|有用|有帮助|有效果|(?:的)?(?:效果|结果)(?:如何|怎样|怎么样|是什么)|"
    r"(?:达到|实现|达成)(?:了)?(?:最初的|原来的|我的|我们的|当时的)?(?:初衷|目标))"
    r"(?:了吗|了没|吗|呢|吧)?"
)
REPORT = re.compile(
    r"(?P<change>更正[，,:：]?|修正[，,:：]?)?(?:这次|后来|最后|本次|活动后|事后)*"
    r"(?:实际结果|实际效果|最终结果|结果反馈|反馈一下|实际反馈|补充结果|这次的结果|实际情况)"
    r"(?:是|为|[，,:：])+(?P<body>.+)"
)
EFFECT = re.compile(
    r"(?:这次|我们|我觉得|我确认|我){0,4}(?P<no>没有|没|并未|未能|没能)?(?:达到|达成|实现)了?(?:原来的|最初的)?(?:初衷|目标)(?:了)?"
)
OP = {"≤": "上限", "<": "须低于", "≥": "下限", ">": "须高于"}


def plans(ctx):
    """Only a literal choice for this session can be a current plan."""
    by_slot = defaultdict(list)
    for name, when, _, refs in ctx.choices:
        source = ctx.events[refs[0]["id"] - 1]
        if source["kind"] != "decision" or len(DATE.findall(known(source))) > 1:
            continue
        if not when and re.search("下次|下一场|本次|这次", known(source)):
            dates = [(d, r) for d, r in ctx.dates if r["id"] < source["id"]]
            if len({d for d, _ in dates}) == 1:
                when, anchor = dates[-1]
                refs = refs + [anchor]
        if not when or when < ctx.now:
            continue
        if ctx.cancelled and source["id"] <= ctx.cancelled["id"]:
            continue
        if any(
            e["id"] > source["id"]
            and (
                e.get("cancelled")
                or (
                    e["kind"] == "turn"
                    and not e.get("discussion")
                    and not e.get("claims")
                    and re.search(r"我(?:不选|拒绝)" + re.escape(name), known(e))
                    and not TENTATIVE.search(known(e))
                    and day(known(e), ctx.year) in (None, when)
                )
            )
            for e in ctx.visible
        ):
            continue
        by_slot[(when, occurrence(known(source)))].append((name, refs))
    for (d, slot), proposals in sorted(by_slot.items()):
        # A second, unlinked choice is not permission to guess which won.
        if len({name for name, _ in proposals}) == 1:
            name, refs = proposals[-1]
            yield name, d, slot, refs


def assess(ctx, plan, asked=False):
    """Use the event date, not today's limit or order of import."""
    name, d, slot, origin = plan
    active = applicable([r for r in ctx.rules if r.name == name], d)
    when = label(d) + slot
    if not active or len({r.unit for r in active}) != 1:
        if asked:
            ctx.add(
                "fits",
                None,
                f"{when}原计划用{name}，还缺能核对的适用条件。",
                origin,
                name,
                d,
            )
        return
    unit = active[0].unit
    _, values = ctx.measurements(name, d, slot, unit)
    evidence = list(origin) + [proof for rule in active for proof in rule.refs]
    for _, _, _, r, _ in values:
        evidence.append(r)
        evidence.extend(
            ref(ctx.events[i - 1]) for i in ctx.events[r["id"] - 1].get("depends", [])
        )
    numbers = {n for _, n, _, _, _ in values}
    if len(numbers) != 1:
        if asked:
            need = "多少人" if unit == "人" else "多少" + unit
            ctx.add(
                "fits",
                None,
                f"{when}用{name}，这次确定是{need}？",
                evidence,
                name,
                d,
                missing=unit if not numbers else None,
                slot=slot,
                anchors=[r["id"] for r in origin],
            )
        return
    n = next(iter(numbers))
    verdicts = {r.fits(n) for r in active}
    fit = next(iter(verdicts)) if len(verdicts) == 1 else None
    # A passive hint needs new evidence *and* an unambiguous adverse effect.
    # Only an explicit question invites speculation-free alternatives/unknowns.
    if not asked and (
        fit is not False or max(r["id"] for r in evidence) <= origin[0]["id"]
    ):
        return
    variants = {(r.op, r.n) for r in active}
    limits = "、".join(f"{OP[op]}{v:g}{unit}" for op, v in sorted(variants))
    # A change in the limit is only asserted if both editions are available
    # and the replacement is explicit. Otherwise cite only the current rule.
    if fit is False and len(active) == 1:
        rule = active[0]
        previous = applicable(
            [
                r
                for r in ctx.rules
                if r.name == name and r.unit == unit and r.id < origin[0]["id"]
            ],
            d,
        )
        if (
            len(previous) == 1
            and rule.id > origin[0]["id"]
            and rule.supersedes(previous[0])
            and rule.op == previous[0].op
            and rule.op in ("≤", "≥")
            and previous[0].fits(n)
        ):
            before = previous[0]
            direction = "降至" if before.n > rule.n else "提高到"
            limits = f"{OP[rule.op]}从{before.n:g}{unit}{direction}{rule.n:g}{unit}"
            evidence.extend(before.refs)
    if fit is None:
        text = f"{when}{name}的资料说法不同（{limits}），{n:g}{unit}能否按原计划安排还不能确认。"
    elif fit:
        prefix = "资料分别写着" if len(variants) > 1 else ""
        text = f"{when}，{name}{prefix}{limits}，{n:g}{unit}符合这项限制。"
    else:
        issue = "不符合这项限制"
        if len(variants) == 1 and active[0].op == "≤":
            issue = f"超出{n - active[0].n:g}{unit}"
        if len(variants) > 1:
            issue = "按这些说法都不符合限制"
            limits = "资料分别写着" + limits
        text = f"{when}，{name}{limits}，按{n:g}{unit}安排{issue}。"
    ctx.add("fits", fit, text, evidence, name, d, amount=n, unit=unit)


def notice(events):
    """One replaceable hint, no log append, notifications or foreign lookup."""
    if not any(e["kind"] == "decision" for e in events) or not any(
        e["kind"] == "fragment" for e in events
    ):
        return
    ctx = Answer(events)
    for plan in plans(ctx):
        assess(ctx, plan)
        if ctx.points:
            return {
                "text": ctx.points[0]["text"],
                "claims": ctx.points,
                "asOf": str(ctx.now),
            }


def one(ctx, kind):
    rows = [e for e in ctx.visible if e["kind"] == kind]
    if len(rows) == 1:
        return rows[0]["id"]


def report(raw, s, ctx, match):
    """Record an observation, never promote it to proof of success or consent."""
    effect = EFFECT.fullmatch(match["body"] if match else s)
    # A report may include an unresolved second observation. Preserve it
    # verbatim; only an unambiguous whole-statement verdict can rate the goal.
    first = re.split(r"[。！!\n]", raw.strip(), maxsplit=1)[0]
    if (not effect and TENTATIVE.search(compact(first))) or re.search(
        r"[？?]|[吗呢]$|尚未|未知|帮我发|授权|批准|请发送", s
    ):
        return hold(raw, "还没有确定的反馈，先不记成结果。")
    prior = [e for e in ctx.visible if e.get("outcome")]
    replaces = None
    about = one(ctx, "decision")
    goal = one(ctx, "goal")
    if match and match["change"]:
        if len(prior) != 1:
            return hold(raw, "请说明要更正哪一次结果。", clarify=True)
        replaces = prior[0]["id"]
        about, goal = prior[0].get("about"), prior[0].get("aim")
    return {
        "kind": "feedback",
        "text": raw,
        "utterance": raw,
        "via": "local",
        "fallback": "evidence",
        "scope": "仅本事项",
        "suggestion": "",
        "private": True,
        "outcome": True,
        "replaces": replaces,
        "aim": goal,
        "about": about,
        "achieved": (not bool(effect["no"])) if effect else None,
        "reply": "已更正这次的反馈，原话仍留在当时的记录里。"
        if replaces
        else "记下了这次的实际反馈，只留在这件事里。",
    }


def prior_check(ctx, report, about):
    """A recorded check is evidence of a comparison, never of the user's motive."""
    if not report or not about or about in ctx.hidden:
        return
    # Corrections replace what happened, not the original time of observation.
    while report.get("replaces"):
        if report["replaces"] in ctx.hidden:
            return
        report = ctx.events[report["replaces"] - 1]
    for row in reversed(ctx.events[about : report["id"] - 1]):
        if row["id"] in ctx.hidden:
            continue
        if not row.get("recheck"):
            if row["kind"] in ("fragment", "fact", "decision", "goal"):
                return
            continue
        for p in row.get("claims", []):
            if p["property"] != "fits":
                continue
            if p["value"] is None:
                return
            ids = {r["id"] for r in p["evidence"]}
            if about in ids:
                if not ctx.hidden.intersection(ids):
                    ctx.add(
                        "checked",
                        p["value"],
                        "\n当时核对过的条件是「" + p["text"].strip("。") + "」。",
                        p["evidence"],
                        p["subject"],
                        date.fromisoformat(p["date"]),
                    )
                return


def review(raw, ctx):
    reports = [e for e in ctx.visible if e.get("outcome")]
    if "这次" in raw:
        current_goal = one(ctx, "goal")
        current_choice = one(ctx, "decision")
        reports = [
            e
            for e in reports
            if e["aim"] == current_goal and e["about"] == current_choice
        ]
    item = reports[-1] if reports else None
    if item:
        reports = [
            e
            for e in reports
            if e["aim"] == item["aim"] and e["about"] == item["about"]
        ]
    # Freeze the context of a report. Later decisions cannot explain it.
    aim = item.get("aim") if item else one(ctx, "goal")
    about = item.get("about") if item else one(ctx, "decision")
    if aim and aim not in ctx.hidden:
        goal = ctx.events[aim - 1]
        ctx.add(
            "goal",
            goal["text"],
            f"当时想做到「{goal['text'].strip('。')}」。",
            lines(goal),
        )
    if about and about not in ctx.hidden:
        decision = ctx.events[about - 1]
        why = decision.get("reason", "")
        proof = lines(decision)
        if why:
            proof.extend(lines(decision, "reason"))
        choice = decision["text"].strip("。")
        reason = "当时没有留下明确理由。" if not why else ""
        if why and compact(why).strip("。") not in compact(choice):
            reason = f"当时的理由是「{why}」。"
        ctx.add("decision", choice, f"\n当时的决定是「{choice}」。" + reason, proof)
    prior_check(ctx, item, about)
    if not reports:
        ctx.add("outcome", None, "\n还没有实际反馈，不能判断是否达到初衷。")
    else:
        for e in reports[-3:]:
            ctx.add(
                "outcome",
                e["text"],
                f"\n你反馈过「{e['text'].strip('。')}」。",
                lines(e),
            )
        effects = {e["achieved"] for e in reports if e["achieved"] is not None}
        if (
            len(effects) == 1
            and aim
            and aim not in ctx.hidden
            and all(e["aim"] == aim for e in reports)
        ):
            effect = next(iter(effects))
            ctx.add(
                "achieved",
                effect,
                "\n按你的反馈，"
                + ("达到了" if effect else "没达到")
                + "当时的目标。还不能由此确定原因。",
                lines(ctx.events[aim - 1])
                + [r for e in reports if e["achieved"] is not None for r in lines(e)],
            )
        else:
            ctx.add("achieved", None, "\n还不能确认是否达到初衷，也不能据此判断原因。")
    return ctx.response(raw)


def lines(e, field="text"):
    return [
        ref(e, i, field)
        for i, line in enumerate(e[field].split("\n"), 1)
        if line.strip()
    ]


def clarify(raw, s, events):
    """A bare figure may answer *only* the immediately preceding scoped question."""
    prior = events[-1]
    if prior.get("awaitingScope") and prior.get("asOf") == str(today()):
        rest = DATE.sub("", s)
        if (DATE.search(s) or occurrence(s)) and re.fullmatch(
            r"(?:是|就|只改|改)?(?:上午|下午|早上|中午|晚上|第[一二三四五六七八九十\d]+)?(?:这场|那场|场|那天|的)?",
            rest,
        ):
            return correction(raw, known(prior), events, scope_reply=s)
    if (
        not prior.get("recheck")
        or prior.get("asOf") != str(today())
        or len(prior.get("claims", [])) != 1
    ):
        return
    question = prior["claims"][0]
    unit = question.get("missing")
    if not unit:
        return
    amount = AMOUNT.fullmatch(
        re.sub(r"^(?:我确认|确定|这次|本次|是|共|有){0,4}", "", s)
    )
    if not amount or number(amount[1]) is None or canonical(amount[2]) != unit:
        return
    slot = question["slot"]
    when = question["date"]
    scope = label(date.fromisoformat(when)) + slot
    fact = {
        "kind": "fact",
        "text": raw,
        "utterance": raw,
        "applies": when,
        "slot": slot,
        "scope": scope,
        "quantity": amount[0],
        "depends": question["anchors"],
    }
    # Compute the answer and the new fact against the same prospective revision.
    ctx = Answer([*events, dict(fact, id=len(events) + 1, at=time.time())])
    scoped = list(plans(ctx))
    if len(scoped) != 1:
        return hold(raw, "场次有变化，请说明是哪一场。", clarify=True)
    assess(ctx, scoped[0], asked=True)
    return {**ctx.response(raw), **fact, "recheck": True}


# Only an explicit user correction counts as a misunderstanding. No background
# monitoring, training export or inference from routine changes of mind.
MISREAD = re.compile(
    r"^(?:你理解错了|你误会了|你听错了|你记错了|你搞错了|刚才理解错了)(?:[，,。:：]|$)"
)


def misunderstanding(raw, s, events):
    if (
        re.fullmatch(
            r"(?:之前|上次|刚才|你|知行|有|哪些|哪里|什么|了|过|的|[？?]|理解错|误解|误会){1,12}",
            s,
        )
        and re.search("理解错|误解|误会", s)
        and re.search("哪里|哪些|什么", s)
    ):
        ctx = Answer(events)
        # A later change of plan cannot undo an earlier misunderstanding.
        corrections = [
            e for e in events if e.get("misread") and e["id"] not in ctx.hidden
        ]
        if not corrections:
            ctx.add("misread", None, "这里还没有你明确指出的误解。")
        for e in corrections[-3:]:
            ctx.add(
                "misread", e["text"], f"你指出过「{e['text'].strip('。')}」。", lines(e)
            )
        return ctx.response(raw)
    m = MISREAD.match(s)
    if not m or re.search("[？?]|授权|批准|撤回|取消|暂停|发给|发送|下单", s):
        return
    edit = correction(raw, s[m.end() :], events)
    if edit and edit.get("quantity"):
        return dict(edit, misread=True, private=True)
    return {
        "kind": "feedback",
        "text": raw,
        "utterance": raw,
        "scope": "仅本事项",
        "misread": True,
        "private": True,
        "suggestion": "",
        "via": "local",
        "fallback": "evidence",
        "reply": "记下了这次理解偏差。原安排还没改。",
    }


def edit_during_work(raw, events, control, reviewing):
    """Keep a tentative edit from invalidating work or allowing delivery."""
    s = compact(raw).strip("。！!")
    if QUESTION.search(s):
        return control
    change = None
    if events[-1].get("awaitingScope"):
        change = clarify(raw, s, events)
    if not change:
        change = (
            misunderstanding(raw, s, events)
            if MISREAD.match(s)
            else correction(raw, s, events)
        )
    if not change:
        return control
    if change.get("quantity"):
        change["reply"] += (
            "旧稿仅留作历史。" if reviewing else "旧稿不会交付，如需重做请重新委托。"
        )
        return change
    # An explicit new instruction already supersedes the old job even if
    # its target still needs clarification. The old ticket must not thaw.
    if change.get("awaitingScope") and control.get("redirect"):
        return dict(change, redirect=True, reply=control["reply"] + change["reply"])
    if change.get("clarify") or change.get("misread"):
        return {
            **change,
            "kind": "turn" if reviewing else "freeze",
            "discussion": True,
            "reply": change["reply"]
            + ("原稿仍待你确认。" if reviewing else "先不交付。"),
        }
    return control


def respond(raw, events):
    s = compact(raw).strip("。！!")
    event = clarify(raw, s, events) or misunderstanding(raw, s, events)
    if event:
        return event
    # Speech may omit punctuation. A question or a bare objective is not
    # evidence that somebody reported an outcome.
    match = REPORT.fullmatch(s)
    if match and re.fullmatch(
        r"(?:什么|如何|怎样|怎么样|多少|哪些)(?:的|情况|人)?[呢呀啊]?[？?]*",
        match["body"],
    ):
        return review(raw, Answer(events))
    effect = EFFECT.fullmatch(s)
    if match or (effect and (effect["no"] or re.search("了|确认|觉得", s))):
        return report(raw, s, Answer(events), match)
    if effect or REVIEW.fullmatch(s.rstrip("？?")):
        return review(raw, Answer(events))
    if s == "继续这件事" and next(
        (
            e["kind"] == "pause"
            for e in reversed(events)
            if e["kind"] in ("pause", "resume")
        ),
        False,
    ):
        return
    asked = CHECK.fullmatch(s.rstrip("？?"))
    if not (asked or CONTINUE.fullmatch(s.rstrip("？?"))):
        return
    if not any(e["kind"] == "fragment" or e.get("cancelled") for e in events):
        return
    ctx = Answer(events)
    upcoming = list(plans(ctx))
    if ctx.cancelled and not upcoming:
        ctx.add("cancelled", True, "这次已经取消，原安排不再沿用。", [ctx.cancelled])
    elif asked and len(upcoming) != 1:
        ctx.add("date", None, "要核对的是哪一天的哪项安排？")
    else:
        for plan in upcoming:
            assess(ctx, plan, asked)
    if not ctx.points and len(upcoming) == 1:
        name, d, slot, origin = upcoming[0]
        ctx.add("plan", name, f"{label(d)}{slot}原计划用{name}。", origin, name, d)
    if not ctx.points and ctx.choices and not upcoming:
        ctx.add("plan", None, "有之前的选择，还不能确认接下来沿用哪一项。")
    if ctx.points:
        return dict(ctx.response(raw), recheck=True)
