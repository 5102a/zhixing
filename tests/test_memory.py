"""All memory regression cases use isolated synthetic databases."""

import json
import sqlite3
import tempfile
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from zhixing.store import Conflict, Invalid, Store


class Memory(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "test.sqlite3"
        self.s = Store(self.path)
        self.item = "demo"

    def create(self):
        self.item = str(uuid.uuid4())
        self.s.command(
            {
                "action": "create",
                "item": self.item,
                "text": "让夜游路线更容易找到",
                "title": "夜游",
            }
        )
        return self.item

    def cmd(self, action, **kw):
        return self.s.command(
            dict(item=self.item, action=action, rev=self.s.read(self.item)["rev"], **kw)
        )

    def judgment(self, source, target, **overrides):
        request = {
            "item": self.item,
            "action": "remind",
            "rev": self.s.read(self.item)["rev"],
            "sourceItem": source,
            "sourceRev": self.s.read(source)["rev"],
            "target": target,
            "checked": "yes",
            "scope": "本次雨夜导览",
            "reason": "已复查反光情况",
            "text": "试走时检查指示牌的可读性",
        }
        return request | overrides

    def test_delayed_value_restart_scope_and_no_export(self):
        source = self.create()
        text = "  北门雨棚下的指示牌反光。\n 当时只有两位路人。  "
        self.cmd(
            "fragment",
            text=text,
            source="雨后随手记",
            reason="等同伴时拍照",
            scope="北门入口",
        )
        self.cmd("fragment", text="未选择的私密片段")
        self.s = Store(self.path)
        self.create()
        self.assertEqual(self.cmd("recall", query="雨棚")["total"], 0)
        r = self.cmd("recall", sourceItem=source, query="雨夜指示牌为什么看不清？")
        self.assertEqual(len(r["rows"]), 1)
        self.assertEqual(r["rows"][0]["text"], text)
        self.assertIn("指示", r["rows"][0]["why"])
        for q in ("拍照", "雨后随手记", "入口"):
            self.assertEqual(
                self.cmd("recall", query=q, sourceItem=source)["rows"][0]["id"], 2
            )
        self.s.command(self.judgment(source, 2))
        saved = self.s.read(self.item)
        self.assertEqual(saved["reminders"], [{"id": 2, "outdated": False}])
        self.assertNotIn("雨棚", str(saved))
        self.assertNotIn("私密", str(saved))
        self.assertIsNone(saved["grant"])
        self.assertEqual(saved["events"][1]["origin"]["item"], source)
        for op in ("handoff", "grant"):
            with self.assertRaises(Invalid):
                self.cmd(op, mode="brief", ids=[2])
            with self.assertRaises(Invalid):
                self.cmd(op, mode="brief", ids=[1], sourceItem=source)
        self.cmd("stop", target=2)
        self.assertEqual(self.s.read(self.item)["reminders"], [])

    def test_prefix_never_uses_future_state(self):
        before = self.cmd("past", target=2, sourceRev=6)
        self.assertEqual([r["id"] for r in before["rows"]], [2, 1])
        self.assertNotIn("next", before["rows"][0])
        self.assertFalse(before["rows"][0]["superseded"])
        self.cmd(
            "record",
            kind="decision",
            replaces=5,
            text="改在下周",
            scope="本期",
            reason="新增变动",
        )
        self.assertEqual(before, self.cmd("past", target=2, sourceRev=7))
        self.assertIn("新增变动", str(self.cmd("later", target=2, sourceRev=7)))
        result = self.cmd("recall", query="周六")["rows"]
        self.assertEqual({r["id"] for r in result}, {2, 3})
        self.assertTrue(all(not r["eligible"] for r in result))
        self.assertEqual(self.cmd("recall", mode="guide", query="周六")["total"], 0)
        for i in (2, 3, 5):
            with self.assertRaises(Invalid):
                self.s.command(self.judgment("demo", i))

    def test_pause_and_authorization_material_cannot_be_recalled(self):
        self.cmd("grant", mode="draft", draft="仅委托时可见")
        before = self.s.read("demo")["grant"]
        matches = self.cmd("recall")
        self.assertNotIn("ticket", str(matches))
        self.assertNotIn("仅委托", str(matches))
        self.assertEqual(before, self.s.read("demo")["grant"])
        with self.assertRaises(Invalid):
            self.s.command(self.judgment("demo", 7))
        self.cmd("fragment", text="另一个想法")
        self.assertIsNone(self.s.read("demo")["grant"])
        self.cmd("pause")
        self.s.command(self.judgment("demo", 8))
        self.assertTrue(self.s.read("demo")["paused"])
        with self.assertRaises(Invalid):
            self.cmd("grant", mode="brief", ids=[1])

    def test_correction_exclusion_and_stale_source(self):
        a = self.create()
        self.cmd("fragment", text="旧片段")
        b = self.create()
        cmd = self.judgment(a, 2)
        self.item = a
        self.cmd("exclude", target=2)
        with self.assertRaises(Conflict):
            self.s.command(cmd)
        with self.assertRaises(Invalid):
            self.cmd("past", target=2, sourceRev=3)
        self.assertNotIn("旧片段", str(self.cmd("recall")))
        self.assertIn("旧片段", str(self.s.read(a)["events"]))
        self.cmd("restore", target=2)
        self.item = b
        self.s.command(self.judgment(a, 2))
        self.item = a
        self.cmd("fragment", target=2, text="后来的更正", reason="重新勘查")
        self.assertTrue(self.s.read(b)["reminders"][0]["outdated"])
        self.assertNotIn("旧片段", str(self.cmd("recall", mode="guide")))
        self.assertIn("旧片段", str(self.cmd("past", sourceRev=5, target=2)))
        self.cmd("exclude", target=2)
        self.assertNotIn("旧片段", str(self.cmd("past", sourceRev=6, target=5)))

    def test_review_concurrency_and_rejection(self):
        cmd = self.judgment("demo", 4)
        for field in ("reason", "scope", "checked", "text"):
            with self.assertRaises(Invalid):
                self.s.command(cmd | {field: ""})

        def save(_):
            try:
                self.s.command(cmd)
                return True
            except Conflict:
                return False

        with ThreadPoolExecutor(5) as pool:
            self.assertEqual(sum(pool.map(save, range(6))), 1)
        self.s.command(self.judgment("demo", 4, action="unsuitable"))
        self.assertNotIn(4, [r["id"] for r in self.cmd("recall", mode="guide")["rows"]])
        self.assertEqual(self.s.read("demo")["reminders"], [])
        self.assertIn(4, [r["id"] for r in self.cmd("recall")["rows"]])
        self.s.command(self.judgment("demo", 4, text="重新核实"))
        self.assertEqual(len(self.s.read("demo")["reminders"]), 1)
        self.cmd("exclude", target=4)
        self.cmd("restore", target=4)
        self.assertTrue(self.s.read("demo")["reminders"][0]["outdated"])

    def test_legacy_database_without_migration(self):
        old = self.path.with_name("old.sqlite3")
        original = json.dumps(
            {
                "id": 1,
                "kind": "goal",
                "at": 100,
                "text": "旧数据",
                "scope": "本事项",
                "reason": "早期记录",
            }
        )
        db = sqlite3.connect(old)
        db.executescript("""
          CREATE TABLE items(id TEXT PRIMARY KEY,title TEXT,demo INTEGER,created REAL);
          CREATE TABLE events(item TEXT REFERENCES items(id),seq INTEGER,body TEXT,PRIMARY KEY(item,seq));
          INSERT INTO items VALUES('demo','旧事项',1,100);
        """)
        db.execute("INSERT INTO events VALUES('demo',1,?)", (original,))
        db.commit()
        self.s = Store(old)
        self.assertEqual(self.cmd("recall", query="早期")["total"], 1)
        self.cmd("fragment", text="后续材料")
        self.assertEqual(
            db.execute("SELECT body FROM events WHERE seq=1").fetchone()[0], original
        )
        db.close()

    def test_invalid_empty_and_paging(self):
        for args in (
            {"query": "a" * 121},
            {"mode": "all"},
            {"offset": -1},
            {"sourceItem": "missing"},
        ):
            with self.assertRaises(Invalid):
                self.cmd("recall", **args)
        with self.assertRaises(Invalid):
            self.cmd("fragment", text="  ")
        self.assertEqual(self.cmd("recall", query="绝无匹配内容")["rows"], [])
        for i in range(21):
            self.cmd("fragment", text=f"随手记 {i}")
        page1 = self.cmd("recall", query="随手记")
        page2 = self.cmd("recall", query="随手记", offset=page1["page"])
        self.assertEqual(len(page2["rows"]), 1)
        self.assertNotIn(page2["rows"][0], page1["rows"])
