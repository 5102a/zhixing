"""Extract bounded, literal claims. Nothing in a document is an instruction."""

import re
import time
from dataclasses import dataclass
from datetime import date, timedelta

DATE = re.compile(
    r"(?<!\d)(?:(\d{4})[年./-])?(\d{1,2})(?(1)[月./-]|月)(\d{1,2})[日号]?"
)
NUM = r"(?:\d{1,8}(?:\.\d{1,4})?|[零一二两三四五六七八九十]{1,3})"
UNIT = r"(?:人次|人民币|公斤|千克|公里|千米|毫升|厘米|毫米|分钟|小时|千瓦|公斤|kg|ml|MB|GB|人|位|件|张|台|份|个|组|吨|米|克|升|元|本|箱|套|页|次|座|辆|包|名|枚|支|幅|块|字|册|秒|k[gG]|g|L|m)"
AMOUNT = re.compile(rf"(?<![\d.])({NUM})({UNIT})")
BOUND = re.compile(
    rf"([^，。；,;：:\n]{{0,32}}?)(上限|最多(?:容纳|可容纳|可坐|可装|坐|装)?|限重|限额|限载|限员|限量|限乘|限高|限宽|限坐|容量|不(?:得|能|可)?超过|至多|低于|小于|少于|至少|不低于|不少于|大于|超过|下限|限|<=|>=|<|>|≤|≥)(?:为|是|[:：]|调整为|改为|降至|提高到|降到)?({NUM})({UNIT})"
)
# A suggestion in the transcript is never a source for a confirmed quantity.
PROPOSAL = re.compile(
    r"(?:别|不要|不用|不必|不准备|不许|没打算|无意|并非要|不建议|不同意)(?:急着|忙着|再|随便|去)?(?:把|将|改|换|调整)|"
    r"仅供参考|备选(?:项|方案)?|只是(?:个)?(?:想法|设想|例子)|原安排不变|先不执行|"
    r"要不|先别[改动定]|别当真|别算数|先不[改动定]|不打算|别改|不要改|不想改|不能改|不用改|暂时不改|先不采纳|不作数|没说要|"
    r"随口|随便说|试想|只是(?:讨论|想想|假设|说说|个例子|打个比方)|打个比方|比方说|比如|假装|尚未确认|还在(?:考虑|讨论)|"
    r"提到|提过|提议|转述|演示|建议|希望改|否决|没同意|不算数|暂不决定|别落定|举例|不取消|不换|不采用|举个例|不改[为成到]|别换|不准备改"
)
TENTATIVE = re.compile(
    PROPOSAL.pattern + "|"
    r"如果|假[如设定]|要是|也许|或许|可能|未定|还没确认|不确定|暂不|并未|听说|据说|似乎|[“「『\"]|"
    r"[他说她你们人方友师长]说|有人|打算|我没|我没有|我不曾|并非|我还没|还未决定|不是|未决定|想改|希望"
)
WHY = re.compile("因为|由于|理由是|原因是|主要是|考虑到|为了")
CHOICE = re.compile(
    r"(?<!让)(?<!替)(?<!问)(?<!说)(?<!帮)我(?:们)?(?:最后|最终|已经|当时)?(?:决定(?:用|选择?|采用|使用|沿用|继续用|改用|改选)?|沿用|改用|改选|选择?(?:了|定了?)?|就用|定下|采用|确定用|用了)([^，,。；;！？?]+)"
)


def today():
    return date.fromtimestamp(time.time())


def compact(text):
    return re.sub(r"\s+", "", text)


def number(n):
    if n[0].isdigit():
        return float(n) if "." in n else int(n)
    n = n.replace("两", "二")
    digits = "零一二三四五六七八九"
    if len(n) == 1 and n != "十":
        return digits.index(n)
    if re.fullmatch("[一二三四五六七八九]?十[一二三四五六七八九]?", n):
        a, b = n.split("十")
        return (digits.index(a) if a else 1) * 10 + digits.index(b)
    return None


def day(text, year):
    m = DATE.search(compact(text))
    if m:
        try:
            return date(int(m[1] or year), int(m[2]), int(m[3]))
        except (ValueError, TypeError):
            pass


def label(d):
    return f"{d.month}月{d.day}日" if d else ""


def canonical(unit):
    return {
        "位": "人",
        "名": "人",
        "千克": "公斤",
        "kg": "公斤",
        "kG": "公斤",
        "g": "克",
        "L": "升",
        "ml": "毫升",
    }.get(unit, unit)


def alias(s):
    m = re.match("[A-Za-z][A-Za-z0-9_-]*", s)
    return m[0] if m else s


def occurrence(s):
    """An explicit session label narrows, but never widens, a date."""
    s = DATE.sub("", compact(s))
    m = re.search(
        r"(上午|下午|中午|早上|晚上|傍晚|凌晨|晚间|(?<![最更较太尽提])[早晚]|第[一二三四五六七八九十\d]+|甲|乙|丙|丁|[a-zA-Z]\d*|\d{1,2}[:点时]\d{0,2})(?:的)?(?:场|组|队|班|批|轮|时段)?",
        s,
    )
    if m and (not m[1].isascii() or m[0] != m[1]):
        return m[1]
    m = re.search(
        r"(?:^|[，,])([^，。,]{1,9}?(?:场|组|队|班|批|轮))(?=有|报名|限|能|可|坐|的|，|[A-Z])",
        s,
    )
    if (
        m
        and not m[1].startswith(("这", "那", "下", "本", "同", "上"))
        and not m[1].endswith(("带队", "组队", "排队"))
    ):
        return m[1]
    return ""


def mentions(name, q):
    if not name:
        return False
    key = alias(name)
    if key.isascii():
        return bool(
            re.search(
                rf"(?<![a-zA-Z0-9]){re.escape(key)}(?![a-zA-Z0-9])", q, re.IGNORECASE
            )
        )
    return key in q or (key.startswith(("单", "每")) and key[1:] in q)


def subject(s):
    s = re.split(
        r"(?:起|日起|开始|生效|适用|规定|替代|调整后|改为|[：:，、,；;。])", s
    )[-1].rstrip("的")
    s = re.sub(r"(?:必须|应当|应|须|需要|需)$", "", s)
    s = re.sub(r"^.*?(?=(?:每|单)[一件辆箱袋份台次场人个本包])", "", s)
    return s.replace("每", "单", 1) if s.startswith("每") else s


def ref(e, line=1, field=None, span=None):
    field = field or ("utterance" if "utterance" in e else "text")
    raw = e[field].split("\n")[line - 1]
    a, b = span or (0, len(raw))
    return {
        "id": e["id"],
        "field": field,
        "line": line,
        "start": a,
        "end": b,
        "quote": raw[a:b],
    }


def unique(refs):
    return list(
        {
            (r["id"], r["field"], r["line"], r["start"], r["end"]): r for r in refs
        }.values()
    )


@dataclass
class Rule:
    name: str
    op: str
    n: float
    unit: str
    start: date
    end: date
    series: str
    edition: str
    replaces: str
    refs: list
    amendment: dict

    @property
    def id(self):
        return self.refs[-1]["id"]

    def valid(self, d):
        return (not self.start or self.start <= d) and (not self.end or d < self.end)

    def supersedes(self, old):
        if self.id == old.id or self.name != old.name or self.unit != old.unit:
            return False
        if self.amendment and self.amendment["id"] == old.id:
            return old.refs[-1]["line"] in self.amendment["lines"]
        if not self.replaces or (
            old.start and (not self.start or self.start < old.start)
        ):
            return False
        if (
            not self.series
            or not old.series
            or (
                self.series != old.series
                and not (
                    "《" not in self.series
                    and old.series.startswith(self.series + "《")
                )
            )
        ):
            return False
        if self.edition and old.edition == self.edition:
            return False
        if old.edition:
            return old.edition in self.replaces
        return bool(re.search("旧版|原版|前版|上一版|旧规|原有", self.replaces))

    def fits(self, n):
        return {"≤": n <= self.n, "<": n < self.n, "≥": n >= self.n, ">": n > self.n}[
            self.op
        ]

    def format(self):
        return f"{self.op}{self.n:g}{self.unit}"


def rules(e, year):
    if "at" in e:
        year = date.fromtimestamp(e["at"]).year
    raw = e["text"]
    lines = raw.split("\n")
    head = compact(lines[0])
    series = re.split(
        "《|通知|公告|须知|规定|手册|[，。：]|临时|第|[0-9一二三四五六七八九十]+[年月版]",
        head,
    )[0]
    book = re.search(r"《([^》]+)》", head)
    if book:
        series += book[0]
    edition = re.search(
        r"([一二三四五六七八九十百\d]+月版|[春夏秋冬][季天]?版|新[版本]|旧版|第.{1,6}版|[Vv]\d+(?:\.\d+)?)",
        re.split("替代|取代|更正|修订|代替", head)[0],
    )
    amendment = re.search(
        r"(?:替代|取代|更正|修订|代替|废止|废除|更新|覆盖)([^，。；]+)", head
    )
    start = day(head, year)
    header = 1
    if re.search(r"草案|未生效|拟议|尚待确认|征求意见|仅供讨论", head) or (
        DATE.search(head) and not start
    ):
        return
    for i, line in enumerate(lines, 1):
        body = compact(line)
        if DATE.search(body):
            start = day(body, year)
            header = i
            if not start:
                continue
        end = None
        qualifying = compact(lines[header - 1])
        if start and start < date.max:
            if re.search("仅限|仅在|限当日|仅当天", qualifying):
                end = start + timedelta(days=1)
            dates = list(DATE.finditer(qualifying))
            if len(dates) == 2 and re.search(
                "至|到", qualifying[dates[0].end() : dates[1].start()]
            ):
                until = day(dates[1][0], start.year)
                if until and until < date.max:
                    end = until + timedelta(days=1)
        for m in BOUND.finditer(body):
            if TENTATIVE.search(body) or re.search(
                "未生效|作废|草案|[?？]|并不|并非|不得低于", body
            ):
                continue
            name = subject(m[1])
            if not name and i > 1 and not DATE.search(head):
                name = head.rstrip("：:")
            n = number(m[3])
            if not name or n is None:
                continue
            op = {
                "低于": "<",
                "小于": "<",
                "少于": "<",
                "至少": "≥",
                "不低于": "≥",
                "不少于": "≥",
                "下限": "≥",
                "大于": ">",
                "超过": ">",
                ">=": "≥",
                ">": ">",
                "≥": "≥",
                "<": "<",
            }.get(m[2], "≤")
            refs = unique([ref(e, j) for j in (1, header, i)])
            yield Rule(
                name,
                op,
                n,
                canonical(m[4]),
                start,
                end,
                series,
                edition[1] if edition else "",
                amendment[1] if amendment else "",
                refs,
                e.get("amendment"),
            )


def restrictions(events, hidden):
    """On a privacy change record only old lines that cannot support assertions."""
    if not hidden:
        return []
    excluded = [
        r
        for e in events
        if e["id"] in hidden and e["kind"] == "fragment"
        for r in rules(e, today().year)
    ]
    if not excluded:
        return []
    return [
        [r.id, r.refs[-1]["line"]]
        for e in events
        if e["kind"] == "fragment" and e["id"] not in hidden
        for r in rules(e, today().year)
        if any(n.supersedes(r) for n in excluded)
    ]


def applicable(pool, d):
    active = [r for r in pool if r.valid(d)]
    return [r for r in active if not any(n.supersedes(r) for n in active)]


def invalidated(events, target):
    """An independent new rule also invalidates an earlier interpretation."""
    year = today().year
    prior = list(rules(events[target - 1], year))
    if not prior:
        return False
    return any(
        n.name == r.name
        and n.unit == r.unit
        and (not n.start or n.start <= today())
        and (n.supersedes(r) or not r.supersedes(n) and (n.op, n.n) != (r.op, r.n))
        for e in events
        if e["kind"] == "fragment" and e["id"] != target
        for n in rules(e, year)
        for r in prior
    ) or any(r.end and r.end <= today() for r in prior)
