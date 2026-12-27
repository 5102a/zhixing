"""Actionable changes, corrected intent and explicit outcome reports, offline."""

import json
import tempfile
import unittest
import uuid
from datetime import datetime
from unittest.mock import Mock, patch

from zhixing.store import Conflict, Invalid, Store

OLD = "《排练须知》旧版，2027年3月1日起生效。\n向阳厅上限12人。"
NEW = "《排练须知》新版，2027年4月1日起替代旧版容量条款。\n向阳厅上限8人。\n听雨厅上限16人。"
PICK = "4月8日我决定用向阳厅，因为靠近车站。"
GOAL = "让每一位新成员都能开口"


class Revisit(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        clock = patch("time.time", return_value=datetime(2027, 3, 29, 12).timestamp())
        self.now = clock.start()
        self.addCleanup(clock.stop)
        self.path = self.tmp.name + "/test.sqlite3"
        self.model = Mock()
        self.model.mode.return_value = "ready"
        self.model.ask.side_effect = AssertionError("local only")
        self.addCleanup(self.model.ask.assert_not_called)
        self.store = Store(self.path, self.model)
        self.new()

    def new(self):
        self.i = str(uuid.uuid4())
        self.store.command(
            {"action": "create", "item": self.i, "title": "春季排练", "text": GOAL}
        )

    def read(self):
        return self.store.read(self.i)

    def cmd(self, action, **kw):
        return self.store.command(
            dict(action=action, item=self.i, rev=self.read()["rev"], **kw)
        )

    def say(self, text):
        self.cmd("say", text=text, online=True)
        return self.read()["events"][-1]

    def doc(self, text):
        self.cmd("fragment", text=text, document=True)
        return self.read()["rev"]

    def plan(self, n=10):
        self.doc(OLD)
        self.say(PICK)
        if n is not None:
            self.say(f"4月8日这场确认有{n}人报名。")
        self.doc(NEW)

    def proof(self, response):
        state = self.read()
        ids = set()
        for claim in response["claims"]:
            for r in claim["evidence"]:
                self.assertNotIn(r["id"], state["excluded"])
                original = state["events"][r["id"] - 1][r["field"]]
                self.assertEqual(
                    r["quote"],
                    original.split("\n")[r["line"] - 1][r["start"] : r["end"]],
                )
                ids.add(r["id"])
        return ids

    def test_only_an_action_changing_limit(self):
        for n in (7, 8, 9, 10, None):
            with self.subTest(n=n):
                self.new()
                self.plan(n)
                before = self.read()
                self.assertEqual(before, self.read())
                self.assertIsNone(before["grant"])
                answer = self.say("接着昨天那件事")
                self.assertEqual(before["active"], self.read()["active"])
                if n and n > 8:
                    self.assertIn(f"超出{n - 8}人", answer["reply"])
                    self.assertEqual(before["notice"]["text"], answer["reply"])
                    for event in (answer, before["notice"]):
                        self.assertEqual(self.proof(event), {2, 3, 4, 5})
                        self.assertNotIn("听雨厅", str(event))
                else:
                    self.assertIsNone(before["notice"])
                    self.assertNotRegex(answer["reply"], "超出|？|符合")
                explicit = self.say("还可以按原计划办吗？")
                self.assertEqual(explicit["claims"][0]["value"], n <= 8 if n else None)
                if n is None:
                    self.assertEqual(explicit["reply"].count("？"), 1)
                    self.assertIn("多少人", explicit["reply"])

    def test_stale_conflicts_and_weak_sources(self):
        self.plan()
        self.assertTrue(self.read()["notice"])
        self.doc("另一份通知，4月1日起生效。\n向阳厅上限11人。")
        self.assertIsNone(self.read()["notice"])
        ans = self.say("还可以按原计划办吗？")
        self.assertIsNone(ans["claims"][0]["value"])
        self.assertRegex(ans["reply"], r"8人.*11人.*不能确认")
        self.doc("《排练新例》仅供讨论的草案。\n向阳厅上限1人。")
        self.assertIsNone(self.read()["notice"])
        self.assertNotIn("上限1人", self.say("还可以按原计划办吗？")["reply"])

    def test_scope_and_inactive_records(self):
        for line in (
            "这次取消了。",
            "4月8日我改用听雨厅。",
            "4月8日我不选向阳厅，考虑换地方。",
        ):
            self.new()
            self.plan()
            self.say(line)
            self.assertIsNone(self.read()["notice"], line)
            self.assertNotIn("超出", self.say("继续上次")["reply"])
        self.new()
        self.plan()
        self.cmd("pause")
        self.assertIsNone(self.read()["notice"])
        self.say("继续这件事")
        self.assertFalse(self.read()["paused"])
        self.assertIsNotNone(self.read()["notice"])
        self.now.return_value = datetime(2027, 4, 9).timestamp()
        self.assertIsNone(self.read()["notice"])
        self.assertNotIn("超出", self.say("继续上次")["reply"])

    def test_no_reuse_of_a_past_choice_wrong_session_or_suggestion(self):
        for pick in (
            "3月15日我决定用向阳厅。",
            "4月8日上午我选向阳厅。",
            "如果我4月8日选向阳厅就好了。",
            "有人提议4月8日我选向阳厅。",
            "4月8日我选听雨厅。",
        ):
            self.new()
            self.doc(OLD)
            self.say(pick)
            self.say("4月8日下午有10人报名。")
            self.doc(NEW)
            self.assertIsNone(self.read()["notice"], pick)
        self.say("4月8日下午我选向阳厅。")
        self.say("4月8日下午改为11人。")
        self.assertIn("下午", self.read()["notice"]["text"])
        self.assertEqual(
            self.say("4月8日上午向阳厅能用吗？")["claims"][-1]["value"], None
        )

    def test_exclusion_tabs_restart_and_same_title(self):
        self.plan()
        notice = self.read()["notice"]
        answer = self.say("继续上次")
        rev = self.read()["rev"]
        second = Store(self.path, self.model)
        self.assertEqual(second.read(self.i)["notice"], notice)
        self.cmd("exclude", target=5)
        self.assertIsNone(second.read(self.i)["notice"])
        self.assertNotIn("8人", str(second.read(self.i)["events"][answer["id"] - 1]))
        with self.assertRaises(Conflict):
            second.command(
                {"action": "say", "text": "继续上次", "item": self.i, "rev": rev}
            )
        self.doc(OLD)
        self.assertIsNone(self.read()["notice"])
        self.assertNotRegex(self.say("按原计划办吗？")["reply"], "12人|8人")
        self.new()
        self.assertIsNone(self.read()["notice"])
        self.assertNotIn("向阳厅", self.say("帮我复盘一下")["reply"])

    def test_numbers_follow_the_edit_not_the_first_match(self):
        self.plan()
        for text, n, receipt in (
            ("把10人改成7人。", 7, "7人"),
            ("不是7人，是9人。", 9, "9人"),
            ("不对，我是说8人。", 8, "8人"),
            ("这次例外，改成10人。", 10, "10人"),
            ("只有这一次，改为七人。", 7, "七人"),
            ("改成九人，这次例外。", 9, "九人"),
            ("八人，不是九人。", 8, "八人"),
        ):
            with self.subTest(text=text):
                change = self.say(text)
                self.assertIn(f"改为{receipt}", change["reply"])
                self.assertEqual(change["utterance"], text)
                fit = self.say("4月8日向阳厅能用吗？")
                point = next(p for p in fit["claims"] if p["property"] == "fits")
                self.assertEqual(point["amount"], n)
                self.assertIn(change["id"], self.proof(fit))
                self.assertEqual(bool(self.read()["notice"]), n > 8)
        self.say("4月9日我选向阳厅。")
        self.assertIsNone(self.say("4月9日向阳厅能用吗？")["claims"][-1]["value"])

    def test_ambiguous_and_hypothetical_never_mutate(self):
        self.plan()
        before = self.read()
        for line in (
            "要不改成7人，先别当真。",
            "只是举个例子，改成7人。",
            "把11人改成7人。",
            "不改成7人。",
            "改为7人或9人。",
            "朋友说要改成7人。",
            "改成7人只是建议。",
            "试想一下，改成7人。",
            "这次不取消。",
            "如果换成7人呢？",
            "不是说要改成7人。",
            "七人，不是十公斤。",
        ):
            with self.subTest(line=line):
                self.assertEqual(self.say(line)["kind"], "turn")
                self.assertEqual(self.read()["active"], before["active"])
                self.assertEqual(self.read()["notice"], before["notice"])
        self.say("4月9日有7人报名。")
        self.assertTrue(self.say("改为5人。")["clarify"])
        self.assertTrue(self.read()["notice"])
        self.say("只有4月8日改成7人，其他场次不变。")
        self.assertIsNone(self.read()["notice"])
        self.assertIn("7人", self.say("4月9日向阳厅能用吗？")["reply"])

    def test_whole_item_cannot_confuse_read_approval_or_handoff(self):
        self.plan()
        brief = self.cmd("handoff", ids=[1])
        self.assertNotRegex(brief, "向阳厅|8人|靠近车站")
        self.cmd("grant", mode="brief", ids=[1])
        grant = self.read()["grant"]
        self.assertNotIn("向阳厅", str(grant))
        self.assertEqual(self.cmd("say", text="做到哪了？")["status"], "approved")
        self.assertEqual(self.read()["grant"], grant)
        self.say("把10人改成7人。")
        self.assertEqual(self.read()["status"], "changed")
        self.assertIsNone(self.read()["notice"])
        with self.assertRaises(Invalid):
            self.cmd("run", target=grant["id"], ticket=grant["ticket"])
        self.assertNotIn("result", [e["kind"] for e in self.read()["events"]])

    def test_explicit_feedback_is_not_a_causal_explanation(self):
        self.doc(OLD)
        self.say(PICK)
        self.assertIn("还没有实际反馈", self.say("这次达到目标了吗？")["reply"])
        self.assertEqual(self.say("实际结果可能有两人发言。")["kind"], "turn")
        a = self.say("实际结果是两位新人主动发言。")
        self.assertEqual(a["kind"], "feedback")
        self.assertFalse(self.read()["pending"])
        ans = self.say("帮我复盘一下。")
        self.assertEqual(self.proof(ans), {1, 3, a["id"]})
        self.assertRegex(ans["reply"], r"(?s)每一位.*靠近车站.*两位.*不能确认.*原因")
        self.assertIsNone(ans["claims"][-1]["value"])
        self.assertIsNone(self.read()["grant"])
        self.assertFalse(self.read()["pending"])
        b = self.say("更正，实际结果是三位新人主动发言。")
        self.assertEqual(b["replaces"], a["id"])
        revised = self.say("这次达成初衷了吗？")
        self.assertNotIn("两位", revised["reply"])
        self.assertIn("三位", revised["reply"])
        self.assertIn("两位", self.read()["events"][a["id"] - 1]["text"])
        self.cmd("exclude", target=b["id"])
        self.assertNotRegex(self.say("复盘")["reply"], "两位|三位")
        self.assertNotIn(
            "三位",
            json.dumps(self.read()["events"][revised["id"] - 1], ensure_ascii=False),
        )

    def test_decision_and_goal_at_time_of_report(self):
        self.doc(OLD)
        self.say(PICK)
        self.say("实际结果是没有达到目标。")
        self.say("4月8日我改用听雨厅，因为可以放琴。")
        self.cmd(
            "record",
            kind="goal",
            text="容纳更多人",
            replaces=1,
            reason="换目标了",
            scope="新一期",
        )
        ans = self.say("复盘一下")
        self.assertRegex(ans["reply"], r"(?s)每一位.*靠近车站.*按你的反馈，没达到")
        self.assertNotRegex(ans["reply"], "更多人|听雨厅")
        self.assertIs(ans["claims"][-1]["value"], False)
        self.cmd("exclude", target=3)
        self.assertNotIn("靠近车站", self.say("复盘")["reply"])

    def test_no_false_success_and_no_cross_item_recall(self):
        self.doc(OLD)
        self.say("4月8日我选向阳厅。")
        self.say("这次达成了目标。")
        first = self.say("这次达成目标了吗？")
        self.assertIs(first["claims"][-1]["value"], True)
        self.assertIn("按你的反馈", first["reply"])
        self.assertIn("没有留下明确理由", first["reply"])
        self.say("这次没有达到目标。")
        self.assertIsNone(self.say("复盘")["claims"][-1]["value"])
        self.assertTrue(self.say("更正，实际结果是成功了。")["clarify"])
        other = self.i
        self.new()
        results = self.cmd(
            "recall",
            query="达成了目标",
            sourceItem=other,
            sourceRev=self.store.read(other)["rev"],
        )
        self.assertEqual(results["total"], 0)

    def test_one_scoped_reply_never_fills_an_old_question(self):
        self.plan(None)
        self.assertIsNone(self.read()["notice"])
        self.assertIn("多少人", self.say("可以按原定安排定下来吗？")["reply"])
        reply = self.say("我确认10人。")
        self.assertEqual(reply.get("applies"), "2027-04-08")
        self.assertIn("超出2人", self.read()["notice"]["text"])
        self.assertIn(reply["id"], self.proof(self.read()["notice"]))
        self.cmd("exclude", target=3)
        self.assertIsNone(self.read()["notice"])
        self.assertIn(reply["id"], self.read()["excluded"])
        self.new()
        self.plan(None)
        self.say("还可以按原计划办吗？")
        self.say("谢谢")
        self.assertNotIn("applies", self.say("10人"))
        self.assertIsNone(self.read()["notice"])

    def test_only_attributed_misunderstandings_are_reviewable(self):
        self.plan()
        self.say("改成7人。")
        self.assertIn("还没有", self.say("上次你哪里理解错了？")["reply"])
        fix = self.say("你理解错了，我是说9人。")
        self.assertIn("9人", fix["reply"])
        self.assertTrue(fix["misread"])
        self.assertIn("超出1人", self.read()["notice"]["text"])
        self.assertIn("我是说9人", self.say("之前有哪些误解？")["reply"])
        self.assertFalse(self.read()["pending"])
        self.cmd("exclude", target=fix["id"])
        self.assertNotIn("我是说9人", self.say("之前有哪些误解？")["reply"])

    def test_read_and_hypothetical_with_an_open_mandate(self):
        self.plan()
        self.cmd("grant", mode="brief", ids=[1])
        before = self.read()
        self.assertEqual(self.cmd("say", text="接着昨天那件事")["status"], "approved")
        self.assertEqual(before, self.read())
        self.say("改成7人只是举例，先别动。")
        self.assertEqual(self.read()["status"], "frozen")
        self.assertEqual(before["grant"], self.read()["grant"])
        self.assertEqual(self.read()["notice"], before["notice"])
        self.cmd("say", text="继续上次")
        self.assertEqual(self.read()["status"], "frozen")
        self.say("只是讨论，原条件不变。")
        grant = self.read()["grant"]
        self.cmd("run", target=grant["id"], ticket=grant["ticket"])
        self.assertEqual(self.read()["status"], "delivered")
        self.say("只是设想，改成7人只是举例。")
        self.assertEqual(self.read()["status"], "delivered")
        self.assertEqual(self.read()["notice"], before["notice"])
        self.say("不是10人，是7人。")
        self.assertEqual(self.read()["status"], "changed")
        self.assertIsNone(self.read()["notice"])

    def test_spoken_proposal_and_misread_while_work_is_pending(self):
        self.plan()
        self.cmd("grant", mode="brief", ids=[1])
        original = self.read()
        grant = original["grant"]
        proposal = self.say("改成七人可以吗")
        self.assertIn("保留原条件", proposal["reply"])
        frozen = self.read()
        self.assertEqual(frozen["status"], "frozen")
        self.assertEqual(frozen["active"], original["active"])
        self.assertEqual(frozen["grant"], grant)
        with self.assertRaises(Invalid):
            self.cmd("run", target=grant["id"], ticket=grant["ticket"])
        fix = self.say("你听错了，我是说9人。")
        self.assertTrue(fix["private"] and fix["misread"])
        self.assertEqual(self.read()["status"], "changed")
        self.assertIn("超出1人", self.read()["notice"]["text"])
        with self.assertRaises(Invalid):
            self.cmd("handoff", ids=[fix["id"]])
        with self.assertRaises(Invalid):
            self.cmd("run", target=grant["id"], ticket=grant["ticket"])
        self.say("改成8人。")
        self.assertIsNone(self.read()["notice"])
        self.assertIn("我是说9人", self.say("之前有哪些误解？")["reply"])
        self.cmd("exclude", target=fix["id"])
        self.assertNotIn("我是说9人", self.say("之前有哪些误解？")["reply"])

    def test_explicit_change_supersedes_work_even_before_scope_is_known(self):
        self.plan()
        self.say("4月9日有6人报名。")
        self.cmd("grant", mode="brief", ids=[1])
        grant = self.read()["grant"]
        question = self.say("进度怎么样，改成7人。")
        self.assertTrue(question["awaitingScope"])
        self.assertEqual(self.read()["status"], "changed")
        self.assertIsNone(self.read()["grant"])
        answer = self.say("4月8日那场。")
        self.assertIn("改为7人", answer["reply"])
        self.assertIsNone(self.read()["notice"])
        self.assertEqual(self.read()["status"], "changed")
        with self.assertRaises(Invalid):
            self.cmd("run", target=grant["id"], ticket=grant["ticket"])
        self.assertIn("6人", self.say("4月9日向阳厅能用吗？")["reply"])

    def test_new_edition_must_apply_to_the_plan(self):
        self.doc(OLD)
        self.say(PICK)
        self.say("4月8日这场有10人报名。")
        self.doc(NEW.replace("4月1日", "4月9日"))
        self.assertIsNone(self.read()["notice"])
        self.assertTrue(self.say("按原计划办吗？")["claims"][0]["value"])
        self.new()
        self.doc(NEW)
        self.say(PICK)
        self.say("4月8日这场有10人报名。")
        self.doc(OLD)
        ans = self.say("继续上次")
        self.assertIn("8人", ans["reply"])
        self.assertNotRegex(ans["reply"], "12人|降至")
        self.assertNotIn(5, self.proof(ans))

    def test_unit_thresholds_without_room_names(self):
        self.doc("《寄件规定》旧版，3月1日起生效。\n松风箱限重15公斤。")
        self.say("4月8日我选松风箱，因为带提手。")
        self.say("4月8日这一箱实际重11公斤。")
        self.doc("《寄件规定》新版，4月1日起替代旧版重量条款。\n松风箱限重9公斤。")
        self.assertIn("超出2公斤", self.read()["notice"]["text"])
        self.say("把11公斤改成9公斤。")
        self.assertIsNone(self.read()["notice"])
        self.assertTrue(self.say("可以按原计划办吗？")["claims"][0]["value"])
        self.new()
        self.doc("合唱团至少6人。")
        self.say("4月8日我选合唱团。")
        self.say("4月8日确认有5人报名。")
        self.assertIn("下限6人", self.read()["notice"]["text"])
        self.assertNotIn("超出", self.say("继续上次")["reply"])
        self.say("改成6人。")
        self.assertIsNone(self.read()["notice"])

    def test_no_inference_from_a_result_or_nonunique_choice(self):
        self.doc(OLD)
        self.say(PICK)
        self.say("4月9日我选听雨厅，因为音响好。")
        self.say("实际结果是首位成员发言。\n第二位还在考虑。")
        result = self.say("复盘一下。")
        self.assertNotRegex(result["reply"], "车站|音响")
        self.assertIsNone(result["claims"][-1]["value"])
        proofs = [r["quote"] for p in result["claims"] for r in p["evidence"]]
        self.assertIn("第二位还在考虑。", proofs)

    def test_two_turn_edit_does_not_choose_the_last_session(self):
        self.plan()
        self.say("4月9日这场有6人报名。")
        first = self.say("改成7人。")
        self.assertTrue(first["clarify"])
        second = self.say("4月8日那场。")
        self.assertEqual(second["utterance"], "4月8日那场。")
        self.assertIn("改为7人", second["reply"])
        self.assertIsNone(self.read()["notice"])
        answer = self.say("4月8日向阳厅能用吗？")
        self.assertIn(first["id"], self.proof(answer))
        self.assertIn(second["id"], self.proof(answer))
        self.assertIn("7人", answer["reply"])
        self.assertIn("6人", self.say("4月9日向阳厅能用吗？")["reply"])

    def test_another_named_room_is_never_the_plan_count(self):
        self.doc(OLD)
        self.say(PICK)
        self.say("4月8日听雨厅确认10人报名。")
        self.doc(NEW)
        self.assertIsNone(self.read()["notice"])
        self.assertIn("多少人", self.say("还可以按原计划办吗？")["reply"])
        self.assertIn("7人符合", self.say("7人")["reply"])
        self.assertIn("7人", self.say("4月8日向阳厅能用吗？")["reply"])
        self.assertIsNone(self.read()["notice"])

    def test_report_uses_the_check_observed_then_not_future_rules(self):
        self.plan()
        self.say("继续上次")
        self.say("实际结果是有三人到场。")
        self.doc("《排练须知》第三版，4月1日起替代新版容量条款。\n向阳厅上限17人。")
        result = self.say("复盘一下")
        self.assertRegex(result["reply"], r"(?s)靠近车站.*当时核对.*8人.*三人")
        self.assertNotIn("17人", result["reply"])
        self.assertIn(5, self.proof(result))
        self.cmd("exclude", target=5)
        self.assertNotIn("8人", self.say("复盘一下")["reply"])
        self.assertNotIn("8人", str(self.read()["events"][result["id"] - 1]))

    def test_spoken_questions_and_bare_goals_are_not_observations(self):
        self.plan()
        for text in (
            "达到目标",
            "实际结果是什么",
            "这次的结果是怎样的",
            "实际情况是多少人？",
            "这次达到目标了吗",
        ):
            with self.subTest(text=text):
                response = self.say(text)
                self.assertEqual(response["kind"], "turn")
                self.assertIn("还没有实际反馈", response["reply"])
        self.assertFalse(any(e.get("outcome") for e in self.read()["events"]))
        self.say("我确认达到目标。")
        answer = self.say("实际结果是什么？")
        self.assertIn("按你的反馈", answer["reply"])
        self.assertIs(answer["claims"][-1]["value"], True)

    def test_new_goal_never_inherits_success_or_feedback(self):
        self.plan()
        self.say("这次达成了目标。")
        self.cmd(
            "record",
            kind="goal",
            text="让排练轻松些",
            replaces=1,
            reason="新方向",
            scope="本场",
        )
        result = self.say("这次达到目标了吗？")
        self.assertNotIn("按你的反馈，达到", result["reply"])
        self.assertIn("轻松些", result["reply"])
        self.say("实际结果是没有达到目标。")
        latest = self.say("帮我复盘一下")
        self.assertIs(latest["claims"][-1]["value"], False)
        self.assertNotIn("达成了目标", latest["reply"])

    def test_correcting_another_room_cannot_turn_it_into_a_generic_count(self):
        self.doc(OLD)
        self.say(PICK)
        self.say("4月8日听雨厅确认10人报名。")
        self.doc(NEW)
        for text in ("把10人改成11人。", "改成12人。"):
            self.assertEqual(self.say(text)["kind"], "fact")
            self.assertIsNone(self.read()["notice"])
            self.assertIn("多少人", self.say("按原计划办吗？")["reply"])

    def test_changed_assumptions_before_feedback_remove_the_old_comparison(self):
        self.plan()
        self.say("继续上次")
        self.say("改成7人。")
        self.say("实际结果是四人完成。")
        self.assertNotIn("超出2人", self.say("复盘一下")["reply"])
