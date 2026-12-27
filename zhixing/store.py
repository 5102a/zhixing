"""Single-user transactional command boundary. No generic tool or shell endpoint."""

import hashlib
import json
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
from contextlib import closing, contextmanager
from pathlib import Path

from . import dialogue, interpret, mandate, memory, revisit
from .model import LABELS, RECORDS, SHAREABLE, example, snapshot
from .sources import compact, today
from .validation import Conflict, Invalid, require, value
from .worker import CAPABILITIES

TTL = 600
TRIAL = "想办一场旧物交换会，怎么让第一次来的人也能轻松参与？给我一个简单的点子。"


def encode(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def execute(job):
    """The only adapter. No user-selected program, arguments, paths or environment."""
    try:
        result = subprocess.run(
            [sys.executable, "-I", "-S", str(Path(__file__).with_name("worker.py"))],
            input=encode(job),
            encoding="utf-8",
            capture_output=True,
            timeout=5,
            cwd="/",
            env={"PYTHONUTF8": "1"},
            check=True,
        )
        return json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise Invalid("整理器未完成，未写入结果。请核对授权后重试。") from exc


def select_rows(events, state, ids, mode):
    require(isinstance(ids, list) and 1 <= len(ids) <= 20, "请选择 1 至 20 条记录")
    rows = []
    for index in ids:
        require(
            type(index) is int and index in state["active"],
            "记录已失效或不属于当前事项",
        )
        e = events[index - 1]
        require(
            index not in memory.exclusions(events)
            and not e.get("private")
            and e.get("fallback") != "privacy"
            and not dialogue.LOCAL_ONLY.search(e["text"]),
            "这条材料仅限本人查看",
        )
        require(e["kind"] in SHAREABLE, "不能使用推测、未确认的建议或历史记录")
        row = {"id": index}
        if mode == "reasons":
            require(e.get("reason"), "所选记录缺少依据")
            row["reason"] = e["reason"]
        else:
            row.update(label=LABELS[e["kind"]], text=e["text"], scope=e["scope"])
        rows.append(row)
    require(len(set(ids)) == len(ids))
    return rows


def prepare(events, state, data):
    mode = value(data, "mode")
    require(mode in CAPABILITIES, "此执行能力不可用")
    if mode == "draft":
        return {"mode": mode, "rows": [], "text": value(data, "draft", 5000)}
    return {"mode": mode, "rows": select_rows(events, state, data.get("ids"), mode)}


def transition(events, state, d):
    action = value(d, "action")
    if action == "record":
        kind = value(d, "kind")
        require(kind in RECORDS)
        target = d.get("replaces")
        if target is not None:
            require(type(target) is int and target in state["active"])
            old = events[target - 1]["kind"]
            require(
                old == kind
                or (old in ("guess", "question") and kind in ("fact", "decision")),
                "更正须对应原记录",
            )
        elif kind == "goal":
            raise Invalid("请从原初衷发起修改")
        return {
            "kind": kind,
            "text": value(d, "text"),
            "replaces": target,
            "reason": value(
                d, "reason", required=kind != "question" or target is not None
            ),
            "scope": value(d, "scope", 100),
        }
    if action == "pause":
        require(not state["paused"])
        return {"kind": "pause", "text": "暂停委托，原授权失效。仍可整理记录。"}
    if action == "resume":
        require(state["paused"])
        return {"kind": "resume", "text": "恢复事项。执行前需要重新授权。"}
    if action == "feedback":
        return {
            "kind": action,
            "text": value(d, "text"),
            "suggestion": value(d, "suggestion", required=False),
            "scope": value(d, "scope", 100),
        }
    if action in ("confirm", "dismiss"):
        index = d.get("target")
        require(type(index) is int and index in state["pending"])
        previous = events[index - 1]
        return {
            "kind": action,
            "text": previous["suggestion"],
            "scope": previous["scope"],
            "reason": value(d, "reason", required=False),
            "replaces": index,
        }
    if action == "retire":
        index = d.get("target")
        require(
            type(index) is int
            and index in state["active"]
            and events[index - 1]["kind"] == "confirm"
        )
        return {
            "kind": "dismiss",
            "text": "停止沿用这条经验",
            "reason": value(d, "reason"),
            "replaces": index,
        }
    require(not state["paused"], "事项已暂停")
    if action == "grant":
        require(not state["grant"] and not state["review"], "请先处理当前委托")
        job = prepare(events, state, d)
        return {
            "kind": action,
            "ticket": uuid.uuid4().hex,
            "text": CAPABILITIES[job["mode"]],
            "job": job,
            "until": time.time() + TTL,
        }
    if action in ("run", "revoke"):
        grant = state["grant"]
        require(
            grant
            and grant["id"] == d.get("target")
            and grant["ticket"] == d.get("ticket"),
            "没有有效的单次授权",
        )
        if action == "revoke":
            return {"kind": action, "text": "已撤回单次授权", "target": grant["id"]}
        require(state["status"] == "approved", "这次委托不能重复启动")
        return grant
    if action in ("accept", "reject"):
        review = state["review"]
        require(
            review
            and review["id"] == d.get("target")
            and review["ticket"] == d.get("ticket"),
            "结果已失效或已验收",
        )
        return {
            "kind": action,
            "target": review["id"],
            "text": value(d, "text", required=action == "reject")
            or "已核对内容，采纳为本地成果。",
        }
    raise Invalid("不支持此操作")


class Store:
    def __init__(self, path, client=None, ranker=None, decider=None):
        self.owner = uuid.uuid4().hex
        self.held = {}
        self.client = client
        self.decider = decider
        self.ranker = ranker
        self.chat_lock = threading.Lock()
        self.path = path
        with self.transaction() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS items(id TEXT PRIMARY KEY,title TEXT, demo INTEGER, created REAL)"
            )
            db.execute("""CREATE TABLE IF NOT EXISTS events(
                item TEXT REFERENCES items(id), seq INTEGER, body TEXT, PRIMARY KEY(item,seq))""")
            db.execute(
                "CREATE TABLE IF NOT EXISTS leases(item TEXT PRIMARY KEY, seq INTEGER, owner TEXT)"
            )
            if not db.execute("SELECT 1 FROM items LIMIT 1").fetchone():
                db.execute(
                    "INSERT INTO items VALUES('demo',?,1,?)",
                    ("周末读书会", time.time()),
                )
                for i, e in enumerate(example(), 1):
                    self.append(
                        db, "demo", i, e, time.time() - (86400 if i <= 3 else 600)
                    )

    @contextmanager
    def transaction(self, write=True):
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db

    @staticmethod
    def append(db, item, seq, e, at=None):
        body = dict(id=seq, at=at or time.time(), **e)
        db.execute("INSERT INTO events VALUES(?,?,?)", (item, seq, encode(body)))

    @staticmethod
    def history(db, item):
        require(isinstance(item, str))
        events = [
            json.loads(row[0])
            for row in db.execute(
                "SELECT body FROM events WHERE item=? ORDER BY seq", (item,)
            )
        ]
        require(events, "找不到事项")
        return events

    def state(self, db, item, events):
        lease = db.execute(
            "SELECT seq,owner FROM leases WHERE item=?", (item,)
        ).fetchone()
        return snapshot(
            events, claim=(lease[0], lease[1] == self.owner) if lease else None
        )

    def finish(self, db, item, grant, result):
        events = self.history(db, item)
        state = self.state(db, item, events)
        key = (item, grant["ticket"])
        if state["grant"] != grant or not state["running"]:
            self.held.pop(key, None)
            raise Conflict("原委托已失效，未交付。")
        if state["status"] == "frozen":
            self.held[key] = result
            timer = threading.Timer(
                max(0, grant["until"] - time.time()), self.held.pop, args=(key, None)
            )
            timer.daemon = True
            timer.start()
            return
        digest = hashlib.sha256(result["output"].encode()).hexdigest()
        self.append(
            db,
            item,
            len(events) + 1,
            dict(
                kind="result",
                ticket=uuid.uuid4().hex,
                target=grant["id"],
                text=grant["text"],
                digest=digest,
                **result,
            ),
        )
        db.execute("DELETE FROM leases WHERE item=?", (item,))
        self.held.pop(key, None)

    def run(self, d):
        item = d.get("item")
        with self.transaction() as db:
            events = self.history(db, item)
            state = self.state(db, item, events)
            if d.get("rev") != len(events) or state["running"]:
                raise Conflict("委托已更新或已启动。")
            require(type(d["rev"]) is int and d.get("sourceItem", item) == item)
            grant = transition(events, state, d)
            db.execute(
                "INSERT OR REPLACE INTO leases VALUES(?,?,?)",
                (item, grant["id"], self.owner),
            )
        try:
            result = execute(grant["job"])
        except Invalid:
            with self.transaction() as db:
                db.execute(
                    "DELETE FROM leases WHERE item=? AND seq=? AND owner=?",
                    (item, grant["id"], self.owner),
                )
            raise
        with self.transaction() as db:
            self.finish(db, item, grant, result)
        return item

    def record(self, db, item, events, state, event):
        self.append(db, item, len(events) + 1, event)
        g = state["grant"]
        if event["kind"] == "thaw" and g:
            held = self.held.get((item, g["ticket"]))
            if held:
                self.finish(db, item, g, held)
        elif (
            event["kind"] != "freeze"
            and event["kind"] != "turn"
            or event.get("redirect")
        ):
            for key in list(self.held):
                if key[0] == item:
                    self.held.pop(key, None)
            db.execute("DELETE FROM leases WHERE item=?", (item,))

    @staticmethod
    def display(events):
        """Old answers may be historical, but must not echo a closed source."""

        hidden = memory.exclusions(events)
        latest = max(
            (e["id"] for e in events if e["kind"] != "turn" or e.get("redirect")),
            default=0,
        )
        result = []
        for e in events:
            row = e.copy()
            row.pop("blocks", None)
            row.pop("depends", None)
            row.pop("about", None)
            row.pop("aim", None)
            row.pop("measuredAt", None)
            row.pop("amendment", None)
            if e.get("claims") and (e["id"] < latest or e.get("asOf") != str(today())):
                row["stale"] = True
            if e.get("refs") and hidden.intersection(e["refs"]):
                row.pop("claims", None)
                row.update(reply="请按现在的资料重新提问。", refs=[])
            result.append(row)
        return result

    def read(self, item):
        with self.transaction(False) as db:
            items = [
                {"id": i, "title": t, "demo": bool(d)}
                for i, t, d in db.execute(
                    "SELECT id,title,demo FROM items ORDER BY created DESC"
                )
            ]
            events = self.history(db, item)
            state = self.state(db, item, events)
            return dict(
                items=items,
                notice=None if state["paused"] else revisit.notice(events),
                item=item,
                events=self.display(events),
                labels=LABELS,
                modes=CAPABILITIES,
                shareable=SHAREABLE,
                points=dialogue.digest(events),
                mode=self.mode(),
                decisions=self.decider is not None,
                subscription=self.client is not None,
                localOnly=interpret.protected(events)
                if self.decider
                else any(e.get("private") for e in events),
                excluded=sorted(memory.exclusions(events)),
                reminders=memory.reminders(
                    events, item, lambda ref: self.history(db, ref)
                ),
                **state,
            )

    def mode(self):
        if self.decider is not None and self.decider.off.exists():
            return "off"
        if self.client:
            return self.client.mode()
        return "decision" if self.decider else "local"

    def connection(self):
        # This endpoint never opens an item, checks an account or starts the CLI.
        return {
            "mode": self.mode(),
            "sample": TRIAL,
            "decisions": self.decider is not None,
        }

    def trial(self):
        # A single fixed, public question. No item, history, or database access.
        with self.chat_lock:
            require(
                self.client and self.client.mode() not in ("off", "missing"),
                "请先确认对话方式。",
            )
            reply = dialogue.respond_with_model(TRIAL, [], self.ranker, self.client)
            return {
                key: reply[key]
                for key in ("utterance", "reply", "via", "fallback")
                if key in reply
            }

    def converse(self, d):
        item = value(d, "item", 36)
        value(d, "text", 1200)
        rev = d.get("rev")
        require(type(rev) is int and rev >= 0)
        if not rev:
            try:
                require(str(uuid.UUID(item)) == item)
            except ValueError as exc:
                raise Invalid("无法新建，请重试。") from exc

        def verify(db):
            version = (
                db.execute(
                    "SELECT MAX(seq) FROM events WHERE item=?", (item,)
                ).fetchone()[0]
                or 0
            )
            if version != rev:
                raise Conflict("其他窗口刚更新了这件事。请看一下最新内容，再发送。")

        if rev:
            with self.transaction(False) as db:
                verify(db)
                events = self.history(db, item)
                state = self.state(db, item, events)
                control = mandate.control(d["text"], state)
                # A re-entry during live work is a read, not a new instruction.
                if state["grant"] and revisit.CONTINUE.fullmatch(
                    compact(d["text"]).rstrip("。！!？?")
                ):
                    return {"progress": state["progress"], "status": state["status"]}
                if control and control.get("kind") in ("turn", "freeze"):
                    control = revisit.edit_during_work(
                        d["text"], events, control, state["review"]
                    )
                    control = dialogue.check_redirect(
                        d["text"], events, control, state["review"]
                    )
                if control and "progress" in control:
                    return control
            if control:
                with self.transaction() as db:
                    verify(db)
                    state = self.state(db, item, events)
                    if not (state["grant"] or state["review"]):
                        raise Conflict("委托已结束，请查看最新状态。")
                    self.record(db, item, events, state, control)
                return item

        # Serialize retries, but never hold a database write lock during inference.
        with self.chat_lock:
            with self.transaction(False) as db:
                verify(db)
                events = self.history(db, item) if rev else []
            # Foreign reminders remain visible in details, never as answer context.
            events = [
                dict(row, text="")
                if row["kind"] == "remind" and row["origin"]["item"] != item
                else row
                for row in events
            ]
            if "through" in d:
                from .evidence import Answer

                require(type(d["through"]) is int and 1 <= d["through"] <= rev)
                e = Answer(events, d["through"]).answer(d["text"])
                require(e, "这个问题还没有可核对的依据。")
            else:
                disabled = self.mode() == "off"
                online = d.get("online") is True and not disabled
                e = dialogue.respond_with_model(
                    d["text"],
                    events,
                    self.ranker,
                    self.client if online else None,
                    self.decider if online else None,
                )
                if (
                    disabled
                    and d.get("online") is True
                    and e.get("fallback") == "local"
                ):
                    e["fallback"] = "off"
            with self.transaction() as db:
                verify(db)
                if e.get("asOf") and e["asOf"] != str(today()):
                    raise Conflict("日期已变化，请重新核对。")
                if not rev:
                    title = (
                        d["text"].strip().splitlines()[0].strip("。！")[:22] or "新事项"
                    )
                    db.execute(
                        "INSERT INTO items VALUES(?,?,0,?)", (item, title, time.time())
                    )
                self.append(db, item, rev + 1, e)
        return item

    def command(self, d):
        require(isinstance(d, dict))
        if d.get("action") == "trial":
            require(d == {"action": "trial"})
            return self.trial()
        if d.get("action") == "run":
            return self.run(d)
        if d.get("action") == "say":
            return self.converse(d)
        if d.get("action") == "mode":
            require(self.client or self.decider, "此版本只在本机使用。")
            enabled = d.get("enabled")
            require(type(enabled) is bool)
            if self.decider:
                self.decider.enable(enabled)
            if self.client:
                self.client.enable(enabled)
            return self.mode()
        read_only = d.get("action") in ("recall", "past", "later", "handoff")
        with self.transaction(not read_only) as db:
            if d.get("action") == "create":
                item = value(d, "item", 36)
                try:
                    require(str(uuid.UUID(item)) == item)
                except ValueError as exc:
                    raise Invalid("事项编号无效") from exc
                title = value(d, "title", 56)
                if db.execute("SELECT 1 FROM items WHERE id=?", (item,)).fetchone():
                    raise Conflict("事项已存在，请刷新")
                db.execute(
                    "INSERT INTO items VALUES(?,?,0,?)", (item, title, time.time())
                )
                self.append(
                    db,
                    item,
                    1,
                    {
                        "kind": "goal",
                        "text": value(d, "text"),
                        "reason": value(d, "reason", required=False),
                        "scope": "本事项",
                    },
                )
                return item
            item = d.get("item")
            events = self.history(db, item)
            state = self.state(db, item, events)
            if type(d.get("rev")) is not int or d["rev"] != state["rev"]:
                raise Conflict("事项已更新，本次操作没有执行。请刷新后核对。")
            if d.get("action") not in memory.ACTIONS:
                require(
                    d.get("sourceItem", item) == item, "委托和交接仅可使用本事项材料"
                )
            if d.get("action") == "handoff":
                rows = select_rows(events, state, d.get("ids"), "brief")
                return (
                    "知行 · 交接摘录（仅供参考，不含任何执行授权。未授权发送、预订、修改或其他操作）\n\n"
                    + "\n\n".join(
                        f"#{r['id']} {r['label']}（{r['scope']}）\n{r['text']}"
                        for r in rows
                    )
                )
            if d.get("action") in memory.ACTIONS:
                source = d.get("sourceItem", item)
                history = events if source == item else self.history(db, source)
                event = memory.handle(d, events, source, history)
                if (
                    event.get("private")
                    and not event.get("replaces")
                    and any(
                        e["kind"] == "fragment"
                        and e.get("private")
                        and e["text"] == event["text"]
                        and e.get("amendment") == event.get("amendment")
                        and e["id"] not in memory.exclusions(events)
                        and not any(n.get("replaces") == e["id"] for n in events)
                        for e in events
                    )
                ):
                    return item
                if read_only:
                    return event
            else:
                event = transition(events, state, d)
            self.record(db, item, events, state, event)
            return item
