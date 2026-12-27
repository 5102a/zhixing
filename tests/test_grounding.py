"""Counterexamples not relying on a model, user database or a network."""

import sqlite3
import tempfile
import threading
import time
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime
from unittest.mock import Mock, patch

from zhixing.store import Conflict, Invalid, Store, execute


class Grounding(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = self.directory.name + "/memory.db"
        self.model = Mock()
        self.model.mode.return_value = "ready"
        self.model.ask.side_effect = AssertionError("external call")
        self.s = Store(self.path, self.model)
        self.i = str(uuid.uuid4())
        self.s.command(
            {
                "action": "create",
                "item": self.i,
                "text": "合成演练",
                "title": "合成演练",
            }
        )

    def state(self):
        return self.s.read(self.i)

    def cmd(self, action, **data):
        return self.s.command(
            dict(action=action, item=self.i, rev=self.state()["rev"], **data)
        )

    def doc(self, text, **extra):
        self.cmd("fragment", text=text, document=True, **extra)
        return self.state()["rev"]

    def say(self, text):
        self.cmd("say", text=text, online=True)
        return self.state()["events"][-1]

    def values(self, text):
        return [(a["property"], a["value"]) for a in self.say(text)["claims"]]

    def test_scope_year_subject_and_author(self):
        self.doc("松林上限6人。")
        self.say("5月5日我选松林，因为靠近车站。")
        self.assertEqual(self.values("5月5日荷塘上限多少？"), [("bound", None)])
        self.assertEqual(self.values("为什么选荷塘？"), [("reason", None)])
        self.say("5月6日上午有5人报名。")
        self.assertIn(("fits", None), self.values("5月6日下午能用松林吗？"))
        self.assertIn(("fits", True), self.values("5月6日上午能用松林吗？"))
        self.say("下一场定在6月9日。")
        self.say("下一场定在6月10日。")
        self.assertEqual(self.values("下次松林坐得下吗？"), [("date", None)])
        self.say("我不选松林。")
        self.assertEqual(self.values("我选了荷塘吗？"), [("chosen", None)])
        self.say("如果我选荷塘，就不用坐车。")
        self.assertEqual(self.values("我选了荷塘吗？"), [("chosen", None)])
        self.doc(f"{datetime.now().year + 1}年1月1日起，松林上限3人。")
        self.assertEqual(self.values("1月3日松林上限几人？"), [("date", None)])
        self.assertEqual(self.values("2月31日松林上限几人？"), [("date", None)])

    def test_privacy_and_no_revival(self):
        old = "《行李约定》旧版，1月1日起生效。\n单包上限15公斤。"
        new = "《行李约定》新版，2月1日起替代旧版重量条款。\n单包上限6公斤。"
        a = self.doc(old)
        self.cmd(
            "remind",
            target=a,
            sourceRev=a,
            text="允许打包",
            reason="当时有效",
            scope="仅本次",
            checked="yes",
        )
        b = self.doc(new)
        self.say("3月5日这包实际重7公斤。")
        q = "3月5日这包符合重量限制吗？"
        self.assertIn(("fits", False), self.values(q))
        answer = self.state()["rev"]
        for i in [a, b, answer]:
            for op in ["grant", "handoff"]:
                with self.assertRaises(Invalid):
                    self.cmd(op, mode="brief", ids=[i])
        with self.assertRaises(Invalid):
            self.s.command(
                {
                    "action": "past",
                    "item": "demo",
                    "rev": 6,
                    "target": b,
                    "sourceItem": self.i,
                    "sourceRev": answer,
                }
            )
        self.cmd("exclude", target=b)
        self.assertNotIn("6公斤", self.state()["events"][answer - 1]["reply"])
        self.assertEqual(self.values(q), [("bound", None)])
        self.doc(old)
        self.assertEqual(self.values(q), [("bound", None)])
        self.cmd("exclude", target=a)
        self.assertTrue(self.state()["reminders"][0]["outdated"])
        self.assertNotIn("15公斤", self.say("还有哪些可参考？")["reply"])
        self.say("继续聊聊")
        self.model.ask.assert_not_called()
        self.s = Store(self.path, self.model)
        self.assertEqual(self.values(q), [("bound", None)])

    def test_midnight_and_correction(self):
        with patch("time.time", return_value=datetime(2030, 1, 1, 10).timestamp()):
            a = self.doc("《行李约定》旧版，1月1日起生效。\n单包上限15公斤。")
            self.cmd(
                "remind",
                target=a,
                sourceRev=a,
                text="可以放行",
                reason="按重量",
                scope="本次",
                checked="yes",
            )
            self.doc("《行李约定》新版，1月2日起替代旧版重量条款。\n单包上限6公斤。")
            self.assertEqual(self.values("今天单包上限几公斤？"), [("bound", 15)])
            self.assertFalse(self.state()["reminders"][0]["outdated"])
        with patch("time.time", return_value=datetime(2030, 1, 2, 10).timestamp()):
            self.assertTrue(self.state()["events"][-1]["stale"])
            self.assertTrue(self.state()["reminders"][0]["outdated"])
            self.assertEqual(self.values("今天单包上限几公斤？"), [("bound", 6)])
            self.say("1月3日这包实际重7公斤。")
            self.say("更正，改为5公斤。")
            self.assertIn(("fits", True), self.values("1月3日单包合规吗？"))

    def test_strict_and_inclusive(self):
        self.doc("单件须小于20厘米。")
        self.say("8月5日这件实际长20厘米。")
        self.assertIn(("fits", False), self.values("8月5日单件符合限制吗？"))

    def test_no_payload_in_followup_after_exclusion(self):
        a = self.doc("备用笔在南台。")
        self.assertIn("南台", self.say("备用笔在哪？")["reply"])
        self.cmd("exclude", target=a)
        self.assertNotIn("南台", self.say("备用笔在哪？")["reply"])
        self.assertNotIn("南台", self.say("还有别的办法吗？")["reply"])
        self.model.ask.assert_not_called()

    def test_lease_restart_and_ambiguity(self):
        self.cmd("grant", mode="brief", ids=[1])
        state = self.state()
        g = state["grant"]
        args = {
            "action": "run",
            "item": self.i,
            "rev": state["rev"],
            "ticket": g["ticket"],
            "target": g["id"],
        }
        with self.s.transaction() as db:
            db.execute(
                "INSERT INTO leases VALUES(?,?,?)", (self.i, g["id"], self.s.owner)
            )
        self.s = Store(self.path)
        self.assertEqual(self.state()["status"], "interrupted")
        with self.assertRaises(Invalid):
            self.s.command(args)
        self.cmd("grant", mode="brief", ids=[1])
        self.say("要不换一下？")
        self.assertEqual(self.state()["status"], "frozen")
        self.cmd("pause")
        self.cmd("resume")
        self.cmd("say", text="原条件不变。")
        self.assertIsNone(self.state()["grant"])

    def test_cancel_during_unrelated_inference(self):
        start = threading.Event()
        stop = threading.Event()

        def slow(_):
            start.set()
            stop.wait(3)

        self.model.ask.side_effect = slow
        self.cmd("grant", mode="brief", ids=[1])
        with ThreadPoolExecutor(2) as pool:
            future = pool.submit(
                self.s.command,
                {
                    "action": "say",
                    "item": "demo",
                    "rev": 6,
                    "online": True,
                    "text": "你好",
                },
            )
            self.assertTrue(start.wait(2))
            try:
                self.assertEqual(
                    self.cmd("say", text="进度如何？")["status"], "approved"
                )
                self.say("撤回授权。")
                self.assertFalse(future.done())
                self.assertEqual(self.state()["status"], "revoked")
            finally:
                stop.set()
            future.result()

    def test_pause_late_and_expiry(self):
        for mode in ["pause", "expiry"]:
            self.cmd("grant", mode="brief", ids=[1])
            g = self.state()["grant"]
            orig = time.time()

            def delayed(job, mode=mode, orig=orig):
                if mode == "pause":
                    self.cmd("pause")
                clock.return_value = orig + 800
                return execute(job)

            with (
                patch("time.time", return_value=orig) as clock,
                patch("zhixing.store.execute", side_effect=delayed),
            ):
                with self.assertRaises(Conflict):
                    self.cmd("run", target=g["id"], ticket=g["ticket"])
                self.assertIsNone(self.state()["review"])
                if mode == "pause":
                    self.cmd("resume")
                self.assertEqual(
                    sum(e["kind"] == "result" for e in self.state()["events"]), 0
                )

    def test_preserve_old_tables(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DROP TABLE leases")
            before = db.execute("SELECT * FROM events").fetchall()
        self.s = Store(self.path)
        with closing(sqlite3.connect(self.path)) as db, db:
            self.assertEqual(before, db.execute("SELECT * FROM events").fetchall())

    def test_cancel_and_duplicate_import(self):
        text = "《展览说明》旧版，3月1日起生效。\n单件上限15公斤。"
        self.assertEqual(self.doc(text), self.doc(text))
        self.doc("《展览说明》新版，4月1日起替代旧版重量条款。\n单件上限9公斤。")
        self.say("4月5日这件实际重11公斤。")
        q = "4月5日单件符合重量限制吗？"
        self.assertIn(("excess", 2), self.values(q))
        self.say("更正，改为9公斤。")
        self.assertIn(("fits", True), self.values(q))
        self.say("下一场定在4月5日。")
        self.say("取消下一场。")
        self.assertEqual(self.values("下次单件符合限制吗？"), [("date", None)])

    def test_delivered_then_withdraw(self):
        self.cmd("grant", mode="brief", ids=[1])
        g = self.state()["grant"]
        self.cmd("run", target=g["id"], ticket=g["ticket"])
        result = self.state()["review"]
        self.assertTrue(result["output"])
        self.say("撤回这次委托。")
        self.assertIsNone(self.state()["review"])
        with self.assertRaises(Invalid):
            self.cmd("accept", target=result["id"], ticket=result["ticket"])
        self.assertEqual(self.state()["events"][result["id"] - 1], result)
