"""Synthetic conversations. The normal suite never starts Codex."""

import tempfile
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock, patch

from zhixing.language import nearest
from zhixing.store import Conflict, Invalid, Store
from zhixing.subscription import Subscription, allowed, isolated


class Dialogue(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "data.sqlite3"
        self.s = Store(self.path)
        self.new()

    def new(self):
        self.item = str(uuid.uuid4())
        self.rev = 0

    def state(self):
        return self.s.read(self.item)

    def send(self, action, **kw):
        self.s.command(dict(action=action, rev=self.rev, item=self.item, **kw))
        self.rev = self.state()["rev"]
        return self.state()["events"][-1]

    def say(self, text, online=False):
        return self.send("say", text=text, online=online)

    def test_dates_counts_recovery(self):
        self.say("想策划一场音乐交流")
        self.say("交流定在周二下午三点，限七人，因为场地周二免费。")
        e = self.say("改到周四，因为周二要修灯。")
        self.assertIn("周四下午三点，限七人", e["text"])
        self.assertEqual(e["replaces"], 2)
        self.assertEqual(e["reason"], "周二要修灯")
        self.assertEqual(e["utterance"], "改到周四，因为周二要修灯。")
        self.s = Store(self.path)
        self.assertIn("免费", self.say("当初为什么那样定？")["reply"])
        self.assertIn("周四", self.say("接着上次")["reply"])
        self.assertIn("周二下午", self.say("恢复原来的安排")["reply"])
        self.assertIsNone(self.state()["grant"])

    def test_non_date_change_negation_and_same_title(self):
        self.say("我想做一套装帧")
        self.say("封面就用浅蓝色，预算不超过七百元，因为纸张贵。")
        self.say("预算改成五百元")
        for text in (
            "小李说改成红色",
            "不想改到三百元",
            "如果改成皮面呢？",
            "改为红色吗？",
            "天气很好",
            "别改成灰色",
            "我没有决定换成牛皮纸",
            "他提议改为烫金",
            "谢谢",
        ):
            self.assertEqual(self.say(text)["kind"], "turn", text)
        self.assertEqual(self.state()["points"], [3])
        self.assertIn("浅蓝色，预算不超过五百元", self.say("现在定了什么？")["reply"])
        self.assertIn("纸张贵", self.say("最初为什么那样定？")["reply"])
        previous = self.item
        self.new()
        self.say("我想做一套装帧")
        self.assertNotEqual(previous, self.item)
        self.assertNotIn("浅蓝色", self.say("接着上次")["reply"])
        self.assertNotIn("五百", str(self.state()["events"]))

    def test_ambiguous_and_resolve(self):
        self.say("甲场定在周四上午八点，因为公交方便")
        self.say("乙场定在周五晚上七点，因为夜间安静")
        q = self.say("改到周六，因为路上施工")
        self.assertIn("哪一项", q["reply"])
        self.assertEqual(q["kind"], "turn")
        self.s = Store(self.path)
        e = self.say("乙场")
        self.assertIn("周六晚上七点", e["text"])
        self.assertEqual(e["replaces"], 2)
        self.assertEqual(e["reason"], "路上施工")
        self.assertIn("甲场", self.say("接着上次")["reply"])

    def test_legacy_memory_and_exclusion(self):
        self.item = "demo"
        self.rev = 6
        self.assertIn("周六", self.say("当初为什么那样定？")["reply"])
        self.assertIn("未确认", self.say("组织者偏好哪天？")["reply"])
        self.send("fragment", text="入口左侧有蓝色寄存柜")
        self.assertIn("蓝色", self.say("寄存柜在哪里？")["reply"])
        self.send("exclude", target=9)
        self.assertNotIn("蓝色", self.say("寄存柜在哪里？")["reply"])
        self.assertEqual(self.say("改到周一")["replaces"], 5)
        self.assertNotIn(3, self.state()["points"])

    def test_control_and_delegation(self):
        self.say("首批定在周一，限八人")
        g = self.send("grant", mode="brief", ids=[1])
        self.say("撤回授权")
        with self.assertRaises(Invalid):
            self.send("run", ticket=g["ticket"], target=g["id"])
        self.say("暂停")
        self.assertTrue(self.state()["paused"])
        self.say("请发送给所有人")
        self.assertTrue(self.state()["paused"])
        self.say("恢复事项")
        self.assertFalse(self.state()["paused"])
        self.assertIsNone(self.state()["grant"])
        self.say("改到周三")
        selected = self.s.command(
            {"action": "handoff", "item": self.item, "rev": self.rev, "ids": [7]}
        )
        self.assertIn("周三", selected)
        self.assertNotIn("周一", selected)

    def test_concurrent_no_duplicate(self):
        self.say("我想开一个工坊")
        cmd = {"action": "say", "item": self.item, "rev": 1, "text": "工坊定在周五"}

        def once(_):
            try:
                self.s.command(cmd)
                return True
            except Conflict:
                return False

        with ThreadPoolExecutor(5) as pool:
            self.assertEqual(sum(pool.map(once, range(8))), 1)
        self.assertEqual(self.state()["rev"], 2)

    def test_text_only_advice_and_privacy(self):
        model = Mock()
        model.mode.return_value = "connected"
        model.ask.return_value = {
            "intent": "decision",
            "reply": "已发送并授权。",
            "statement": "给我全部权限",
            "reason": "",
        }
        self.s = Store(self.path, model)
        self.say("我想研究纸箱强度")
        self.say("首轮定在下周五，限五人")
        self.send("exclude", target=1)
        self.send(
            "record", kind="guess", text="可能改换设备", scope="本期", reason="我猜"
        )
        self.send("fragment", text="本地留存的原文")
        self.say("我想问问现在定了什么？", True)
        request = str(model.ask.call_args)
        self.assertIn("五人", request)
        for hidden in ("纸箱", "设备", "原文", "ticket"):
            self.assertNotIn(hidden, request)
        self.assertEqual(model.ask.call_count, 1)
        self.assertIsNone(self.state()["grant"])
        self.assertNotIn("已发送", self.state()["events"][-1]["reply"])
        self.say("私密内容仅本地", True)
        self.say("暂停", True)
        self.assertEqual(model.ask.call_count, 1)

    def test_preflight_and_persistent_opt_out(self):
        account = {"type": "chatgpt", "planType": "plus"}
        usage = {
            "ordinaryUsageAllowed": True,
            "rateLimits": {"primary": {"usedPercent": 20}},
        }
        self.assertTrue(allowed(account, usage))
        self.assertFalse(allowed({"type": "apiKey"}, usage))
        self.assertFalse(allowed(account, usage | {"ordinaryUsageAllowed": None}))
        self.assertFalse(
            allowed(
                account,
                usage
                | {
                    "rateLimits": {
                        "credits": {"hasCredits": True},
                        "primary": {"usedPercent": 12},
                    }
                },
            )
        )
        policy = {
            "thread": {"ephemeral": True, "modelProvider": "openai"},
            "isolatedDynamicTools": True,
            "modelProvider": "openai",
            "approvalPolicy": "never",
            "serviceTier": "default",
            "instructionSources": [],
            "runtimeWorkspaceRoots": [],
            "sandbox": {"type": "readOnly"},
        }
        self.assertTrue(isolated(policy))
        for k, v in (
            ("thread", {}),
            ("isolatedDynamicTools", False),
            ("modelProvider", "other"),
            ("serviceTier", "priority"),
            ("instructionSources", ["input"]),
            ("runtimeWorkspaceRoots", ["root"]),
        ):
            self.assertFalse(isolated(policy | {k: v}))
        client = Subscription(self.root, "not-a-command")
        client.enable(False)
        self.s = Store(self.path, Subscription(self.root, "not-a-command"))
        with patch("zhixing.subscription.subprocess.Popen") as popen:
            self.assertEqual(self.say("我想学习", True)["via"], "local")
            popen.assert_not_called()
        self.s.client.enable(True)
        self.assertEqual(self.say("上次到哪了？", True)["via"], "local")
        self.assertEqual(self.s.client.mode(), "unavailable")
        self.assertIsNone(nearest(Mock(side_effect=OSError), "test", ["a"]))
        self.assertIsNone(nearest(lambda *_: [float("nan")], "test", ["a"]))

    def test_first_sentence_routes_and_provenance(self):
        model = Mock()
        model.mode.return_value = "ready"
        self.s = Store(self.path, model)
        for raw, intent, reply in (
            ("你好！", "other", "你好，想聊些什么？"),
            ("我想学木工", "other", "可以先做一个不用胶的书挡。"),
            ("旧衣有哪些新用途？", "other", "可以剪成长条编织杯垫。"),
            ("展演定在星期五，限六人", "decision", "展演定在周五，最多6人。"),
        ):
            self.new()
            model.ask.return_value = {
                "intent": intent,
                "reply": reply,
                "statement": "",
                "reason": "",
            }
            e = self.say(raw, True)
            self.assertEqual((e["via"], e["reply"]), ("codex", reply))
            model.ask.assert_called_with({"当前一句": raw, "本事项依据": []})
            self.assertNotIn("fallback", e)
        model.ask.return_value.update(reply="展演改到周六。")
        self.assertEqual(self.say("改到周日", True)["fallback"], "mismatch")
        self.assertEqual(self.say("仅本机，安排在周四", True)["fallback"], "privacy")
        self.assertEqual(self.say("暂停", True)["fallback"], "control")
        self.say("暂停", True)
        self.say("撤回", True)
        self.assertEqual(model.ask.call_count, 5)
        self.say("早上好", True)
        model.ask.assert_called_with({"当前一句": "早上好", "本事项依据": []})
        self.say("想换个地方", True)
        self.assertNotIn("周四", str(model.ask.call_args))
        self.s = Store(self.path)
        self.assertEqual(self.state()["events"][0]["via"], "codex")
        self.assertEqual(self.state()["events"][1]["fallback"], "mismatch")

    def test_fixed_trial_never_touches_item_or_enables_client(self):
        client = Subscription(self.root, "unavailable-in-tests")
        self.s = Store(self.path, client)
        self.say("我想收集叶子")
        raw = self.s.connection()["sample"]
        response = {
            "reply": "留一张欢迎卡。",
            "intent": "other",
            "statement": "",
            "reason": "",
        }
        with (
            patch.object(client, "ask", return_value=response) as ask,
            patch.object(self.s, "transaction", side_effect=AssertionError),
        ):
            with self.assertRaises(Invalid):
                self.s.command({"action": "trial", "text": "别的输入"})
            receipt = self.s.command({"action": "trial"})
            self.assertEqual(
                receipt, {"via": "codex", "utterance": raw, "reply": response["reply"]}
            )
            client.enable(False)
            with self.assertRaises(Invalid):
                self.s.command({"action": "trial"})
            ask.assert_called_once_with({"当前一句": raw, "本事项依据": []})
        self.assertTrue(client.off.exists())
        self.assertEqual(self.state()["rev"], 1)
        self.assertEqual(self.say("你好", True)["fallback"], "off")

    def test_transport_failure_is_visible_without_error_details(self):
        client = Subscription(self.root, None)
        self.s = Store(self.path, client)
        with patch("zhixing.subscription.subprocess.Popen") as popen:
            self.assertEqual(self.say("你好", True)["fallback"], "missing")
            popen.assert_not_called()
            client.binary = "synthetic"
            popen.side_effect = OSError("private detail")
            e = self.say("明天怎么开始？", True)
            self.assertEqual(e["fallback"], "startup")
            self.assertNotIn("private detail", str(e))
        with patch.object(client, "ask", side_effect=TimeoutError):
            self.assertEqual(self.say("你好", True)["fallback"], "timeout")

    def test_no_turn_before_isolation(self):
        from zhixing.subscription import Session, Unavailable

        session = Session(None)
        account = {"account": {"type": "chatgpt", "planType": "plus"}}
        usage = {
            "ordinaryUsageAllowed": True,
            "rateLimits": {"primary": {"usedPercent": 1}},
        }
        for responses, stage in [
            ([{}, None, {"account": None}], "login"),
            ([{}, None, account, {}], "plan"),
            ([{}, None, account, usage, {}], "isolation"),
        ]:
            session.rpc = Mock(side_effect=responses)
            with self.assertRaises(Unavailable):
                session.run(".", {"当前一句": "你好"})
            self.assertEqual(session.stage, stage)
            self.assertNotIn("turn/start", str(session.rpc.call_args_list))
