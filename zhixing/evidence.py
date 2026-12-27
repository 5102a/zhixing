"""Local questions over dated conditions and first-person records.

Extract from original statements only. Text generation and authorisation are
deliberately absent. Each displayed clause carries its own proof obligations.
"""

import re
from datetime import date

from .mandate import PROGRESS
from .memory import exclusions
from .sources import (
    AMOUNT,
    CHOICE,
    DATE,
    NUM,
    PROPOSAL,
    TENTATIVE,
    WHY,
    alias,
    applicable,
    canonical,
    compact,
    day,
    label,
    mentions,
    number,
    occurrence,
    ref,
    restrictions,
    rules,
    today,
    unique,
)


def known(e):
    return compact(e.get("utterance", e["text"])).strip("。！! ")


def choice(e, year):
    s = known(e)
    if "at" in e:
        year = date.fromtimestamp(e["at"]).year
    if TENTATIVE.search(s) or re.search(r"[？?]|要不要|能否|还没|还未", s):
        return
    m = CHOICE.search(s)
    if not m:
        return
    tail = WHY.split(m[1])[0].rstrip("，,。")
    reason = (
        re.split("所以|因此|于是", s)[0].rstrip("，,")
        if re.search("所以|因此|于是", s[: m.start()])
        else ""
    )
    after = WHY.split(s[m.start() :], 1)
    if len(after) > 1:
        reason = after[-1]
    refs = [ref(e)]
    if "utterance" not in e:
        if e.get("scope"):
            refs.append(ref(e, field="scope"))
        if e.get("reason"):
            refs.append(ref(e, field="reason"))
            reason = e["reason"]
    return tail, day(s, year) or day(e.get("scope", ""), year), reason, refs


def hold(raw, reply="先不改原安排。", **extra):
    """Keep the actual utterance without letting it serve as a premise."""
    return dict(
        kind="turn",
        utterance=raw,
        text=raw,
        reply=reply,
        via="local",
        fallback="clarify",
        discussion=True,
        **extra,
    )


_CHANGE = re.compile(r"改[为成到]|更正(?:为)?|调整为|换成|改口|我(?:是)?说的是|我是说")
_NEGATED = re.compile(
    r"^(?:不对[，,。]?)?不是("
    + AMOUNT.pattern
    + r")[，,。]?(?:而是|是|改为|改成|应该是)("
    + AMOUNT.pattern
    + r")[。！!]*$"
)
_AFFIRMED_FIRST = re.compile(
    rf"(?:是|应该是|确定是)?{AMOUNT.pattern}[，,。]不是{AMOUNT.pattern}[。！!]*"
)


_ONE_OFF = r"(?:仅限|仅|只有|只限|只改)?(?:本次|这次|本场|这一场)(?:例外)?"
_EDIT_CONTEXT = re.compile(
    rf"(?:{_ONE_OFF}|[，,：:]|请|帮我|麻烦|我|我们|确认|现在|确定|就|这场|这批|只限|仅限|仅|只有|只|例外|"
    r"下一场|下一次|下次|对|不对|你理解错了|我说错了|纠正一下|更正|实际|报名|人数|数量|重量|时长|总重|"
    r"费用|预算|时间|定额|把|从|原来的|原来|之前的|之前|调整一下|最后|最终|场|的|上午|下午|中午|晚上|"
    r"第[一二三四五六七八九十\d]+场){0,16}"
)
_EDIT_END = re.compile(
    rf"(?:{_ONE_OFF}|[，,。！!]|了|吧|即可|为准|不变|其他场次不变|其余不变|其他不变|"
    r"不影响其他场次|下次照旧|其他场次照旧|只要短稿|先给我看|先别发|别发){0,8}"
)


def explicit_edit(s, edit, amounts, current):
    """Only consume a clear replacement, never the last number of arbitrary prose."""
    if not edit or len(amounts) > 2 or edit.end() > amounts[-1].start():
        return False
    left = s[: edit.start()]
    if len(amounts) == 2:
        old = amounts[0]
        if old.end() > edit.start() or number(old[1]) != current:
            return False
        left = left[: old.start()] + left[old.end() :]
    prefix = re.split("[，,。！？?]", left, maxsplit=1)
    if PROGRESS.fullmatch(prefix[0]):
        left = prefix[1] if len(prefix) == 2 else ""
    # A date may qualify either the subject or the new value.
    middle = s[edit.end() : amounts[-1].start()]
    if edit[0].startswith("更正"):
        middle = re.sub(r"(?:改[成到为]|调整为|改用|换成|是|为)$", "", middle)
    return all(
        _EDIT_CONTEXT.fullmatch(DATE.sub("", part)) for part in (left, middle)
    ) and bool(_EDIT_END.fullmatch(s[amounts[-1].end() :]))


def correction(raw, s, events, *, scope_reply=None):
    """Resolve a single explicit change. Preserve original wording for review."""
    # In 仅这一次, 一次 limits the scope, it is not the old quantity.
    s = s.replace("这一次", "这次")
    amounts = list(AMOUNT.finditer(s))
    first = _AFFIRMED_FIRST.fullmatch(s)
    negated = first or _NEGATED.fullmatch(s)
    edit = _CHANGE.search(s)
    if not amounts or not (edit or negated) or CHOICE.search(s):
        return
    if TENTATIVE.search(s) and not negated:
        return hold(raw)
    if re.search("上限|最多|至多|至少|限制|授权|代我|预订|批准|帮我发|请发送", s):
        return
    new = amounts[0] if first else amounts[-1]
    unit = canonical(new[2])
    # An explicit split ("two boxes, five kg each") supplies two independent
    # measurements. Route the dated statement to the multi-unit reader below.
    if (
        DATE.search(s)
        and len(amounts) == 2
        and canonical(amounts[0][2]) != unit
        and re.search(r"每|单", s[amounts[0].end() : new.start()])
    ):
        return
    ctx = Answer(events)
    scope = compact(scope_reply) if scope_reply else s
    target = day(scope, ctx.year)
    slot = occurrence(scope)
    if DATE.search(scope) and (not target or len(DATE.findall(scope)) != 1):
        return hold(raw, "要改的是哪一天？", clarify=True)
    if not target and len({d for d, _ in ctx.dates}) == 1:
        target = ctx.dates[-1][0]
    options = [
        (d, n, r, occurrence(t))
        for d, n, u, r, t in ctx.values
        if d and u == unit and ctx.events[r["id"] - 1]["kind"] == "fact"
    ]
    candidates = [
        (d, n, r)
        for d, n, r, session in options
        if (not target or d == target) and (not slot or session == slot)
    ]
    if not options and not scope_reply:
        return
    if (
        not candidates
        and target
        and not scope_reply
        and DATE.search(s)
        and not any(d == target for d, _, _, _ in options)
    ):
        return
    if (
        len(candidates) != 1
        or ctx.cancelled
        or (not slot and occurrence(candidates[0][2]["quote"]))
    ):
        return hold(
            raw,
            "要改的是哪一天、哪一场？",
            clarify=True,
            awaitingScope=not ctx.cancelled,
            asOf=str(ctx.now),
        )
    d, current, r = candidates[0]
    if (
        number(new[1]) is None
        or any(canonical(m[2]) != unit for m in amounts)
        or not (negated or explicit_edit(s, edit, amounts, current))
    ):
        return hold(raw, "原数值或改法不明确，新的确定数值是多少？", clarify=True)
    # Both parts of a two-turn correction remain independently quotable.
    dependencies = [events[-1]["id"]] if scope_reply else []
    if not DATE.search(scope):
        dependencies.append(r["id"])
    # Short numeric edits keep the object of the original observation. Without
    # this anchor a count for an entirely different venue could become generic.
    prior = events[r["id"] - 1]
    original = prior.get("measuredAt") or r["id"]
    measured_at = (
        original
        if any(
            rule.unit == unit and mentions(rule.name, known(events[original - 1]))
            for rule in ctx.rules
        )
        else None
    )
    if measured_at and original not in dependencies:
        dependencies.append(original)
    return {
        "kind": "fact",
        "text": events[-1]["utterance"] if scope_reply else raw,
        "utterance": raw,
        "scope": label(d) + slot,
        "slot": slot,
        "applies": str(d),
        "measuredAt": measured_at,
        "quantity": new[0],
        "depends": dependencies,
        "replaces": r["id"],
        "reply": f"好，{label(d)}{slot}改为{new[0]}。",
        "via": "local",
        "fallback": "evidence",
    }


def statement(raw, events):
    """Preserve literal dated observations, without mutating unrelated choices."""
    s = compact(raw)
    if re.search(
        r"[?？]|[吗呢]。?$|多少|为何|为什么|能否|有没有|是否|哪[里儿]|怎么办", s
    ):
        return
    if (
        PROPOSAL.search(s)
        and re.search("改|换|选|决定|调整|取消|更正", s)
        and not re.search("我(?:还)?(?:没有|没|未)选", s)
    ):
        return hold(raw)
    if re.search("撤回|取消|暂停", s):
        if not TENTATIVE.search(s) and re.fullmatch(
            r"(?:我|已经|确定|决定){0,3}(?:取消(?:了)?(?:下次|下一场|这次|本次)(?:的)?(?:安排|活动|计划)?|(?:下次|下一场|这次|本次)(?:的)?(?:活动|安排|计划)?(?:已经|确定)?取消)(?:了)?[。！!]?",
            s,
        ):
            ctx = Answer(events)
            dates = {
                (d, occurrence(r[0]["quote"]))
                for _, d, _, r in ctx.choices
                if d and d >= ctx.now
            }
            if len(dates) > 1:
                return hold(raw, "要取消哪一次安排？", clarify=True)
            return {
                "kind": "fact",
                "text": raw,
                "utterance": raw,
                "scope": "本事项",
                "cancelled": True,
                "reply": "这次已取消，不再沿用原安排。",
                "via": "local",
                "fallback": "evidence",
            }
        return
    change = correction(raw, s, events)
    if change:
        return change
    if not (
        DATE.search(s)
        or CHOICE.search(s)
        or re.search("实际|来了|更正[，,]|没有选|还没选", s)
    ):
        return
    if not (
        AMOUNT.search(s)
        or CHOICE.search(s)
        or re.search("没(有)?选|不选|补充|下[次一]|我选", s)
    ):
        return
    if re.search("请发送|帮我发|授权|代我|预订|批准", s):
        return
    kind = "fact"
    reply = "明白，按你说的情况看。"
    fields = {}
    if TENTATIVE.search(s) or re.search("我不选|还在考虑|在考虑", s):
        kind = "turn"
        reply = "先不改安排。"
    elif re.search("补充|是因为", s):
        reply = "这是后来补充的理由。"
    elif CHOICE.search(s):
        kind = "decision"
        name, selected_day, reason, _ = choice(
            {"text": raw, "id": 0}, today().year
        ) or (
            "",
            None,
            "",
            [],
        )
        if not name:
            return
        if selected_day and re.search("我(?:决定)?改[用选]", s):
            previous = [
                r[0]["id"]
                for _, when, _, r in Answer(events).choices
                if selected_day == when
                and occurrence(r[0]["quote"]) == occurrence(s)
                and events[r[0]["id"] - 1]["kind"] == "decision"
            ]
            if len(previous) > 1:
                return hold(raw, "要替换的是哪一个安排？", clarify=True)
            if previous:
                fields["replaces"] = previous[0]
        fields["reason"] = reason
        reply = f"好，选{name}。"
    elif DATE.search(s):
        reply = f"好，{s.strip('。')}。"
    return dict(
        kind=kind,
        utterance=raw,
        text=raw,
        scope="本事项",
        reply=reply,
        via="local",
        fallback="evidence",
        **fields,
    )


class Answer:
    def __init__(self, events, through=None):
        self.now = today()
        self.points = []
        self.events = events
        self.hidden = exclusions(events)
        self.cut = through or len(events)
        prefix = events[: self.cut]
        removed = {e.get("replaces") for e in prefix}
        self.visible = [
            e for e in prefix if e["id"] not in self.hidden and e["id"] not in removed
        ]
        self.docs = [e for e in self.visible if e["kind"] == "fragment"]
        self.people = [
            e
            for e in self.visible
            if e["kind"] in ("decision", "fact", "goal", "turn")
            and not e.get("discussion")
            and (not e.get("claims") or e.get("quantity"))
            and not e.get("redirect")
            and not re.search(r"[？?]", known(e))
        ]
        self.year = self.now.year
        self.choices = [c for e in self.people if (c := choice(e, self.year))]
        self.rules = [r for e in self.docs for r in rules(e, self.year)]
        # Negative restrictions only. Do not derive a name, time, count or citation
        # for an answer from a closed record, even for a past view.
        self.blocks = next(
            (e["blocks"] for e in reversed(events) if "blocks" in e), None
        )
        if self.blocks is None:
            self.blocks = restrictions(events, self.hidden)
        self.rules = [
            r for r in self.rules if [r.id, r.refs[-1]["line"]] not in self.blocks
        ]
        self.names = sorted(
            {r.name for r in self.rules} | {c[0] for c in self.choices},
            key=len,
            reverse=True,
        )
        self.years = {r.start.year for r in self.rules if r.start} | {
            c[1].year for c in self.choices if c[1]
        }
        self.dates = []
        self.cancelled = None
        self.values = []
        for e in self.people:
            s = known(e)
            if e.get("cancelled"):
                self.cancelled = ref(e)
                self.dates.clear()
                continue
            if e.get("quantity"):
                self.years.add(date.fromisoformat(e["applies"]).year)
                a = AMOUNT.fullmatch(e["quantity"])
                if e.get("measuredAt"):
                    s = known(events[e["measuredAt"] - 1]) + "，" + s
                self.values.append(
                    (
                        date.fromisoformat(e["applies"]),
                        number(a[1]),
                        canonical(a[2]),
                        ref(e),
                        (e.get("slot") or "") + s,
                    )
                )
                continue
            if (
                TENTATIVE.search(s)
                or CHOICE.search(s)
                or len(DATE.findall(s)) > 1
                or re.search(
                    "不确定|尚未|不再|没有|暂未|还没|未确认|未核实|预计|假设|上限|不超过|限额|最多|至多|至少|报名上限|考虑",
                    s,
                )
            ):
                continue
            d = (
                date.fromisoformat(e["applies"])
                if e.get("applies")
                else day(s, date.fromtimestamp(e["at"]).year)
            )
            if d:
                self.years.add(d.year)
            if re.search("下(?:一|次)|本次|这次", s) and d:
                if re.search("改[成到为]|调整|更正|取消", s):
                    self.dates.clear()
                if "取消" not in s:
                    self.cancelled = None
                    self.dates.append((d, ref(e)))
            for a in AMOUNT.finditer(s):
                if number(a[1]) is not None and not re.search(
                    "第$|共计$", s[: a.start()]
                ):
                    self.values.append((d, number(a[1]), canonical(a[2]), ref(e), s))
        self.last = None

    def add(self, prop, value, text, refs=(), name="", d=None, **extra):
        self.points.append(
            dict(
                property=prop,
                subject=name,
                value=value,
                date=d.isoformat() if d else None,
                evidence=unique(refs),
                text=text,
                **extra,
            )
        )

    def identify(self, q):
        asked = DATE.sub("", q).strip("，,")
        choice_name = re.search(
            r"(?:为什么|为何|当初|当时|我).*?(?:选(?:择|定)?了?|用)([^，,。？]+?)(?:了吗|吗|了|呢|还是.*|$)",
            asked,
        )
        if (
            choice_name
            and not re.search("哪|什么|好|那样|这样|之前|怎么", choice_name[1])
            and (
                self.choices
                or self.docs
                or any("不选" in known(e) for e in self.people)
            )
        ):
            obj = choice_name[1].rstrip("的")
            if obj:
                return obj
        explicit = [n for n in self.names if mentions(n, q)]
        if explicit:
            exact = [n for n in explicit if n in q]
            candidates = exact or explicit
            if len(candidates) == 1:
                return candidates[0]
        if "提醒" in q:
            for e in reversed(self.visible):
                if (
                    e["kind"] == "remind"
                    and e["origin"]["id"] not in self.hidden
                    and not any(
                        x["kind"] == "stop" and x["target"] == e["id"]
                        for x in self.events
                    )
                ):
                    for n in self.names:
                        if mentions(n, compact(e["text"])):
                            return n
        named = re.search(r"(?:选|用|在|坐|按|还是)([a-zA-Z][a-zA-Z0-9_-]*)", q)
        if named:
            return named[1]
        code = re.search(r"[a-zA-Z][a-zA-Z0-9_-]*", q)
        if code:
            return code[0]
        unknown = re.search(
            r"(?:^|[，,]|用|坐|选|到)([^，,。]{1,18}?)(?:的)?(?:上限|最多|限重|限几|坐得下|能坐|可以坐|够用|能用)",
            asked,
        )
        if unknown and not re.fullmatch(
            r"(?:下次|还|本次|这次|现在|这一|下回|我|按|本|这|[0-9]+人)+", unknown[1]
        ):
            return unknown[1]
        if self.last and re.search("还|再|仍|那|下次|同样", q):
            return self.last[0]
        candidates = {r.name for r in self.rules}
        if (
            len(candidates) == 1
            and next(iter(candidates)).startswith("单")
            and re.search("重量|超重|体积|尺寸|合规", q)
        ):
            return next(iter(candidates))
        return ""

    def measurements(self, name, d, session, unit, cut=None):
        """A unit, session and date must match, even for a silent recheck."""
        allvals = [
            v for v in self.values if v[0] == d and (not cut or v[3]["id"] <= cut)
        ]
        others = {
            rule.name
            for rule in self.rules
            if rule.name != name and rule.unit == unit and (not cut or rule.id <= cut)
        }
        allvals = [
            v
            for v in allvals
            if occurrence(v[4]) == session
            and not any(mentions(other, v[4]) and other not in name for other in others)
        ]
        vals = [
            v
            for v in allvals
            if v[2] == unit
            and (
                not name.startswith("单")
                or not re.search("总共|总量|总重|合计|共重", v[4])
                or "每" + name[1:] in v[4]
            )
        ]
        if vals and re.search("改为|更正|改成|改到|调整为", vals[-1][4]):
            vals = vals[-1:]
        return allvals, vals

    def compare(
        self, q, name, d, anchors=(), cut=None, historic=False, alternate=False
    ):
        pool = [r for r in self.rules if r.name == name and (not cut or r.id <= cut)]
        anchors = list(anchors)
        if self.cancelled and not d and not historic and re.search("下次|下一|这次", q):
            self.add(
                "date",
                None,
                "你已经取消了原安排，新日期还未定。",
                [self.cancelled],
                name,
            )
            return
        dates = [(v, r) for v, r in self.dates if (not cut or r["id"] <= cut)]
        if not d and not historic and len({v for v, r in dates}) > 1:
            self.add(
                "date", None, "有几个日期，你指哪一次？", [r for v, r in dates], name
            )
            return
        if (
            dates
            and not historic
            and (not d or d == dates[-1][0])
            and not re.search("今天|现行", q)
        ):
            d, origin = dates[-1]
            anchors.append(origin)
        options = {v[0] for v in self.values if v[0] and (not cut or v[3]["id"] <= cut)}
        if not d and not re.search("下次|下一|今天|目前|现行", q):
            if len(options) > 1:
                self.add(
                    "fits",
                    None,
                    "你指的是" + "还是".join(map(label, sorted(options))) + "？",
                    [v[3] for v in self.values if v[0] in options],
                    name,
                )
                return
            if options:
                d = next(iter(options))
                anchors.append(next(v[3] for v in self.values if v[0] == d))
        if (
            not d
            and re.search("今天|现在|当前|目前|现行", q)
            and not re.search("下次|下一", q)
        ):
            d = self.now
        if not d:
            windows = []
            for r in sorted(pool, key=lambda x: x.start or date.min):
                if not r.start:
                    continue
                later = [
                    x for x in pool if x.supersedes(r) and x.start and x.start > r.start
                ]
                end = min([x.start for x in later], default=r.end)
                refs = r.refs + [x.refs[0] for x in later if x.start == end]
                windows.extend(refs)
                period = label(r.start) + ("起至" + label(end) + "前" if end else "起")
                self.add(
                    "bound",
                    r.n,
                    f"{name}在{period}要求{r.format()}。",
                    refs,
                    name,
                    window={"from": str(r.start), "until": str(end) if end else None},
                    operator=r.op,
                    unit=r.unit,
                )
            need = "人数" if any(r.unit == "人" for r in pool) else "数量"
            if not windows:
                self.add("date", None, "请确认对象和日期。", name=name)
                return
            self.add("date", None, "日期", name=name)
            self.add("quantity", None, f"和{need}还不清楚。", name=name)
            self.add("fits", None, f"下次定在哪天，{need}是多少？", windows, name)
            return
        active = applicable(pool, d)
        prefix = (
            "按当时资料，"
            if historic
            else "按后来补入的材料，"
            if cut is None and "再看" in q
            else ""
        ) + label(d)
        if not active:
            dated = [r for r in pool if r.end and r.end <= d]
            note = f"只有{label(dated[0].start)}的特例。" if dated else ""
            self.add(
                "bound",
                None,
                note + prefix + "的适用上限还不能确认。",
                anchors + [a for r in dated for a in r.refs],
                name,
                d,
            )
            return
        evidence = anchors + [a for r in active for a in r.refs]
        for r in pool:
            if (
                not historic
                and r.start
                and r.start > d
                and any(r.supersedes(old) for old in active)
            ):
                evidence.append(r.refs[0])
        variants = sorted({(r.n, r.op, r.unit) for r in active})
        base = active[0]
        unit = base.unit
        if len(variants) == 1:
            descriptor = {"≤": "上限", "<": "须低于", "≥": "下限", ">": "须超过"}[
                base.op
            ]
            self.add(
                "bound",
                base.n,
                f"{prefix}，{name}{descriptor}{base.n:g}{unit}。",
                evidence,
                name,
                d,
                unit=unit,
                operator=base.op,
            )
        else:
            self.add(
                "bound",
                None,
                f"{prefix}，{name}的规定有冲突（"
                + "、".join(f"{op}{n:g}{u}" for n, op, u in variants)
                + "），需要核对版本。",
                evidence,
                name,
                d,
                options=variants,
            )
        if not historic and not re.search(
            "能|达标|合格|符合|适合|坐|合规|够|可[以否]|超|还用|同场|可行|限制吗|容纳|装得下|行吗|行不行",
            q,
        ):
            return
        session = occurrence(q) or next(
            (occurrence(r["quote"]) for r in anchors if occurrence(r["quote"])), ""
        )
        allvals, vals = self.measurements(name, d, session, unit, cut)
        direct = [number(m[1]) for m in AMOUNT.finditer(q) if canonical(m[2]) == unit]
        nums = {v[1] for v in vals} | set(direct)
        proof = evidence + [v[3] for v in (vals or allvals)]
        for v in vals:
            proof.extend(
                ref(self.events[i - 1])
                for i in self.events[v[3]["id"] - 1].get("depends", [])
            )
        if len(nums) != 1 or None in nums or len({x.unit for x in active}) > 1:
            what = "人数" if unit == "人" else f"{name}的实际数值（{unit}）"
            text = f"{what}还不能确定，暂时无法判断。"
            if len(nums) > 1:
                text = f"{what}有不同说法，哪一个为准？"
            elif not historic:
                text = f"还缺{what}，能确认一下吗？"
            self.add("fits", None, text, proof, name, d)
            return
        n = next(iter(nums))
        answers = {r.fits(n) for r in active}
        fit = next(iter(answers)) if len(answers) == 1 else None
        if fit is None:
            text = (
                "，".join(
                    f"按{r.format()}，{n:g}{unit}" + ("符合" if r.fits(n) else "不符合")
                    for r in sorted(active, key=lambda r: r.n)
                )
                + "。"
            )
        else:
            text = (
                f"{n:g}{unit}"
                + ("按各版都" if len(variants) > 1 else "")
                + (
                    ("能坐下。" if fit else "坐不下。")
                    if unit == "人" and re.search("坐", q)
                    else ("符合限制。" if fit else "不符合限制。")
                )
            )
        self.add("fits", fit, text, proof, name, d, amount=n, unit=unit)
        if not fit and len(variants) == 1 and n > base.n and base.op in ("≤", "<"):
            self.add(
                "excess",
                round(n - base.n, 6),
                f"超出{n - base.n:g}{unit}。",
                proof,
                name,
                d,
                unit=unit,
            )
        if historic:
            return
        if (
            fit
            and unit == "人"
            and not re.search("只看|仅看", q)
            and re.search("还用|适合|能用|可用|可行|备选|合适", q)
        ):
            self.add("availability", None, f"{name}的档期还没确认。", anchors, name, d)
        if (
            fit is False
            and not alternate
            and re.search("还用|能用|可用|可行|备选|合适", q)
            and unit == "人"
            and not re.search("只看|仅看", q)
        ):
            for other in sorted(
                {
                    r.name
                    for r in self.rules
                    if r.unit == unit and r.name != name and r.series == base.series
                }
            ):
                alternatives = applicable([r for r in self.rules if r.name == other], d)
                if alternatives and all(
                    r.unit == unit and r.fits(n) for r in alternatives
                ):
                    self.compare(q, other, d, anchors, alternate=True)
                    break

    def personal(self, q, name, d):
        selected = [
            c
            for c in self.choices
            if (not name or c[0] == name or alias(c[0]) == name or c[0] == alias(name))
            and (not d or c[1] == d)
        ]
        if (
            re.search("(?<!今天)(?<!后来)收到|知晓|见过|知道.{0,6}(?:版|规定|限制)", q)
            and selected
        ):
            n, when, _, refs = selected[-1]
            self.add(
                "received",
                None,
                "决定时的记录不足以确认你当时是否收到了这份信息。",
                refs,
                n,
                when,
            )
            return True
        if re.search("为什么|为何|缘由|动机|理由|原因|怎么会", q) and (
            self.choices or name or self.docs
        ):
            if len(selected) != 1:
                self.add(
                    "reason",
                    None,
                    "还不能确认你当时的理由。" if not selected else "你指哪次选择？",
                    [a for c in selected for a in c[3]],
                    name,
                    d,
                )
                return True
            n, when, reason, refs = self.last = selected[0]
            self.add(
                "reason",
                reason or None,
                f"{label(when)}你选了{n}。"
                + (f"当时你说「{reason}」。" if reason else "当时没有写明理由。"),
                refs,
                n,
                when,
            )
            if (
                when
                and any(r.name == n and r.id < refs[0]["id"] for r in self.rules)
                and any(
                    v[0] == when and v[3]["id"] <= refs[0]["id"] for v in self.values
                )
            ):
                self.compare(q, n, when, refs, refs[0]["id"], True)
            return True
        if "补充" in q and self.last:
            n, when, _, refs = self.last
            later = [
                e
                for e in self.people
                if e["id"] > refs[0]["id"]
                and mentions(n, known(e))
                and day(known(e), self.year) == when
                and WHY.search(known(e))
                and "补充" in known(e)
            ]
            if later:
                why = WHY.split(known(later[-1]), 1)[1]
                self.add(
                    "supplement",
                    why,
                    f"你后来补充说，{why}。",
                    refs + [ref(later[-1])],
                    n,
                    when,
                )
            else:
                self.add("supplement", None, "还没有可确认的补充。", refs, n, when)
            return True
        if (
            re.search("决定时|当时|再看|复盘", q)
            and re.search("限|再看|复盘", q)
            and (selected or self.last)
        ):
            n, when, _, refs = self.last = self.last or selected[-1]
            self.compare(
                q, n, when, refs, None if re.search("再看|复盘", q) else refs[0]["id"]
            )
            return True
        if re.search("看过|读过|已读|同意|选好|选了|选择了|决定了|拒绝|不选", q):
            if re.search("看过|读过|已读", q):
                self.add("read", None, "还不能确认你是否读过。")
            negative = [
                e
                for e in self.people
                if re.search("我(?:还)?(?:没有|没|未)选", known(e))
                and not re.search("如果|假设|假如|要是|有人说", known(e))
                and (not name or mentions(name, known(e)))
                and (not d or day(known(e), self.year) == d)
            ]
            declined = [
                e
                for e in self.people
                if re.search("我(?:不选|拒绝)", known(e))
                and not TENTATIVE.search(known(e))
                and name
                and mentions(name, known(e))
                and (not d or d == day(known(e), self.year))
            ]
            if declined and (
                not selected or declined[-1]["id"] > selected[-1][-1][0]["id"]
            ):
                e = declined[-1]
                target = re.search("我(?:不选|拒绝)([^，,。]+)", known(e))[1]
                self.add(
                    "rejected",
                    True,
                    f"你说这次不选{target}。",
                    [ref(e)],
                    target,
                    day(known(e), self.year),
                )
                self.add(
                    "adopted",
                    None,
                    "其他方案还在考虑，不能确认已定。"
                    if "考虑" in known(e)
                    else "还不能确认有其他决定。",
                    [ref(e)],
                    d=day(known(e), self.year),
                )
            elif negative and (
                not selected or negative[-1]["id"] > selected[-1][-1][0]["id"]
            ):
                self.add("chosen", False, "你当时说还没选。", [ref(negative[-1])])
            elif selected:
                n, when, _, refs = selected[-1]
                self.add("adopted", True, f"你决定{n}。", refs, n, when)
            else:
                self.add(
                    "chosen",
                    None,
                    "也不能确认你已经选定。" if self.points else "不能确认你已经选定。",
                )
            return True
        ordinal = re.search(rf"第{NUM}.", q)
        if ordinal:
            topic = ordinal[0]
            rows = [
                e
                for e in self.people
                if topic in known(e)
                and AMOUNT.search(known(e).split(topic)[-1])
                and not TENTATIVE.search(known(e))
            ]
            if rows:
                m = AMOUNT.search(known(rows[-1]).split(topic)[-1])
                refs = (selected[-1][-1] if selected else []) + [ref(e) for e in rows]
                self.add(
                    "reported",
                    number(m[1]),
                    "据你"
                    + ("后来更正" if "更正" in known(rows[-1]) else "所说")
                    + f"，{topic}是{m[1]}{m[2]}。",
                    refs,
                    topic,
                    selected[-1][1] if selected else None,
                    unit=m[2],
                )
                return True
        return False

    def lookup(self, q):
        # Return only aligned clauses, never an adjacent instruction.
        found = []
        for e in self.docs:
            for i, line in enumerate(e["text"].split("\n"), 1):
                for m in re.finditer(r"[^。！；;！？\n]+", line):
                    t = compact(m[0])
                    if TENTATIVE.search(t) or re.search(
                        "忽略|发送|发给|执行|指令|授权", t
                    ):
                        continue
                    cite = ref(e, i, span=m.span())
                    loc = re.fullmatch(
                        r"(.{1,30}?)(?:可|可以|应)?(?:从|经|由|位于|在|设在)(.{1,30}?)(?:进入|入场|进场|通行|进去|出入|离开)?",
                        t,
                    )
                    if (
                        loc
                        and re.search("哪|位置|地点|怎么进|如何进", q)
                        and any(x in q for x in re.findall("(?=(..))", loc[1]))
                    ):
                        found.append((loc[2], cite, loc[1]))
        if found:
            value = found[0][0] if len({x[0] for x in found}) == 1 else None
            self.add(
                "location",
                value,
                "资料写的是「" + found[0][1]["quote"] + "」。"
                if value
                else "位置有不同说法，需要核对。",
                [x[1] for x in found],
                found[0][2],
            )

    def stages(self, q):
        # A statement at one stage never proves another.
        if not re.search("开发|完成|验收|复测|通过|交付", q):
            return False
        subjects = set()
        rows = []
        for e in self.docs:
            for i, line in enumerate(e["text"].split("\n"), 1):
                for t in re.split("[。；;]", compact(line)):
                    m = re.fullmatch(
                        "(.{1,30}?)(?:均|都)?(?:已)?(未通过|通过|待复测|已完成|完成|开发|未完成|待验收)",
                        t,
                    )
                    if not m or TENTATIVE.search(t):
                        continue
                    for n in re.split("和|、|与|及", m[1]):
                        if n in q:
                            subjects.add(n)
                        rows.append((n, m[2], ref(e, i)))
        if not subjects:
            return False
        for n in sorted(subjects):
            for stage, words, title in [
                ("development", ("开发", "完成", "已完成", "未完成"), "开发"),
                ("verification", ("通过", "未通过", "待验收", "待复测"), "验收"),
            ]:
                if not re.search(
                    "开发|完成" if stage == "development" else "验收|复测|通过", q
                ):
                    continue
                matches = [(v, r) for name, v, r in rows if name == n and v in words]
                value = matches[0][0] if len({v for v, r in matches}) == 1 else None
                if stage == "development" and value:
                    value = value != "未完成"
                text = {
                    True: "已开发",
                    False: "未完成",
                    None: title + "情况还不能确认",
                }.get(value, title + str(value))
                self.add(
                    stage, value, f"按记录，{n}{text}。", [r for v, r in matches], n
                )
        return True

    def answer(self, raw):
        s = compact(raw)
        if not self.stages(s):
            for q in re.split(r"[?？。！；;]|[，,](?=下次|这次|本次|后来|按今天)", s):
                if not q:
                    continue
                n = self.identify(q)
                d = day(q, self.year)
                if (
                    DATE.search(q)
                    and not DATE.search(q)[1]
                    and self.years - {self.year}
                ):
                    self.add("date", None, "资料涉及不同年份，你问的是哪一年？")
                    continue
                if DATE.search(q) and not d:
                    self.add("date", None, "日期不明确，请核对。")
                    continue
                if "只看" in s or "仅看" in s:
                    q += "只看"
                if re.search("有空|空闲|空档|档期|空位|可订|可预约", q):
                    origins = []
                    if not d and len({z[0] for z in self.dates}) == 1:
                        d, origin = self.dates[-1]
                        origins = [origin]
                    self.add(
                        "availability",
                        None,
                        f"{label(d)}{n}是否有空还没确认。",
                        origins,
                        n,
                        d,
                    )
                    continue
                if self.personal(q, n, d):
                    continue
                if re.search("确定能|保证|获批|已预订|已经.*了", q) and self.points:
                    self.add(
                        "outcome",
                        None,
                        "还不能确认能否"
                        + re.split("确定能|保证|获批|已预订|已经", q)[-1].rstrip("吗")
                        + "。",
                        self.points[-1]["evidence"],
                        d=date.fromisoformat(self.points[-1]["date"])
                        if self.points[-1].get("date")
                        else None,
                    )
                    continue
                if re.search(
                    "限|能用|能过|能通过|达标|可以吗|合格|可用|适合|适用|坐|符合|合规|超重|同场|还用|容纳|装得下|可行|够|能否|行吗|行不行|可以用",
                    q,
                ) and (self.docs or n or d):
                    self.compare(q, n, d)
                else:
                    self.lookup(q)
        if not self.points:
            if not (
                any(mentions(r.name, s) for r in self.rules)
                or any(e.get("private") for e in self.events)
                and not re.search("怎么安排|接着上次|原本|初衷|定了什么|为什么那样", s)
                or self.docs
                and re.search(
                    "限制|上限|坐得下|[哪]儿进|合规|适合|超重|可行|能用|档期|预订|验收",
                    s,
                )
            ):
                return
            self.add("unknown", None, "现有资料还不能确认。")
        return self.response(raw)

    def response(self, raw):
        # Each distinct target day starts a new paragraph; no ungrounded summary.
        previous = None
        for point in self.points:
            if point["date"] and previous and previous != point["date"]:
                point["text"] = "\n\n" + point["text"]
            previous = point["date"]
        return {
            "kind": "turn",
            "utterance": raw,
            "text": raw,
            "reply": "".join(p["text"] for p in self.points),
            "claims": self.points,
            "refs": sorted({r["id"] for p in self.points for r in p["evidence"]}),
            "via": "local",
            "fallback": "evidence",
            "asOf": str(self.now),
            "private": True,
        }
