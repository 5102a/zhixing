"""Synthetic examples only. No external service or user data required."""

import hashlib
import json
import tempfile
import threading
import time
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

from zhixing.__main__ import server
from zhixing.store import Conflict, Invalid, Store, execute


class Flow(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name) / "test.sqlite3"
        self.store = Store(self.path)
        self.item = "demo"

    def read(self):
        return self.store.read(self.item)

    def command(self, action, **fields):
        current = self.read()
        return dict(action=action, item=self.item, rev=current["rev"], **fields)

    def send(self, action, **fields):
        return self.store.command(self.command(action, **fields))

    def create(self, goal):
        self.item = str(uuid.uuid4())
        self.store.command(
            {"item": self.item, "action": "create", "title": "展台布置", "text": goal}
        )

    def authorize(self, ids=(1,)):
        self.send("grant", mode="brief", ids=list(ids))
        g = self.read()["grant"]
        return self.command("run", target=g["id"], ticket=g["ticket"])

    def test_old_choice_new_facts(self):
        d = self.read()
        self.assertEqual(d["active"], [1, 3, 4, 5, 6])
        self.assertIn("周六", d["events"][1]["text"])
        self.assertEqual(d["events"][4]["replaces"], 2)
        self.assertIn("周日", d["events"][4]["reason"])
        for ids in ([2], [3], [0], [True], [-1], [], [1, 1], [1, 444]):
            with self.assertRaises(Invalid):
                self.send("grant", mode="brief", ids=ids)
            with self.assertRaises(Invalid):
                self.send("handoff", ids=ids)

    def test_same_title_isolation_and_unchecked_material(self):
        self.create("只展示蓝色样品")
        a = self.item
        self.send(
            "record",
            kind="fact",
            text="未勾选的库存单",
            reason="仓库登记",
            scope="首场",
        )
        first = self.authorize()
        self.create("使用回收纸板")
        self.send(
            "record",
            kind="decision",
            text="在东厅展示",
            reason="西厅装修",
            scope="本周",
        )
        second = self.authorize()
        self.assertEqual(first["rev"], second["rev"])
        with self.assertRaises(Invalid):
            self.store.command({**first, "item": self.item})
        self.assertNotIn(
            "蓝色样品", json.dumps(self.read()["events"], ensure_ascii=False)
        )
        self.item = a
        text = self.send("handoff", ids=[1])
        self.assertIn("未授权", text)
        self.assertIn("蓝色样品", text)
        for excluded in ("东厅", "库存单", "仓库登记", "展台布置", first["ticket"]):
            self.assertNotIn(excluded, text)
        with patch("zhixing.store.execute", wraps=execute) as worker:
            self.store.command(first)
        self.assertNotIn("库存单", str(worker.call_args))
        self.assertNotIn("库存单", self.read()["review"]["output"])

    def test_change_invalidates_approval_and_keeps_context(self):
        self.create("让展台易于搬运")
        self.send(
            "record", kind="decision", text="用木板", reason="可复用", scope="春季"
        )
        cmd = self.authorize([2])
        self.send(
            "record",
            kind="decision",
            text="用纸板",
            reason="需要减重",
            scope="春季",
            replaces=2,
        )
        self.store = Store(self.path)
        self.assertEqual(self.read()["active"], [1, 4])
        self.assertIn("可复用", self.read()["events"][1]["reason"])
        with self.assertRaises(Conflict):
            self.store.command(cmd)
        with self.assertRaises(Invalid):
            self.send("handoff", ids=[2])
        self.assertIn("纸板", self.send("handoff", ids=[4]))

    def test_revoke_pause_expiry_and_reauthorization(self):
        with patch("zhixing.store.execute") as worker:
            cmd = self.authorize()
            self.store.command({**cmd, "action": "revoke"})
            with self.assertRaises(Conflict):
                self.store.command(cmd)
            new = self.authorize()
            with self.assertRaises(Invalid):
                self.store.command({**cmd, "rev": new["rev"]})
            self.send("pause")
            with self.assertRaises(Invalid):
                self.authorize()
            self.send("resume")
            self.assertIsNone(self.read()["grant"])
            cmd = self.authorize()
            with patch("zhixing.store.time.time", return_value=time.time() + 700):
                self.assertTrue(self.read()["expired"])
                with self.assertRaises(Invalid):
                    self.store.command(cmd)
            worker.assert_not_called()

    def test_concurrent_retry_once_and_review_after_restart(self):
        cmd = self.authorize([4, 5])

        def run(_):
            try:
                self.store.command(cmd)
                return 1
            except Conflict:
                return 0

        with (
            patch("zhixing.store.execute", wraps=execute) as worker,
            ThreadPoolExecutor(6) as pool,
        ):
            self.assertEqual(sum(pool.map(run, range(10))), 1)
            self.assertEqual(worker.call_count, 1)
        self.store = Store(self.path)
        review = self.read()["review"]
        self.assertEqual(
            hashlib.sha256(review["output"].encode()).hexdigest(), review["digest"]
        )
        self.assertNotIn("周六", review["output"])
        self.assertIsNone(self.read()["grant"])
        accept = self.command("accept", target=review["id"], ticket=review["ticket"])
        self.store.command(accept)
        with self.assertRaises(Conflict):
            self.store.command(accept)
        self.assertIsNone(self.read()["review"])

    def test_feedback_requires_confirmation_and_does_not_grant(self):
        self.send(
            "feedback", text="时间缺少日期", suggestion="以后带上日期", scope="仅本场"
        )
        self.assertEqual(self.read()["pending"], [7])
        with self.assertRaises(Invalid):
            self.send("handoff", ids=[7])
        self.send("confirm", target=7)
        self.assertIn("仅本场", self.send("handoff", ids=[8]))
        self.assertIsNone(self.read()["grant"])
        self.send("retire", target=8, reason="以后以日历为准")
        self.assertNotIn(8, self.read()["active"])
        self.assertEqual(self.read()["events"][6]["text"], "时间缺少日期")
        self.send("feedback", text="别外发", suggestion="允许自动发布", scope="无")
        self.send("dismiss", target=10, reason="不同意")
        self.assertEqual(self.read()["events"][-1]["reason"], "不同意")
        self.assertIsNone(self.read()["grant"])

    def test_draft_reject_reasons_and_unknown_action(self):
        for action in ("run", "send", "shell", "accept"):
            with self.assertRaises(Invalid):
                self.send(action)
        with self.assertRaises(Invalid):
            self.send("grant", mode="publish", ids=[1])
        self.send("grant", mode="draft", draft=" 周日下午见。  \n\n  欢迎新朋友！")
        self.send("run", target=7, ticket=self.read()["grant"]["ticket"])
        r = self.read()["review"]
        self.assertEqual(r["output"], "周日下午见。\n\n欢迎新朋友！")
        self.send("reject", target=8, ticket=r["ticket"], text="只列改期依据")
        self.send("grant", mode="reasons", ids=[5])
        self.send("run", target=10, ticket=self.read()["grant"]["ticket"])
        self.assertIn("周日有空房", self.read()["review"]["output"])
        self.assertNotIn("草稿", self.read()["review"]["output"])

    def test_stale_review_and_failed_worker(self):
        cmd = self.authorize()
        with (
            patch("zhixing.store.subprocess.run", side_effect=OSError),
            self.assertRaises(Invalid),
        ):
            self.store.command(cmd)
        self.assertIsNone(self.read()["review"])
        self.store.command(cmd)
        review = self.read()["review"]
        self.send("record", kind="question", text="要等报名确认吗？", scope="本次")
        with self.assertRaises(Invalid):
            self.send("accept", target=review["id"], ticket=review["ticket"])
        self.assertEqual(self.read()["events"][7]["digest"], review["digest"])

    def test_same_create_request_and_replacing_guess(self):
        self.create("陈列样品")
        with self.assertRaises(Conflict):
            self.store.command(
                {
                    "action": "create",
                    "item": self.item,
                    "text": "不应覆盖",
                    "title": "展台布置",
                }
            )
        self.assertEqual(self.read()["events"][0]["text"], "陈列样品")
        self.send(
            "record", kind="guess", text="可能可用木板", reason="上次用过", scope="本期"
        )
        with self.assertRaises(Invalid):
            self.send("record", kind="fact", text="已核实", replaces=2, scope="本期")
        self.send(
            "record",
            kind="fact",
            text="本次可用纸板",
            replaces=2,
            reason="已核对库存",
            scope="本期",
        )
        self.assertEqual(self.read()["active"], [1, 3])
        self.assertNotIn("木板", self.send("handoff", ids=[3]))

    def test_http_origin_host_and_local_storage(self):
        with server(self.path, 0) as app:
            thread = threading.Thread(target=app.serve_forever, daemon=True)
            thread.start()
            try:
                conn = HTTPConnection(*app.server_address)
                origin = f"http://127.0.0.1:{app.server_port}"

                def call(method, path, **headers):
                    conn.request(
                        method, path, json.dumps(self.command("pause")), headers
                    )
                    resp = conn.getresponse()
                    resp.read()
                    return resp.status

                self.assertEqual(call("GET", "/api/item/demo"), 200)
                self.assertEqual(call("GET", "/test.sqlite3"), 404)
                self.assertEqual(
                    call("GET", "/api/item/demo", Host="other.invalid"), 403
                )
                self.assertEqual(
                    call("POST", "/api/command", Origin="https://other.invalid"), 403
                )
                self.assertEqual(call("POST", "/api/command"), 403)
                self.assertEqual(call("POST", "/api/command", Origin=origin), 403)
                self.assertFalse(self.read()["paused"])
                self.assertEqual(
                    call(
                        "POST",
                        "/api/command",
                        Origin=origin,
                        **{"Content-Type": "application/json"},
                    ),
                    200,
                )
                self.assertTrue(self.read()["paused"])
                conn.close()
            finally:
                app.shutdown()
                thread.join()
