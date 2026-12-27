"""Check the actual event stream, independent of the provider's confidence."""

import tempfile
import threading
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch

from zhixing.decisions import MODEL, Decisions
from zhixing.intent import Prediction, classify, examples
from zhixing.store import Conflict, Store
from zhixing.subscription import Unavailable


class Interpretation(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        clock = patch("time.time", return_value=datetime(2032, 4, 1, 12).timestamp())
        clock.start()
        self.addCleanup(clock.stop)
        self.chat = Mock()
        self.chat.mode.return_value = "ready"
        self.chat.ask.side_effect = AssertionError("no second provider")
        self.decision = Decisions(self.root, self.root / "absent")
        self.decision.predict = Mock(side_effect=AssertionError("local only"))
        self.db = self.root / "test.sqlite3"
        self.store = Store(self.db, self.chat, decider=self.decision)
        self.new()

    def new(self):
        self.item = str(uuid.uuid4())
        self.store.command(
            {
                "action": "create",
                "item": self.item,
                "title": "练习",
                "text": "每人都能学会印刷",
            }
        )

    def read(self):
        return self.store.read(self.item)

    def cmd(self, action, **kw):
        return self.store.command(
            dict(action=action, item=self.item, rev=self.read()["rev"], **kw)
        )

    def say(self, text, online=True):
        self.cmd("say", text=text, online=online)
        return self.read()["events"][-1]

    def plan(self, imported=False):
        self.say("4月9日我决定用和风厅，因为有工作台。", False)
        self.say("4月9日确认有10人参加。", False)
        if imported:
            self.cmd("fragment", text="和风厅上限8人。", document=True)
        else:
            self.say("和风厅上限8人。", False)
        self.assertEqual(self.read()["localOnly"], imported)

    def prediction(self, intent, commit=False):
        self.decision.predict.side_effect = None
        self.decision.predict.return_value = Prediction(intent, MODEL, 0.9, commit)

    def test_real_local_classifier_uses_original_evidence(self):
        self.plan(True)
        samples = {text for text, _ in examples()}
        for raw in [
            "原来的地方还坐得下吗？",
            "咱们都去的话，位子还够不够？",
            "场地不变的话，要分两拨吗？",
            "我们还按原来那么办会不会挤？",
            "所有人凑一块得分组进去吗？",
            "咱们挤一挤能一次坐下不？",
        ]:
            with self.subTest(raw=raw):
                self.assertNotIn(raw, samples)
                a = self.say(raw)
                self.assertEqual(
                    a["interpretation"],
                    {"model": "local-intent", "intent": "fit", "role": "interpret"},
                )
                self.assertEqual(a["refs"], [2, 3, 4])
                self.assertIn("超出2人", a["reply"])
                self.assertTrue(a["private"])
                self.assertIsNone(self.read()["grant"])
        self.decision.predict.assert_not_called()
        self.chat.ask.assert_not_called()

    def test_bad_embedding_does_not_break_the_portable_classifier(self):
        s = "看看"
        base = classify(s)
        self.assertEqual(base.intent, "unknown")
        for vectors in ([], [[float("nan")]], [[1.0], [1.0, 2.0]]):
            self.assertEqual(
                classify(s, Mock(vectors=Mock(return_value=vectors))), base
            )

    def test_model_steers_the_answer_but_does_not_supply_facts(self):
        self.plan()
        self.prediction("fit")
        text = "原来的地方还坐得下吗？"
        reply = self.say(text)
        self.decision.predict.assert_called_once_with(text)
        self.assertIn("超出2人", reply["reply"])
        self.assertEqual(reply["interpretation"]["model"], MODEL)
        self.assertEqual(reply["refs"], [2, 3, 4])
        self.assertNotIn("private", reply)
        self.assertNotIn("probabilities", str(reply))
        self.prediction("reason")
        a = self.say("那会儿选这里图的啥？")
        self.assertIn("工作台", a["reply"])
        self.assertEqual(a["refs"], [2])
        self.prediction("availability")
        b = self.say("给我们留好了吗？")
        self.assertIn("不能确认", b["reply"])
        self.assertEqual(b["refs"], [])
        self.assertFalse(self.read()["localOnly"])
        self.chat.ask.assert_not_called()

    def test_model_does_not_override_subject_scope_review_or_reason(self):
        self.plan()
        self.prediction("fit")
        for raw in (
            "天气能帮上忙吗？",
            "其他厅坐得下吗？",
            "另一个场地B还能用吗？",
            "有空档吗？",
            "已经预订好了吗？",
            "之前为什么这样选？",
            "这次达成初衷了吗？",
        ):
            with self.subTest(raw=raw):
                a = self.say(raw)
                self.assertNotIn("超出2人", a["reply"])
                self.assertEqual(a["kind"], "turn")
        self.prediction("reason")
        self.assertNotIn("有工作台", self.say("对方给咱们留着没？")["reply"])
        self.prediction("availability")
        self.assertIn("还没有实际反馈", self.say("这次达成初衷了吗？")["reply"])

    def test_edits_need_both_intent_and_literal_support(self):
        self.plan()
        before = self.read()["active"]
        for intent, commit, raw in [
            ("unknown", False, "改成七人"),
            ("consider", False, "改为六人"),
            ("revise", False, "把十人改成七人"),
            ("revise", True, "把人数改成七人可以吗？"),
            ("revise", True, "我朋友建议改为五人"),
            ("revise", True, "要不改成七人，先别当真"),
            ("revise", True, "不改成七人。"),
            ("revise", True, "先举个例子，改成七人。"),
            ("revise", True, "现在说到哪儿了？"),
        ]:
            self.prediction(intent, commit)
            with self.subTest(intent=intent, raw=raw):
                a = self.say(raw)
                self.assertEqual(a["kind"], "turn")
                self.assertEqual(self.read()["active"], before)
                self.assertIsNone(self.read()["grant"])
        self.prediction("revise", True)
        a = self.say("把10人改成7人。")
        self.assertEqual((a["kind"], a["replaces"]), ("fact", 3))
        self.assertIn("7人", a["reply"])
        self.prediction("fit")
        b = self.say("咱们都去的话，位子还够不够？")
        self.assertIn("7人符合", b["reply"])
        self.assertIn(a["id"], b["refs"])
        self.chat.ask.assert_not_called()

    def test_confident_wrong_model_cannot_strip_a_qualifier_before_a_date(self):
        self.say("练习定在周一", False)
        self.prediction("revise", True)
        before = self.read()["active"]
        for raw in (
            "不用把周一改到周五",
            "别把周一改到周五",
            "我们不准备把周一改到周五",
            "仅供参考，改到周五",
            "改到周五只是备选",
            "小林让我改到周五",
            "今天别想着把周一改到周日",
            "改到周五还要再考虑",
            "改到周五也不行",
        ):
            with self.subTest(raw=raw):
                self.assertEqual(self.say(raw)["kind"], "turn")
                self.assertEqual(self.read()["active"], before)
        new = self.say("请帮我把周一改到周五，因为放假。")
        self.assertEqual((new["kind"], new["replaces"]), ("decision", 2))
        self.assertIn("周五", new["text"])
        self.assertEqual(self.read()["events"][1]["text"], "练习定在周一")

    def test_private_import_stays_local_even_after_exclusion_and_restart(self):
        for document in (True, False):
            self.new()
            self.plan()
            self.cmd("fragment", text="保存在此的旧版原文", document=document)
            index = self.read()["rev"]
            self.assertTrue(self.read()["localOnly"])
            self.say("场地不变的话，要分两拨吗？")
            self.cmd("exclude", target=index)
            self.store = Store(self.db, self.chat, decider=self.decision)
            self.assertTrue(self.read()["localOnly"])
            self.say("现在怎么说？")
            self.say("早上好")
            self.say("把10人改为七人")
        self.decision.predict.assert_not_called()
        self.chat.ask.assert_not_called()

    def test_reported_change_during_work_holds_delivery_without_remote_call(self):
        self.say("练习定在周一", False)
        self.cmd("grant", mode="brief", ids=[1])
        before = self.read()
        held = self.say("他让我改到周日")
        self.assertEqual(held["kind"], "freeze")
        self.assertEqual(held["interpretation"]["model"], "local-intent")
        self.assertEqual(self.read()["grant"], before["grant"])
        self.assertEqual(self.read()["active"], before["active"])
        self.assertEqual(self.read()["status"], "frozen")
        self.say("把周一改到周日")
        self.assertEqual(self.read()["status"], "changed")
        self.assertIsNone(self.read()["grant"])
        self.decision.predict.assert_not_called()
        self.chat.ask.assert_not_called()

    def test_no_history_to_either_provider_in_decision_mode(self):
        self.plan()
        self.chat.ask.side_effect = None
        self.chat.ask.return_value = {
            "intent": "other",
            "reply": "早上好。",
            "statement": "",
            "reason": "",
        }
        self.say("早上好")
        self.chat.ask.assert_called_once_with({"当前一句": "早上好", "本事项依据": []})
        self.chat.reset_mock()
        self.prediction("fit")
        a = self.say("坐得下吗？")
        self.assertIn("超出2人", a["reply"])
        self.decision.predict.assert_called_once_with("坐得下吗？")
        self.chat.ask.assert_not_called()

    def test_no_paid_fallback_and_no_changes_on_error(self):
        self.plan()
        self.decision.predict.side_effect = Unavailable("connection")
        before = self.read()["active"]
        a = self.say("原来的地方还坐得下吗？")
        self.assertEqual(a["interpretation"]["fallback"], "connection")
        self.assertIn("超出2人", a["reply"])
        b = self.say("把十人改成七人")
        self.assertEqual(b["kind"], "turn")
        self.assertIn("原安排还没动", b["reply"])
        self.assertEqual(self.read()["active"], before)
        self.chat.ask.assert_not_called()

    def test_offline_sensitive_controls_and_pasted_paragraphs(self):
        self.plan()
        for raw in [
            "别联网，改人数可以吗？",
            "这次的验证码是什么？",
            "改为七人。别再问啦。",
            "要先讨论吗？\n后面再说。",
            "x" * 260 + "？",
            "授权可以发出吗？",
        ]:
            self.say(raw)
        self.say("够得着吗？", False)
        self.assertEqual(
            self.store.command({"action": "mode", "enabled": False}), "off"
        )
        self.store = Store(self.db, self.chat, decider=self.decision)
        self.assertEqual(self.store.connection()["mode"], "off")
        self.say("咱们现在还坐得下吗？")
        self.say("早上好")
        self.decision.predict.assert_not_called()
        self.chat.ask.assert_not_called()

    def test_changed_item_rejects_late_intent_result(self):
        self.plan()
        entered, release = threading.Event(), threading.Event()

        def slow(text):
            entered.set()
            if not release.wait(4):
                raise AssertionError("did not resume")
            return Prediction("revise", MODEL, 0.95, True)

        self.decision.predict.side_effect = slow
        with ThreadPoolExecutor(1) as pool:
            pending = pool.submit(self.say, "把10人改成7人。")
            try:
                self.assertTrue(entered.wait(4))
                self.cmd("fragment", text="保留原计划。", document=True)
            finally:
                release.set()
            with self.assertRaises(Conflict):
                pending.result(5)
        self.assertEqual(self.read()["rev"], 5)
        self.assertEqual(self.read()["events"][-1]["kind"], "fragment")
        self.assertIn("超出2人", self.read()["notice"]["text"])
        self.decision.predict.assert_called_once()
