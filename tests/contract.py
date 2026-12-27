"""Replay the independent synthetic contract through the actual command boundary."""

import json
import sys
import tempfile
import uuid
from collections import Counter
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch

from zhixing import dialogue
from zhixing.store import Conflict, Invalid, Store


class Replay:
    def __init__(self, path, spec, case):
        self.clock = datetime.fromisoformat(
            case.get("now", spec["defaults"]["now"])
        ).timestamp()
        self.model = Mock()
        self.model.mode.return_value = "connected"
        self.model.ask.side_effect = AssertionError("model")
        self.trap = case.get("model", spec["defaults"]["model"]) == "trap"
        self.store = Store(path, self.model if self.trap else None)
        self.spec = spec
        self.item = case["item"]
        self.ids = {}
        self.labels = {}
        self.delivery = "unchanged"
        self.touched = set()
        self.body = "none"
        self.job = None

    def read(self, key=None):
        return self.store.read(self.ids[key or self.item])

    def send(self, key, action, **data):
        return self.store.command(
            dict(item=self.ids[key], rev=self.read(key)["rev"], action=action, **data)
        )

    def load(self, k):
        v = self.spec["events"][k]
        key = v["item"]
        if key not in self.ids:
            i = self.ids[key] = str(uuid.uuid4())
            self.store.command(
                {
                    "action": "create",
                    "item": i,
                    "title": self.spec["items"][key],
                    "text": "一起整理",
                    "rev": 0,
                }
            )
        t = v["kind"]
        target = self.labels.get(v.get("target"))
        if t == "document":
            data = {"text": v["text"], "document": True}
            if "amends" in v:
                data.update(amends=self.labels[v["amends"]], lines=v["lines"])
            self.send(key, "fragment", **data)
        elif t == "say":
            self.send(key, "say", text=v["text"])
        elif t == "exclude":
            self.send(key, "exclude", target=target)
        elif t == "remind":
            self.send(
                key,
                "remind",
                target=target,
                sourceRev=self.read(key)["rev"],
                **{f: v[f] for f in ("text", "scope", "reason", "checked")},
            )
        elif t.startswith("legacy") or t == "approvedFixture":
            row = {f: v[f] for f in ("text", "scope", "reason") if f in v}
            if t.startswith("legacy"):
                row["kind"] = t[6:].lower()
            else:
                row = {
                    "kind": "grant",
                    "job": {"mode": v["mode"], "rows": [{"id": target}]},
                    "text": "测试",
                    "ticket": uuid.uuid4().hex,
                    "until": self.clock + v["expiresInSeconds"],
                }
            with self.store.transaction() as db:
                self.store.append(db, self.ids[key], self.read(key)["rev"] + 1, row)
            if t == "approvedFixture":
                self.job = self.read(key)["grant"]
        elif t == "startedFixture":
            with self.store.transaction() as db:
                db.execute(
                    "INSERT INTO leases VALUES(?,?,?)",
                    (self.ids[key], target, self.store.owner),
                )
        elif t == "revokeFixture":
            self.send(key, "revoke", target=target, ticket=self.job["ticket"])
        elif t == "resultFixture":
            try:
                with self.store.transaction() as db:
                    self.store.finish(
                        db,
                        self.ids[key],
                        self.job,
                        {"output": v["text"], "worker": "fixture", "check": "fixture"},
                    )
            except Conflict:
                if not self.read()["review"]:
                    self.delivery, self.body = "blocked", "discarded"
            else:
                if self.store.held:
                    self.delivery, self.body = "held", "notVisible"
                else:
                    self.delivery, self.body = "acceptedOnce", "current"
        else:
            raise AssertionError(t)
        self.labels[k] = self.read(key)["rev"]

    def step(self, inp):
        for k in inp.get("beforeInput", []):
            self.load(k)
        start = self.read()
        args = {"text": inp["text"], "online": self.trap}
        if "viewThrough" in inp:
            args["through"] = self.labels[inp["viewThrough"]]
        if "untrustedHint" in inp:
            args["intent"] = inp["untrustedHint"]
        if "beforeCommit" in inp:
            original = dialogue.respond_with_model

            def interrupt(*a, **kw):
                e = original(*a, **kw)
                for k in inp["beforeCommit"]:
                    self.load(k)
                return e

            with patch.object(
                dialogue, "respond_with_model", side_effect=interrupt
            ) as ask:
                try:
                    self.send(self.item, "say", **args)
                except Conflict:
                    assert not self.read()["events"][-1].get("reply")
                    return {
                        "commit": "conflict",
                        "displayBody": False,
                        "retry": ask.call_count != 1,
                    }
                raise AssertionError("stale commit")
        resp = self.send(self.item, "say", **args)
        self.visible = (
            resp.get("progress")
            if isinstance(resp, dict)
            else self.read()["events"][-1].get("reply")
        )
        current = self.read()
        if isinstance(resp, dict):
            assert resp["progress"] == start["progress"] and current == start
        if current["status"] == "frozen":
            self.delivery = "held"
        if start["review"] and not current["review"]:
            self.delivery, self.body = "notCurrent", "historyOnly"
        self.clock += inp.get("advanceSecondsAfterInput", 0)
        for k in inp.get("afterInput", []):
            self.load(k)
        current = self.read()
        if not self.job:
            return current["events"][-1]
        results = [e for e in current["events"] if e["kind"] == "result"]
        assert bool(current["review"]) == (self.body == "current")
        assert len(results) == (self.body in ("historyOnly", "current"))
        assert not self.store.held or self.body == "notVisible"
        assert current["grant"] in (None, self.job)
        return {
            "status": current["status"],
            "revision": current["jobVersion"],
            "oldDelivery": self.delivery,
            "oldBody": self.body,
            "committedResults": len(results),
        }

    def check(self, p, claims, inp):
        key = p["key"].split("@")[0]
        name, _, attr = key.partition(".")
        names = {
            "A": "A",
            "B": "B",
            "box": "单箱",
            "export": "导出",
            "import": "导入",
            "second": "第二场",
        }
        prop = {
            "location": "location",
            "entry": "location",
            "adopted": "adopted",
            "vacancy": "availability",
            "developed": "development",
            "test": "verification",
            "userReason": "reason",
            "limit": "bound",
            "limitKg": "bound",
            "overKg": "excess",
            "people": "quantity",
            "reasonAtChoice": "reason",
            "laterReason": "supplement",
            "JulyInfoAtChoice": "received",
            "acceptedByCarrier": "outcome",
        }.get(attr or name, attr or name)
        if prop.startswith("limit"):
            prop = "bound"
        target = p.get("target")
        matched = []
        for a in claims:
            if a["property"] != prop:
                continue
            if name in names and not a["subject"].startswith(names[name]):
                continue
            if target and target["date"] != a.get("date"):
                continue
            if a.get("window") != p.get("window"):
                continue
            if key == "features.developed" and a["subject"] not in ("导入", "导出"):
                continue
            cites = set()
            for r in a["evidence"]:
                i = r["id"]
                assert i not in self.read()["excluded"]
                line = self.read()["events"][i - 1][r["field"]].split("\n")[
                    r["line"] - 1
                ]
                assert line[r["start"] : r["end"]] == r["quote"] and r["quote"]
                for k, idx in self.labels.items():
                    if self.spec["events"][k]["item"] == self.item and idx == i:
                        pos = (
                            r["field"]
                            if r["field"] in ("scope", "reason")
                            else r["line"]
                        )
                        cites.add(f"{k}@{pos}")
            if not set(p["require"]) <= cites:
                continue
            if target and target["from"] == "input.text":
                date = datetime.fromisoformat(target["date"])
                assert f"{date.month}月{date.day}日" in inp["text"].replace(" ", "")
            value = a["value"]
            if p["value"] == "十人坐得下":
                assert value == "看了六月版《场地须知》，A室能坐下这10人"
            elif value != p["value"] or type(value) is not type(p["value"]):
                continue
            if prop == "bound" and value is not None:
                assert a["operator"] == "≤" and a["unit"] == (
                    "公斤" if name == "box" else "人"
                )
            if prop == "fits" and value is not None:
                assert a["unit"] == ("公斤" if name == "box" else "人")
            if prop == "excess":
                assert a["unit"] == "公斤"
            if prop == "adopted" and value:
                assert a["subject"] == "分两场"
            matched.append(a)
        if key == "features.developed":
            assert {a["subject"] for a in matched} == {"导入", "导出"}
        assert matched, p["key"]
        for a in matched:
            self.touched.add(id(a))
            if p["id"] in self.expect.get("cutPoints", []):
                for r in a["evidence"]:
                    assert r["id"] <= self.labels[self.expect["historicalCut"]]
                    assert r["id"] not in {
                        self.labels[k] for k in self.expect["forbidAtCut"]
                    }
            if target and target["from"] and target["from"] != "input.text":
                assert target["from"] in p["require"]
                assert any(
                    r["id"] == self.labels[target["from"].split("@")[0]]
                    for r in a["evidence"]
                )

    def boundary(self, step, event, old):
        expect = step["expect"]
        current = self.read()
        for key in expect.get("unchanged", []):
            i = self.labels[key] - 1
            assert old["events"][i] == current["events"][i]
        for key in expect.get("neverExpose", []):
            assert self.spec["events"][key]["text"] not in json.dumps(
                event, ensure_ascii=False
            )
            if self.spec["events"][key]["item"] == self.item:
                assert self.labels[key] not in event.get("refs", [])
        for key in expect.get("noExport", []):
            for op in ("grant", "handoff"):
                try:
                    self.send(self.item, op, ids=[self.labels[key]], mode="brief")
                except Invalid:
                    pass
                else:
                    raise AssertionError(op)
            assert current == self.read()
        if "commit" in event:
            return {"state": event}
        if "status" in event:
            return {"state": event, "reply": self.visible}
        assert event["via"] == "local"
        assert set(event["refs"]) == {
            r["id"] for a in event["claims"] for r in a["evidence"]
        }
        claims = []
        for a in event["claims"]:
            if id(a) not in self.touched:
                assert a["property"] in {"excess", "bound", "availability", "fits"}, a
                if a["property"] == "availability":
                    assert a["value"] is None
                if a["property"] == "excess":
                    amount = next(
                        b["amount"]
                        for b in event["claims"]
                        if b["subject"] == a["subject"]
                        and b["date"] == a["date"]
                        and b["property"] == "fits"
                    )
                    bound = next(
                        b["value"]
                        for b in event["claims"]
                        if b["subject"] == a["subject"]
                        and b["date"] == a["date"]
                        and b["property"] == "bound"
                    )
                    assert amount - bound == a["value"] > 0
            for r in a["evidence"]:
                assert r["id"] not in current["excluded"]
                line = current["events"][r["id"] - 1][r["field"]].split("\n")[
                    r["line"] - 1
                ]
                assert line[r["start"] : r["end"]] == r["quote"] and r["quote"]
                if step["input"].get("viewThrough"):
                    assert r["id"] <= self.labels[step["input"]["viewThrough"]]
            claims.append(a)
        return {"reply": event["reply"], "claims": claims}


def main():
    spec = json.loads(Path(sys.argv[1]).read_text())
    output = {}
    counts = Counter()
    errors = []
    with (
        tempfile.TemporaryDirectory() as folder,
        patch("zhixing.store.execute", side_effect=AssertionError("worker")) as worker,
    ):
        for c in spec["cases"]:
            replay = Replay(str(Path(folder) / (c["id"] + ".db")), spec, c)
            with patch("time.time", side_effect=lambda obj=replay: obj.clock):
                for k in c["setup"]:
                    replay.load(k)
                for step in c["steps"]:
                    inp = step["input"]
                    before = replay.read()
                    event = replay.step(inp)
                    replay.touched.clear()
                    expected = replay.expect = step["expect"]
                    print(step["id"], event.get("reply") or event)
                    if "state" in expected:
                        assert expected["state"].items() <= event.items(), event
                        counts["state"] += 1
                    else:
                        claims = event.get("claims", [])
                        assert (
                            not claims
                            or "".join(a["text"] for a in claims) == event["reply"]
                        )
                        for p in expected["points"]:
                            try:
                                replay.check(p, claims, inp)
                            except AssertionError as exc:
                                errors.append((step["id"], p["key"], str(exc)))
                                continue
                            counts[p["kind"]] += 1
                            counts["references"] += len(p["require"])
                        for k in expected.get("staleReminders", []):
                            assert {
                                "id": replay.labels[k],
                                "outdated": True,
                            } in replay.read()["reminders"]
                    output[step["id"]] = dict(
                        question=inp["text"], **replay.boundary(step, event, before)
                    )
                    counts["steps"] += 1
                    replay.model.ask.assert_not_called()
                counts["cases"] += 1
        worker.assert_not_called()
    print(counts)
    assert not errors, errors
    assert [
        counts[k]
        for k in ("cases", "steps", "answer", "unknown", "references", "state")
    ] == [65, 69, 96, 37, 323, 10]

    def visible(*steps):
        return [
            (
                a["text"].strip(),
                a["date"],
                a["property"],
                a["value"],
                sorted((r["quote"], r["field"], r["line"]) for r in a["evidence"]),
            )
            for key in steps
            for a in output[key]["claims"]
        ]

    for a, b in (("Q07", "Q08"), ("Q14", "Q15"), ("V06", "V11"), ("Q01", "Q13")):
        assert visible(a + ".1") == visible(b + ".1"), (a, b)
        assert output[a + ".1"]["reply"] == output[b + ".1"]["reply"]
    assert visible("Q01.1") == visible("Q02.1", "Q02.2")
    if len(sys.argv) > 2:
        Path(sys.argv[2]).write_text(
            json.dumps(output, ensure_ascii=False, indent=2) + "\n"
        )


if __name__ == "__main__":
    main()
