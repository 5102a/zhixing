"""A conservative Chinese dialogue policy over append-only, item-local evidence.

Language adapters may rank existing excerpts. Only explicit user language can
change decisions, and nothing in this module can approve or dispatch a job.
"""

import re

from . import evidence as grounding
from . import intent, interpret, revisit
from .language import nearest
from .mandate import PROGRESS, STATUS
from .memory import exclusions, match, normalize, project
from .model import snapshot
from .sources import PROPOSAL
from .subscription import PRIVATE, Unavailable

LOCAL_ONLY = re.compile(
    r"仅离线|仅本机|只在本机|只在本地|不要联网|关闭联网|别联网|不要发给|授权|授予权限|同意执行|批准执行|关闭.*Codex",
    re.IGNORECASE,
)

DAY = r"(?:大后天|明天|后天|今天|(?:本|这|下下|下|上)?(?:周|星期|礼拜)[一二三四五六日天]|(?:\d{1,2}月)?\d{1,2}[号日])"
CLOCK = r"(?:(?:早上|上午|中午|下午|傍晚|晚上|凌晨)?(?:[零〇一二两三四五六七八九十\d]{1,3}(?:点|时)(?:半|一刻|[一二三四五六七八九十\d]+分)?|\d{1,2}[:：]\d\d))"
QUANTITY = r"(?:最多|不超过|限|共)?[零一二两三四五六七八九十百千万\d.]+(?:人|位|个|组|份|张|元|次|公里|分钟|小时|天|台|本|套)"
SLOTS = [DAY, CLOCK, QUANTITY]
CHANGE = r"(?:更正为|调整到|调整为|推迟到|提前到|改[成到为用在]|换[成到为用]|改一下[，,:：]?|改了[，,:：]?)"
SET = r"(?:我(?:们)?(?:已经)?决定|就(?:定[在为]?|选|用|按)|确定(?:在|为|用)?|暂定(?:在|为)?|定(?:在|于|为|到)|安排在|选定|敲定|采用|按照.{1,18}执行)"
HEDGE = r"(?:说|认为|提出|提到|听到|想改|希望改|想换|还在想|没说|未定|不再|别再|不打算|先不|并未|哪怕|假[设如]|如果|要是|万一|或许|可能|大概|考虑|打算|还没|没定|不确定|未决定|暂不|并不|不想|不改|不打算|不决定|先别|别改|不要|不能|不换|没有|并非|不是|不一定|听说|据说|建议|希望|想过|要不要|好像|似乎|据说|[他说她你们人方友师长]说|有人|转述|[“「『\"]|说[，:：]|提议|打个比方|比如|举例|计划书)"
ASK = r"(?:[?？]|[吗呢么]\s*[。！!]*$|为何|为什么|哪[个天里次场一]|是否|能否|怎么|怎样|多少|几点|谁|凭什么|什么|如何|可不可以|能不能|记得|帮我查|回顾|说说|告诉我)"
HISTORY = r"(?:当时|当初|原[来先]|一开始|最初|起初|过去|之前|先前|那[时次天]|为什么.{0,3}那样)"
REASON = r"(?:为什么|为何|原因|依据|怎么想|考虑了|怎么定的|为什么要)"
RESUME = r"(?:接着(?:上次|之前|说|来)|继续上次|上次.{0,6}(?:到哪|说到|聊到)|接下来|继续吧|^继续$|从上次)"
CURRENT = r"(?:现在|当前|目前|最后|最终|最新|后来|如今|定了什么|怎么安排|决定了什么|定下来|有什么安排|定的什么)"
EXTERNAL = r"(?:帮我|请|替我|直接|马上|立即|给我|你去|代我|现在就|^)(?:向.{0,12})?(?:发给|发出|发送|发邮件|转发|预订|预约|付款|下单|支付|通知|发布|删除|执行|打电话|转账)"
EXPLAIN = r"(?:因为|由于|理由是|原因是|主要是|考虑到|为了)"


def short(s, n=74):
    s = s.strip().strip("。，,；;！!")
    return s[:n] + "…" if len(s) > n else s


def split_reason(s):
    parts = re.match(
        r"^(" + EXPLAIN + r")(.+?)(?:，|,|所以|因此)(?:所以|因此)?(.+)$", s
    )
    if parts:
        return parts[3].strip(), parts[2].strip()
    parts = re.search(EXPLAIN, s)
    if parts and parts.start() > 0:
        reason = s[parts.end() :].strip()
        if parts.group() == "为了":
            reason = "为了" + reason
        return s[: parts.start()].rstrip("，,。；; "), reason
    return s, ""


def view(events):
    hidden = exclusions(events)
    rows = project(events, hidden)
    return [e for e in events if e["id"] in rows and not rows[e["id"]]["superseded"]]


def digest(events):
    """A small source-backed view, also for legacy items with no transcript."""
    rows = view(events)
    choices = [e for e in rows if e["kind"] == "decision"]
    goals = [e for e in rows if e["kind"] == "goal"]
    facts = [e for e in rows if e["kind"] in ("fact", "confirm")]
    return [e["id"] for e in (choices[-3:] or goals[-1:] + facts[-1:])]


def pairs(text):
    words = re.findall(r"[a-z0-9]+|(?=([一-鿿]{2}))", normalize(text))
    return set(words) - {
        "",
        "改到",
        "时间",
        "改为",
        "改成",
        "安排",
        "现在",
        "我们",
        "定在",
        "决定",
        "上午",
        "下午",
        "早上",
        "晚上",
    }


def targets(text, choices):
    """Resolve by explicit subject, then by compatible field, never just recency."""
    if len(choices) <= 1:
        return choices
    prefix = re.split(CHANGE, text)[0]
    scores = []
    for entry in choices:
        source = entry["text"]
        score = 10 * len(pairs(prefix) & pairs(source))
        score += sum(
            bool(re.search(slot, text) and re.search(slot, source)) for slot in SLOTS
        )
        scores.append(score)
    best = max(scores)
    return [e for e, n in zip(choices, scores) if n == best]


def explicit_change(text, choices):
    """A change needs a direct request and a literal subject, even on a model hit."""
    change = re.search(CHANGE, text)
    if not change:
        return True
    before = re.sub(r"\s+", "", text[: change.start()])
    # Strip only affirmative request words. Do not discard an arbitrary lead-in
    # before 把, which could contain a negation or describe somebody else's wish.
    subject = re.sub(
        r"^(?:请你|请|麻烦|替我|帮我|给我|我们|我|这一次|这次|本次|这回|现在|已经|正式|"
        r"最终|最后|确定|确认|决定|就|直接|只|还是|而是|再|把|将|原来的|原定的|从|[，,：:])+",
        "",
        before,
    )
    if subject and not (
        subject
        in {
            "日期",
            "地点",
            "时间",
            "人数",
            "预算",
            "数量",
            "时长",
            "费用",
            "安排",
            "方案",
            "全部",
            "整个方案",
        }
        or any(subject in e["text"] for e in choices)
    ):
        return False
    tail = text[change.end() :].strip(" ，,：:。！!")
    if not tail or re.search(
        "只是|仅供|备选|未定|再说|另说|不行|不合适|不一定|不同意|算了|怎样|怎么样|好不好|行不行",
        tail,
    ):
        return False
    # Date and time edits may include other explicit slots or leave them alone.
    # Free text following a slot may also be a reservation, not a replacement.
    if re.match(DAY + "|" + CLOCK, tail):
        rest = re.sub("|".join(SLOTS), "", tail)
        return not re.sub(r"[^，,、]*不变|照旧|还是|仍然|吧$|[，,、。；; ]", "", rest)
    return True


def check_redirect(raw, events, control, reviewing):
    """An uncertain request can hold a job, never release or approve it."""
    if not control.get("redirect") or control.get("awaitingScope"):
        return control
    text = raw.strip(" 。！？!")
    parts = re.split("[，,。；;]", text, maxsplit=1)
    if len(parts) == 2 and PROGRESS.fullmatch(parts[0]):
        text = parts[1]
    statement, _ = split_reason(text)
    if not re.search(CHANGE, statement):
        return control
    # The approval path never waits for a provider or an embedding process.
    reading = intent.classify(statement)
    choices = [e for e in view(events) if e["kind"] == "decision"]
    if reading.intent == "consider" or not explicit_change(statement, choices):
        pause = grounding.hold(
            raw, "原稿仍待你确认，先不改安排。" if reviewing else STATUS["frozen"]
        )
        if not reviewing:
            pause["kind"] = "freeze"
        return interpret.trace(pause, reading, "interpret")
    return interpret.trace(control, reading, "literal")


def revise(old, new):
    """Patch only identifiable slots. Never carry an old explanation forward."""
    change = re.search(CHANGE, new)
    if not change:
        return new
    if PROPOSAL.search(new):
        return None
    replacement = new[change.end() :].strip(" ，,：:")
    previous = old["text"].rstrip("。")
    if not replacement:
        return None
    if re.search(r"全部|重新定|整[个体]|方案改为", new):
        return replacement
    # Recognize an explicit '把 X 改为 Y' when X is literally present.
    left = new[: change.start()].split("把")[-1].strip()
    if (
        "把" in new[: change.start()]
        and left
        and previous.count(left) == 1
        and not re.fullmatch("日期|时间|人数|地点|预算|数量|时长|费用", left)
    ):
        return previous.replace(left, replacement, 1)
    patched = previous
    residue = replacement
    used = False
    for pattern in SLOTS:
        fresh = list(re.finditer(pattern, replacement))
        prior = list(re.finditer(pattern, patched))
        if len(fresh) == 1 and len(prior) == 1:
            if pattern == QUANTITY and fresh[0][0][-1] != prior[0][0][-1]:
                continue
            substitute = fresh[0][0]
            if pattern == QUANTITY:
                qualifier = re.match("最多|不超过|限|共", prior[0][0])
                if qualifier and not re.match("最多|不超过|限|共", substitute):
                    substitute = qualifier[0] + substitute
            if pattern == CLOCK:
                period = re.match("上午|下午|早上|晚上|傍晚|凌晨", prior[0][0])
                if period and not re.search("午|上|晚|凌晨|[:：]", substitute):
                    substitute = period[0] + substitute
            patched = (
                patched[: prior[0].start()] + substitute + patched[prior[0].end() :]
            )
            residue = residue.replace(fresh[0][0], "", 1)
            used = True
        elif fresh and len(prior) > 1:
            return None
    if used and not re.sub(
        r"(?:[^，,、]*不变|照旧|不变|仍然|还是|[，,、。；; ])", "", residue
    ):
        return patched
    # A date may add a previously unspecified time.
    if used and re.fullmatch(CLOCK, residue) and re.search(DAY, replacement):
        return re.sub(DAY, lambda m: m[0] + residue, patched, count=1)
    if left and left in previous and len(left) > 1:
        # Keep independent clauses when a named property changes.
        start = previous.index(left)
        end = re.search(r"[，,；;]", previous[start:])
        tail = previous[start + end.start() :] if end else ""
        return previous[:start] + left + "改为" + replacement + tail
    if (
        re.search(r"(?:照旧|不变)", replacement)
        or re.search("[，,；;]", previous)
        and not re.search("[，,；;]", replacement)
    ):
        return None
    return new


def answer_question(text, events, ranker):
    history = bool(re.search(HISTORY, text))
    why = bool(re.search(REASON, text))
    usable = view(events)
    current = [e for e in usable if e["kind"] == "decision"]
    hidden = exclusions(events)
    choices = [e for e in events if e["kind"] == "decision" and e["id"] not in hidden]
    if re.search(r"(?:初衷|最初想|原本想|目的是什么)", text):
        goal = [e for e in usable if e["kind"] == "goal"]
        if goal:
            return short(goal[-1]["text"]) + "。", [goal[-1]["id"]]
    if choices and (history or why or re.search(RESUME + "|" + CURRENT, text)):
        pool = choices if history else current
        if not pool:
            return "还没有能确定的安排。", []
        scored = [len(pairs(text) & pairs(e["text"])) for e in pool]
        if max(scored) > 0 and not re.search(RESUME, text):
            pool = [e for e, n in zip(pool, scored) if n == max(scored)]
        if history or why:
            e = pool[0] if history else pool[-1]
            reason = short(e.get("reason", ""))
            prefix = "当时" if history else "现在"
            reply = prefix + "是「" + short(e["text"]) + "」。"
            reply += ("因为" + reason + "。") if reason else "那次没说具体原因。"
            return reply, [e["id"]]
        return "；".join(short(e["text"]) for e in pool[-3:]) + "。", [
            e["id"] for e in pool[-3:]
        ]
    if re.search(RESUME + "|" + CURRENT, text):
        ids = digest(events)
        if ids:
            return "上次说到" + "；".join(
                short(events[i - 1]["text"]) for i in ids
            ) + "。还没定下具体安排。", ids
    allowed = ("goal", "decision", "fact", "fragment", "confirm", "guess")
    pool = [e for e in usable if e["kind"] in allowed and not e.get("private")]
    query = normalize(text)
    hits = [(match(query, e)[0], e["id"], e) for e in pool]
    picked = max(hits)[2] if hits and max(hits)[0] > 0 else None
    fuzzy = False
    if not picked:
        best = nearest(
            ranker, text, [e["text"] + " " + e.get("reason", "") for e in pool]
        )
        if best is not None:
            picked = pool[best]
            fuzzy = True
    if not picked:
        return "这件事里还找不到能回答这个问题的内容。", []
    lead = {
        "guess": "这只是当时的猜想，未确认",
        "fragment": "有这样一条原话",
        "decision": "目前定的是",
        "fact": "你之前提到",
        "goal": "你原本想",
        "confirm": "你曾确认",
    }.get(picked["kind"])
    if fuzzy:
        lead = "可能相关的原话" if picked["kind"] != "guess" else "有个未经确认的猜想"
    context = picked.get("reason", "")
    return lead + "：「" + short(picked["text"]) + "」。" + (
        "当时的背景是" + short(context) + "。" if context else ""
    ), [picked["id"]]


def respond(raw, events, ranker=None):
    """Return one proposed event. Never accept caller-supplied state or evidence."""
    s = raw.strip().strip("。！! ")
    state = snapshot(events) if events else {}
    current = view(events)
    choices = [e for e in current if e["kind"] == "decision"]

    def say(reply, refs=(), kind="turn", text=None, **fields):
        return dict(
            kind=kind,
            text=raw if text is None else text,
            utterance=raw,
            reply=reply,
            refs=list(refs),
            **fields,
        )

    def choose(target, requested, reason):
        changed = revise(target, requested)
        if not changed:
            return say("有几处可能会一起变。新的完整安排是什么？", clarify=True)
        return say(
            short(changed, 110) + "。",
            [target["id"]],
            "decision",
            changed,
            replaces=target["id"],
            scope=target["scope"],
            reason=reason,
        )

    if re.fullmatch(
        r"(?:请|先|帮我)?(?:暂停|停下|停一下|别做了|暂停一下|暂停这件事|先停一下|停止执行|停一下|先别做了|先停下|别执行了)",
        s,
    ):
        if state.get("paused"):
            return say("这件事还停着。", control=True)
        return say("先停在这里，不会继续执行。", kind="pause", text="暂停事项")
    if re.fullmatch(
        r"(?:请|先|帮我)?(?:撤回|撤销|取消)(?:刚才的|上次的|这次的|所有)?(?:授权|委托|批准|执行)?",
        s,
    ):
        grant = state.get("grant")
        if grant:
            return say(
                "已经撤回，这次不会执行。",
                kind="revoke",
                text="撤回授权",
                target=grant["id"],
            )
        return say("现在没有待执行的授权。", control=True)
    if re.fullmatch(r"(?:恢复事项|恢复执行|解除暂停|继续这件事)", s) and state.get(
        "paused"
    ):
        return say("可以继续了。之前的授权不会恢复。", kind="resume", text="恢复事项")
    if re.fullmatch(
        r"(?:你好|嗨|哈喽|早上好|下午好|晚上好|谢谢.*|多谢.*|辛苦了|太好了|好[的吧]?|嗯+|哈哈+|早安|晚安|在吗|收到|明白了)[？?]*",
        s,
    ):
        return say(
            "我在。想聊件什么事？"
            if s in ("你好", "嗨", "在吗", "在吗？", "哈喽")
            else "好，随时接着聊。",
            greeting=True,
        )
    if re.search(ASK + "|" + RESUME, s) or re.fullmatch(
        r"(?:现在|目前|当前)的?(?:安排|决定|进展)", s
    ):
        reply, refs = answer_question(s, events, ranker)
        return say(reply, refs)
    if re.search(EXTERNAL, s) or re.search("授权|授予权限|同意执行|批准执行", s):
        return say("我没有对外操作。可以先帮你理清这件事的安排。")
    if re.search(
        r"^(?:恢复|撤销修改[，,]?恢复|改回)(?:到)?(?:之前|原来|上次|上一版|原先)的?(?:安排|决定|方案)?$",
        s,
    ):
        prior = [
            e
            for e in choices
            if e.get("replaces") and e["replaces"] not in exclusions(events)
        ]
        if len(prior) == 1:
            old = events[prior[0]["replaces"] - 1]
            if old["kind"] == "decision":
                return say(
                    "恢复为「" + short(old["text"]) + "」。",
                    [old["id"]],
                    "decision",
                    old["text"],
                    reason="本人要求恢复先前安排",
                    scope=old["scope"],
                    replaces=prior[0]["id"],
                )
        return say("你想恢复哪一项安排？请说一下原来的内容。", clarify=True)
    if events and events[-1].get("pending"):
        pending = events[-1]["pending"]
        candidates = [e for e in choices if e["id"] in pending["ids"]]
        if len(candidates) > 1 and not re.search(HEDGE + "|" + CHANGE + "|" + SET, s):
            found = [e for e in candidates if pairs(s) & pairs(e["text"])]
            number = re.fullmatch(
                r"(?:第)?([一二三四五六七八九1-9])(?:场|个|项|条)?", s
            )
            if number:
                index = (
                    int(number[1])
                    if number[1].isdigit()
                    else "一二三四五六七八九".index(number[1]) + 1
                )
                found = candidates[index - 1 : index]
            if len(found) == 1:
                result = choose(found[0], pending["text"], pending["reason"])
                result["refs"].append(events[-1]["id"])
                return result
    statement, reason = split_reason(s)
    # An explicit positive correction may follow a negated alternative.
    correction = re.search(
        r"^(?:不要|不是|不选|不去|不在)[^，,。]+[，,。]((?:还是|而是)?"
        + CHANGE
        + r".+)",
        statement,
    )
    if correction:
        statement = correction[1]
    if (
        re.match("^因为", s)
        and len(choices) == 1
        and not re.search(CHANGE + "|" + SET, s)
    ):
        previous = choices[0]
        return say(
            "所以才选了「" + short(previous["text"]) + "」。",
            [previous["id"]],
            "decision",
            previous["text"],
            reason=s[2:],
            scope=previous["scope"],
            replaces=previous["id"],
        )
    if re.search(HEDGE, statement) and not (
        (
            re.match(r"^我(?:们)?希望", statement)
            or (
                not events
                and re.search(r"(?:^|[，,。])(?:我(?:们)?)?希望", statement)
                and not re.search(HEDGE, statement.replace("希望", ""))
            )
        )
        and not re.search(CHANGE + "|" + SET, statement)
    ):
        return say("先不改现有安排。" if choices else "这还没定，先留作参考。")
    if re.search(CHANGE, statement) and (
        PROPOSAL.search(statement) or not explicit_change(statement, choices)
    ):
        return say(
            "还不能确认这是你要做的修改，先不改原安排。", discussion=True, clarify=True
        )
    if re.search(CHANGE, statement) and choices:
        selected = targets(statement, choices)
        if len(selected) == 1:
            return choose(selected[0], statement, reason)
        ids = [e["id"] for e in selected[:5]]
        options = "、".join(
            f"{i + 1}「{short(e['text'], 20)}」" for i, e in enumerate(selected[:5])
        )
        return say(
            "你想改哪一项？" + options,
            ids,
            pending={"ids": ids, "text": statement, "reason": reason},
        )
    if re.search(SET + "|" + CHANGE, statement):
        return say(
            short(statement, 110) + "。",
            kind="decision",
            text=statement,
            reason=reason,
            scope="本事项",
        )
    if (
        re.match(
            r"^(?:我(?:们)?(?:想|希望|的目标是|要)|目标是|这次想|想要|想|初衷是)", s
        )
        or not events
    ):
        goals = [e for e in current if e["kind"] == "goal"]
        return say(
            "好，先围绕「"
            + short(re.sub(r"^我(?:们)?(?:想要|想|希望|要)", "", statement))
            + "」来聊。",
            kind="goal",
            text=statement,
            reason=reason,
            scope="本事项",
            replaces=goals[-1]["id"] if goals else None,
        )
    if re.match(
        r"^(?:记住|记一下|补充|还有|注意|前提是|条件是|我发现|现场|实际|必须|需要|只能|最多|不能超过|目前)",
        s,
    ) or re.search(DAY + "|" + CLOCK + "|" + QUANTITY, s):
        return say(
            "后面会留意「" + short(s) + "」。",
            kind="fragment",
            text=raw,
            reason="",
            scope="本事项",
            source="本人原话",
        )
    return say("我没有改动安排。可以直接说想定下什么，或问我上次怎么定的。")


def slots(pattern, text):
    """Normalize common equivalent spellings while keeping explicit conditions."""

    def canonical(value):
        value = (
            value.replace("星期", "周").replace("礼拜", "周").replace("周天", "周日")
        )
        value = re.sub("^(?:限|最多|不超过)", "最多", value)
        return re.sub(
            r"(?<![零一二两三四五六七八九十百千万])([零一二两三四五六七八九])(?![零一二两三四五六七八九十百千万])",
            lambda m: str("零一二三四五六七八九".index(m[1].replace("两", "二"))),
            value,
        )

    return {canonical(x) for x in re.findall(pattern, text)}


def respond_with_model(raw, events, ranker=None, client=None, decider=None):
    """Only literal user language may become a decision. Model output is data."""
    # Run the intent model before choosing an evidence operation. Explicit
    # controls, sensitive data and follow-up values don't need a remote call.
    query = bool(
        re.search(
            ASK
            + "|"
            + RESUME
            + "|啥|够不够|行不行|有没有|[不没呀]$|复盘|想知道|帮我看看|会不会|能不能|需不需要|要不要",
            raw,
        )
    )
    editing = bool(
        re.search(CHANGE + "|更正|改选|改口|我是说|调整一下|不是.+[，,]是", raw)
    )
    if query and re.search(REASON + "|为啥|当时|当初", raw):
        editing = False
    if re.search(EXTERNAL, raw) or LOCAL_ONLY.search(raw):
        query = editing = False
    prediction = interpret.infer(
        raw, events, decider, ranker, query=query, editing=editing
    )
    result = interpret.handled(raw, events, prediction, query=query, editing=editing)
    role = "interpret" if result else "literal"
    local_only = interpret.protected(events)
    if not result:
        if decider and (prediction or local_only or not interpret.shareable(raw)):
            # A decision must never be retried through chat with history attached.
            client = None
        result = _respond(raw, events, ranker, client, current_only=bool(decider))
    if (
        result.get("claims")
        and not local_only
        and prediction
        and result["kind"] == "turn"
    ):
        # An ordinary, source-backed read must not become a private import.
        # Actual private events (including feedback and corrections) stay local.
        result.pop("private", None)
    return interpret.trace(result, prediction, role)


def _respond(raw, events, ranker, client, *, current_only=False):
    private = any(e.get("private") for e in events)
    if events:
        result = revisit.respond(raw, events)
        if result:
            return result
        if re.search(ASK, raw):
            result = grounding.Answer(events).answer(raw)
            if result:
                return result
        else:
            result = grounding.statement(raw, events)
            if result:
                return result
    mode = client.mode() if client is not None else "local"
    online = mode not in ("local", "off", "missing")
    draft = respond(raw, events, None if online or private else ranker)
    draft["via"] = "local"
    greeting = draft.pop("greeting", False)
    control = draft.pop("control", False)

    def local(code):
        return dict(draft, fallback=code)

    if private:
        if draft["kind"] == "turn" and any(
            events[i - 1]["kind"] == "fragment" for i in draft.get("refs", [])
        ):
            draft.update(refs=[], reply="还没有足够依据，能说得具体一点吗？")
        return local("privacy")
    if not online:
        return local(mode)
    if (
        control
        or draft["kind"] in ("pause", "revoke", "resume")
        or re.search(EXTERNAL, raw)
    ):
        return local("control")
    if PRIVATE.search(raw) or LOCAL_ONLY.search(raw):
        return local("privacy")
    if (
        draft.get("pending")
        or draft.get("clarify")
        or (draft["kind"] == "decision" and len(draft["refs"]) > 1)
    ):
        return local("clarify")
    visible = view(events)
    explicit = draft["refs"]
    selected = []
    if current_only and explicit:
        return local("evidence")
    if explicit:
        selected = [events[i - 1] for i in explicit if i not in exclusions(events)]
    elif not greeting and not current_only:
        selected = [e for e in visible if e["kind"] in ("goal", "decision")][-3:]
    evidence = []
    for e in selected[:3]:
        if e["kind"] not in ("decision", "goal", "fact"):
            continue
        reason = e.get("reason", "")
        source = " ".join(
            (e["text"], reason, e.get("scope", ""), e.get("utterance", ""))
        )
        if (
            e.get("private")
            or e.get("fallback") == "privacy"
            or PRIVATE.search(source)
            or LOCAL_ONLY.search(source)
        ):
            continue
        evidence.append(
            {
                "type": e["kind"],
                "text": e["text"][:180],
                "reason": reason[:100],
                "scope": e.get("scope", "")[:48],
                "past": any(x.get("replaces") == e["id"] for x in events),
            }
        )
    if explicit and len(evidence) != len(explicit):
        return local("evidence")
    try:
        result = client.ask({"当前一句": raw, "本事项依据": evidence})
    except Unavailable as exc:
        return local(exc.code)
    except TimeoutError:
        return local("timeout")
    except OSError:
        return local("connection")
    if not result:
        return local("connection")
    answer = result["reply"]
    if re.search(
        r"(?:已|帮你|替你|马上|正在).{0,8}(?:执行|授权|发布|发送|预订|订好|付款|操作|转发|删除|联网|通知|上传)",
        answer,
    ) or PRIVATE.search(answer):
        return local("guard")
    claim = result["statement"].strip()
    why = result["reason"].strip()
    if (
        draft["kind"] == "turn"
        and result["intent"] == "decision"
        and claim
        and claim in raw
        and why in raw
        and not re.search(HEDGE + "|" + ASK + "|" + CHANGE + "|" + EXTERNAL, raw)
        and re.search(
            r"我(?:们)?(?:已经|这次|最后)?(?:选|会用|用|就按|敲定|拍板|确认采用)", raw
        )
    ):
        # Never promote an inferred intention. Require a first-person commitment
        # in the original and an exact extract, independent of the proposed reply.
        draft.update(kind="decision", text=claim, reason=why, scope="本事项")
    if draft["kind"] == "turn" and result["intent"] != "other":
        return local("mismatch")
    if draft["kind"] == "decision" and result["intent"] == "other":
        return local("mismatch")
    if (
        draft["kind"] == "turn"
        and re.search(HEDGE, raw)
        and re.search(r"(?:已定|决定了|你决定|已改|那就按)", answer)
    ):
        return local("mismatch")
    if draft["kind"] == "decision":
        # A fluent answer must not contradict a changed date, time or count.
        for slot in SLOTS:
            actual = slots(slot, draft["text"])
            stated = slots(slot, answer)
            if actual and stated and not stated.issubset(actual):
                return local("mismatch")
    draft.update(reply=answer, via="codex")
    return draft
