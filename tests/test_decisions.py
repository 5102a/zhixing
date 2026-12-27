"""Provider contract and cancellation. No real network, login or billable requests."""

import json
import os
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock, patch

from zhixing.decisions import (
    CRITERIA,
    MODEL,
    QUESTIONS,
    Decisions,
    check_gateway,
    key_from,
    parse,
)
from zhixing.subscription import Unavailable


def answer(label="fit", p=0.92, commit=0.01):
    return {
        "model": MODEL + "-20261130",
        "answers": {
            "intent": {
                "type": "choice",
                "choice": label,
                "confidence": p,
                "probabilities": {
                    k: p if k == label else (1 - p) / (len(CRITERIA) - 1)
                    for k in CRITERIA
                },
            },
            "commit": {"type": "noul", "noul": commit},
        },
    }


class Transport(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = Path(t.name)
        self.key = self.dir / "fixture"
        self.key.write_text("dummy\n")
        self.key.chmod(0o600)
        self.provider = Decisions(self.dir, self.key)
        self.conn = Mock()
        self.response = self.conn.getresponse.return_value
        self.response.status = 200
        self.response.read.return_value = json.dumps(answer()).encode()
        stub = patch(
            "zhixing.decisions.http.client.HTTPSConnection", return_value=self.conn
        )
        self.transport = stub.start()
        self.addCleanup(stub.stop)

    def test_payload_is_only_a_sentence_plus_fixed_protocol(self):
        s = "都去的话挤不挤？"
        self.assertEqual(self.provider.predict(s).intent, "fit")
        self.transport.assert_called_once_with("openrouter.ai", timeout=10)
        args, kwargs = self.conn.request.call_args
        self.assertEqual(args[:2], ("POST", "/api/v1/decisions"))
        self.assertEqual(
            json.loads(args[2]), {"state": s, "model": MODEL, "questions": QUESTIONS}
        )
        self.assertEqual(set(kwargs["headers"]), {"Content-Type", "Authorization"})
        self.assertNotIn("dummy", str(json.loads(args[2])))
        self.conn.close.assert_called_once()
        self.assertIsNone(self.provider.pending)

    def test_refuses_pastes_sensitive_text_and_offline_before_connect(self):
        for s in (
            "",
            "   ",
            "上次改了什么？\r附录",
            "第一句。第二句。",
            "x" * 241,
            "授权能否恢复？",
            "我的口令是什么？",
            "不要上传，这次能坐下吗？",
            "仅本机，能改成七人吗？",
        ):
            with self.subTest(s=s), self.assertRaises(Unavailable):
                self.provider.predict(s)
        self.provider.enable(False)
        new = Decisions(self.dir, self.key)
        with self.assertRaises(Unavailable):
            new.predict("有空位吗")
        self.transport.assert_not_called()
        new.enable(True)
        self.assertEqual(self.provider.predict("合适吗？").intent, "fit")

    def test_no_redirect_retry_or_untrusted_error_text(self):
        for status in [301, 307, 401, 429, 500]:
            self.response.status = status
            with self.assertRaises(Unavailable) as err:
                self.provider.predict("原安排还行吗")
            self.assertEqual(err.exception.code, "provider")
        self.response.read.assert_not_called()
        self.assertEqual(self.conn.request.call_count, 5)

    def test_only_known_finite_and_consistent_scores(self):
        self.assertEqual(parse(answer(p=0.51)).intent, "unknown")
        self.assertFalse(parse(answer("revise", commit=0.74)).commit)
        self.assertTrue(parse(answer("revise", commit=0.80)).commit)
        self.assertFalse(parse(answer("other", commit=1.0)).commit)
        wrong = answer()
        wrong["answers"]["intent"]["choice"] = "availability"
        forged = answer()
        forged["answers"]["approve"] = {"type": "noul", "noul": 1}
        wrong_scale = answer()
        wrong_scale["answers"]["intent"]["probabilities"]["fit"] = 0.0
        bad = answer()
        bad["answers"]["intent"]["probabilities"].pop("other")
        for result in [
            None,
            wrong,
            forged,
            wrong_scale,
            bad,
            {"model": "different"},
            answer(p=float("nan")),
            answer(commit=-1),
            answer(commit=True),
            answer(commit=1.5),
            answer(commit=float("inf")),
        ]:
            self.response.read.return_value = json.dumps(result).encode()
            with self.assertRaises(Unavailable) as err:
                self.provider.predict("还有空位吗")
            self.assertEqual(err.exception.code, "format")
        for body in (b"{}", b"broken", b" " * 32769, b"[" * 3000):
            self.response.read.return_value = body
            with self.assertRaises(Unavailable):
                self.provider.predict("能再查一下吗")

    def test_read_only_owner_file_without_links(self):
        self.assertEqual(key_from(self.key), "dummy")
        self.key.chmod(0o644)
        with self.assertRaises(Unavailable):
            self.provider.predict("能临时改吗")
        self.key.chmod(0o600)
        alias = self.dir / "link"
        alias.symlink_to(self.key)
        with self.assertRaises(OSError):
            key_from(alias)
        alias.unlink()
        os.link(self.key, alias)
        with self.assertRaises(Unavailable):
            key_from(alias)
        alias.unlink()
        for content in ("a b", "a\nb", "", "a" * 2049):
            self.key.write_text(content)
            with self.assertRaises(Unavailable):
                self.provider.predict("还有空位吗")
        self.conn.request.assert_not_called()

    def test_listener_must_match_before_and_after_connection(self):
        with patch("zhixing.decisions.subprocess.check_output") as inspect:
            rows = f"p12\nu{os.getuid()}\nn127.0.0.1:8888\n"
            inspect.side_effect = [rows, "n" + str(self.dir.resolve()) + "\n"]
            check_gateway(8888, self.dir)
            for result in [
                rows.replace("127.0.0.1", "*"),
                rows + "p56\n",
                rows.replace(f"u{os.getuid()}", "u9999999"),
            ]:
                inspect.side_effect = [result]
                with self.assertRaises(Unavailable):
                    check_gateway(8888, self.dir)
            inspect.side_effect = [rows, "n/path/unknown\n"]
            with self.assertRaises(Unavailable):
                check_gateway(8888, self.dir)
        with (
            patch(
                "zhixing.decisions.http.client.HTTPConnection", return_value=self.conn
            ) as loop,
            patch(
                "zhixing.decisions.check_gateway",
                side_effect=[None, Unavailable("gateway")],
            ) as check,
        ):
            engine = Decisions(self.dir, self.key, (8888, self.dir))
            with self.assertRaises(Unavailable):
                engine.predict("这次全去可以吗？")
            self.assertEqual(check.call_count, 2)
            loop.assert_called_once_with("127.0.0.1", 8888, timeout=10)
            self.conn.request.assert_not_called()
        self.transport.assert_not_called()

    def test_stop_during_connect_or_response_even_after_reenable(self):
        for phase in ("connect", "read"):
            entered, release = threading.Event(), threading.Event()

            def block(*_, entered=entered, release=release):
                entered.set()
                if not release.wait(3):
                    raise AssertionError("gate did not release")
                return json.dumps(answer()).encode()

            with self.subTest(phase=phase), ThreadPoolExecutor(1) as pool:
                self.conn.reset_mock(side_effect=True)
                self.response = self.conn.getresponse.return_value
                step = self.conn.connect if phase == "connect" else self.response.read
                step.side_effect = block
                future = pool.submit(self.provider.predict, "目前还坐得下吗？")
                try:
                    self.assertTrue(entered.wait(3))
                    with self.assertRaises(Unavailable) as busy:
                        self.provider.predict("另一个问题")
                    self.assertEqual(busy.exception.code, "busy")
                    self.provider.enable(False)
                    self.provider.enable(True)
                finally:
                    release.set()
                with self.assertRaises(Unavailable) as error:
                    future.result(4)
                self.assertEqual(error.exception.code, "off")
                self.assertEqual(self.conn.request.call_count, int(phase == "read"))
                self.assertIsNone(self.provider.pending)
